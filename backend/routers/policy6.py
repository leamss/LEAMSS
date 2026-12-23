"""Policy 6 Router: Overtime, Hybrid/WFH, Flexi-Time, Unauthorised Absence & HR Dashboard."""
import uuid
from datetime import datetime, timezone, timedelta, date
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.auth import get_current_user
from core.database import (
    users_col, notifications_col, audit_logs_col,
    attendance_logs_col, leave_requests_col, late_marks_tracker_col,
    lwp_records_col, leave_balance_history_col,
    overtime_requests_col, wfh_requests_col, wfh_acknowledgements_col,
    flexi_time_requests_col, unauthorised_absence_alerts_col,
)
from core.attendance_logic import (
    now_ist, today_ist_str, parse_date, date_range, get_settings,
    get_week_monday, format_duration_minutes, compute_daily_overtime,
    compute_weekly_hours_summary, is_managerial_or_supervisory,
    get_employee_hourly_wage_inr, credit_comp_off_for_overtime,
    is_user_eligible_for_regular_wfh, get_wfh_monthly_usage,
    validate_flexi_time_window, check_team_client_coverage,
    flag_missed_checkouts, scan_unauthorised_absences,
    resolve_approvers, get_late_marks_count,
)

router = APIRouter(prefix="/attendance", tags=["Attendance Policy 6"])


def _is_hr_or_admin(user: dict) -> bool:
    role = str(user.get("role") or "").strip().lower()
    rbac = str(user.get("rbac_role") or "").strip().lower()
    perms = set(user.get("permissions") or [])
    return (
        role in ("admin", "superadmin", "super_admin", "admin_owner", "hr", "hr_head", "hr_manager", "hr_admin")
        or rbac in ("admin", "superadmin", "super_admin", "admin_owner", "hr", "hr_head", "hr_manager", "hr_admin")
        or "system.view.all" in perms
        or "attendance.view.all" in perms
        or "attendance.update.all" in perms
        or "*" in perms
    )


def _caller_identifiers(user: dict) -> set:
    return set(filter(None, [
        user.get("id"),
        user.get("employee_id"),
        user.get("email"),
        user.get("name"),
    ]))


def _is_reporting_manager_of(caller: dict, target_user: Optional[dict]) -> bool:
    if not target_user:
        return False
    c_ids = _caller_identifiers(caller)
    mgr_vals = set(filter(None, [
        target_user.get("reports_to"),
        target_user.get("reporting_manager_id"),
        target_user.get("reporting_manager"),
    ]))
    return bool(c_ids & mgr_vals)


async def _record_policy6_audit(actor: dict, scope: str, action: str, entity_id: str, details: dict):
    try:
        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "scope": scope,
            "action": action,
            "entity_id": entity_id,
            "actor_id": actor.get("id"),
            "actor_name": actor.get("name"),
            "actor_role": actor.get("role") or actor.get("rbac_role"),
            "details": details,
            "created_at": datetime.now(timezone.utc),
        })
    except Exception:
        pass


def _serialize_dates(doc: dict) -> dict:
    out = dict(doc)
    out.pop("_id", None)
    for k, v in list(out.items()):
        if isinstance(v, datetime):
            out[k] = v.isoformat()
        elif isinstance(v, list):
            out[k] = [_serialize_dates(i) if isinstance(i, dict) else (i.isoformat() if isinstance(i, datetime) else i) for i in v]
    return out


# ──────────────────────────────────────────────────────────────
# Models
# ──────────────────────────────────────────────────────────────
class OvertimeRequestCreate(BaseModel):
    date: str
    expected_hours: float = Field(gt=0, le=8)
    reason: str = Field(min_length=5, max_length=500)
    employee_consent: bool = Field(default=False)


class DecisionPayload(BaseModel):
    decision: str  # approved | rejected
    note: Optional[str] = None


class WfhAcknowledgePayload(BaseModel):
    reachable_confirmed: bool = True
    approved_devices_confirmed: bool = True
    no_physical_docs_confirmed: bool = True


class WfhRequestCreate(BaseModel):
    wfh_type: str = Field(default="regular")  # regular | emergency
    from_date: str
    to_date: Optional[str] = None
    reason: str = Field(min_length=5, max_length=500)
    policy_acknowledged: bool = False
    reachable_confirmed: bool = False
    approved_devices_confirmed: bool = False
    no_physical_docs_confirmed: bool = False


class FlexiTimePreviewPayload(BaseModel):
    requested_start_time: str
    effective_from: str
    effective_to: Optional[str] = None


class FlexiTimeRequestCreate(BaseModel):
    requested_start_time: str
    effective_from: str
    effective_to: Optional[str] = None
    reason: str = Field(min_length=5, max_length=500)


class ContactAttemptPayload(BaseModel):
    target: str  # employee | emergency_contact
    attempt_date: Optional[str] = None
    method: str = "phone"  # phone | email | whatsapp | in_person
    outcome: str = "no_answer"  # no_answer | reached | switched_off | callback_promised | voicemail
    notes: str = Field(min_length=3, max_length=500)


class UnauthorisedAbsenceReviewPayload(BaseModel):
    status: str  # contacted_resolved | leave_regularized | escalated_for_review | misconduct_confirmed
    notes: str = Field(min_length=5, max_length=1000)


