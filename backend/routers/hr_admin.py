"""HR Admin Router — Phase 3A + 3B

Endpoints for HR/Admin only (prefix /hr):
- GET/PATCH /hr/settings        — attendance_settings (singleton)
- GET/POST/PATCH/DELETE /hr/holidays + import-indian + copy-from
- GET/POST/PATCH/DELETE /hr/leave-types
- GET/PATCH /hr/approvers/config — approval workflow config
- GET /hr/approvers/simulate/{user_id} — chain simulator
- GET /hr/eligible-approvers
- GET /hr/audit-log — policy change audit trail
"""
import re
import uuid
import zoneinfo
from datetime import datetime, timezone, date
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from core.auth import get_current_user
from core.rbac.dependencies import require_any_permission
from core.database import (
    attendance_settings_col, holidays_col, leave_types_col,
    users_col, db, leave_requests_col, notifications_col,
    departments_col, saturday_policy_requests_col, saturday_policy_audit_col,
    shifts_master_col, shift_policy_requests_col, shift_policy_audit_col,
    settings_policy_requests_col, settings_policy_audit_col,
    employee_shift_preferences_col,
    leave_balances_col, leave_balance_history_col, attendance_logs_col,
    leave_grant_requests_col, leave_grant_audit_col,
)
from core.attendance_logic import (
    now_ist, compute_grace_cutoff, get_all_shifts_master, get_shift_by_id,
    DEFAULT_SHIFT, AVAILABLE_SHIFTS,
)

IST_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")


def _get_ist_time_details():
    """Helper to return current IST time with proper date, day of week, and time formatted."""
    now_utc = datetime.now(timezone.utc)
    n_ist = datetime.now(IST_TZ)
    return {
        "date": n_ist.strftime("%Y-%m-%d"),
        "day_of_week": n_ist.strftime("%A"),
        "time_ist": n_ist.strftime("%I:%M:%S %p IST"),
        "formatted_datetime": n_ist.strftime("%A, %d %b %Y, %I:%M:%S %p IST"),
        "timestamp_utc": now_utc,
    }

router = APIRouter(prefix="/hr", tags=["HR Admin"])

# Lightweight audit collection (created lazily)
policy_audit_col = db["policy_audit_log"]


async def _log_audit(actor_id: str, actor_name: str, scope: str, action: str, before: dict, after: dict, note: str = ""):
    """Append a policy-change audit row."""
    try:
        await policy_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "actor_id": actor_id,
            "actor_name": actor_name,
            "scope": scope,
            "action": action,
            "before": before,
            "after": after,
            "note": note,
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as e:
        # Audit failures should not fail the request, but must be visible in logs
        print(f"[AUDIT ERROR] scope={scope} action={action} actor={actor_name}: {e}")


def _is_admin_user(user: dict) -> bool:
    role = str(user.get("role", "")).lower()
    rbac_role = str(user.get("rbac_role", "")).lower()
    perms = user.get("permissions", [])
    return (
        role in ("admin", "super_admin") or
        rbac_role in ("admin_owner", "super_admin", "admin") or
        "*" in perms or "system.manage" in perms
    )


def _is_hr_head_or_admin(user: dict) -> bool:
    if _is_admin_user(user):
        return True
    role = str(user.get("role", "")).lower()
    rbac_role = str(user.get("rbac_role", "")).lower()
    perms = user.get("permissions", [])
    return (
        role in ("hr", "hr_head", "hr_manager") or
        rbac_role in ("hr_head", "hr_manager") or
        "attendance.update.all" in perms or
        "leave.manage" in perms or
        "users.manage" in perms
    )


class SettingsUpdate(BaseModel):
    office_start_time: Optional[str] = None
    office_end_time: Optional[str] = None
    min_work_hours: Optional[float] = None
    weekly_work_hours: Optional[float] = None
    meal_break_minutes: Optional[int] = None
    exclude_meal_break_from_work_hours: Optional[bool] = None
    overtime_enabled: Optional[bool] = None
    overtime_grace_minutes: Optional[int] = None
    overtime_rate_multiplier: Optional[float] = None
    overtime_requires_prior_approval: Optional[bool] = None
    late_threshold_minutes: Optional[int] = None
    allowed_late_marks_per_month: Optional[int] = None
    late_deduction_every_n_arrivals: Optional[int] = None
    late_marks_for_leave_deduction: Optional[int] = None
    wfh_monthly_limit_days: Optional[int] = None
    wfh_eligible_departments: Optional[List[str]] = None
    unauthorised_absence_threshold_days: Optional[int] = None
    flexi_time_min_start: Optional[str] = None
    flexi_time_max_start: Optional[str] = None
    flexi_core_start: Optional[str] = None
    flexi_core_end: Optional[str] = None
    flexi_min_team_coverage_pct: Optional[float] = None
    forgot_checkout_policy: Optional[str] = None
    enforce_work_hours_compensation: Optional[bool] = None
    enforce_sandwich_leave: Optional[bool] = None
    enforce_monthly_cl_limit: Optional[bool] = None
    monthly_cl_limit: Optional[int] = None
    max_consecutive_leave_days: Optional[int] = None
    max_long_leaves_per_year: Optional[int] = None
    long_leave_threshold_days: Optional[int] = None
    auto_mark_lwp_for_unapproved_absence: Optional[bool] = None
    regularization_grace_days: Optional[int] = None
    working_days: Optional[List[int]] = None
    weekly_off_days: Optional[List[int]] = None
    final_approver_logic: Optional[str] = None
    final_approver_user_id: Optional[str] = None
    final_approvers_by_department: Optional[dict] = None
    backup_approver_user_id: Optional[str] = None
    department_saturday_policies: Optional[dict] = None
    office_name: Optional[str] = None
    office_address: Optional[str] = None
    office_latitude: Optional[float] = None
    office_longitude: Optional[float] = None
    office_radius_meters: Optional[float] = None
    office_allowed_ips: Optional[List[str]] = None
    office_maps_url: Optional[str] = None
    auto_punch_out_time: Optional[str] = None
    reason: Optional[str] = None
    # Company Leave Entitlements & Policy Rules
    cl_annual_quota: Optional[int] = None
    cl_monthly_cap: Optional[int] = None
    el_days_per_work_days: Optional[int] = None
    el_min_days_service_eligibility: Optional[int] = None
    el_carry_forward_cap: Optional[int] = None
    el_min_notice_days: Optional[int] = None
    sl_annual_quota: Optional[int] = None
    sl_requires_proof_after_days: Optional[int] = None
    maternity_total_weeks: Optional[int] = None
    maternity_pre_delivery_weeks: Optional[int] = None
    maternity_weeks_two_plus_children: Optional[int] = None
    maternity_eligibility_work_days: Optional[int] = None
    paternity_days: Optional[int] = None
    paternity_validity_months: Optional[int] = None
    bereavement_days: Optional[int] = None
    marriage_days: Optional[int] = None
    marriage_advance_notice_days: Optional[int] = None
    comp_off_annual_quota: Optional[int] = None
    comp_off_max_consecutive: Optional[int] = None
    comp_off_min_notice_days: Optional[int] = None
    lwp_max_consecutive: Optional[int] = None
    posh_legal_annual_quota: Optional[int] = None
    posh_legal_max_consecutive: Optional[int] = None
    public_holidays_min_per_year: Optional[int] = None
    work_on_holiday_benefit: Optional[str] = None
    company_leave_rules: Optional[dict] = None


class SettingsPolicyDecide(BaseModel):
    decision: str  # approve | reject
    note: Optional[str] = None


class EarnedLeaveGrantPayload(BaseModel):
    user_id: Optional[str] = None
    user_ids: Optional[List[str]] = None
    days: float
    reason: Optional[str] = None
    year: Optional[int] = None
    period_type: Optional[str] = "quarter"  # "quarter" | "month" | "year"
    period_label: Optional[str] = None     # e.g. "Q4 2026", "November 2026"
    quarter: Optional[str] = None          # "Q1", "Q2", "Q3", "Q4"
    month: Optional[int] = None            # 1..12
    period_key: Optional[str] = None


class CasualLeaveCreditPayload(BaseModel):
    days: float = 1.0
    user_ids: Optional[List[str]] = None
    reason: Optional[str] = None
    year: Optional[int] = None
    period_type: Optional[str] = "month"    # "month" | "quarter" | "year" | "custom"
    period_label: Optional[str] = None     # e.g. "November 2026", "Q4 2026"
    quarter: Optional[str] = None          # "Q1", "Q2", "Q3", "Q4"
    month: Optional[int] = None            # 1..12
    period_key: Optional[str] = None


class LeaveQuotaCreditPayload(BaseModel):
    leave_type_key: str = "casual_leave"
    days: float = 1.0
    user_ids: Optional[List[str]] = None
    reason: Optional[str] = None
    year: Optional[int] = None
    period_type: Optional[str] = "quarterly"  # "quarterly" | "annually" | "monthly" | "custom"
    period_label: Optional[str] = None
    quarter: Optional[str] = None
    month: Optional[int] = None
    period_key: Optional[str] = None
    credit_date: Optional[str] = None  # YYYY-MM-DD


class LeaveGrantDecisionPayload(BaseModel):
    decision: str  # approve | reject
    note: Optional[str] = None


class SaturdayPolicyRequest(BaseModel):
    department: str
    policy: str  # all_saturdays_off | alternate_saturdays_off | all_saturdays_working
    effective_from: Optional[str] = None
    reason: Optional[str] = None


class SaturdayPolicyDecide(BaseModel):
    decision: str  # approve | reject
    note: Optional[str] = None


class ShiftPolicyRequestPayload(BaseModel):
    shift_id: Optional[str] = None
    name: str
    start_time: str  # "HH:MM", e.g. "10:00", "11:00"
    end_time: Optional[str] = None  # "HH:MM", e.g. "19:00", "20:00"
    late_threshold_minutes: Optional[int] = 15
    total_span_hours: Optional[float] = 8.0
    work_hours: Optional[float] = 7.0
    lunch_break_hours: Optional[float] = 1.0
    allowed_departments: List[str] = ["all"]
    description: Optional[str] = None
    reason: Optional[str] = None
    is_active: Optional[bool] = True
    is_default: Optional[bool] = False
    effective_from: Optional[str] = None


class ShiftPolicyDecidePayload(BaseModel):
    decision: str  # approve | reject
    note: Optional[str] = None


class HolidayCreate(BaseModel):
    date: str  # YYYY-MM-DD
    name: str
    type: str = "public"
    is_optional: bool = False
    applicable_locations: List[str] = ["all"]


class HolidayUpdate(BaseModel):
    name: Optional[str] = None
    type: Optional[str] = None
    is_optional: Optional[bool] = None
    applicable_locations: Optional[List[str]] = None


class LeaveTypeUpdate(BaseModel):
    name: Optional[str] = None
    annual_quota: Optional[int] = None
    monthly_cap: Optional[int] = None
    max_consecutive: Optional[int] = None
    carry_forward: Optional[bool] = None
    carry_forward_cap: Optional[int] = None
    min_notice_days: Optional[int] = None
    requires_proof_after_days: Optional[int] = None
    description: Optional[str] = None
    color: Optional[str] = None
    is_active: Optional[bool] = None
    credit_frequency: Optional[str] = None
    auto_credit_enabled: Optional[bool] = None
    credit_days_per_cycle: Optional[float] = None


class LeaveTypeDelete(BaseModel):
    reason: str = Field(min_length=20, max_length=500)


class LeaveTypeToggle(BaseModel):
    reason: Optional[str] = None


# ──────────────────────────────────────────────────────────────
# Settings
# ──────────────────────────────────────────────────────────────
async def _sync_leave_rules_to_types_col(settings: dict, current_user_id: Optional[str] = "system"):
    """Synchronizes Company Leave Rules & Quotas from attendance_settings to leave_types_col."""
    now = datetime.now(timezone.utc)
    
    # 1. Casual Leave
    cl_quota = settings.get("cl_annual_quota")
    cl_monthly = settings.get("cl_monthly_cap", settings.get("monthly_cl_limit"))
    cl_up = {"updated_at": now}
    if cl_quota is not None: cl_up["annual_quota"] = int(cl_quota)
    if cl_monthly is not None: cl_up["monthly_cap"] = int(cl_monthly)
    await leave_types_col.update_one({"key": "casual_leave"}, {"$set": cl_up})

    # 2. Sick Leave (6 days per year, medical certificate for > 2 consecutive leaves)
    sl_quota = settings.get("sl_annual_quota")
    sl_proof = settings.get("sl_requires_proof_after_days")
    sl_up = {"updated_at": now}
    if sl_quota is not None: sl_up["annual_quota"] = int(sl_quota)
    if sl_proof is not None: sl_up["requires_proof_after_days"] = int(sl_proof)
    await leave_types_col.update_one({"key": "sick_leave"}, {"$set": sl_up})

    # 3. Earned Leave (1 day per 20 days worked, carry forward cap 30)
    el_cap = settings.get("el_carry_forward_cap", 30)
    el_notice = settings.get("el_min_notice_days", 7)
    await leave_types_col.update_one(
        {"key": "earned_leave"},
        {"$set": {
            "carry_forward_cap": int(el_cap),
            "min_notice_days": int(el_notice),
            "updated_at": now,
        }}
    )

    # 4. Maternity Leave (26 weeks / 182 days)
    mat_weeks = int(settings.get("maternity_total_weeks", 26))
    mat_days = mat_weeks * 7
    await leave_types_col.update_one(
        {"key": "maternity_leave"},
        {"$set": {
            "annual_quota": mat_days,
            "max_consecutive": mat_days,
            "updated_at": now,
        }}
    )

    # 5. Paternity Leave (5 working days)
    pat_days = int(settings.get("paternity_days", 5))
    await leave_types_col.update_one(
        {"key": "paternity_leave"},
        {"$set": {
            "annual_quota": pat_days,
            "max_consecutive": pat_days,
            "updated_at": now,
        }}
    )

    # 6. Bereavement Leave (3 working days)
    bl_days = int(settings.get("bereavement_days", 3))
    bl_exists = await leave_types_col.find_one({"key": "bereavement_leave"}, {"_id": 0, "id": 1})
    if not bl_exists:
        await leave_types_col.insert_one({
            "id": str(uuid.uuid4()),
            "key": "bereavement_leave",
            "name": "Bereavement Leave",
            "short_code": "BL",
            "annual_quota": bl_days,
            "monthly_cap": 0,
            "max_consecutive": bl_days,
            "carry_forward": False,
            "carry_forward_cap": 0,
            "requires_proof_after_days": 0,
            "min_notice_days": 0,
            "color": "#64748b",
            "applicable_to": ["all"],
            "is_system": True,
            "is_active": True,
            "soft_deleted": False,
            "sort_order": 9,
            "created_at": now,
            "created_by": current_user_id,
        })
    else:
        await leave_types_col.update_one(
            {"key": "bereavement_leave"},
            {"$set": {"annual_quota": bl_days, "max_consecutive": bl_days, "updated_at": now}}
        )

    # 7. Marriage Leave (3 working days, 15 days notice)
    mar_days = int(settings.get("marriage_days", 3))
    mar_notice = int(settings.get("marriage_advance_notice_days", 15))
    mar_exists = await leave_types_col.find_one({"key": "marriage_leave"}, {"_id": 0, "id": 1})
    if not mar_exists:
        await leave_types_col.insert_one({
            "id": str(uuid.uuid4()),
            "key": "marriage_leave",
            "name": "Marriage Leave",
            "short_code": "MARR",
            "annual_quota": mar_days,
            "monthly_cap": 0,
            "max_consecutive": mar_days,
            "carry_forward": False,
            "carry_forward_cap": 0,
            "requires_proof_after_days": 0,
            "min_notice_days": mar_notice,
            "color": "#f59e0b",
            "applicable_to": ["all"],
            "is_system": True,
            "is_active": True,
            "soft_deleted": False,
            "sort_order": 10,
            "created_at": now,
            "created_by": current_user_id,
        })
    else:
        await leave_types_col.update_one(
            {"key": "marriage_leave"},
            {"$set": {"annual_quota": mar_days, "max_consecutive": mar_days, "min_notice_days": mar_notice, "updated_at": now}}
        )

    # 8. Compensatory Off (Comp)
    comp_quota = settings.get("comp_off_annual_quota")
    comp_consec = settings.get("comp_off_max_consecutive")
    comp_notice = settings.get("comp_off_min_notice_days")
    comp_up = {"updated_at": now}
    if comp_quota is not None: comp_up["annual_quota"] = int(comp_quota)
    if comp_consec is not None: comp_up["max_consecutive"] = int(comp_consec)
    if comp_notice is not None: comp_up["min_notice_days"] = int(comp_notice)
    comp_exists = await leave_types_col.find_one({"key": "comp_off"}, {"_id": 0, "id": 1})
    if not comp_exists:
        await leave_types_col.insert_one({
            "id": str(uuid.uuid4()),
            "key": "comp_off",
            "name": "Compensatory Off",
            "short_code": "Comp",
            "annual_quota": int(comp_quota or 0),
            "monthly_cap": 0,
            "max_consecutive": int(comp_consec or 3),
            "carry_forward": False,
            "carry_forward_cap": 0,
            "requires_proof_after_days": 0,
            "min_notice_days": int(comp_notice or 0),
            "color": "#a855f7",
            "applicable_to": ["all"],
            "is_system": True,
            "is_active": True,
            "soft_deleted": False,
            "sort_order": 4,
            "created_at": now,
            "created_by": current_user_id,
        })
    else:
        await leave_types_col.update_one({"key": "comp_off"}, {"$set": comp_up})

    # 9. Loss of Pay (LWP)
    lwp_consec = settings.get("lwp_max_consecutive")
    lwp_up = {"updated_at": now}
    if lwp_consec is not None: lwp_up["max_consecutive"] = int(lwp_consec)
    lwp_exists = await leave_types_col.find_one({"key": "lwp"}, {"_id": 0, "id": 1})
    if not lwp_exists:
        await leave_types_col.insert_one({
            "id": str(uuid.uuid4()),
            "key": "lwp",
            "name": "Loss of Pay",
            "short_code": "LWP",
            "annual_quota": 0,
            "monthly_cap": 0,
            "max_consecutive": int(lwp_consec or 365),
            "carry_forward": False,
            "carry_forward_cap": 0,
            "requires_proof_after_days": 0,
            "min_notice_days": 0,
            "color": "#737373",
            "applicable_to": ["all"],
            "is_system": True,
            "is_active": True,
            "soft_deleted": False,
            "sort_order": 5,
            "created_at": now,
            "created_by": current_user_id,
        })
    else:
        await leave_types_col.update_one({"key": "lwp"}, {"$set": lwp_up})

    # 10. POSH & Legal Proceedings Leave
    posh_quota = settings.get("posh_legal_annual_quota")
    posh_consec = settings.get("posh_legal_max_consecutive")
    posh_up = {"updated_at": now}
    if posh_quota is not None: posh_up["annual_quota"] = int(posh_quota)
    if posh_consec is not None: posh_up["max_consecutive"] = int(posh_consec)
    posh_exists = await leave_types_col.find_one({"key": "posh_legal"}, {"_id": 0, "id": 1})
    if not posh_exists:
        await leave_types_col.insert_one({
            "id": str(uuid.uuid4()),
            "key": "posh_legal",
            "name": "POSH & Legal Proceedings Leave",
            "short_code": "POSH",
            "annual_quota": int(posh_quota or 90),
            "monthly_cap": 0,
            "max_consecutive": int(posh_consec or 90),
            "carry_forward": False,
            "carry_forward_cap": 0,
            "requires_proof_after_days": 0,
            "min_notice_days": 0,
            "color": "#8b5cf6",
            "applicable_to": ["all"],
            "is_system": True,
            "is_active": True,
            "soft_deleted": False,
            "sort_order": 8,
            "created_at": now,
            "created_by": current_user_id,
        })
    else:
        await leave_types_col.update_one({"key": "posh_legal"}, {"$set": posh_up})


