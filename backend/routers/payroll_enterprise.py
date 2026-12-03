"""LEAMSS Enterprise Payroll, Policy 8, Statutory Compliance, Advances, Benefits, Revisions & Reports Router."""
import uuid
import calendar
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from core.auth import get_current_user
from core.database import (
    db,
    users_col,
    salary_structures_col,
    payslips_col,
    statutory_configs_col,
    monthly_payroll_runs_col,
    payroll_adjustments_col,
    salary_advances_col,
    advance_recovery_schedules_col,
    salary_revisions_col,
    tax_declarations_col,
    company_benefits_col,
    policy_versions_col,
    payroll_audit_logs_col,
)
from core.payroll_engine import (
    DEFAULT_STATUTORY_CONFIG,
    DEFAULT_COMPANY_BENEFITS,
    DEFAULT_POLICY_8_SECTIONS,
    mask_pan,
    mask_uan,
    mask_bank_account,
    format_period_label,
    fmt_inr,
    upcoming_payroll_date,
    evaluate_wage_code_50_pct,
    calculate_income_tax_annual,
    compute_structure_summary,
    compute_payslip_v2,
    compute_gratuity_estimate,
    compute_statutory_bonus_estimate,
    export_tabular_excel,
    export_tabular_pdf,
    generate_payslip_pdf_bytes,
)

enterprise_router = APIRouter(prefix="/payroll", tags=["Payroll Enterprise"])

RUN_TRANSITIONS = {
    "draft": "calculated",
    "calculated": "hr_reviewed",
    "hr_reviewed": "admin_approved",
    "admin_approved": "finalised",
    "finalised": "payslips_generated",
    "payslips_generated": "processing_payment",
    "processing_payment": "paid",
}


def _is_hr_or_admin(user: dict) -> bool:
    role = (user.get("role") or "").lower()
    rbac = (user.get("rbac_role") or "").lower()
    perms = user.get("permissions") or []
    if role == "admin" or "*" in perms or "payroll.manage" in perms:
        return True
    return any(k in rbac for k in ["admin", "owner", "head", "hr", "account"])


def _is_admin_owner(user: dict) -> bool:
    role = (user.get("role") or "").lower()
    rbac = (user.get("rbac_role") or "").lower()
    perms = user.get("permissions") or []
    if role == "admin" or "*" in perms:
        return True
    return any(k in rbac for k in ["admin", "owner"])


def _serialize(doc: Optional[dict]) -> Optional[dict]:
    if not doc:
        return None
    out = dict(doc)
    out.pop("_id", None)
    for k, v in list(out.items()):
        if isinstance(v, datetime):
            out[k] = v.isoformat()
    return out


async def log_payroll_audit(
    action: str,
    entity_type: str,
    entity_id: str,
    actor: dict,
    details: Optional[dict] = None,
) -> None:
    await payroll_audit_logs_col.insert_one({
        "id": str(uuid.uuid4()),
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "actor_id": actor.get("id"),
        "actor_name": actor.get("name") or actor.get("email"),
        "actor_role": actor.get("rbac_role") or actor.get("role"),
        "details": details or {},
        "created_at": datetime.now(timezone.utc),
    })


async def get_statutory_config_for_period(period: Optional[str] = None) -> Dict[str, Any]:
    """Ensure default config exists; return latest active config with `effective_from <= period_end`."""
    count = await statutory_configs_col.count_documents({})
    if count == 0:
        seed = dict(DEFAULT_STATUTORY_CONFIG)
        seed["created_at"] = datetime.now(timezone.utc)
        seed["created_by"] = "system"
        await statutory_configs_col.insert_one(seed)

    if period and len(period) >= 7 and period[4] == "-":
        py, pm = int(period[:4]), int(period[5:7])
        last_day = calendar.monthrange(py, pm)[1]
        ref_date = f"{py:04d}-{pm:02d}-{last_day:02d}"
    else:
        ref_date = datetime.now(timezone.utc).date().isoformat()

    cfg = await statutory_configs_col.find_one(
        {"status": {"$ne": "superseded"}, "effective_from": {"$lte": ref_date}},
        {"_id": 0},
        sort=[("effective_from", -1), ("version", -1)],
    )
    if cfg:
        return _serialize(cfg)

    cfg = await statutory_configs_col.find_one(
        {"status": {"$ne": "superseded"}},
        {"_id": 0},
        sort=[("effective_from", 1), ("version", -1)],
    )
    return _serialize(cfg) if cfg else dict(DEFAULT_STATUTORY_CONFIG)


async def get_effective_structure_for_period(emp_id: str, period: Optional[str] = None) -> Optional[dict]:
    """Return employee's salary structure valid for `period`, respecting future effective dates."""
    if period and len(period) >= 7 and period[4] == "-":
        py, pm = int(period[:4]), int(period[5:7])
        last_day = calendar.monthrange(py, pm)[1]
        p_start = f"{py:04d}-{pm:02d}-01"
        p_end = f"{py:04d}-{pm:02d}-{last_day:02d}"
        s = await salary_structures_col.find_one(
            {
                "employee_id": emp_id,
                "status": {"$in": ["active", "superseded", "scheduled"]},
                "effective_from": {"$lte": p_end},
                "$or": [{"effective_until": None}, {"effective_until": {"$exists": False}}, {"effective_until": {"$gt": p_start}}],
            },
            {"_id": 0},
            sort=[("effective_from", -1), ("created_at", -1)],
        )
        if s:
            return s
    return await salary_structures_col.find_one(
        {"employee_id": emp_id, "status": "active"},
        {"_id": 0},
        sort=[("effective_from", -1), ("created_at", -1)],
    )


def mask_employee_info(emp: Optional[dict]) -> dict:
    if not emp:
        return {}
    return {
        "id": emp.get("id") or emp.get("employee_id"),
        "employee_id": emp.get("employee_id") or emp.get("id"),
        "name": emp.get("name") or emp.get("email"),
        "email": emp.get("email"),
        "department": emp.get("department") or "—",
        "designation": emp.get("designation") or "—",
        "employment_type": emp.get("employment_type") or "full_time",
        "date_of_joining": str(emp.get("date_of_joining") or "")[:10] or None,
        "date_of_leaving": str(emp.get("date_of_leaving") or emp.get("last_working_date") or "")[:10] or None,
        "pan_number": mask_pan(emp.get("pan_number")),
        "uan_number": mask_uan(emp.get("uan_number")),
        "bank_account_no": mask_bank_account(emp.get("bank_account_no")),
        "bank_name": emp.get("bank_name") or "—",
    }


def current_fy_label(ref_date: Optional[date] = None) -> str:
    d = ref_date or datetime.now(timezone.utc).date()
    start_year = d.year if d.month >= 4 else d.year - 1
    return f"{start_year}-{str(start_year + 1)[-2:]}"


def fy_periods(fy: str) -> List[str]:
    start_year = int(fy.split("-")[0])
    months = [(start_year, m) for m in range(4, 13)] + [(start_year + 1, m) for m in range(1, 4)]
    return [f"{y:04d}-{m:02d}" for y, m in months]


async def ensure_benefits_seeded() -> None:
    if await company_benefits_col.count_documents({}) == 0:
        for b in DEFAULT_COMPANY_BENEFITS:
            doc = dict(b)
            doc["updated_at"] = datetime.now(timezone.utc)
            await company_benefits_col.insert_one(doc)


async def ensure_policy8_seeded() -> None:
    if await policy_versions_col.count_documents({"policy_key": "policy_8"}) == 0:
        await policy_versions_col.insert_one({
            "id": "policy8-v1",
            "policy_key": "policy_8",
            "version_number": 1,
            "version_label": "v1.0",
            "title": "Policy 8 — LEAMSS Payroll, Statutory Benefits & Compensation Governance",
            "sections": DEFAULT_POLICY_8_SECTIONS,
            "status": "published",
            "change_notes": "Initial published Policy 8 baseline",
            "published_at": datetime.now(timezone.utc),
            "published_by": "system",
            "published_by_name": "System Seed",
            "updated_at": datetime.now(timezone.utc),
            "updated_by_name": "System Seed",
        })


# ════════════════════════════════════════════════════
# 1. ADMIN PAYROLL DASHBOARD & EMPLOYEE SELF SUMMARY
# ════════════════════════════════════════════════════