# ══════════════════════════════════════════════════════════════
# 1. OVERTIME REQUESTS, CONSENT, PRIOR APPROVAL & 2x / COMP-OFF
# ══════════════════════════════════════════════════════════════
@router.post("/overtime/request")
async def request_overtime(
    payload: OvertimeRequestCreate,
    current_user: dict = Depends(get_current_user),
):
    if not payload.employee_consent:
        raise HTTPException(
            status_code=400,
            detail="Overtime is voluntary and requires explicit employee consent before submission.",
        )

    try:
        req_date = parse_date(payload.date)
    except Exception:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")

    settings = await get_settings()
    today_d = now_ist().date()
    requires_prior = settings.get("overtime_requires_prior_approval", True) is not False
    if requires_prior and req_date < today_d:
        raise HTTPException(
            status_code=400,
            detail="Overtime must be requested in advance (for today or an upcoming date) and approved prior to working overtime.",
        )

    existing_active = await overtime_requests_col.find_one(
        {"user_id": current_user["id"], "date": payload.date, "status": {"$in": ["pending", "approved"]}},
        {"_id": 0, "id": 1, "status": 1},
    )
    if existing_active:
        raise HTTPException(
            status_code=400,
            detail=f"You already have a {existing_active['status']} overtime request for {payload.date}.",
        )

    approvers = await resolve_approvers(current_user)
    is_mgr = is_managerial_or_supervisory(current_user)
    comp_type = "comp_off" if is_mgr else "double_pay"
    hourly_wage = await get_employee_hourly_wage_inr(current_user["id"]) if not is_mgr else 0.0
    multiplier = float(settings.get("overtime_rate_multiplier", 2.0) or 2.0) if not is_mgr else 1.0
    estimated_inr = int(round(payload.expected_hours * hourly_wage * multiplier)) if not is_mgr else 0

    req_doc = {
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "user_name": current_user.get("name"),
        "employee_id": current_user.get("employee_id"),
        "department": current_user.get("department"),
        "role": current_user.get("role"),
        "date": payload.date,
        "year_month": payload.date[:7],
        "expected_hours": round(float(payload.expected_hours), 2),
        "reason": payload.reason.strip(),
        "employee_consent": True,
        "consent_timestamp": datetime.now(timezone.utc),
        "compensation_type": comp_type,
        "is_managerial_category": is_mgr,
        "hourly_wage_inr": hourly_wage,
        "rate_multiplier": multiplier,
        "estimated_overtime_inr": estimated_inr,
        "actual_worked_overtime_minutes": 0,
        "payable_overtime_minutes": 0,
        "payable_overtime_hours": 0.0,
        "overtime_amount_inr": 0,
        "manager_id": approvers.get("l1_manager_id"),
        "manager_name": approvers.get("l1_manager_name"),
        "status": "pending",
        "decision_note": None,
        "decided_by": None,
        "decided_by_name": None,
        "decided_at": None,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    await overtime_requests_col.insert_one(req_doc)

    if approvers.get("l1_manager_id"):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": approvers["l1_manager_id"],
            "title": f"Overtime Approval Request: {current_user.get('name')}",
            "message": f"{current_user.get('name')} requested {payload.expected_hours}h voluntary overtime on {payload.date}. Reason: {payload.reason.strip()}",
            "type": "overtime_request",
            "entity_id": req_doc["id"],
            "read": False,
            "created_at": datetime.now(timezone.utc),
        })

    await _record_policy6_audit(current_user, "overtime", "request_created", req_doc["id"], {
        "date": payload.date, "expected_hours": payload.expected_hours, "compensation_type": comp_type,
    })

    return {"message": "Overtime request submitted for Reporting Manager approval.", "request": _serialize_dates(req_doc)}


@router.get("/overtime/my")
async def get_my_overtime_requests(
    year_month: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    q = {"user_id": current_user["id"]}
    if year_month:
        q["year_month"] = year_month
    items = []
    async for r in overtime_requests_col.find(q, {"_id": 0}).sort("date", -1).limit(100):
        items.append(_serialize_dates(r))
    return {"requests": items, "total": len(items)}


@router.get("/overtime/inbox")
async def get_overtime_inbox(
    status: str = "pending",
    department: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    is_hr_admin = _is_hr_or_admin(current_user)
    q: dict = {}
    if status and status != "all":
        q["status"] = status
    if department and department != "all":
        q["department"] = {"$regex": f"^{department}$", "$options": "i"}
    if not is_hr_admin:
        # Reporting manager sees requests assigned to them or their direct reportees
        c_ids = list(_caller_identifiers(current_user))
        sub_ids = [
            u["id"] async for u in users_col.find(
                {"$or": [{"reports_to": {"$in": c_ids}}, {"reporting_manager_id": {"$in": c_ids}}]},
                {"_id": 0, "id": 1},
            )
        ]
        q["$or"] = [{"manager_id": {"$in": c_ids}}, {"user_id": {"$in": sub_ids}}]

    items = []
    async for r in overtime_requests_col.find(q, {"_id": 0}).sort("created_at", -1).limit(200):
        items.append(_serialize_dates(r))
    return {"requests": items, "total": len(items)}


@router.post("/overtime/{request_id}/decide")
async def decide_overtime_request(
    request_id: str,
    payload: DecisionPayload,
    current_user: dict = Depends(get_current_user),
):
    if payload.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="decision must be 'approved' or 'rejected'")
    req = await overtime_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Overtime request not found")

    target_user = await users_col.find_one({"id": req["user_id"]}, {"_id": 0})
    is_hr_admin = _is_hr_or_admin(current_user)
    is_mgr = req.get("manager_id") in _caller_identifiers(current_user) or _is_reporting_manager_of(current_user, target_user)
    if not (is_hr_admin or is_mgr):
        raise HTTPException(status_code=403, detail="Only Reporting Manager or HR/Admin can approve or reject overtime requests")
    if req["user_id"] == current_user["id"] and not is_hr_admin:
        raise HTTPException(status_code=403, detail="You cannot approve your own overtime request")
    if req.get("status") != "pending":
        raise HTTPException(status_code=400, detail=f"Overtime request is already {req.get('status')}")

    settings = await get_settings()
    now_utc = datetime.now(timezone.utc)
    upd = {
        "status": payload.decision,
        "decision_note": payload.note,
        "decided_by": current_user["id"],
        "decided_by_name": current_user.get("name"),
        "decided_at": now_utc,
        "updated_at": now_utc,
    }

    # If attendance log for that date already has punch-out overtime, reconcile immediately on approval
    if payload.decision == "approved":
        log = await attendance_logs_col.find_one({"user_id": req["user_id"], "date": req["date"]}, {"_id": 0})
        if log and log.get("punch_out_at") and int(log.get("overtime_minutes") or 0) > 0:
            raw_ot = int(log.get("overtime_minutes") or 0)
            req_mins = int(round(float(req.get("expected_hours", 0) or 0) * 60))
            eligible_mins = min(raw_ot, req_mins)
            eligible_hours = round(eligible_mins / 60.0, 2)
            is_mgr_cat = is_managerial_or_supervisory(target_user)
            comp_type = "comp_off" if is_mgr_cat else "double_pay"
            hourly_wage = await get_employee_hourly_wage_inr(req["user_id"]) if not is_mgr_cat else 0.0
            mult = float(settings.get("overtime_rate_multiplier", 2.0) or 2.0) if not is_mgr_cat else 1.0
            amt = int(round(eligible_hours * hourly_wage * mult)) if (not is_mgr_cat and eligible_hours > 0) else 0
            upd.update({
                "actual_worked_overtime_minutes": raw_ot,
                "payable_overtime_minutes": eligible_mins,
                "payable_overtime_hours": eligible_hours,
                "compensation_type": comp_type,
                "hourly_wage_inr": hourly_wage,
                "rate_multiplier": mult,
                "overtime_amount_inr": amt,
            })
            await attendance_logs_col.update_one(
                {"id": log["id"]},
                {"$set": {
                    "has_approved_overtime": True,
                    "approved_overtime_request_id": req["id"],
                    "approved_overtime_minutes": eligible_mins,
                    "payable_overtime_minutes": eligible_mins,
                    "payable_overtime_hours": eligible_hours,
                    "unapproved_overtime_minutes": max(0, raw_ot - eligible_mins),
                    "overtime_compensation_type": comp_type,
                    "overtime_amount_inr": amt,
                }},
            )
            if is_mgr_cat and eligible_hours > 0:
                await credit_comp_off_for_overtime(
                    user_id=req["user_id"],
                    overtime_req_id=req["id"],
                    hours=eligible_hours,
                    work_date=req["date"],
                    triggered_by=current_user["id"],
                )

    await overtime_requests_col.update_one({"id": request_id}, {"$set": upd})

    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": req["user_id"],
        "title": f"Overtime Request {payload.decision.title()}",
        "message": f"Your {req['expected_hours']}h overtime request for {req['date']} was {payload.decision} by {current_user.get('name')}." + (f" Note: {payload.note}" if payload.note else ""),
        "type": "overtime_decision",
        "entity_id": request_id,
        "read": False,
        "created_at": now_utc,
    })

    await _record_policy6_audit(current_user, "overtime", f"request_{payload.decision}", request_id, {
        "user_id": req["user_id"], "date": req["date"], "note": payload.note,
    })
    return {"message": f"Overtime request {payload.decision}", "status": payload.decision}