@router.get("/settings")
async def get_settings_doc(
    current_user: dict = Depends(get_current_user),
):
    s = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="Settings not initialized")
    if isinstance(s.get("created_at"), datetime):
        s["created_at"] = s["created_at"].isoformat()
    if isinstance(s.get("updated_at"), datetime):
        s["updated_at"] = s["updated_at"].isoformat()

    from core.attendance_logic import DEFAULT_OFFICE_SETTINGS, DEFAULT_AUTO_PUNCH_OUT_TIME
    if not s.get("office_latitude"):
        s["office_name"] = DEFAULT_OFFICE_SETTINGS["office_name"]
        s["office_address"] = DEFAULT_OFFICE_SETTINGS["office_address"]
        s["office_latitude"] = DEFAULT_OFFICE_SETTINGS["office_latitude"]
        s["office_longitude"] = DEFAULT_OFFICE_SETTINGS["office_longitude"]
        s["office_radius_meters"] = DEFAULT_OFFICE_SETTINGS["office_radius_meters"]
        s["office_maps_url"] = DEFAULT_OFFICE_SETTINGS["office_maps_url"]
    if not s.get("office_allowed_ips"):
        s["office_allowed_ips"] = list(DEFAULT_OFFICE_SETTINGS["office_allowed_ips"])
    if not s.get("auto_punch_out_time"):
        s["auto_punch_out_time"] = DEFAULT_AUTO_PUNCH_OUT_TIME

    # Default company leave rules if not set
    leave_defaults = {
        "cl_annual_quota": 12,
        "cl_monthly_cap": s.get("monthly_cl_limit", 1),
        "el_days_per_work_days": 20,
        "el_min_days_service_eligibility": 180,
        "el_carry_forward_cap": 30,
        "el_min_notice_days": 7,
        "sl_annual_quota": 6,
        "sl_requires_proof_after_days": 2,
        "maternity_total_weeks": 26,
        "maternity_pre_delivery_weeks": 8,
        "maternity_weeks_two_plus_children": 12,
        "maternity_eligibility_work_days": 80,
        "paternity_days": 5,
        "paternity_validity_months": 3,
        "bereavement_days": 3,
        "marriage_days": 3,
        "marriage_advance_notice_days": 15,
        "comp_off_annual_quota": 0,
        "comp_off_max_consecutive": 3,
        "comp_off_min_notice_days": 0,
        "lwp_max_consecutive": 365,
        "posh_legal_annual_quota": 90,
        "posh_legal_max_consecutive": 90,
        "public_holidays_min_per_year": 8,
        "work_on_holiday_benefit": "comp_off_or_double_pay",
        "min_work_hours": 8.0,
        "weekly_work_hours": 48.0,
        "meal_break_minutes": 60,
        "exclude_meal_break_from_work_hours": True,
        "overtime_enabled": True,
        "overtime_grace_minutes": 0,
        "overtime_rate_multiplier": 2.0,
        "overtime_requires_prior_approval": True,
        "allowed_late_marks_per_month": 3,
        "late_deduction_every_n_arrivals": 3,
        "wfh_monthly_limit_days": 4,
        "wfh_eligible_departments": [
            "it", "it_systems", "it & systems",
            "marketing",
            "accounts", "accounts_finance", "accounts & finance", "accounts reporting",
        ],
        "unauthorised_absence_threshold_days": 3,
        "flexi_time_min_start": "08:30",
        "flexi_time_max_start": "10:30",
        "flexi_core_start": "10:30",
        "flexi_core_end": "17:30",
        "flexi_min_team_coverage_pct": 50,
        "forgot_checkout_policy": "incomplete_needs_regularization",
    }
    for k, v in leave_defaults.items():
        if k not in s or s[k] is None:
            s[k] = v

    # Load pending approval requests for timing & rules
    pending = []
    async for r in settings_policy_requests_col.find(
        {"status": "pending_admin_approval"}, {"_id": 0}
    ).sort("created_at", -1):
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
        if isinstance(r.get("updated_at"), datetime):
            r["updated_at"] = r["updated_at"].isoformat()
        pending.append(r)

    is_admin = _is_admin_user(current_user)
    is_hr_head = _is_hr_head_or_admin(current_user)

    s["pending_requests"] = pending
    s["is_admin"] = is_admin
    s["is_hr_head"] = is_hr_head
    s["can_approve"] = is_admin
    s["can_request"] = is_hr_head or is_admin

    return s


@router.patch("/settings")
async def update_settings(
    payload: SettingsUpdate,
    current_user: dict = Depends(get_current_user),
):
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR Head and Admin can update or request Attendance timing & rules changes")

    # Use exclude_unset to distinguish "field not provided" from "field set to null/false"
    updates = payload.model_dump(exclude_unset=True)
    reason = updates.pop("reason", None)
    if not updates:
        return {"message": "No changes"}

    # Validate final_approver_user_id if specified and not null
    if updates.get("final_approver_user_id"):
        existing_u = await users_col.find_one(
            {"id": updates["final_approver_user_id"], "status": "active"},
            {"_id": 0, "id": 1, "name": 1},
        )
        if not existing_u:
            raise HTTPException(status_code=400, detail="final_approver_user_id is not an active user")

    # Snapshot before
    before_doc = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0}) or {}

    # Calculate real diff
    diff = {}
    for k, v in updates.items():
        if k in ("updated_at", "updated_by", "updated_by_name"):
            continue
        before_val = before_doc.get(k)
        if before_val != v:
            diff[k] = {
                "before": before_val,
                "after": v,
            }

    if not diff:
        return {"message": "No changes detected"}

    t_info = _get_ist_time_details()
    is_admin = _is_admin_user(current_user)

    if is_admin:
        # Admin updates apply directly to attendance_settings
        updates["updated_at"] = t_info["timestamp_utc"]
        updates["updated_by"] = current_user["id"]
        updates["updated_by_name"] = current_user.get("name")
        await attendance_settings_col.update_one({"key": "global"}, {"$set": updates})
        await _sync_leave_rules_to_types_col(updates, current_user["id"])

        audit_id = str(uuid.uuid4())
        await settings_policy_audit_col.insert_one({
            "id": audit_id,
            "date": t_info["date"],
            "day_of_week": t_info["day_of_week"],
            "time_ist": t_info["time_ist"],
            "formatted_datetime": t_info["formatted_datetime"],
            "diff": diff,
            "action": "applied_by_admin",
            "status": "applied",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
            "reason": reason or "Direct configuration by Admin",
            "created_at": t_info["timestamp_utc"],
        })

        await _log_audit(
            actor_id=current_user["id"],
            actor_name=current_user.get("name"),
            scope="attendance_settings",
            action="update",
            before={k: before_doc.get(k) for k in updates.keys() if k not in ("updated_at", "updated_by", "updated_by_name")},
            after={k: v for k, v in updates.items() if k not in ("updated_at", "updated_by", "updated_by_name")},
        )

        return {
            "status": "applied",
            "message": f"Settings updated directly by Admin ({len(diff)} field(s) changed).",
            "requires_approval": False,
            "fields": list(diff.keys()),
        }

    # HR Head submitting for Admin approval
    # Changes are NOT applied immediately and NOT visible as active until approved by Admin.
    req_id = str(uuid.uuid4())
    req_doc = {
        "id": req_id,
        "proposed_settings": updates,
        "before_settings": {k: before_doc.get(k) for k in updates.keys()},
        "diff": diff,
        "reason": reason or "Proposed by HR Head",
        "status": "pending_admin_approval",
        "requested_by_id": current_user["id"],
        "requested_by_name": current_user.get("name"),
        "requested_by_role": current_user.get("role") or current_user.get("rbac_role", "hr_head"),
        "date": t_info["date"],
        "day_of_week": t_info["day_of_week"],
        "time_ist": t_info["time_ist"],
        "formatted_datetime": t_info["formatted_datetime"],
        "created_at": t_info["timestamp_utc"],
        "updated_at": t_info["timestamp_utc"],
    }
    await settings_policy_requests_col.insert_one(req_doc)

    await settings_policy_audit_col.insert_one({
        "id": str(uuid.uuid4()),
        "request_id": req_id,
        "diff": diff,
        "action": "request_submitted",
        "status": "pending_admin_approval",
        "actor_id": current_user["id"],
        "actor_name": current_user.get("name"),
        "actor_role": current_user.get("role") or current_user.get("rbac_role", "hr_head"),
        "reason": reason or "Requested by HR Head",
        "date": t_info["date"],
        "day_of_week": t_info["day_of_week"],
        "time_ist": t_info["time_ist"],
        "formatted_datetime": t_info["formatted_datetime"],
        "created_at": t_info["timestamp_utc"],
    })

    # Alert all active Admins in notifications
    async for admin in users_col.find(
        {"user_type": "internal", "status": "active", "$or": [
            {"role": "admin"}, {"role": "super_admin"},
            {"rbac_role": {"$in": ["admin_owner", "super_admin", "admin"]}},
        ]},
        {"_id": 0, "id": 1}
    ):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": admin["id"],
            "type": "settings_policy_approval_required",
            "title": "Attendance Rules Change Proposal",
            "message": f"{current_user.get('name')} (HR Head) proposed {len(diff)} change(s) to attendance timing & rules. Reason: '{reason or 'No reason provided'}'. Admin approval required.",
            "read": False,
            "data": {"request_id": req_id, "diff": diff, "reason": reason},
            "created_at": t_info["timestamp_utc"],
        })

    return {
        "status": "pending_admin_approval",
        "request_id": req_id,
        "message": "Change proposal submitted for Admin approval. Current company timing & rules remain unchanged until Admin approves.",
        "requires_approval": True,
        "fields": list(diff.keys()),
        "diff": diff,
    }


@router.post("/settings/requests/{request_id}/decide")
async def decide_settings_policy_request(
    request_id: str,
    payload: SettingsPolicyDecide,
    current_user: dict = Depends(get_current_user),
):
    """Admin decides (approve or reject) a pending Attendance Settings change request."""
    if not _is_admin_user(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can approve or reject Attendance Settings requests")

    req = await settings_policy_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Settings change request not found")

    if req.get("status") != "pending_admin_approval":
        raise HTTPException(status_code=400, detail=f"Request is already resolved ({req.get('status')})")

    t_info = _get_ist_time_details()
    decision = payload.decision.lower().strip()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Decision must be 'approve' or 'reject'")

    if decision == "approve":
        proposed = dict(req["proposed_settings"])
        proposed["updated_at"] = t_info["timestamp_utc"]
        proposed["updated_by"] = current_user["id"]
        proposed["updated_by_name"] = current_user.get("name")
        # Apply changes to global attendance settings
        await attendance_settings_col.update_one(
            {"key": "global"},
            {"$set": proposed},
            upsert=True,
        )
        await _sync_leave_rules_to_types_col(proposed, current_user["id"])

        await settings_policy_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "approved",
                    "decided_by_id": current_user["id"],
                    "decided_by_name": current_user.get("name"),
                    "decided_by_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
                    "admin_note": payload.note,
                    "updated_at": t_info["timestamp_utc"],
                    "decided_at": t_info["timestamp_utc"],
                    "decided_date": t_info["date"],
                    "decided_day": t_info["day_of_week"],
                    "decided_time_ist": t_info["time_ist"],
                }
            },
        )

        await settings_policy_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "request_id": request_id,
            "action": "approved_by_admin",
            "status": "approved",
            "diff": req.get("diff"),
            "proposed_settings": proposed,
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
            "requested_by_id": req.get("requested_by_id"),
            "requested_by_name": req.get("requested_by_name"),
            "reason": req.get("reason"),
            "admin_note": payload.note,
            "date": t_info["date"],
            "day_of_week": t_info["day_of_week"],
            "time_ist": t_info["time_ist"],
            "formatted_datetime": t_info["formatted_datetime"],
            "created_at": t_info["timestamp_utc"],
        })

        # Notify HR Head that requested change was approved
        if req.get("requested_by_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": req["requested_by_id"],
                "type": "settings_policy_approved",
                "title": "Attendance Rules Change Approved",
                "message": f"Your requested attendance rules changes have been approved by Admin {current_user.get('name')} and are now active company-wide.",
                "read": False,
                "data": {"request_id": request_id, "admin_note": payload.note},
                "created_at": t_info["timestamp_utc"],
            })

        return {
            "status": "approved",
            "message": "Settings changes approved and applied successfully to live system.",
            "request_id": request_id,
        }

    else:
        # Reject
        await settings_policy_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "rejected",
                    "decided_by_id": current_user["id"],
                    "decided_by_name": current_user.get("name"),
                    "decided_by_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
                    "admin_note": payload.note,
                    "updated_at": t_info["timestamp_utc"],
                    "decided_at": t_info["timestamp_utc"],
                    "decided_date": t_info["date"],
                    "decided_day": t_info["day_of_week"],
                    "decided_time_ist": t_info["time_ist"],
                }
            },
        )

        await settings_policy_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "request_id": request_id,
            "action": "rejected_by_admin",
            "status": "rejected",
            "diff": req.get("diff"),
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
            "requested_by_id": req.get("requested_by_id"),
            "requested_by_name": req.get("requested_by_name"),
            "reason": req.get("reason"),
            "admin_note": payload.note,
            "date": t_info["date"],
            "day_of_week": t_info["day_of_week"],
            "time_ist": t_info["time_ist"],
            "formatted_datetime": t_info["formatted_datetime"],
            "created_at": t_info["timestamp_utc"],
        })

        if req.get("requested_by_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": req["requested_by_id"],
                "type": "settings_policy_rejected",
                "title": "Attendance Rules Change Rejected",
                "message": f"Your requested attendance rules changes were rejected by Admin {current_user.get('name')}. Note: {payload.note or 'No note provided'}",
                "read": False,
                "data": {"request_id": request_id, "admin_note": payload.note},
                "created_at": t_info["timestamp_utc"],
            })

        return {
            "status": "rejected",
            "message": "Settings change request has been rejected.",
            "request_id": request_id,
        }


