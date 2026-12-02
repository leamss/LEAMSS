"""Leaves Router — Phase 3A

Endpoints:
- GET  /leaves/types
- GET  /leaves/my-balance
- GET  /leaves/balance/{user_id}
- POST /leaves/validate           — dry-run validation (for live preview)
- POST /leaves/apply              — submit leave request
- GET  /leaves/my-history
- POST /leaves/{id}/cancel
- GET  /leaves/inbox              — manager L1
- GET  /leaves/inbox-final        — final approver
- POST /leaves/{id}/decide        — approve/reject
- GET  /leaves/all                — HR/admin
- GET  /leaves/balance-history    — audit log
"""
import uuid
from datetime import datetime, timezone
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.auth import get_current_user
from core.rbac.dependencies import require_any_permission
from core.database import (
    leave_types_col, leave_balances_col, leave_requests_col,
    leave_balance_history_col, notifications_col, attendance_settings_col,
    users_col, lwp_records_col,
)
from core.attendance_logic import (
    validate_leave_request, deduct_leave_balance, refund_leave_balance,
    parse_date, resolve_approvers, notify_leave_stakeholders, now_ist,
)

router = APIRouter(prefix="/leaves", tags=["Leaves"])


class LeaveApply(BaseModel):
    leave_type_key: str
    from_date: str
    to_date: str
    reason: str = Field(min_length=10)
    handover_to_user_id: Optional[str] = None
    contact_during_leave: Optional[str] = None
    proof_url: Optional[str] = None
    accept_sandwich: bool = False
    is_emergency: bool = False
    exclude_request_id: Optional[str] = None


class LeaveValidate(BaseModel):
    leave_type_key: str
    from_date: str
    to_date: str
    is_emergency: bool = False
    exclude_request_id: Optional[str] = None


class LeaveDecide(BaseModel):
    decision: Optional[str] = "approved"
    note: Optional[str] = None


class LeaveCancelRequest(BaseModel):
    reason: Optional[str] = "Cancellation requested by employee"


class LeaveChangeRequest(BaseModel):
    new_from_date: str
    new_to_date: str
    reason: str = Field(min_length=5)
    accept_sandwich: bool = False


class LeaveChangeApprove(BaseModel):
    new_from_date: Optional[str] = None
    new_to_date: Optional[str] = None
    note: Optional[str] = None


def _serialize_balance(b: dict) -> dict:
    out = {k: v for k, v in b.items() if k != "_id"}
    for f in ("created_at", "updated_at"):
        if isinstance(out.get(f), datetime):
            out[f] = out[f].isoformat()
    return out


def _serialize_request(
    r: dict,
    current_user_role: Optional[str] = None,
    current_user_id: Optional[str] = None,
    reportee_ids: Optional[list] = None,
) -> dict:
    out = {k: v for k, v in r.items() if k != "_id"}
    for f in ("created_at", "decided_at_l1", "decided_at_final", "cancelled_at", "applied_at", "decided_at", "rejected_at"):
        if isinstance(out.get(f), datetime):
            out[f] = out[f].isoformat()

    is_admin = current_user_role in ("admin_owner", "admin")
    is_hr_head = current_user_role in ("hr_head", "hr_admin")
    is_rm = bool(
        current_user_id
        and (
            out.get("manager_id") == current_user_id
            or (reportee_ids and out.get("user_id") in reportee_ids)
        )
    )
    is_self = bool(current_user_id and out.get("user_id") == current_user_id)

    # Approve option: HR Head, Admin, or the employee's Reporting Manager
    out["can_approve"] = (is_admin or is_hr_head or is_rm) and not (is_self and not is_admin)

    # Compute admin rejection eligibility
    from_d = None
    try:
        from_d = parse_date(out.get("from_date", ""))
    except Exception:
        pass
    today = now_ist().date()
    if from_d:
        out["is_before_leave_day"] = today < from_d
        out["is_on_or_after_leave_day"] = today >= from_d
        # Admin can ONLY reject an approved leave strictly BEFORE the leave day.
        # On or after the leave day, this option vanishes completely.
        out["can_admin_reject"] = (
            out.get("status") == "approved"
            and today < from_d
            and is_admin
        )
        # Admin can ALSO re-approve a rejected leave strictly BEFORE the leave day.
        # On or after the leave day, this option vanishes completely.
        out["can_admin_approve"] = (
            out.get("status") == "rejected"
            and today < from_d
            and is_admin
        )
    else:
        out["is_before_leave_day"] = False
        out["is_on_or_after_leave_day"] = False
        out["can_admin_reject"] = False
        out["can_admin_approve"] = False
    return out


# ──────────────────────────────────────────────────────────────
# Leave types
# ──────────────────────────────────────────────────────────────
@router.get("/types")
async def list_leave_types(current_user: dict = Depends(get_current_user)):
    items = []
    async for lt in leave_types_col.find({"is_active": True}, {"_id": 0}).sort("sort_order", 1):
        items.append(lt)
    return items