@router.get("/overtime/report")
async def get_overtime_report(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    department: Optional[str] = None,
    status: str = "all",
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR/Admin can access company overtime report")
    q: dict = {}
    if start_date and end_date:
        q["date"] = {"$gte": start_date, "$lte": end_date}
    if department and department != "all":
        q["department"] = {"$regex": f"^{department}$", "$options": "i"}
    if status and status != "all":
        q["status"] = status

    rows = []
    totals = {"total": 0, "pending": 0, "approved": 0, "rejected": 0, "approved_hours": 0.0, "total_overtime_inr": 0, "comp_off_count": 0}
    async for r in overtime_requests_col.find(q, {"_id": 0}).sort("date", -1).limit(500):
        totals["total"] += 1
        st = r.get("status", "pending")
        if st in totals:
            totals[st] += 1
        if st == "approved":
            totals["approved_hours"] += float(r.get("payable_overtime_hours") or r.get("expected_hours") or 0)
            if r.get("compensation_type") == "comp_off":
                totals["comp_off_count"] += 1
            else:
                totals["total_overtime_inr"] += int(r.get("overtime_amount_inr") or 0)
        rows.append(_serialize_dates(r))
    totals["approved_hours"] = round(totals["approved_hours"], 2)
    return {"summary": totals, "records": rows}


# ══════════════════════════════════════════════════════════════
# 2. HYBRID WORK & WORK FROM HOME (WFH) MODULE
# ══════════════════════════════════════════════════════════════
@router.get("/wfh/my-status")
async def get_my_wfh_status(
    year_month: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    settings = await get_settings()
    ym = year_month or today_ist_str()[:7]
    elig = is_user_eligible_for_regular_wfh(current_user, settings)
    usage = await get_wfh_monthly_usage(current_user["id"], ym, settings)
    ack = await wfh_acknowledgements_col.find_one({"user_id": current_user["id"]}, {"_id": 0})
    history = []
    async for r in wfh_requests_col.find({"user_id": current_user["id"]}, {"_id": 0}).sort("created_at", -1).limit(100):
        history.append(_serialize_dates(r))

    return {
        "eligibility": elig,
        "usage": usage,
        "policy_acknowledged": bool(ack),
        "acknowledgement": _serialize_dates(ack) if ack else None,
        "requests": history,
        "policy_rules": {
            "monthly_regular_limit_days": usage["monthly_limit"],
            "reachable_during_work_hours": True,
            "approved_devices_and_networks_only": True,
            "no_physical_client_documents_at_home": True,
            "emergency_wfh_same_day_manager_approval": True,
        },
    }


@router.post("/wfh/acknowledge")
async def acknowledge_wfh_policy(
    payload: WfhAcknowledgePayload,
    current_user: dict = Depends(get_current_user),
):
    if not (payload.reachable_confirmed and payload.approved_devices_confirmed and payload.no_physical_docs_confirmed):
        raise HTTPException(
            status_code=400,
            detail="You must confirm all WFH requirements: reachability, approved devices/networks, and no physical client documents at home.",
        )
    now_utc = datetime.now(timezone.utc)
    doc = {
        "user_id": current_user["id"],
        "user_name": current_user.get("name"),
        "reachable_confirmed": True,
        "approved_devices_confirmed": True,
        "no_physical_docs_confirmed": True,
        "acknowledged_at": now_utc,
        "updated_at": now_utc,
    }
    await wfh_acknowledgements_col.update_one(
        {"user_id": current_user["id"]},
        {"$set": doc, "$setOnInsert": {"id": str(uuid.uuid4()), "created_at": now_utc}},
        upsert=True,
    )
    await _record_policy6_audit(current_user, "wfh", "policy_acknowledged", current_user["id"], {})
    return {"message": "WFH policy acknowledgement recorded.", "acknowledgement": _serialize_dates(doc)}


@router.post("/wfh/request")
async def request_wfh(
    payload: WfhRequestCreate,
    current_user: dict = Depends(get_current_user),
):
    wfh_type = (payload.wfh_type or "regular").strip().lower()
    if wfh_type not in ("regular", "emergency"):
        raise HTTPException(status_code=400, detail="wfh_type must be 'regular' or 'emergency'")

    to_date_str = payload.to_date or payload.from_date
    try:
        from_d = parse_date(payload.from_date)
        to_d = parse_date(to_date_str)
    except Exception:
        raise HTTPException(status_code=400, detail="Dates must be YYYY-MM-DD")
    if to_d < from_d:
        raise HTTPException(status_code=400, detail="to_date cannot be before from_date")

    settings = await get_settings()
    today_d = now_ist().date()
    today_s = today_d.strftime("%Y-%m-%d")

    # Check policy acknowledgement (either previously saved or confirmed in this request)
    ack = await wfh_acknowledgements_col.find_one({"user_id": current_user["id"]}, {"_id": 0})
    all_confirmed = payload.policy_acknowledged and payload.reachable_confirmed and payload.approved_devices_confirmed and payload.no_physical_docs_confirmed
    if not ack and not all_confirmed:
        raise HTTPException(
            status_code=400,
            detail="You must acknowledge the WFH Policy (reachability, LEAMSS-approved devices/networks, and no physical client documents at home).",
        )
    if all_confirmed and not ack:
        now_utc = datetime.now(timezone.utc)
        await wfh_acknowledgements_col.update_one(
            {"user_id": current_user["id"]},
            {"$set": {
                "id": str(uuid.uuid4()),
                "user_id": current_user["id"],
                "user_name": current_user.get("name"),
                "reachable_confirmed": True,
                "approved_devices_confirmed": True,
                "no_physical_docs_confirmed": True,
                "acknowledged_at": now_utc,
                "updated_at": now_utc,
            }},
            upsert=True,
        )

    dates_list = [d.strftime("%Y-%m-%d") for d in date_range(from_d, to_d)]
    total_days = len(dates_list)
    ym = payload.from_date[:7]

    if wfh_type == "regular":
        elig = is_user_eligible_for_regular_wfh(current_user, settings)
        if not elig["eligible"]:
            raise HTTPException(status_code=403, detail=elig["reason"])
        if from_d <= today_d:
            raise HTTPException(
                status_code=400,
                detail="Regular WFH requires prior approval (must be requested before the WFH date). Use Emergency WFH for same-day requests.",
            )
        usage = await get_wfh_monthly_usage(current_user["id"], ym, settings)
        if usage["regular_approved_days"] + total_days > usage["monthly_limit"]:
            raise HTTPException(
                status_code=400,
                detail=f"Monthly regular WFH limit exceeded. Approved: {usage['regular_approved_days']}/{usage['monthly_limit']} days, requested: {total_days} day(s).",
            )
    else:
        # Emergency WFH: same-day request
        if payload.from_date != today_s or to_date_str != today_s:
            raise HTTPException(
                status_code=400,
                detail="Emergency WFH is strictly for same-day approval (date must be today).",
            )

    # Duplicate/overlap check
    overlap = await wfh_requests_col.find_one({
        "user_id": current_user["id"],
        "status": {"$in": ["pending", "approved"]},
        "dates": {"$in": dates_list},
    }, {"_id": 0, "id": 1, "status": 1})
    if overlap:
        raise HTTPException(status_code=400, detail=f"You already have a {overlap['status']} WFH request covering one of these dates.")

    approvers = await resolve_approvers(current_user)
    now_utc = datetime.now(timezone.utc)
    req_doc = {
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "user_name": current_user.get("name"),
        "employee_id": current_user.get("employee_id"),
        "department": current_user.get("department"),
        "role": current_user.get("role"),
        "wfh_type": wfh_type,
        "from_date": payload.from_date,
        "to_date": to_date_str,
        "dates": dates_list,
        "total_days": total_days,
        "year_month": ym,
        "reason": payload.reason.strip(),
        "policy_acknowledged": True,
        "manager_id": approvers.get("l1_manager_id"),
        "manager_name": approvers.get("l1_manager_name"),
        "status": "pending",
        "decision_note": None,
        "decided_by": None,
        "decided_by_name": None,
        "decided_at": None,
        "created_at": now_utc,
        "updated_at": now_utc,
    }
    await wfh_requests_col.insert_one(req_doc)

    if approvers.get("l1_manager_id"):
        prefix = "🚨 Same-Day Emergency WFH" if wfh_type == "emergency" else "WFH Request"
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": approvers["l1_manager_id"],
            "title": f"{prefix}: {current_user.get('name')}",
            "message": f"{current_user.get('name')} requested {wfh_type.upper()} WFH ({payload.from_date}" + (f" to {to_date_str}" if to_date_str != payload.from_date else "") + f"). Reason: {payload.reason.strip()}",
            "type": "wfh_request",
            "entity_id": req_doc["id"],
            "read": False,
            "created_at": now_utc,
        })

    await _record_policy6_audit(current_user, "wfh", "request_created", req_doc["id"], {
        "wfh_type": wfh_type, "dates": dates_list, "total_days": total_days,
    })
    return {"message": f"{wfh_type.title()} WFH request submitted for Reporting Manager approval.", "request": _serialize_dates(req_doc)}