@router.get("/settings/history")
async def get_settings_policy_history(
    limit: int = 100,
    current_user: dict = Depends(get_current_user),
):
    """Returns complete audit history of attendance timing and rule changes for Admin and HR with proper date, day of week, and time."""
    history = []
    async for a in settings_policy_audit_col.find({}, {"_id": 0}).sort("created_at", -1).limit(limit):
        if isinstance(a.get("created_at"), datetime):
            a["created_at"] = a["created_at"].isoformat()
        history.append(a)

    return {
        "total": len(history),
        "history": history,
    }


# ──────────────────────────────────────────────────────────────
# Holidays
# ──────────────────────────────────────────────────────────────
@router.get("/holidays")
async def list_holidays(
    year: Optional[int] = None,
    current_user: dict = Depends(get_current_user),
):
    q = {}
    if year:
        q["year"] = year
    items = []
    async for h in holidays_col.find(q, {"_id": 0}).sort("date", 1):
        if isinstance(h.get("created_at"), datetime):
            h["created_at"] = h["created_at"].isoformat()
        items.append(h)
    return items


@router.post("/holidays")
async def create_holiday(
    payload: HolidayCreate,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "attendance.update.all"
    )),
):
    try:
        dt = datetime.strptime(payload.date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format (YYYY-MM-DD)")
    existing = await holidays_col.find_one({"date": payload.date}, {"_id": 0, "id": 1})
    if existing:
        raise HTTPException(status_code=400, detail="Holiday already exists on this date")
    doc = {
        "id": str(uuid.uuid4()),
        "date": payload.date,
        "year": dt.year,
        "name": payload.name,
        "type": payload.type,
        "is_optional": payload.is_optional,
        "applicable_locations": payload.applicable_locations,
        "created_at": datetime.now(timezone.utc),
        "created_by": current_user["id"],
    }
    await holidays_col.insert_one(doc)
    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope=f"holiday:{payload.date}", action="create", before={},
        after={"name": payload.name, "type": payload.type},
    )
    return {"message": "Holiday created", "id": doc["id"]}


@router.patch("/holidays/{holiday_id}")
async def update_holiday(
    holiday_id: str,
    payload: HolidayUpdate,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "attendance.update.all"
    )),
):
    updates = {k: v for k, v in payload.model_dump(exclude_unset=True).items() if v is not None}
    if not updates:
        return {"message": "No changes"}
    before = await holidays_col.find_one({"id": holiday_id}, {"_id": 0})
    if not before:
        raise HTTPException(status_code=404, detail="Holiday not found")
    updates["updated_at"] = datetime.now(timezone.utc)
    await holidays_col.update_one({"id": holiday_id}, {"$set": updates})
    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope=f"holiday:{before.get('date')}", action="update",
        before={k: before.get(k) for k in updates.keys() if k != "updated_at"},
        after={k: v for k, v in updates.items() if k != "updated_at"},
    )
    return {"message": "Holiday updated"}


@router.delete("/holidays/{holiday_id}")
async def delete_holiday(
    holiday_id: str,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "attendance.update.all"
    )),
):
    before = await holidays_col.find_one({"id": holiday_id}, {"_id": 0})
    r = await holidays_col.delete_one({"id": holiday_id})
    if r.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Holiday not found")
    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope=f"holiday:{(before or {}).get('date')}", action="delete",
        before={"name": (before or {}).get("name")}, after={},
    )
    return {"message": "Holiday deleted"}


@router.post("/holidays/import-indian/{year}")
async def import_indian_holidays(
    year: int,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "attendance.update.all"
    )),
):
    """One-click import of standard India national holidays for the given year (9 entries)."""
    from migrations.attendance_leave_migration import DEFAULT_HOLIDAYS_2026
    if year < 2024 or year > 2030:
        raise HTTPException(status_code=400, detail="Year out of supported range")
    inserted = 0
    skipped = 0
    for h in DEFAULT_HOLIDAYS_2026:
        # Re-map the date to the requested year — preserves month/day
        new_date = f"{year}-{h['date'][5:]}"
        existing = await holidays_col.find_one({"date": new_date}, {"_id": 0, "id": 1})
        if existing:
            skipped += 1
            continue
        await holidays_col.insert_one({
            "id": str(uuid.uuid4()),
            "date": new_date,
            "year": year,
            "name": h["name"],
            "type": h.get("type", "public"),
            "is_optional": False,
            "applicable_locations": ["all"],
            "created_at": datetime.now(timezone.utc),
            "created_by": current_user["id"],
        })
        inserted += 1
    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope="holidays", action="bulk_import", before={"year": year},
        after={"inserted": inserted, "skipped": skipped},
    )
    return {"message": "Indian holidays imported", "inserted": inserted, "skipped": skipped}


@router.post("/holidays/copy-from/{from_year}/to/{to_year}")
async def copy_holidays_from_year(
    from_year: int,
    to_year: int,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "attendance.update.all"
    )),
):
    """Copy all holidays from from_year to to_year (preserves month/day)."""
    inserted = 0
    skipped = 0
    async for h in holidays_col.find({"year": from_year}, {"_id": 0}):
        new_date = f"{to_year}-{h['date'][5:]}"
        existing = await holidays_col.find_one({"date": new_date}, {"_id": 0, "id": 1})
        if existing:
            skipped += 1
            continue
        await holidays_col.insert_one({
            "id": str(uuid.uuid4()),
            "date": new_date,
            "year": to_year,
            "name": h["name"],
            "type": h.get("type", "public"),
            "is_optional": h.get("is_optional", False),
            "applicable_locations": h.get("applicable_locations", ["all"]),
            "created_at": datetime.now(timezone.utc),
            "created_by": current_user["id"],
        })
        inserted += 1
    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope="holidays", action="copy_year",
        before={"from_year": from_year}, after={"to_year": to_year, "inserted": inserted, "skipped": skipped},
    )
    return {"message": "Holidays copied", "inserted": inserted, "skipped": skipped}


# ──────────────────────────────────────────────────────────────
# Public Holiday Calendar Publishing & Alignment
# ──────────────────────────────────────────────────────────────
@router.post("/holidays/publish-calendar")
async def publish_holidays_calendar(
    payload: dict,
    current_user: dict = Depends(get_current_user),
):
    """
    Publishes the statutory & public holiday calendar for the year.
    Admin publishes directly; HR Head can propose.
    Reflects immediately on employee attendance calendar without penalizing Day Factor.
    """
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")

    target_year = int(payload.get("year", now_ist().year))
    t_info = _get_ist_time_details()

    # Ensure at least 8 holidays (including mandatory national holidays)
    h_count = await holidays_col.count_documents({"year": target_year})
    if h_count < 8:
        from migrations.attendance_leave_migration import DEFAULT_HOLIDAYS_2026
        for h in DEFAULT_HOLIDAYS_2026:
            h_date = f"{target_year}{h['date'][4:]}"
            existing = await holidays_col.find_one({"date": h_date}, {"_id": 0, "id": 1})
            if not existing:
                await holidays_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "name": h["name"],
                    "date": h_date,
                    "type": h.get("type", "public"),
                    "year": target_year,
                    "is_published": True,
                    "created_at": t_info["timestamp_utc"],
                    "created_by": current_user["id"],
                })

    await holidays_col.update_many(
        {"year": target_year},
        {"$set": {
            "is_published": True,
            "published_at": t_info["timestamp_utc"],
            "published_by": current_user["id"],
            "published_by_name": current_user.get("name"),
        }}
    )

    await attendance_settings_col.update_one(
        {"key": "global"},
        {"$set": {
            f"holidays_published_{target_year}": True,
            f"holidays_published_at_{target_year}": t_info["timestamp_utc"].isoformat(),
        }}
    )

    return {
        "status": "published",
        "message": f"Public & statutory holiday calendar for {target_year} published successfully. It now reflects in all employee attendance calendars and preserves Day Factor (+1.0 eligible day).",
        "year": target_year,
    }


# ──────────────────────────────────────────────────────────────
# Earned Leave (EL) & Casual Leave (CL) Accrual & Grant System
# ──────────────────────────────────────────────────────────────
@router.get("/leaves/earned-leave-accrual")
async def get_earned_leave_accrual_list(
    year: Optional[int] = None,
    period_type: Optional[str] = "quarter",  # "quarter" | "month" | "year"
    quarter: Optional[str] = None,           # "Q1", "Q2", "Q3", "Q4"
    month: Optional[int] = None,             # 1..12
    current_user: dict = Depends(get_current_user),
):
    """
    Computes Earned Leave accrual for all active employees across chosen cycle:
    - Quarterly logic (Q1, Q2, Q3, Q4) or Monthly logic (chosen month) or Annual.
    - 1 day leave for every 20 days of work performed in selected period.
    - Eligible after 180 days on rolls in calendar year.
    """
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")

    import calendar
    settings = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0}) or {}
    work_days_per_el = int(settings.get("el_days_per_work_days", 20))
    min_service_days = int(settings.get("el_min_days_service_eligibility", 180))

    now = now_ist()
    target_year = year or now.year
    period_type = (period_type or "quarter").lower()

    # Determine period boundaries
    if period_type == "quarter":
        cur_q = f"Q{((now.month - 1) // 3) + 1}"
        quarter = (quarter or cur_q).upper()
        q_map = {
            "Q1": (date(target_year, 1, 1), date(target_year, 3, 31), "Jan – Mar"),
            "Q2": (date(target_year, 4, 1), date(target_year, 6, 30), "Apr – Jun"),
            "Q3": (date(target_year, 7, 1), date(target_year, 9, 30), "Jul – Sep"),
            "Q4": (date(target_year, 10, 1), date(target_year, 12, 31), "Oct – Dec"),
        }
        start_d, end_d_raw, q_desc = q_map.get(quarter, q_map["Q4"])
        period_key = f"{quarter}_{target_year}"
        period_label = f"{quarter} {target_year} ({q_desc})"
    elif period_type == "month":
        month = int(month or now.month)
        start_d = date(target_year, month, 1)
        _, last_day = calendar.monthrange(target_year, month)
        end_d_raw = date(target_year, month, last_day)
        period_key = f"{target_year}_{month:02d}"
        period_label = f"{start_d.strftime('%B')} {target_year}"
    else:
        period_type = "year"
        start_d = date(target_year, 1, 1)
        end_d_raw = date(target_year, 12, 31)
        period_key = f"year_{target_year}"
        period_label = f"Full Year {target_year}"

    period_end = min(end_d_raw, now.date())

    results = []
    async for u in users_col.find(
        {"user_type": "internal", "status": "active"},
        {"_id": 0, "id": 1, "name": 1, "employee_id": 1, "department": 1, "designation": 1, "date_of_joining": 1, "created_at": 1}
    ).sort("name", 1):
        uid = u["id"]

        joining_val = u.get("date_of_joining") or u.get("created_at")
        j_date = None
        if joining_val:
            try:
                if isinstance(joining_val, datetime):
                    j_date = joining_val.date()
                elif isinstance(joining_val, str):
                    j_date = date.fromisoformat(joining_val[:10])
            except Exception:
                j_date = None

        year_start = date(target_year, 1, 1)
        tenure_start = max(year_start, j_date) if j_date else year_start
        days_on_rolls_year = max(0, (now.date() - tenure_start).days + 1)
        is_eligible = (days_on_rolls_year >= min_service_days)

        # Work days in the chosen period
        days_worked = await attendance_logs_col.count_documents({
            "user_id": uid,
            "date": {"$gte": start_d.isoformat(), "$lte": period_end.isoformat()},
            "punch_in_at": {"$ne": None},
        })

        # Total work days in year
        days_worked_year = await attendance_logs_col.count_documents({
            "user_id": uid,
            "date": {"$gte": f"{target_year}-01-01", "$lte": f"{target_year}-12-31"},
            "punch_in_at": {"$ne": None},
        })

        # Accrual formula: 1 day per work_days_per_el
        el_accrued = (days_worked // work_days_per_el) if is_eligible else 0

        bal = await leave_balances_col.find_one(
            {"user_id": uid, "leave_type_key": "earned_leave", "year": target_year},
            {"_id": 0, "available": 1, "earned": 1, "used": 1, "period_credits": 1}
        )
        period_credits = (bal or {}).get("period_credits", {})
        already_credited_in_period = float(period_credits.get(period_key, 0))
        already_credited_total = float(bal.get("earned", 0) if bal else 0)
        current_available = float(bal.get("available", 0) if bal else 0)
        pending_to_credit = max(0.0, float(el_accrued) - already_credited_in_period)

        pending_req = await leave_grant_requests_col.find_one(
            {"user_id": uid, "leave_type_key": "earned_leave", "year": target_year, "status": "pending_admin_approval"},
            {"_id": 0}
        )

        results.append({
            "user_id": uid,
            "name": u.get("name"),
            "employee_id": u.get("employee_id") or "EMP",
            "department": u.get("department") or "General",
            "designation": u.get("designation") or "Team Member",
            "date_of_joining": j_date.isoformat() if j_date else None,
            "days_on_rolls_year": days_on_rolls_year,
            "min_service_days_required": min_service_days,
            "is_eligible": is_eligible,
            "eligibility_message": f"Eligible (≥{min_service_days} days on rolls)" if is_eligible else f"Needs {min_service_days - days_on_rolls_year} more days to reach {min_service_days} days eligibility",
            "days_worked": days_worked,
            "days_worked_year": days_worked_year,
            "work_days_per_el": work_days_per_el,
            "el_accrued": el_accrued,
            "already_credited": already_credited_in_period,
            "already_credited_total": already_credited_total,
            "pending_to_credit": pending_to_credit,
            "current_available": current_available,
            "has_pending_approval": bool(pending_req),
            "pending_approval_days": pending_req.get("days") if pending_req else None,
        })

    return {
        "year": target_year,
        "period_type": period_type,
        "period_label": period_label,
        "period_key": period_key,
        "quarter": quarter if period_type == "quarter" else None,
        "month": month if period_type == "month" else None,
        "start_date": start_d.isoformat(),
        "end_date": end_d_raw.isoformat(),
        "work_days_per_el": work_days_per_el,
        "min_service_days": min_service_days,
        "employees": results,
    }


@router.post("/leaves/grant-earned-leave")
async def grant_earned_leave(
    payload: EarnedLeaveGrantPayload,
    current_user: dict = Depends(get_current_user),
):
    """
    Grants Earned Leave to specific employee(s).
    - Admin: Direct apply + credit to bucket list.
    - HR Head / Dept Head: Submits request for Admin approval.
    """
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")

    target_uids = payload.user_ids or ([payload.user_id] if payload.user_id else [])
    if not target_uids:
        raise HTTPException(status_code=400, detail="No employee(s) specified")

    if payload.days <= 0:
        raise HTTPException(status_code=400, detail="Days must be greater than 0")

    target_year = payload.year or now_ist().year
    t_info = _get_ist_time_details()
    is_admin = _is_admin_user(current_user)

    # Derive period_key and period_label
    period_type = (payload.period_type or "quarter").lower()
    period_key = payload.period_key
    period_label = payload.period_label

    if not period_key or not period_label:
        if period_type == "quarter":
            q = (payload.quarter or f"Q{((now_ist().month - 1) // 3) + 1}").upper()
            period_key = f"{q}_{target_year}"
            period_label = f"{q} {target_year}"
        elif period_type == "month":
            m = int(payload.month or now_ist().month)
            period_key = f"{target_year}_{m:02d}"
            import calendar
            period_label = f"{calendar.month_name[m]} {target_year}"
        else:
            period_key = f"year_{target_year}"
            period_label = f"Full Year {target_year}"

    if is_admin:
        credited_count = 0
        for uid in target_uids:
            bal = await leave_balances_col.find_one(
                {"user_id": uid, "leave_type_key": "earned_leave", "year": target_year},
                {"_id": 0}
            )
            before = float(bal.get("available", 0) if bal else 0)
            after = before + float(payload.days)

            if not bal:
                bal_doc = {
                    "id": str(uuid.uuid4()),
                    "user_id": uid,
                    "year": target_year,
                    "leave_type_key": "earned_leave",
                    "opening_balance": 0,
                    "earned": float(payload.days),
                    "used": 0,
                    "available": float(payload.days),
                    "monthly_used": {},
                    "period_credits": {period_key: float(payload.days)},
                    "last_credit_period": period_label,
                    "created_at": t_info["timestamp_utc"],
                    "updated_at": t_info["timestamp_utc"],
                }
                await leave_balances_col.insert_one(bal_doc)
            else:
                await leave_balances_col.update_one(
                    {"user_id": uid, "leave_type_key": "earned_leave", "year": target_year},
                    {
                        "$inc": {
                            "available": float(payload.days),
                            "earned": float(payload.days),
                            f"period_credits.{period_key}": float(payload.days),
                        },
                        "$set": {
                            "updated_at": t_info["timestamp_utc"],
                            "last_credit_period": period_label,
                        },
                    }
                )

            await leave_balance_history_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "date": t_info["timestamp_utc"],
                "leave_type_key": "earned_leave",
                "change_type": "earned_leave_accrual_grant",
                "delta": float(payload.days),
                "balance_before": before,
                "balance_after": after,
                "period_type": period_type,
                "period_key": period_key,
                "period_label": period_label,
                "reason": payload.reason or f"Earned Leave Accrual Grant for {period_label} (1 day per 20 days worked)",
                "triggered_by": current_user.get("name") or "Admin",
                "created_at": t_info["timestamp_utc"],
            })

            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "title": "🎉 Earned Leave Credited",
                "message": f"{payload.days} day(s) of Earned Leave for {period_label} credited to your bucket list.",
                "type": "leave_credit",
                "read": False,
                "created_at": t_info["timestamp_utc"],
            })
            credited_count += 1

        await leave_grant_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "leave_type_key": "earned_leave",
            "action": "direct_grant_by_admin",
            "user_ids": target_uids,
            "days_per_user": payload.days,
            "total_users": credited_count,
            "period_type": period_type,
            "period_key": period_key,
            "period_label": period_label,
            "reason": payload.reason or f"Earned Leave Grant for {period_label} (1 day per 20 days worked)",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "formatted_datetime": t_info["formatted_datetime"],
            "created_at": t_info["timestamp_utc"],
        })

        return {
            "status": "applied",
            "message": f"Successfully credited {payload.days} Earned Leave day(s) for {period_label} to {credited_count} employee(s).",
            "credited_count": credited_count,
            "period_label": period_label,
        }
    else:
        req_id = str(uuid.uuid4())
        req_doc = {
            "id": req_id,
            "leave_type_key": "earned_leave",
            "user_ids": target_uids,
            "days": payload.days,
            "year": target_year,
            "period_type": period_type,
            "period_key": period_key,
            "period_label": period_label,
            "reason": payload.reason or f"Earned Leave Accrual proposal for {period_label} by HR Head",
            "status": "pending_admin_approval",
            "requested_by_id": current_user["id"],
            "requested_by_name": current_user.get("name"),
            "requested_by_role": current_user.get("role") or current_user.get("rbac_role", "hr_head"),
            "formatted_datetime": t_info["formatted_datetime"],
            "created_at": t_info["timestamp_utc"],
        }
        await leave_grant_requests_col.insert_one(req_doc)

        return {
            "status": "pending_admin_approval",
            "message": f"Earned Leave grant request ({period_label}) for {len(target_uids)} employee(s) submitted for Admin approval.",
            "request_id": req_id,
            "period_label": period_label,
        }


