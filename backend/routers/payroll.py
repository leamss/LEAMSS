"""Phase 21.G + Policy 8 Payroll Router.

Preserves all original `/employees/{id}/salary-structure`, `/salary-structures/*`,
and `/payslips/*` endpoints while delegating core Policy 8 calculations to
`core.payroll_engine` and mounting enterprise Policy 8 modules under `/payroll/*`.
"""
import calendar
import uuid
from datetime import datetime, timezone
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from core.database import (
    db,
    users_col,
    salary_structures_col,
    payslips_col,
    attendance_logs_col,
    lwp_records_col,
    overtime_requests_col,
    advance_recovery_schedules_col,
    tax_declarations_col,
)
from core.auth import get_current_user
from core.payroll_engine import (
    DEFAULT_STATUTORY_CONFIG,
    format_period_label,
    fmt_inr,
    inr_to_words,
    evaluate_wage_code_50_pct,
    calculate_income_tax_annual,
    compute_structure_summary,
    compute_payslip_v2,
    build_payslip_rows,
    generate_payslip_pdf_bytes,
)
from routers.payroll_enterprise import (
    enterprise_router,
    get_statutory_config_for_period,
    get_effective_structure_for_period,
    log_payroll_audit,
    mask_employee_info,
)

router = APIRouter(prefix="", tags=["Payroll"])


def _is_manager_or_admin(user: dict) -> bool:
    role = (user.get("role") or "").lower()
    rbac = (user.get("rbac_role") or "").lower()
    perms = user.get("permissions") or []
    if role == "admin" or "*" in perms or "payroll.manage" in perms:
        return True
    return any(k in rbac for k in ["admin", "owner", "head", "hr", "account"])


async def _direct_report_ids(user: dict) -> set:
    refs = []
    for raw in (user.get("id"), user.get("employee_id"), user.get("email")):
        if raw and str(raw).strip():
            v = str(raw).strip()
            refs.extend([v, v.lower()])
    refs = list(dict.fromkeys(refs))
    if not refs:
        return set()
    rows = await users_col.find(
        {"$or": [{"reports_to": {"$in": refs}}, {"reporting_manager_id": {"$in": refs}}]},
        {"_id": 0, "id": 1},
    ).to_list(1000)
    return {r["id"] for r in rows if r.get("id")}


async def _can_view_employee_payslip(viewer: dict, target_emp_id: str) -> bool:
    if target_emp_id == viewer.get("id") or _is_manager_or_admin(viewer):
        return True
    return target_emp_id in await _direct_report_ids(viewer)


def _serialize(d: dict) -> dict:
    out = dict(d)
    out.pop("_id", None)
    for k in ("created_at", "updated_at", "effective_from", "effective_until",
              "generated_at", "approved_at", "paid_on"):
        if isinstance(out.get(k), datetime):
            out[k] = out[k].isoformat()
    return out


# ════════════════════════════════════════════════════
# MODELS
# ════════════════════════════════════════════════════

class SalaryComponents(BaseModel):
    basic: int = 0
    da: int = 0
    retaining_allowance: int = 0
    hra: int = 0
    conveyance: int = 0
    medical_allowance: int = 0
    special_allowance: int = 0
    lta: int = 0
    other_allowances: int = 0
    overtime: int = 0
    custom: List[dict] = Field(default_factory=list)


class SalaryDeductions(BaseModel):
    statutory_mode: str = "govt_auto"  # "govt_auto" | "custom"
    pf_eligible: bool = True
    pf_employee_pct: float = 12.0
    pf_employer_pct: float = 12.0
    pf_wage_cap: bool = True
    esi_eligible: bool = True
    esi_employee_pct: float = 0.75
    esi_employer_pct: float = 3.25
    professional_tax_inr: int = 200
    pt_mode: str = "auto_slab"
    tds_inr: int = 0
    tds_mode: str = "auto"
    tax_regime: str = "new"
    custom_deductions: List[dict] = Field(default_factory=list)


class SalaryStructureCreate(BaseModel):
    effective_from: str
    components: SalaryComponents
    deductions: SalaryDeductions = Field(default_factory=SalaryDeductions)


class CtcPreview(BaseModel):
    components: SalaryComponents
    deductions: SalaryDeductions = Field(default_factory=SalaryDeductions)
    period: Optional[str] = None
    tax_regime: Optional[str] = None


class PayslipGenerate(BaseModel):
    employee_ids: List[str]
    period: str
    adjustments: dict = Field(default_factory=dict)