@enterprise_router.get("/dashboard")
async def admin_payroll_dashboard(
    period: Optional[str] = None,
    month: Optional[str] = None,
    year: Optional[str] = None,
    department: Optional[str] = None,
    designation: Optional[str] = None,
    employee_id: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    is_full = _is_hr_or_admin(current_user)
    mgr_refs = [
        str(x).strip()
        for x in (current_user.get("id"), current_user.get("employee_id"), current_user.get("email"))
        if x and str(x).strip()
    ]
    mgr_refs = list(dict.fromkeys(mgr_refs + [r.lower() for r in mgr_refs]))
    reportees = [] if is_full else await users_col.find(
        {"$or": [{"reports_to": {"$in": mgr_refs}}, {"reporting_manager_id": {"$in": mgr_refs}}]},
        {"_id": 0, "id": 1},
    ).to_list(500)
    if not is_full and not reportees:
        raise HTTPException(status_code=403, detail="HR/Admin or Reporting Manager only")
    allowed_ids = None if is_full else ({r["id"] for r in reportees if r.get("id")} | {current_user["id"]})

    target_period = period
    if not target_period and year and month:
        target_period = f"{int(year):04d}-{int(month):02d}"

    emp_query: Dict[str, Any] = {"role": {"$ne": "client"}}
    if allowed_ids is not None:
        emp_query["id"] = {"$in": list(allowed_ids)}
    emps = await users_col.find(emp_query, {"_id": 0, "password": 0}).to_list(500)
    emp_map = {e.get("id"): e for e in emps}

    filtered_emp_ids = set()
    all_depts = sorted({e.get("department") for e in emps if e.get("department")})
    all_desigs = sorted({e.get("designation") for e in emps if e.get("designation")})
    for e in emps:
        eid = e.get("id")
        if department and department != "all" and (e.get("department") or "").lower() != department.lower():
            continue
        if designation and designation != "all" and (e.get("designation") or "").lower() != designation.lower():
            continue
        if employee_id and employee_id != "all" and eid != employee_id:
            continue
        filtered_emp_ids.add(eid)

    active_structures = await salary_structures_col.find({"status": "active"}, {"_id": 0}).to_list(500)
    payroll_emp_ids = {s["employee_id"] for s in active_structures if s.get("employee_id") in filtered_emp_ids}

    ps_query: Dict[str, Any] = {}
    if target_period:
        ps_query["period"] = target_period
    elif year and year != "all":
        ps_query["period"] = {"$regex": f"^{int(year):04d}-"}
    if allowed_ids is not None or department or designation or (employee_id and employee_id != "all"):
        ps_query["employee_id"] = {"$in": list(filtered_emp_ids)}

    payslips = await payslips_col.find(ps_query, {"_id": 0}).to_list(2000)

    total_gross = sum(int(p.get("gross_inr", 0) or 0) for p in payslips)
    total_net = sum(int(p.get("net_pay_inr", 0) or 0) for p in payslips)
    total_stat_ded = sum(
        int((p.get("deductions") or {}).get("pf_employee", 0) or 0)
        + int((p.get("deductions") or {}).get("esi_employee", 0) or 0)
        + int((p.get("deductions") or {}).get("professional_tax", 0) or 0)
        + int((p.get("deductions") or {}).get("tds", 0) or 0)
        for p in payslips
    )
    total_employer_stat = sum(int(p.get("pf_employer_inr", 0) or 0) + int(p.get("esi_employer_inr", 0) or 0) for p in payslips)

    pending_statuses = {"draft", "generated", "calculated", "hr_reviewed"}
    pending_count = sum(1 for p in payslips if p.get("status") in pending_statuses)
    processed_count = sum(1 for p in payslips if p.get("status") in {"approved", "paid", "finalised", "payslips_generated"})
    paid_count = sum(1 for p in payslips if p.get("status") == "paid")

    current_run = None
    if target_period:
        current_run = _serialize(await monthly_payroll_runs_col.find_one({"period": target_period}, {"_id": 0}))

    # Department-wise and Designation-wise Payroll Aggregations
    effective_period = target_period or datetime.now(timezone.utc).strftime("%Y-%m")
    active_stat_cfg = await get_statutory_config_for_period(effective_period)
    dept_summary_map: Dict[str, Dict[str, Any]] = {}
    desig_summary_map: Dict[str, Dict[str, Any]] = {}
    struct_by_emp = {s["employee_id"]: s for s in active_structures}

    if payslips:
        for p in payslips:
            emp = emp_map.get(p.get("employee_id")) or {}
            dept = emp.get("department") or "Unassigned"
            desig = emp.get("designation") or "Unassigned"
            d = p.get("deductions") or {}
            empr = int(p.get("pf_employer_inr", 0) or 0) + int(p.get("esi_employer_inr", 0) or 0)
            for key, bucket_map in [(dept, dept_summary_map), (desig, desig_summary_map)]:
                b = bucket_map.setdefault(key, {
                    "key": key, "label": key, "department": dept, "employees": set(),
                    "gross_inr": 0, "deductions_inr": 0, "pf_employee_inr": 0, "esi_employee_inr": 0,
                    "pt_inr": 0, "tds_inr": 0, "net_pay_inr": 0, "employer_stat_inr": 0,
                })
                b["employees"].add(p.get("employee_id"))
                b["gross_inr"] += int(p.get("gross_inr", 0) or 0)
                b["deductions_inr"] += int(p.get("total_deductions_inr", 0) or 0)
                b["pf_employee_inr"] += int(d.get("pf_employee", 0) or 0)
                b["esi_employee_inr"] += int(d.get("esi_employee", 0) or 0)
                b["pt_inr"] += int(d.get("professional_tax", 0) or 0)
                b["tds_inr"] += int(d.get("tds", 0) or 0)
                b["net_pay_inr"] += int(p.get("net_pay_inr", 0) or 0)
                b["employer_stat_inr"] += empr
    else:
        for eid in payroll_emp_ids:
            emp = emp_map.get(eid) or {}
            st = struct_by_emp.get(eid) or {}
            live_sum = compute_structure_summary(
                st.get("components") or {},
                st.get("deductions") or {},
                period=effective_period,
                stat_cfg=active_stat_cfg,
                gender=emp.get("gender"),
            )
            dept = emp.get("department") or "Unassigned"
            desig = emp.get("designation") or "Unassigned"
            empr = int(live_sum.get("pf_employer_monthly_inr", 0) or 0) + int(live_sum.get("esi_employer_monthly_inr", 0) or 0)
            for key, bucket_map in [(dept, dept_summary_map), (desig, desig_summary_map)]:
                b = bucket_map.setdefault(key, {
                    "key": key, "label": key, "department": dept, "employees": set(),
                    "gross_inr": 0, "deductions_inr": 0, "pf_employee_inr": 0, "esi_employee_inr": 0,
                    "pt_inr": 0, "tds_inr": 0, "net_pay_inr": 0, "employer_stat_inr": 0,
                })
                b["employees"].add(eid)
                b["gross_inr"] += int(live_sum.get("gross_monthly_inr", 0) or 0)
                b["deductions_inr"] += int(live_sum.get("total_deductions_monthly_inr", 0) or 0)
                b["pf_employee_inr"] += int(live_sum.get("pf_employee_monthly_inr", 0) or 0)
                b["esi_employee_inr"] += int(live_sum.get("esi_employee_monthly_inr", 0) or 0)
                b["pt_inr"] += int(live_sum.get("professional_tax_inr", 0) or 0)
                b["tds_inr"] += int(live_sum.get("tds_monthly_inr", 0) or 0)
                b["net_pay_inr"] += int(live_sum.get("net_in_hand_monthly_inr", live_sum.get("gross_monthly_inr", 0)) or 0)
                b["employer_stat_inr"] += empr

    dept_summary = sorted(
        [{**v, "headcount": len(v["employees"]), "employees": len(v["employees"])} for v in dept_summary_map.values()],
        key=lambda x: -x["gross_inr"],
    )
    desig_summary = sorted(
        [{**v, "headcount": len(v["employees"]), "employees": len(v["employees"])} for v in desig_summary_map.values()],
        key=lambda x: -x["gross_inr"],
    )

    return {
        "period": target_period,
        "active_statutory_config": active_stat_cfg,
        "total_employees_on_payroll": len(payroll_emp_ids),
        "total_payslips": len(payslips),
        "total_monthly_gross_inr": total_gross,
        "total_net_payable_inr": total_net,
        "total_statutory_deductions_inr": total_stat_ded,
        "total_employer_statutory_inr": total_employer_stat,
        "payroll_pending_approval": pending_count,
        "payroll_processed": processed_count,
        "payroll_paid": paid_count,
        "payment_status": (
            current_run.get("workflow_stage") if current_run
            else ("paid" if payslips and paid_count == len(payslips) else "pending" if payslips else "not_initiated")
        ),
        "upcoming_payroll": upcoming_payroll_date(),
        "current_run": current_run,
        "department_summary": dept_summary,
        "designation_summary": desig_summary,
        "filter_options": {
            "departments": all_depts,
            "designations": all_desigs,
            "employees": [{"id": e["id"], "name": e.get("name") or e.get("email"), "department": e.get("department"), "designation": e.get("designation")} for e in emps if e.get("status") == "active"],
        },
        "payslip_rows_preview": [
            {
                **_serialize(p),
                "employee_name": (emp_map.get(p.get("employee_id")) or {}).get("name") or p.get("employee_id"),
                "department": (emp_map.get(p.get("employee_id")) or {}).get("department") or "—",
                "designation": (emp_map.get(p.get("employee_id")) or {}).get("designation") or "—",
            }
            for p in payslips[:200]
        ],
    }


@enterprise_router.get("/my-summary")
async def my_salary_portal_summary(current_user: dict = Depends(get_current_user)):
    """Employee self-service complete Salary & Benefits portal data (strictly own user)."""
    emp_id = current_user["id"]
    emp = await users_col.find_one({"id": emp_id}, {"_id": 0, "password": 0}) or current_user
    stat_cfg = await get_statutory_config_for_period()
    struct = await get_effective_structure_for_period(emp_id)
    fy = current_fy_label()
    tax_dec = await tax_declarations_col.find_one({"employee_id": emp_id, "financial_year": fy}, {"_id": 0})

    struct_summary = None
    if struct:
        struct_summary = compute_structure_summary(
            struct.get("components") or {},
            struct.get("deductions") or {},
            stat_cfg=stat_cfg,
            declaration=tax_dec,
            gender=emp.get("gender"),
        )

    await ensure_benefits_seeded()
    benefits = await company_benefits_col.find({"available": True}, {"_id": 0}).to_list(50)

    await ensure_policy8_seeded()
    policy = await policy_versions_col.find_one(
        {"policy_key": "policy_8", "status": "published"},
        {"_id": 0},
        sort=[("version_number", -1)],
    )

    revisions = await salary_revisions_col.find({"employee_id": emp_id}, {"_id": 0}).sort("effective_date", -1).to_list(50)
    advances = await salary_advances_col.find({"employee_id": emp_id}, {"_id": 0}).sort("created_at", -1).to_list(25)
    schedules = await advance_recovery_schedules_col.find({"employee_id": emp_id}, {"_id": 0}).sort([("due_period", 1)]).to_list(100)

    gratuity = compute_gratuity_estimate(emp, struct, stat_cfg=stat_cfg)

    return {
        "employee": mask_employee_info(emp),
        "salary_structure": _serialize(struct),
        "structure_summary": struct_summary,
        "tax_declaration": _serialize(tax_dec),
        "financial_year": fy,
        "benefits": [_serialize(b) for b in benefits],
        "policy8_published": _serialize(policy),
        "revisions": [_serialize(r) for r in revisions],
        "advances": [_serialize(a) for a in advances],
        "advance_schedules": [_serialize(sc) for sc in schedules],
        "gratuity_estimate": gratuity,
        "upcoming_payroll": upcoming_payroll_date(),
    }


# ════════════════════════════════════════════════════
# 2. STATUTORY SETTINGS MODULE (EFFECTIVE-DATED)
# ════════════════════════════════════════════════════

class StatutorySettingsPayload(BaseModel):
    effective_from: str
    financial_year: str = "2025-26"
    working_day_basis: str = "calendar_days"
    wage_code_50_rule_enabled: bool = True
    wage_code_min_pct: float = 50.0
    max_deduction_cap_pct: float = 50.0
    company_info: Dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_STATUTORY_CONFIG["company_info"]))
    pf: Dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_STATUTORY_CONFIG["pf"]))
    esi: Dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_STATUTORY_CONFIG["esi"]))
    professional_tax: Dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_STATUTORY_CONFIG["professional_tax"]))
    income_tax: Dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_STATUTORY_CONFIG["income_tax"]))
    gratuity: Dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_STATUTORY_CONFIG["gratuity"]))
    statutory_bonus: Dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_STATUTORY_CONFIG["statutory_bonus"]))
    advance_policy: Dict[str, Any] = Field(default_factory=lambda: dict(DEFAULT_STATUTORY_CONFIG["advance_policy"]))