@router.post("/leaves/credit-cl")
async def credit_casual_leave(
    payload: CasualLeaveCreditPayload,
    current_user: dict = Depends(get_current_user),
):
    """
    Credits Casual Leave (CL) to employee bucket list.
    - Admin: Directly credits leave_balances_col.
    - HR Head: Submits for Admin approval.
    """
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")

    target_year = payload.year or now_ist().year
    t_info = _get_ist_time_details()
    is_admin = _is_admin_user(current_user)

    target_uids = payload.user_ids
    if not target_uids:
        target_uids = []
        async for u in users_col.find({"user_type": "internal", "status": "active"}, {"_id": 0, "id": 1}):
            target_uids.append(u["id"])

    if not target_uids:
        raise HTTPException(status_code=400, detail="No active employees found to credit")

    # Determine period_key and period_label
    period_type = (payload.period_type or "month").lower()
    period_key = payload.period_key
    period_label = payload.period_label

    if not period_key or not period_label:
        if period_type == "quarter":
            q = (payload.quarter or f"Q{((now_ist().month - 1) // 3) + 1}").upper()
            period_key = f"{q}_{target_year}"
            period_label = f"{q} {target_year}"
        elif period_type == "month":
            m = int(payload.month or now_ist().month)
            period_key = f"{target_year}_{m:02d}"
            import calendar
            period_label = f"{calendar.month_name[m]} {target_year}"
        else:
            period_key = f"cl_{target_year}_{now_ist().strftime('%Y%m%d_%H%M%S')}"
            period_label = f"Special Allocation {target_year}"

    if is_admin:
        credited_count = 0
        for uid in target_uids:
            bal = await leave_balances_col.find_one(
                {"user_id": uid, "leave_type_key": "casual_leave", "year": target_year},
                {"_id": 0}
            )
            before = float(bal.get("available", 0) if bal else 0)
            after = before + float(payload.days)

            if not bal:
                bal_doc = {
                    "id": str(uuid.uuid4()),
                    "user_id": uid,
                    "year": target_year,
                    "leave_type_key": "casual_leave",
                    "opening_balance": float(payload.days),
                    "earned": 0,
                    "used": 0,
                    "available": float(payload.days),
                    "monthly_used": {},
                    "period_credits": {period_key: float(payload.days)},
                    "last_credit_period": period_label,
                    "created_at": t_info["timestamp_utc"],
                    "updated_at": t_info["timestamp_utc"],
                }
                await leave_balances_col.insert_one(bal_doc)
            else:
                await leave_balances_col.update_one(
                    {"user_id": uid, "leave_type_key": "casual_leave", "year": target_year},
                    {
                        "$inc": {
                            "available": float(payload.days),
                            "opening_balance": float(payload.days),
                            f"period_credits.{period_key}": float(payload.days),
                        },
                        "$set": {
                            "updated_at": t_info["timestamp_utc"],
                            "last_credit_period": period_label,
                        },
                    }
                )

            await leave_balance_history_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "date": t_info["timestamp_utc"],
                "leave_type_key": "casual_leave",
                "change_type": "casual_leave_quota_credit",
                "delta": float(payload.days),
                "balance_before": before,
                "balance_after": after,
                "period_type": period_type,
                "period_key": period_key,
                "period_label": period_label,
                "reason": payload.reason or f"Casual Leave Bucket Credit for {period_label}",
                "triggered_by": current_user.get("name") or "Admin",
                "created_at": t_info["timestamp_utc"],
            })

            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "title": "📅 Casual Leave Credited",
                "message": f"{payload.days} day(s) of Casual Leave for {period_label} credited to your bucket list.",
                "type": "leave_credit",
                "read": False,
                "created_at": t_info["timestamp_utc"],
            })
            credited_count += 1

        await leave_grant_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "leave_type_key": "casual_leave",
            "action": "cl_credit_applied",
            "days_per_user": payload.days,
            "total_users": credited_count,
            "period_type": period_type,
            "period_key": period_key,
            "period_label": period_label,
            "reason": payload.reason or f"Casual Leave Bucket Credit for {period_label}",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "formatted_datetime": t_info["formatted_datetime"],
            "created_at": t_info["timestamp_utc"],
        })

        return {
            "status": "applied",
            "message": f"Successfully credited {payload.days} Casual Leave day(s) for {period_label} to {credited_count} employee bucket(s).",
            "credited_count": credited_count,
            "period_label": period_label,
        }
    else:
        req_id = str(uuid.uuid4())
        req_doc = {
            "id": req_id,
            "leave_type_key": "casual_leave",
            "user_ids": target_uids,
            "days": payload.days,
            "year": target_year,
            "period_type": period_type,
            "period_key": period_key,
            "period_label": period_label,
            "reason": payload.reason or f"Casual Leave credit proposal for {period_label} by HR Head",
            "status": "pending_admin_approval",
            "requested_by_id": current_user["id"],
            "requested_by_name": current_user.get("name"),
            "requested_by_role": current_user.get("role") or current_user.get("rbac_role", "hr_head"),
            "formatted_datetime": t_info["formatted_datetime"],
            "created_at": t_info["timestamp_utc"],
        }
        await leave_grant_requests_col.insert_one(req_doc)

        return {
            "status": "pending_admin_approval",
            "message": f"Casual Leave credit request ({period_label}) for {len(target_uids)} employee(s) submitted for Admin approval.",
            "request_id": req_id,
            "period_label": period_label,
        }


@router.post("/leaves/credit-quota")
async def credit_leave_quota(
    payload: LeaveQuotaCreditPayload,
    current_user: dict = Depends(get_current_user),
):
    """
    Credits leave quota to employee bucket lists by frequency (quarterly, annually, monthly, custom)
    and effective credit date.
    - Admin: Directly credits leave_balances_col, creates history, notifies employees, records audit.
    - HR Head: Submits for Admin approval if not admin.
    """
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")

    lt_key = (payload.leave_type_key or "casual_leave").strip()
    if lt_key == "lwp":
        raise HTTPException(status_code=400, detail="Loss of Pay (LWP) is unpaid leave and cannot be credited to bucket list")

    days_to_credit = float(payload.days)
    if days_to_credit <= 0:
        raise HTTPException(status_code=400, detail="Days to credit must be greater than 0")

    # Determine date and year
    t_info = _get_ist_time_details()
    if payload.credit_date:
        try:
            dt = datetime.strptime(payload.credit_date.strip(), "%Y-%m-%d")
        except Exception:
            dt = now_ist()
    else:
        dt = now_ist()

    target_year = payload.year or dt.year
    credit_date_str = dt.strftime("%Y-%m-%d")
    month_num = dt.month
    quarter_num = ((month_num - 1) // 3) + 1
    quarter_str = f"Q{quarter_num}"

    # Lookup leave type for display name
    lt_doc = await leave_types_col.find_one({"key": lt_key}, {"_id": 0})
    lt_name = (lt_doc or {}).get("name") or lt_key.replace("_", " ").title()

    # Determine period_key and period_label
    pt = (payload.period_type or "quarterly").lower().strip()
    period_key = payload.period_key
    period_label = payload.period_label

    if not period_key or not period_label:
        if pt in ("quarter", "quarterly", "q"):
            q = (payload.quarter or quarter_str).upper()
            period_key = f"{q}_{target_year}"
            period_label = f"{q} {target_year}"
        elif pt in ("annual", "annually", "year", "yearly"):
            period_key = f"annual_{target_year}"
            period_label = f"Annual {target_year}"
        elif pt in ("month", "monthly", "m"):
            m = int(payload.month or month_num)
            period_key = f"{target_year}_{m:02d}"
            import calendar
            period_label = f"{calendar.month_name[m]} {target_year}"
        else: # custom
            period_key = f"{lt_key}_{dt.strftime('%Y%m%d')}"
            period_label = payload.period_label or f"Custom Credit ({credit_date_str})"

    # Target users
    target_uids = payload.user_ids
    if not target_uids:
        target_uids = []
        async for u in users_col.find({"user_type": "internal", "status": "active"}, {"_id": 0, "id": 1}):
            target_uids.append(u["id"])

    if not target_uids:
        raise HTTPException(status_code=400, detail="No active employees found to credit")

    is_admin = _is_admin_user(current_user)

    if is_admin:
        credited_count = 0
        inc_field = "earned" if lt_key == "earned_leave" else "opening_balance"
        is_carry_forward = bool(lt_doc.get("carry_forward", False))
        cf_cap = float(lt_doc.get("carry_forward_cap", 0) or 0)

        for uid in target_uids:
            bal = await leave_balances_col.find_one(
                {"user_id": uid, "leave_type_key": lt_key, "year": target_year},
                {"_id": 0}
            )
            before = float(bal.get("available", 0) if bal else 0)
            used = float(bal.get("used", 0) if bal else 0)
            period_credits = (bal or {}).get("period_credits", {})
            existing_for_period = float(period_credits.get(period_key, 0))

            if is_carry_forward:
                carried = float((bal or {}).get("carried_forward", 0))
                if cf_cap > 0:
                    carried = min(carried, cf_cap)
                if existing_for_period > 0:
                    after = max(0.0, before - existing_for_period + days_to_credit)
                else:
                    after = before + days_to_credit
            else:
                # Carry forward not enabled: available is strictly the credit for this period minus used
                after = max(0.0, days_to_credit - used)
                carried = 0.0

            if not bal:
                bal_doc = {
                    "id": str(uuid.uuid4()),
                    "user_id": uid,
                    "year": target_year,
                    "leave_type_key": lt_key,
                    "opening_balance": days_to_credit if lt_key != "earned_leave" else 0,
                    "earned": days_to_credit if lt_key == "earned_leave" else 0,
                    "used": 0,
                    "available": after,
                    "carried_forward": carried,
                    "monthly_used": {},
                    "period_credits": {period_key: days_to_credit},
                    "last_credit_period": period_label,
                    "last_credit_date": credit_date_str,
                    "created_at": t_info["timestamp_utc"],
                    "updated_at": t_info["timestamp_utc"],
                }
                await leave_balances_col.insert_one(bal_doc)
            else:
                update_set = {
                    "available": after,
                    "carried_forward": carried,
                    f"period_credits.{period_key}": days_to_credit,
                    "updated_at": t_info["timestamp_utc"],
                    "last_credit_period": period_label,
                    "last_credit_date": credit_date_str,
                }
                if not is_carry_forward:
                    update_set[inc_field] = days_to_credit
                await leave_balances_col.update_one(
                    {"user_id": uid, "leave_type_key": lt_key, "year": target_year},
                    {
                        "$set": update_set,
                        **({"$inc": {inc_field: days_to_credit}} if is_carry_forward else {})
                    }
                )

            # Record in history
            await leave_balance_history_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "date": t_info["timestamp_utc"],
                "leave_type_key": lt_key,
                "change_type": f"{lt_key}_quota_credit",
                "delta": days_to_credit,
                "balance_before": before,
                "balance_after": after,
                "period_type": pt,
                "period_key": period_key,
                "period_label": period_label,
                "credit_date": credit_date_str,
                "reason": payload.reason or f"{lt_name} Quota Credit for {period_label} (Effective: {credit_date_str})",
                "triggered_by": current_user.get("name") or "Admin",
                "created_at": t_info["timestamp_utc"],
            })

            # Send employee notification
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "title": f"📅 {lt_name} Credited",
                "message": f"{days_to_credit} day(s) of {lt_name} for {period_label} credited to your bucket list (Effective: {credit_date_str}).",
                "type": "leave_credit",
                "read": False,
                "created_at": t_info["timestamp_utc"],
            })
            credited_count += 1

        # Audit trail
        await leave_grant_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "leave_type_key": lt_key,
            "action": f"{lt_key}_quota_credit_applied",
            "days_per_user": days_to_credit,
            "total_users": credited_count,
            "period_type": pt,
            "period_key": period_key,
            "period_label": period_label,
            "credit_date": credit_date_str,
            "reason": payload.reason or f"{lt_name} Bucket Credit for {period_label}",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "formatted_datetime": t_info["formatted_datetime"],
            "created_at": t_info["timestamp_utc"],
        })

        return {
            "status": "applied",
            "message": f"Successfully credited {days_to_credit} day(s) of {lt_name} for {period_label} ({credit_date_str}) to {credited_count} employee bucket(s).",
            "credited_count": credited_count,
            "period_label": period_label,
            "credit_date": credit_date_str,
            "days": days_to_credit,
            "leave_type_key": lt_key,
        }
    else:
        req_id = str(uuid.uuid4())
        req_doc = {
            "id": req_id,
            "leave_type_key": lt_key,
            "user_ids": target_uids,
            "days": days_to_credit,
            "year": target_year,
            "period_type": pt,
            "period_key": period_key,
            "period_label": period_label,
            "credit_date": credit_date_str,
            "reason": payload.reason or f"{lt_name} credit proposal for {period_label} by HR Head",
            "status": "pending_admin_approval",
            "requested_by_id": current_user["id"],
            "requested_by_name": current_user.get("name"),
            "requested_by_role": current_user.get("role") or current_user.get("rbac_role", "hr_head"),
            "formatted_datetime": t_info["formatted_datetime"],
            "created_at": t_info["timestamp_utc"],
        }
        await leave_grant_requests_col.insert_one(req_doc)

        return {
            "status": "pending_admin_approval",
            "message": f"{lt_name} credit proposal ({period_label}) for {len(target_uids)} employee(s) submitted for Admin approval.",
            "request_id": req_id,
            "period_label": period_label,
            "credit_date": credit_date_str,
        }


