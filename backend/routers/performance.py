"""Performance Router — Score Card & Day Factor Engine

Features:
- Score Card: Work hours completion, On-Time punch punctuality, Shift adherence, Late penalties, and composite Performance Rating (0-100).
- Day Factor Card: Eligible Day Factor = (Days on Rolls in period - Unauthorized Absences - Suspensions - 0.5 * Half Days) / Total Days in Period.
  Fully accounts for and protects legal rights: Approved paid leave, annual leaves, statutory holidays, maternity leaves, medical leave supported by certificate, and leaves for POSH / legal proceedings count as eligible days. Nobody loses pool share for using a legal right.
- Timeframes supported: Monthly, Quarterly (Q1-Q4), Half-Yearly (H1-H2 / 6 Months), and Yearly.
- Accessible by all employees (view own performance) and HR Head / Admin / Reporting Managers (view employee / team performance).
"""

import calendar
import math
import uuid
from datetime import datetime, date, timezone, timedelta
from typing import Optional, List, Dict, Any

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query
from core.auth import get_current_user
from core.database import (
    db, attendance_settings_col, attendance_logs_col, leave_types_col,
    leave_requests_col, holidays_col, late_marks_tracker_col,
    lwp_records_col, users_col, attendance_regularizations_col,
    scorecards_col, scorecard_overrides_col, scorecard_approvals_col,
    growth_pool_policy_col,
)
from core.scorecard_templates import (
    resolve_employee_scorecard, ANNEXURE_2_DEPARTMENT_TEMPLATES,
    COMMON_KPIS_CONFIG, normalize_department,
)
from core.attendance_logic import (
    now_ist, today_ist_str, parse_date, date_range,
    is_weekly_off, get_settings, DEFAULT_OFFICE_SETTINGS,
)
from core.growth_pool_engine import resolve_employee_level

router = APIRouter(prefix="/performance", tags=["Performance & Day Factor"])


async def ensure_leave_types_and_holidays_synced():
    """Ensures POSH & Legal Proceedings Leave is in editable leave_types_col and holidays are seeded."""
    try:
        # 1. Ensure POSH & Legal Proceedings Leave exists in editable leave types master
        posh_exists = await leave_types_col.find_one(
            {"key": {"$in": ["posh_legal", "posh_leave"]}},
            {"_id": 0}
        )
        if not posh_exists:
            now = datetime.now(timezone.utc)
            posh_doc = {
                "id": str(uuid.uuid4()),
                "key": "posh_legal",
                "name": "POSH & Legal Proceedings Leave",
                "short_code": "POSH",
                "annual_quota": 90,
                "monthly_cap": 0,
                "max_consecutive": 90,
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
            }
            await leave_types_col.insert_one(posh_doc)

        # 2. Ensure Bereavement Leave exists
        bl_exists = await leave_types_col.find_one({"key": "bereavement_leave"}, {"_id": 0})
        if not bl_exists:
            now = datetime.now(timezone.utc)
            await leave_types_col.insert_one({
                "id": str(uuid.uuid4()),
                "key": "bereavement_leave",
                "name": "Bereavement Leave",
                "short_code": "BL",
                "annual_quota": 3,
                "monthly_cap": 0,
                "max_consecutive": 3,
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
            })

        # 3. Ensure Marriage Leave exists
        ml_exists = await leave_types_col.find_one({"key": "marriage_leave"}, {"_id": 0})
        if not ml_exists:
            now = datetime.now(timezone.utc)
            await leave_types_col.insert_one({
                "id": str(uuid.uuid4()),
                "key": "marriage_leave",
                "name": "Marriage Leave",
                "short_code": "MARR",
                "annual_quota": 3,
                "monthly_cap": 0,
                "max_consecutive": 3,
                "carry_forward": False,
                "carry_forward_cap": 0,
                "requires_proof_after_days": 0,
                "min_notice_days": 15,
                "color": "#f59e0b",
                "applicable_to": ["all"],
                "is_system": True,
                "is_active": True,
                "soft_deleted": False,
                "sort_order": 10,
                "created_at": now,
            })

        # 4. Ensure holidays from attendance migration are seeded in holidays_col
        from migrations.attendance_leave_migration import DEFAULT_HOLIDAYS_2026
        now = datetime.now(timezone.utc)
        for h in DEFAULT_HOLIDAYS_2026:
            exists = await holidays_col.find_one({"date": h["date"]}, {"_id": 0})
            if not exists:
                await holidays_col.insert_one({
                    "id": str(uuid.uuid4()),
                    **h,
                    "year": int(h["date"][:4]),
                    "is_optional": False,
                    "applicable_locations": ["all"],
                    "created_at": now,
                    "created_by": "system",
                })
    except Exception as e:
        print(f"[Performance Sync WARN] {e}")


def _get_period_bounds(
    period_type: str,
    year: int,
    month: Optional[int] = None,
    quarter: Optional[int] = None,
    half: Optional[int] = None,
) -> Dict[str, Any]:
    """Calculates start_date, end_date, total calendar days, and label for any timeframe."""
    period_type = (period_type or "quarterly").lower()
    today = now_ist().date()

    if period_type == "monthly":
        m = month if (month and 1 <= month <= 12) else today.month
        start_d = date(year, m, 1)
        last_day = calendar.monthrange(year, m)[1]
        end_d = date(year, m, last_day)
        label = f"{calendar.month_name[m]} {year}"
        sub_label = f"{start_d.strftime('%b %d')} - {end_d.strftime('%b %d, %Y')}"
        period_key = f"{year}-M{m:02d}"

    elif period_type == "quarterly":
        current_q = (today.month - 1) // 3 + 1
        q = quarter if (quarter and 1 <= quarter <= 4) else current_q
        if q == 1:
            start_d, end_d = date(year, 1, 1), date(year, 3, 31)
        elif q == 2:
            start_d, end_d = date(year, 4, 1), date(year, 6, 30)
        elif q == 3:
            start_d, end_d = date(year, 7, 1), date(year, 9, 30)
        else:
            start_d, end_d = date(year, 10, 1), date(year, 12, 31)
        label = f"Quarter {q} ({year})"
        sub_label = f"{start_d.strftime('%b %d')} - {end_d.strftime('%b %d, %Y')}"
        period_key = f"{year}-Q{q}"

    elif period_type == "half_yearly":
        current_h = 1 if today.month <= 6 else 2
        h = half if (half and half in (1, 2)) else current_h
        if h == 1:
            start_d, end_d = date(year, 1, 1), date(year, 6, 30)
        else:
            start_d, end_d = date(year, 7, 1), date(year, 12, 31)
        label = f"Half Year {h} ({year})"
        sub_label = f"{start_d.strftime('%b %d')} - {end_d.strftime('%b %d, %Y')}"
        period_key = f"{year}-H{h}"

    elif period_type == "yearly":
        start_d = date(year, 1, 1)
        end_d = date(year, 12, 31)
        label = f"Full Year {year}"
        sub_label = f"Jan 01 - Dec 31, {year}"
        period_key = f"{year}-YEAR"

    else:
        raise HTTPException(status_code=400, detail=f"Unsupported period_type: {period_type}. Use 'monthly', 'quarterly', 'half_yearly', or 'yearly'.")

    total_days = (end_d - start_d).days + 1
    return {
        "period_type": period_type,
        "year": year,
        "month": month if period_type == "monthly" else None,
        "quarter": quarter if period_type == "quarterly" else None,
        "half": half if period_type == "half_yearly" else None,
        "start_date": start_d,
        "end_date": end_d,
        "start_date_str": start_d.isoformat(),
        "end_date_str": end_d.isoformat(),
        "total_calendar_days": total_days,
        "label": label,
        "sub_label": sub_label,
        "period_key": period_key,
    }