@router.get("/wfh/inbox")
async def get_wfh_inbox(
    status: str = "pending",
    department: Optional[str] = None,
    wfh_type: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    is_hr_admin = _is_hr_or_admin(current_user)
    q: dict = {}
    if status and status != "all":
        q["status"] = status
    if department and department != "all":
        q["department"] = {"$regex": f"^{department}$", "$options": "i"}
    if wfh_type and wfh_type != "all":
        q["wfh_type"] = wfh_type
    if not is_hr_admin:
        c_ids = list(_caller_identifiers(current_user))
        sub_ids = [
            u["id"] async for u in users_col.find(
                {"$or": [{"reports_to": {"$in": c_ids}}, {"reporting_manager_id": {"$in": c_ids}}]},
                {"_id": 0, "id": 1},
            )
        ]
        q["$or"] = [{"manager_id": {"$in": c_ids}}, {"user_id": {"$in": sub_ids}}]

    items = []
    async for r in wfh_requests_col.find(q, {"_id": 0}).sort("created_at", -1).limit(200):
        items.append(_serialize_dates(r))
    return {"requests": items, "total": len(items)}


@router.post("/wfh/{request_id}/decide")
async def decide_wfh_request(
    request_id: str,
    payload: DecisionPayload,
    current_user: dict = Depends(get_current_user),
):
    if payload.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="decision must be 'approved' or 'rejected'")
    req = await wfh_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="WFH request not found")

    target_user = await users_col.find_one({"id": req["user_id"]}, {"_id": 0})
    is_hr_admin = _is_hr_or_admin(current_user)
    is_mgr = req.get("manager_id") in _caller_identifiers(current_user) or _is_reporting_manager_of(current_user, target_user)
    if not (is_hr_admin or is_mgr):
        raise HTTPException(status_code=403, detail="Only Reporting Manager or HR/Admin can approve or reject WFH requests")
    if req["user_id"] == current_user["id"] and not is_hr_admin:
        raise HTTPException(status_code=403, detail="You cannot approve your own WFH request")
    if req.get("status") != "pending":
        raise HTTPException(status_code=400, detail=f"WFH request is already {req.get('status')}")

    settings = await get_settings()
    if payload.decision == "approved" and req.get("wfh_type") == "regular":
        usage = await get_wfh_monthly_usage(req["user_id"], req["year_month"], settings)
        if usage["regular_approved_days"] + int(req.get("total_days", 1)) > usage["monthly_limit"]:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot approve: employee already used {usage['regular_approved_days']}/{usage['monthly_limit']} regular WFH days this month.",
            )

    now_utc = datetime.now(timezone.utc)
    await wfh_requests_col.update_one(
        {"id": request_id},
        {"$set": {
            "status": payload.decision,
            "decision_note": payload.note,
            "decided_by": current_user["id"],
            "decided_by_name": current_user.get("name"),
            "decided_at": now_utc,
            "updated_at": now_utc,
        }},
    )

    if payload.decision == "approved":
        await attendance_logs_col.update_many(
            {"user_id": req["user_id"], "date": {"$in": req.get("dates") or []}},
            {"$set": {"wfh_approved": True, "wfh_request_id": request_id, "wfh_type": req.get("wfh_type")}},
        )

    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": req["user_id"],
        "title": f"WFH Request {payload.decision.title()}",
        "message": f"Your {req.get('wfh_type', 'regular').title()} WFH request ({req['from_date']}) was {payload.decision} by {current_user.get('name')}." + (f" Note: {payload.note}" if payload.note else ""),
        "type": "wfh_decision",
        "entity_id": request_id,
        "read": False,
        "created_at": now_utc,
    })
    await _record_policy6_audit(current_user, "wfh", f"request_{payload.decision}", request_id, {
        "user_id": req["user_id"], "wfh_type": req.get("wfh_type"), "dates": req.get("dates"),
    })
    return {"message": f"WFH request {payload.decision}", "status": payload.decision}