async def auto_credit_recurring_leave_quotas() -> dict:
    """
    Automated scheduler engine:
    Scans all active leave types with auto_credit_enabled == True.
    Determines if current period (quarter, month, year) has already been credited.
    If not credited yet, automatically credits the quota to all active internal employee buckets!
    Idempotent: verifies period_credits to prevent double crediting.
    """
    now = now_ist()
    target_year = now.year
    month_num = now.month
    quarter_num = ((month_num - 1) // 3) + 1
    t_info = _get_ist_time_details()

    results = []
    active_uids = []
    async for u in users_col.find({"user_type": "internal", "status": "active"}, {"_id": 0, "id": 1}):
        active_uids.append(u["id"])

    if not active_uids:
        return {"status": "skipped", "reason": "No active employees"}

    async for lt in leave_types_col.find({"is_active": True, "auto_credit_enabled": True}, {"_id": 0}):
        lt_key = lt.get("key")
        if not lt_key or lt_key == "lwp":
            continue

        freq = (lt.get("credit_frequency") or "quarterly").lower()
        annual_quota = float(lt.get("annual_quota", 0))
        monthly_cap = float(lt.get("monthly_cap", 0))

        # Determine days per cycle
        if lt.get("credit_days_per_cycle") is not None and float(lt.get("credit_days_per_cycle")) > 0:
            days = float(lt.get("credit_days_per_cycle"))
        elif freq == "quarterly":
            days = max(0.5, round((annual_quota / 4.0) * 2) / 2)
        elif freq == "annually":
            days = annual_quota
        elif freq == "monthly":
            days = monthly_cap if monthly_cap > 0 else (max(0.5, round((annual_quota / 12.0) * 2) / 2) or 1.0)
        else:
            days = 1.0

        if days <= 0:
            continue

        # Determine period key and label
        if freq == "quarterly":
            period_key = f"Q{quarter_num}_{target_year}"
            period_label = f"Q{quarter_num} {target_year}"
        elif freq == "monthly":
            period_key = f"{target_year}_{month_num:02d}"
            import calendar
            period_label = f"{calendar.month_name[month_num]} {target_year}"
        elif freq == "annually":
            period_key = f"annual_{target_year}"
            period_label = f"Annual {target_year}"
        else:
            continue

        inc_field = "earned" if lt_key == "earned_leave" else "opening_balance"
        lt_name = lt.get("name", lt_key)
        is_carry_forward = bool(lt.get("carry_forward", False))
        cf_cap = float(lt.get("carry_forward_cap", 0) or 0)
        credited_uids = []

        for uid in active_uids:
            bal = await leave_balances_col.find_one(
                {"user_id": uid, "leave_type_key": lt_key, "year": target_year},
                {"_id": 0}
            )
            # Idempotency check: don't credit if already credited for this period
            period_credits = (bal or {}).get("period_credits", {})
            if period_key in period_credits:
                continue

            before = float(bal.get("available", 0) if bal else 0)
            used = float(bal.get("used", 0) if bal else 0)

            if is_carry_forward:
                carried = float((bal or {}).get("carried_forward", 0))
                if cf_cap > 0:
                    carried = min(carried, cf_cap)
                after = before + days
            else:
                carried = 0.0
                after = max(0.0, days - used)

            if not bal:
                bal_doc = {
                    "id": str(uuid.uuid4()),
                    "user_id": uid,
                    "year": target_year,
                    "leave_type_key": lt_key,
                    "opening_balance": days if lt_key != "earned_leave" else 0,
                    "earned": days if lt_key == "earned_leave" else 0,
                    "used": 0,
                    "available": after,
                    "carried_forward": carried,
                    "monthly_used": {},
                    "period_credits": {period_key: days},
                    "last_credit_period": period_label,
                    "last_credit_date": now.strftime("%Y-%m-%d"),
                    "created_at": t_info["timestamp_utc"],
                    "updated_at": t_info["timestamp_utc"],
                }
                await leave_balances_col.insert_one(bal_doc)
            else:
                update_set = {
                    "available": after,
                    "carried_forward": carried,
                    f"period_credits.{period_key}": days,
                    "updated_at": t_info["timestamp_utc"],
                    "last_credit_period": period_label,
                    "last_credit_date": now.strftime("%Y-%m-%d"),
                }
                if not is_carry_forward:
                    update_set[inc_field] = days
                await leave_balances_col.update_one(
                    {"user_id": uid, "leave_type_key": lt_key, "year": target_year},
                    {
                        "$set": update_set,
                        **({"$inc": {inc_field: days}} if is_carry_forward else {})
                    }
                )

            await leave_balance_history_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "date": t_info["timestamp_utc"],
                "leave_type_key": lt_key,
                "change_type": f"{lt_key}_auto_{freq}_credit",
                "delta": days,
                "balance_before": before,
                "balance_after": after,
                "period_type": freq,
                "period_key": period_key,
                "period_label": period_label,
                "credit_date": now.strftime("%Y-%m-%d"),
                "reason": f"Automated {freq.capitalize()} Bucket Credit for {period_label}",
                "triggered_by": "System Automated Scheduler",
                "created_at": t_info["timestamp_utc"],
            })

            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "title": f"📅 {lt_name} Credited ({period_label})",
                "message": f"{days} day(s) of {lt_name} automatically credited for {period_label}.",
                "type": "leave_credit",
                "read": False,
                "created_at": t_info["timestamp_utc"],
            })
            credited_uids.append(uid)

        if credited_uids:
            await leave_grant_audit_col.insert_one({
                "id": str(uuid.uuid4()),
                "leave_type_key": lt_key,
                "action": f"{lt_key}_auto_{freq}_credit_applied",
                "days_per_user": days,
                "total_users": len(credited_uids),
                "period_type": freq,
                "period_key": period_key,
                "period_label": period_label,
                "credit_date": now.strftime("%Y-%m-%d"),
                "reason": f"Automated recurring {freq} credit applied",
                "actor_id": "system_scheduler",
                "actor_name": "System Scheduler",
                "formatted_datetime": t_info["formatted_datetime"],
                "created_at": t_info["timestamp_utc"],
            })
            results.append({
                "leave_type_key": lt_key,
                "period": period_label,
                "days": days,
                "users_credited": len(credited_uids)
            })

    return {"status": "success", "runs": results}


@router.post("/leaves/run-auto-credits")
async def run_auto_credits_now(
    current_user: dict = Depends(get_current_user),
):
    """Admin or HR Head manually triggers recurring auto-credit evaluation."""
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")
    res = await auto_credit_recurring_leave_quotas()
    return res


@router.get("/leaves/grant-requests")
async def list_leave_grant_requests(
    current_user: dict = Depends(get_current_user),
):
    """Lists pending and historical leave grant approval requests."""
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Forbidden")

    items = []
    async for req in leave_grant_requests_col.find({}, {"_id": 0}).sort("created_at", -1):
        for f in ("created_at", "updated_at", "decided_at"):
            if isinstance(req.get(f), datetime):
                req[f] = req[f].isoformat()
        items.append(req)
    return items


@router.post("/leaves/decide-grant-request/{request_id}")
async def decide_leave_grant_request(
    request_id: str,
    payload: LeaveGrantDecisionPayload,
    current_user: dict = Depends(get_current_user),
):
    """Admin approves or rejects pending leave grant requests (EL / CL)."""
    if not _is_admin_user(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can decide on leave grant requests")

    req = await leave_grant_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Grant request not found")

    if req.get("status") != "pending_admin_approval":
        raise HTTPException(status_code=400, detail=f"Request is already resolved ({req.get('status')})")

    decision = payload.decision.lower().strip()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Decision must be 'approve' or 'reject'")

    t_info = _get_ist_time_details()
    target_uids = req.get("user_ids", [])
    days = float(req.get("days", 0))
    lt_key = req.get("leave_type_key", "earned_leave")
    target_year = req.get("year", now_ist().year)
    period_type = req.get("period_type", "custom")
    period_label = req.get("period_label", f"{target_year}")
    period_key = req.get("period_key") or f"grant_{req.get('id')[:8]}"

    if decision == "approve":
        for uid in target_uids:
            bal = await leave_balances_col.find_one(
                {"user_id": uid, "leave_type_key": lt_key, "year": target_year},
                {"_id": 0}
            )
            before = float(bal.get("available", 0) if bal else 0)
            after = before + days

            if not bal:
                bal_doc = {
                    "id": str(uuid.uuid4()),
                    "user_id": uid,
                    "year": target_year,
                    "leave_type_key": lt_key,
                    "opening_balance": days if lt_key == "casual_leave" else 0,
                    "earned": days if lt_key == "earned_leave" else 0,
                    "used": 0,
                    "available": days,
                    "monthly_used": {},
                    "period_credits": {period_key: days},
                    "last_credit_period": period_label,
                    "created_at": t_info["timestamp_utc"],
                    "updated_at": t_info["timestamp_utc"],
                }
                await leave_balances_col.insert_one(bal_doc)
            else:
                inc_field = "earned" if lt_key == "earned_leave" else "opening_balance"
                await leave_balances_col.update_one(
                    {"user_id": uid, "leave_type_key": lt_key, "year": target_year},
                    {
                        "$inc": {
                            "available": days,
                            inc_field: days,
                            f"period_credits.{period_key}": days,
                        },
                        "$set": {
                            "updated_at": t_info["timestamp_utc"],
                            "last_credit_period": period_label,
                        },
                    }
                )

            await leave_balance_history_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "date": t_info["timestamp_utc"],
                "leave_type_key": lt_key,
                "change_type": f"{lt_key}_approved_grant",
                "delta": days,
                "balance_before": before,
                "balance_after": after,
                "period_type": period_type,
                "period_key": period_key,
                "period_label": period_label,
                "reason": f"Approved grant for {period_label}: {req.get('reason')} (Decided by {current_user.get('name')})",
                "triggered_by": current_user.get("name") or "Admin",
                "created_at": t_info["timestamp_utc"],
            })

            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "title": f"🎉 {lt_key.replace('_', ' ').title()} Credited",
                "message": f"Admin approved {days} day(s) of {lt_key.replace('_', ' ').title()} for {period_label}.",
                "type": "leave_credit",
                "read": False,
                "created_at": t_info["timestamp_utc"],
            })

        await leave_grant_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "approved",
                    "decided_by_id": current_user["id"],
                    "decided_by_name": current_user.get("name"),
                    "admin_note": payload.note,
                    "decided_at": t_info["timestamp_utc"],
                    "formatted_decided_datetime": t_info["formatted_datetime"],
                }
            }
        )

        return {"status": "approved", "message": f"Approved {days} day(s) grant for {len(target_uids)} employee(s)."}

    else:
        await leave_grant_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "rejected",
                    "decided_by_id": current_user["id"],
                    "decided_by_name": current_user.get("name"),
                    "admin_note": payload.note,
                    "decided_at": t_info["timestamp_utc"],
                    "formatted_decided_datetime": t_info["formatted_datetime"],
                }
            }
        )
        return {"status": "rejected", "message": "Grant request rejected."}