# ──────────────────────────────────────────────────────────────
# My balance
# ──────────────────────────────────────────────────────────────
@router.get("/my-balance")
async def my_balance(
    year: Optional[int] = None,
    current_user: dict = Depends(get_current_user),
):
    year = year or now_ist().year
    user_id = current_user["id"]

    settings = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0}) or {}
    sl_quota = int(settings.get("sl_annual_quota", 6))
    cl_quota = int(settings.get("cl_annual_quota", 12))
    cl_monthly = int(settings.get("cl_monthly_cap", settings.get("monthly_cl_limit", 1)))

    # Real-time recurring credit catch-up
    try:
        from routers.hr_admin import auto_credit_recurring_leave_quotas
        await auto_credit_recurring_leave_quotas()
    except Exception:
        pass

    types = []
    async for lt in leave_types_col.find({"is_active": True}, {"_id": 0}).sort("sort_order", 1):
        types.append(lt)

    balances = {}
    async for b in leave_balances_col.find({"user_id": user_id, "year": year}, {"_id": 0}):
        balances[b["leave_type_key"]] = b

    out = []
    for lt in types:
        b = balances.get(lt["key"])
        ym = now_ist().strftime("%Y-%m")
        used_this_month = (b.get("monthly_used", {}) if b else {}).get(ym, 0)

        annual_quota = lt.get("annual_quota", 0)
        avail = float((b or {}).get("available", 0))
        earned_val = float((b or {}).get("earned", 0))
        used_val = float((b or {}).get("used", 0))

        if lt["key"] == "sick_leave":
            annual_quota = lt.get("annual_quota") if lt.get("annual_quota") is not None else sl_quota
            if b:
                # If opening was legacy 12 seed, fix to quota
                if b.get("available") == 12 and used_val == 0:
                    avail = float(annual_quota)
                    # Persist fix to database
                    await leave_balances_col.update_one(
                        {"user_id": user_id, "leave_type_key": "sick_leave", "year": year},
                        {"$set": {"available": annual_quota, "opening_balance": annual_quota}}
                    )
                else:
                    avail = max(0.0, min(avail, float(annual_quota - used_val)))
            else:
                avail = float(annual_quota)

        elif lt["key"] == "casual_leave":
            annual_quota = lt.get("annual_quota") if lt.get("annual_quota") is not None else cl_quota
            freq = (lt.get("credit_frequency") or "quarterly").lower()
            cycle_days = float(lt.get("credit_days_per_cycle") or (annual_quota / 4.0 if freq == "quarterly" else annual_quota))
            is_cf = bool(lt.get("carry_forward", False))

            period_credits = (b or {}).get("period_credits", {}) if b else {}
            current_quarter = ((now_ist().month - 1) // 3) + 1
            current_period_key = f"Q{current_quarter}_{year}" if freq == "quarterly" else (
                f"{year}_{now_ist().month:02d}" if freq == "monthly" else f"annual_{year}"
            )
            credited_this_period = period_credits.get(current_period_key)

            if not is_cf:
                # Carry forward is NOT selected:
                # The available balance is strictly how much was credited for this period minus used!
                credit_amount = float(credited_this_period) if credited_this_period is not None else cycle_days
                avail = max(0.0, credit_amount - used_val)
                # Keep balance record in sync
                if b and b.get("available") != avail:
                    await leave_balances_col.update_one(
                        {"user_id": user_id, "leave_type_key": "casual_leave", "year": year},
                        {"$set": {"available": avail, f"period_credits.{current_period_key}": credit_amount}}
                    )
            else:
                # Carry forward IS selected: balance retains carried forward days + cycle credit
                avail = max(0.0, float((b or {}).get("available", cycle_days)))

        elif lt["key"] == "earned_leave":
            # Earned Leave is accrual-based (1d / 20 work days after 180d service) granted by Admin/HR
            # If the balance document still has the old dummy 24 seed without any admin grant, reset to 0
            if b and b.get("earned", 0) == 0 and b.get("available") == 24:
                avail = 0.0
                earned_val = 0.0
                # Persist fix to database
                await leave_balances_col.update_one(
                    {"user_id": user_id, "leave_type_key": "earned_leave", "year": year},
                    {"$set": {"available": 0, "opening_balance": 0, "earned": 0}}
                )
            else:
                avail = float((b or {}).get("available", earned_val))
            annual_quota = earned_val
        elif lt["key"] in ("lwp", "comp_off"):
            annual_quota = 0
            avail = float((b or {}).get("available", 0))
        else:
            if not b:
                avail = float(annual_quota)

        freq = (lt.get("credit_frequency") or "annually").lower()
        cycle_days_val = float(lt.get("credit_days_per_cycle") or (annual_quota / 4.0 if freq == "quarterly" else (annual_quota / 12.0 if freq == "monthly" else annual_quota)))

        out.append({
            "leave_type_key": lt["key"],
            "leave_type_name": lt["name"],
            "short_code": lt["short_code"],
            "color": lt["color"],
            "annual_quota": annual_quota,
            "credit_frequency": freq,
            "credit_days_per_cycle": cycle_days_val,
            "carry_forward": bool(lt.get("carry_forward", False)),
            "carry_forward_cap": int(lt.get("carry_forward_cap", 0)),
            "last_credit_period": (b or {}).get("last_credit_period", ""),
            "last_credit_date": (b or {}).get("last_credit_date", ""),
            "monthly_cap": lt.get("monthly_cap") if (lt.get("monthly_cap") is not None and lt.get("monthly_cap") > 0) else (cl_monthly if lt["key"] == "casual_leave" else lt.get("monthly_cap", 0)),
            "max_consecutive": lt.get("max_consecutive", 0),
            "opening_balance": (b or {}).get("opening_balance", 0),
            "used": used_val,
            "earned": earned_val,
            "available": avail,
            "carried_forward": (b or {}).get("carried_forward", 0),
            "used_this_month": used_this_month,
            "sort_order": lt.get("sort_order", 99),
        })
    return {"year": year, "balances": out}


@router.get("/balance/{user_id}")
async def get_user_balance(
    user_id: str,
    year: Optional[int] = None,
    current_user: dict = Depends(require_any_permission(
        "leave.view.team", "leave.view.dept", "leave.view.all"
    )),
):
    year = year or now_ist().year
    items = []
    async for b in leave_balances_col.find({"user_id": user_id, "year": year}, {"_id": 0}):
        items.append(_serialize_balance(b))
    return items


# ──────────────────────────────────────────────────────────────
# Validate (dry-run)
# ──────────────────────────────────────────────────────────────
@router.post("/validate")
async def validate_leave(
    payload: LeaveValidate,
    current_user: dict = Depends(get_current_user),
):
    result = await validate_leave_request(
        user_id=current_user["id"],
        leave_type_key=payload.leave_type_key,
        from_date_str=payload.from_date,
        to_date_str=payload.to_date,
        is_emergency=payload.is_emergency,
        exclude_request_id=payload.exclude_request_id,
    )
    return result


# ──────────────────────────────────────────────────────────────
# Apply
# ──────────────────────────────────────────────────────────────
@router.post("/apply")
async def apply_leave(
    payload: LeaveApply,
    current_user: dict = Depends(require_any_permission("leave.apply.own")),
):
    result = await validate_leave_request(
        user_id=current_user["id"],
        leave_type_key=payload.leave_type_key,
        from_date_str=payload.from_date,
        to_date_str=payload.to_date,
        is_emergency=payload.is_emergency,
        exclude_request_id=payload.exclude_request_id,
    )
    if not result["ok"]:
        raise HTTPException(status_code=400, detail={
            "errors": result["errors"],
            "warnings": result["warnings"],
            "days_breakdown": result.get("days_breakdown"),
        })

    if result["days_breakdown"]["is_sandwich"] and not payload.accept_sandwich:
        raise HTTPException(status_code=400, detail={
            "requires_acknowledgement": True,
            "warnings": result["warnings"],
            "days_breakdown": result["days_breakdown"],
            "message": "Sandwich leave detected. Re-submit with accept_sandwich=true to confirm.",
        })

    approvers = await resolve_approvers(current_user)
    request_id = str(uuid.uuid4())
    from_d = parse_date(payload.from_date)
    month_key = payload.from_date[:7] if payload.leave_type_key == "casual_leave" else None

    # Immediate balance deduction upon application
    await deduct_leave_balance(
        user_id=current_user["id"],
        leave_type_key=payload.leave_type_key,
        year=from_d.year,
        days=result["total_days"],
        request_id=request_id,
        reason=f"Leave applied: {payload.from_date} to {payload.to_date}" + (" [Emergency]" if payload.is_emergency else ""),
        triggered_by=current_user["id"],
        month_key=month_key,
    )

    now = datetime.now(timezone.utc)
    req = {
        "id": request_id,
        "user_id": current_user["id"],
        "user_name": current_user.get("name"),
        "user_email": current_user.get("email"),
        "user_employee_id": current_user.get("employee_id"),
        "department": current_user.get("department"),
        "designation": current_user.get("designation"),
        "leave_type_key": payload.leave_type_key,
        "leave_type_name": result.get("leave_type_name"),
        "from_date": payload.from_date,
        "to_date": payload.to_date,
        "total_days": result["total_days"],
        "working_days": result["working_days"],
        "is_sandwich": result["days_breakdown"]["is_sandwich"],
        "weekend_included": result["days_breakdown"]["weekend_included"],
        "counted_dates": result["days_breakdown"]["counted_dates"],
        "reason": payload.reason,
        "handover_to_user_id": payload.handover_to_user_id,
        "contact_during_leave": payload.contact_during_leave,
        "proof_url": payload.proof_url,
        "is_emergency": payload.is_emergency,
        "balance_deducted": True,
        "deducted_days": result["total_days"],
        "manager_id": approvers.get("l1_manager_id"),
        "manager_name": approvers.get("l1_manager_name"),
        "admin_ids": approvers.get("admin_ids", []),
        "hr_head_ids": approvers.get("hr_head_ids", []),
        "status": "pending",
        "warnings": result.get("warnings", []),
        "applied_at": now,
        "created_at": now,
        "audit_trail": [
            {
                "action": "applied",
                "actor_id": current_user["id"],
                "actor_name": current_user.get("name"),
                "actor_role": "Employee",
                "timestamp": now.isoformat(),
                "note": payload.reason,
                "days": result["total_days"],
                "is_emergency": payload.is_emergency,
            }
        ],
    }
    await leave_requests_col.insert_one(req)

    # Dispatch notifications to Employee, Reporting Manager, Admin, and HR Head
    await notify_leave_stakeholders("applied", req, current_user, payload.reason)

    return {
        "message": "Leave applied successfully (balance deducted & routed to RM, Admin, HR Head)",
        "request_id": request_id,
        "status": "pending",
        "total_days": result["total_days"],
        "is_emergency": payload.is_emergency,
        "warnings": result.get("warnings", []),
    }


# ──────────────────────────────────────────────────────────────
# My history
# ──────────────────────────────────────────────────────────────
@router.get("/my-history")
async def my_history(
    status: Optional[str] = None,
    limit: int = 50,
    current_user: dict = Depends(get_current_user),
):
    q = {"user_id": current_user["id"]}
    if status:
        q["status"] = status
    items = []
    async for r in leave_requests_col.find(q, {"_id": 0}).sort("created_at", -1).limit(limit):
        items.append(_serialize_request(r, current_user.get("rbac_role")))
    return items


# ──────────────────────────────────────────────────────────────
# Cancel & Date Change Workflow
# ──────────────────────────────────────────────────────────────
@router.post("/{request_id}/cancel")
async def cancel_leave(
    request_id: str,
    payload: Optional[LeaveCancelRequest] = None,
    current_user: dict = Depends(get_current_user),
):
    req = await leave_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Leave request not found")

    user_id = current_user["id"]
    role = current_user.get("rbac_role", "")
    is_admin = role in ("admin_owner", "admin")
    is_hr_head = role in ("hr_head", "hr_admin")
    is_reporting_manager = (
        req.get("manager_id") == user_id
        or (req.get("user_id") and await users_col.count_documents({"id": req["user_id"], "reports_to": user_id}) > 0)
    )
    is_owner = (req["user_id"] == user_id)

    if not (is_owner or is_admin or is_hr_head or is_reporting_manager):
        raise HTTPException(status_code=403, detail="You do not have permission to cancel this leave")

    now = datetime.now(timezone.utc)
    from_d = parse_date(req["from_date"])
    today = now_ist().date()
    reason = (payload.reason if payload and payload.reason else ("Cancelled by employee" if is_owner else "Cancelled by manager/admin"))

    # Cannot cancel leaves that are in the past or on/after leave day
    if today >= from_d:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel a leave on or after the leave start date ({req['from_date']})."
        )

    # Case A: Owner cancelling a PENDING leave OR Approver directly cancelling
    if req["status"] in ("pending", "pending_l1", "pending_final") or (not is_owner and (is_admin or is_hr_head or is_reporting_manager)):
        role_label = "Employee" if is_owner else ("Admin" if is_admin else ("HR Head" if is_hr_head else "Manager"))
        audit_entry = {
            "action": "cancelled",
            "actor_id": user_id,
            "actor_name": current_user.get("name"),
            "actor_role": role_label,
            "timestamp": now.isoformat(),
            "refunded_days": req.get("total_days", 0),
            "note": reason,
        }

        await leave_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "cancelled",
                    "cancelled_at": now,
                    "cancelled_by": user_id,
                    "cancelled_by_role": role_label,
                    "cancellation_requested": False,
                },
                "$push": {"audit_trail": audit_entry},
            }
        )

        # Refund the balance
        month_key = req["from_date"][:7] if req["leave_type_key"] == "casual_leave" else None
        await refund_leave_balance(
            user_id=req["user_id"],
            leave_type_key=req["leave_type_key"],
            year=from_d.year,
            days=req["total_days"],
            request_id=request_id,
            reason=f"Cancelled by {role_label}: {req['from_date']} to {req['to_date']}",
            triggered_by=user_id,
            month_key=month_key,
        )

        await notify_leave_stakeholders("cancelled", req, {**current_user, "role_label": role_label}, reason)
        return {
            "message": f"Leave request cancelled and {req['total_days']} day(s) refunded to employee bucket",
            "status": "cancelled",
            "refunded_days": req["total_days"],
        }

    # Case B: Owner requesting cancellation of an already APPROVED leave
    if req["status"] == "approved" and is_owner:
        audit_entry = {
            "action": "cancellation_requested",
            "actor_id": user_id,
            "actor_name": current_user.get("name"),
            "actor_role": "Employee",
            "timestamp": now.isoformat(),
            "reason": reason,
        }
        await leave_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "cancellation_requested": True,
                    "cancellation_reason": reason,
                    "cancellation_requested_at": now,
                    "cancellation_requested_by": user_id,
                },
                "$push": {"audit_trail": audit_entry},
            }
        )
        await notify_leave_stakeholders("cancellation_requested", req, current_user)
        return {
            "message": "Cancellation request submitted to Reporting Manager, HR Head, and Admin for confirmation",
            "cancellation_requested": True,
        }

    raise HTTPException(status_code=400, detail=f"Cannot cancel leave with status '{req['status']}'")