async def calculate_employee_performance(
    user_id: str,
    bounds: Dict[str, Any],
    department_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Computes Score Card and Day Factor Card for an employee in the specified period."""
    await ensure_leave_types_and_holidays_synced()

    today = now_ist().date()
    start_d: date = bounds["start_date"]
    end_d: date = bounds["end_date"]
    total_calendar_days: int = bounds["total_calendar_days"]

    # 1. Fetch User Data
    user = await users_col.find_one({"id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail=f"Employee '{user_id}' not found")

    department = user.get("department")
    joining_date_val = user.get("date_of_joining") or user.get("joining_date") or user.get("created_at")
    joining_date = None
    if joining_date_val:
        try:
            if isinstance(joining_date_val, datetime):
                joining_date = joining_date_val.date()
            elif isinstance(joining_date_val, str):
                joining_date = parse_date(joining_date_val[:10])
        except Exception:
            joining_date = None

    tenure_start = max(start_d, joining_date) if joining_date else start_d
    relieving_date_val = user.get("relieving_date") or user.get("resignation_date")
    relieving_date = None
    if relieving_date_val:
        try:
            if isinstance(relieving_date_val, str):
                relieving_date = parse_date(relieving_date_val[:10])
        except Exception:
            relieving_date = None

    tenure_end = min(end_d, relieving_date) if relieving_date else end_d

    # Calculate Days on Rolls in the period
    if tenure_start > end_d or (relieving_date and relieving_date < start_d):
        days_on_rolls = 0
    else:
        days_on_rolls = max(0, (tenure_end - tenure_start).days + 1)

    # 2. Fetch System & Attendance Settings (Working days & weekly off policy)
    settings = await get_settings()
    weekly_off = settings.get("weekly_off_days", [6])
    dept_policies = settings.get("department_saturday_policies") or settings.get("department_policies") or {}

    # Resolve active Saturday policy for employee's department
    dept_raw = str(department or "").strip().lower()
    saturday_policy_key = dept_policies.get(dept_raw)
    if not saturday_policy_key:
        aliases_map = {
            "hr": ["human resources", "human_resources", "hr & admin", "hr", "hr_head", "hr_executive"],
            "human resources": ["hr", "human_resources", "human resources"],
            "human_resources": ["hr", "human resources", "human_resources"],
            "it": ["it & systems", "it and systems", "it_systems", "it", "tech", "development"],
            "it & systems": ["it", "it_systems", "it and systems", "it & systems"],
            "it_systems": ["it", "it & systems", "it and systems"],
            "sales": ["sales", "sales & business", "sales_dept"],
            "accounts": ["accounts & finance", "accounts and finance", "accounts_finance", "accounts", "finance"],
            "accounts & finance": ["accounts", "accounts_finance", "accounts and finance", "finance"],
            "accounts_finance": ["accounts", "accounts & finance", "accounts and finance", "finance"],
            "operations": ["operations", "ops"],
            "marketing": ["marketing", "marketing & growth"],
            "compliance": ["compliance & legal", "compliance", "legal"],
            "compliance & legal": ["compliance", "legal", "compliance & legal"],
            "administration": ["admin", "administration", "general"],
            "admin": ["administration", "admin", "general"],
        }
        for cand in aliases_map.get(dept_raw, []):
            if cand in dept_policies:
                saturday_policy_key = dept_policies[cand]
                break
    if not saturday_policy_key:
        saturday_policy_key = "alternate_saturdays_off"

    if saturday_policy_key == "all_saturdays_off":
        saturday_policy_label = "All Saturdays Off (5-Day Work Week)"
    elif saturday_policy_key == "all_saturdays_working":
        saturday_policy_label = "All Saturdays Working (Mon-Sat)"
    else:
        saturday_policy_label = "Alternate Saturdays Off (2nd & 4th Off)"

    # 3. Query Attendance Logs in Period
    logs_by_date = {}
    async for log in attendance_logs_col.find({
        "user_id": user_id,
        "date": {"$gte": bounds["start_date_str"], "$lte": bounds["end_date_str"]}
    }, {"_id": 0}):
        logs_by_date[log["date"]] = log

    # 4. Query Approved Leaves in Period (strictly active approved leaves)
    leaves_by_date = {}
    async for lr in leave_requests_col.find({
        "user_id": user_id,
        "status": "approved",
        "from_date": {"$lte": bounds["end_date_str"]},
        "to_date": {"$gte": bounds["start_date_str"]}
    }, {"_id": 0}):
        counted_dates = lr.get("counted_dates")
        if counted_dates and isinstance(counted_dates, list) and len(counted_dates) > 0:
            for cd in counted_dates:
                if bounds["start_date_str"] <= cd <= bounds["end_date_str"]:
                    leaves_by_date[cd] = lr
        else:
            l_from = max(start_d, parse_date(lr["from_date"]))
            l_to = min(end_d, parse_date(lr["to_date"]))
            for ld in date_range(l_from, l_to):
                leaves_by_date[ld.isoformat()] = lr

    # 5. Query Statutory Holidays in Period (Configured in Holiday Manager)
    holidays = {}
    async for h in holidays_col.find({
        "date": {"$gte": bounds["start_date_str"], "$lte": bounds["end_date_str"]}
    }, {"_id": 0}):
        holidays[h["date"]] = h

    # 6. Query LWPs in Period
    lwp_dates = set()
    async for lwp in lwp_records_col.find({
        "user_id": user_id,
        "date": {"$gte": bounds["start_date_str"], "$lte": bounds["end_date_str"]}
    }, {"_id": 0}):
        lwp_dates.add(lwp["date"])

    # 7. Query Regularizations in Period
    regularizations_summary = {"total": 0, "approved": 0, "pending": 0, "rejected": 0}
    async for reg in attendance_regularizations_col.find({
        "user_id": user_id,
        "punch_date": {"$gte": bounds["start_date_str"], "$lte": bounds["end_date_str"]}
    }, {"_id": 0}):
        regularizations_summary["total"] += 1
        st = reg.get("status", "pending")
        if st in regularizations_summary:
            regularizations_summary[st] += 1

    # 8. Day-by-Day Evaluation
    all_dates = date_range(start_d, end_d)

    # Calculate Period-wide counts (Total in calendar quarter / month / year)
    statutory_holidays_in_period = 0
    weekly_offs_in_period = 0
    for d in all_dates:
        d_str = d.isoformat()
        if d_str in holidays:
            statutory_holidays_in_period += 1
        elif is_weekly_off(d, weekly_off, department, dept_policies):
            weekly_offs_in_period += 1

    present_days = 0
    half_days = 0
    weekly_offs_past = 0
    weekly_offs_future = 0
    statutory_holidays_past = 0
    statutory_holidays_future = 0

    approved_paid_leaves_past = 0
    approved_paid_leaves_future = 0
    maternity_leaves_past = 0
    maternity_leaves_future = 0
    medical_leaves_past = 0
    medical_leaves_future = 0
    posh_legal_leaves_past = 0
    posh_legal_leaves_future = 0

    unauthorized_absences_count = 0
    suspension_days_count = 0
    future_scheduled_working_days = 0
    elapsed_days_on_rolls = 0

    total_work_minutes = 0
    working_days_scheduled = 0
    on_time_punches = 0
    late_punches = 0
    monthly_late_counter: Dict[str, int] = {}
    late_penalties_incurred = 0

    day_audits = []

    for d in all_dates:
        d_str = d.isoformat()
        ym = d_str[:7]
        is_on_rolls_today = (tenure_start <= d <= tenure_end)
        is_future = (d > today)

        if not is_on_rolls_today:
            day_audits.append({
                "date": d_str,
                "status": "not_on_rolls",
                "label": "Not on Rolls (Prior to Joining / Post Relieving)",
                "is_eligible": False,
                "credit": 0.0,
            })
            continue

        if not is_future:
            elapsed_days_on_rolls += 1

        is_wo = is_weekly_off(d, weekly_off, department, dept_policies)
        is_h = d_str in holidays
        leave = leaves_by_date.get(d_str)
        log = logs_by_date.get(d_str)

        # Check Disciplinary Suspension
        if user.get("is_suspended") and user.get("suspension_date") and d >= parse_date(user.get("suspension_date")[:10]):
            suspension_days_count += 1
            day_audits.append({
                "date": d_str,
                "status": "suspended",
                "label": "Suspension",
                "is_eligible": False,
                "credit": 0.0,
                "reason": "Disciplinary Suspension",
            })
            continue

        # Case 1: Statutory / Public Holiday (1.0 credit - Legal Right)
        if is_h:
            h_name = holidays[d_str].get("name", "Public")
            if is_future:
                statutory_holidays_future += 1
                day_audits.append({
                    "date": d_str,
                    "status": "holiday",
                    "label": f"Statutory Holiday ({h_name}) — Scheduled",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                })
            else:
                statutory_holidays_past += 1
                day_audits.append({
                    "date": d_str,
                    "status": "holiday",
                    "label": f"Statutory Holiday ({h_name})",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                })
            continue

        # Case 2: Paid Weekly Off (1.0 credit - Weekly Rest Policy)
        if is_wo:
            if is_future:
                weekly_offs_future += 1
                day_audits.append({
                    "date": d_str,
                    "status": "weekly_off",
                    "label": "Weekly Off (Sunday/Saturday Policy) — Scheduled",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                })
            else:
                weekly_offs_past += 1
                day_audits.append({
                    "date": d_str,
                    "status": "weekly_off",
                    "label": "Weekly Off (Paid)",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                })
            continue

        # Case 3: Approved Leaves (Legal Rights & Paid Leaves - 1.0 credit)
        # Applies seamlessly to past approved leaves and future scheduled approved leaves
        if leave:
            l_key = str(leave.get("leave_type_key") or "").lower()
            l_name = leave.get("leave_type_name") or leave.get("leave_type_key") or "Leave"
            is_emerg = bool(leave.get("is_emergency"))
            fut_suffix = " — Scheduled" if is_future else ""
            has_pending_cancel = bool(leave.get("cancellation_requested"))
            has_pending_change = bool(leave.get("change_requested"))
            pending_tag = " (Cancellation Pending Approval)" if has_pending_cancel else (" (Date Change Pending Approval)" if has_pending_change else "")

            if l_key == "lwp":
                # Explicit approved Loss of Pay
                unauthorized_absences_count += 1
                day_audits.append({
                    "date": d_str,
                    "status": "lwp",
                    "label": f"Loss of Pay (LWP){fut_suffix}{pending_tag}",
                    "is_eligible": False,
                    "credit": 0.0,
                    "deducted": 1.0,
                })
            elif is_emerg:
                if is_future:
                    approved_paid_leaves_future += 1
                else:
                    approved_paid_leaves_past += 1
                day_audits.append({
                    "date": d_str,
                    "status": "approved_emergency_leave",
                    "label": f"🚨 Approved Emergency Leave ({l_name}){fut_suffix}{pending_tag}",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                    "is_emergency": True,
                })
            elif "maternity" in l_key:
                if is_future:
                    maternity_leaves_future += 1
                else:
                    maternity_leaves_past += 1
                day_audits.append({
                    "date": d_str,
                    "status": "maternity_leave",
                    "label": f"Maternity Leave (Maternity Benefit Act){fut_suffix}{pending_tag}",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                })
            elif "posh" in l_key or "legal" in l_key or "court" in l_key:
                if is_future:
                    posh_legal_leaves_future += 1
                else:
                    posh_legal_leaves_past += 1
                day_audits.append({
                    "date": d_str,
                    "status": "posh_legal_leave",
                    "label": f"Leave for POSH / Legal Proceedings{fut_suffix}{pending_tag}",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                })
            elif "sick" in l_key or "medical" in l_key:
                if is_future:
                    medical_leaves_future += 1
                else:
                    medical_leaves_past += 1
                day_audits.append({
                    "date": d_str,
                    "status": "medical_leave",
                    "label": f"Medical Leave (Certified){fut_suffix}{pending_tag}",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                })
            else:
                if is_future:
                    approved_paid_leaves_future += 1
                else:
                    approved_paid_leaves_past += 1
                day_audits.append({
                    "date": d_str,
                    "status": "approved_paid_leave",
                    "label": f"Approved Paid Leave ({l_name}){fut_suffix}{pending_tag}",
                    "is_eligible": True,
                    "credit": 1.0,
                    "legal_right": True,
                })
            # On approved leave, employee is excused from punching; working_days_scheduled is NOT incremented
            continue

        # Case 4: Future Scheduled Working Day (Not on leave, not holiday, not weekly off)
        if is_future:
            future_scheduled_working_days += 1
            working_days_scheduled += 1
            day_audits.append({
                "date": d_str,
                "status": "future",
                "label": "Scheduled Working Day (Future)",
                "is_eligible": True,
                "credit": 1.0,
            })
            continue

        # Case 5: Past/Today Working Day (Work expected)
        working_days_scheduled += 1

        # Check Attendance Log
        if log:
            mins = log.get("total_minutes") or 0
            total_work_minutes += mins
            is_late = bool(log.get("is_late"))

            if is_late:
                late_punches += 1
                monthly_late_counter[ym] = monthly_late_counter.get(ym, 0) + 1
                # 4th late mark in a month triggers 0.5 day cut per company policy
                if monthly_late_counter[ym] >= int(settings.get("late_marks_for_leave_deduction", 4)):
                    late_penalties_incurred += 1
            else:
                on_time_punches += 1

            is_short = (mins < 480 and mins > 0) or bool(log.get("short_hours")) or (log.get("status") == "half_day")

            if is_short or (monthly_late_counter.get(ym, 0) >= int(settings.get("late_marks_for_leave_deduction", 4)) and is_late):
                half_days += 1
                day_audits.append({
                    "date": d_str,
                    "status": "half_day",
                    "label": f"Half Day ({mins // 60}h {mins % 60}m)",
                    "is_eligible": True,
                    "credit": 0.5,
                    "shortfall": 0.5,
                    "late_by_min": log.get("late_by_minutes", 0),
                })
            else:
                present_days += 1
                day_audits.append({
                    "date": d_str,
                    "status": "present",
                    "label": f"Full Day Present ({mins // 60}h {mins % 60}m)",
                    "is_eligible": True,
                    "credit": 1.0,
                    "late_by_min": log.get("late_by_minutes", 0),
                })
            continue

        # Case 6: Past/Today with No Punch Log, No Leave, No Holiday, No Weekly Off -> Unauthorized Absence
        unauthorized_absences_count += 1
        day_audits.append({
            "date": d_str,
            "status": "unauthorized_absence",
            "label": "Unauthorized Absence (LWP)",
            "is_eligible": False,
            "credit": 0.0,
            "deducted": 1.0,
        })

    # Total Leaves, Weekly Offs and Statutory Holidays within employee's active tenure on rolls
    total_approved_paid_leaves = approved_paid_leaves_past + approved_paid_leaves_future
    total_maternity_leaves = maternity_leaves_past + maternity_leaves_future
    total_medical_leaves = medical_leaves_past + medical_leaves_future
    total_posh_legal_leaves = posh_legal_leaves_past + posh_legal_leaves_future

    total_statutory_holidays_tenure = statutory_holidays_past + statutory_holidays_future
    total_weekly_offs_tenure = weekly_offs_past + weekly_offs_future

    # 9. Compute Day Factor
    eligible_days_to_date = (
        present_days
        + (0.5 * half_days)
        + weekly_offs_past
        + statutory_holidays_past
        + approved_paid_leaves_past
        + maternity_leaves_past
        + medical_leaves_past
        + posh_legal_leaves_past
    )

    future_eligible_days = (
        future_scheduled_working_days
        + weekly_offs_future
        + statutory_holidays_future
        + approved_paid_leaves_future
        + maternity_leaves_future
        + medical_leaves_future
        + posh_legal_leaves_future
    )

    projected_eligible_days = eligible_days_to_date + future_eligible_days

    # Period completion ratio & day factor
    # Formula: eligible day factor is days on the rolls in quarter, excluding unauthorized absence and suspension, divided by total days in quarter.
    # Note: If employee was on rolls whole quarter, Days on rolls = total_days_in_period.
    # Eligible Days = Days on rolls - Unauthorized absence - Suspensions - (0.5 * half_days shortfall)
    if total_calendar_days > 0:
        day_factor_period = round(projected_eligible_days / total_calendar_days, 4)
    else:
        day_factor_period = 1.0

    if days_on_rolls > 0:
        day_factor_tenure = round(projected_eligible_days / days_on_rolls, 4)
    else:
        day_factor_tenure = 1.0

    if elapsed_days_on_rolls > 0:
        day_factor_elapsed = round(eligible_days_to_date / elapsed_days_on_rolls, 4)
    else:
        day_factor_elapsed = 1.0

    # Ensure Day Factor stays within [0.0, 1.0]
    day_factor_period = max(0.0, min(1.0, day_factor_period))
    day_factor_tenure = max(0.0, min(1.0, day_factor_tenure))
    day_factor_elapsed = max(0.0, min(1.0, day_factor_elapsed))

    pool_share_percent = round(day_factor_period * 100, 1)
    is_full_pool_share = (day_factor_period >= 0.95)

    # Day Factor Good / Better / Best Tiers
    if day_factor_period >= 0.95:
        df_tier = "best"
        df_tier_label = "Best"
        df_tier_badge = "⭐ Best (100% Full Pool Share)"
        df_tier_color = "emerald"
    elif day_factor_period >= 0.80:
        df_tier = "better"
        df_tier_label = "Better"
        df_tier_badge = "✨ Better (High Factor)"
        df_tier_color = "blue"
    elif day_factor_period >= 0.65:
        df_tier = "good"
        df_tier_label = "Good"
        df_tier_badge = "👌 Good (Standard Factor)"
        df_tier_color = "amber"
    else:
        df_tier = "needs_attention"
        df_tier_label = "Needs Attention"
        df_tier_badge = f"⚠️ Needs Attention ({round(day_factor_period * 100, 1)}%)"
        df_tier_color = "rose"

    if day_factor_tenure >= 0.95:
        tenure_tier = "best"
        tenure_tier_label = "Best"
    elif day_factor_tenure >= 0.80:
        tenure_tier = "better"
        tenure_tier_label = "Better"
    elif day_factor_tenure >= 0.65:
        tenure_tier = "good"
        tenure_tier_label = "Good"
    else:
        tenure_tier = "needs_attention"
        tenure_tier_label = "Needs Attention"

    # 10. Compute Score Card Metrics
    total_hours_worked = round(total_work_minutes / 60.0, 1)
    target_hours = round(working_days_scheduled * 8.0, 1)
    hours_completion_rate = round((total_hours_worked / max(1.0, target_hours)) * 100, 1)
    avg_daily_work_hours = round(total_hours_worked / max(1, present_days + half_days), 1) if (present_days + half_days) > 0 else 0.0

    total_punches = on_time_punches + late_punches
    punctuality_rate = round((on_time_punches / max(1, total_punches)) * 100, 1) if total_punches > 0 else 100.0

    # 11. Compute Official Annexure 2 Scorecard (Role KPIs 50 pts + Common KPIs 50 pts = 100 pts)
    annexure_2_scorecard = await resolve_employee_scorecard(
        user_id=user_id,
        user=user,
        bounds=bounds,
        day_factor_elapsed=day_factor_elapsed,
        punctuality_rate=punctuality_rate,
        late_penalties=late_penalties_incurred,
        department_override=department_override,
    )

    composite_score = annexure_2_scorecard["total_score"]
    grade = annexure_2_scorecard["grade"]
    grade_label = annexure_2_scorecard["grade_label"]
    grade_color = annexure_2_scorecard["grade_color"]

    # Tenure Notice if joined mid-period
    tenure_notice = None
    if joining_date and joining_date > start_d:
        tenure_notice = (
            f"Employee joined on {joining_date.isoformat()} ({days_on_rolls} days on rolls out of {total_calendar_days} calendar days in {bounds['label']}). "
            f"Tenure attendance reliability is {round(day_factor_tenure * 100, 1)}%, while overall quarter pool share is pro-rated to {round(day_factor_period * 100, 1)}%."
        )

    return {
        "period": bounds,
        "employee": {
            "id": user.get("id"),
            "name": user.get("name"),
            "email": user.get("email"),
            "employee_id": user.get("employee_id") or "LEAMSS-EMP",
            "department": annexure_2_scorecard["department_name"],
            "department_key": annexure_2_scorecard["department_key"],
            "designation": user.get("designation") or user.get("rbac_role") or "Team Member",
            "avatar_url": user.get("avatar_url"),
            "date_of_joining": joining_date.isoformat() if joining_date else None,
            "days_on_rolls": days_on_rolls,
            "elapsed_days_on_rolls": elapsed_days_on_rolls,
            "tenure_notice": tenure_notice,
            "saturday_policy_key": saturday_policy_key,
            "saturday_policy_label": saturday_policy_label,
        },
        # ── CARD 1: SCORE CARD (ANNEXURE 2: 50 PTS ROLE + 50 PTS COMMON = 100 PTS) ──
        "score_card": {
            "overall_score": composite_score,
            "grade": grade,
            "grade_label": grade_label,
            "grade_color": grade_color,
            "multiplier": annexure_2_scorecard["multiplier"],
            "day_factor_elapsed": annexure_2_scorecard.get("day_factor_elapsed"),
            "day_factor_adjusted_score": annexure_2_scorecard.get("day_factor_adjusted_score"),
            "is_department_head": annexure_2_scorecard.get("is_department_head", False),
            "framework": annexure_2_scorecard["framework"],
            "department_key": annexure_2_scorecard["department_key"],
            "department_name": annexure_2_scorecard["department_name"],
            "department_options": annexure_2_scorecard["department_options"],
            "role_kpis": annexure_2_scorecard["role_kpis"],
            "role_kpis_points": annexure_2_scorecard["role_kpis_points"],
            "role_kpis_max": 50.0,
            "common_kpis": annexure_2_scorecard["common_kpis"],
            "common_kpis_points": annexure_2_scorecard["common_kpis_points"],
            "common_kpis_max": 50.0,
            "weights": annexure_2_scorecard["weights_summary"],
            # Attendance & work hours drill-down metrics
            "attendance_metrics": {
                "total_hours_worked": total_hours_worked,
                "target_hours": target_hours,
                "hours_completion_rate": hours_completion_rate,
                "avg_daily_work_hours": avg_daily_work_hours,
                "total_punches": total_punches,
                "on_time_punches": on_time_punches,
                "late_punches": late_punches,
                "punctuality_rate": punctuality_rate,
                "grace_marks_available": 3,
                "grace_marks_used": sum(min(3, count) for count in monthly_late_counter.values()),
                "late_penalties_incurred": late_penalties_incurred,
                "working_days_scheduled": working_days_scheduled,
                "regularizations": regularizations_summary,
            },
            # Backward-compatibility fields
            "total_hours_worked": total_hours_worked,
            "target_hours": target_hours,
            "hours_completion_rate": hours_completion_rate,
            "avg_daily_work_hours": avg_daily_work_hours,
            "total_punches": total_punches,
            "on_time_punches": on_time_punches,
            "late_punches": late_punches,
            "punctuality_rate": punctuality_rate,
            "grace_marks_available": 3,
            "grace_marks_used": sum(min(3, count) for count in monthly_late_counter.values()),
            "late_penalties_incurred": late_penalties_incurred,
            "working_days_scheduled": working_days_scheduled,
            "regularizations": regularizations_summary,
        },
        # ── CARD 2: DAY FACTOR CARD ──
        "day_factor_card": {
            "day_factor": day_factor_period,
            "day_factor_percent": f"{round(day_factor_period * 100, 1)}%",
            "tier": df_tier,
            "tier_label": df_tier_label,
            "tier_badge": df_tier_badge,
            "tier_color": df_tier_color,
            "tenure_tier": tenure_tier,
            "tenure_tier_label": tenure_tier_label,
            "day_factor_tenure": day_factor_tenure,
            "day_factor_tenure_percent": f"{round(day_factor_tenure * 100, 1)}%",
            "day_factor_elapsed": day_factor_elapsed,
            "day_factor_elapsed_percent": f"{round(day_factor_elapsed * 100, 1)}%",
            "formula_definition": "Eligible Day Factor = (Days on the rolls in period - Unauthorized Absence - Suspension - 0.5 × Half Days) / Total Days in period",
            "total_calendar_days": total_calendar_days,
            "days_on_rolls": days_on_rolls,
            "eligible_days_to_date": eligible_days_to_date,
            "projected_eligible_days": projected_eligible_days,
            "future_scheduled_days": future_eligible_days,
            "pool_share_percent": pool_share_percent,
            "is_full_pool_share": is_full_pool_share,
            "pool_share_status": "Eligible for 100% Pool Share" if is_full_pool_share else f"Pro-Rated Pool Share: {pool_share_percent}%",
            "legal_rights_guarantee": "Approved paid leaves, annual leaves, statutory holidays, maternity leaves, medical leave supported by certificate, and leaves for POSH / legal proceedings count as eligible days. Nobody loses pool share for using a legal right.",
            "tenure_notice": tenure_notice,
            "components": {
                "present_days": present_days,
                "half_days": half_days,
                "half_days_credit": 0.5 * half_days,
                "half_days_shortfall": 0.5 * half_days,
                "statutory_holidays": total_statutory_holidays_tenure,
                "statutory_holidays_past": statutory_holidays_past,
                "statutory_holidays_future": statutory_holidays_future,
                "statutory_holidays_in_period": statutory_holidays_in_period,
                "weekly_offs": total_weekly_offs_tenure,
                "weekly_offs_past": weekly_offs_past,
                "weekly_offs_future": weekly_offs_future,
                "weekly_offs_in_period": weekly_offs_in_period,
                "saturday_policy_key": saturday_policy_key,
                "saturday_policy_label": saturday_policy_label,
                "approved_paid_leaves": total_approved_paid_leaves,
                "approved_paid_leaves_past": approved_paid_leaves_past,
                "approved_paid_leaves_future": approved_paid_leaves_future,
                "maternity_leaves": total_maternity_leaves,
                "medical_leaves": total_medical_leaves,
                "posh_legal_leaves": total_posh_legal_leaves,
                "unauthorized_absences": unauthorized_absences_count,
                "suspension_days": suspension_days_count,
            },
            "legal_rights_breakdown": [
                {
                    "title": "Maternity Leave",
                    "count": total_maternity_leaves,
                    "unit": "days",
                    "credit": total_maternity_leaves,
                    "statutory_law": "Maternity Benefit Act",
                    "pool_loss": "0% Loss (Full Credit)",
                },
                {
                    "title": "POSH & Legal Proceedings",
                    "count": total_posh_legal_leaves,
                    "unit": "days",
                    "credit": total_posh_legal_leaves,
                    "statutory_law": "POSH Act / Judicial Summons",
                    "pool_loss": "0% Loss (Full Credit)",
                },
                {
                    "title": "Medical Leave (Certified)",
                    "count": total_medical_leaves,
                    "unit": "days",
                    "credit": total_medical_leaves,
                    "statutory_law": "Supported by Medical Certificate",
                    "pool_loss": "0% Loss (Full Credit)",
                },
                {
                    "title": "Statutory & National Holidays",
                    "count": total_statutory_holidays_tenure,
                    "unit": f"days ({statutory_holidays_in_period} in {bounds['label']})",
                    "credit": total_statutory_holidays_tenure,
                    "statutory_law": "National & Festival Holidays Act (Admin Configured)",
                    "pool_loss": "0% Loss (Full Credit)",
                },
                {
                    "title": "Approved Annual / Paid Leaves",
                    "count": total_approved_paid_leaves,
                    "unit": "days",
                    "credit": total_approved_paid_leaves,
                    "statutory_law": "Company Leave Policy (CL/EL/Comp-off)",
                    "pool_loss": "0% Loss (Full Credit)",
                },
                {
                    "title": f"Paid Weekly Offs ({saturday_policy_label})",
                    "count": total_weekly_offs_tenure,
                    "unit": f"days ({weekly_offs_in_period} in {bounds['label']})",
                    "credit": total_weekly_offs_tenure,
                    "statutory_law": f"Weekly Rest Policy (Sundays + {saturday_policy_label})",
                    "pool_loss": "0% Loss (Full Credit)",
                },
            ],
            "deductions_breakdown": [
                {
                    "title": "Unauthorized Absences (LWP)",
                    "count": unauthorized_absences_count,
                    "unit": "days",
                    "impact": f"-{unauthorized_absences_count} days deducted",
                    "reason": "Absence without approved regularization or prior notice",
                },
                {
                    "title": "Half Day Shortfalls",
                    "count": half_days,
                    "unit": "days",
                    "impact": f"-{0.5 * half_days} days deducted (0.5 cut per half day)",
                    "reason": "Work hours < 8h or 4th+ late mark penalty",
                },
                {
                    "title": "Suspensions",
                    "count": suspension_days_count,
                    "unit": "days",
                    "impact": f"-{suspension_days_count} days deducted",
                    "reason": "Active disciplinary suspension",
                },
            ],
        },
        "audits": day_audits,
    }


# ──────────────────────────────────────────────────────────────
# Endpoints
# ──────────────────────────────────────────────────────────────

class ScorecardOverridePayload(BaseModel):
    user_id: str
    period: str  # e.g., "2026-Q4" or "Quarter 4 (2026)"
    role_kpis: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    common_kpis: Optional[Dict[str, float]] = None
    notes: Optional[str] = None


def _manager_ref_values(manager_user: dict) -> List[str]:
    refs = []
    for k in ("id", "employee_id", "email"):
        val = str(manager_user.get(k) or "").strip()
        if val:
            refs.append(val)
            refs.append(val.lower())
    return list(dict.fromkeys(refs))


def _is_reporting_manager_of(manager_user: dict, target_doc: Optional[dict]) -> bool:
    if not target_doc:
        return False
    refs = {r.lower() for r in _manager_ref_values(manager_user)}
    for field in ("reporting_manager_id", "reports_to"):
        val = str(target_doc.get(field) or "").strip().lower()
        if val and val in refs:
            return True
    return False


@router.get("/overview")
async def get_performance_overview(
    period: str = Query("quarterly", description="monthly | quarterly | half_yearly | yearly"),
    year: int = Query(default=2026),
    month: Optional[int] = Query(None, ge=1, le=12),
    quarter: Optional[int] = Query(None, ge=1, le=4),
    half: Optional[int] = Query(None, ge=1, le=2),
    user_id: Optional[str] = Query(None),
    department: Optional[str] = Query(None, description="Optional department template override key (sales, case_management, operations, marketing, it, accounts, hr, trainers, front_office)"),
    current_user: dict = Depends(get_current_user),
):
    """Retrieve Score Card and Day Factor Card for the requested timeframe and user."""
    caller_role = str(current_user.get("role") or "").lower()
    caller_rbac = str(current_user.get("rbac_role") or "").lower()
    caller_perms = current_user.get("permissions") or []
    is_hr_or_admin = (
        caller_role in ("admin", "superadmin", "admin_owner", "hr_head")
        or caller_rbac in ("admin", "superadmin", "admin_owner", "hr_head")
        or "*" in caller_perms
        or "system.view.all" in caller_perms
        or "attendance.view.all" in caller_perms
        or "compensation.manage" in caller_perms
    )

    target_user_id = user_id or current_user["id"]

    # Access control: Regular users see self; Reporting Managers see self + their own direct reports only
    if target_user_id != current_user["id"] and not is_hr_or_admin:
        target_doc = await users_col.find_one(
            {"id": target_user_id},
            {"_id": 0, "reporting_manager_id": 1, "reports_to": 1},
        )
        if not _is_reporting_manager_of(current_user, target_doc):
            raise HTTPException(
                status_code=403,
                detail="Access denied: You may only view your own performance metrics or those of your reporting team members."
            )

    bounds = _get_period_bounds(period, year, month, quarter, half)
    effective_dept_override = department if is_hr_or_admin else None
    return await calculate_employee_performance(target_user_id, bounds, department_override=effective_dept_override)


@router.get("/scorecard/templates")
async def get_scorecard_templates(current_user: dict = Depends(get_current_user)):
    """Returns official Annexure 2 Quarterly Scorecard templates for all 9 departments and Common KPIs."""
    return {
        "status": "success",
        "framework": "Annexure 2: Quarterly Scorecard Templates",
        "departments": ANNEXURE_2_DEPARTMENT_TEMPLATES,
        "common_kpis": COMMON_KPIS_CONFIG,
        "total_framework_points": 100.0,
        "role_points_pool": 50.0,
        "common_points_pool": 50.0,
    }


@router.post("/scorecard/override")
async def override_scorecard_metrics(
    payload: ScorecardOverridePayload,
    current_user: dict = Depends(get_current_user),
):
    """Allows Admin, HR Head, HR Executive, or Reporting Manager to record supervisor KPI actuals/targets for an employee."""
    caller_role = str(current_user.get("role") or "").lower()
    caller_perms = current_user.get("permissions") or []
    is_hr_or_admin = (
        caller_role in ("admin", "superadmin", "hr_head", "hr_executive", "hr", "manager")
        or "system.view.all" in caller_perms
        or "attendance.view.all" in caller_perms
        or payload.user_id == current_user.get("id")
    )

    if not is_hr_or_admin:
        target_doc = await users_col.find_one({"id": payload.user_id}, {"reporting_manager_id": 1})
        if not target_doc or target_doc.get("reporting_manager_id") != current_user["id"]:
            raise HTTPException(
                status_code=403,
                detail="Access denied: You are not authorized to override scorecard metrics for this employee."
            )

    now = datetime.now(timezone.utc)

    # If both role_kpis and common_kpis are empty, reset and delete override
    if not payload.role_kpis and not payload.common_kpis:
        await scorecard_overrides_col.delete_one({"user_id": payload.user_id, "period": payload.period})
        from routers.growth_pool import auto_recalculate_open_pools
        await auto_recalculate_open_pools(
            current_user=current_user,
            reason=f"Scorecard overrides reset for {payload.user_id}",
        )
        return {
            "status": "success",
            "message": f"Scorecard overrides reset to default template for user {payload.user_id} ({payload.period})",
            "override": None,
        }

    existing_ovr = await scorecard_overrides_col.find_one(
        {"user_id": payload.user_id, "period": payload.period},
        {"_id": 0},
    ) or {}
    merged_role_kpis = payload.role_kpis if payload.role_kpis else existing_ovr.get("role_kpis", {})
    merged_common_kpis = payload.common_kpis if payload.common_kpis is not None else existing_ovr.get("common_kpis", {})

    doc = {
        "user_id": payload.user_id,
        "period": payload.period,
        "role_kpis": merged_role_kpis,
        "common_kpis": merged_common_kpis,
        "notes": payload.notes,
        "updated_by": current_user.get("name") or current_user.get("email"),
        "updated_by_id": current_user.get("id"),
        "updated_at": now,
    }

    await scorecard_overrides_col.update_one(
        {"user_id": payload.user_id, "period": payload.period},
        {"$set": doc},
        upsert=True,
    )
    from routers.growth_pool import auto_recalculate_open_pools
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Scorecard KPIs updated for {payload.user_id}",
    )

    return {
        "status": "success",
        "message": f"Scorecard overrides updated for user {payload.user_id} ({payload.period})",
        "override": {
            "user_id": payload.user_id,
            "period": payload.period,
            "role_kpis": merged_role_kpis,
            "common_kpis": merged_common_kpis,
            "notes": payload.notes,
        },
    }


@router.get("/employees")
async def get_available_employees(current_user: dict = Depends(get_current_user)):
    """Returns the list of employees the caller has permission to view performance for."""
    caller_role = str(current_user.get("role") or "").lower()
    caller_rbac = str(current_user.get("rbac_role") or "").lower()
    caller_perms = current_user.get("permissions") or []
    is_hr_or_admin = (
        caller_role in ("admin", "superadmin", "admin_owner", "hr_head")
        or caller_rbac in ("admin", "superadmin", "admin_owner", "hr_head")
        or "*" in caller_perms
        or "system.view.all" in caller_perms
        or "attendance.view.all" in caller_perms
        or "compensation.manage" in caller_perms
    )

    if is_hr_or_admin:
        query = {"status": "active", "user_type": "internal"}
    else:
        # Reporting Manager can view self + direct subordinates only (via reporting_manager_id or reports_to)
        refs = _manager_ref_values(current_user)
        query = {
            "status": "active",
            "$or": [
                {"id": current_user["id"]},
                {"reporting_manager_id": {"$in": refs}},
                {"reports_to": {"$in": refs}},
            ]
        }

    employees = []
    async for u in users_col.find(query, {
        "_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1,
        "department": 1, "designation": 1, "avatar_url": 1, "role": 1, "rbac_role": 1,
    }).sort("name", 1):
        employees.append(u)

    return {
        "employees": employees,
        "is_admin_or_hr": is_hr_or_admin,
        "count": len(employees),
    }


# ──────────────────────────────────────────────────────────────
# Department & Designation Scorecard Review & Approval Engine
# ──────────────────────────────────────────────────────────────

class ApproveScorecardPayload(BaseModel):
    user_id: str
    period: str
    action: str = Field(default="approve", description="'approve' | 'reject'")
    notes: Optional[str] = None


class BulkApproveDepartmentPayload(BaseModel):
    department: str
    period: str
    action: str = Field(default="approve", description="'approve' | 'reject'")
    notes: Optional[str] = None
    user_ids: Optional[List[str]] = None


@router.get("/department-roster")
async def get_department_scorecard_roster(
    period: str = Query("quarterly", description="monthly | quarterly | half_yearly | yearly"),
    year: int = Query(default=2026),
    quarter: Optional[int] = Query(None, ge=1, le=4),
    month: Optional[int] = Query(None, ge=1, le=12),
    half: Optional[int] = Query(None, ge=1, le=2),
    department: Optional[str] = Query(None),
    designation: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """
    Department-Wise and Designation-Wise Review & Approval Console for Admin and HR Head:
    - Gathers all employees across the 9 official departments.
    - Evaluates Annexure 2 Role KPIs (50 Pts), Common KPIs (50 Pts), and Day Factor.
    - Fetches approval status, notes, and approval history.
    - Returns structured rollups per department and complete designation-level roster.
    """
    caller_role = str(current_user.get("role") or "").lower()
    caller_rbac = str(current_user.get("rbac_role") or "").lower()
    caller_perms = current_user.get("permissions") or []
    is_hr_or_admin = (
        caller_role in ("admin", "superadmin", "admin_owner", "hr_head")
        or caller_rbac in ("admin", "superadmin", "admin_owner", "hr_head")
        or "system.view.all" in caller_perms
        or "attendance.view.all" in caller_perms
    )

    if not is_hr_or_admin:
        raise HTTPException(
            status_code=403,
            detail="Access denied: Only Admin and HR Head can access the Department Review & Approval Console."
        )

    # Default to Q4 if period is quarterly and quarter not passed
    effective_quarter = quarter or (4 if period == "quarterly" else None)
    bounds = _get_period_bounds(period, year, month, effective_quarter, half)
    period_key = bounds["period_key"]

    # 1. Load active internal employees
    user_query = {"status": "active", "user_type": "internal"}
    employees = []
    async for u in users_col.find(user_query, {
        "_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1,
        "department": 1, "designation": 1, "avatar_url": 1, "role": 1, "rbac_role": 1,
        "level_grade": 1, "grade": 1,
    }).sort("name", 1):
        employees.append(u)

    # 2. Fetch existing approvals for this period
    approvals_map = {}
    async for app in scorecard_approvals_col.find({"period_key": period_key}, {"_id": 0}):
        approvals_map[app["user_id"]] = app

    # 2.5 Load active level factor rules & role -> growth_pool_level mapping
    policy_doc = await growth_pool_policy_col.find_one({"is_active": True}, {"_id": 0, "level_factors": 1}) or {}
    active_level_factors = policy_doc.get("level_factors")
    role_level_map = {}
    async for r_doc in db["roles"].find({"is_active": True}, {"_id": 0, "key": 1, "growth_pool_level": 1}):
        if r_doc.get("key") and r_doc.get("growth_pool_level"):
            role_level_map[r_doc["key"]] = r_doc["growth_pool_level"]

    # 3. Calculate scorecards for each employee
    evaluated_records = []
    for emp in employees:
        u_id = emp["id"]
        try:
            perf = await calculate_employee_performance(u_id, bounds)
            score_card = perf.get("score_card", {})
            df_card = perf.get("day_factor_card", {})
            role_kpis = score_card.get("role_kpis", [])
            common_kpis = score_card.get("common_kpis", [])
            role_score = float(score_card.get("role_kpis_score", 45.0))
            common_score = float(score_card.get("common_kpis_score", 45.0))
            total_score = float(score_card.get("overall_score", 90.0))
            grade = score_card.get("performance_grade", "A+")
            multiplier = float(score_card.get("pool_multiplier", 1.30))
            day_factor = float(df_card.get("day_factor", 1.0))
        except Exception:
            role_score = 45.0
            common_score = 45.0
            total_score = 90.0
            grade = "A+"
            multiplier = 1.30
            day_factor = 1.0
            role_kpis = []
            common_kpis = []

        dept_raw = emp.get("department") or ""
        dept_key = normalize_department(dept_raw, emp.get("rbac_role"), emp.get("designation"))
        designation_title = emp.get("designation") or emp.get("rbac_role") or "Specialist"

        level_code = resolve_employee_level(
            designation=emp.get("designation"),
            rbac_role=emp.get("rbac_role"),
            role=emp.get("role"),
            explicit_grade=emp.get("level_grade") or emp.get("grade") or role_level_map.get(emp.get("rbac_role")),
            level_factors_table=active_level_factors,
        )
        approval = approvals_map.get(u_id, {})
        is_approved = approval.get("status") == "approved"

        evaluated_records.append({
            "user_id": u_id,
            "employee_id": emp.get("employee_id") or u_id,
            "name": emp.get("name", "Employee"),
            "email": emp.get("email"),
            "avatar_url": emp.get("avatar_url"),
            "department": dept_raw or dept_key.replace("_", " ").title(),
            "department_key": dept_key,
            "designation": designation_title,
            "level_code": level_code,
            "role_kpis_score": role_score,
            "role_kpis": role_kpis,
            "common_kpis_score": common_score,
            "common_kpis": common_kpis,
            "total_score": total_score,
            "performance_grade": grade,
            "pool_multiplier": multiplier,
            "eligible_day_factor": day_factor,
            "is_approved": is_approved,
            "approval_status": "approved" if is_approved else "pending",
            "approved_by": approval.get("approved_by"),
            "approved_at": approval.get("approved_at"),
            "approval_notes": approval.get("notes"),
        })

    # 4. Group by Department
    department_groups = {}
    for d_key, d_template in ANNEXURE_2_DEPARTMENT_TEMPLATES.items():
        department_groups[d_key] = {
            "department_key": d_key,
            "department_name": d_template.get("name", d_key.title()),
            "total_employees": 0,
            "approved_count": 0,
            "pending_count": 0,
            "average_role_score": 0.0,
            "average_common_score": 0.0,
            "average_total_score": 0.0,
            "average_day_factor": 0.0,
            "approval_status": "pending",
            "employees": [],
            "designations": set(),
        }

    for rec in evaluated_records:
        d_key = rec["department_key"]
        if d_key not in department_groups:
            department_groups[d_key] = {
                "department_key": d_key,
                "department_name": d_key.replace("_", " ").title(),
                "total_employees": 0,
                "approved_count": 0,
                "pending_count": 0,
                "average_role_score": 0.0,
                "average_common_score": 0.0,
                "average_total_score": 0.0,
                "average_day_factor": 0.0,
                "approval_status": "pending",
                "employees": [],
                "designations": set(),
            }

        dg = department_groups[d_key]
        dg["employees"].append(rec)
        dg["total_employees"] += 1
        dg["designations"].add(rec["designation"])
        if rec["is_approved"]:
            dg["approved_count"] += 1
        else:
            dg["pending_count"] += 1

    # Compute averages and status for each department
    departments_list = []
    total_approved = 0
    total_pending = 0
    sum_total_score = 0.0
    sum_day_factor = 0.0

    for d_key, dg in department_groups.items():
        count = dg["total_employees"]
        if count > 0:
            avg_role = round(sum(e["role_kpis_score"] for e in dg["employees"]) / count, 1)
            avg_common = round(sum(e["common_kpis_score"] for e in dg["employees"]) / count, 1)
            avg_total = round(sum(e["total_score"] for e in dg["employees"]) / count, 1)
            avg_df = round(sum(e["eligible_day_factor"] for e in dg["employees"]) / count, 4)
            dg["average_role_score"] = avg_role
            dg["average_common_score"] = avg_common
            dg["average_total_score"] = avg_total
            dg["average_day_factor"] = avg_df
            dg["approval_status"] = "approved" if dg["approved_count"] == count else ("partial" if dg["approved_count"] > 0 else "pending")
        else:
            dg["average_role_score"] = 0.0
            dg["average_common_score"] = 0.0
            dg["average_total_score"] = 0.0
            dg["average_day_factor"] = 0.0
            dg["approval_status"] = "empty"

        total_approved += dg["approved_count"]
        total_pending += dg["pending_count"]
        sum_total_score += sum(e["total_score"] for e in dg["employees"])
        sum_day_factor += sum(e["eligible_day_factor"] for e in dg["employees"])

        dg["designations"] = sorted(list(dg["designations"]))
        departments_list.append(dg)

    total_evaluated = len(evaluated_records)
    company_avg_score = round(sum_total_score / total_evaluated, 1) if total_evaluated > 0 else 0.0
    company_avg_df = round(sum_day_factor / total_evaluated, 4) if total_evaluated > 0 else 0.0

    return {
        "status": "success",
        "period": period,
        "period_key": period_key,
        "period_label": bounds.get("label"),
        "year": year,
        "quarter": effective_quarter,
        "summary": {
            "total_employees": total_evaluated,
            "company_avg_score": company_avg_score,
            "company_avg_day_factor": company_avg_df,
            "total_approved": total_approved,
            "total_pending": total_pending,
            "approval_percentage": round((total_approved / total_evaluated * 100), 1) if total_evaluated > 0 else 0.0,
        },
        "departments": departments_list,
        "all_records": evaluated_records,
    }


@router.post("/scorecard/approve")
async def approve_single_scorecard(
    payload: ApproveScorecardPayload,
    current_user: dict = Depends(get_current_user),
):
    """Admin or HR Head approves or rejects an employee's quarterly scorecard."""
    caller_role = str(current_user.get("role") or "").lower()
    caller_rbac = str(current_user.get("rbac_role") or "").lower()
    caller_perms = current_user.get("permissions") or []
    is_hr_or_admin = (
        caller_role in ("admin", "superadmin", "admin_owner", "hr_head")
        or caller_rbac in ("admin", "superadmin", "admin_owner", "hr_head")
        or "system.view.all" in caller_perms
        or "attendance.view.all" in caller_perms
    )

    if not is_hr_or_admin:
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head can approve employee scorecards.")

    now = datetime.now(timezone.utc)
    status_val = "approved" if payload.action.lower() == "approve" else "rejected"

    doc = {
        "user_id": payload.user_id,
        "period_key": payload.period,
        "status": status_val,
        "notes": payload.notes,
        "approved_by": current_user.get("name") or current_user.get("email"),
        "approved_by_id": current_user.get("id"),
        "approved_by_role": current_user.get("role") or current_user.get("rbac_role"),
        "approved_at": now.isoformat(),
        "updated_at": now,
    }

    await scorecard_approvals_col.update_one(
        {"user_id": payload.user_id, "period_key": payload.period},
        {"$set": doc},
        upsert=True,
    )
    from routers.growth_pool import auto_recalculate_open_pools
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Scorecard {status_val} for {payload.user_id}",
    )

    return {
        "status": "success",
        "message": f"Scorecard {status_val} successfully for employee.",
        "record": doc,
    }