# ──────────────────────────────────────────────────────────────
# Leave types — Phase 3B enhanced CRUD
# ──────────────────────────────────────────────────────────────
class LeaveTypeCreate(BaseModel):
    key: str = Field(min_length=3, max_length=40, pattern=r"^[a-z][a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=80)
    short_code: str = Field(min_length=1, max_length=8)
    annual_quota: int = Field(default=0, ge=0)
    monthly_cap: int = Field(default=0, ge=0)
    max_consecutive: int = Field(default=7, ge=1, le=365)
    carry_forward: bool = False
    carry_forward_cap: int = Field(default=0, ge=0)
    requires_proof_after_days: int = Field(default=0, ge=0)
    min_notice_days: int = Field(default=0, ge=0)
    color: str = "#6b7280"
    description: Optional[str] = None
    applicable_to: List[str] = ["all"]
    credit_frequency: Optional[str] = "quarterly"
    auto_credit_enabled: Optional[bool] = False
    credit_days_per_cycle: Optional[float] = None


# Fields that system leave types cannot have edited
SYSTEM_LOCKED_FIELDS = {"name"}


async def _leave_type_usage_stats(key: str) -> dict:
    """Compute usage stats for a leave type."""
    active_apps = await leave_requests_col.count_documents({
        "leave_type_key": key,
        "status": {"$in": ["pending_l1", "pending_final"]},
    })
    approved_future = await leave_requests_col.count_documents({
        "leave_type_key": key,
        "status": "approved",
        "from_date": {"$gte": datetime.now(timezone.utc).strftime("%Y-%m-%d")},
    })
    employees_used = await leave_requests_col.distinct("user_id", {"leave_type_key": key})
    historical = await leave_requests_col.count_documents({"leave_type_key": key})
    return {
        "active_applications": active_apps,
        "approved_future": approved_future,
        "employees_used": len(employees_used),
        "historical_total": historical,
    }


@router.get("/leave-types")
async def list_leave_types(
    include_inactive: bool = True,
    current_user: dict = Depends(get_current_user),
):
    items = []
    q = {} if include_inactive else {"is_active": True, "soft_deleted": {"$ne": True}}
    async for lt in leave_types_col.find(q, {"_id": 0}).sort("sort_order", 1):
        # Serialize datetimes
        for f in ("created_at", "updated_at", "deleted_at"):
            if isinstance(lt.get(f), datetime):
                lt[f] = lt[f].isoformat()
        lt["stats"] = await _leave_type_usage_stats(lt["key"])
        items.append(lt)
    return items


@router.get("/leave-types/{key}/usage")
async def get_leave_type_usage(
    key: str,
    current_user: dict = Depends(require_any_permission(
        "system.view.all", "leave.view.all"
    )),
):
    lt = await leave_types_col.find_one({"key": key}, {"_id": 0, "key": 1, "name": 1, "is_system": 1})
    if not lt:
        raise HTTPException(status_code=404, detail="Leave type not found")
    stats = await _leave_type_usage_stats(key)
    return {**lt, "stats": stats}


@router.post("/leave-types")
async def create_leave_type(
    payload: LeaveTypeCreate,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "leave.approve.final"
    )),
):
    # Only block active (non-soft-deleted) duplicates — allow re-using a key after soft-delete
    existing = await leave_types_col.find_one(
        {"key": payload.key, "soft_deleted": {"$ne": True}},
        {"_id": 0, "id": 1},
    )
    if existing:
        raise HTTPException(status_code=400, detail=f"Leave type '{payload.key}' already exists")

    # If a soft-deleted record exists for this key, archive it under a versioned key
    soft_deleted_old = await leave_types_col.find_one(
        {"key": payload.key, "soft_deleted": True}, {"_id": 0, "id": 1}
    )
    if soft_deleted_old:
        archived_key = f"{payload.key}__archived_{int(datetime.now(timezone.utc).timestamp())}"
        await leave_types_col.update_one(
            {"id": soft_deleted_old["id"]},
            {"$set": {"key": archived_key, "archived_at": datetime.now(timezone.utc)}},
        )

    last = await leave_types_col.find_one({}, {"_id": 0, "sort_order": 1}, sort=[("sort_order", -1)])
    sort_order = (last.get("sort_order", 0) + 1) if last else 1

    doc = {
        "id": str(uuid.uuid4()),
        **payload.model_dump(),
        "is_active": True,
        "is_system": False,
        "soft_deleted": False,
        "sort_order": sort_order,
        "created_at": datetime.now(timezone.utc),
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name"),
    }
    await leave_types_col.insert_one(doc)
    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope=f"leave_type:{payload.key}", action="create", before={}, after=payload.model_dump(),
    )
    return {"message": "Leave type created", "id": doc["id"], "key": doc["key"]}


@router.patch("/leave-types/{key}")
async def update_leave_type(
    key: str,
    payload: LeaveTypeUpdate,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "leave.approve.final"
    )),
):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return {"message": "No changes"}
    before_doc = await leave_types_col.find_one({"key": key}, {"_id": 0})
    if not before_doc:
        raise HTTPException(status_code=404, detail="Leave type not found")

    # Block locked fields on system types
    if before_doc.get("is_system"):
        locked_attempts = [f for f in updates if f in SYSTEM_LOCKED_FIELDS]
        if locked_attempts:
            raise HTTPException(
                status_code=403,
                detail=f"Cannot modify field(s) {locked_attempts} on system leave type. Allowed: quota, cap, consecutive, color, description, is_active.",
            )

    before_snap = {k: before_doc.get(k) for k in updates.keys()}
    updates["updated_at"] = datetime.now(timezone.utc)
    updates["updated_by"] = current_user["id"]
    updates["updated_by_name"] = current_user.get("name")
    await leave_types_col.update_one({"key": key}, {"$set": updates})

    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope=f"leave_type:{key}", action="update", before=before_snap,
        after={k: v for k, v in updates.items() if k not in ("updated_at", "updated_by", "updated_by_name")},
    )
    return {"message": "Leave type updated", "fields": list(k for k in updates.keys() if k not in ("updated_at", "updated_by", "updated_by_name"))}


@router.post("/leave-types/{key}/deactivate")
async def deactivate_leave_type(
    key: str,
    payload: LeaveTypeToggle,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "leave.approve.final"
    )),
):
    lt = await leave_types_col.find_one({"key": key}, {"_id": 0})
    if not lt:
        raise HTTPException(status_code=404, detail="Leave type not found")
    if not lt.get("is_active", True):
        return {"message": "Already inactive"}

    await leave_types_col.update_one(
        {"key": key},
        {"$set": {
            "is_active": False,
            "deactivated_at": datetime.now(timezone.utc),
            "deactivated_by": current_user["id"],
            "deactivation_reason": payload.reason,
            "updated_at": datetime.now(timezone.utc),
        }},
    )
    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope=f"leave_type:{key}", action="deactivate",
        before={"is_active": True}, after={"is_active": False},
        note=payload.reason or "",
    )
    return {"message": f"{lt.get('name')} deactivated. Existing applications remain valid."}


@router.post("/leave-types/{key}/activate")
async def activate_leave_type(
    key: str,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "leave.approve.final"
    )),
):
    lt = await leave_types_col.find_one({"key": key}, {"_id": 0})
    if not lt:
        raise HTTPException(status_code=404, detail="Leave type not found")
    if lt.get("soft_deleted"):
        raise HTTPException(status_code=400, detail="Soft-deleted types cannot be reactivated. Create a new type instead.")
    if lt.get("is_active"):
        return {"message": "Already active"}

    await leave_types_col.update_one(
        {"key": key},
        {"$set": {
            "is_active": True,
            "reactivated_at": datetime.now(timezone.utc),
            "reactivated_by": current_user["id"],
            "updated_at": datetime.now(timezone.utc),
        }},
    )
    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope=f"leave_type:{key}", action="activate",
        before={"is_active": False}, after={"is_active": True},
    )
    return {"message": f"{lt.get('name')} activated"}


@router.delete("/leave-types/{key}")
async def delete_leave_type(
    key: str,
    payload: LeaveTypeDelete,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "leave.approve.final"
    )),
):
    """Soft-delete a CUSTOM leave type. System types cannot be deleted."""
    lt = await leave_types_col.find_one({"key": key}, {"_id": 0})
    if not lt:
        raise HTTPException(status_code=404, detail="Leave type not found")
    if lt.get("is_system"):
        raise HTTPException(
            status_code=403,
            detail=f"System leave type '{key}' cannot be deleted. Use deactivate instead.",
        )

    now = datetime.now(timezone.utc)
    # Cancel pending applications
    pending = await leave_requests_col.update_many(
        {"leave_type_key": key, "status": {"$in": ["pending_l1", "pending_final"]}},
        {"$set": {
            "status": "cancelled",
            "cancelled_at": now,
            "cancelled_by": "system",
            "cancellation_reason": f"Leave type '{lt.get('name')}' was deleted by admin",
        }},
    )

    # Notify affected applicants
    async for r in leave_requests_col.find(
        {"leave_type_key": key, "status": "cancelled", "cancelled_at": now},
        {"_id": 0, "user_id": 1, "from_date": 1, "to_date": 1},
    ):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": r["user_id"],
            "title": "Leave application cancelled",
            "message": f"Your '{lt.get('name')}' application ({r['from_date']} → {r['to_date']}) was cancelled because the leave type was removed.",
            "type": "leave_type_deleted",
            "read": False,
            "created_at": now,
        })

    # Soft delete the type
    await leave_types_col.update_one(
        {"key": key},
        {"$set": {
            "is_active": False,
            "soft_deleted": True,
            "deleted_at": now,
            "deleted_by": current_user["id"],
            "deleted_by_name": current_user.get("name"),
            "delete_reason": payload.reason,
            "updated_at": now,
        }},
    )

    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope=f"leave_type:{key}", action="soft_delete",
        before={"is_active": True, "soft_deleted": False},
        after={"is_active": False, "soft_deleted": True, "cancelled_applications": pending.modified_count},
        note=payload.reason,
    )
    return {
        "message": "Leave type soft-deleted",
        "cancelled_applications": pending.modified_count,
    }


# ──────────────────────────────────────────────────────────────
# Approver config
# ──────────────────────────────────────────────────────────────
class ApproverConfigUpdate(BaseModel):
    final_approver_logic: Optional[str] = None  # specific_user | by_department | reports_to_chain
    final_approver_user_id: Optional[str] = None
    final_approvers_by_department: Optional[dict] = None
    backup_approver_user_id: Optional[str] = None
    # Optional advanced rules (stored under settings dict)
    allow_skip_l1_emergency: Optional[bool] = None
    allow_manager_self_approve: Optional[bool] = None
    auto_approve_l1_after_days: Optional[int] = None
    auto_approve_final_after_days: Optional[int] = None
    escalate_after_days: Optional[int] = None
    long_leave_requires_dept_head: Optional[bool] = None
    lwp_requires_admin: Optional[bool] = None


@router.get("/approvers/config")
async def get_approver_config(
    current_user: dict = Depends(require_any_permission(
        "system.view.all", "leave.view.all", "attendance.view.all"
    )),
):
    s = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="Settings not initialized")

    out = {
        "final_approver_logic": s.get("final_approver_logic"),
        "final_approver_user_id": s.get("final_approver_user_id"),
        "final_approver_user": None,
        "final_approvers_by_department": s.get("final_approvers_by_department", {}),
        "backup_approver_user_id": s.get("backup_approver_user_id"),
        "backup_approver_user": None,
        "allow_skip_l1_emergency": s.get("allow_skip_l1_emergency", False),
        "allow_manager_self_approve": s.get("allow_manager_self_approve", False),
        "auto_approve_l1_after_days": s.get("auto_approve_l1_after_days", 0),
        "auto_approve_final_after_days": s.get("auto_approve_final_after_days", 0),
        "escalate_after_days": s.get("escalate_after_days", 3),
        "long_leave_requires_dept_head": s.get("long_leave_requires_dept_head", False),
        "lwp_requires_admin": s.get("lwp_requires_admin", False),
    }

    if s.get("final_approver_user_id"):
        u = await users_col.find_one(
            {"id": s["final_approver_user_id"]},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "rbac_role": 1, "designation": 1, "department": 1},
        )
        out["final_approver_user"] = u

    if s.get("backup_approver_user_id"):
        u = await users_col.find_one(
            {"id": s["backup_approver_user_id"]},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "rbac_role": 1, "designation": 1, "department": 1},
        )
        out["backup_approver_user"] = u

    # Expand dept-wise approver objects
    expanded = {}
    for dept_key, user_id in (s.get("final_approvers_by_department") or {}).items():
        if user_id:
            u = await users_col.find_one(
                {"id": user_id},
                {"_id": 0, "id": 1, "name": 1, "designation": 1},
            )
            expanded[dept_key] = u
    out["final_approvers_by_department_expanded"] = expanded

    return out


@router.patch("/approvers/config")
async def update_approver_config(
    payload: ApproverConfigUpdate,
    current_user: dict = Depends(require_any_permission(
        "system.update.any", "attendance.update.all"
    )),
):
    # Preserve null values — allow admins to clear approvers explicitly
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        return {"message": "No changes"}

    # Validate user IDs (only when explicitly set to a non-null value)
    for field in ("final_approver_user_id", "backup_approver_user_id"):
        if updates.get(field):
            u = await users_col.find_one({"id": updates[field], "status": "active"}, {"_id": 0, "id": 1})
            if not u:
                raise HTTPException(status_code=400, detail=f"{field} is not an active user")

    if "final_approvers_by_department" in updates and updates["final_approvers_by_department"]:
        for dept, uid in updates["final_approvers_by_department"].items():
            if uid:
                u = await users_col.find_one({"id": uid, "status": "active"}, {"_id": 0, "id": 1})
                if not u:
                    raise HTTPException(status_code=400, detail=f"Dept '{dept}' approver is not an active user")

    before_doc = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0})
    before_snap = {k: (before_doc or {}).get(k) for k in updates.keys()}

    updates["updated_at"] = datetime.now(timezone.utc)
    updates["updated_by"] = current_user["id"]
    await attendance_settings_col.update_one({"key": "global"}, {"$set": updates})

    await _log_audit(
        actor_id=current_user["id"], actor_name=current_user.get("name"),
        scope="approver_config", action="update", before=before_snap,
        after={k: v for k, v in updates.items() if k not in ("updated_at", "updated_by")},
    )
    return {"message": "Approver config updated", "fields": list(k for k in updates.keys() if k not in ("updated_at", "updated_by"))}


@router.get("/approvers/simulate/{user_id}")
async def simulate_approval_chain(
    user_id: str,
    current_user: dict = Depends(require_any_permission(
        "system.view.all", "leave.view.all"
    )),
):
    """Simulate the approval chain for any user — useful for HR to verify config."""
    user = await users_col.find_one(
        {"id": user_id},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "department": 1, "rbac_role": 1,
         "designation": 1, "reports_to": 1, "user_type": 1},
    )
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    from core.attendance_logic import resolve_approvers
    chain = await resolve_approvers(user)

    return {
        "applicant": user,
        "l1_manager": {
            "user_id": chain["l1_manager_id"],
            "name": chain["l1_manager_name"],
        } if chain["l1_manager_id"] else None,
        "final_approver": {
            "user_id": chain["final_approver_id"],
            "name": chain["final_approver_name"],
        } if chain["final_approver_id"] else None,
        "skips_l1": user["id"] == chain["l1_manager_id"],
        "single_stage": chain["l1_manager_id"] == chain["final_approver_id"],
    }


@router.get("/eligible-approvers")
async def list_eligible_approvers(
    current_user: dict = Depends(require_any_permission(
        "system.view.all", "leave.view.all"
    )),
):
    """Active internal users who can be set as approvers (Heads, Admin)."""
    items = []
    async for u in users_col.find(
        {
            "user_type": "internal",
            "status": "active",
            "rbac_role": {"$in": [
                "admin_owner", "sales_head", "marketing_head",
                "ops_head", "hr_head", "accounts_head",
                "it_admin", "compliance_officer",
                "sales_manager", "operations_manager",
            ]},
        },
        {"_id": 0, "id": 1, "name": 1, "email": 1, "rbac_role": 1,
         "department": 1, "designation": 1, "employee_id": 1, "avatar_url": 1},
    ).sort("name", 1):
        items.append(u)
    return items


# ──────────────────────────────────────────────────────────────
# Audit Log
# ──────────────────────────────────────────────────────────────
@router.get("/audit-log")
async def list_audit_log(
    scope: Optional[str] = None,
    limit: int = 50,
    current_user: dict = Depends(require_any_permission(
        "system.view.all", "leave.view.all", "attendance.view.all"
    )),
):
    q = {}
    if scope:
        q["scope"] = scope
    items = []
    async for a in policy_audit_col.find(q, {"_id": 0}).sort("created_at", -1).limit(limit):
        if isinstance(a.get("created_at"), datetime):
            a["created_at"] = a["created_at"].isoformat()
        items.append(a)
    return items


# ──────────────────────────────────────────────────────────────
# Department Saturday Policy & Approval Workflow
# ──────────────────────────────────────────────────────────────
SATURDAY_POLICY_OPTIONS = [
    {
        "id": "alternate_saturdays_off",
        "name": "Alternate Saturdays Off (Default)",
        "description": "2nd & 4th Saturday off, 1st, 3rd, and 5th working (Mon-Sat work, Sundays off)",
        "badge_color": "blue",
    },
    {
        "id": "all_saturdays_off",
        "name": "All Saturdays Off",
        "description": "5-day work week: every Saturday & Sunday off (Mon-Fri work)",
        "badge_color": "emerald",
    },
    {
        "id": "all_saturdays_working",
        "name": "All Saturdays Working",
        "description": "6-day work week: every Saturday working (Mon-Sat work, Sundays off)",
        "badge_color": "amber",
    },
]


def _is_admin_user(user: dict) -> bool:
    role = str(user.get("role", "")).lower()
    rbac_role = str(user.get("rbac_role", "")).lower()
    perms = user.get("permissions", [])
    return (
        role in ("admin", "super_admin") or
        rbac_role in ("admin_owner", "super_admin", "admin") or
        "*" in perms or "system.manage" in perms
    )