@router.post("/{request_id}/approve-cancel")
async def approve_cancel_leave(
    request_id: str,
    payload: Optional[LeaveDecide] = None,
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l1", "leave.approve.l2", "leave.approve.final"
    )),
):
    req = await leave_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Leave request not found")

    user_id = current_user["id"]
    role = current_user.get("rbac_role", "")
    is_admin = role in ("admin_owner", "admin")
    is_hr_head = role in ("hr_head", "hr_admin")
    is_reporting_manager = (
        req.get("manager_id") == user_id
        or (req.get("user_id") and await users_col.count_documents({"id": req["user_id"], "reports_to": user_id}) > 0)
    )

    if not (is_admin or is_hr_head or is_reporting_manager):
        raise HTTPException(status_code=403, detail="Only the Reporting Manager, HR Head, or Admin can approve leave cancellation.")

    from_d = parse_date(req["from_date"])
    today = now_ist().date()
    if today >= from_d:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot cancel on or after the leave start date ({req['from_date']})."
        )

    now = datetime.now(timezone.utc)
    role_label = "Admin" if is_admin else ("HR Head" if is_hr_head else "Reporting Manager")
    note = (payload and payload.note) or req.get("cancellation_reason") or f"Cancellation approved by {role_label}"

    audit_entry = {
        "action": "cancellation_approved",
        "actor_id": user_id,
        "actor_name": current_user.get("name"),
        "actor_role": role_label,
        "timestamp": now.isoformat(),
        "note": note,
        "refunded_days": req.get("total_days", 0),
    }

    await leave_requests_col.update_one(
        {"id": request_id},
        {
            "$set": {
                "status": "cancelled",
                "cancelled_at": now,
                "cancelled_by": user_id,
                "cancelled_by_role": role_label,
                "cancellation_requested": False,
            },
            "$push": {"audit_trail": audit_entry},
        }
    )

    # Refund balance back to employee
    month_key = req["from_date"][:7] if req["leave_type_key"] == "casual_leave" else None
    await refund_leave_balance(
        user_id=req["user_id"],
        leave_type_key=req["leave_type_key"],
        year=from_d.year,
        days=req["total_days"],
        request_id=request_id,
        reason=f"Cancellation approved by {role_label}: {req['from_date']} to {req['to_date']}",
        triggered_by=user_id,
        month_key=month_key,
    )

    await notify_leave_stakeholders("cancelled", req, {**current_user, "role_label": role_label}, note)
    return {
        "message": f"Leave cancellation approved by {role_label} and {req['total_days']} day(s) credited back to employee bucket",
        "refunded_days": req["total_days"],
    }