# ══════════════════════════════════════════════════════════════
# 3. FLEXI-TIME MANAGEMENT (8:30 AM - 10:30 AM, Core 10:30 - 17:30)
# ══════════════════════════════════════════════════════════════
@router.get("/flexi-time/my")
async def get_my_flexi_time(current_user: dict = Depends(get_current_user)):
    settings = await get_settings()
    items = []
    async for r in flexi_time_requests_col.find({"user_id": current_user["id"]}, {"_id": 0}).sort("created_at", -1).limit(50):
        items.append(_serialize_dates(r))
    return {
        "requests": items,
        "rules": {
            "min_start_time": settings.get("flexi_time_min_start", "08:30"),
            "max_start_time": settings.get("flexi_time_max_start", "10:30"),
            "core_hours_start": settings.get("flexi_core_start", "10:30"),
            "core_hours_end": settings.get("flexi_core_end", "17:30"),
            "work_hours": float(settings.get("min_work_hours", 8.0) or 8.0),
            "meal_break_minutes": int(settings.get("meal_break_minutes", 60) or 60),
        },
    }


@router.post("/flexi-time/preview")
async def preview_flexi_time(
    payload: FlexiTimePreviewPayload,
    current_user: dict = Depends(get_current_user),
):
    settings = await get_settings()
    eff_to = payload.effective_to or payload.effective_from
    try:
        win = validate_flexi_time_window(payload.requested_start_time, settings)
    except Exception:
        raise HTTPException(status_code=400, detail="requested_start_time must be HH:MM (e.g. 08:30)")
    cov = await check_team_client_coverage(current_user, payload.effective_from, eff_to, settings)
    return {**win, "team_coverage": cov}


@router.post("/flexi-time/request")
async def request_flexi_time(
    payload: FlexiTimeRequestCreate,
    current_user: dict = Depends(get_current_user),
):
    eff_to = payload.effective_to or payload.effective_from
    try:
        d_from = parse_date(payload.effective_from)
        d_to = parse_date(eff_to)
    except Exception:
        raise HTTPException(status_code=400, detail="effective_from/effective_to must be YYYY-MM-DD")
    if d_to < d_from:
        raise HTTPException(status_code=400, detail="effective_to cannot be before effective_from")

    settings = await get_settings()
    try:
        win = validate_flexi_time_window(payload.requested_start_time, settings)
    except Exception:
        raise HTTPException(status_code=400, detail="requested_start_time must be HH:MM")
    if not win["valid"]:
        raise HTTPException(status_code=400, detail=" ".join(win["errors"]))

    cov = await check_team_client_coverage(current_user, payload.effective_from, eff_to, settings)
    if not cov["coverage_ok"]:
        raise HTTPException(
            status_code=400,
            detail=cov["warning"] or "Team client coverage requirement would be violated.",
        )

    approvers = await resolve_approvers(current_user)
    now_utc = datetime.now(timezone.utc)
    req_doc = {
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "user_name": current_user.get("name"),
        "employee_id": current_user.get("employee_id"),
        "department": current_user.get("department"),
        "requested_start_time": win["requested_start_time"],
        "calculated_end_time": win["calculated_end_time"],
        "work_hours": win["work_hours"],
        "meal_break_hours": win["meal_break_hours"],
        "core_hours_covered": win["core_hours_covered"],
        "core_window": win["core_window"],
        "effective_from": payload.effective_from,
        "effective_to": eff_to,
        "reason": payload.reason.strip(),
        "team_coverage_snapshot": cov,
        "manager_id": approvers.get("l1_manager_id"),
        "manager_name": approvers.get("l1_manager_name"),
        "status": "pending",
        "decision_note": None,
        "decided_by": None,
        "decided_by_name": None,
        "decided_at": None,
        "created_at": now_utc,
        "updated_at": now_utc,
    }
    await flexi_time_requests_col.insert_one(req_doc)

    if approvers.get("l1_manager_id"):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": approvers["l1_manager_id"],
            "title": f"Flexi-Time Request: {current_user.get('name')}",
            "message": f"{current_user.get('name')} requested flexi-time {win['requested_start_time']} - {win['calculated_end_time']} ({payload.effective_from} to {eff_to}).",
            "type": "flexi_time_request",
            "entity_id": req_doc["id"],
            "read": False,
            "created_at": now_utc,
        })

    await _record_policy6_audit(current_user, "flexi_time", "request_created", req_doc["id"], {
        "start": win["requested_start_time"], "end": win["calculated_end_time"], "from": payload.effective_from, "to": eff_to,
    })
    return {"message": "Flexi-time request submitted for manager approval.", "request": _serialize_dates(req_doc)}


@router.get("/flexi-time/inbox")
async def get_flexi_time_inbox(
    status: str = "pending",
    department: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    is_hr_admin = _is_hr_or_admin(current_user)
    q: dict = {}
    if status and status != "all":
        q["status"] = status
    if department and department != "all":
        q["department"] = {"$regex": f"^{department}$", "$options": "i"}
    if not is_hr_admin:
        c_ids = list(_caller_identifiers(current_user))
        sub_ids = [
            u["id"] async for u in users_col.find(
                {"$or": [{"reports_to": {"$in": c_ids}}, {"reporting_manager_id": {"$in": c_ids}}]},
                {"_id": 0, "id": 1},
            )
        ]
        q["$or"] = [{"manager_id": {"$in": c_ids}}, {"user_id": {"$in": sub_ids}}]

    items = []
    async for r in flexi_time_requests_col.find(q, {"_id": 0}).sort("created_at", -1).limit(200):
        items.append(_serialize_dates(r))
    return {"requests": items, "total": len(items)}


@router.post("/flexi-time/{request_id}/decide")
async def decide_flexi_time(
    request_id: str,
    payload: DecisionPayload,
    current_user: dict = Depends(get_current_user),
):
    if payload.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="decision must be 'approved' or 'rejected'")
    req = await flexi_time_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Flexi-time request not found")

    target_user = await users_col.find_one({"id": req["user_id"]}, {"_id": 0})
    is_hr_admin = _is_hr_or_admin(current_user)
    is_mgr = req.get("manager_id") in _caller_identifiers(current_user) or _is_reporting_manager_of(current_user, target_user)
    if not (is_hr_admin or is_mgr):
        raise HTTPException(status_code=403, detail="Only Reporting Manager or HR/Admin can approve or reject flexi-time requests")
    if req["user_id"] == current_user["id"] and not is_hr_admin:
        raise HTTPException(status_code=403, detail="You cannot approve your own flexi-time request")
    if req.get("status") != "pending":
        raise HTTPException(status_code=400, detail=f"Flexi-time request is already {req.get('status')}")

    now_utc = datetime.now(timezone.utc)
    await flexi_time_requests_col.update_one(
        {"id": request_id},
        {"$set": {
            "status": payload.decision,
            "decision_note": payload.note,
            "decided_by": current_user["id"],
            "decided_by_name": current_user.get("name"),
            "decided_at": now_utc,
            "updated_at": now_utc,
        }},
    )

    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": req["user_id"],
        "title": f"Flexi-Time {payload.decision.title()}",
        "message": f"Your flexi-time request ({req['requested_start_time']} - {req['calculated_end_time']} for {req['effective_from']} to {req['effective_to']}) was {payload.decision} by {current_user.get('name')}.",
        "type": "flexi_time_decision",
        "entity_id": request_id,
        "read": False,
        "created_at": now_utc,
    })
    await _record_policy6_audit(current_user, "flexi_time", f"request_{payload.decision}", request_id, {
        "user_id": req["user_id"], "start": req["requested_start_time"], "end": req["calculated_end_time"],
    })
    return {"message": f"Flexi-time request {payload.decision}", "status": payload.decision}