def _is_hr_head_or_admin(user: dict) -> bool:
    if _is_admin_user(user):
        return True
    role = str(user.get("role", "")).lower()
    rbac_role = str(user.get("rbac_role", "")).lower()
    perms = user.get("permissions", [])
    return (
        role in ("hr", "hr_head", "hr_manager") or
        rbac_role in ("hr_head", "hr_manager") or
        "attendance.update.all" in perms or
        "leave.manage" in perms or
        "users.manage" in perms
    )


@router.get("/saturday-policy")
async def get_saturday_policies(current_user: dict = Depends(get_current_user)):
    """Returns current department Saturday policies, options, and pending approval requests."""
    settings = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0}) or {}
    policies = settings.get("department_saturday_policies", {})

    dept_names = set()
    async for d in departments_col.find({}, {"_id": 0, "name": 1}):
        if d.get("name"):
            dept_names.add(d["name"].strip())
    user_depts = await users_col.distinct("department", {"user_type": "internal"})
    for u in user_depts:
        if u and str(u).strip():
            dept_names.add(str(u).strip())
    if not dept_names:
        dept_names = {"General", "Sales", "Marketing", "Operations", "Accounts", "Engineering", "HR"}

    departments_list = sorted(list(dept_names))

    pending = []
    async for r in saturday_policy_requests_col.find(
        {"status": "pending_admin_approval"}, {"_id": 0}
    ).sort("created_at", -1):
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
        if isinstance(r.get("updated_at"), datetime):
            r["updated_at"] = r["updated_at"].isoformat()
        pending.append(r)

    is_admin = _is_admin_user(current_user)
    is_hr_head = _is_hr_head_or_admin(current_user)

    return {
        "policies": policies,
        "policy_options": SATURDAY_POLICY_OPTIONS,
        "departments": departments_list,
        "pending_requests": pending,
        "is_admin": is_admin,
        "is_hr_head": is_hr_head,
        "can_approve": is_admin,
        "can_request": is_hr_head or is_admin,
        "note": "Admin can apply Saturday policies directly. HR Head requests require Admin approval before taking effect.",
    }