@router.post("/{request_id}/reject-cancel")
async def reject_cancel_leave(
    request_id: str,
    payload: Optional[LeaveDecide] = None,
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l1", "leave.approve.l2", "leave.approve.final"
    )),
):
    req = await leave_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Leave request not found")

    user_id = current_user["id"]
    role = current_user.get("rbac_role", "")
    is_admin = role in ("admin_owner", "admin")
    is_hr_head = role in ("hr_head", "hr_admin")
    is_reporting_manager = (
        req.get("manager_id") == user_id
        or (req.get("user_id") and await users_col.count_documents({"id": req["user_id"], "reports_to": user_id}) > 0)
    )

    if not (is_admin or is_hr_head or is_reporting_manager):
        raise HTTPException(status_code=403, detail="Only the Reporting Manager, HR Head, or Admin can act on this.")

    now = datetime.now(timezone.utc)
    role_label = "Admin" if is_admin else ("HR Head" if is_hr_head else "Reporting Manager")
    note = (payload and payload.note) if (payload and payload.note) else "Cancellation request rejected"

    await leave_requests_col.update_one(
        {"id": request_id},
        {
            "$set": {
                "cancellation_requested": False,
            },
            "$push": {
                "audit_trail": {
                    "action": "cancellation_rejected",
                    "actor_id": user_id,
                    "actor_name": current_user.get("name"),
                    "actor_role": role_label,
                    "timestamp": now.isoformat(),
                    "note": note,
                }
            },
        }
    )
    return {"message": "Cancellation request rejected; leave remains active"}