# ══════════════════════════════════════════════════════════════
# 4. UNAUTHORISED ABSENCE (>3 CONSECUTIVE WORKING DAYS) & MISSED CHECKOUT
# ══════════════════════════════════════════════════════════════
@router.post("/missed-checkout/scan")
async def trigger_missed_checkout_scan(current_user: dict = Depends(get_current_user)):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR/Admin can run missed check-out scan")
    res = await flag_missed_checkouts()
    return res


@router.post("/unauthorised-absence/scan")
async def trigger_unauthorised_absence_scan(
    lookback_days: int = Query(default=21, ge=7, le=60),
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR/Admin can scan unauthorised absences")
    res = await scan_unauthorised_absences(lookback_days=lookback_days)
    return res


@router.get("/unauthorised-absence/alerts")
async def get_unauthorised_absence_alerts(
    status: str = "all",
    department: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR/Admin can view unauthorised absence alerts")
    q: dict = {}
    if status and status != "all":
        q["status"] = status
    if department and department != "all":
        q["department"] = {"$regex": f"^{department}$", "$options": "i"}
    alerts = []
    async for a in unauthorised_absence_alerts_col.find(q, {"_id": 0}).sort("created_at", -1).limit(200):
        alerts.append(_serialize_dates(a))
    return {"alerts": alerts, "total": len(alerts)}


@router.post("/unauthorised-absence/{alert_id}/contact-attempt")
async def record_unauthorised_absence_contact_attempt(
    alert_id: str,
    payload: ContactAttemptPayload,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR/Admin can log contact attempts")
    if payload.target not in ("employee", "emergency_contact"):
        raise HTTPException(status_code=400, detail="target must be 'employee' or 'emergency_contact'")

    alert = await unauthorised_absence_alerts_col.find_one({"id": alert_id}, {"_id": 0})
    if not alert:
        raise HTTPException(status_code=404, detail="Unauthorised absence alert not found")

    attempt_doc = {
        "id": str(uuid.uuid4()),
        "target": payload.target,
        "attempt_date": payload.attempt_date or today_ist_str(),
        "method": payload.method,
        "outcome": payload.outcome,
        "notes": payload.notes.strip(),
        "logged_by": current_user["id"],
        "logged_by_name": current_user.get("name"),
        "logged_at": datetime.now(timezone.utc).isoformat(),
    }
    upd_set = {"updated_at": datetime.now(timezone.utc)}
    if payload.target == "employee":
        upd_set["employee_contact_attempted"] = True
    else:
        upd_set["emergency_contact_attempted"] = True

    await unauthorised_absence_alerts_col.update_one(
        {"id": alert_id},
        {"$push": {"contact_attempts": attempt_doc}, "$set": upd_set},
    )
    await _record_policy6_audit(current_user, "unauthorised_absence", "contact_attempt", alert_id, attempt_doc)
    return {"message": "Contact attempt recorded.", "attempt": attempt_doc}


@router.post("/unauthorised-absence/{alert_id}/review")
async def review_unauthorised_absence_alert(
    alert_id: str,
    payload: UnauthorisedAbsenceReviewPayload,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR/Admin can review unauthorised absence alerts")
    valid_statuses = ("contacted_resolved", "leave_regularized", "escalated_for_review", "misconduct_confirmed")
    if payload.status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"status must be one of {valid_statuses}")

    alert = await unauthorised_absence_alerts_col.find_one({"id": alert_id}, {"_id": 0})
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    if payload.status == "misconduct_confirmed":
        if not (alert.get("employee_contact_attempted") and alert.get("emergency_contact_attempted")):
            raise HTTPException(
                status_code=400,
                detail="Policy 6 requires HR to attempt contacting BOTH the employee and their emergency contact before classifying as misconduct.",
            )

    now_utc = datetime.now(timezone.utc)
    await unauthorised_absence_alerts_col.update_one(
        {"id": alert_id},
        {"$set": {
            "status": payload.status,
            "misconduct_classified": payload.status == "misconduct_confirmed",
            "hr_review_notes": payload.notes.strip(),
            "reviewed_by": current_user["id"],
            "reviewed_by_name": current_user.get("name"),
            "reviewed_at": now_utc,
            "updated_at": now_utc,
        }},
    )
    await _record_policy6_audit(current_user, "unauthorised_absence", "hr_review", alert_id, {
        "status": payload.status, "notes": payload.notes.strip(),
    })
    return {"message": f"Alert updated to {payload.status}"}


# ══════════════════════════════════════════════════════════════
# 5. MONTHLY LATE-ARRIVAL REPORT & CENTRALISED POLICY 6 HR DASHBOARD
# ══════════════════════════════════════════════════════════════
@router.get("/reports/late-arrivals")
async def get_monthly_late_arrival_report(
    year_month: Optional[str] = None,
    department: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR/Admin can view monthly late-arrival report")
    ym = year_month or today_ist_str()[:7]
    settings = await get_settings()
    allowed_grace = int(settings.get("allowed_late_marks_per_month", 3))
    every_n = max(1, int(settings.get("late_deduction_every_n_arrivals", 3)))

    user_q: dict = {"user_type": "internal", "status": "active"}
    if department and department != "all":
        user_q["department"] = {"$regex": f"^{department}$", "$options": "i"}
    users = await users_col.find(user_q, {"_id": 0, "id": 1, "name": 1, "employee_id": 1, "department": 1, "reports_to": 1}).to_list(500)
    trackers = {
        t["user_id"]: t
        async for t in late_marks_tracker_col.find({"year_month": ym}, {"_id": 0})
    }

    rows = []
    exceeding_limit = 0
    total_cl_half_days = 0
    total_lwp_half_days = 0
    for u in users:
        tr = trackers.get(u["id"], {})
        grace_used = int(tr.get("grace_used_count", 0) or 0)
        late_count = int(tr.get("late_marks_count", 0) or 0)
        cl_half = int(tr.get("cl_half_days_deducted", 0) or 0)
        lwp_half = int(tr.get("unpaid_half_days_marked", 0) or 0)
        is_exceeding = (grace_used >= allowed_grace and late_count > 0) or late_count >= every_n
        if is_exceeding:
            exceeding_limit += 1
        total_cl_half_days += cl_half
        total_lwp_half_days += lwp_half
        if grace_used > 0 or late_count > 0 or cl_half > 0 or lwp_half > 0:
            rows.append({
                "user_id": u["id"],
                "name": u.get("name"),
                "employee_id": u.get("employee_id") or "—",
                "department": u.get("department") or "General",
                "grace_used": grace_used,
                "grace_limit": allowed_grace,
                "late_arrivals_count": late_count,
                "late_dates": tr.get("late_dates", []),
                "grace_dates": tr.get("grace_dates", []),
                "cl_days_deducted": cl_half * 0.5,
                "unpaid_days_marked": lwp_half * 0.5,
                "monetary_fine_inr": 0,  # Policy 6: LEAMSS never imposes monetary fines for lateness
                "exceeds_limit": is_exceeding,
            })

    rows.sort(key=lambda r: (r["late_arrivals_count"], r["grace_used"]), reverse=True)
    return {
        "year_month": ym,
        "summary": {
            "employees_with_late_or_grace": len(rows),
            "employees_exceeding_limits": exceeding_limit,
            "total_cl_days_deducted": total_cl_half_days * 0.5,
            "total_unpaid_days_marked": total_lwp_half_days * 0.5,
            "monetary_fines_imposed": 0,
        },
        "records": rows,
    }


@router.get("/admin/policy6-dashboard")
async def get_policy6_admin_dashboard(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    department: Optional[str] = None,
    designation: Optional[str] = None,
    employee_id: Optional[str] = None,
    manager_id: Optional[str] = None,
    status: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """Centralised Policy 6 Admin/HR & Reporting Manager Dashboard with all 13 KPIs, dept/designation breakdowns, and filters."""
    is_hr_admin = _is_hr_or_admin(current_user)
    today_d = now_ist().date()
    today_s = today_d.strftime("%Y-%m-%d")
    eff_start = start_date or today_s
    eff_end = end_date or today_s
    ym = eff_end[:7]

    settings = await get_settings()
    await flag_missed_checkouts()

    # Load internal users with optional filters
    all_users = await users_col.find(
        {"user_type": "internal", "status": "active"},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1, "department": 1, "designation": 1, "rbac_role": 1, "role": 1, "reports_to": 1, "reporting_manager_id": 1},
    ).to_list(1000)

    managers_lookup = {}
    for u in all_users:
        managers_lookup[u["id"]] = u.get("name")
        if u.get("employee_id"):
            managers_lookup[u["employee_id"]] = u.get("name")
        if u.get("email"):
            managers_lookup[u["email"]] = u.get("name")

    filtered_users = []
    scoped_users = []
    for u in all_users:
        if not is_hr_admin and not _is_reporting_manager_of(current_user, u) and u["id"] != current_user["id"]:
            continue
        scoped_users.append(u)
        u_desig = (u.get("designation") or u.get("rbac_role") or u.get("role") or "").strip()
        if department and department != "all" and (u.get("department") or "").strip().lower() != department.strip().lower():
            continue
        if designation and designation != "all" and u_desig.lower() != designation.strip().lower():
            continue
        if employee_id and employee_id != "all" and u["id"] != employee_id and u.get("employee_id") != employee_id:
            continue
        if manager_id and manager_id != "all":
            u_mgrs = {u.get("reports_to"), u.get("reporting_manager_id")}
            if manager_id not in u_mgrs:
                continue
        filtered_users.append(u)

    user_ids = [u["id"] for u in filtered_users]
    users_by_id = {u["id"]: u for u in filtered_users}

    # Attendance logs in range
    logs = await attendance_logs_col.find(
        {"user_id": {"$in": user_ids}, "date": {"$gte": eff_start, "$lte": eff_end}},
        {"_id": 0},
    ).sort([("date", -1), ("punch_in_at", -1)]).to_list(5000)

    # Approved leaves overlapping range
    leaves_on_range = await leave_requests_col.find(
        {"user_id": {"$in": user_ids}, "status": "approved", "from_date": {"$lte": eff_end}, "to_date": {"$gte": eff_start}},
        {"_id": 0, "user_id": 1, "from_date": 1, "to_date": 1},
    ).to_list(1000)
    leave_user_ids = {l["user_id"] for l in leaves_on_range}

    # WFH requests in range/month
    wfh_all = await wfh_requests_col.find(
        {"user_id": {"$in": user_ids}, "year_month": ym},
        {"_id": 0},
    ).to_list(1000)
    pending_wfh = sum(1 for w in wfh_all if w.get("status") == "pending")
    approved_wfh_days = sum(int(w.get("total_days", 1)) for w in wfh_all if w.get("status") == "approved")
    approved_wfh_users_in_range = {
        w["user_id"] for w in wfh_all
        if w.get("status") == "approved" and any(eff_start <= d <= eff_end for d in (w.get("dates") or []))
    }

    # Overtime requests in month/range
    ot_all = await overtime_requests_col.find(
        {"user_id": {"$in": user_ids}, "date": {"$gte": eff_start, "$lte": eff_end}},
        {"_id": 0},
    ).to_list(1000)
    ot_pending = sum(1 for o in ot_all if o.get("status") == "pending")
    ot_approved_list = [o for o in ot_all if o.get("status") == "approved"]
    ot_approved_hours = round(sum(float(o.get("payable_overtime_hours") or o.get("expected_hours") or 0) for o in ot_approved_list), 2)

    # Flexi-time pending
    flexi_pending = await flexi_time_requests_col.count_documents({"user_id": {"$in": user_ids}, "status": "pending"})

    # Late marks exceeding limits
    allowed_grace = int(settings.get("allowed_late_marks_per_month", 3))
    every_n = max(1, int(settings.get("late_deduction_every_n_arrivals", 3)))
    late_exceeding = 0
    async for tr in late_marks_tracker_col.find({"user_id": {"$in": user_ids}, "year_month": ym}, {"_id": 0}):
        if (tr.get("grace_used_count", 0) >= allowed_grace and tr.get("late_marks_count", 0) > 0) or tr.get("late_marks_count", 0) >= every_n:
            late_exceeding += 1

    # Unauthorised absence alerts
    unauth_alerts_open = await unauthorised_absence_alerts_col.count_documents({
        "user_id": {"$in": user_ids},
        "status": {"$in": ["open_pending_contact", "escalated_for_review"]},
    })

    # Compute KPIs from logs
    present_uids = set()
    late_count = 0
    half_day_count = 0
    wfh_punch_uids = set()
    incomplete_count = 0
    records = []

    for lg in logs:
        uid = lg.get("user_id")
        u = users_by_id.get(uid, {})
        rec_st = lg.get("status", "present")
        if rec_st == "incomplete" or lg.get("missed_punch_out"):
            derived_st = "incomplete"
            incomplete_count += 1
        elif rec_st == "half_day":
            derived_st = "half_day"
            half_day_count += 1
            present_uids.add(uid)
        elif lg.get("is_late"):
            derived_st = "late"
            late_count += 1
            present_uids.add(uid)
        elif lg.get("work_mode") == "wfh":
            derived_st = "wfh"
            wfh_punch_uids.add(uid)
            present_uids.add(uid)
        else:
            derived_st = "present"
            present_uids.add(uid)

        if status and status != "all" and derived_st != status:
            continue

        mgr_key = u.get("reports_to") or u.get("reporting_manager_id")
        tot_m = lg.get("total_minutes")
        records.append({
            "id": lg.get("id"),
            "user_id": uid,
            "employee_name": u.get("name") or lg.get("user_name"),
            "employee_id": u.get("employee_id") or "—",
            "department": u.get("department") or lg.get("department") or "General",
            "designation": u.get("designation") or u.get("rbac_role") or u.get("role") or "—",
            "manager_name": managers_lookup.get(mgr_key) or mgr_key or "—",
            "date": lg.get("date"),
            "status": derived_st,
            "work_mode": lg.get("work_mode", "office"),
            "punch_in": lg.get("punch_in_at", "")[11:16] if lg.get("punch_in_at") else None,
            "punch_out": lg.get("punch_out_at", "")[11:16] if lg.get("punch_out_at") else None,
            "total_minutes": tot_m,
            "work_hours_str": format_duration_minutes(tot_m) if tot_m is not None else "In Progress",
            "meal_break_minutes": lg.get("meal_break_minutes", 0),
            "overtime_minutes": int(lg.get("overtime_minutes") or 0),
            "approved_overtime_minutes": int(lg.get("payable_overtime_minutes") or lg.get("approved_overtime_minutes") or 0),
            "overtime_amount_inr": int(lg.get("overtime_amount_inr") or 0),
            "is_late": bool(lg.get("is_late")),
            "late_by_minutes": int(lg.get("late_by_minutes") or 0),
            "within_grace": bool(lg.get("within_grace")),
            "missed_punch_out": bool(lg.get("missed_punch_out")),
        })

    remote_uids = wfh_punch_uids | approved_wfh_users_in_range
    absent_uids = [uid for uid in user_ids if uid not in present_uids and uid not in leave_user_ids and uid not in remote_uids]

    # Weekly working-hour summaries for filtered employees (current week containing eff_end)
    ref_d = parse_date(eff_end)
    mon_s = get_week_monday(ref_d).strftime("%Y-%m-%d")
    sun_s = (get_week_monday(ref_d) + timedelta(days=6)).strftime("%Y-%m-%d")
    weekly_target = float(settings.get("weekly_work_hours") or 48.0)
    weekly_target_mins = int(round(weekly_target * 60))

    week_logs = await attendance_logs_col.find(
        {"user_id": {"$in": user_ids}, "date": {"$gte": mon_s, "$lte": sun_s}},
        {"_id": 0, "user_id": 1, "total_minutes": 1, "overtime_minutes": 1, "payable_overtime_minutes": 1},
    ).to_list(5000)
    wk_by_user = {uid: {"worked_minutes": 0, "approved_ot_minutes": 0, "raw_ot_minutes": 0} for uid in user_ids}
    for wl in week_logs:
        uid = wl.get("user_id")
        if uid in wk_by_user:
            wk_by_user[uid]["worked_minutes"] += int(wl.get("total_minutes") or 0)
            wk_by_user[uid]["raw_ot_minutes"] += int(wl.get("overtime_minutes") or 0)
            wk_by_user[uid]["approved_ot_minutes"] += int(wl.get("payable_overtime_minutes") or 0)

    weekly_summaries = []
    for uid, agg in wk_by_user.items():
        u = users_by_id[uid]
        wm = agg["worked_minutes"]
        weekly_summaries.append({
            "user_id": uid,
            "name": u.get("name"),
            "employee_id": u.get("employee_id") or "—",
            "department": u.get("department") or "General",
            "designation": u.get("designation") or u.get("rbac_role") or u.get("role") or "—",
            "worked_minutes": wm,
            "worked_str": format_duration_minutes(wm),
            "remaining_str": format_duration_minutes(max(0, weekly_target_mins - wm)),
            "weekly_target_hours": weekly_target,
            "weekly_overtime_str": format_duration_minutes(max(0, wm - weekly_target_mins)),
            "approved_overtime_str": format_duration_minutes(agg["approved_ot_minutes"]),
            "target_met": wm >= weekly_target_mins,
        })
    weekly_summaries.sort(key=lambda x: x["worked_minutes"], reverse=True)

    dept_summary_map = {}
    desig_summary_map = {}
    for u in filtered_users:
        uid = u["id"]
        d_key = u.get("department") or "General"
        g_key = u.get("designation") or u.get("rbac_role") or u.get("role") or "Unassigned"
        for key, bmap in ((d_key, dept_summary_map), (g_key, desig_summary_map)):
            b = bmap.setdefault(key, {"key": key, "total": 0, "present": 0, "absent": 0, "on_leave": 0, "remote": 0})
            b["total"] += 1
            if uid in present_uids:
                b["present"] += 1
            elif uid in leave_user_ids:
                b["on_leave"] += 1
            elif uid in remote_uids:
                b["remote"] += 1
            else:
                b["absent"] += 1

    return {
        "date_range": {"start": eff_start, "end": eff_end, "week_start": mon_s, "week_end": sun_s},
        "kpis": {
            "total_employees": len(filtered_users),
            "present": len(present_uids),
            "absent": len(absent_uids),
            "on_leave": len(leave_user_ids),
            "working_remotely": len(remote_uids),
            "late_arrivals": late_count,
            "half_day": half_day_count,
            "incomplete_missed_checkout": incomplete_count,
            "overtime_pending": ot_pending,
            "approved_overtime_count": len(ot_approved_list),
            "approved_overtime_hours": ot_approved_hours,
            "pending_wfh": pending_wfh,
            "approved_wfh_days": approved_wfh_days,
            "pending_flexi_time": flexi_pending,
            "exceeding_late_limits": late_exceeding,
            "unauthorised_absence_alerts": unauth_alerts_open,
        },
        "department_summary": sorted(dept_summary_map.values(), key=lambda x: x["total"], reverse=True),
        "designation_summary": sorted(desig_summary_map.values(), key=lambda x: x["total"], reverse=True),
        "filters_meta": {
            "departments": sorted({(u.get("department") or "General") for u in scoped_users}),
            "designations": sorted({(u.get("designation") or u.get("rbac_role") or u.get("role") or "Unassigned") for u in scoped_users}),
            "employees": [{"id": u["id"], "name": u.get("name"), "employee_id": u.get("employee_id"), "department": u.get("department"), "designation": u.get("designation") or u.get("rbac_role")} for u in scoped_users],
            "managers": sorted(
                [{"id": m_id, "name": managers_lookup.get(m_id) or m_id} for m_id in {u.get("reports_to") for u in scoped_users if u.get("reports_to")}],
                key=lambda x: x["name"] or "",
            ),
        },
        "records": records,
        "weekly_summaries": weekly_summaries[:100],
    }