@router.post("/saturday-policy/request")
async def request_saturday_policy_change(
    payload: SaturdayPolicyRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Initiates a Saturday policy change for a department:
    - If Admin: Applied directly and logged to audit.
    - If HR Head: Submitted for Admin approval (status: pending_admin_approval) and alerts Admin.
    """
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR Head and Admin can update or request Saturday policy changes")

    valid_policy_ids = {opt["id"] for opt in SATURDAY_POLICY_OPTIONS}
    if payload.policy not in valid_policy_ids:
        raise HTTPException(status_code=400, detail=f"Invalid policy '{payload.policy}'. Must be one of {valid_policy_ids}")

    dept_clean = payload.department.strip()
    dept_key = dept_clean.lower()
    now_utc = datetime.now(timezone.utc)
    settings = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0}) or {}
    current_policies = settings.get("department_saturday_policies", {})
    old_policy = current_policies.get(dept_key, "alternate_saturdays_off")

    is_admin = _is_admin_user(current_user)

    if is_admin:
        current_policies[dept_key] = payload.policy
        await attendance_settings_col.update_one(
            {"key": "global"},
            {
                "$set": {
                    f"department_saturday_policies.{dept_key}": payload.policy,
                    "updated_at": now_utc,
                    "updated_by": current_user["id"],
                }
            },
            upsert=True,
        )

        audit_id = str(uuid.uuid4())
        await saturday_policy_audit_col.insert_one({
            "id": audit_id,
            "department": dept_clean,
            "department_key": dept_key,
            "old_policy": old_policy,
            "new_policy": payload.policy,
            "action": "applied_by_admin",
            "status": "applied",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role"),
            "reason": payload.reason or "Direct update by Admin",
            "created_at": now_utc,
        })

        return {
            "status": "applied",
            "message": f"Saturday policy for '{dept_clean}' directly updated to '{payload.policy}' by Admin.",
            "department": dept_clean,
            "policy": payload.policy,
            "requires_approval": False,
        }

    # HR Head submitting for Admin approval
    req_id = str(uuid.uuid4())
    req_doc = {
        "id": req_id,
        "department": dept_clean,
        "department_key": dept_key,
        "old_policy": old_policy,
        "requested_policy": payload.policy,
        "effective_from": payload.effective_from,
        "reason": payload.reason or "HR policy change request",
        "status": "pending_admin_approval",
        "requested_by_id": current_user["id"],
        "requested_by_name": current_user.get("name"),
        "requested_by_role": current_user.get("role") or current_user.get("rbac_role", "hr_head"),
        "created_at": now_utc,
        "updated_at": now_utc,
    }
    await saturday_policy_requests_col.insert_one(req_doc)

    await saturday_policy_audit_col.insert_one({
        "id": str(uuid.uuid4()),
        "request_id": req_id,
        "department": dept_clean,
        "department_key": dept_key,
        "old_policy": old_policy,
        "new_policy": payload.policy,
        "action": "request_submitted",
        "status": "pending_admin_approval",
        "actor_id": current_user["id"],
        "actor_name": current_user.get("name"),
        "actor_role": current_user.get("role") or current_user.get("rbac_role"),
        "reason": payload.reason or "Requested by HR Head",
        "created_at": now_utc,
    })

    # Alert Admins in notifications
    async for admin in users_col.find(
        {"user_type": "internal", "status": "active", "$or": [
            {"role": "admin"}, {"role": "super_admin"},
            {"rbac_role": {"$in": ["admin_owner", "super_admin", "admin"]}},
        ]},
        {"_id": 0, "id": 1}
    ):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": admin["id"],
            "type": "saturday_policy_approval_required",
            "title": f"Saturday Policy Approval Needed: {dept_clean}",
            "message": f"{current_user.get('name')} (HR Head) requested to update Saturday policy for {dept_clean} to '{payload.policy}'. Admin approval required.",
            "read": False,
            "data": {"request_id": req_id, "department": dept_clean, "policy": payload.policy},
            "created_at": now_utc,
        })

    return {
        "status": "pending_admin_approval",
        "request_id": req_id,
        "message": f"Change request for '{dept_clean}' submitted successfully. It will take effect once approved by Admin.",
        "department": dept_clean,
        "requested_policy": payload.policy,
        "requires_approval": True,
    }


@router.post("/saturday-policy/requests/{request_id}/decide")
async def decide_saturday_policy_request(
    request_id: str,
    payload: SaturdayPolicyDecide,
    current_user: dict = Depends(get_current_user),
):
    """Admin decides (approve or reject) a pending Saturday policy change request."""
    if not _is_admin_user(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can approve or reject Saturday policy requests")

    req = await saturday_policy_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Saturday policy request not found")

    if req.get("status") != "pending_admin_approval":
        raise HTTPException(status_code=400, detail=f"Request is already resolved ({req.get('status')})")

    now_utc = datetime.now(timezone.utc)
    decision = payload.decision.lower().strip()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Decision must be 'approve' or 'reject'")

    if decision == "approve":
        dept_key = req["department_key"]
        new_pol = req["requested_policy"]

        await attendance_settings_col.update_one(
            {"key": "global"},
            {
                "$set": {
                    f"department_saturday_policies.{dept_key}": new_pol,
                    "updated_at": now_utc,
                    "updated_by": current_user["id"],
                }
            },
            upsert=True,
        )

        await saturday_policy_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "approved",
                    "decided_by_id": current_user["id"],
                    "decided_by_name": current_user.get("name"),
                    "decided_at": now_utc,
                    "admin_note": payload.note,
                    "updated_at": now_utc,
                }
            }
        )

        await saturday_policy_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "request_id": request_id,
            "department": req["department"],
            "department_key": req["department_key"],
            "old_policy": req.get("old_policy"),
            "new_policy": new_pol,
            "action": "approved_by_admin",
            "status": "approved",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role"),
            "requester_id": req.get("requested_by_id"),
            "requester_name": req.get("requested_by_name"),
            "admin_note": payload.note,
            "created_at": now_utc,
        })

        if req.get("requested_by_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": req["requested_by_id"],
                "type": "saturday_policy_decision",
                "title": f"Saturday Policy Request Approved: {req['department']}",
                "message": f"Your request to change {req['department']} Saturday policy to '{new_pol}' has been approved by Admin {current_user.get('name')}.",
                "read": False,
                "data": {"request_id": request_id, "status": "approved"},
                "created_at": now_utc,
            })

        return {
            "message": f"Approved and applied Saturday policy '{new_pol}' for {req['department']}.",
            "status": "approved",
        }

    else:
        await saturday_policy_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "rejected",
                    "decided_by_id": current_user["id"],
                    "decided_by_name": current_user.get("name"),
                    "decided_at": now_utc,
                    "admin_note": payload.note,
                    "updated_at": now_utc,
                }
            }
        )

        await saturday_policy_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "request_id": request_id,
            "department": req["department"],
            "department_key": req["department_key"],
            "old_policy": req.get("old_policy"),
            "new_policy": req.get("requested_policy"),
            "action": "rejected_by_admin",
            "status": "rejected",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role"),
            "requester_id": req.get("requested_by_id"),
            "requester_name": req.get("requested_by_name"),
            "admin_note": payload.note,
            "created_at": now_utc,
        })

        if req.get("requested_by_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": req["requested_by_id"],
                "type": "saturday_policy_decision",
                "title": f"Saturday Policy Request Rejected: {req['department']}",
                "message": f"Your request to change {req['department']} Saturday policy was rejected by Admin {current_user.get('name')}. Note: {payload.note or 'No notes provided'}",
                "read": False,
                "data": {"request_id": request_id, "status": "rejected"},
                "created_at": now_utc,
            })

        return {
            "message": f"Rejected Saturday policy change request for {req['department']}.",
            "status": "rejected",
        }


@router.get("/saturday-policy/history")
async def get_saturday_policy_history(
    limit: int = 100,
    current_user: dict = Depends(get_current_user),
):
    """Returns complete audit history of Saturday policy changes and requests for Admin and HR."""
    history = []
    async for a in saturday_policy_audit_col.find({}, {"_id": 0}).sort("created_at", -1).limit(limit):
        if isinstance(a.get("created_at"), datetime):
            a["created_at"] = a["created_at"].isoformat()
        history.append(a)

    return {
        "total": len(history),
        "history": history,
    }


# ──────────────────────────────────────────────────────────────
# Shift Policy Configuration & Approval Workflow
# ──────────────────────────────────────────────────────────────
@router.get("/shifts")
async def get_hr_shifts(current_user: dict = Depends(get_current_user)):
    """Returns all master shifts, allowed departments, pending approval requests, and role capabilities."""
    shifts = await get_all_shifts_master()

    dept_names = set()
    async for d in departments_col.find({}, {"_id": 0, "name": 1}):
        if d.get("name"):
            dept_names.add(d["name"].strip())
    user_depts = await users_col.distinct("department", {"user_type": "internal"})
    for u in user_depts:
        if u and str(u).strip():
            dept_names.add(str(u).strip())
    if not dept_names:
        dept_names = {"General", "Sales", "Marketing", "Operations", "Accounts", "Engineering", "HR"}

    pending = []
    async for r in shift_policy_requests_col.find(
        {"status": "pending_admin_approval"}, {"_id": 0}
    ).sort("created_at", -1):
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
        if isinstance(r.get("updated_at"), datetime):
            r["updated_at"] = r["updated_at"].isoformat()
        pending.append(r)

    is_admin = _is_admin_user(current_user)
    is_hr_head = _is_hr_head_or_admin(current_user)

    return {
        "shifts": shifts,
        "departments": sorted(list(dept_names)),
        "pending_requests": pending,
        "is_admin": is_admin,
        "is_hr_head": is_hr_head,
        "can_approve": is_admin,
        "can_request": is_hr_head or is_admin,
        "note": "Admin can apply shift timings and department permissions directly. HR Head requests require Admin approval before taking effect.",
    }


async def _notify_employees_about_shift_change(
    shift_doc: dict,
    is_new: bool,
    actor_name: str,
    action_type: str = "update",
) -> int:
    """
    Notifies all eligible employees when an Admin updates an existing shift, implements a new shift,
    or deactivates a shift.
    """
    allowed_depts = [str(d).strip().lower() for d in shift_doc.get("allowed_departments", ["all"])]
    now_utc = datetime.now(timezone.utc)
    t_info = _get_ist_time_details()

    user_query = {"user_type": "internal", "status": "active"}
    if "all" not in allowed_depts:
        user_query["department"] = {
            "$regex": f"^({'|'.join(re.escape(d) for d in allowed_depts)})$",
            "$options": "i",
        }

    shift_name = shift_doc.get("name", "Work Shift")
    start_t = shift_doc.get("start_time", "10:00")
    end_t = shift_doc.get("end_time", "19:00")
    cutoff = shift_doc.get("grace_cutoff_time") or compute_grace_cutoff(start_t, shift_doc.get("late_threshold_minutes", 15))
    span = shift_doc.get("total_span_hours", 8.0)

    if action_type == "new":
        title = f"New Work Shift Implemented: {shift_name}"
        message = (
            f"Admin {actor_name} introduced a new work shift: '{shift_name}' "
            f"({start_t} – {end_t}, grace cutoff: {cutoff}). "
            f"Daily span: {span}h (1h lunch included). "
            f"You can now select this shift for your upcoming work schedule."
        )
    elif action_type == "deactivate":
        title = f"Work Shift Retired: {shift_name}"
        message = (
            f"Admin {actor_name} retired work shift '{shift_name}'. "
            f"If you had selected this shift, please review and select an active shift for next week."
        )
    else:
        title = f"Work Shift Timing Updated: {shift_name}"
        message = (
            f"Admin {actor_name} updated timings for '{shift_name}' to: "
            f"{start_t} – {end_t} (Grace cutoff: {cutoff}, {span}h total span with 1h lunch included). "
            f"Your attendance punch rules and shift schedule adapt to this updated timing immediately."
        )

    notifs = []
    async for u in users_col.find(user_query, {"_id": 0, "id": 1}):
        notifs.append({
            "id": str(uuid.uuid4()),
            "user_id": u["id"],
            "type": "shift_schedule_alert",
            "title": title,
            "message": message,
            "read": False,
            "data": {
                "shift_id": shift_doc.get("id"),
                "shift_name": shift_name,
                "start_time": start_t,
                "end_time": end_t,
                "grace_cutoff_time": cutoff,
                "allowed_departments": shift_doc.get("allowed_departments", ["all"]),
                "date": t_info["date"],
                "time_ist": t_info["time_ist"],
            },
            "created_at": now_utc,
        })

    if notifs:
        await notifications_col.insert_many(notifs)
    return len(notifs)


async def _synchronize_shift_preferences_and_settings(shift_doc: dict):
    """
    When Admin saves or updates a shift:
    1. Synchronizes all employee_shift_preferences records for this shift_id so their stored shift_start,
       shift_end, grace_cutoff_time, and shift_name reflect the updated timings.
    2. If standard / default shift, synchronizes attendance_settings_col ('global') so default start/end times match.
    """
    shift_id = shift_doc["id"]
    await employee_shift_preferences_col.update_many(
        {"shift_id": shift_id},
        {
            "$set": {
                "shift_name": shift_doc["name"],
                "shift_start": shift_doc["start_time"],
                "shift_end": shift_doc["end_time"],
                "grace_cutoff_time": shift_doc["grace_cutoff_time"],
                "total_span_hours": shift_doc.get("total_span_hours", 8.0),
                "work_hours": shift_doc.get("work_hours", 7.0),
                "lunch_break_hours": shift_doc.get("lunch_break_hours", 1.0),
            }
        }
    )
    if shift_id == "shift_standard" or shift_doc.get("is_default"):
        await attendance_settings_col.update_one(
            {"key": "global"},
            {
                "$set": {
                    "office_start_time": shift_doc["start_time"],
                    "office_end_time": shift_doc["end_time"],
                    "late_threshold_minutes": shift_doc.get("late_threshold_minutes", 15),
                    "min_work_hours": shift_doc.get("total_span_hours", 8.0),
                    "updated_at": datetime.now(timezone.utc),
                }
            },
            upsert=True,
        )


@router.post("/shifts/request")
async def request_shift_policy_change(
    payload: ShiftPolicyRequestPayload,
    current_user: dict = Depends(get_current_user),
):
    """
    Creates or updates a shift timing & department permission:
    - If Admin: Applied directly to shifts_master_col, syncs preferences, notifies employees, and logged to audit.
    - If HR Head: Submitted for Admin approval (status: pending_admin_approval) and alerts Admin.
    """
    if not _is_hr_head_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only HR Head and Admin can configure shifts and department permissions")

    # Validate start_time format
    try:
        sh, sm = map(int, payload.start_time.strip().split(":"))
        if not (0 <= sh <= 23 and 0 <= sm <= 59):
            raise ValueError()
    except Exception:
        raise HTTPException(status_code=400, detail="start_time must be in 'HH:MM' 24-hour format (e.g., '10:00' or '11:00')")

    grace_cutoff = compute_grace_cutoff(payload.start_time, payload.late_threshold_minutes or 15)

    # Calculate end_time if not provided
    end_time = payload.end_time
    if not end_time or not str(end_time).strip():
        span_mins = int((payload.total_span_hours or 8.0) * 60)
        tot = (sh * 60 + sm + span_mins) % (24 * 60)
        end_time = f"{tot // 60:02d}:{tot % 60:02d}"

    t_info = _get_ist_time_details()
    is_admin = _is_admin_user(current_user)

    shift_id = payload.shift_id.strip() if payload.shift_id else f"shift_{uuid.uuid4().hex[:8]}"
    allowed_depts = [str(d).strip() for d in payload.allowed_departments if str(d).strip()]
    if not allowed_depts:
        allowed_depts = ["all"]

    shift_doc = {
        "id": shift_id,
        "name": payload.name.strip(),
        "start_time": payload.start_time.strip(),
        "end_time": end_time.strip(),
        "late_threshold_minutes": payload.late_threshold_minutes or 15,
        "grace_cutoff_time": grace_cutoff,
        "total_span_hours": payload.total_span_hours or 8.0,
        "work_hours": payload.work_hours or 7.0,
        "lunch_break_hours": payload.lunch_break_hours or 1.0,
        "allowed_departments": allowed_depts,
        "description": payload.description or f"{payload.name}: {payload.start_time} - {end_time} (Grace cutoff: {grace_cutoff})",
        "is_active": payload.is_active if payload.is_active is not None else True,
        "is_default": payload.is_default or False,
        "updated_at": t_info["timestamp_utc"],
        "updated_by": current_user["id"],
    }

    if is_admin:
        existing_shift = await shifts_master_col.find_one({"id": shift_id}, {"_id": 0})
        is_new = existing_shift is None

        await shifts_master_col.update_one({"id": shift_id}, {"$set": shift_doc}, upsert=True)

        # Synchronize employee preferences and global settings
        await _synchronize_shift_preferences_and_settings(shift_doc)

        # Notify all eligible employees about the shift change / implementation
        notified_count = await _notify_employees_about_shift_change(
            shift_doc=shift_doc,
            is_new=is_new,
            actor_name=current_user.get("name") or "Admin",
            action_type="new" if is_new else "update",
        )

        audit_id = str(uuid.uuid4())
        await shift_policy_audit_col.insert_one({
            "id": audit_id,
            "date": t_info["date"],
            "day_of_week": t_info["day_of_week"],
            "time_ist": t_info["time_ist"],
            "formatted_datetime": t_info["formatted_datetime"],
            "shift_id": shift_id,
            "shift_name": payload.name.strip(),
            "start_time": payload.start_time.strip(),
            "end_time": end_time.strip(),
            "grace_cutoff_time": grace_cutoff,
            "allowed_departments": allowed_depts,
            "action": "created_by_admin" if is_new else "applied_by_admin",
            "status": "applied",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
            "reason": payload.reason or ("New shift implemented by Admin" if is_new else "Direct configuration by Admin"),
            "notified_count": notified_count,
            "created_at": t_info["timestamp_utc"],
        })

        action_word = "implemented" if is_new else "updated"
        return {
            "status": "applied",
            "message": f"Shift '{payload.name.strip()}' {action_word} and applied successfully. {notified_count} employee(s) notified.",
            "shift": shift_doc,
            "notified_employees_count": notified_count,
            "requires_approval": False,
        }

    # HR Head submitting for Admin approval
    req_id = str(uuid.uuid4())
    req_doc = {
        "id": req_id,
        "shift_id": shift_id,
        "shift_name": payload.name.strip(),
        "start_time": payload.start_time.strip(),
        "end_time": end_time.strip(),
        "late_threshold_minutes": payload.late_threshold_minutes or 15,
        "grace_cutoff_time": grace_cutoff,
        "total_span_hours": payload.total_span_hours or 8.0,
        "work_hours": payload.work_hours or 7.0,
        "lunch_break_hours": payload.lunch_break_hours or 1.0,
        "allowed_departments": allowed_depts,
        "description": payload.description,
        "reason": payload.reason or "Shift configuration requested by HR Head",
        "effective_from": payload.effective_from,
        "status": "pending_admin_approval",
        "requested_by_id": current_user["id"],
        "requested_by_name": current_user.get("name"),
        "requested_by_role": current_user.get("role") or current_user.get("rbac_role", "hr_head"),
        "date": t_info["date"],
        "day_of_week": t_info["day_of_week"],
        "time_ist": t_info["time_ist"],
        "created_at": t_info["timestamp_utc"],
        "updated_at": t_info["timestamp_utc"],
    }
    await shift_policy_requests_col.insert_one(req_doc)

    await shift_policy_audit_col.insert_one({
        "id": str(uuid.uuid4()),
        "request_id": req_id,
        "date": t_info["date"],
        "day_of_week": t_info["day_of_week"],
        "time_ist": t_info["time_ist"],
        "formatted_datetime": t_info["formatted_datetime"],
        "shift_id": shift_id,
        "shift_name": payload.name.strip(),
        "start_time": payload.start_time.strip(),
        "end_time": end_time.strip(),
        "grace_cutoff_time": grace_cutoff,
        "allowed_departments": allowed_depts,
        "action": "request_submitted",
        "status": "pending_admin_approval",
        "actor_id": current_user["id"],
        "actor_name": current_user.get("name"),
        "actor_role": current_user.get("role") or current_user.get("rbac_role", "hr_head"),
        "reason": payload.reason or "Submitted for Admin approval by HR Head",
        "created_at": t_info["timestamp_utc"],
    })

    # Alert Admins in notifications
    dept_str = ", ".join(allowed_depts) if allowed_depts != ["all"] else "All Departments"
    async for admin in users_col.find(
        {"user_type": "internal", "status": "active", "$or": [
            {"role": "admin"}, {"role": "super_admin"},
            {"rbac_role": {"$in": ["admin_owner", "super_admin", "admin"]}},
        ]},
        {"_id": 0, "id": 1}
    ):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": admin["id"],
            "type": "shift_policy_approval_required",
            "title": f"Shift Policy Approval Needed: {payload.name}",
            "message": f"{current_user.get('name')} (HR Head) proposed shift '{payload.name}' ({payload.start_time} - {end_time}, grace cutoff {grace_cutoff}) for departments: {dept_str}. Admin approval required.",
            "read": False,
            "data": {"request_id": req_id, "shift_id": shift_id, "shift_name": payload.name},
            "created_at": t_info["timestamp_utc"],
        })

    return {
        "status": "pending_admin_approval",
        "request_id": req_id,
        "message": f"Shift proposal for '{payload.name}' submitted successfully. It will take effect once approved by Admin.",
        "shift_id": shift_id,
        "shift_name": payload.name,
        "requires_approval": True,
    }


@router.post("/shifts/requests/{request_id}/decide")
async def decide_shift_policy_request(
    request_id: str,
    payload: ShiftPolicyDecidePayload,
    current_user: dict = Depends(get_current_user),
):
    """Admin decides (approve or reject) a pending shift policy change request."""
    if not _is_admin_user(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can approve or reject shift policy requests")

    req = await shift_policy_requests_col.find_one({"id": request_id}, {"_id": 0})
    if not req:
        raise HTTPException(status_code=404, detail="Shift policy request not found")

    if req.get("status") != "pending_admin_approval":
        raise HTTPException(status_code=400, detail=f"Request is already resolved ({req.get('status')})")

    t_info = _get_ist_time_details()
    decision = payload.decision.lower().strip()
    if decision not in ("approve", "reject"):
        raise HTTPException(status_code=400, detail="Decision must be 'approve' or 'reject'")

    if decision == "approve":
        shift_id = req["shift_id"]
        shift_doc = {
            "id": shift_id,
            "name": req["shift_name"],
            "start_time": req["start_time"],
            "end_time": req["end_time"],
            "late_threshold_minutes": req.get("late_threshold_minutes", 15),
            "grace_cutoff_time": req.get("grace_cutoff_time") or compute_grace_cutoff(req["start_time"], req.get("late_threshold_minutes", 15)),
            "total_span_hours": req.get("total_span_hours", 8.0),
            "work_hours": req.get("work_hours", 7.0),
            "lunch_break_hours": req.get("lunch_break_hours", 1.0),
            "allowed_departments": req.get("allowed_departments", ["all"]),
            "description": req.get("description") or f"{req['shift_name']}: {req['start_time']} - {req['end_time']}",
            "is_active": True,
            "updated_at": t_info["timestamp_utc"],
            "updated_by": current_user["id"],
        }
        await shifts_master_col.update_one({"id": shift_id}, {"$set": shift_doc}, upsert=True)

        # Synchronize employee preferences and global settings
        await _synchronize_shift_preferences_and_settings(shift_doc)

        # Notify all eligible employees about the approved shift change
        notified_count = await _notify_employees_about_shift_change(
            shift_doc=shift_doc,
            is_new=False,
            actor_name=current_user.get("name") or "Admin",
            action_type="update",
        )

        await shift_policy_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "approved",
                    "decided_by_id": current_user["id"],
                    "decided_by_name": current_user.get("name"),
                    "decided_at": t_info["timestamp_utc"],
                    "admin_note": payload.note,
                    "updated_at": t_info["timestamp_utc"],
                }
            }
        )

        await shift_policy_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "request_id": request_id,
            "date": t_info["date"],
            "day_of_week": t_info["day_of_week"],
            "time_ist": t_info["time_ist"],
            "formatted_datetime": t_info["formatted_datetime"],
            "shift_id": shift_id,
            "shift_name": req["shift_name"],
            "start_time": req["start_time"],
            "end_time": req["end_time"],
            "grace_cutoff_time": req.get("grace_cutoff_time"),
            "allowed_departments": req.get("allowed_departments", ["all"]),
            "action": "approved_by_admin",
            "status": "approved",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
            "requester_id": req.get("requested_by_id"),
            "requester_name": req.get("requested_by_name"),
            "admin_note": payload.note,
            "notified_count": notified_count,
            "created_at": t_info["timestamp_utc"],
        })

        if req.get("requested_by_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": req["requested_by_id"],
                "type": "shift_policy_decision",
                "title": f"Shift Policy Approved: {req['shift_name']}",
                "message": f"Your proposal for shift '{req['shift_name']}' ({req['start_time']} - {req['end_time']}) has been approved by Admin {current_user.get('name')}. {notified_count} employee(s) have been notified.",
                "read": False,
                "data": {"request_id": request_id, "shift_id": shift_id, "status": "approved"},
                "created_at": t_info["timestamp_utc"],
            })

        return {
            "message": f"Approved and applied shift policy '{req['shift_name']}'. {notified_count} employee(s) notified.",
            "status": "approved",
            "shift": shift_doc,
            "notified_employees_count": notified_count,
        }

    else:
        await shift_policy_requests_col.update_one(
            {"id": request_id},
            {
                "$set": {
                    "status": "rejected",
                    "decided_by_id": current_user["id"],
                    "decided_by_name": current_user.get("name"),
                    "decided_at": t_info["timestamp_utc"],
                    "admin_note": payload.note,
                    "updated_at": t_info["timestamp_utc"],
                }
            }
        )

        await shift_policy_audit_col.insert_one({
            "id": str(uuid.uuid4()),
            "request_id": request_id,
            "date": t_info["date"],
            "day_of_week": t_info["day_of_week"],
            "time_ist": t_info["time_ist"],
            "formatted_datetime": t_info["formatted_datetime"],
            "shift_id": req.get("shift_id"),
            "shift_name": req.get("shift_name"),
            "start_time": req.get("start_time"),
            "end_time": req.get("end_time"),
            "grace_cutoff_time": req.get("grace_cutoff_time"),
            "allowed_departments": req.get("allowed_departments", ["all"]),
            "action": "rejected_by_admin",
            "status": "rejected",
            "actor_id": current_user["id"],
            "actor_name": current_user.get("name"),
            "actor_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
            "requester_id": req.get("requested_by_id"),
            "requester_name": req.get("requested_by_name"),
            "admin_note": payload.note,
            "created_at": t_info["timestamp_utc"],
        })

        if req.get("requested_by_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": req["requested_by_id"],
                "type": "shift_policy_decision",
                "title": f"Shift Policy Request Rejected: {req['shift_name']}",
                "message": f"Your proposal for shift '{req['shift_name']}' was rejected by Admin {current_user.get('name')}. Note: {payload.note or 'No notes provided'}",
                "read": False,
                "data": {"request_id": request_id, "shift_id": req.get("shift_id"), "status": "rejected"},
                "created_at": t_info["timestamp_utc"],
            })

        return {
            "message": f"Rejected shift policy request for '{req['shift_name']}'.",
            "status": "rejected",
        }


@router.get("/shifts/history")
async def get_shift_policy_history(
    limit: int = 100,
    current_user: dict = Depends(get_current_user),
):
    """Returns complete audit history of shift timing and department permission changes for Admin and HR with proper date, day of week, and time."""
    history = []
    async for a in shift_policy_audit_col.find({}, {"_id": 0}).sort("created_at", -1).limit(limit):
        if isinstance(a.get("created_at"), datetime):
            a["created_at"] = a["created_at"].isoformat()
        history.append(a)

    return {
        "total": len(history),
        "history": history,
    }


@router.delete("/shifts/{shift_id}")
async def deactivate_shift(
    shift_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Admin can deactivate a shift so employees cannot select it."""
    if not _is_admin_user(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can deactivate shifts directly")

    if shift_id == "shift_standard":
        raise HTTPException(status_code=400, detail="Cannot deactivate the default standard shift")

    s = await shifts_master_col.find_one({"id": shift_id}, {"_id": 0})
    if not s:
        raise HTTPException(status_code=404, detail="Shift not found")

    t_info = _get_ist_time_details()
    await shifts_master_col.update_one({"id": shift_id}, {"$set": {"is_active": False, "updated_at": t_info["timestamp_utc"]}})

    # Notify employees that shift was retired
    notified_count = await _notify_employees_about_shift_change(
        shift_doc=s,
        is_new=False,
        actor_name=current_user.get("name") or "Admin",
        action_type="deactivate",
    )

    await shift_policy_audit_col.insert_one({
        "id": str(uuid.uuid4()),
        "date": t_info["date"],
        "day_of_week": t_info["day_of_week"],
        "time_ist": t_info["time_ist"],
        "formatted_datetime": t_info["formatted_datetime"],
        "shift_id": shift_id,
        "shift_name": s.get("name"),
        "action": "deactivated_by_admin",
        "status": "deactivated",
        "actor_id": current_user["id"],
        "actor_name": current_user.get("name"),
        "actor_role": current_user.get("role") or current_user.get("rbac_role", "admin"),
        "notified_count": notified_count,
        "created_at": t_info["timestamp_utc"],
    })

    return {
        "message": f"Shift '{s.get('name')}' deactivated successfully. {notified_count} employee(s) notified.",
        "status": "deactivated",
        "notified_employees_count": notified_count,
    }