@router.post("/{request_id}/request-change")
async def request_date_change(
    request_id: str,
    payload: LeaveChangeRequest,
    current_user: dict = Depends(get_current_user),
):
    req = await leave_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Leave request not found")

    user_id = current_user["id"]
    is_owner = (req["user_id"] == user_id)
    role = current_user.get("rbac_role", "")
    is_admin = role in ("admin_owner", "admin")
    is_hr_head = role in ("hr_head", "hr_admin")
    is_reporting_manager = (
        req.get("manager_id") == user_id
        or (req.get("user_id") and await users_col.count_documents({"id": req["user_id"], "reports_to": user_id}) > 0)
    )

    if not (is_owner or is_admin or is_hr_head or is_reporting_manager):
        raise HTTPException(status_code=403, detail="You do not have permission to modify this leave")

    if req["status"] not in ("pending", "pending_l1", "pending_final", "approved"):
        raise HTTPException(status_code=400, detail=f"Cannot change dates for leave with status '{req['status']}'")

    from_d = parse_date(req["from_date"])
    new_from_d = parse_date(payload.new_from_date)
    new_to_d = parse_date(payload.new_to_date)
    today = now_ist().date()

    if today >= from_d or today >= new_from_d:
        raise HTTPException(
            status_code=400,
            detail="Cannot modify leave dates on or after the leave start date. Changes must be made in advance."
        )

    # Validate the proposed new date range
    validation = await validate_leave_request(
        user_id=req["user_id"],
        leave_type_key=req["leave_type_key"],
        from_date_str=payload.new_from_date,
        to_date_str=payload.new_to_date,
        is_emergency=req.get("is_emergency", False),
    )

    old_days = float(req.get("total_days", 1))
    new_days = float(validation["total_days"])
    delta = new_days - old_days

    # Check effective balance (current available + days already held by this request)
    bal = await leave_balances_col.find_one(
        {"user_id": req["user_id"], "leave_type_key": req["leave_type_key"], "year": new_from_d.year},
        {"_id": 0, "available": 1}
    )
    current_avail = float((bal or {}).get("available", 0))
    effective_avail = current_avail + old_days

    # Filter out self overlap & adjust balance check for existing days held
    real_errors = []
    for err in validation.get("errors", []):
        if "Overlapping leave request exists" in err and req["id"][:8] in err:
            continue
        if "Insufficient" in err and "balance" in err:
            if effective_avail >= new_days:
                continue
        real_errors.append(err)

    if real_errors:
        raise HTTPException(status_code=400, detail={"errors": real_errors, "warnings": validation.get("warnings", [])})

    now = datetime.now(timezone.utc)
    role_label = "Employee" if is_owner else ("Admin" if is_admin else ("HR Head" if is_hr_head else "Manager"))

    # If leave is PENDING or caller is Approver (Admin/HR/RM): apply directly!
    if req["status"] in ("pending", "pending_l1", "pending_final") or (not is_owner and (is_admin or is_hr_head or is_reporting_manager)):
        if delta > 0:
            # Check balance
            bal = await leave_balances_col.find_one(
                {"user_id": req["user_id"], "leave_type_key": req["leave_type_key"], "year": new_from_d.year},
                {"_id": 0, "available": 1}
            )
            avail = float((bal or {}).get("available", 0))
            if avail < delta:
                raise HTTPException(
                    status_code=400,
                    detail=f"Insufficient leave balance. You need {delta} additional day(s), but only have {avail} available."
                )

            await deduct_leave_balance(
                user_id=req["user_id"],
                leave_type_key=req["leave_type_key"],
                year=new_from_d.year,
                days=delta,
                request_id=request_id,
                reason=f"Date change: {payload.new_from_date} to {payload.new_to_date} (+{delta} days)",
                triggered_by=user_id,
            )
        elif delta < 0:
            await refund_leave_balance(
                user_id=req["user_id"],
                leave_type_key=req["leave_type_key"],
                year=new_from_d.year,
                days=abs(delta),
                request_id=request_id,
                reason=f"Date change: {payload.new_from_date} to {payload.new_to_date} (-{abs(delta)} days refunded)",
                triggered_by=user_id,
            )

        await leave_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "from_date": payload.new_from_date,
                    "to_date": payload.new_to_date,
                    "total_days": new_days,
                    "working_days": validation["working_days"],
                    "counted_dates": validation["days_breakdown"]["counted_dates"],
                    "is_sandwich": validation["days_breakdown"]["is_sandwich"],
                    "weekend_included": validation["days_breakdown"]["weekend_included"],
                    "change_requested": False,
                },
                "$push": {
                    "audit_trail": {
                        "action": "dates_modified_by_employee" if is_owner else "dates_modified_by_approver",
                        "actor_id": user_id,
                        "actor_name": current_user.get("name"),
                        "actor_role": role_label,
                        "timestamp": now.isoformat(),
                        "old_from": req["from_date"],
                        "old_to": req["to_date"],
                        "old_days": old_days,
                        "new_from": payload.new_from_date,
                        "new_to": payload.new_to_date,
                        "new_days": new_days,
                        "delta": delta,
                        "reason": payload.reason,
                    }
                },
            }
        )
        return {
            "message": f"Leave dates updated to {payload.new_from_date} → {payload.new_to_date}. Balance adjusted ({'+' if delta > 0 else ''}{delta} days).",
            "total_days": new_days,
            "delta": delta,
            "direct_updated": True,
        }

    # Approved leave: Employee submits date change request for Manager / HR Head / Admin approval
    if delta > 0:
        bal = await leave_balances_col.find_one(
            {"user_id": current_user["id"], "leave_type_key": req["leave_type_key"], "year": new_from_d.year},
            {"_id": 0, "available": 1}
        )
        avail = float((bal or {}).get("available", 0))
        if avail < delta:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient leave balance for date extension. Available: {avail}, needed additional: {delta}"
            )

    await leave_requests_col.update_one(
        {"id": request_id},
        {
            "$set": {
                "change_requested": True,
                "proposed_from_date": payload.new_from_date,
                "proposed_to_date": payload.new_to_date,
                "proposed_total_days": new_days,
                "proposed_working_days": validation["working_days"],
                "proposed_counted_dates": validation["days_breakdown"]["counted_dates"],
                "proposed_is_sandwich": validation["days_breakdown"]["is_sandwich"],
                "proposed_weekend_included": validation["days_breakdown"]["weekend_included"],
                "proposed_reason": payload.reason,
                "change_requested_at": now,
                "change_delta_days": delta,
            },
            "$push": {
                "audit_trail": {
                    "action": "date_change_requested",
                    "actor_id": user_id,
                    "actor_name": current_user.get("name"),
                    "actor_role": "Employee",
                    "timestamp": now.isoformat(),
                    "old_from": req["from_date"],
                    "old_to": req["to_date"],
                    "new_from": payload.new_from_date,
                    "new_to": payload.new_to_date,
                    "new_days": new_days,
                    "delta": delta,
                    "reason": payload.reason,
                }
            },
        }
    )
    return {
        "message": f"Date change request submitted for manager/admin approval. Proposed duration: {new_days} days ({'+' if delta > 0 else ''}{delta} days delta).",
        "proposed_total_days": new_days,
        "delta": delta,
        "direct_updated": False,
    }