@router.post("/department/approve")
async def bulk_approve_department_scorecards(
    payload: BulkApproveDepartmentPayload,
    current_user: dict = Depends(get_current_user),
):
    """Admin or HR Head bulk approves all scorecards for an entire department."""
    caller_role = str(current_user.get("role") or "").lower()
    caller_rbac = str(current_user.get("rbac_role") or "").lower()
    caller_perms = current_user.get("permissions") or []
    is_hr_or_admin = (
        caller_role in ("admin", "superadmin", "admin_owner", "hr_head")
        or caller_rbac in ("admin", "superadmin", "admin_owner", "hr_head")
        or "system.view.all" in caller_perms
        or "attendance.view.all" in caller_perms
    )

    if not is_hr_or_admin:
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head can approve department scorecards.")

    now = datetime.now(timezone.utc)
    target_user_ids = payload.user_ids or []

    # If user_ids not explicitly provided, find all users belonging to this department
    if not target_user_ids:
        dept_norm = normalize_department(payload.department)
        async for u in users_col.find({"status": "active", "user_type": "internal"}, {"id": 1, "department": 1, "rbac_role": 1, "designation": 1}):
            u_dept = normalize_department(u.get("department"), u.get("rbac_role"), u.get("designation"))
            if u_dept == dept_norm or payload.department.lower() == "all":
                target_user_ids.append(u["id"])

    if not target_user_ids:
        raise HTTPException(status_code=400, detail=f"No active employees found in department '{payload.department}'.")

    status_val = "approved" if payload.action.lower() == "approve" else "rejected"
    approver_name = current_user.get("name") or current_user.get("email")

    count = 0
    for uid in target_user_ids:
        await scorecard_approvals_col.update_one(
            {"user_id": uid, "period_key": payload.period},
            {"$set": {
                "user_id": uid,
                "period_key": payload.period,
                "status": status_val,
                "notes": payload.notes or f"Bulk {status_val} by {approver_name}",
                "approved_by": approver_name,
                "approved_by_id": current_user.get("id"),
                "approved_by_role": current_user.get("role") or current_user.get("rbac_role"),
                "approved_at": now.isoformat(),
                "updated_at": now,
            }},
            upsert=True,
        )
        count += 1

    from routers.growth_pool import auto_recalculate_open_pools
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Department '{payload.department}' scorecards {status_val}",
    )

    return {
        "status": "success",
        "message": f"Successfully {status_val} {count} scorecards for department '{payload.department}'.",
        "approved_count": count,
    }