# Backward-compatible aliases imported by existing unit tests
_format_period_label = format_period_label
_inr_to_words = inr_to_words
_fmt_inr = fmt_inr
_build_payslip_rows = build_payslip_rows
_compute_structure_summary = compute_structure_summary


def _calculate_annual_tds_new_regime(annual_gross_inr: float) -> dict:
    return calculate_income_tax_annual(annual_gross_inr, regime="new")


def _compute_payslip(
    structure: dict,
    attendance: dict,
    bonus_inr: int,
    reimbursements_inr: int,
    period: Optional[str] = None,
    custom_deduction_overrides: Optional[List[dict]] = None,
    tds_override_inr: Optional[int] = None,
) -> dict:
    return compute_payslip_v2(
        structure=structure,
        attendance=attendance,
        bonus_inr=bonus_inr,
        reimbursements_inr=reimbursements_inr,
        period=period,
        custom_deduction_overrides=custom_deduction_overrides,
        tds_override_inr=tds_override_inr,
    )


def _generate_payslip_pdf_reportlab(payslip: dict, employee: dict, structure: dict) -> bytes:
    masked_emp = mask_employee_info(employee) if employee else {}
    return generate_payslip_pdf_bytes(payslip, masked_emp)


# ════════════════════════════════════════════════════
# SALARY STRUCTURE ENDPOINTS
# ════════════════════════════════════════════════════

@router.get("/employees/{employee_id}/salary-structure")
async def current_salary_structure(employee_id: str, current_user: dict = Depends(get_current_user)):
    if employee_id != current_user["id"] and not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="No access")
    s = await get_effective_structure_for_period(employee_id)
    return _serialize(s) if s else None