@router.post("/{request_id}/approve-change")
async def approve_date_change(
    request_id: str,
    payload: Optional[LeaveChangeApprove] = None,
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l1", "leave.approve.l2", "leave.approve.final"
    )),
):
    req = await leave_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Leave request not found")

    user_id = current_user["id"]
    role = current_user.get("rbac_role", "")
    is_admin = role in ("admin_owner", "admin")
    is_hr_head = role in ("hr_head", "hr_admin")
    is_reporting_manager = (
        req.get("manager_id") == user_id
        or (req.get("user_id") and await users_col.count_documents({"id": req["user_id"], "reports_to": user_id}) > 0)
    )

    if not (is_admin or is_hr_head or is_reporting_manager):
        raise HTTPException(status_code=403, detail="Only the Reporting Manager, HR Head, or Admin can approve date changes.")

    target_from = (payload and payload.new_from_date) or req.get("proposed_from_date") or req["from_date"]
    target_to = (payload and payload.new_to_date) or req.get("proposed_to_date") or req["to_date"]

    from_d = parse_date(target_from)
    to_d = parse_date(target_to)
    today = now_ist().date()
    if today >= from_d:
        raise HTTPException(
            status_code=400,
            detail="Cannot set leave dates on or after today. Actions must be taken prior to the start date."
        )

    validation = await validate_leave_request(
        user_id=req["user_id"],
        leave_type_key=req["leave_type_key"],
        from_date_str=target_from,
        to_date_str=target_to,
        is_emergency=req.get("is_emergency", False),
    )

    old_days = float(req.get("total_days", 1))
    new_days = float(validation["total_days"])
    delta = new_days - old_days

    # Check effective balance (current available + days already held by this request)
    bal = await leave_balances_col.find_one(
        {"user_id": req["user_id"], "leave_type_key": req["leave_type_key"], "year": from_d.year},
        {"_id": 0, "available": 1}
    )
    current_avail = float((bal or {}).get("available", 0))
    effective_avail = current_avail + old_days

    real_errors = []
    for e in validation.get("errors", []):
        if "Overlapping leave request exists" in e and req["id"][:8] in e:
            continue
        if "Insufficient" in e and "balance" in e:
            if effective_avail >= new_days:
                continue
        real_errors.append(e)

    if real_errors:
        raise HTTPException(status_code=400, detail={"errors": real_errors})

    if delta > 0:
        bal = await leave_balances_col.find_one(
            {"user_id": req["user_id"], "leave_type_key": req["leave_type_key"], "year": from_d.year},
            {"_id": 0, "available": 1}
        )
        avail = float((bal or {}).get("available", 0))
        if avail < delta:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient leave balance. Employee needs {delta} more day(s), but only have {avail} available."
            )

        await deduct_leave_balance(
            user_id=req["user_id"],
            leave_type_key=req["leave_type_key"],
            year=from_d.year,
            days=delta,
            request_id=request_id,
            reason=f"Leave dates changed to {target_from} → {target_to} (+{delta} days deducted)",
            triggered_by=user_id,
        )
    elif delta < 0:
        await refund_leave_balance(
            user_id=req["user_id"],
            leave_type_key=req["leave_type_key"],
            year=from_d.year,
            days=abs(delta),
            request_id=request_id,
            reason=f"Leave dates changed to {target_from} → {target_to} (-{abs(delta)} days refunded)",
            triggered_by=user_id,
        )

    now = datetime.now(timezone.utc)
    role_label = "Admin" if is_admin else ("HR Head" if is_hr_head else "Reporting Manager")
    note = (payload and payload.note) or req.get("proposed_reason") or f"Date change approved by {role_label}"

    audit_entry = {
        "action": "dates_changed_by_approver",
        "actor_id": user_id,
        "actor_name": current_user.get("name"),
        "actor_role": role_label,
        "timestamp": now.isoformat(),
        "old_from": req["from_date"],
        "old_to": req["to_date"],
        "old_days": old_days,
        "new_from": target_from,
        "new_to": target_to,
        "new_days": new_days,
        "delta": delta,
        "note": note,
    }

    await leave_requests_col.update_one(
        {"id": request_id},
        {
            "$set": {
                "from_date": target_from,
                "to_date": target_to,
                "total_days": new_days,
                "working_days": validation["working_days"],
                "counted_dates": validation["days_breakdown"]["counted_dates"],
                "is_sandwich": validation["days_breakdown"]["is_sandwich"],
                "weekend_included": validation["days_breakdown"]["weekend_included"],
                "change_requested": False,
            },
            "$push": {"audit_trail": audit_entry},
        }
    )

    await notify_leave_stakeholders("date_changed", req, {**current_user, "role_label": role_label}, note)
    return {
        "message": f"Leave dates updated to {target_from} → {target_to}. Balance adjusted ({'+' if delta > 0 else ''}{delta} days).",
        "new_total_days": new_days,
        "delta": delta,
    }


@router.post("/{request_id}/reject-change")
async def reject_date_change(
    request_id: str,
    payload: Optional[LeaveDecide] = None,
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l1", "leave.approve.l2", "leave.approve.final"
    )),
):
    req = await leave_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Leave request not found")

    user_id = current_user["id"]
    role = current_user.get("rbac_role", "")
    is_admin = role in ("admin_owner", "admin")
    is_hr_head = role in ("hr_head", "hr_admin")
    is_reporting_manager = (
        req.get("manager_id") == user_id
        or (req.get("user_id") and await users_col.count_documents({"id": req["user_id"], "reports_to": user_id}) > 0)
    )

    if not (is_admin or is_hr_head or is_reporting_manager):
        raise HTTPException(status_code=403, detail="Only the Reporting Manager, HR Head, or Admin can act on this.")

    now = datetime.now(timezone.utc)
    role_label = "Admin" if is_admin else ("HR Head" if is_hr_head else "Reporting Manager")
    note = (payload and payload.note) if (payload and payload.note) else "Date change rejected by approver"

    await leave_requests_col.update_one(
        {"id": request_id},
        {
            "$set": {
                "change_requested": False,
            },
            "$push": {
                "audit_trail": {
                    "action": "date_change_rejected",
                    "actor_id": user_id,
                    "actor_name": current_user.get("name"),
                    "actor_role": role_label,
                    "timestamp": now.isoformat(),
                    "note": note,
                }
            },
        }
    )
    return {"message": "Date change rejected; original leave dates preserved"}


# ──────────────────────────────────────────────────────────────
# Approver Inbox (Reporting Manager, Admin, HR Head)
# ──────────────────────────────────────────────────────────────
@router.get("/inbox")
async def manager_inbox(
    status: str = "pending",
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l1", "leave.approve.l2", "leave.approve.final", "leave.view.dept", "leave.view.team", "leave.view.all"
    )),
):
    role = current_user.get("rbac_role", "")
    is_admin_or_hr = role in ("admin_owner", "admin", "hr_head", "hr_admin")

    # Status filter
    if status == "pending":
        q = {"status": {"$in": ["pending", "pending_l1", "pending_final"]}}
    else:
        q = {"status": status}

    user_id = current_user["id"]
    reportees = await users_col.distinct("id", {"reports_to": user_id})

    # Scope filter: Admins and HR Heads see all; Reporting managers see direct reportees
    if not is_admin_or_hr:
        allowed_user_ids = list(set([user_id] + reportees))
        q["$or"] = [
            {"manager_id": user_id},
            {"user_id": {"$in": allowed_user_ids}},
        ]

    items = []
    async for r in leave_requests_col.find(q, {"_id": 0}).sort("created_at", -1).limit(100):
        items.append(_serialize_request(r, role, user_id, reportees))
    return items