@enterprise_router.get("/statutory-settings")
async def get_active_statutory_settings(
    period: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    cfg = await get_statutory_config_for_period(period)
    return cfg


@enterprise_router.get("/statutory-settings/history")
async def list_statutory_settings_history(current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    await get_statutory_config_for_period()
    items = await statutory_configs_col.find({}, {"_id": 0}).sort([("effective_from", -1), ("version", -1)]).to_list(100)
    return [_serialize(i) for i in items]


@enterprise_router.post("/statutory-settings")
async def create_statutory_settings_version(
    payload: StatutorySettingsPayload,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    eff_from = (payload.effective_from or "").strip()[:10]
    if len(eff_from) < 10:
        raise HTTPException(status_code=400, detail="effective_from must be YYYY-MM-DD")

    latest = await statutory_configs_col.find_one({}, {"_id": 0, "version": 1}, sort=[("version", -1)])
    next_ver = int((latest or {}).get("version", 0)) + 1
    now = datetime.now(timezone.utc)

    # Ensure backdated or same-date versions cleanly supersede any existing active versions on/after eff_from
    await statutory_configs_col.update_many(
        {"status": {"$ne": "superseded"}, "effective_from": {"$gte": eff_from}},
        {"$set": {"status": "superseded", "superseded_by_version": next_ver, "updated_at": now}},
    )

    doc_data = payload.model_dump()
    doc_data["effective_from"] = eff_from
    doc = {
        "id": str(uuid.uuid4()),
        "version": next_ver,
        "status": "active",
        **doc_data,
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name") or current_user.get("email"),
        "created_at": now,
    }
    await statutory_configs_col.insert_one(doc)

    # Refresh cached summary fields on active salary structures if this rule is effective now
    today_iso = now.date().isoformat()
    if eff_from <= today_iso:
        current_period = today_iso[:7]
        active_now_cfg = await get_statutory_config_for_period(current_period)
        active_structs = await salary_structures_col.find({"status": "active"}).to_list(1000)
        if active_structs:
            emp_ids = [s.get("employee_id") for s in active_structs if s.get("employee_id")]
            emp_genders = {}
            async for u in users_col.find({"id": {"$in": emp_ids}}, {"_id": 0, "id": 1, "gender": 1}):
                emp_genders[u["id"]] = u.get("gender")
            for s in active_structs:
                recalc = compute_structure_summary(
                    s.get("components") or {},
                    s.get("deductions") or {},
                    period=current_period,
                    stat_cfg=active_now_cfg,
                    gender=emp_genders.get(s.get("employee_id")),
                )
                await salary_structures_col.update_one(
                    {"id": s["id"]},
                    {"$set": {**recalc, "updated_at": now}},
                )

    await log_payroll_audit("statutory_settings_updated", "statutory_configuration", doc["id"], current_user, {
        "version": next_ver,
        "effective_from": eff_from,
        "financial_year": payload.financial_year,
    })
    return _serialize(doc)


# ════════════════════════════════════════════════════
# 3. 8-STAGE MONTHLY PAYROLL WORKFLOW & LOCKING
# ════════════════════════════════════════════════════

class InitiatePayrollRunPayload(BaseModel):
    period: str  # YYYY-MM
    employee_ids: Optional[List[str]] = None
    adjustments: Dict[str, Dict[str, Any]] = Field(default_factory=dict)


class TransitionPayrollRunPayload(BaseModel):
    target_stage: str
    remarks: Optional[str] = ""
    payment_reference: Optional[str] = ""


class LockedPayslipAdjustmentPayload(BaseModel):
    adjustment_type: str = "adjustment"  # adjustment | reversal
    direction: str = "credit"  # credit | debit
    component: str = "Special Allowance / Arrears"
    amount_inr: int
    reason: str


@enterprise_router.get("/runs")
async def list_payroll_runs(
    year: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    q: Dict[str, Any] = {}
    if year and year != "all":
        q["period"] = {"$regex": f"^{int(year):04d}-"}
    runs = await monthly_payroll_runs_col.find(q, {"_id": 0}).sort("period", -1).to_list(100)
    return [_serialize(r) for r in runs]


@enterprise_router.post("/runs/initiate")
async def initiate_and_calculate_payroll_run(
    payload: InitiatePayrollRunPayload,
    current_user: dict = Depends(get_current_user),
):
    """Creates or recalculates Monthly Payroll Run (Draft -> Calculated), computing all
    eligible employees server-side using active structures, attendance, LWP, DOJ/LWD,
    approved reimbursements, due salary advance installments, tax declarations & Policy 8 caps."""
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    if len(payload.period) != 7 or payload.period[4] != "-":
        raise HTTPException(status_code=400, detail="period must be YYYY-MM")

    existing_run = await monthly_payroll_runs_col.find_one({"period": payload.period}, {"_id": 0})
    if existing_run and existing_run.get("is_locked"):
        raise HTTPException(status_code=400, detail=f"Payroll run for {payload.period} is locked ({existing_run.get('workflow_stage')}). Use Adjustment/Reversal workflow.")

    from routers.payroll import _collect_period_attendance_and_extras

    stat_cfg = await get_statutory_config_for_period(payload.period)
    emp_q: Dict[str, Any] = {"role": {"$ne": "client"}, "status": "active"}
    if payload.employee_ids:
        emp_q["id"] = {"$in": payload.employee_ids}
    employees = await users_col.find(emp_q, {"_id": 0, "password": 0}).to_list(500)

    fy_year = current_fy_label(date(int(payload.period[:4]), int(payload.period[5:7]), 1))
    run_id = (existing_run or {}).get("id") or str(uuid.uuid4())
    calculated_payslips = []
    warnings = []
    skipped = []

    for emp in employees:
        eid = emp.get("id")
        if not eid:
            continue
        struct = await get_effective_structure_for_period(eid, payload.period)
        if not struct:
            skipped.append({"employee_id": eid, "name": emp.get("name") or emp.get("email"), "reason": "No effective salary structure"})
            continue

        existing_ps = await payslips_col.find_one({"employee_id": eid, "period": payload.period}, {"_id": 0})
        if existing_ps and existing_ps.get("is_locked"):
            skipped.append({"employee_id": eid, "name": emp.get("name"), "reason": f"Locked ({existing_ps.get('status')})"})
            continue

        existing_draft_id = existing_ps["id"] if existing_ps else None
        att_summary, auto_reimb, reimb_ids = await _collect_period_attendance_and_extras(
            eid, payload.period, existing_draft_id=existing_draft_id
        )

        # Pull due salary advance recovery schedule for this employee + period
        due_adv_items = await advance_recovery_schedules_col.find(
            {"employee_id": eid, "due_period": payload.period, "status": "pending"},
            {"_id": 0},
        ).to_list(20)
        adv_recovery_due = sum(int(it.get("amount_inr", 0) or 0) for it in due_adv_items)
        adv_schedule_ids = [it["id"] for it in due_adv_items]

        # Pull employee tax declaration
        tax_dec = await tax_declarations_col.find_one(
            {"employee_id": eid, "financial_year": fy_year, "status": {"$in": ["approved", "submitted"]}},
            {"_id": 0},
        )

        adj = (payload.adjustments or {}).get(eid) or {}
        if adj.get("lwp_days_override") is not None:
            att_summary["lwp_days"] = max(0.0, float(adj["lwp_days_override"]))

        calc = compute_payslip_v2(
            struct,
            att_summary,
            bonus_inr=int(round(float(adj.get("bonus_inr", 0) or 0))),
            reimbursements_inr=auto_reimb + int(round(float(adj.get("reimbursements_inr", 0) or 0))),
            period=payload.period,
            stat_cfg=stat_cfg,
            employee=emp,
            declaration=tax_dec,
            overtime_inr=int(round(float(adj.get("overtime_inr", 0) or 0))),
            incentives_inr=int(round(float(adj.get("incentives_inr", 0) or 0))),
            advance_recovery_inr=adv_recovery_due,
            custom_deduction_overrides=adj.get("custom_deductions"),
            tds_override_inr=adj.get("tds_override_inr"),
        )

        if not calc["wage_code_50_check"]["compliant"]:
            warnings.append({
                "employee_id": eid,
                "name": emp.get("name"),
                "type": "policy_8_2_wage_rule",
                "message": f"Core wage share is {calc['wage_code_50_check']['core_wage_pct']}% (<50%). Added ₹{calc['wage_code_50_check']['excess_allowance_inr']} back to statutory base.",
            })
        if calc["deductions"]["deduction_cap_applied"]:
            warnings.append({
                "employee_id": eid,
                "name": emp.get("name"),
                "type": "policy_8_4_deduction_cap",
                "message": f"50% deduction limit triggered. Excess ₹{calc['deductions']['excess_recovery_deferred']} deferred.",
            })

        ps_id = existing_draft_id or str(uuid.uuid4())
        ps_doc = {
            "id": ps_id,
            "payroll_run_id": run_id,
            "employee_id": eid,
            "salary_structure_id": struct["id"],
            "statutory_config_id": stat_cfg.get("id"),
            "statutory_snapshot": stat_cfg,
            "employee_snapshot": mask_employee_info(emp),
            "period": payload.period,
            "generated_at": datetime.now(timezone.utc),
            "generated_by": current_user["id"],
            **calc,
            "attendance_summary": att_summary,
            "reimbursement_claim_ids": reimb_ids,
            "advance_schedule_ids": adv_schedule_ids,
            "status": "draft",
            "is_locked": False,
            "approved_by": None,
            "approved_at": None,
            "paid_on": None,
            "payment_reference": None,
            "audit_log": (existing_ps or {}).get("audit_log", []) + [{
                "action": "calculated_in_run",
                "actor_id": current_user["id"],
                "actor_name": current_user.get("name"),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }],
        }
        if existing_draft_id:
            await payslips_col.update_one({"id": existing_draft_id}, {"$set": ps_doc})
        else:
            await payslips_col.insert_one(ps_doc)
        calculated_payslips.append(ps_doc)

    tot_gross = sum(p["gross_inr"] for p in calculated_payslips)
    tot_ded = sum(p["total_deductions_inr"] for p in calculated_payslips)
    tot_net = sum(p["net_pay_inr"] for p in calculated_payslips)
    tot_empr = sum(p["pf_employer_inr"] + p["esi_employer_inr"] for p in calculated_payslips)

    now = datetime.now(timezone.utc)
    run_doc = {
        "id": run_id,
        "period": payload.period,
        "period_label": format_period_label(payload.period),
        "workflow_stage": "calculated",
        "is_locked": False,
        "statutory_config_id": stat_cfg.get("id"),
        "employee_count": len(calculated_payslips),
        "total_gross_inr": tot_gross,
        "total_deductions_inr": tot_ded,
        "total_net_inr": tot_net,
        "total_employer_contributions_inr": tot_empr,
        "warnings": warnings,
        "skipped": skipped,
        "calculated_by": current_user["id"],
        "calculated_at": now.isoformat(),
        "updated_at": now,
        "workflow_history": (existing_run or {}).get("workflow_history", []) + [{
            "stage": "calculated",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "timestamp": now.isoformat(),
            "note": f"Calculated {len(calculated_payslips)} employees ({len(warnings)} warnings)",
        }],
    }
    await monthly_payroll_runs_col.update_one({"period": payload.period}, {"$set": run_doc}, upsert=True)
    await log_payroll_audit("payroll_run_calculated", "monthly_payroll_run", run_id, current_user, {
        "period": payload.period, "employee_count": len(calculated_payslips), "total_net_inr": tot_net
    })
    return _serialize(run_doc)


@enterprise_router.patch("/runs/{run_id}/transition")
async def transition_payroll_run(
    run_id: str,
    payload: TransitionPayrollRunPayload,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")

    run = await monthly_payroll_runs_col.find_one({"id": run_id}, {"_id": 0})
    if not run:
        raise HTTPException(status_code=404, detail="Payroll run not found")

    cur_stage = run.get("workflow_stage", "draft")
    expected_next = RUN_TRANSITIONS.get(cur_stage)
    target = payload.target_stage
    if target != expected_next:
        raise HTTPException(status_code=400, detail=f"Invalid workflow transition '{cur_stage}' -> '{target}'. Expected '{expected_next}'.")

    if target in ("admin_approved", "finalised") and not _is_admin_owner(current_user):
        raise HTTPException(status_code=403, detail="Admin approval required for this stage")

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    updates: Dict[str, Any] = {"workflow_stage": target, "updated_at": now}
    period = run["period"]

    if target == "hr_reviewed":
        updates["hr_reviewed_by"] = current_user["id"]
        updates["hr_reviewed_at"] = now_iso
    elif target == "admin_approved":
        updates["admin_approved_by"] = current_user["id"]
        updates["admin_approved_at"] = now_iso
    elif target == "finalised":
        updates["is_locked"] = True
        updates["finalised_by"] = current_user["id"]
        updates["finalised_at"] = now_iso
        await payslips_col.update_many(
            {"period": period},
            {"$set": {"is_locked": True, "approved_by": current_user["id"], "approved_at": now}},
        )
    elif target == "payslips_generated":
        updates["is_locked"] = True
        updates["payslips_published_at"] = now_iso
        await payslips_col.update_many(
            {"period": period, "status": {"$in": ["draft", "generated"]}},
            {"$set": {
                "status": "approved",
                "is_locked": True,
                "approved_by": current_user["id"],
                "approved_at": now,
                "payslip_published": True,
            }},
        )
    elif target == "processing_payment":
        updates["payment_processing_started_at"] = now_iso
        updates["payment_batch_ref"] = (payload.payment_reference or f"LEAMSS-{period}").strip()
    elif target == "paid":
        ref_prefix = (payload.payment_reference or "").strip()
        if not ref_prefix:
            raise HTTPException(status_code=400, detail="Payment batch reference / UTR is required to mark Paid")
        updates["paid_at"] = now_iso
        updates["paid_by"] = current_user["id"]
        updates["payment_reference"] = ref_prefix
        await payslips_col.update_many(
            {"period": period, "status": {"$in": ["approved", "payslips_generated"]}},
            {"$set": {
                "status": "paid",
                "is_locked": True,
                "paid_at": now_iso,
                "paid_on": now_iso,
                "paid_by": current_user["id"],
                "paid_by_name": current_user.get("name") or current_user.get("email"),
                "payment_reference": ref_prefix,
            }},
        )
        # Mark due advance recovery schedules as recovered & handle deferred excess balance
        async for ps in payslips_col.find({"period": period}, {"_id": 0, "id": 1, "employee_id": 1, "advance_schedule_ids": 1, "deductions": 1}):
            reimb_ids = ps.get("reimbursement_claim_ids") or []
            if reimb_ids:
                await db["reimbursement_claims"].update_many(
                    {"id": {"$in": reimb_ids}},
                    {"$set": {"status": "reimbursed", "payslip_id": ps["id"], "reimbursed_in_payslip_period": period}},
                )
            adv_rec = int((ps.get("deductions") or {}).get("advance_recovery", 0) or 0)
            sch_ids = ps.get("advance_schedule_ids") or []
            if sch_ids:
                await advance_recovery_schedules_col.update_many(
                    {"id": {"$in": sch_ids}},
                    {"$set": {"status": "recovered", "recovered_in_payslip_id": ps["id"], "recovered_at": now_iso, "recovered_amount_inr": adv_rec}},
                )
                for sid in sch_ids:
                    sch = await advance_recovery_schedules_col.find_one({"id": sid}, {"_id": 0, "advance_id": 1})
                    if sch and sch.get("advance_id"):
                        adv_id = sch["advance_id"]
                        adv = await salary_advances_col.find_one({"id": adv_id}, {"_id": 0})
                        if adv:
                            rem = max(0, int(adv.get("remaining_balance_inr", adv.get("amount_inr", 0)) or 0) - adv_rec)
                            rem_cnt = await advance_recovery_schedules_col.count_documents({"advance_id": adv_id, "status": "pending"})
                            # If balance remains after all scheduled installments (due to Policy 8.4 50% cap), append next month installment
                            if rem > 0 and rem_cnt == 0:
                                py, pm = int(period[:4]), int(period[5:7])
                                nm = pm + 1 if pm < 12 else 1
                                ny = py if pm < 12 else py + 1
                                next_p = f"{ny:04d}-{nm:02d}"
                                last_inst = await advance_recovery_schedules_col.find_one({"advance_id": adv_id}, {"_id": 0, "installment_no": 1}, sort=[("installment_no", -1)])
                                await advance_recovery_schedules_col.insert_one({
                                    "id": str(uuid.uuid4()),
                                    "advance_id": adv_id,
                                    "employee_id": ps["employee_id"],
                                    "installment_no": int((last_inst or {}).get("installment_no", 0)) + 1,
                                    "due_period": next_p,
                                    "amount_inr": rem,
                                    "status": "pending",
                                    "deferred_by_cap": True,
                                    "created_at": now,
                                })
                                rem_cnt = 1
                            await salary_advances_col.update_one(
                                {"id": adv_id},
                                {"$set": {
                                    "remaining_balance_inr": rem,
                                    "remaining_installments": rem_cnt,
                                    "status": "completed" if rem == 0 else "disbursed",
                                    "updated_at": now,
                                }},
                            )
        try:
            from routers.growth_pool import auto_sync_all_open_nrr_pools
            await auto_sync_all_open_nrr_pools(reason=f"Payroll run {period} marked paid")
        except Exception:
            pass

    hist_entry = {
        "stage": target,
        "actor_id": current_user["id"],
        "actor_name": current_user.get("name") or current_user.get("email"),
        "timestamp": now_iso,
        "note": payload.remarks or "",
    }
    await monthly_payroll_runs_col.update_one(
        {"id": run_id},
        {"$set": updates, "$push": {"workflow_history": hist_entry}},
    )
    await log_payroll_audit("payroll_run_transition", "monthly_payroll_run", run_id, current_user, {"from": cur_stage, "to": target, "period": period})
    updated = await monthly_payroll_runs_col.find_one({"id": run_id}, {"_id": 0})
    return _serialize(updated)


@enterprise_router.post("/payslips/{payslip_id}/adjustment")
async def create_locked_payslip_adjustment(
    payslip_id: str,
    payload: LockedPayslipAdjustmentPayload,
    current_user: dict = Depends(get_current_user),
):
    """Authorised post-finalisation adjustment / reversal record with immutable audit trail."""
    if not _is_admin_owner(current_user):
        raise HTTPException(status_code=403, detail="Admin approval required for locked payroll adjustment")
    ps = await payslips_col.find_one({"id": payslip_id}, {"_id": 0})
    if not ps:
        raise HTTPException(status_code=404, detail="Payslip not found")
    if payload.amount_inr <= 0:
        raise HTTPException(status_code=400, detail="amount_inr must be positive")
    if not (payload.reason or "").strip():
        raise HTTPException(status_code=400, detail="Reason required for audit trail")

    adj = {
        "id": str(uuid.uuid4()),
        "payslip_id": payslip_id,
        "employee_id": ps["employee_id"],
        "period": ps["period"],
        "adjustment_type": payload.adjustment_type,
        "direction": payload.direction,
        "component": payload.component,
        "amount_inr": int(payload.amount_inr),
        "reason": payload.reason.strip(),
        "approved_by": current_user["id"],
        "approved_by_name": current_user.get("name") or current_user.get("email"),
        "created_at": datetime.now(timezone.utc),
    }
    await payroll_adjustments_col.insert_one(adj)
    await log_payroll_audit("locked_payslip_adjustment", "payslip", payslip_id, current_user, {
        "adjustment_id": adj["id"], "type": payload.adjustment_type, "direction": payload.direction,
        "amount_inr": payload.amount_inr, "reason": payload.reason.strip(),
    })
    return _serialize(adj)


@enterprise_router.get("/payslips/{payslip_id}/adjustments")
async def list_payslip_adjustments(payslip_id: str, current_user: dict = Depends(get_current_user)):
    ps = await payslips_col.find_one({"id": payslip_id}, {"_id": 0, "employee_id": 1})
    if not ps:
        raise HTTPException(status_code=404, detail="Payslip not found")
    if ps["employee_id"] != current_user["id"] and not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="No access")
    items = await payroll_adjustments_col.find({"payslip_id": payslip_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return [_serialize(i) for i in items]


# ════════════════════════════════════════════════════
# 4. SALARY ADVANCE MANAGEMENT (POLICY 8.5)
# ════════════════════════════════════════════════════

class SalaryAdvanceRequestPayload(BaseModel):
    amount_inr: int
    installments: int = 1
    reason: str


class SalaryAdvanceReviewPayload(BaseModel):
    decision: str  # approve | reject
    remarks: Optional[str] = ""
    start_period: Optional[str] = None  # YYYY-MM


async def _employee_advance_eligibility(emp_id: str, stat_cfg: dict) -> dict:
    adv_cfg = stat_cfg.get("advance_policy") or DEFAULT_STATUTORY_CONFIG["advance_policy"]
    struct = await get_effective_structure_for_period(emp_id)
    net_month = 0
    if struct:
        summary = compute_structure_summary(struct.get("components") or {}, struct.get("deductions") or {}, stat_cfg=stat_cfg)
        net_month = max(0, int(summary["net_in_hand_monthly_inr"]))

    max_eligible = int(round(net_month * float(adv_cfg.get("max_months_net_salary", 1.0))))
    cur_year = datetime.now(timezone.utc).year
    year_start = datetime(cur_year, 1, 1, tzinfo=timezone.utc)
    approved_this_year = await salary_advances_col.count_documents({
        "employee_id": emp_id,
        "status": {"$in": ["approved", "disbursed", "completed"]},
        "created_at": {"$gte": year_start},
    })
    pending_count = await salary_advances_col.count_documents({"employee_id": emp_id, "status": "pending"})
    active_balance = 0
    async for adv in salary_advances_col.find({"employee_id": emp_id, "status": {"$in": ["approved", "disbursed"]}}, {"_id": 0, "remaining_balance_inr": 1}):
        active_balance += int(adv.get("remaining_balance_inr", 0) or 0)

    max_per_year = int(adv_cfg.get("max_approved_per_year", 1))
    return {
        "monthly_net_salary_inr": net_month,
        "max_advance_inr": max_eligible,
        "max_installments": int(adv_cfg.get("max_installments", 6)),
        "interest_rate_pct": 0.0,
        "approved_this_year": approved_this_year,
        "max_approved_per_year": max_per_year,
        "pending_requests": pending_count,
        "active_balance_inr": active_balance,
        "eligible": (max_eligible > 0 and approved_this_year < max_per_year and pending_count == 0 and active_balance == 0),
    }


@enterprise_router.post("/advances")
async def submit_salary_advance(payload: SalaryAdvanceRequestPayload, current_user: dict = Depends(get_current_user)):
    emp_id = current_user["id"]
    stat_cfg = await get_statutory_config_for_period()
    elig = await _employee_advance_eligibility(emp_id, stat_cfg)

    if payload.amount_inr <= 0:
        raise HTTPException(status_code=400, detail="Advance amount must be positive")
    if payload.installments < 1 or payload.installments > elig["max_installments"]:
        raise HTTPException(status_code=400, detail=f"Recovery installments must be between 1 and {elig['max_installments']} months")
    if not (payload.reason or "").strip():
        raise HTTPException(status_code=400, detail="Reason is required")
    if elig["max_advance_inr"] <= 0:
        raise HTTPException(status_code=400, detail="Active salary structure required before requesting salary advance")
    if elig["pending_requests"] > 0:
        raise HTTPException(status_code=400, detail="You already have a pending salary advance request")
    if elig["approved_this_year"] >= elig["max_approved_per_year"]:
        raise HTTPException(status_code=400, detail="Policy 8.5 allows maximum 1 approved salary advance per year")
    if elig["active_balance_inr"] > 0:
        raise HTTPException(status_code=400, detail="Previous salary advance must be fully recovered before applying again")
    if payload.amount_inr > elig["max_advance_inr"]:
        raise HTTPException(status_code=400, detail=f"Maximum advance allowed is 1 month's net salary (₹{fmt_inr(elig['max_advance_inr'])})")

    doc = {
        "id": str(uuid.uuid4()),
        "employee_id": emp_id,
        "employee_name": current_user.get("name") or current_user.get("email"),
        "amount_inr": int(payload.amount_inr),
        "remaining_balance_inr": int(payload.amount_inr),
        "installments": int(payload.installments),
        "remaining_installments": int(payload.installments),
        "interest_rate_pct": 0.0,
        "reason": payload.reason.strip(),
        "status": "pending",
        "start_period": None,
        "reviewed_by": None,
        "reviewed_at": None,
        "remarks": "",
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    await salary_advances_col.insert_one(doc)
    await log_payroll_audit("salary_advance_requested", "salary_advance", doc["id"], current_user, {"amount_inr": doc["amount_inr"], "installments": doc["installments"]})
    return _serialize(doc)


@enterprise_router.get("/advances/me")
async def my_salary_advances(current_user: dict = Depends(get_current_user)):
    stat_cfg = await get_statutory_config_for_period()
    elig = await _employee_advance_eligibility(current_user["id"], stat_cfg)
    items = await salary_advances_col.find({"employee_id": current_user["id"]}, {"_id": 0}).sort("created_at", -1).to_list(50)
    schedules = await advance_recovery_schedules_col.find({"employee_id": current_user["id"]}, {"_id": 0}).sort([("due_period", 1)]).to_list(200)
    return {
        "eligibility": elig,
        "advances": [_serialize(a) for a in items],
        "schedules": [_serialize(s) for s in schedules],
    }


@enterprise_router.get("/advances")
async def list_all_salary_advances(status: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    q: Dict[str, Any] = {}
    if status and status != "all":
        q["status"] = status
    items = await salary_advances_col.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)
    adv_ids = [i["id"] for i in items]
    schedules = await advance_recovery_schedules_col.find({"advance_id": {"$in": adv_ids}}, {"_id": 0}).sort([("installment_no", 1)]).to_list(1000)
    sch_by_adv: Dict[str, List[dict]] = {}
    for s in schedules:
        sch_by_adv.setdefault(s["advance_id"], []).append(_serialize(s))
    return [{**_serialize(i), "schedule": sch_by_adv.get(i["id"], [])} for i in items]


@enterprise_router.patch("/advances/{advance_id}/review")
async def review_salary_advance(
    advance_id: str,
    payload: SalaryAdvanceReviewPayload,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    adv = await salary_advances_col.find_one({"id": advance_id}, {"_id": 0})
    if not adv:
        raise HTTPException(status_code=404, detail="Salary advance not found")
    if adv.get("status") != "pending":
        raise HTTPException(status_code=400, detail=f"Advance already {adv.get('status')}")

    dec = (payload.decision or "").lower()
    if dec not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be approve or reject")

    now = datetime.now(timezone.utc)
    if dec == "reject":
        await salary_advances_col.update_one(
            {"id": advance_id},
            {"$set": {
                "status": "rejected",
                "remaining_balance_inr": 0,
                "remaining_installments": 0,
                "reviewed_by": current_user["id"],
                "reviewed_by_name": current_user.get("name"),
                "reviewed_at": now.isoformat(),
                "remarks": payload.remarks or "",
                "updated_at": now,
            }},
        )
        await log_payroll_audit("salary_advance_rejected", "salary_advance", advance_id, current_user, {"remarks": payload.remarks})
        return {"message": "Rejected", "status": "rejected"}

    # Re-verify annual limit at approval time
    cur_year = now.year
    year_start = datetime(cur_year, 1, 1, tzinfo=timezone.utc)
    already_approved = await salary_advances_col.count_documents({
        "employee_id": adv["employee_id"],
        "status": {"$in": ["approved", "disbursed", "completed"]},
        "created_at": {"$gte": year_start},
    })
    if already_approved >= 1:
        raise HTTPException(status_code=400, detail="Employee already has an approved advance this year")

    start_p = payload.start_period or now.strftime("%Y-%m")
    if len(start_p) != 7 or start_p[4] != "-":
        raise HTTPException(status_code=400, detail="start_period must be YYYY-MM")
    sy, sm = int(start_p[:4]), int(start_p[5:7])

    total_amt = int(adv["amount_inr"])
    n_inst = int(adv["installments"])
    base_emi = total_amt // n_inst
    rem_emi = total_amt - (base_emi * (n_inst - 1))

    await advance_recovery_schedules_col.delete_many({"advance_id": advance_id})
    for idx in range(n_inst):
        m_total = sm + idx
        iy = sy + (m_total - 1) // 12
        im = ((m_total - 1) % 12) + 1
        due_p = f"{iy:04d}-{im:02d}"
        amt = rem_emi if idx == n_inst - 1 else base_emi
        await advance_recovery_schedules_col.insert_one({
            "id": str(uuid.uuid4()),
            "advance_id": advance_id,
            "employee_id": adv["employee_id"],
            "installment_no": idx + 1,
            "due_period": due_p,
            "amount_inr": amt,
            "status": "pending",
            "created_at": now,
        })

    await salary_advances_col.update_one(
        {"id": advance_id},
        {"$set": {
            "status": "approved",
            "start_period": start_p,
            "remaining_balance_inr": total_amt,
            "remaining_installments": n_inst,
            "reviewed_by": current_user["id"],
            "reviewed_by_name": current_user.get("name"),
            "reviewed_at": now.isoformat(),
            "remarks": payload.remarks or "",
            "updated_at": now,
        }},
    )
    await log_payroll_audit("salary_advance_approved", "salary_advance", advance_id, current_user, {
        "amount_inr": total_amt, "installments": n_inst, "start_period": start_p,
    })
    return {"message": "Approved & recovery schedule created", "status": "approved", "start_period": start_p}


@enterprise_router.patch("/advances/{advance_id}/disburse")
async def disburse_salary_advance(advance_id: str, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    res = await salary_advances_col.update_one(
        {"id": advance_id, "status": "approved"},
        {"$set": {"status": "disbursed", "disbursed_at": datetime.now(timezone.utc).isoformat(), "disbursed_by": current_user["id"]}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Approved salary advance not found")
    await log_payroll_audit("salary_advance_disbursed", "salary_advance", advance_id, current_user)
    return {"message": "Disbursed", "status": "disbursed"}


# ════════════════════════════════════════════════════
# 5. COMPANY BENEFITS MANAGEMENT
# ════════════════════════════════════════════════════

class BenefitPayload(BaseModel):
    code: str
    title: str
    category: str = "Benefits"
    available: bool = True
    eligibility: str
    annual_limit_inr: int = 0
    coverage_summary: str
    description: str = ""


@enterprise_router.get("/benefits")
async def list_company_benefits(current_user: dict = Depends(get_current_user)):
    await ensure_benefits_seeded()
    q = {} if _is_hr_or_admin(current_user) else {"available": True}
    items = await company_benefits_col.find(q, {"_id": 0}).to_list(100)
    return [_serialize(i) for i in items]


@enterprise_router.post("/benefits")
async def create_company_benefit(payload: BenefitPayload, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    doc = {
        "id": f"ben-{uuid.uuid4().hex[:8]}",
        **payload.model_dump(),
        "updated_by": current_user["id"],
        "updated_at": datetime.now(timezone.utc),
    }
    await company_benefits_col.insert_one(doc)
    await log_payroll_audit("benefit_created", "company_benefit", doc["id"], current_user, {"title": payload.title})
    return _serialize(doc)


@enterprise_router.put("/benefits/{benefit_id}")
async def update_company_benefit(benefit_id: str, payload: BenefitPayload, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    res = await company_benefits_col.update_one(
        {"id": benefit_id},
        {"$set": {**payload.model_dump(), "updated_by": current_user["id"], "updated_at": datetime.now(timezone.utc)}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Benefit not found")
    await log_payroll_audit("benefit_updated", "company_benefit", benefit_id, current_user, {"title": payload.title})
    return _serialize(await company_benefits_col.find_one({"id": benefit_id}, {"_id": 0}))


@enterprise_router.delete("/benefits/{benefit_id}")
async def delete_company_benefit(benefit_id: str, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    res = await company_benefits_col.delete_one({"id": benefit_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Benefit not found")
    await log_payroll_audit("benefit_deleted", "company_benefit", benefit_id, current_user)
    return {"message": "Deleted"}


# ════════════════════════════════════════════════════
# 6. ANNUAL SALARY REVIEW & REVISIONS (POLICY 8.5)
# ════════════════════════════════════════════════════

class SalaryRevisionCreatePayload(BaseModel):
    employee_id: str
    effective_date: str  # YYYY-MM-DD
    revision_reason_type: str = "promotion"  # promotion | annual_appraisal | role_change | increment
    new_designation: Optional[str] = None
    revised_components: Dict[str, Any]
    revised_deductions: Optional[Dict[str, Any]] = None
    remarks: str = "Promotion / Annual Salary Review"


class SalaryRevisionReviewPayload(BaseModel):
    decision: str  # approve | reject
    remarks: Optional[str] = ""


@enterprise_router.get("/revisions/me")
async def my_salary_revisions(current_user: dict = Depends(get_current_user)):
    items = await salary_revisions_col.find({"employee_id": current_user["id"]}, {"_id": 0}).sort("effective_date", -1).to_list(100)
    return [_serialize(i) for i in items]


@enterprise_router.get("/revisions")
async def list_salary_revisions(employee_id: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    q = {"employee_id": employee_id} if employee_id else {}
    items = await salary_revisions_col.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)
    return [_serialize(i) for i in items]


@enterprise_router.post("/revisions")
async def create_salary_revision(payload: SalaryRevisionCreatePayload, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    if len(payload.effective_date) < 10:
        raise HTTPException(status_code=400, detail="effective_date must be YYYY-MM-DD")

    emp = await users_col.find_one({"id": payload.employee_id}, {"_id": 0, "id": 1, "name": 1, "email": 1, "department": 1})
    if not emp:
        raise HTTPException(status_code=404, detail="Employee not found")

    stat_cfg = await get_statutory_config_for_period(payload.effective_date[:7])
    existing = await get_effective_structure_for_period(payload.employee_id)
    old_comp = (existing or {}).get("components") or {}
    old_ded = (existing or {}).get("deductions") or {}
    old_sum = compute_structure_summary(old_comp, old_ded, stat_cfg=stat_cfg)

    new_ded = payload.revised_deductions if payload.revised_deductions is not None else old_ded
    new_sum = compute_structure_summary(payload.revised_components, new_ded, stat_cfg=stat_cfg)
    old_gross = old_sum["gross_monthly_inr"]
    new_gross = new_sum["gross_monthly_inr"]
    pct_inc = round(((new_gross - old_gross) / float(old_gross)) * 100.0, 2) if old_gross > 0 else 100.0

    doc = {
        "id": str(uuid.uuid4()),
        "employee_id": payload.employee_id,
        "employee_name": emp.get("name") or emp.get("email"),
        "department": emp.get("department") or "—",
        "revision_reason_type": payload.revision_reason_type,
        "new_designation": payload.new_designation,
        "existing_structure_id": (existing or {}).get("id"),
        "existing_components": old_comp,
        "existing_gross_inr": old_gross,
        "existing_ctc_annual_inr": old_sum["ctc_annual_inr"],
        "revised_components": payload.revised_components,
        "revised_deductions": new_ded,
        "revised_gross_inr": new_gross,
        "revised_ctc_annual_inr": new_sum["ctc_annual_inr"],
        "percentage_increase": pct_inc,
        "effective_date": payload.effective_date[:10],
        "remarks": payload.remarks,
        "status": "pending",
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name"),
        "created_at": datetime.now(timezone.utc),
    }
    await salary_revisions_col.insert_one(doc)
    await log_payroll_audit("salary_revision_proposed", "salary_revision", doc["id"], current_user, {
        "employee_id": payload.employee_id, "percentage_increase": pct_inc, "effective_date": doc["effective_date"]
    })
    return _serialize(doc)


@enterprise_router.patch("/revisions/{revision_id}/review")
async def review_salary_revision(
    revision_id: str,
    payload: SalaryRevisionReviewPayload,
    current_user: dict = Depends(get_current_user),
):
    if not _is_admin_owner(current_user):
        raise HTTPException(status_code=403, detail="Admin approval required for salary revision")
    rev = await salary_revisions_col.find_one({"id": revision_id}, {"_id": 0})
    if not rev:
        raise HTTPException(status_code=404, detail="Salary revision not found")
    if rev.get("status") != "pending":
        raise HTTPException(status_code=400, detail=f"Revision already {rev.get('status')}")

    dec = (payload.decision or "").lower()
    if dec not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="decision must be approve or reject")

    now = datetime.now(timezone.utc)
    if dec == "reject":
        await salary_revisions_col.update_one(
            {"id": revision_id},
            {"$set": {"status": "rejected", "reviewed_by": current_user["id"], "reviewed_at": now.isoformat(), "review_remarks": payload.remarks or ""}},
        )
        await log_payroll_audit("salary_revision_rejected", "salary_revision", revision_id, current_user, {"remarks": payload.remarks})
        return {"message": "Revision rejected", "status": "rejected"}

    eff_date = rev["effective_date"]
    today_iso = now.date().isoformat()
    is_effective_now = eff_date <= today_iso
    stat_cfg = await get_statutory_config_for_period(eff_date[:7])
    summary = compute_structure_summary(rev["revised_components"], rev.get("revised_deductions") or {}, stat_cfg=stat_cfg)

    if is_effective_now:
        await salary_structures_col.update_many(
            {"employee_id": rev["employee_id"], "status": "active", "effective_from": {"$lte": eff_date}},
            {"$set": {"status": "superseded", "effective_until": eff_date, "updated_at": now}},
        )
    else:
        await salary_structures_col.update_many(
            {"employee_id": rev["employee_id"], "status": "active"},
            {"$set": {"effective_until": eff_date, "updated_at": now}},
        )

    new_struct = {
        "id": str(uuid.uuid4()),
        "employee_id": rev["employee_id"],
        "revision_id": revision_id,
        "effective_from": eff_date,
        "effective_until": None,
        "components": rev["revised_components"],
        "deductions": rev.get("revised_deductions") or {},
        **summary,
        "status": "active" if is_effective_now else "scheduled",
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name"),
        "created_at": now,
        "updated_at": now,
        "audit_log": [{"action": "approved_revision", "actor_id": current_user["id"], "timestamp": now.isoformat(), "revision_id": revision_id}],
    }
    await salary_structures_col.insert_one(new_struct)
    if rev.get("new_designation") and is_effective_now:
        await users_col.update_one({"id": rev["employee_id"]}, {"$set": {"designation": rev["new_designation"]}})
    await salary_revisions_col.update_one(
        {"id": revision_id},
        {"$set": {
            "status": "approved",
            "applied_structure_id": new_struct["id"],
            "reviewed_by": current_user["id"],
            "reviewed_by_name": current_user.get("name"),
            "reviewed_at": now.isoformat(),
            "review_remarks": payload.remarks or "",
        }},
    )
    await log_payroll_audit("salary_revision_approved", "salary_revision", revision_id, current_user, {
        "employee_id": rev["employee_id"], "effective_date": eff_date, "new_structure_id": new_struct["id"], "status_created": new_struct["status"]
    })
    return {"message": "Revision approved", "status": "approved", "structure_id": new_struct["id"], "structure_status": new_struct["status"]}


# ════════════════════════════════════════════════════
# 7. TAX DECLARATIONS & ANNUAL SALARY STATEMENT
# ════════════════════════════════════════════════════

class TaxDeclarationPayload(BaseModel):
    financial_year: Optional[str] = None
    tax_regime: str = "new"  # new | old
    sec_80c_inr: int = 0
    sec_80d_inr: int = 0
    hra_exemption_inr: int = 0
    nps_80ccd_inr: int = 0
    home_loan_interest_inr: int = 0
    other_exemptions_inr: int = 0
    employer_nps_80ccd2_inr: int = 0


@enterprise_router.get("/tax-declarations/me")
async def get_my_tax_declaration(financial_year: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    fy = financial_year or current_fy_label()
    doc = await tax_declarations_col.find_one({"employee_id": current_user["id"], "financial_year": fy}, {"_id": 0})
    return _serialize(doc) or {"employee_id": current_user["id"], "financial_year": fy, "tax_regime": "new", "status": "not_submitted"}


@enterprise_router.post("/tax-declarations")
async def upsert_tax_declaration(payload: TaxDeclarationPayload, current_user: dict = Depends(get_current_user)):
    fy = payload.financial_year or current_fy_label()
    regime = "old" if payload.tax_regime.lower() == "old" else "new"
    stat_cfg = await get_statutory_config_for_period()
    struct = await get_effective_structure_for_period(current_user["id"])
    annual_gross = int((struct or {}).get("gross_monthly_inr", 0) or 0) * 12

    dec_data = payload.model_dump()
    dec_data["tax_regime"] = regime
    tax_preview = calculate_income_tax_annual(annual_gross, regime=regime, declaration=dec_data, stat_cfg=stat_cfg)
    now = datetime.now(timezone.utc)
    doc = {
        "id": str(uuid.uuid4()),
        "employee_id": current_user["id"],
        "employee_name": current_user.get("name") or current_user.get("email"),
        "financial_year": fy,
        **dec_data,
        "estimated_tax": tax_preview,
        "status": "submitted",
        "updated_at": now,
    }
    await tax_declarations_col.update_one(
        {"employee_id": current_user["id"], "financial_year": fy},
        {"$set": doc},
        upsert=True,
    )
    await log_payroll_audit("tax_declaration_submitted", "tax_declaration", f"{current_user['id']}:{fy}", current_user, {"tax_regime": regime})
    return _serialize(doc)


@enterprise_router.get("/tax-declarations")
async def list_tax_declarations(financial_year: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    fy = financial_year or current_fy_label()
    items = await tax_declarations_col.find({"financial_year": fy}, {"_id": 0}).to_list(300)
    return [_serialize(i) for i in items]


@enterprise_router.patch("/tax-declarations/{emp_id}/review")
async def review_tax_declaration(
    emp_id: str,
    financial_year: str = Query(...),
    decision: str = Query("approve"),
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    status_val = "approved" if decision == "approve" else "rejected"
    res = await tax_declarations_col.update_one(
        {"employee_id": emp_id, "financial_year": financial_year},
        {"$set": {"status": status_val, "reviewed_by": current_user["id"], "reviewed_at": datetime.now(timezone.utc).isoformat()}},
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Tax declaration not found")
    await log_payroll_audit("tax_declaration_reviewed", "tax_declaration", f"{emp_id}:{financial_year}", current_user, {"status": status_val})
    return {"message": f"Declaration {status_val}", "status": status_val}


@enterprise_router.get("/annual-statement")
async def get_annual_salary_statement(
    financial_year: Optional[str] = None,
    employee_id: str = "me",
    export: str = "json",
    current_user: dict = Depends(get_current_user),
):
    fy = financial_year or current_fy_label()
    target_emp_id = current_user["id"] if employee_id == "me" else employee_id
    if target_emp_id != current_user["id"] and not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Employees can access only their own annual salary statement")

    emp = await users_col.find_one({"id": target_emp_id}, {"_id": 0, "password": 0}) or {"id": target_emp_id}
    periods = fy_periods(fy)
    slips = await payslips_col.find(
        {"employee_id": target_emp_id, "period": {"$in": periods}},
        {"_id": 0},
    ).sort("period", 1).to_list(24)

    totals = {
        "gross_inr": sum(int(s.get("gross_inr", 0) or 0) for s in slips),
        "pf_employee_inr": sum(int((s.get("deductions") or {}).get("pf_employee", 0) or 0) for s in slips),
        "esi_employee_inr": sum(int((s.get("deductions") or {}).get("esi_employee", 0) or 0) for s in slips),
        "pt_inr": sum(int((s.get("deductions") or {}).get("professional_tax", 0) or 0) for s in slips),
        "tds_inr": sum(int((s.get("deductions") or {}).get("tds", 0) or 0) for s in slips),
        "lwp_inr": sum(int((s.get("deductions") or {}).get("lwp_deduction", 0) or 0) for s in slips),
        "advance_recovery_inr": sum(int((s.get("deductions") or {}).get("advance_recovery", 0) or 0) for s in slips),
        "total_deductions_inr": sum(int(s.get("total_deductions_inr", 0) or 0) for s in slips),
        "net_pay_inr": sum(int(s.get("net_pay_inr", 0) or 0) for s in slips),
    }

    if export in ("xlsx", "pdf"):
        headers = ["Period", "Status", "Gross (₹)", "PF (₹)", "ESI (₹)", "PT (₹)", "TDS (₹)", "LWP (₹)", "Adv Rec (₹)", "Total Ded (₹)", "Net Pay (₹)"]
        rows = []
        for s in slips:
            d = s.get("deductions") or {}
            rows.append([
                s.get("period"), s.get("status"), s.get("gross_inr", 0),
                d.get("pf_employee", 0), d.get("esi_employee", 0), d.get("professional_tax", 0),
                d.get("tds", 0), d.get("lwp_deduction", 0), d.get("advance_recovery", 0),
                s.get("total_deductions_inr", 0), s.get("net_pay_inr", 0),
            ])
        rows.append([
            "TOTAL", f"{len(slips)} months", totals["gross_inr"], totals["pf_employee_inr"], totals["esi_employee_inr"],
            totals["pt_inr"], totals["tds_inr"], totals["lwp_inr"], totals["advance_recovery_inr"],
            totals["total_deductions_inr"], totals["net_pay_inr"],
        ])
        masked_e = mask_employee_info(emp)
        title = f"LEAMSS Annual Salary Statement FY {fy}"
        if export == "xlsx":
            content = export_tabular_excel(title, headers, rows)
            return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Content-Disposition": f'attachment; filename="LEAMSS-Annual-Statement-{fy}.xlsx"'})
        subtitle = f"Employee: {masked_e.get('name')} ({masked_e.get('employee_id')}) · PAN: {masked_e.get('pan_number')} · Dept: {masked_e.get('department')}"
        content = export_tabular_pdf(title, subtitle, headers, rows)
        return Response(content=content, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="LEAMSS-Annual-Statement-{fy}.pdf"'})

    return {
        "financial_year": fy,
        "employee": mask_employee_info(emp),
        "months": [_serialize(s) for s in slips],
        "totals": totals,
    }


# ════════════════════════════════════════════════════
# 8. POLICY 8 MANAGEMENT (EDIT / DRAFT / PREVIEW / PUBLISH)
# ════════════════════════════════════════════════════

class Policy8UpdatePayload(BaseModel):
    title: str = "Policy 8 — LEAMSS Payroll, Statutory Benefits & Compensation Governance"
    sections: List[Dict[str, str]]
    change_notes: str = ""


@enterprise_router.get("/policy8")
async def get_policy8(current_user: dict = Depends(get_current_user)):
    await ensure_policy8_seeded()
    published = await policy_versions_col.find_one(
        {"policy_key": "policy_8", "status": "published"},
        {"_id": 0},
        sort=[("version_number", -1)],
    )
    if not _is_hr_or_admin(current_user):
        # Employees strictly see only latest published version
        return {"published": _serialize(published)}

    draft = await policy_versions_col.find_one(
        {"policy_key": "policy_8", "status": "draft"},
        {"_id": 0},
        sort=[("updated_at", -1)],
    )
    history = await policy_versions_col.find(
        {"policy_key": "policy_8", "status": "published"},
        {"_id": 0},
    ).sort("version_number", -1).to_list(50)
    return {
        "published": _serialize(published),
        "draft": _serialize(draft),
        "history": [_serialize(h) for h in history],
    }


@enterprise_router.post("/policy8/draft")
async def save_policy8_draft(payload: Policy8UpdatePayload, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    now = datetime.now(timezone.utc)
    draft_doc = {
        "id": "policy8-draft",
        "policy_key": "policy_8",
        "version_number": 0,
        "version_label": "Draft",
        "title": payload.title,
        "sections": payload.sections,
        "status": "draft",
        "change_notes": payload.change_notes,
        "updated_at": now,
        "updated_by": current_user["id"],
        "updated_by_name": current_user.get("name") or current_user.get("email"),
    }
    await policy_versions_col.update_one(
        {"policy_key": "policy_8", "status": "draft"},
        {"$set": draft_doc},
        upsert=True,
    )
    await log_payroll_audit("policy8_draft_saved", "policy_8", "policy8-draft", current_user)
    return _serialize(draft_doc)


@enterprise_router.post("/policy8/publish")
async def publish_policy8(payload: Policy8UpdatePayload, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    await ensure_policy8_seeded()
    latest = await policy_versions_col.find_one(
        {"policy_key": "policy_8", "status": "published"},
        {"_id": 0, "version_number": 1},
        sort=[("version_number", -1)],
    )
    next_ver = int((latest or {}).get("version_number", 0)) + 1
    now = datetime.now(timezone.utc)
    doc = {
        "id": str(uuid.uuid4()),
        "policy_key": "policy_8",
        "version_number": next_ver,
        "version_label": f"v{next_ver}.0",
        "title": payload.title,
        "sections": payload.sections,
        "status": "published",
        "change_notes": payload.change_notes or f"Published v{next_ver}.0",
        "published_at": now,
        "published_by": current_user["id"],
        "published_by_name": current_user.get("name") or current_user.get("email"),
        "updated_at": now,
        "updated_by_name": current_user.get("name") or current_user.get("email"),
    }
    await policy_versions_col.insert_one(doc)
    await policy_versions_col.delete_many({"policy_key": "policy_8", "status": "draft"})
    await log_payroll_audit("policy8_published", "policy_8", doc["id"], current_user, {"version": doc["version_label"]})
    return _serialize(doc)


# ════════════════════════════════════════════════════
# 9. GRATUITY, STATUTORY BONUS, 10 REPORTS & AUDIT LOGS
# ════════════════════════════════════════════════════

@enterprise_router.get("/gratuity/estimates")
async def get_gratuity_estimates(current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    stat_cfg = await get_statutory_config_for_period()
    emps = await users_col.find({"role": {"$ne": "client"}}, {"_id": 0, "password": 0}).to_list(500)
    results = []
    for emp in emps:
        struct = await get_effective_structure_for_period(emp["id"])
        results.append(compute_gratuity_estimate(emp, struct, stat_cfg=stat_cfg))
    return results


@enterprise_router.get("/statutory-bonus/estimates")
async def get_statutory_bonus_estimates(current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    stat_cfg = await get_statutory_config_for_period()
    emps = await users_col.find({"role": {"$ne": "client"}, "status": "active"}, {"_id": 0, "password": 0}).to_list(500)
    results = []
    for emp in emps:
        struct = await get_effective_structure_for_period(emp["id"])
        results.append(compute_statutory_bonus_estimate(emp, struct, worked_days_in_fy=240, stat_cfg=stat_cfg))
    return results


@enterprise_router.get("/audit-logs")
async def list_payroll_audit_logs(limit: int = 100, current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")
    items = await payroll_audit_logs_col.find({}, {"_id": 0}).sort("created_at", -1).to_list(min(500, limit))
    return [_serialize(i) for i in items]


@enterprise_router.get("/reports/{report_type}")
async def generate_payroll_report(
    report_type: str,
    period: Optional[str] = None,
    financial_year: Optional[str] = None,
    department: Optional[str] = None,
    employee_id: Optional[str] = None,
    export: str = "json",
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="HR/Admin only")

    valid_types = {
        "monthly_register", "employee_wise", "department_wise",
        "pf", "esi", "professional_tax", "tds",
        "gratuity", "salary_advance", "annual_statement",
    }
    if report_type not in valid_types:
        raise HTTPException(status_code=400, detail=f"Unknown report_type. Allowed: {sorted(valid_types)}")

    fy = financial_year or current_fy_label()
    stat_cfg = await get_statutory_config_for_period(period)
    emps = await users_col.find({"role": {"$ne": "client"}}, {"_id": 0, "password": 0}).to_list(500)
    emp_map = {e["id"]: e for e in emps}

    ps_q: Dict[str, Any] = {}
    if period:
        ps_q["period"] = period
    elif report_type == "annual_statement":
        ps_q["period"] = {"$in": fy_periods(fy)}
    if employee_id and employee_id != "all":
        ps_q["employee_id"] = employee_id
    payslips = await payslips_col.find(ps_q, {"_id": 0}).sort([("period", -1)]).to_list(2000)
    if department and department != "all":
        payslips = [p for p in payslips if ((emp_map.get(p.get("employee_id")) or {}).get("department") or "").lower() == department.lower()]

    title = f"LEAMSS Report — {report_type.replace('_', ' ').title()}"
    subtitle = f"Period: {period or fy} · Department: {department or 'All'}"
    headers: List[str] = []
    rows: List[List[Any]] = []

    if report_type in ("monthly_register", "employee_wise"):
        headers = ["Period", "Emp ID", "Employee", "Department", "Paid Days", "Gross (₹)", "PF (₹)", "ESI (₹)", "PT (₹)", "TDS (₹)", "LWP (₹)", "Adv Rec (₹)", "Total Ded (₹)", "Net Pay (₹)", "Status"]
        for p in payslips:
            e = emp_map.get(p.get("employee_id")) or {}
            d = p.get("deductions") or {}
            rows.append([
                p.get("period"), e.get("employee_id") or p.get("employee_id"), e.get("name") or e.get("email") or "—",
                e.get("department") or "—", p.get("paid_days") or 30, p.get("gross_inr", 0),
                d.get("pf_employee", 0), d.get("esi_employee", 0), d.get("professional_tax", 0),
                d.get("tds", 0), d.get("lwp_deduction", 0), d.get("advance_recovery", 0),
                p.get("total_deductions_inr", 0), p.get("net_pay_inr", 0), p.get("status"),
            ])
    elif report_type == "department_wise":
        headers = ["Department", "Headcount", "Gross Total (₹)", "Deductions (₹)", "Net Total (₹)", "Employer PF+ESI (₹)"]
        buckets: Dict[str, Dict[str, Any]] = {}
        for p in payslips:
            dept = (emp_map.get(p.get("employee_id")) or {}).get("department") or "Unassigned"
            b = buckets.setdefault(dept, {"emps": set(), "gross": 0, "ded": 0, "net": 0, "empr": 0})
            b["emps"].add(p.get("employee_id"))
            b["gross"] += int(p.get("gross_inr", 0) or 0)
            b["ded"] += int(p.get("total_deductions_inr", 0) or 0)
            b["net"] += int(p.get("net_pay_inr", 0) or 0)
            b["empr"] += int(p.get("pf_employer_inr", 0) or 0) + int(p.get("esi_employer_inr", 0) or 0)
        for dept, b in sorted(buckets.items()):
            rows.append([dept, len(b["emps"]), b["gross"], b["ded"], b["net"], b["empr"]])
    elif report_type == "pf":
        epf_share = float((stat_cfg.get("pf") or {}).get("employer_epf_pct", 3.67))
        eps_share = float((stat_cfg.get("pf") or {}).get("employer_eps_pct", 8.33))
        total_empr_pct = max(0.01, epf_share + eps_share)
        headers = ["Period", "Employee", "Masked UAN", "Gross (₹)", "Emp PF (₹)", "Employer EPF (₹)", "Employer EPS (₹)", "Total PF (₹)"]
        for p in payslips:
            e = emp_map.get(p.get("employee_id")) or {}
            d = p.get("deductions") or {}
            emp_pf = int(d.get("pf_employee", 0) or 0)
            empr_pf = int(p.get("pf_employer_inr", 0) or 0)
            epf_val = int(round(empr_pf * (epf_share / total_empr_pct)))
            eps_val = empr_pf - epf_val
            rows.append([p.get("period"), e.get("name") or e.get("email") or "—", mask_uan(e.get("uan_number")), p.get("gross_inr", 0), emp_pf, epf_val, eps_val, emp_pf + empr_pf])
    elif report_type == "esi":
        headers = ["Period", "Employee", "Gross (₹)", "Emp ESI (₹)", "Employer ESI (₹)", "Total ESI (₹)"]
        for p in payslips:
            e = emp_map.get(p.get("employee_id")) or {}
            d = p.get("deductions") or {}
            emp_esi = int(d.get("esi_employee", 0) or 0)
            empr_esi = int(p.get("esi_employer_inr", 0) or 0)
            rows.append([p.get("period"), e.get("name") or e.get("email") or "—", p.get("gross_inr", 0), emp_esi, empr_esi, emp_esi + empr_esi])
    elif report_type == "professional_tax":
        headers = ["Period", "Employee", "Department", "Gross (₹)", "PT Deducted (₹)"]
        for p in payslips:
            e = emp_map.get(p.get("employee_id")) or {}
            d = p.get("deductions") or {}
            rows.append([p.get("period"), e.get("name") or e.get("email") or "—", e.get("department") or "—", p.get("gross_inr", 0), d.get("professional_tax", 0)])
    elif report_type == "tds":
        headers = ["Period", "Employee", "Masked PAN", "Gross (₹)", "TDS Deducted (₹)"]
        for p in payslips:
            e = emp_map.get(p.get("employee_id")) or {}
            d = p.get("deductions") or {}
            rows.append([p.get("period"), e.get("name") or e.get("email") or "—", mask_pan(e.get("pan_number")), p.get("gross_inr", 0), d.get("tds", 0)])
    elif report_type == "gratuity":
        headers = ["Emp ID", "Employee", "Department", "DOJ", "Service Years", "Eligible", "Last Wage (₹)", "Accrued Gratuity (₹)"]
        for emp in emps:
            if department and department != "all" and (emp.get("department") or "").lower() != department.lower():
                continue
            struct = await get_effective_structure_for_period(emp["id"])
            g = compute_gratuity_estimate(emp, struct, stat_cfg=stat_cfg)
            rows.append([g["employee_code"], g["name"], g["department"], g["date_of_joining"] or "—", g["service_years_exact"], "Yes" if g["eligible"] else "No", g["last_drawn_wage_inr"], g["accrued_estimate_inr"]])
    elif report_type == "salary_advance":
        headers = ["Employee", "Advance (₹)", "Installments", "Remaining Bal (₹)", "Remaining Inst", "Status", "Start Period"]
        advs = await salary_advances_col.find({}, {"_id": 0}).sort("created_at", -1).to_list(300)
        for a in advs:
            rows.append([a.get("employee_name"), a.get("amount_inr"), a.get("installments"), a.get("remaining_balance_inr"), a.get("remaining_installments"), a.get("status"), a.get("start_period") or "—"])
    elif report_type == "annual_statement":
        headers = ["Employee", "Department", "Months Paid", "Annual Gross (₹)", "PF (₹)", "PT (₹)", "TDS (₹)", "Total Ded (₹)", "Net Paid (₹)"]
        by_emp: Dict[str, Dict[str, int]] = {}
        for p in payslips:
            eid = p.get("employee_id")
            b = by_emp.setdefault(eid, {"cnt": 0, "gross": 0, "pf": 0, "pt": 0, "tds": 0, "ded": 0, "net": 0})
            d = p.get("deductions") or {}
            b["cnt"] += 1
            b["gross"] += int(p.get("gross_inr", 0) or 0)
            b["pf"] += int(d.get("pf_employee", 0) or 0)
            b["pt"] += int(d.get("professional_tax", 0) or 0)
            b["tds"] += int(d.get("tds", 0) or 0)
            b["ded"] += int(p.get("total_deductions_inr", 0) or 0)
            b["net"] += int(p.get("net_pay_inr", 0) or 0)
        for eid, b in by_emp.items():
            e = emp_map.get(eid) or {}
            rows.append([e.get("name") or eid, e.get("department") or "—", b["cnt"], b["gross"], b["pf"], b["pt"], b["tds"], b["ded"], b["net"]])

    if export == "xlsx":
        content = export_tabular_excel(title, headers, rows)
        return Response(content=content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="LEAMSS-{report_type}-{period or fy}.xlsx"'})
    if export == "pdf":
        content = export_tabular_pdf(title, subtitle, headers, rows)
        return Response(content=content, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="LEAMSS-{report_type}-{period or fy}.pdf"'})

    return {"report_type": report_type, "title": title, "headers": headers, "rows": rows, "count": len(rows)}