@router.post("/employees/{employee_id}/salary-structure")
async def create_salary_structure(
    employee_id: str,
    payload: SalaryStructureCreate,
    current_user: dict = Depends(get_current_user),
):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/admin only")
    emp = await users_col.find_one({"id": employee_id}, {"_id": 0, "id": 1, "gender": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    stat_cfg = await get_statutory_config_for_period(payload.effective_from[:7] if len(payload.effective_from) >= 7 else None)
    await salary_structures_col.update_many(
        {"employee_id": employee_id, "status": "active"},
        {"$set": {"status": "superseded", "effective_until": payload.effective_from, "updated_at": datetime.now(timezone.utc)}},
    )
    comp = payload.components.model_dump()
    ded = payload.deductions.model_dump()
    summary = compute_structure_summary(comp, ded, stat_cfg=stat_cfg, gender=emp.get("gender"))

    doc = {
        "id": str(uuid.uuid4()),
        "employee_id": employee_id,
        "effective_from": payload.effective_from,
        "effective_until": None,
        "components": comp,
        "deductions": ded,
        **summary,
        "status": "active",
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name"),
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
        "audit_log": [{
            "action": "created",
            "actor_id": current_user["id"],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }],
    }
    await salary_structures_col.insert_one(doc)
    await log_payroll_audit("salary_structure_saved", "salary_structure", doc["id"], current_user, {
        "employee_id": employee_id, "gross_monthly_inr": summary["gross_monthly_inr"],
        "effective_from": payload.effective_from, "wage_code_compliant": summary["wage_code_50_check"]["compliant"],
    })
    try:
        from routers.growth_pool import auto_sync_all_open_nrr_pools
        await auto_sync_all_open_nrr_pools(reason="Employee salary structure updated")
    except Exception:
        pass
    return _serialize(doc)


@router.get("/salary-structures")
async def list_active_salary_structures(current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/admin only")
    current_period = datetime.now(timezone.utc).strftime("%Y-%m")
    stat_cfg = await get_statutory_config_for_period(current_period)
    raw_items = await salary_structures_col.find({"status": "active"}, {"_id": 0}).to_list(1000)
    emp_ids = [s.get("employee_id") for s in raw_items if s.get("employee_id")]
    gender_map = {}
    if emp_ids:
        async for u in users_col.find({"id": {"$in": emp_ids}}, {"_id": 0, "id": 1, "gender": 1}):
            gender_map[u["id"]] = u.get("gender")
    items = []
    for s in raw_items:
        live_sum = compute_structure_summary(
            s.get("components") or {},
            s.get("deductions") or {},
            period=current_period,
            stat_cfg=stat_cfg,
            gender=gender_map.get(s.get("employee_id")),
        )
        items.append(_serialize({**s, **live_sum}))
    return items


@router.get("/employees/{employee_id}/salary-structure/history")
async def salary_history(employee_id: str, current_user: dict = Depends(get_current_user)):
    if employee_id != current_user["id"] and not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="No access")
    items = []
    async for s in salary_structures_col.find({"employee_id": employee_id}, {"_id": 0}).sort("effective_from", -1):
        items.append(_serialize(s))
    return items


@router.post("/salary-structures/calculate-ctc")
async def preview_ctc(payload: CtcPreview, current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/admin only")
    stat_cfg = await get_statutory_config_for_period(payload.period)
    comp = payload.components.model_dump()
    ded = payload.deductions.model_dump()
    if payload.tax_regime:
        ded["tax_regime"] = payload.tax_regime
    return compute_structure_summary(comp, ded, period=payload.period, stat_cfg=stat_cfg)


# ════════════════════════════════════════════════════
# PAYSLIP ENDPOINTS
# ════════════════════════════════════════════════════

async def _collect_period_attendance_and_extras(
    emp_id: str,
    period: str,
    existing_draft_id: Optional[str] = None,
) -> tuple:
    from datetime import date as dt_date, timedelta
    py, pm = int(period[:4]), int(period[5:7])
    days_in_month = calendar.monthrange(py, pm)[1]
    period_start = f"{period}-01"
    next_m = pm + 1 if pm < 12 else 1
    next_y = py if pm < 12 else py + 1
    period_end = f"{next_y:04d}-{next_m:02d}-01"

    present_dates = set()
    half_dates = set()
    absent_dates = set()
    incomplete_dates = set()
    async for log in attendance_logs_col.find(
        {
            "user_id": emp_id,
            "date": {"$gte": period_start, "$lt": period_end},
        },
        {"_id": 0, "date": 1, "status": 1, "missed_punch_out": 1, "has_approved_overtime": 1, "payable_overtime_hours": 1, "overtime_amount_inr": 1},
    ):
        d_str = log.get("date")
        if not d_str:
            continue
        st = (log.get("status") or "").lower()
        if st in ("present", "wfh", "on_duty", "regularized", "late", "short_hours", "in_progress", "complete"):
            present_dates.add(d_str)
        elif st == "half_day":
            half_dates.add(d_str)
        elif st == "absent":
            absent_dates.add(d_str)
        elif st == "incomplete" or log.get("missed_punch_out"):
            incomplete_dates.add(d_str)

    # 1. LWP records (auto-LWP from unapproved absence & 0.5d late-arrival unpaid absence)
    lwp_days = 0.0
    late_lwp_days = 0.0
    lwp_record_dates = set()
    async for lw in lwp_records_col.find(
        {
            "user_id": emp_id,
            "date": {"$gte": period_start, "$lt": period_end},
            "regularization_status": {"$nin": ["approved", "approved_emergency", "reversed", "waived"]},
        },
        {"_id": 0, "days": 1, "date": 1, "deduction_type": 1},
    ):
        d_val = float(lw.get("days", 1.0) or 1.0)
        lwp_days += d_val
        if lw.get("deduction_type") == "late_excess_unpaid_absence":
            late_lwp_days += d_val
        if lw.get("date"):
            lwp_record_dates.add(lw["date"])
            half_dates.discard(lw["date"])

    # 2. Approved leaves (paid vs unpaid LWP) falling within this payroll period
    unpaid_leave_keys = {"lwp", "unpaid", "unpaid_leave"}
    async for lt in db["leave_types"].find({}, {"_id": 0, "key": 1, "is_paid": 1, "paid": 1}):
        if lt.get("is_paid") is False or lt.get("paid") is False:
            if lt.get("key"):
                unpaid_leave_keys.add(str(lt["key"]).lower())

    paid_leave_dates = set()
    unpaid_leave_days = 0.0
    unpaid_leave_dates = set()
    leave_type_breakdown = {}
    async for lr in db["leave_requests"].find(
        {
            "user_id": emp_id,
            "status": "approved",
            "from_date": {"$lt": period_end},
            "to_date": {"$gte": period_start},
        },
        {"_id": 0, "leave_type_key": 1, "leave_type_name": 1, "from_date": 1, "to_date": 1, "counted_dates": 1, "total_days": 1},
    ):
        lkey = str(lr.get("leave_type_key") or "").lower()
        lname = lr.get("leave_type_name") or lkey or "Leave"
        in_period_dates = [d for d in (lr.get("counted_dates") or []) if period_start <= d < period_end]
        if not in_period_dates and lr.get("from_date") and lr.get("to_date"):
            try:
                cur_d = max(dt_date.fromisoformat(lr["from_date"][:10]), dt_date.fromisoformat(period_start))
                end_d = min(dt_date.fromisoformat(lr["to_date"][:10]), dt_date.fromisoformat(period_end) - timedelta(days=1))
                while cur_d <= end_d:
                    in_period_dates.append(cur_d.strftime("%Y-%m-%d"))
                    cur_d += timedelta(days=1)
            except Exception:
                in_period_dates = []
        if not in_period_dates:
            continue

        # Handle half-day leave requests cleanly if total_days < counted length
        total_req_days = float(lr.get("total_days") or len(in_period_dates))
        counted_len = max(1, len(lr.get("counted_dates") or in_period_dates))
        day_weight = round(min(1.0, total_req_days / counted_len), 2) if total_req_days < counted_len else 1.0
        period_leave_units = round(len(in_period_dates) * day_weight, 2)

        leave_type_breakdown[lname] = round(leave_type_breakdown.get(lname, 0.0) + period_leave_units, 2)
        if lkey in unpaid_leave_keys:
            for d_str in in_period_dates:
                if d_str not in lwp_record_dates and d_str not in unpaid_leave_dates:
                    unpaid_leave_dates.add(d_str)
                    unpaid_leave_days += day_weight
                    half_dates.discard(d_str)
        else:
            for d_str in in_period_dates:
                paid_leave_dates.add(d_str)
                absent_dates.discard(d_str)
                half_dates.discard(d_str)

    # Explicit 'absent' logs not covered by approved paid leave or existing LWP entries
    absent_unpaid_days = 0.0
    for d_str in absent_dates:
        if d_str not in lwp_record_dates and d_str not in unpaid_leave_dates and d_str not in present_dates:
            absent_unpaid_days += 1.0

    total_lwp_days = round(lwp_days + unpaid_leave_days + absent_unpaid_days, 2)

    reimb_query: dict = {
        "employee_id": emp_id,
        "status": "hr_approved",
        "$or": [{"payslip_id": None}, {"payslip_id": {"$exists": False}}],
    }
    if existing_draft_id:
        reimb_query["$or"].append({"payslip_id": existing_draft_id})

    reimb_total = 0
    reimb_ids = []
    async for claim in db["reimbursement_claims"].find(reimb_query, {"_id": 0, "id": 1, "amount_inr": 1}):
        reimb_total += max(0, int(round(float(claim.get("amount_inr", 0) or 0))))
        if claim.get("id"):
            reimb_ids.append(claim["id"])

    ot_hours_total = 0.0
    ot_inr_total = 0
    ot_dates_seen = set()
    async for ot_req in overtime_requests_col.find(
        {
            "user_id": emp_id,
            "date": {"$gte": period_start, "$lt": period_end},
            "status": "approved",
            "compensation_type": "double_pay",
        },
        {"_id": 0, "date": 1, "payable_overtime_hours": 1, "overtime_amount_inr": 1},
    ):
        ot_hours_total += float(ot_req.get("payable_overtime_hours", 0) or 0)
        ot_inr_total += int(round(float(ot_req.get("overtime_amount_inr", 0) or 0)))
        if ot_req.get("date"):
            ot_dates_seen.add(ot_req["date"])

    # Fallback: if approved OT pay was computed on attendance_logs before syncing to overtime_requests
    async for ot_log in attendance_logs_col.find(
        {
            "user_id": emp_id,
            "date": {"$gte": period_start, "$lt": period_end},
            "has_approved_overtime": True,
            "overtime_compensation_type": "double_pay",
            "overtime_amount_inr": {"$gt": 0},
        },
        {"_id": 0, "date": 1, "payable_overtime_hours": 1, "overtime_amount_inr": 1},
    ):
        if ot_log.get("date") and ot_log["date"] not in ot_dates_seen:
            ot_hours_total += float(ot_log.get("payable_overtime_hours", 0) or 0)
            ot_inr_total += int(round(float(ot_log.get("overtime_amount_inr", 0) or 0)))

    attendance_summary = {
        "working_days": days_in_month,
        "present_days": len(present_dates),
        "paid_leave_days": len(paid_leave_dates),
        "unpaid_leave_days": round(unpaid_leave_days, 2),
        "late_lwp_days": round(late_lwp_days, 2),
        "absent_days": round(absent_unpaid_days, 2),
        "incomplete_days": len(incomplete_dates),
        "lwp_days": total_lwp_days,
        "half_days": len(half_dates),
        "leave_breakdown": leave_type_breakdown,
        "ot_hours": round(ot_hours_total, 2),
        "approved_overtime_inr": ot_inr_total,
    }
    return attendance_summary, reimb_total, reimb_ids


@router.post("/payslips/generate")
async def generate_payslips(payload: PayslipGenerate, current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/admin only")
    if len(payload.period) != 7 or payload.period[4] != "-":
        raise HTTPException(status_code=400, detail="period must be YYYY-MM")

    stat_cfg = await get_statutory_config_for_period(payload.period)
    py, pm = int(payload.period[:4]), int(payload.period[5:7])
    fy_year = f"{py if pm >= 4 else py - 1}-{str((py if pm >= 4 else py - 1) + 1)[-2:]}"

    created = []
    skipped = []
    adjustments = payload.adjustments or {}
    for emp_id in payload.employee_ids:
        existing = await payslips_col.find_one(
            {"employee_id": emp_id, "period": payload.period},
            {"_id": 0, "id": 1, "status": 1, "is_locked": 1},
        )
        if existing and (existing.get("is_locked") or existing.get("status") in ("approved", "paid")):
            skipped.append({"employee_id": emp_id, "reason": f"already {existing['status']}"})
            continue
        structure = await get_effective_structure_for_period(emp_id, payload.period)
        if not structure:
            skipped.append({"employee_id": emp_id, "reason": "no active salary structure"})
            continue

        emp = await users_col.find_one({"id": emp_id}, {"_id": 0, "password": 0}) or {"id": emp_id}
        existing_draft_id = existing["id"] if existing and existing.get("status") in ("draft", "generated") else None
        attendance_summary, auto_reimb, reimb_ids = await _collect_period_attendance_and_extras(
            emp_id, payload.period, existing_draft_id=existing_draft_id
        )
        due_adv_items = await advance_recovery_schedules_col.find(
            {"employee_id": emp_id, "due_period": payload.period, "status": "pending"},
            {"_id": 0},
        ).to_list(20)
        adv_recovery_due = sum(int(it.get("amount_inr", 0) or 0) for it in due_adv_items)
        adv_schedule_ids = [it["id"] for it in due_adv_items]
        tax_dec = await tax_declarations_col.find_one(
            {"employee_id": emp_id, "financial_year": fy_year, "status": {"$in": ["approved", "submitted"]}},
            {"_id": 0},
        )

        adj = adjustments.get(emp_id) or {}
        if adj.get("lwp_days_override") is not None:
            attendance_summary["lwp_days"] = max(0.0, float(adj["lwp_days_override"]))

        calc = compute_payslip_v2(
            structure,
            attendance_summary,
            bonus_inr=int(round(float(adj.get("bonus_inr", 0) or 0))),
            reimbursements_inr=auto_reimb + int(round(float(adj.get("reimbursements_inr", 0) or 0))),
            period=payload.period,
            stat_cfg=stat_cfg,
            employee=emp,
            declaration=tax_dec,
            overtime_inr=int(round(float(
                adj["overtime_inr"] if adj.get("overtime_inr") is not None
                else attendance_summary.get("approved_overtime_inr", 0) or 0
            ))),
            incentives_inr=int(round(float(adj.get("incentives_inr", 0) or 0))),
            advance_recovery_inr=adv_recovery_due,
            custom_deduction_overrides=adj.get("custom_deductions") or None,
            tds_override_inr=adj.get("tds_override_inr"),
        )

        payslip_id = existing_draft_id or str(uuid.uuid4())
        payslip_doc = {
            "id": payslip_id,
            "employee_id": emp_id,
            "salary_structure_id": structure["id"],
            "statutory_config_id": stat_cfg.get("id"),
            "statutory_snapshot": stat_cfg,
            "employee_snapshot": mask_employee_info(emp),
            "period": payload.period,
            "generated_at": datetime.now(timezone.utc),
            "generated_by": current_user["id"],
            **calc,
            "attendance_summary": attendance_summary,
            "reimbursement_claim_ids": reimb_ids,
            "advance_schedule_ids": adv_schedule_ids,
            "status": "draft",
            "is_locked": False,
            "approved_by": None,
            "approved_at": None,
            "paid_on": None,
            "payment_reference": None,
            "pdf_url": None,
            "audit_log": [{
                "action": "generated",
                "actor_id": current_user["id"],
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }],
        }
        if existing_draft_id:
            await payslips_col.update_one({"id": existing_draft_id}, {"$set": payslip_doc})
        else:
            await payslips_col.insert_one(payslip_doc)
        if reimb_ids:
            await db["reimbursement_claims"].update_many(
                {"id": {"$in": reimb_ids}},
                {"$set": {"payslip_id": payslip_id, "reimbursed_in_payslip_period": payload.period}},
            )
        created.append({"employee_id": emp_id, "payslip_id": payslip_id, "net_pay_inr": calc["net_pay_inr"]})

    if created:
        await log_payroll_audit("payslips_generated", "payslips", payload.period, current_user, {"count": len(created)})
        try:
            from routers.growth_pool import auto_sync_all_open_nrr_pools
            await auto_sync_all_open_nrr_pools(reason=f"Payslips generated for {payload.period}")
        except Exception:
            pass

    return {"created": created, "skipped": skipped, "count": len(created)}


async def auto_generate_monthly_payslips(period: Optional[str] = None) -> dict:
    import zoneinfo
    ist_now = datetime.now(zoneinfo.ZoneInfo("Asia/Kolkata"))
    target_period = period or ist_now.strftime("%Y-%m")
    stat_cfg = await get_statutory_config_for_period(target_period)

    generated_count = 0
    async for structure in salary_structures_col.find({"status": "active"}, {"_id": 0}):
        emp_id = structure.get("employee_id")
        if not emp_id:
            continue
        emp = await users_col.find_one({"id": emp_id, "status": "active"}, {"_id": 0, "password": 0})
        if not emp:
            continue
        existing = await payslips_col.find_one({"employee_id": emp_id, "period": target_period}, {"_id": 0, "id": 1})
        if existing:
            continue

        eff_struct = await get_effective_structure_for_period(emp_id, target_period) or structure
        attendance_summary, auto_reimb, reimb_ids = await _collect_period_attendance_and_extras(emp_id, target_period)
        due_adv_items = await advance_recovery_schedules_col.find(
            {"employee_id": emp_id, "due_period": target_period, "status": "pending"},
            {"_id": 0},
        ).to_list(20)
        adv_recovery_due = sum(int(it.get("amount_inr", 0) or 0) for it in due_adv_items)
        adv_schedule_ids = [it["id"] for it in due_adv_items]

        calc = compute_payslip_v2(
            eff_struct,
            attendance_summary,
            bonus_inr=0,
            reimbursements_inr=auto_reimb,
            period=target_period,
            stat_cfg=stat_cfg,
            employee=emp,
            advance_recovery_inr=adv_recovery_due,
        )
        payslip_id = str(uuid.uuid4())
        payslip_doc = {
            "id": payslip_id,
            "employee_id": emp_id,
            "salary_structure_id": eff_struct["id"],
            "statutory_config_id": stat_cfg.get("id"),
            "statutory_snapshot": stat_cfg,
            "employee_snapshot": mask_employee_info(emp),
            "period": target_period,
            "generated_at": datetime.now(timezone.utc),
            "generated_by": "system_auto_payroll",
            **calc,
            "attendance_summary": attendance_summary,
            "reimbursement_claim_ids": reimb_ids,
            "advance_schedule_ids": adv_schedule_ids,
            "status": "draft",
            "is_locked": False,
            "approved_by": None,
            "approved_at": None,
            "paid_on": None,
            "payment_reference": None,
            "pdf_url": None,
            "audit_log": [{
                "action": "auto_generated",
                "actor_id": "system_auto_payroll",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }],
        }
        await payslips_col.insert_one(payslip_doc)
        if reimb_ids:
            await db["reimbursement_claims"].update_many(
                {"id": {"$in": reimb_ids}},
                {"$set": {"payslip_id": payslip_id, "reimbursed_in_payslip_period": target_period}},
            )
        generated_count += 1

    try:
        from routers.growth_pool import auto_sync_all_open_nrr_pools
        await auto_sync_all_open_nrr_pools(reason=f"Auto-payroll run for {target_period}")
    except Exception:
        pass
    return {"period": target_period, "generated": generated_count}


@router.post("/payslips/{payslip_id}/recalculate")
async def recalculate_payslip(payslip_id: str, current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/admin only")
    p = await payslips_col.find_one({"id": payslip_id}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Payslip not found")
    if p.get("is_locked") or p.get("status") not in ("draft", "generated"):
        raise HTTPException(status_code=400, detail="Only unlocked draft payslips can be recalculated")

    emp = await users_col.find_one({"id": p["employee_id"]}, {"_id": 0, "password": 0}) or {"id": p["employee_id"]}
    structure = await get_effective_structure_for_period(p["employee_id"], p["period"]) or await salary_structures_col.find_one({"id": p.get("salary_structure_id")}, {"_id": 0})
    if not structure:
        raise HTTPException(status_code=404, detail="No active salary structure found for employee")

    stat_cfg = await get_statutory_config_for_period(p["period"])
    attendance_summary, auto_reimb, reimb_ids = await _collect_period_attendance_and_extras(
        p["employee_id"], p["period"], existing_draft_id=payslip_id
    )
    due_adv_items = await advance_recovery_schedules_col.find(
        {"employee_id": p["employee_id"], "due_period": p["period"], "status": "pending"},
        {"_id": 0},
    ).to_list(20)
    adv_recovery_due = sum(int(it.get("amount_inr", 0) or 0) for it in due_adv_items)
    adv_schedule_ids = [it["id"] for it in due_adv_items]

    earn_old = p.get("earnings") or {}
    calc = compute_payslip_v2(
        structure,
        attendance_summary,
        bonus_inr=int(earn_old.get("bonus", 0) or 0),
        reimbursements_inr=auto_reimb,
        period=p["period"],
        stat_cfg=stat_cfg,
        employee=emp,
        overtime_inr=int(earn_old.get("overtime", 0) or 0),
        incentives_inr=int(earn_old.get("incentives", 0) or 0),
        advance_recovery_inr=adv_recovery_due,
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    await payslips_col.update_one(
        {"id": payslip_id},
        {
            "$set": {
                "salary_structure_id": structure["id"],
                "statutory_config_id": stat_cfg.get("id"),
                "statutory_snapshot": stat_cfg,
                "employee_snapshot": mask_employee_info(emp),
                "attendance_summary": attendance_summary,
                "reimbursement_claim_ids": reimb_ids,
                "advance_schedule_ids": adv_schedule_ids,
                **calc,
            },
            "$push": {"audit_log": {"action": "recalculated", "actor_id": current_user["id"], "timestamp": now_iso}},
        },
    )
    await log_payroll_audit("payslip_recalculated", "payslip", payslip_id, current_user, {"net_pay_inr": calc["net_pay_inr"]})
    try:
        from routers.growth_pool import auto_sync_all_open_nrr_pools
        await auto_sync_all_open_nrr_pools(reason="Payslip recalculated")
    except Exception:
        pass
    updated = await payslips_col.find_one({"id": payslip_id}, {"_id": 0})
    return _serialize(updated)


@router.get("/payslips")
async def list_payslips(
    employee_id: Optional[str] = None,
    period: Optional[str] = None,
    status: Optional[str] = None,
    department: Optional[str] = None,
    designation: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    is_full = _is_manager_or_admin(current_user)
    reportee_ids = set() if is_full else await _direct_report_ids(current_user)
    allowed_ids = None if is_full else (reportee_ids | {current_user["id"]})

    q: dict = {}
    if employee_id == "me":
        q["employee_id"] = current_user["id"]
    elif employee_id:
        if not is_full and employee_id not in allowed_ids:
            raise HTTPException(status_code=403, detail="No access")
        q["employee_id"] = employee_id
    elif not is_full:
        q["employee_id"] = {"$in": list(allowed_ids)}

    if (department and department != "all") or (designation and designation != "all"):
        emp_filter: dict = {}
        if department and department != "all":
            emp_filter["department"] = {"$regex": f"^{department.strip()}$", "$options": "i"}
        if designation and designation != "all":
            emp_filter["designation"] = {"$regex": f"^{designation.strip()}$", "$options": "i"}
        matched_emps = await users_col.find(emp_filter, {"_id": 0, "id": 1}).to_list(1000)
        matched_ids = {e["id"] for e in matched_emps if e.get("id")}
        if not is_full:
            matched_ids &= allowed_ids
        if "employee_id" in q:
            if isinstance(q["employee_id"], str):
                if q["employee_id"] not in matched_ids:
                    return []
            else:
                q["employee_id"] = {"$in": list(matched_ids)}
        else:
            q["employee_id"] = {"$in": list(matched_ids)}

    if period:
        q["period"] = period
    if status:
        q["status"] = status
    items = []
    async for p in payslips_col.find(q, {"_id": 0}).sort("period", -1):
        items.append(_serialize(p))
    return items


@router.get("/employees/me/payslips")
async def my_payslips(current_user: dict = Depends(get_current_user)):
    items = []
    async for p in payslips_col.find({"employee_id": current_user["id"]}, {"_id": 0}).sort("period", -1):
        items.append(_serialize(p))
    return items


@router.get("/payslips/{payslip_id}")
async def get_payslip(payslip_id: str, current_user: dict = Depends(get_current_user)):
    p = await payslips_col.find_one({"id": payslip_id}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Payslip not found")
    if not await _can_view_employee_payslip(current_user, p.get("employee_id", "")):
        raise HTTPException(status_code=403, detail="No access")

    emp_snapshot = p.get("employee_snapshot")
    if not emp_snapshot:
        emp = await users_col.find_one({"id": p["employee_id"]}, {"_id": 0, "password": 0}) or {}
        emp_snapshot = mask_employee_info(emp)
    else:
        emp_snapshot = mask_employee_info(emp_snapshot)

    out = _serialize(p)
    out["employee_info"] = emp_snapshot
    out["period_label"] = format_period_label(out.get("period", ""))
    out["net_pay_words"] = inr_to_words(out.get("net_pay_inr", 0))
    return out


@router.get("/payslips/{payslip_id}/pdf")
async def download_payslip_pdf(payslip_id: str, current_user: dict = Depends(get_current_user)):
    p = await payslips_col.find_one({"id": payslip_id}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Payslip not found")
    if not await _can_view_employee_payslip(current_user, p.get("employee_id", "")):
        raise HTTPException(status_code=403, detail="No access")

    emp_raw = p.get("employee_snapshot") or await users_col.find_one({"id": p["employee_id"]}, {"_id": 0, "password": 0}) or {}
    emp_masked = mask_employee_info(emp_raw)
    company_info = ((p.get("statutory_snapshot") or {}).get("company_info")) or DEFAULT_STATUTORY_CONFIG["company_info"]
    serial = _serialize(p)
    pdf_bytes = generate_payslip_pdf_bytes(serial, emp_masked, company_info=company_info)
    fname_id = emp_masked.get("employee_id") or p.get("employee_id") or "emp"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="LEAMSS-Payslip-{p["period"]}-{fname_id}.pdf"'},
    )


@router.patch("/payslips/{payslip_id}/approve")
async def approve_payslip(payslip_id: str, current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/admin only")
    res = await payslips_col.update_one(
        {"id": payslip_id, "status": {"$in": ["draft", "generated"]}},
        {"$set": {
            "status": "approved",
            "is_locked": True,
            "approved_by": current_user["id"],
            "approved_at": datetime.now(timezone.utc),
        }, "$push": {"audit_log": {"action": "approved", "actor_id": current_user["id"], "timestamp": datetime.now(timezone.utc).isoformat()}}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Draft payslip not found")
    await log_payroll_audit("payslip_approved", "payslip", payslip_id, current_user)
    try:
        from routers.growth_pool import auto_sync_all_open_nrr_pools
        await auto_sync_all_open_nrr_pools(reason="Payslip approved")
    except Exception:
        pass
    return {"message": "Approved"}


class MarkPaid(BaseModel):
    payment_reference: str


@router.patch("/payslips/{payslip_id}/mark-paid")
async def mark_payslip_paid(payslip_id: str, payload: MarkPaid, current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/admin only")
    now_iso = datetime.now(timezone.utc).isoformat()
    res = await payslips_col.update_one(
        {"id": payslip_id, "status": "approved"},
        {"$set": {
            "status": "paid",
            "is_locked": True,
            "paid_at": now_iso,
            "paid_on": now_iso,
            "paid_by": current_user.get("id"),
            "paid_by_name": current_user.get("name") or current_user.get("email"),
            "payment_reference": payload.payment_reference.strip(),
        }, "$push": {"audit_log": {"action": "marked_paid", "actor_id": current_user["id"], "actor_name": current_user.get("name"), "payment_reference": payload.payment_reference.strip(), "timestamp": now_iso}}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Approved payslip not found")
    paid_doc = await payslips_col.find_one({"id": payslip_id}, {"_id": 0, "reimbursement_claim_ids": 1, "period": 1})
    claim_ids = (paid_doc or {}).get("reimbursement_claim_ids") or []
    if claim_ids:
        await db["reimbursement_claims"].update_many(
            {"id": {"$in": claim_ids}},
            {"$set": {
                "status": "reimbursed",
                "payslip_id": payslip_id,
                "reimbursed_in_payslip_period": paid_doc.get("period"),
                "updated_at": datetime.now(timezone.utc),
            }},
        )
    await log_payroll_audit("payslip_marked_paid", "payslip", payslip_id, current_user, {"payment_reference": payload.payment_reference.strip()})
    try:
        from routers.growth_pool import auto_sync_all_open_nrr_pools
        await auto_sync_all_open_nrr_pools(reason="Payslip marked paid")
    except Exception:
        pass
    return {"message": "Marked paid", "paid_at": now_iso, "paid_by": current_user.get("id")}


# Mount enterprise Policy 8 router (`/api/payroll/*`)
router.include_router(enterprise_router)