@router.get("/inbox-final")
async def final_inbox(
    status: str = "pending",
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l2", "leave.approve.final", "leave.view.all"
    )),
):
    # Delegate to unified inbox logic
    return await manager_inbox(status=status, current_user=current_user)


# ──────────────────────────────────────────────────────────────
# Decide (Approve, Reject, or Admin Pre-Leave Override)
# ──────────────────────────────────────────────────────────────
@router.post("/{request_id}/decide")
async def decide_leave(
    request_id: str,
    payload: LeaveDecide,
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l1", "leave.approve.l2", "leave.approve.final"
    )),
):
    if payload.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="decision must be 'approved' or 'rejected'")

    req = await leave_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Leave request not found")

    user_id = current_user["id"]
    role = current_user.get("rbac_role", "")
    is_admin = role in ("admin_owner", "admin")
    is_hr_head = role in ("hr_head", "hr_admin")
    is_reporting_manager = (
        req.get("manager_id") == user_id
        or (req.get("user_id") and await users_col.count_documents({"id": req["user_id"], "reports_to": user_id}) > 0)
    )

    if is_admin:
        role_label = "Admin"
    elif is_hr_head:
        role_label = "HR Head"
    elif is_reporting_manager:
        role_label = "Reporting Manager"
    else:
        role_label = "Approver"

    now = datetime.now(timezone.utc)
    today = now_ist().date()
    from_d = parse_date(req["from_date"])
    month_key = req["from_date"][:7] if req["leave_type_key"] == "casual_leave" else None

    # Case 1: Overriding an already APPROVED leave (Admin privilege strictly BEFORE leave day)
    if req["status"] == "approved":
        if not is_admin:
            raise HTTPException(
                status_code=403,
                detail="Only an Admin has the right to reject an already approved leave."
            )
        if payload.decision != "rejected":
            raise HTTPException(
                status_code=400,
                detail="This leave is already approved. Admin can only reject/revoke it before the leave day."
            )
        if today >= from_d:
            raise HTTPException(
                status_code=400,
                detail=f"Admin rejection option is disabled on or after the leave start date ({req['from_date']}). Action must be taken before the leave day."
            )

        audit_entry = {
            "action": "admin_override_reject",
            "actor_id": user_id,
            "actor_name": current_user.get("name"),
            "actor_role": "Admin",
            "timestamp": now.isoformat(),
            "reason": payload.note or "Revoked by Admin before leave start date",
            "refunded_days": req["total_days"],
        }

        await leave_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "rejected",
                    "admin_override_rejected": True,
                    "admin_override_approved": False,
                    "rejected_by": user_id,
                    "rejected_by_name": current_user.get("name"),
                    "rejected_by_role": "Admin",
                    "rejection_reason": payload.note or "Revoked by Admin before leave start date",
                    "rejected_at": now,
                },
                "$push": {"audit_trail": audit_entry},
            }
        )

        # Refund the deducted balance back to user
        await refund_leave_balance(
            user_id=req["user_id"],
            leave_type_key=req["leave_type_key"],
            year=from_d.year,
            days=req["total_days"],
            request_id=request_id,
            reason=f"Admin pre-leave revocation: {req['from_date']} to {req['to_date']}",
            triggered_by=user_id,
            month_key=month_key,
        )

        await notify_leave_stakeholders("admin_override_reject", req, {**current_user, "role_label": "Admin"}, payload.note)
        return {
            "message": "Approved leave revoked/rejected by Admin and balance refunded to employee",
            "new_status": "rejected",
        }

    # Case 1B: Overriding an already REJECTED leave (Admin privilege strictly BEFORE leave day)
    if req["status"] == "rejected":
        if not is_admin:
            raise HTTPException(
                status_code=403,
                detail="Only an Admin has the right to approve an already rejected leave."
            )
        if payload.decision != "approved":
            raise HTTPException(
                status_code=400,
                detail="This leave is currently rejected. Admin can only re-approve it before the leave day."
            )
        if today >= from_d:
            raise HTTPException(
                status_code=400,
                detail=f"Admin approval option is disabled on or after the leave start date ({req['from_date']}). Action must be taken before the leave day."
            )

        audit_entry = {
            "action": "admin_override_approve",
            "actor_id": user_id,
            "actor_name": current_user.get("name"),
            "actor_role": "Admin",
            "timestamp": now.isoformat(),
            "note": payload.note or "Re-approved by Admin after previous rejection",
            "days": req.get("total_days", 0),
        }

        await leave_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "approved",
                    "approved_by": user_id,
                    "approved_by_name": current_user.get("name"),
                    "approved_by_role": "Admin",
                    "decided_at": now,
                    "decision_note": payload.note or "Re-approved by Admin after previous rejection",
                    "admin_override_rejected": False,
                    "admin_override_approved": True,
                },
                "$push": {"audit_trail": audit_entry},
            }
        )

        # Deduct the leave balance again from employee
        await deduct_leave_balance(
            user_id=req["user_id"],
            leave_type_key=req["leave_type_key"],
            year=from_d.year,
            days=req["total_days"],
            request_id=request_id,
            reason=f"Admin pre-leave re-approval: {req['from_date']} to {req['to_date']}",
            triggered_by=user_id,
            month_key=month_key,
        )

        await notify_leave_stakeholders("approved", req, {**current_user, "role_label": "Admin"}, payload.note)
        return {
            "message": "Rejected leave approved by Admin and balance deducted from employee",
            "new_status": "approved",
        }

    # Case 2: Deciding a PENDING leave
    if req["status"] not in ("pending", "pending_l1", "pending_final"):
        raise HTTPException(status_code=400, detail=f"Cannot decide — status is already '{req['status']}'")

    if not (is_reporting_manager or is_admin or is_hr_head):
        raise HTTPException(
            status_code=403,
            detail="Only the applicant's Reporting Manager, Admin, or HR Head can approve or reject this leave."
        )

    if req["user_id"] == user_id and not is_admin:
        raise HTTPException(
            status_code=403,
            detail="You cannot approve your own leave request. It must be approved by your Reporting Manager, HR Head, or Admin."
        )

    if payload.decision == "approved":
        audit_entry = {
            "action": "approved",
            "actor_id": user_id,
            "actor_name": current_user.get("name"),
            "actor_role": role_label,
            "timestamp": now.isoformat(),
            "note": payload.note,
            "is_emergency": req.get("is_emergency", False),
        }

        await leave_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "approved",
                    "approved_by": user_id,
                    "approved_by_name": current_user.get("name"),
                    "approved_by_role": role_label,
                    "decided_at": now,
                    "decision_note": payload.note,
                    "admin_override_rejected": False,
                    "admin_override_approved": False,
                },
                "$push": {"audit_trail": audit_entry},
            }
        )

        # If this is an Emergency Leave, regularize any auto-LWP records that were applied on those dates
        if req.get("is_emergency"):
            for d_iso in req.get("counted_dates", [req["from_date"]]):
                lwp = await lwp_records_col.find_one({"user_id": req["user_id"], "date": d_iso})
                if lwp:
                    await lwp_records_col.update_one(
                        {"id": lwp["id"]},
                        {"$set": {
                            "regularization_status": "approved_emergency",
                            "resolved_by": user_id,
                            "resolved_at": now,
                        }}
                    )
                    # Reverse the auto-LWP deduction so the employee isn't penalized twice
                    try:
                        d_obj = parse_date(d_iso)
                        await refund_leave_balance(
                            user_id=req["user_id"],
                            leave_type_key="lwp",
                            year=d_obj.year,
                            days=1,
                            request_id=f"auto-lwp-rev-{d_iso}",
                            reason=f"Reversed Auto-LWP: Approved Emergency Leave on {d_iso}",
                            triggered_by=user_id,
                            month_key=d_iso[:7],
                        )
                    except Exception:
                        pass

        await notify_leave_stakeholders("approved", req, {**current_user, "role_label": role_label}, payload.note)
        return {
            "message": f"Leave approved by {role_label}",
            "new_status": "approved",
        }

    else:  # rejected
        audit_entry = {
            "action": "rejected",
            "actor_id": user_id,
            "actor_name": current_user.get("name"),
            "actor_role": role_label,
            "timestamp": now.isoformat(),
            "reason": payload.note or f"Rejected by {role_label}",
            "refunded_days": req.get("total_days", 0),
        }

        await leave_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "rejected",
                    "rejected_by": user_id,
                    "rejected_by_name": current_user.get("name"),
                    "rejected_by_role": role_label,
                    "rejection_reason": payload.note or f"Rejected by {role_label}",
                    "decided_at": now,
                    "admin_override_rejected": False,
                    "admin_override_approved": False,
                },
                "$push": {"audit_trail": audit_entry},
            }
        )

        # Refund the deducted balance back to user
        await refund_leave_balance(
            user_id=req["user_id"],
            leave_type_key=req["leave_type_key"],
            year=from_d.year,
            days=req["total_days"],
            request_id=request_id,
            reason=f"Rejected by {role_label}: {req['from_date']} to {req['to_date']}",
            triggered_by=user_id,
            month_key=month_key,
        )

        await notify_leave_stakeholders("rejected", req, {**current_user, "role_label": role_label}, payload.note)
        return {
            "message": f"Leave rejected by {role_label} and balance refunded",
            "new_status": "rejected",
        }


# ──────────────────────────────────────────────────────────────
# All leaves (HR/admin)
# ──────────────────────────────────────────────────────────────
@router.get("/all")
async def list_all_leaves(
    status: Optional[str] = None,
    user_id: Optional[str] = None,
    department: Optional[str] = None,
    leave_type_key: Optional[str] = None,
    limit: int = 100,
    skip: int = 0,
    current_user: dict = Depends(require_any_permission(
        "leave.view.all", "leave.view.dept"
    )),
):
    q = {}
    if status:
        q["status"] = status
    if user_id:
        q["user_id"] = user_id
    if department:
        q["department"] = department
    if leave_type_key:
        q["leave_type_key"] = leave_type_key

    items = []
    role = current_user.get("rbac_role", "")
    user_id = current_user["id"]
    reportees = await users_col.distinct("id", {"reports_to": user_id})
    async for r in leave_requests_col.find(q, {"_id": 0}).sort("created_at", -1).skip(skip).limit(limit):
        items.append(_serialize_request(r, role, user_id, reportees))
    total = await leave_requests_col.count_documents(q)
    return {"items": items, "total": total, "skip": skip, "limit": limit}


# ──────────────────────────────────────────────────────────────
# Balance history
# ──────────────────────────────────────────────────────────────
@router.get("/balance-history/my")
async def my_balance_history(
    limit: int = 50,
    current_user: dict = Depends(get_current_user),
):
    items = []
    async for h in leave_balance_history_col.find(
        {"user_id": current_user["id"]}, {"_id": 0}
    ).sort("date", -1).limit(limit):
        if isinstance(h.get("date"), datetime):
            h["date"] = h["date"].isoformat()
        if isinstance(h.get("created_at"), datetime):
            h["created_at"] = h["created_at"].isoformat()
        items.append(h)
    return items


@router.get("/my-credits")
async def my_credits(
    limit: int = 50,
    current_user: dict = Depends(get_current_user),
):
    """
    Returns specific leave credit & accrual transactions for the logged-in employee
    (e.g., Quarterly EL accrual grants, Monthly/Quarterly CL credits, Admin adjustments)
    with period labels, days credited, and balance before/after.
    """
    items = []
    async for h in leave_balance_history_col.find(
        {"user_id": current_user["id"], "delta": {"$gt": 0}},
        {"_id": 0}
    ).sort("date", -1).limit(limit):
        if isinstance(h.get("date"), datetime):
            h["date"] = h["date"].isoformat()
        if isinstance(h.get("created_at"), datetime):
            h["created_at"] = h["created_at"].isoformat()
        items.append(h)
    return items


@router.get("/balance-history/user/{user_id}")
async def user_balance_history(
    user_id: str,
    limit: int = 50,
    current_user: dict = Depends(require_any_permission(
        "leave.view.team", "leave.view.dept", "leave.view.all"
    )),
):
    items = []
    async for h in leave_balance_history_col.find(
        {"user_id": user_id}, {"_id": 0}
    ).sort("date", -1).limit(limit):
        if isinstance(h.get("date"), datetime):
            h["date"] = h["date"].isoformat()
        if isinstance(h.get("created_at"), datetime):
            h["created_at"] = h["created_at"].isoformat()
        items.append(h)
    return items
