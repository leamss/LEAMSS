"""Attendance & Leave Business Logic Helpers.

All company policies are implemented here as pure functions
so they can be reused across routers and tested in isolation.

Policies:
- Late detection (10:10 AM cutoff)
- Late marks tracking (3 = -1 CL)
- Work hours compensation
- Sandwich leave detection (Fri+Mon, Sat+Mon, Fri+Sat+Mon)
- Monthly CL cap
- Max consecutive days (7)
- Long leave once-per-year (>5 days)
- LWP auto-marking
"""
import uuid
import math
from datetime import datetime, timezone, timedelta, date, time
from typing import Optional, List, Tuple, Union
from core.database import (
    attendance_settings_col, attendance_logs_col, leave_types_col,
    leave_balances_col, leave_requests_col, holidays_col,
    late_marks_tracker_col, leave_balance_history_col, lwp_records_col,
    users_col, notifications_col,
    overtime_requests_col, wfh_requests_col, wfh_acknowledgements_col,
    flexi_time_requests_col, unauthorised_absence_alerts_col,
    salary_structures_col, attendance_regularizations_col,
)

IST_TIMEZONE = timezone(timedelta(hours=5, minutes=30))
INDIA_TZ_OFFSET_HOURS = 5.5  # IST

# ────────────────────────────────────────────────────────
# Office Geofence & Location Constants (LEAMSS Thane HQ)
# ────────────────────────────────────────────────────────
DEFAULT_OFFICE_SETTINGS = {
    "office_name": "Ladhani Education & Migration Services (Thane HQ)",
    "office_address": "Office No. 10, Laxmi Chambers, Shivaji Path Cross Rd, Opposite D-Mart Ready, Londhe Compound, Naupada, Maidan, Thane West, Maharashtra - 400602",
    "office_latitude": 19.189210,
    "office_longitude": 72.975428,
    "office_radius_meters": 250,
    "office_allowed_ips": ["202.177.238.110"],
    "office_maps_url": "https://www.google.com/maps?q=19.189210,72.975428",
}

DEFAULT_AUTO_PUNCH_OUT_TIME = "23:00"  # 11:00 PM IST

_PRIVATE_IP_PREFIXES = ("127.", "10.", "192.168.", "::1", "localhost", "172.16.", "172.17.", "172.18.", "172.19.", "172.2", "172.30.", "172.31.")


def _is_public_ip(ip: Optional[str]) -> bool:
    if not ip:
        return False
    s = str(ip).strip()
    if not s or s == "—":
        return False
    return not any(s.startswith(p) for p in _PRIVATE_IP_PREFIXES)


async def get_effective_office_ips(settings: Optional[dict] = None, reference_date: Optional[str] = None) -> List[str]:
    """Return configured office Wi-Fi public IPs plus any public IP verified on reference_date by >=2 accurate GPS office punches."""
    ips = set()
    for ip in DEFAULT_OFFICE_SETTINGS.get("office_allowed_ips", []):
        if _is_public_ip(ip):
            ips.add(str(ip).strip())
    if settings:
        for ip in (settings.get("office_allowed_ips") or []):
            if _is_public_ip(ip):
                ips.add(str(ip).strip())

    # Future-proof dynamic detection: if >=2 distinct employees punched in from the same public IP
    # with high-precision GPS (<=250m from office, <=150m accuracy), recognize that IP as active office Wi-Fi.
    try:
        ref_d = reference_date or today_ist_str()
        ip_users: dict = {}
        async for lg in attendance_logs_col.find(
            {
                "date": ref_d,
                "punch_in_ip": {"$ne": None},
                "punch_in_distance_meters": {"$lte": 250},
                "punch_in_accuracy": {"$lte": 150},
            },
            {"_id": 0, "user_id": 1, "punch_in_ip": 1},
        ):
            ip_val = str(lg.get("punch_in_ip") or "").strip()
            if _is_public_ip(ip_val):
                ip_users.setdefault(ip_val, set()).add(lg.get("user_id"))
        for ip_val, uids in ip_users.items():
            if len(uids) >= 2:
                ips.add(ip_val)
    except Exception:
        pass

    return sorted(ips)


def calculate_distance_meters(lat1, lon1, lat2, lon2) -> Optional[float]:
    """Calculate distance between two GPS coordinates in meters using Haversine formula."""
    if lat1 is None or lon1 is None or lat2 is None or lon2 is None:
        return None
    try:
        R = 6371000  # radius of earth in meters
        phi1 = math.radians(float(lat1))
        phi2 = math.radians(float(lat2))
        dphi = math.radians(float(lat2) - float(lat1))
        dlambda = math.radians(float(lon2) - float(lon1))
        a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return round(R * c, 1)
    except Exception:
        return None

def compute_office_distance_info(
    lat: Optional[float],
    lng: Optional[float],
    office_lat: float = 19.189210,
    office_lng: float = 72.975428,
    office_radius: float = 250,
    office_name: str = "Ladhani Education & Migration Services (Thane HQ)",
    ip_address: Optional[str] = None,
    accuracy: Optional[float] = None,
    office_allowed_ips: Optional[List[str]] = None,
) -> dict:
    """Returns distance_meters, distance_label, and is_at_office status.

    Supports both GPS geofence AND verified Office Wi-Fi public IP matching so
    desktop/laptop browsers with coarse Wi-Fi/ISP geolocation drift (e.g. +-2500m)
    are accurately recognized as At Office when connected to the Thane Office Wi-Fi.
    """
    dist = calculate_distance_meters(lat, lng, office_lat, office_lng)
    ip_str = str(ip_address or "").strip()
    allowed_set = {
        str(ip).strip()
        for ip in (office_allowed_ips if office_allowed_ips is not None else DEFAULT_OFFICE_SETTINGS["office_allowed_ips"])
        if ip
    }
    ip_matched = bool(ip_str and ip_str in allowed_set)

    acc_val: Optional[float] = None
    if accuracy is not None:
        try:
            acc_val = float(accuracy)
        except Exception:
            acc_val = None

    effective_radius = max(float(office_radius or 250), 250.0)
    gps_within_radius = dist is not None and dist <= effective_radius
    gps_within_indoor_jitter = (
        dist is not None
        and acc_val is not None
        and acc_val <= 250
        and dist <= (effective_radius + min(acc_val, 150.0))
    )

    # Office Wi-Fi IP match handles desktop browser ISP geolocation drift (up to ~3km coarse drift)
    wifi_verified = ip_matched and (
        dist is None
        or dist <= 3000
        or (acc_val is not None and acc_val <= 3500 and dist <= min(acc_val, 3000.0) + effective_radius)
    )

    if dist is None and not wifi_verified:
        return {
            "distance_meters": None,
            "distance_label": None,
            "is_at_office": None,
            "office_name": office_name,
            "verified_by": None,
        }

    is_at_office = bool(gps_within_radius or gps_within_indoor_jitter or wifi_verified)
    if is_at_office:
        label = "At Office"
        if gps_within_radius and ip_matched:
            verified_by = "gps_and_wifi"
        elif wifi_verified:
            verified_by = "office_wifi"
        else:
            verified_by = "gps"
    elif dist < 1000:
        label = f"{int(dist)}m away from Office"
        verified_by = "gps"
    else:
        label = f"{dist/1000:.1f} km away from Office"
        verified_by = "gps"

    return {
        "distance_meters": 0.0 if (wifi_verified and dist is None) else dist,
        "distance_label": label,
        "is_at_office": is_at_office,
        "office_name": office_name,
        "verified_by": verified_by,
    }


# ────────────────────────────────────────────────────────
# Time / Date helpers
# ────────────────────────────────────────────────────────
AVAILABLE_SHIFTS = [
    {
        "id": "shift_policy6_standard",
        "name": "Standard Policy Shift (9:30 AM - 6:30 PM)",
        "start_time": "09:30",
        "end_time": "18:30",
        "late_threshold_minutes": 15,
        "grace_cutoff_time": "09:45",
        "total_span_hours": 9.0,
        "work_hours": 8.0,
        "lunch_break_hours": 1.0,
        "allowed_departments": ["all"],
        "is_active": True,
        "is_default": False,
        "description": "Policy 6 standard schedule: 9:30 AM to 6:30 PM (8h working + 1h meal break). Grace cutoff: 9:45 AM.",
    },
    {
        "id": "shift_standard",
        "name": "Standard Shift (10 AM - 7 PM)",
        "start_time": "10:00",
        "end_time": "19:00",
        "late_threshold_minutes": 15,
        "grace_cutoff_time": "10:15",
        "total_span_hours": 9.0,
        "work_hours": 8.0,
        "lunch_break_hours": 1.0,
        "allowed_departments": ["all"],
        "is_active": True,
        "is_default": True,
        "description": "Standard schedule: 10:00 AM to 7:00 PM (8h work + 1h meal break). Late mark after 10:15 AM.",
    },
    {
        "id": "shift_late",
        "name": "Second Shift (11 AM - 8 PM)",
        "start_time": "11:00",
        "end_time": "20:00",
        "late_threshold_minutes": 15,
        "grace_cutoff_time": "11:15",
        "total_span_hours": 9.0,
        "work_hours": 8.0,
        "lunch_break_hours": 1.0,
        "allowed_departments": ["all"],
        "is_active": True,
        "is_default": False,
        "description": "Second shift schedule: 11:00 AM to 8:00 PM (8h work + 1h meal break). Late mark after 11:15 AM.",
    },
]
SHIFTS_BY_ID = {s["id"]: s for s in AVAILABLE_SHIFTS}
DEFAULT_SHIFT = next((s for s in AVAILABLE_SHIFTS if s.get("is_default")), AVAILABLE_SHIFTS[0])


def compute_grace_cutoff(start_time: str, grace_minutes: int = 15) -> str:
    """e.g. '10:00' + 15 -> '10:15', '11:00' + 15 -> '11:15'"""
    try:
        h, m = map(int, str(start_time).split(":"))
        total = h * 60 + m + int(grace_minutes)
        return f"{total // 60:02d}:{total % 60:02d}"
    except Exception:
        return str(start_time)


async def get_all_shifts_master() -> List[dict]:
    """Returns active shifts from shifts_master_col, or seeds defaults if empty."""
    from core.database import shifts_master_col
    shifts = []
    async for s in shifts_master_col.find({"is_active": True}, {"_id": 0}):
        if "grace_cutoff_time" not in s:
            s["grace_cutoff_time"] = compute_grace_cutoff(s.get("start_time", "10:00"), s.get("late_threshold_minutes", 15))
        shifts.append(s)
    if not shifts:
        for s in AVAILABLE_SHIFTS:
            try:
                await shifts_master_col.update_one({"id": s["id"]}, {"$setOnInsert": s}, upsert=True)
            except Exception:
                pass
        return AVAILABLE_SHIFTS
    return shifts


async def get_shifts_for_department(department: Optional[str]) -> List[dict]:
    """Returns active shifts that the employee's department is permitted to choose."""
    all_shifts = await get_all_shifts_master()
    if not department:
        return all_shifts
    dept_key = department.strip().lower()
    allowed = []
    for s in all_shifts:
        depts = [str(d).strip().lower() for d in s.get("allowed_departments", ["all"])]
        if "all" in depts or dept_key in depts:
            allowed.append(s)
    if not allowed:
        return [s for s in all_shifts if s.get("id") == "shift_standard"] or all_shifts
    return allowed


async def get_shift_by_id(shift_id: str) -> Optional[dict]:
    """Finds shift by id from shifts_master_col or fallback."""
    from core.database import shifts_master_col
    s = await shifts_master_col.find_one({"id": shift_id}, {"_id": 0})
    if s:
        if "grace_cutoff_time" not in s:
            s["grace_cutoff_time"] = compute_grace_cutoff(s.get("start_time", "10:00"), s.get("late_threshold_minutes", 15))
        return s
    return SHIFTS_BY_ID.get(shift_id)


def get_week_monday(d: Optional[date] = None) -> date:
    """Returns Monday of the given date's week (default: today IST)."""
    d = d or now_ist().date()
    return d - timedelta(days=d.weekday())


def get_week_range(d: Optional[date] = None) -> Tuple[str, str]:
    """Returns (monday_str, saturday_str) as YYYY-MM-DD for the given date."""
    monday = get_week_monday(d)
    saturday = monday + timedelta(days=5)
    return monday.strftime("%Y-%m-%d"), saturday.strftime("%Y-%m-%d")


def get_next_week_range(d: Optional[date] = None) -> Tuple[str, str]:
    """Returns (next_monday_str, next_saturday_str) for the upcoming week."""
    monday = get_week_monday(d) + timedelta(days=7)
    saturday = monday + timedelta(days=5)
    return monday.strftime("%Y-%m-%d"), saturday.strftime("%Y-%m-%d")


def get_saturday_of_month(d: date) -> int:
    """Returns 1, 2, 3, 4, 5 indicating which Saturday of the month it is."""
    return (d.day - 1) // 7 + 1


def is_department_saturday_off(department: Optional[str], d: date, department_policies: Optional[dict] = None) -> bool:
    """
    Checks if a given Saturday is an authorized OFF day for the department:
    - 'all_saturdays_off': Every Saturday is OFF (5-day work week: Mon-Fri working, Sat & Sun off)
    - 'alternate_saturdays_off': 2nd and 4th Saturdays of month are OFF (1st, 3rd, 5th working)
    - 'all_saturdays_working': All Saturdays are working days (Mon-Sat working, Sunday off)
    Default: 'alternate_saturdays_off'
    """
    if d.weekday() != 5:
        return False
    dept_raw = str(department or "").strip().lower()
    policies = department_policies or {}

    policy = policies.get(dept_raw)
    if not policy:
        normalized = dept_raw.replace("&", "and").replace(" ", "_")
        policy = policies.get(normalized)

    if not policy:
        aliases = {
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
        for cand in aliases.get(dept_raw, []):
            if cand in policies:
                policy = policies[cand]
                break
            cand_norm = cand.replace("&", "and").replace(" ", "_")
            if cand_norm in policies:
                policy = policies[cand_norm]
                break

    if not policy:
        policy = "alternate_saturdays_off"

    if policy == "all_saturdays_off":
        return True
    elif policy == "all_saturdays_working":
        return False
    elif policy == "alternate_saturdays_off":
        return get_saturday_of_month(d) in (2, 4)
    return False


async def get_employee_active_shift(user_id: str, target_date: Optional[date] = None) -> dict:
    """
    Returns the employee's active shift dictionary for the given date.
    Checks approved Flexi-Time requests first, then employee_shift_preferences for the week,
    then falls back to Standard Shift.
    """
    d = target_date or now_ist().date()
    d_str = d.strftime("%Y-%m-%d")
    monday_str = get_week_monday(d).strftime("%Y-%m-%d")

    # 1. Check approved Flexi-Time covering target_date
    flexi = await flexi_time_requests_col.find_one(
        {
            "user_id": user_id,
            "status": "approved",
            "effective_from": {"$lte": d_str},
            "effective_to": {"$gte": d_str},
        },
        {"_id": 0},
    )
    if flexi:
        settings = await get_settings()
        grace_min = int(settings.get("late_threshold_minutes", 15) or 15)
        req_start = flexi["requested_start_time"]
        calc_end = flexi["calculated_end_time"]
        return {
            "id": f"flexi_{flexi['id']}",
            "name": f"Flexi-Time ({req_start} - {calc_end})",
            "start_time": req_start,
            "end_time": calc_end,
            "late_threshold_minutes": grace_min,
            "grace_cutoff_time": compute_grace_cutoff(req_start, grace_min),
            "total_span_hours": float(flexi.get("work_hours", 8.0)),
            "work_hours": float(flexi.get("work_hours", 8.0)),
            "lunch_break_hours": float(flexi.get("meal_break_hours", 1.0)),
            "is_flexi_time": True,
            "flexi_request_id": flexi["id"],
            "is_custom_selected": True,
            "week_start_date": monday_str,
        }

    # 2. Check weekly shift preference
    from core.database import employee_shift_preferences_col
    pref = await employee_shift_preferences_col.find_one(
        {"user_id": user_id, "week_start_date": monday_str},
        {"_id": 0}
    )
    if pref and pref.get("shift_id"):
        shift_doc = await get_shift_by_id(pref["shift_id"])
        if shift_doc:
            return {
                **shift_doc,
                "is_custom_selected": True,
                "week_start_date": monday_str,
                "selected_at": pref.get("updated_at"),
            }
    default_doc = (await get_shift_by_id("shift_standard")) or DEFAULT_SHIFT
    return {
        **default_doc,
        "is_custom_selected": False,
        "week_start_date": monday_str,
    }


def now_ist() -> datetime:
    """Current time in IST (timezone-aware IST)."""
    return datetime.now(IST_TIMEZONE)


def to_ist(dt: datetime) -> datetime:
    """Convert a UTC or naive datetime to IST."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(IST_TIMEZONE)


def today_ist_str() -> str:
    """Today's date in IST as YYYY-MM-DD."""
    return now_ist().strftime("%Y-%m-%d")


def year_month_str(d: Optional[date] = None) -> str:
    """Returns YYYY-MM for a given date (today by default)."""
    d = d or now_ist().date()
    return d.strftime("%Y-%m")


def parse_date(s: str) -> date:
    """Parse YYYY-MM-DD into a date object."""
    return datetime.strptime(s, "%Y-%m-%d").date()


def date_range(start: date, end: date) -> List[date]:
    """Inclusive list of dates between start and end."""
    days = (end - start).days
    return [start + timedelta(days=i) for i in range(days + 1)]


async def get_settings() -> dict:
    """Get global attendance settings (singleton). Falls back to in-code defaults."""
    s = await attendance_settings_col.find_one({"key": "global"}, {"_id": 0})
    if not s:
        # Should never happen if migration ran — fallback
        from migrations.attendance_leave_migration import DEFAULT_SETTINGS
        s = dict(DEFAULT_SETTINGS)
    else:
        s = dict(s)

    # Ensure office defaults for LEAMSS Thane HQ
    if not s.get("office_latitude"):
        s["office_name"] = DEFAULT_OFFICE_SETTINGS["office_name"]
        s["office_address"] = DEFAULT_OFFICE_SETTINGS["office_address"]
        s["office_latitude"] = DEFAULT_OFFICE_SETTINGS["office_latitude"]
        s["office_longitude"] = DEFAULT_OFFICE_SETTINGS["office_longitude"]
        s["office_radius_meters"] = DEFAULT_OFFICE_SETTINGS["office_radius_meters"]
        s["office_maps_url"] = DEFAULT_OFFICE_SETTINGS["office_maps_url"]
    if not s.get("office_allowed_ips"):
        s["office_allowed_ips"] = list(DEFAULT_OFFICE_SETTINGS["office_allowed_ips"])
    else:
        merged_ips = list(s["office_allowed_ips"])
        for default_ip in DEFAULT_OFFICE_SETTINGS["office_allowed_ips"]:
            if default_ip not in merged_ips:
                merged_ips.append(default_ip)
        s["office_allowed_ips"] = merged_ips
    if not s.get("office_radius_meters") or float(s.get("office_radius_meters", 0)) < 250:
        s["office_radius_meters"] = DEFAULT_OFFICE_SETTINGS["office_radius_meters"]

    # Daily & Weekly work-hour / overtime / Policy 6 defaults
    policy6_defaults = {
        "min_work_hours": 9.0,
        "weekly_work_hours": 48.0,
        "meal_break_minutes": 60,
        "exclude_meal_break_from_work_hours": True,
        "late_threshold_minutes": 15,
        "allowed_late_marks_per_month": 3,
        "late_deduction_every_n_arrivals": 3,
        "overtime_enabled": True,
        "overtime_grace_minutes": 0,
        "overtime_rate_multiplier": 2.0,
        "overtime_requires_prior_approval": True,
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
        "auto_punch_out_time": DEFAULT_AUTO_PUNCH_OUT_TIME,
    }
    for k, v in policy6_defaults.items():
        if s.get(k) is None:
            s[k] = v
    return s


async def get_holiday_dates(year: int) -> List[str]:
    """Return list of holiday date strings for a year."""
    out = []
    async for h in holidays_col.find({"year": year}, {"_id": 0, "date": 1}):
        out.append(h["date"])
    return out


async def is_holiday(d: date) -> bool:
    """Is the given date a public holiday?"""
    h = await holidays_col.find_one({"date": d.strftime("%Y-%m-%d")}, {"_id": 0, "id": 1})
    return h is not None


def is_weekly_off(
    d: date,
    weekly_off_days: List[int],
    department: Optional[str] = None,
    department_policies: Optional[dict] = None
) -> bool:
    """Is the given date a weekly-off (Sunday for all, or Saturday as per department policy)?"""
    # Sunday is universal weekly off (paid)
    if d.weekday() == 6:
        return True
    # Saturday depends on department policy (all_saturdays_off, alternate_saturdays_off, all_saturdays_working)
    if d.weekday() == 5:
        return is_department_saturday_off(department, d, department_policies)
    return d.weekday() in weekly_off_days


async def is_working_day(d: date, settings: Optional[dict] = None, department: Optional[str] = None) -> bool:
    """True if it's a working day (not weekly off + not holiday)."""
    settings = settings or await get_settings()
    dept_policies = settings.get("department_saturday_policies", {})
    if is_weekly_off(d, settings.get("weekly_off_days", [6]), department, dept_policies):
        return False
    if await is_holiday(d):
        return False
    return True


# ────────────────────────────────────────────────────────
# Punch logic
# ────────────────────────────────────────────────────────
def compute_late_status(
    punch_in_time: Union[datetime, str],
    settings: Union[dict, int] = None,
    shift_start_time: Optional[str] = None,
    shift_grace_minutes: Optional[int] = None,
) -> Tuple[bool, int]:
    """Given an IST punch-in datetime (or 'HH:MM' string) and shift start time (e.g. '10:00', '10:30', or '11:00'),
    return (is_late, late_by_minutes).

    Late = punched in after (shift_start_time + late_grace_minutes).
    Cutoff for 10:00 with 15m is 10:15; for 10:30 with 15m is 10:45; for 11:00 with 15m is 11:15.
    """
    now = now_ist()
    if isinstance(punch_in_time, str):
        ph, pm = map(int, punch_in_time.strip().split(":"))
        punch_dt = now.replace(hour=ph, minute=pm, second=0, microsecond=0)
    else:
        punch_dt = punch_in_time

    if shift_grace_minutes is not None:
        grace_min = int(shift_grace_minutes)
    elif isinstance(settings, (int, float)):
        grace_min = int(settings)
    else:
        cfg = settings or {}
        grace_min = int(cfg.get("late_threshold_minutes", 15))

    start_str = str(shift_start_time or (settings.get("office_start_time", "10:00") if isinstance(settings, dict) else "10:00"))

    try:
        office_start_h, office_start_m = map(int, start_str.split(":"))
    except Exception:
        office_start_h, office_start_m = 10, 0

    cutoff = punch_dt.replace(
        hour=office_start_h, minute=office_start_m, second=0, microsecond=0
    ) + timedelta(minutes=grace_min)
    on_time = punch_dt.replace(
        hour=office_start_h, minute=office_start_m, second=0, microsecond=0
    )

    if punch_dt <= cutoff:
        return False, 0
    diff = punch_dt - on_time
    return True, int(diff.total_seconds() // 60)


def compute_expected_clock_out(
    punch_in_time: Union[datetime, str],
    settings: Union[dict, float, int] = None,
    total_span_hours: Optional[float] = None
) -> Union[datetime, str]:
    """Punch-in + total_span_hours (default 8h: lunch break included in 8h).
    Supports both datetime objects and 'HH:MM' time strings.
    """
    if isinstance(settings, (int, float)):
        hrs = float(settings)
    else:
        cfg = settings or {}
        hrs = float(total_span_hours or cfg.get("min_work_hours", 8.0))

    if isinstance(punch_in_time, str):
        h, m = map(int, punch_in_time.split(":"))
        tot_mins = (h * 60 + m + int(hrs * 60)) % (24 * 60)
        return f"{tot_mins // 60:02d}:{tot_mins % 60:02d}"
    return punch_in_time + timedelta(hours=hrs)


def format_duration_minutes(minutes: Optional[int]) -> str:
    """Format integer minutes into 'Xh Ym'."""
    mins = max(0, int(minutes or 0))
    return f"{mins // 60}h {mins % 60}m"


def get_shift_inclusive_hours(shift: Optional[dict] = None, settings: Optional[dict] = None) -> float:
    """Return total shift span hours including 1h break (9.0h for 10-7, 11-8, 9:30-6:30, etc.).
    Computes from shift start_time/end_time so even DB-seeded shifts with legacy 8.0 total_span_hours
    follow the 9h-including-break rule uniformly across all shifts.
    """
    s = shift or {}
    start_str = s.get("start_time")
    end_str = s.get("end_time")
    if start_str and end_str:
        try:
            sh, sm = map(int, str(start_str).split(":")[:2])
            eh, em = map(int, str(end_str).split(":")[:2])
            diff_mins = (eh * 60 + em) - (sh * 60 + sm)
            if diff_mins <= 0:
                diff_mins += 24 * 60
            if diff_mins >= 60:
                return round(diff_mins / 60.0, 2)
        except Exception:
            pass
    cfg = settings or {}
    raw_span = float(s.get("total_span_hours") or cfg.get("min_work_hours") or 9.0)
    if raw_span <= 8.0:
        return 9.0
    return raw_span


def compute_net_working_minutes(
    gross_span_minutes: int,
    meal_break_minutes: int = 60,
    exclude_meal_break: bool = True,
    actual_break_minutes: int = 0,
    personal_work_minutes: int = 0,
) -> dict:
    """Compute counted shift minutes under the 9h-including-1h-break policy (uniform for all shifts):
    - Up to `meal_break_minutes` (60m / 1h) of break (Short Break + Lunch Break) is INCLUDED
      in the 9-hour shift and is NOT deducted.
    - Any overall break time exceeding 1h (`actual_break - 60`) IS deducted (so employee must
      work that extra time to complete 9h, and OT only starts after excess break is covered).
    - All Personal Work minutes are deducted from minute 1.
    """
    gross = max(0, int(gross_span_minutes or 0))
    allowed_break = max(0, int(meal_break_minutes or 0))
    actual_break = max(0, int(actual_break_minutes or 0))
    personal_mins = max(0, int(personal_work_minutes or 0))

    if not exclude_meal_break:
        meal = 0
        excess_break = 0
    else:
        meal = min(actual_break, allowed_break) if allowed_break > 0 else 0
        excess_break = max(0, actual_break - allowed_break) if allowed_break > 0 else actual_break

    extra_required = excess_break + personal_mins
    net = max(0, gross - extra_required)
    return {
        "gross_minutes": gross,
        "meal_break_minutes": meal,
        "actual_break_minutes": actual_break,
        "excess_break_minutes": excess_break,
        "personal_work_minutes": personal_mins,
        "extra_required_minutes": extra_required,
        "net_minutes": net,
    }


HALF_DAY_GROSS_THRESHOLD_MINUTES = 300  # 5 hours including break


def classify_attendance_status(
    net_minutes: int,
    gross_minutes: int,
    daily_target_minutes: int = 540,
    half_day_gross_minutes: int = HALF_DAY_GROSS_THRESHOLD_MINUTES,
    force_half_day: bool = False,
) -> dict:
    """Classify a completed/punched-out attendance day uniformly across all shifts:
    - force_half_day (e.g. > 3 late marks in the month): 'half_day' (0.5 day)
    - net_minutes >= daily_target_minutes (9h incl. 1h break): 'complete' (1.0 day)
    - gross_minutes >= half_day_gross_minutes (5h incl. break) and net < target: 'half_day' (0.5 day)
    - gross_minutes < half_day_gross_minutes: 'short_hours' (0.0 day)
    """
    net = max(0, int(net_minutes or 0))
    gross = max(0, int(gross_minutes or 0))
    target = max(1, int(daily_target_minutes or 540))
    half_thresh = max(1, int(half_day_gross_minutes or HALF_DAY_GROSS_THRESHOLD_MINUTES))

    if force_half_day:
        return {
            "status": "half_day",
            "is_half_day": True,
            "short_hours": net < target,
            "attendance_day_value": 0.5,
        }
    if net >= target:
        return {
            "status": "complete",
            "is_half_day": False,
            "short_hours": False,
            "attendance_day_value": 1.0,
        }
    if gross >= half_thresh:
        return {
            "status": "half_day",
            "is_half_day": True,
            "short_hours": True,
            "attendance_day_value": 0.5,
        }
    return {
        "status": "short_hours",
        "is_half_day": False,
        "short_hours": True,
        "attendance_day_value": 0.0,
    }


def compute_multi_session_gross_minutes(log: dict, now_dt: datetime) -> int:
    """Compute total gross minutes across all punch-in/punch-out sessions for a day.
    Backwards-compatible with single-session logs that have no `sessions` array.
    Ensures historical sessions never run open or overlap with subsequent sessions.
    """
    sessions = log.get("sessions")
    if isinstance(sessions, list) and len(sessions) > 0:
        parsed_spans = []
        n_sess = len(sessions)
        for i, sess in enumerate(sessions):
            s_in_raw = sess.get("punch_in_at")
            if not s_in_raw:
                continue
            try:
                s_in = datetime.fromisoformat(s_in_raw)
                if s_in.tzinfo is None:
                    s_in = s_in.replace(tzinfo=IST_TIMEZONE)
            except Exception:
                continue
            s_out_raw = sess.get("punch_out_at")
            if s_out_raw:
                try:
                    s_out = datetime.fromisoformat(s_out_raw)
                    if s_out.tzinfo is None:
                        s_out = s_out.replace(tzinfo=IST_TIMEZONE)
                except Exception:
                    s_out = None
            else:
                s_out = None

            if s_out is None:
                # Historical session without punch_out_at: cap at start of next session
                if i < n_sess - 1:
                    next_sess = sessions[i + 1]
                    next_in_raw = next_sess.get("punch_in_at")
                    if next_in_raw:
                        try:
                            s_out = datetime.fromisoformat(next_in_raw)
                            if s_out.tzinfo is None:
                                s_out = s_out.replace(tzinfo=IST_TIMEZONE)
                        except Exception:
                            pass
                    if s_out is None and log.get("last_punch_out_at"):
                        try:
                            s_out = datetime.fromisoformat(log["last_punch_out_at"])
                            if s_out.tzinfo is None:
                                s_out = s_out.replace(tzinfo=IST_TIMEZONE)
                        except Exception:
                            pass
                    if s_out is None:
                        s_out = s_in
                else:
                    # Current / active session
                    if log.get("punch_out_at"):
                        try:
                            s_out = datetime.fromisoformat(log["punch_out_at"])
                            if s_out.tzinfo is None:
                                s_out = s_out.replace(tzinfo=IST_TIMEZONE)
                        except Exception:
                            s_out = now_dt
                    else:
                        s_out = now_dt

            # Ensure historical session does not overshoot next session's punch_in
            if i < n_sess - 1 and s_out is not None:
                next_sess = sessions[i + 1]
                next_in_raw = next_sess.get("punch_in_at")
                if next_in_raw:
                    try:
                        n_in = datetime.fromisoformat(next_in_raw)
                        if n_in.tzinfo is None:
                            n_in = n_in.replace(tzinfo=IST_TIMEZONE)
                        if s_out > n_in:
                            s_out = n_in
                    except Exception:
                        pass

            s_out = max(s_in, s_out) if s_out else s_in
            parsed_spans.append((s_in, s_out))

        if not parsed_spans:
            return 0

        # Sort spans by punch_in
        parsed_spans.sort(key=lambda span: span[0])

        # Merge overlapping intervals & bridge <= 45m gaps
        merged_spans = []
        for s_in, s_out in parsed_spans:
            if not merged_spans:
                merged_spans.append([s_in, s_out])
            else:
                last_in, last_out = merged_spans[-1]
                if s_in <= last_out:
                    merged_spans[-1][1] = max(last_out, s_out)
                else:
                    gap_mins = max(0, int((s_in - last_out).total_seconds() // 60))
                    if 0 < gap_mins <= 45:
                        merged_spans[-1][1] = s_out
                    else:
                        merged_spans.append([s_in, s_out])

        return sum(max(0, int((out_dt - in_dt).total_seconds() // 60)) for in_dt, out_dt in merged_spans)

    p_in_raw = log.get("current_session_punch_in_at") or log.get("punch_in_at")
    if not p_in_raw:
        return 0
    p_in = datetime.fromisoformat(p_in_raw)
    if p_in.tzinfo is None:
        p_in = p_in.replace(tzinfo=IST_TIMEZONE)
    return max(0, int((now_dt - p_in).total_seconds() // 60))


def evaluate_punctuality(
    punch_in_time: Union[datetime, str],
    settings: Optional[dict] = None,
    shift_start_time: Optional[str] = None,
    shift_grace_minutes: Optional[int] = None,
    grace_used_this_month: int = 0,
) -> dict:
    """Policy 6 punctuality evaluation:
    - 15-minute grace period, up to 3 times per calendar month.
    - Arriving 1..grace_min after shift start uses 1 grace instance if < 3 used;
      otherwise counts as an applicable late arrival.
    - Arriving > grace_min after shift start always counts as an applicable late arrival.
    """
    now = now_ist()
    if isinstance(punch_in_time, str):
        ph, pm = map(int, punch_in_time.strip().split(":"))
        punch_dt = now.replace(hour=ph, minute=pm, second=0, microsecond=0)
    else:
        punch_dt = punch_in_time

    cfg = settings or {}
    grace_min = int(shift_grace_minutes if shift_grace_minutes is not None else cfg.get("late_threshold_minutes", 15))
    allowed_grace_instances = int(cfg.get("allowed_late_marks_per_month", 3))
    start_str = str(shift_start_time or cfg.get("office_start_time", "09:30"))
    try:
        sh, sm = map(int, start_str.split(":"))
    except Exception:
        sh, sm = 9, 30

    on_time = punch_dt.replace(hour=sh, minute=sm, second=0, microsecond=0)
    cutoff = on_time + timedelta(minutes=grace_min)
    raw_late_mins = max(0, int((punch_dt - on_time).total_seconds() // 60))

    if punch_dt <= on_time:
        return {
            "status": "on_time",
            "is_late": False,
            "within_grace": False,
            "uses_grace_instance": False,
            "grace_exhausted": grace_used_this_month >= allowed_grace_instances,
            "late_by_minutes": 0,
            "raw_delay_minutes": 0,
            "shift_start_time": start_str,
            "grace_cutoff_time": cutoff.strftime("%H:%M"),
        }

    if punch_dt <= cutoff:
        if grace_used_this_month < allowed_grace_instances:
            return {
                "status": "within_grace",
                "is_late": False,
                "within_grace": True,
                "uses_grace_instance": True,
                "grace_exhausted": False,
                "late_by_minutes": 0,
                "raw_delay_minutes": raw_late_mins,
                "shift_start_time": start_str,
                "grace_cutoff_time": cutoff.strftime("%H:%M"),
            }
        return {
            "status": "late",
            "is_late": True,
            "within_grace": False,
            "uses_grace_instance": False,
            "grace_exhausted": True,
            "late_by_minutes": raw_late_mins,
            "raw_delay_minutes": raw_late_mins,
            "shift_start_time": start_str,
            "grace_cutoff_time": cutoff.strftime("%H:%M"),
        }

    return {
        "status": "late",
        "is_late": True,
        "within_grace": False,
        "uses_grace_instance": False,
        "grace_exhausted": grace_used_this_month >= allowed_grace_instances,
        "late_by_minutes": raw_late_mins,
        "raw_delay_minutes": raw_late_mins,
        "shift_start_time": start_str,
        "grace_cutoff_time": cutoff.strftime("%H:%M"),
    }


def compute_daily_overtime(
    total_minutes: int,
    daily_target_hours: float = 9.0,
    grace_minutes: int = 0,
    overtime_enabled: bool = True,
    min_ot_minutes: int = 60,
) -> dict:
    """Compute daily target, shortfall, and overtime metrics against daily_target_hours (default 9h/day incl. 1h break).
    OT is only marked once the employee has completed at least 1 full hour (60m) beyond the 9h shift;
    1m, 2m, 15m, ..., 59m after 9h does NOT mark OT.
    """
    tot = max(0, int(total_minutes or 0))
    target_mins = max(1, int(round(float(daily_target_hours or 9.0) * 60)))
    grace = max(0, int(grace_minutes or 0))
    ot_threshold = max(int(min_ot_minutes or 60), grace)

    short_hours = tot < target_mins
    shortfall_minutes = max(0, target_mins - tot)
    raw_ot = max(0, tot - target_mins)
    ot_minutes = raw_ot if (overtime_enabled and raw_ot >= ot_threshold) else 0

    return {
        "daily_target_hours": round(target_mins / 60.0, 2),
        "daily_target_minutes": target_mins,
        "short_hours": short_hours,
        "shortfall_minutes": shortfall_minutes,
        "overtime_minutes": ot_minutes,
        "overtime_hours": round(ot_minutes / 60.0, 2),
        "overtime_str": format_duration_minutes(ot_minutes),
        "is_overtime": ot_minutes > 0,
    }


def compute_productive_minutes_from_log(lg: dict) -> int:
    """Compute productive minutes for a completed attendance log, excluding only actual
    breaks taken and personal work. If no break was taken (0m), all gross time is productive.
    """
    if not lg:
        return 0
    if lg.get("gross_minutes") is not None:
        gross = max(0, int(lg.get("gross_minutes") or 0))
        act_sum = lg.get("activity_summary") or {}
        brk = max(0, int(lg.get("actual_break_minutes") if lg.get("actual_break_minutes") is not None else (act_sum.get("total_break_minutes") or 0)))
        pers = max(0, int(lg.get("personal_work_minutes") if lg.get("personal_work_minutes") is not None else (act_sum.get("personal_work_minutes") or 0)))
        return max(0, gross - brk - pers)
    return max(0, int(lg.get("total_minutes") or 0))


async def compute_weekly_hours_summary(
    user_id: str,
    target_date: Optional[date] = None,
    daily_target_hours: float = 9.0,
    weekly_target_hours: float = 48.0,
    live_elapsed_minutes: int = 0,
    live_date_str: Optional[str] = None,
    overtime_grace_minutes: int = 0,
    overtime_enabled: bool = True,
) -> dict:
    """Compute weekly productive hours (excluding actual breaks & personal work),
    remaining hours toward 40h (5-day Sat-off) or 48h (6-day), and daily/weekly overtime.
    """
    ref_date = target_date or now_ist().date()
    monday = get_week_monday(ref_date)
    sunday = monday + timedelta(days=6)
    mon_str = monday.strftime("%Y-%m-%d")
    sun_str = sunday.strftime("%Y-%m-%d")
    sat_str = (monday + timedelta(days=5)).strftime("%Y-%m-%d")

    logs = await attendance_logs_col.find(
        {
            "user_id": user_id,
            "date": {"$gte": mon_str, "$lte": sun_str},
        },
        {"_id": 0},
    ).to_list(14)
    logs_by_date = {lg.get("date"): lg for lg in logs if lg.get("date")}

    daily_target_mins = max(1, int(round(float(daily_target_hours or 8.0) * 60)))
    weekly_target_mins = max(1, int(round(float(weekly_target_hours or 48.0) * 60)))

    worked_minutes = 0
    daily_ot_total_minutes = 0
    days_worked = 0
    overtime_days = 0
    day_breakdown = []

    for offset in range(7):
        d = monday + timedelta(days=offset)
        d_str = d.strftime("%Y-%m-%d")
        lg = logs_by_date.get(d_str)
        day_mins = 0
        day_ot = 0
        is_live = False

        if lg:
            if lg.get("punch_out_at") or lg.get("total_minutes") is not None:
                day_mins = compute_productive_minutes_from_log(lg)
            elif lg.get("punch_in_at") and not lg.get("punch_out_at") and live_date_str == d_str:
                day_mins = max(0, int(live_elapsed_minutes or 0))
                is_live = True

            if day_mins > 0 or lg.get("punch_in_at"):
                days_worked += 1

            if lg.get("overtime_minutes") is not None and not is_live:
                day_ot = max(0, int(lg.get("overtime_minutes") or 0))
            elif day_mins > 0:
                ot_info = compute_daily_overtime(
                    day_mins,
                    daily_target_hours=daily_target_hours,
                    grace_minutes=overtime_grace_minutes,
                    overtime_enabled=overtime_enabled,
                )
                day_ot = ot_info["overtime_minutes"]
        elif live_date_str == d_str and live_elapsed_minutes > 0:
            day_mins = max(0, int(live_elapsed_minutes or 0))
            is_live = True
            days_worked += 1
            ot_info = compute_daily_overtime(
                day_mins,
                daily_target_hours=daily_target_hours,
                grace_minutes=overtime_grace_minutes,
                overtime_enabled=overtime_enabled,
            )
            day_ot = ot_info["overtime_minutes"]

        if day_ot > 0:
            overtime_days += 1
        worked_minutes += day_mins
        daily_ot_total_minutes += day_ot

        day_breakdown.append({
            "date": d_str,
            "day": d.strftime("%a"),
            "worked_minutes": day_mins,
            "worked_str": format_duration_minutes(day_mins),
            "overtime_minutes": day_ot,
            "overtime_str": format_duration_minutes(day_ot),
            "is_overtime": day_ot > 0,
            "short_hours": bool(lg.get("short_hours")) if lg else False,
            "is_live": is_live,
            "status": (lg.get("status") if lg else None) or ("in_progress" if is_live else "none"),
        })

    remaining_minutes = max(0, weekly_target_mins - worked_minutes)
    raw_weekly_ot = max(0, worked_minutes - weekly_target_mins) if overtime_enabled else 0
    weekly_ot_thresh = max(60, int(overtime_grace_minutes or 0))
    weekly_ot_minutes = raw_weekly_ot if (overtime_enabled and raw_weekly_ot >= weekly_ot_thresh) else 0
    progress_pct = min(100.0, round((worked_minutes / weekly_target_mins) * 100.0, 1)) if weekly_target_mins > 0 else 0.0

    return {
        "week_start": mon_str,
        "week_end": sat_str,
        "week_end_sunday": sun_str,
        "daily_target_hours": round(daily_target_mins / 60.0, 2),
        "daily_target_minutes": daily_target_mins,
        "weekly_target_hours": round(weekly_target_mins / 60.0, 2),
        "weekly_target_minutes": weekly_target_mins,
        "worked_minutes": worked_minutes,
        "worked_hours": round(worked_minutes / 60.0, 2),
        "worked_str": format_duration_minutes(worked_minutes),
        "remaining_minutes": remaining_minutes,
        "remaining_str": format_duration_minutes(remaining_minutes),
        "weekly_overtime_minutes": weekly_ot_minutes,
        "weekly_overtime_hours": round(weekly_ot_minutes / 60.0, 2),
        "weekly_overtime_str": format_duration_minutes(weekly_ot_minutes),
        "daily_overtime_total_minutes": daily_ot_total_minutes,
        "daily_overtime_total_hours": round(daily_ot_total_minutes / 60.0, 2),
        "daily_overtime_total_str": format_duration_minutes(daily_ot_total_minutes),
        "days_worked": days_worked,
        "overtime_days": overtime_days,
        "progress_pct": progress_pct,
        "is_weekly_target_met": worked_minutes >= weekly_target_mins,
        "is_weekly_overtime": weekly_ot_minutes > 0,
        "day_breakdown": day_breakdown,
    }


# ────────────────────────────────────────────────────────
# Late marks & Half-Day CL / Unpaid Absence adjustment
# Policy 6:
# - Grace period: 15 minutes, up to 3 times per calendar month.
# - Beyond that, every 3 applicable late arrivals are adjusted as
#   half a day (0.5 day) of Casual Leave (CL).
# - If no CL balance is available, treated as 0.5 day unpaid absence (LWP).
# - Never impose monetary fines directly for lateness.
# - Idempotent: never duplicate deductions on recalculation.
# ────────────────────────────────────────────────────────
async def record_late_mark(
    user_id: str,
    punch_date: str,
    late_by_min: int,
    uses_grace_only: bool = False,
) -> dict:
    """Record grace usage or applicable late arrival for user-month; apply 0.5 CL/LWP per 3 late arrivals."""
    settings = await get_settings()
    allowed_grace = int(settings.get("allowed_late_marks_per_month", 3))
    every_n = max(1, int(settings.get("late_deduction_every_n_arrivals", 3)))
    ym = punch_date[:7]  # YYYY-MM
    year = int(ym[:4])

    existing = await late_marks_tracker_col.find_one(
        {"user_id": user_id, "year_month": ym}, {"_id": 0}
    )
    if not existing:
        base_doc = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "year_month": ym,
            "grace_used_count": 0,
            "grace_dates": [],
            "late_marks_count": 0,
            "deductions_applied": 0,
            "cl_half_days_deducted": 0,
            "unpaid_half_days_marked": 0,
            "late_dates": [],
            "deducted_milestones": [],
            "created_at": datetime.now(timezone.utc),
        }
        await late_marks_tracker_col.insert_one(base_doc)
        existing = base_doc

    # Handle grace-only arrival (1..15m within 3/month allowance)
    if uses_grace_only:
        grace_dates = list(existing.get("grace_dates") or [])
        if punch_date in grace_dates:
            return {
                "count_after": existing.get("late_marks_count", 0),
                "grace_used_after": len(grace_dates),
                "allowed_grace": allowed_grace,
                "threshold": allowed_grace,
                "every_n": every_n,
                "deduction_applied": False,
                "uses_grace_only": True,
                "already_counted": True,
            }
        grace_after = existing.get("grace_used_count", 0) + 1
        await late_marks_tracker_col.update_one(
            {"user_id": user_id, "year_month": ym},
            {
                "$inc": {"grace_used_count": 1},
                "$addToSet": {"grace_dates": punch_date},
                "$set": {"last_grace_at": datetime.now(timezone.utc)},
            },
        )
        return {
            "count_after": existing.get("late_marks_count", 0),
            "grace_used_after": grace_after,
            "allowed_grace": allowed_grace,
            "threshold": allowed_grace,
            "every_n": every_n,
            "deduction_applied": False,
            "uses_grace_only": True,
            "already_counted": False,
        }

    # Avoid double counting if same date already recorded
    if punch_date in (existing.get("late_dates") or []):
        return {
            "count_after": existing.get("late_marks_count", 0),
            "grace_used_after": existing.get("grace_used_count", 0),
            "allowed_grace": allowed_grace,
            "threshold": allowed_grace,
            "every_n": every_n,
            "deduction_applied": False,
            "already_counted": True,
        }

    count_after = existing.get("late_marks_count", 0) + 1
    await late_marks_tracker_col.update_one(
        {"user_id": user_id, "year_month": ym},
        {
            "$inc": {"late_marks_count": 1},
            "$addToSet": {"late_dates": punch_date},
            "$set": {"last_late_at": datetime.now(timezone.utc)},
        },
    )

    deduction_applied = False
    deduction_type = None  # "half_day_cl" or "unpaid_absence"
    days_deducted = 0.0
    remaining_cl = None

    # Every N (default 3) applicable late arrivals -> 0.5 CL (or 0.5 LWP if no CL balance)
    # Use deducted_milestones + deterministic request_id to prevent duplicate deductions on recalculation.
    deducted_milestones = list(existing.get("deducted_milestones") or [])
    if count_after > 0 and (count_after % every_n == 0) and (count_after not in deducted_milestones):
        det_req_id = f"late-deduct-{user_id}-{ym}-m{count_after}"
        already_hist = await leave_balance_history_col.find_one({"request_id": det_req_id}, {"_id": 0, "id": 1})
        already_lwp = await lwp_records_col.find_one({"deduction_ref": det_req_id}, {"_id": 0, "id": 1})
        if not already_hist and not already_lwp:
            deduction_applied = True
            days_deducted = 0.5

            bal = await leave_balances_col.find_one(
                {
                    "user_id": user_id,
                    "leave_type_key": {"$in": ["casual_leave", "cl"]},
                    "year": year,
                },
                {"_id": 0},
            )
            available_cl = float(bal.get("available", 0)) if bal else 0.0

            if available_cl >= 0.5:
                deduction_type = "half_day_cl"
                new_available = round(available_cl - 0.5, 2)
                remaining_cl = new_available

                await leave_balances_col.update_one(
                    {"id": bal["id"]},
                    {
                        "$set": {"available": new_available, "updated_at": datetime.now(timezone.utc)},
                        "$inc": {"used": 0.5},
                    },
                )

                await leave_balance_history_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "request_id": det_req_id,
                    "user_id": user_id,
                    "date": datetime.now(timezone.utc),
                    "leave_type_key": bal.get("leave_type_key", "casual_leave"),
                    "change_type": "late_excess_half_day_cl",
                    "delta": -0.5,
                    "balance_before": available_cl,
                    "balance_after": new_available,
                    "reason": f"Every {every_n} late arrivals in {ym} (late #{count_after}, triggered on {punch_date}) — adjusted as 0.5 Casual Leave",
                    "triggered_by": "system",
                    "created_at": datetime.now(timezone.utc),
                })

                await notifications_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "user_id": user_id,
                    "title": "Half-Day Casual Leave Adjusted (Late Arrival)",
                    "message": f"Late arrival #{count_after} in {ym} (every {every_n} applicable late arrivals). 0.5 day Casual Leave adjusted from your balance. Remaining CL: {new_available}.",
                    "type": "leave_deduction",
                    "read": False,
                    "created_at": datetime.now(timezone.utc),
                })

                await late_marks_tracker_col.update_one(
                    {"user_id": user_id, "year_month": ym},
                    {
                        "$inc": {"deductions_applied": 1, "cl_half_days_deducted": 1},
                        "$addToSet": {"deducted_milestones": count_after},
                        "$set": {"last_deduction_at": datetime.now(timezone.utc)},
                    },
                )
            else:
                deduction_type = "unpaid_absence"
                remaining_cl = 0.0

                await lwp_records_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "deduction_ref": det_req_id,
                    "user_id": user_id,
                    "date": punch_date,
                    "days": 0.5,
                    "reason": f"Every {every_n} late arrivals in {ym} (late #{count_after}, no CL balance available — treated as 0.5 day unpaid absence)",
                    "deduction_type": "late_excess_unpaid_absence",
                    "created_at": datetime.now(timezone.utc),
                })

                await notifications_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "user_id": user_id,
                    "title": "Half-Day Unpaid Absence (LWP) Marked",
                    "message": f"Late arrival #{count_after} in {ym} (every {every_n} applicable late arrivals). Because no Casual Leave balance was available, this time is treated as 0.5 day unpaid absence (LWP).",
                    "type": "unpaid_absence",
                    "read": False,
                    "created_at": datetime.now(timezone.utc),
                })

                await late_marks_tracker_col.update_one(
                    {"user_id": user_id, "year_month": ym},
                    {
                        "$inc": {"deductions_applied": 1, "unpaid_half_days_marked": 1},
                        "$addToSet": {"deducted_milestones": count_after},
                        "$set": {"last_deduction_at": datetime.now(timezone.utc)},
                    },
                )

    return {
        "count_after": count_after,
        "grace_used_after": existing.get("grace_used_count", 0),
        "allowed_grace": allowed_grace,
        "threshold": allowed_grace,
        "every_n": every_n,
        "late_half_day": count_after > allowed_grace,
        "deduction_applied": deduction_applied,
        "deduction_type": deduction_type,
        "days_deducted": days_deducted,
        "remaining_cl": remaining_cl,
    }


async def revert_late_mark_for_date(user_id: str, date_to_revert: str) -> dict:
    """Revert a recorded late mark and refund any associated 0.5 CL deduction when a date is regularized on-time."""
    ym = date_to_revert[:7]
    year = int(date_to_revert[:4])
    tracker = await late_marks_tracker_col.find_one(
        {"user_id": user_id, "year_month": ym}
    )
    if not tracker:
        return {"reverted": False, "reason": "no_tracker"}

    reverted = False
    late_dates = list(tracker.get("late_dates") or [])
    grace_dates = list(tracker.get("grace_dates") or [])

    if date_to_revert in grace_dates:
        g_was = int(tracker.get("grace_used_count", 1) or 1)
        await late_marks_tracker_col.update_one(
            {"user_id": user_id, "year_month": ym},
            {
                "$pull": {"grace_dates": date_to_revert},
                "$set": {"grace_used_count": max(0, g_was - 1)},
            },
        )
        reverted = True

    if date_to_revert in late_dates:
        count_was = int(tracker.get("late_marks_count", len(late_dates)) or len(late_dates))
        milestones = list(tracker.get("deducted_milestones") or [])
        if count_was in milestones:
            det_req_id = f"late-deduct-{user_id}-{ym}-m{count_was}"
            hist_doc = await leave_balance_history_col.find_one({"request_id": det_req_id})
            if hist_doc:
                bal = await leave_balances_col.find_one({
                    "user_id": user_id,
                    "leave_type_key": {"$in": ["casual_leave", "cl"]},
                    "year": year,
                })
                if bal:
                    await leave_balances_col.update_one(
                        {"id": bal["id"]},
                        {
                            "$inc": {"available": 0.5, "used": -0.5},
                            "$set": {"updated_at": datetime.now(timezone.utc)},
                        }
                    )
                await leave_balance_history_col.delete_many({"request_id": det_req_id})
            await lwp_records_col.delete_many({"deduction_ref": det_req_id})
            await late_marks_tracker_col.update_one(
                {"user_id": user_id, "year_month": ym},
                {
                    "$pull": {"deducted_milestones": count_was},
                    "$inc": {"deductions_applied": -1, "cl_half_days_deducted": -1},
                },
            )

        new_count = max(0, count_was - 1)
        await late_marks_tracker_col.update_one(
            {"user_id": user_id, "year_month": ym},
            {
                "$pull": {"late_dates": date_to_revert},
                "$set": {"late_marks_count": new_count},
            },
        )
        reverted = True

    return {"reverted": reverted}


async def get_late_marks_count(user_id: str, year_month: Optional[str] = None) -> dict:
    """Returns grace-period usage, applicable late count, and half-day CL/LWP deductions."""
    ym = year_month or year_month_str()
    doc = await late_marks_tracker_col.find_one(
        {"user_id": user_id, "year_month": ym}, {"_id": 0}
    )
    if doc and doc.get("late_dates"):
        late_dates = list(doc.get("late_dates") or [])
        # Auto-reconcile: check if any date marked late has been regularized or marked is_late=False
        not_late_logs = await attendance_logs_col.find(
            {
                "user_id": user_id,
                "date": {"$in": late_dates},
                "is_late": False,
            },
            {"_id": 0, "date": 1}
        ).to_list(length=len(late_dates))
        if not_late_logs:
            for r in not_late_logs:
                r_date = r.get("date")
                if r_date and r_date in late_dates:
                    await revert_late_mark_for_date(user_id, r_date)
            doc = await late_marks_tracker_col.find_one(
                {"user_id": user_id, "year_month": ym}, {"_id": 0}
            )

    settings = await get_settings()
    allowed_grace = int(settings.get("allowed_late_marks_per_month", 3))
    every_n = max(1, int(settings.get("late_deduction_every_n_arrivals", 3)))
    if not doc:
        return {
            "count": 0,
            "grace_used": 0,
            "grace_remaining": allowed_grace,
            "grace_dates": [],
            "deductions": 0,
            "cl_half_days": 0,
            "unpaid_half_days": 0,
            "dates": [],
            "deducted_milestones": [],
            "year_month": ym,
            "threshold": allowed_grace,
            "allowed_grace": allowed_grace,
            "every_n": every_n,
        }
    grace_used = int(doc.get("grace_used_count", 0) or 0)
    return {
        "count": doc.get("late_marks_count", 0),
        "grace_used": grace_used,
        "grace_remaining": max(0, allowed_grace - grace_used),
        "grace_dates": doc.get("grace_dates", []),
        "deductions": doc.get("deductions_applied", 0),
        "cl_half_days": doc.get("cl_half_days_deducted", 0),
        "unpaid_half_days": doc.get("unpaid_half_days_marked", 0),
        "dates": doc.get("late_dates", []),
        "deducted_milestones": doc.get("deducted_milestones", []),
        "year_month": ym,
        "threshold": allowed_grace,
        "allowed_grace": allowed_grace,
        "every_n": every_n,
    }


# ────────────────────────────────────────────────────────
# Sandwich leave detection
# ────────────────────────────────────────────────────────
async def expand_sandwich_dates(from_date: date, to_date: date, settings: dict) -> dict:
    """Detect if the leave range qualifies as a 'sandwich leave' and expand
    weekend days to be counted.

    Policy: if a leave touches Friday and the following Monday (with Sat/Sun
    in between as non-working), OR Sat+Mon, then the weekend IS counted as
    part of the leave (4 days for Fri-Mon, 3 days for Sat-Mon).

    Returns:
        {
          is_sandwich: bool,
          counted_dates: [date, ...]   # all dates that consume balance
          working_dates: [date, ...]   # subset that are actual working days
          weekend_included: int,
          original_dates: [date, ...]
        }
    """
    if not settings.get("enforce_sandwich_leave", True):
        all_d = date_range(from_date, to_date)
        working = [d for d in all_d if await is_working_day(d, settings)]
        return {
            "is_sandwich": False,
            "counted_dates": working,
            "working_dates": working,
            "weekend_included": 0,
            "original_dates": all_d,
        }

    original = date_range(from_date, to_date)
    is_sandwich = False
    extra_weekend = []
    weekend_in_range = 0

    # Case 1: range is Fri → Mon (4 days: Fri, Sat, Sun, Mon)
    if from_date.weekday() == 4 and to_date.weekday() == 0 and (to_date - from_date).days == 3:
        is_sandwich = True
        weekend_in_range = 2

    # Case 2: range is Sat → Mon (3 days: Sat, Sun, Mon)
    elif from_date.weekday() == 5 and to_date.weekday() == 0 and (to_date - from_date).days == 2:
        is_sandwich = True
        weekend_in_range = 2  # Sun (weekly off) + Sat technically a working day in policy

    # Case 3: user submits Fri-only OR Mon-only — sandwich detection for separate days
    # would require cross-request checks; we handle Fri-Mon and Sat-Mon as the primary
    # detection. Other patterns (e.g., Thu-Mon) naturally count all days as continuous.

    # Case 4: range starts with Fri, has explicit weekend skip (user submitted Fri AND Mon
    # in same range but somehow excluded weekend — not possible in from-to, but kept for safety):
    range_set = set(original)
    for d in original:
        if d.weekday() == 4:  # Friday
            mon = d + timedelta(days=3)
            sat = d + timedelta(days=1)
            sun = d + timedelta(days=2)
            if mon in range_set and (sat not in range_set or sun not in range_set):
                is_sandwich = True
                if sat not in range_set:
                    extra_weekend.append(sat)
                if sun not in range_set:
                    extra_weekend.append(sun)

    counted = sorted(set(original) | set(extra_weekend))
    working_dates = [d for d in counted if await is_working_day(d, settings)]

    return {
        "is_sandwich": is_sandwich,
        "counted_dates": counted,
        "working_dates": working_dates,
        "weekend_included": len(extra_weekend) + (weekend_in_range if is_sandwich and not extra_weekend else 0),
        "original_dates": original,
    }


# ────────────────────────────────────────────────────────
# Leave application validation
# ────────────────────────────────────────────────────────
async def validate_leave_request(
    user_id: str,
    leave_type_key: str,
    from_date_str: str,
    to_date_str: str,
    settings: Optional[dict] = None,
    is_emergency: bool = False,
    exclude_request_id: Optional[str] = None,
) -> dict:
    """Run ALL policy checks. Returns:
    {
      ok: bool,
      errors: [str, ...],
      warnings: [str, ...],
      days_breakdown: { ...sandwich result },
      total_days: float,
      working_days: int,
    }

    Caller can choose to proceed even with warnings (e.g., sandwich detected).
    Errors are blocking.
    """
    settings = settings or await get_settings()
    errors = []
    warnings = []

    try:
        from_d = parse_date(from_date_str)
        to_d = parse_date(to_date_str)
    except ValueError:
        return {"ok": False, "errors": ["Invalid date format (use YYYY-MM-DD)"], "warnings": []}

    if to_d < from_d:
        return {"ok": False, "errors": ["End date is before start date"], "warnings": []}

    # Leave type lookup
    lt = await leave_types_col.find_one({"key": leave_type_key, "is_active": True}, {"_id": 0})
    if not lt:
        return {"ok": False, "errors": [f"Leave type '{leave_type_key}' not found"], "warnings": []}

    # Sandwich detection + days breakdown
    days_breakdown = await expand_sandwich_dates(from_d, to_d, settings)
    counted = days_breakdown["counted_dates"]
    working = days_breakdown["working_dates"]
    total_counted = len(counted)

    if days_breakdown["is_sandwich"]:
        warnings.append(
            f"⚠️ Sandwich Leave detected. Total {total_counted} days will be deducted "
            f"(working: {len(working)}, weekend: {days_breakdown['weekend_included']})"
        )

    if total_counted == 0:
        errors.append("No working days in the selected range")
        return {"ok": False, "errors": errors, "warnings": warnings,
                "days_breakdown": days_breakdown, "total_days": 0, "working_days": 0}

    # Max consecutive days check
    max_consec_company = int(settings.get("max_consecutive_leave_days", 7))
    max_consec_type = int(lt.get("max_consecutive", 365))
    max_consec = min(max_consec_company, max_consec_type)
    if total_counted > max_consec:
        errors.append(
            f"❌ Maximum {max_consec} consecutive days allowed for {lt['name']}. "
            f"You're applying for {total_counted} days."
        )

    # Long leave (>threshold) once-per-year check
    long_threshold = int(settings.get("long_leave_threshold_days", 5))
    max_long_per_yr = int(settings.get("max_long_leaves_per_year", 1))
    if total_counted > long_threshold:
        year = from_d.year
        existing_long = await leave_requests_col.count_documents({
            "user_id": user_id,
            "status": {"$in": ["approved", "approved_l1"]},
            "total_days": {"$gt": long_threshold},
            "from_date": {
                "$gte": f"{year}-01-01",
                "$lte": f"{year}-12-31",
            },
            "leave_type_key": {"$ne": "maternity_leave"},  # maternity exempt
        })
        if existing_long >= max_long_per_yr:
            errors.append(
                f"❌ You've already used your one long leave (>{long_threshold} days) "
                f"for {year}. Max {max_long_per_yr} per year."
            )

    # Monthly CL cap (counts approved + pending in same month)
    if leave_type_key == "casual_leave" and settings.get("enforce_monthly_cl_limit", True):
        monthly_cap = int(lt.get("monthly_cap", 1))
        if monthly_cap > 0:
            month_key = from_d.strftime("%Y-%m")
            bal = await leave_balances_col.find_one(
                {"user_id": user_id, "leave_type_key": "casual_leave", "year": from_d.year},
                {"_id": 0, "monthly_used": 1},
            )
            approved_this_month = (bal.get("monthly_used", {}) if bal else {}).get(month_key, 0)
            # Also count pending requests for the same month
            month_start = f"{month_key}-01"
            month_end = f"{month_key}-31"
            pending_this_month = await leave_requests_col.count_documents({
                "user_id": user_id,
                "leave_type_key": "casual_leave",
                "status": {"$in": ["pending_l1", "pending_final"]},
                "from_date": {"$gte": month_start, "$lte": month_end},
            })
            total_used_or_pending = approved_this_month + pending_this_month
            if total_used_or_pending + total_counted > monthly_cap:
                errors.append(
                    f"❌ Monthly Casual Leave limit exceeded. "
                    f"{monthly_cap} CL/month allowed. "
                    f"{approved_this_month} approved, {pending_this_month} pending in {month_key}."
                )

    # Medical certificate requirement check (e.g. Sick Leave > 2 consecutive days)
    requires_proof_after = int(lt.get("requires_proof_after_days", 0))
    if requires_proof_after > 0 and total_counted > requires_proof_after:
        warnings.append(
            f"📄 Medical Certificate Required: {lt['name']} exceeding {requires_proof_after} consecutive days "
            f"({total_counted} days requested) requires a medical certificate from a registered medical practitioner."
        )

    # Min notice days check (for EL, Paternity, etc.)
    min_notice = int(lt.get("min_notice_days", 0))
    if min_notice > 0:
        if is_emergency:
            warnings.append(f"🚨 Emergency Leave: Advance notice requirement ({min_notice} days) waived.")
        else:
            today = now_ist().date()
            notice_diff = (from_d - today).days
            if notice_diff < min_notice:
                warnings.append(
                    f"⚠️ Minimum {min_notice} days notice required for {lt['name']}. "
                    f"You're applying with {notice_diff} days notice."
                )

    # Balance check
    if leave_type_key != "lwp":
        bal = await leave_balances_col.find_one(
            {"user_id": user_id, "leave_type_key": leave_type_key, "year": from_d.year},
            {"_id": 0, "available": 1},
        )
        if bal:
            available = float(bal.get("available", 0))
        else:
            # If no balance document exists yet for that year (e.g., applying in advance for next year)
            if leave_type_key in ("comp_off", "earned_leave"):
                available = 0.0
            else:
                annual_quota = lt.get("annual_quota")
                if annual_quota is None:
                    settings = settings or await get_settings()
                    if leave_type_key == "sick_leave":
                        annual_quota = int(settings.get("sl_annual_quota", 6))
                    elif leave_type_key == "casual_leave":
                        annual_quota = int(settings.get("cl_annual_quota", 12))
                    else:
                        annual_quota = 0
                available = float(annual_quota or 0)

        # When modifying an existing request, add back the days already held by that request
        if exclude_request_id:
            existing_req = await leave_requests_col.find_one({"id": exclude_request_id}, {"_id": 0, "total_days": 1})
            if existing_req:
                available += float(existing_req.get("total_days", 0))

        # For comp_off, allow if user has earned
        if available < total_counted and leave_type_key != "comp_off":
            errors.append(
                f"❌ Insufficient {lt['name']} balance. Available: {available}, requested: {total_counted}"
            )
        elif available < total_counted and leave_type_key == "comp_off":
            errors.append(
                f"❌ Insufficient Comp-off balance. Available: {available}, requested: {total_counted}"
            )

    # Date in past (allow for Emergency Leave on same day or past date, or SL within last 2 days)
    today = now_ist().date()
    if from_d < today:
        if is_emergency:
            warnings.append(f"🚨 Emergency Leave: Applied for {from_date_str} (Past date / Retrospective). Requires approval from Reporting Manager, Admin, or HR Head.")
        elif leave_type_key == "sick_leave":
            days_late = (today - from_d).days
            if days_late > 2:
                warnings.append(f"⚠️ Backdated Sick Leave ({days_late} days ago). Manager approval may require proof.")
        else:
            errors.append(f"❌ Cannot apply leave for past dates ({from_date_str}). If this is an emergency absence, enable 'Emergency Leave'.")
    elif from_d == today and is_emergency:
        warnings.append(f"🚨 Emergency Leave: Applied for today ({from_date_str}). Requires immediate approval from Reporting Manager, Admin, or HR Head.")

    # Overlapping pending/approved leave check (exclude current request if modifying)
    overlap_query = {
        "user_id": user_id,
        "status": {"$in": ["pending_l1", "pending_final", "approved_l1", "approved"]},
        "$or": [
            {"from_date": {"$lte": to_date_str}, "to_date": {"$gte": from_date_str}},
        ],
    }
    if exclude_request_id:
        overlap_query["id"] = {"$ne": exclude_request_id}

    overlap = await leave_requests_col.find_one(overlap_query, {"_id": 0, "id": 1})
    if overlap:
        errors.append(f"❌ Overlapping leave request exists (ID: {overlap['id'][:8]})")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "days_breakdown": {
            "is_sandwich": days_breakdown["is_sandwich"],
            "counted_dates": [d.isoformat() for d in days_breakdown["counted_dates"]],
            "working_dates": [d.isoformat() for d in days_breakdown["working_dates"]],
            "weekend_included": days_breakdown["weekend_included"],
            "original_dates": [d.isoformat() for d in days_breakdown["original_dates"]],
        },
        "total_days": total_counted,
        "working_days": len(working),
        "leave_type_name": lt["name"],
    }


# ────────────────────────────────────────────────────────
# Balance deduction on approval
# ────────────────────────────────────────────────────────
async def deduct_leave_balance(
    user_id: str, leave_type_key: str, year: int, days: float,
    request_id: str, reason: str, triggered_by: str,
    month_key: Optional[str] = None,
):
    """Deduct from balance + update monthly_used + audit log."""
    bal = await leave_balances_col.find_one(
        {"user_id": user_id, "leave_type_key": leave_type_key, "year": year},
        {"_id": 0},
    )
    if not bal:
        # Create on-the-fly for new year or LWP
        lt = await leave_types_col.find_one({"key": leave_type_key}, {"_id": 0})
        opening = 0.0
        if lt and leave_type_key not in ("lwp", "comp_off", "earned_leave"):
            opening = float(lt.get("annual_quota", 0))
        bal = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "year": year,
            "leave_type_key": leave_type_key,
            "opening_balance": opening,
            "earned": 0,
            "used": 0,
            "available": opening,
            "monthly_used": {},
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        await leave_balances_col.insert_one(bal)

    before = float(bal.get("available", 0))
    after = before - days  # can go negative for LWP

    monthly_used = bal.get("monthly_used", {}) or {}
    if month_key:
        monthly_used[month_key] = monthly_used.get(month_key, 0) + days

    await leave_balances_col.update_one(
        {"id": bal["id"]},
        {
            "$set": {
                "available": after,
                "monthly_used": monthly_used,
                "updated_at": datetime.now(timezone.utc),
            },
            "$inc": {"used": days},
        },
    )

    # Audit
    await leave_balance_history_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "date": datetime.now(timezone.utc),
        "leave_type_key": leave_type_key,
        "change_type": "approved" if leave_type_key != "lwp" else "lwp",
        "delta": -days,
        "balance_before": before,
        "balance_after": after,
        "reason": reason,
        "request_id": request_id,
        "triggered_by": triggered_by,
        "created_at": datetime.now(timezone.utc),
    })


async def refund_leave_balance(
    user_id: str, leave_type_key: str, year: int, days: float,
    request_id: str, reason: str, triggered_by: str,
    month_key: Optional[str] = None,
):
    """Refunds previously deducted leave balance + updates monthly_used + audit log."""
    bal = await leave_balances_col.find_one(
        {"user_id": user_id, "leave_type_key": leave_type_key, "year": year},
        {"_id": 0},
    )
    if not bal:
        return

    before = float(bal.get("available", 0))
    after = before + days
    new_used = max(0.0, float(bal.get("used", 0)) - days)

    monthly_used = bal.get("monthly_used", {}) or {}
    if month_key and month_key in monthly_used:
        monthly_used[month_key] = max(0.0, monthly_used[month_key] - days)

    await leave_balances_col.update_one(
        {"id": bal["id"]},
        {
            "$set": {
                "available": after,
                "used": new_used,
                "monthly_used": monthly_used,
                "updated_at": datetime.now(timezone.utc),
            }
        }
    )

    await leave_balance_history_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "date": datetime.now(timezone.utc),
        "leave_type_key": leave_type_key,
        "change_type": "refund",
        "delta": days,
        "balance_before": before,
        "balance_after": after,
        "reason": reason,
        "request_id": request_id,
        "triggered_by": triggered_by,
        "created_at": datetime.now(timezone.utc),
    })


# ────────────────────────────────────────────────────────
# Approver resolution
# ────────────────────────────────────────────────────────
async def resolve_approvers(user: dict) -> dict:
    """Determine L1 manager + Final approver + Admins + HR Heads.

    Returns: {l1_manager_id, l1_manager_name, final_approver_id, final_approver_name, admin_ids, hr_head_ids}
    """
    settings = await get_settings()
    out = {
        "l1_manager_id": None,
        "l1_manager_name": None,
        "final_approver_id": None,
        "final_approver_name": None,
        "admin_ids": [],
        "hr_head_ids": [],
    }

    # Fetch all Admins & HR Heads
    admin_users = await users_col.find(
        {"rbac_role": {"$in": ["admin_owner", "admin"]}, "status": "active"},
        {"_id": 0, "id": 1, "name": 1, "email": 1}
    ).to_list(50)
    hr_head_users = await users_col.find(
        {"rbac_role": {"$in": ["hr_head", "hr_admin"]}, "status": "active"},
        {"_id": 0, "id": 1, "name": 1, "email": 1}
    ).to_list(50)

    out["admin_ids"] = [u["id"] for u in admin_users]
    out["hr_head_ids"] = [u["id"] for u in hr_head_users]

    # L1 = direct reports_to
    if user.get("reports_to"):
        mgr = await users_col.find_one({"id": user["reports_to"]}, {"_id": 0, "id": 1, "name": 1, "email": 1})
        if mgr:
            out["l1_manager_id"] = mgr["id"]
            out["l1_manager_name"] = mgr.get("name")

    # Final approver
    logic = settings.get("final_approver_logic", "specific_user")
    if logic == "by_department":
        dept_map = settings.get("final_approvers_by_department", {})
        approver_id = dept_map.get(user.get("department"))
    else:
        approver_id = settings.get("final_approver_user_id")

    # Fallback: admin_owner
    if not approver_id:
        if admin_users:
            out["final_approver_id"] = admin_users[0]["id"]
            out["final_approver_name"] = admin_users[0].get("name")
    else:
        approver = await users_col.find_one({"id": approver_id}, {"_id": 0, "id": 1, "name": 1})
        if approver:
            out["final_approver_name"] = approver.get("name")
        out["final_approver_id"] = approver_id

    # If no L1 (user is at top or has no reports_to), default to final or first admin
    if not out["l1_manager_id"]:
        if out["final_approver_id"]:
            out["l1_manager_id"] = out["final_approver_id"]
            out["l1_manager_name"] = out["final_approver_name"]
        elif admin_users:
            out["l1_manager_id"] = admin_users[0]["id"]
            out["l1_manager_name"] = admin_users[0].get("name")

    return out


async def notify_leave_stakeholders(
    event_type: str,
    req: dict,
    actor: dict,
    note: Optional[str] = None,
):
    """Dispatches real-time notifications to Employee, Reporting Manager, Admins, and HR Heads."""
    applicant_id = req["user_id"]
    manager_id = req.get("manager_id")
    applicant_name = req.get("user_name", "Employee")
    leave_type_name = req.get("leave_type_name", req.get("leave_type_key", "Leave"))
    date_range = f"{req.get('from_date')} to {req.get('to_date')}"
    days_str = f"{req.get('total_days', 1)} day(s)"
    is_emerg = req.get("is_emergency", False)
    emerg_tag = "🚨 [EMERGENCY] " if is_emerg else ""

    admin_users = await users_col.find(
        {"rbac_role": {"$in": ["admin_owner", "admin"]}, "status": "active"},
        {"_id": 0, "id": 1}
    ).to_list(50)
    hr_users = await users_col.find(
        {"rbac_role": {"$in": ["hr_head", "hr_admin"]}, "status": "active"},
        {"_id": 0, "id": 1}
    ).to_list(50)

    approver_ids = set()
    if manager_id and manager_id != applicant_id:
        approver_ids.add(manager_id)
    for u in admin_users:
        if u["id"] != applicant_id:
            approver_ids.add(u["id"])
    for u in hr_users:
        if u["id"] != applicant_id:
            approver_ids.add(u["id"])

    actor_name = actor.get("name", "Approver")
    actor_role = actor.get("role_label", "Manager/Admin")
    now = datetime.now(timezone.utc)

    if event_type == "applied":
        # Notify Employee
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": applicant_id,
            "title": f"{emerg_tag}Leave Application Submitted",
            "message": f"Your {leave_type_name} request for {date_range} ({days_str}) has been submitted and routed to Reporting Manager, Admin, and HR Head.",
            "type": "leave_applied",
            "entity_id": req["id"],
            "read": False,
            "created_at": now,
        })
        # Notify all approvers (RM, Admin, HR Head)
        for aid in approver_ids:
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": aid,
                "title": f"{emerg_tag}New Leave Request: {applicant_name}",
                "message": f"{applicant_name} applied for {leave_type_name} ({date_range}, {days_str}). Awaiting approval from RM, Admin, or HR Head.",
                "type": "leave_request",
                "entity_id": req["id"],
                "read": False,
                "created_at": now,
            })

    elif event_type == "approved":
        # Notify Employee
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": applicant_id,
            "title": f"{emerg_tag}Leave Request Approved",
            "message": f"Your {leave_type_name} leave ({date_range}) was approved by {actor_name} ({actor_role})." + (f" Note: {note}" if note else ""),
            "type": "leave_approved",
            "entity_id": req["id"],
            "read": False,
            "created_at": now,
        })
        # Notify other approvers
        for aid in approver_ids:
            if aid != actor.get("id"):
                await notifications_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "user_id": aid,
                    "title": f"{emerg_tag}Leave Approved: {applicant_name}",
                    "message": f"{applicant_name}'s {leave_type_name} leave ({date_range}) was approved by {actor_name} ({actor_role}).",
                    "type": "leave_approved",
                    "entity_id": req["id"],
                    "read": False,
                    "created_at": now,
                })

    elif event_type == "rejected":
        # Notify Employee
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": applicant_id,
            "title": "Leave Request Rejected",
            "message": f"Your {leave_type_name} leave ({date_range}) was rejected by {actor_name} ({actor_role}). Deducted balance has been refunded." + (f" Reason: {note}" if note else ""),
            "type": "leave_rejected",
            "entity_id": req["id"],
            "read": False,
            "created_at": now,
        })
        # Notify other approvers
        for aid in approver_ids:
            if aid != actor.get("id"):
                await notifications_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "user_id": aid,
                    "title": f"Leave Rejected: {applicant_name}",
                    "message": f"{applicant_name}'s {leave_type_name} leave ({date_range}) was rejected by {actor_name} ({actor_role}).",
                    "type": "leave_rejected",
                    "entity_id": req["id"],
                    "read": False,
                    "created_at": now,
                })

    elif event_type == "admin_override_reject":
        # Notify Employee
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": applicant_id,
            "title": "⚠️ Approved Leave Revoked by Admin",
            "message": f"Admin {actor_name} has revoked/rejected your previously approved {leave_type_name} leave ({date_range}). Days refunded." + (f" Reason: {note}" if note else ""),
            "type": "leave_revoked",
            "entity_id": req["id"],
            "read": False,
            "created_at": now,
        })
        for aid in approver_ids:
            if aid != actor.get("id"):
                await notifications_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "user_id": aid,
                    "title": f"Admin Override: Leave Revoked for {applicant_name}",
                    "message": f"Admin {actor_name} rejected approved leave for {applicant_name} ({date_range}) prior to leave start date.",
                    "type": "leave_revoked",
                    "entity_id": req["id"],
                    "read": False,
                    "created_at": now,
                })

    elif event_type == "cancelled":
        for aid in approver_ids:
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": aid,
                "title": f"Leave Request Cancelled: {applicant_name}",
                "message": f"{applicant_name} cancelled their leave application for {date_range}. Deducted balance was refunded.",
                "type": "leave_cancelled",
                "entity_id": req["id"],
                "read": False,
                "created_at": now,
            })


# ────────────────────────────────────────────────────────
# LWP auto-marking
# ────────────────────────────────────────────────────────
async def mark_lwp_for_date(user_id: str, d: date, reason: str = "no_approval") -> bool:
    """Idempotent — creates an LWP record + deducts. Returns True if newly applied."""
    date_str = d.strftime("%Y-%m-%d")
    existing = await lwp_records_col.find_one(
        {"user_id": user_id, "date": date_str}, {"_id": 0, "id": 1}
    )
    if existing:
        return False

    await lwp_records_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "date": date_str,
        "reason": reason,
        "regularization_status": "pending",
        "created_at": datetime.now(timezone.utc),
    })

    # Deduct as LWP (negative balance allowed)
    await deduct_leave_balance(
        user_id=user_id,
        leave_type_key="lwp",
        year=d.year,
        days=1,
        request_id=f"auto-lwp-{date_str}",
        reason=f"Auto-LWP for unapproved absence on {date_str}",
        triggered_by="system",
        month_key=date_str[:7],
    )

    # Notify
    settings = await get_settings()
    grace = int(settings.get("regularization_grace_days", 3))
    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "title": "Marked as LWP",
        "message": f"{date_str} marked as Loss of Pay (LWP) due to no approved leave. "
                   f"You can regularize within {grace} days with a valid reason.",
        "type": "lwp_marked",
        "read": False,
        "created_at": datetime.now(timezone.utc),
    })
    return True


async def has_approved_leave_on(user_id: str, d: date) -> bool:
    """Check if user has any approved leave covering date d."""
    date_str = d.strftime("%Y-%m-%d")
    found = await leave_requests_col.find_one({
        "user_id": user_id,
        "status": "approved",
        "from_date": {"$lte": date_str},
        "to_date": {"$gte": date_str},
    }, {"_id": 0, "id": 1})
    return found is not None


async def has_punched_on(user_id: str, d: date) -> bool:
    """Check if user has an attendance log on date d."""
    date_str = d.strftime("%Y-%m-%d")
    found = await attendance_logs_col.find_one(
        {"user_id": user_id, "date": date_str}, {"_id": 0, "id": 1}
    )
    return found is not None


# ────────────────────────────────────────────────────────
# Policy 6: Overtime Approval & Compensation (2x Wage vs Comp-Off)
# ────────────────────────────────────────────────────────
MANAGERIAL_SUPERVISORY_ROLES = {
    "manager", "reporting_manager", "team_lead", "hr_head", "hr_manager",
    "admin", "admin_owner", "super_admin", "director", "vp", "cxo",
}


def is_managerial_or_supervisory(user_doc: Optional[dict]) -> bool:
    """Returns True if user falls under managerial/supervisory category (receives comp-off instead of 2x wage)."""
    if not user_doc:
        return False
    if user_doc.get("is_managerial_or_supervisory") is True:
        return True
    if user_doc.get("is_managerial_or_supervisory") is False:
        return False
    role = str(user_doc.get("role") or "").strip().lower()
    rbac = str(user_doc.get("rbac_role") or "").strip().lower()
    designation = str(user_doc.get("designation") or "").strip().lower()
    if role in MANAGERIAL_SUPERVISORY_ROLES or rbac in MANAGERIAL_SUPERVISORY_ROLES:
        return True
    for kw in ("manager", "head", "lead", "director", "supervisor", "vp"):
        if kw in designation:
            return True
    return False


async def get_employee_hourly_wage_inr(user_id: str) -> float:
    """Compute normal hourly wage from active salary structure (monthly fixed_gross / (26 * 8))."""
    struct = await salary_structures_col.find_one(
        {"employee_id": user_id, "status": "active"},
        {"_id": 0},
        sort=[("effective_from", -1)],
    )
    if not struct:
        return 0.0
    comp = struct.get("components") or {}
    fixed_keys = (
        "basic", "da", "retaining_allowance", "hra", "conveyance",
        "medical_allowance", "special_allowance", "lta", "other_allowances",
    )
    monthly_gross = sum(float(comp.get(k, 0) or 0) for k in fixed_keys)
    for item in (comp.get("custom") or []):
        monthly_gross += float(item.get("amount", 0) or 0)
    if monthly_gross <= 0:
        monthly_gross = float(struct.get("monthly_gross", 0) or 0)
    if monthly_gross <= 0:
        return 0.0
    return round(monthly_gross / (26.0 * 8.0), 2)


async def credit_comp_off_for_overtime(
    user_id: str,
    overtime_req_id: str,
    hours: float,
    work_date: str,
    triggered_by: str = "system",
) -> dict:
    """Idempotently credit compensatory time off (days = round(hours/8, 2), min 0.25) for managerial OT."""
    det_req_id = f"ot-compoff-{overtime_req_id}"
    already = await leave_balance_history_col.find_one({"request_id": det_req_id}, {"_id": 0, "id": 1})
    if already:
        return {"credited": False, "already_credited": True, "days": 0.0}

    days_credit = round(max(0.25, min(1.5, float(hours or 0) / 8.0)), 2)
    year = int(work_date[:4])
    bal = await leave_balances_col.find_one(
        {"user_id": user_id, "leave_type_key": "comp_off", "year": year}, {"_id": 0}
    )
    if not bal:
        bal = {
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "leave_type_key": "comp_off",
            "leave_type_name": "Compensatory Off",
            "year": year,
            "annual_quota": 0,
            "opening": 0,
            "used": 0,
            "available": 0.0,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        await leave_balances_col.insert_one(bal)

    before = float(bal.get("available", 0) or 0)
    after = round(before + days_credit, 2)
    await leave_balances_col.update_one(
        {"id": bal["id"]},
        {"$set": {"available": after, "updated_at": datetime.now(timezone.utc)}},
    )
    await leave_balance_history_col.insert_one({
        "id": str(uuid.uuid4()),
        "request_id": det_req_id,
        "user_id": user_id,
        "date": datetime.now(timezone.utc),
        "leave_type_key": "comp_off",
        "change_type": "overtime_comp_off_credit",
        "delta": days_credit,
        "balance_before": before,
        "balance_after": after,
        "reason": f"Compensatory Time Off for approved overtime on {work_date} ({hours}h)",
        "triggered_by": triggered_by,
        "created_at": datetime.now(timezone.utc),
    })
    return {"credited": True, "already_credited": False, "days": days_credit, "balance_after": after}


async def evaluate_approved_overtime_for_date(
    user_doc: dict,
    date_str: str,
    raw_overtime_minutes: int,
    settings: Optional[dict] = None,
) -> dict:
    """Match actual extra minutes worked against prior approved overtime requests.
    Prevents unapproved overtime from becoming payable overtime.
    """
    cfg = settings or await get_settings()
    requires_prior = cfg.get("overtime_requires_prior_approval", True) is not False
    multiplier = float(cfg.get("overtime_rate_multiplier", 2.0) or 2.0)
    raw_ot = max(0, int(raw_overtime_minutes or 0))
    user_id = user_doc["id"]

    approved_req = await overtime_requests_col.find_one(
        {"user_id": user_id, "date": date_str, "status": "approved"},
        {"_id": 0},
    )
    if requires_prior and not approved_req:
        return {
            "has_prior_approval": False,
            "approved_request_id": None,
            "approved_overtime_minutes": 0,
            "payable_overtime_minutes": 0,
            "payable_overtime_hours": 0.0,
            "unapproved_overtime_minutes": raw_ot,
            "compensation_type": "comp_off" if is_managerial_or_supervisory(user_doc) else "double_pay",
            "overtime_amount_inr": 0,
            "rate_multiplier": multiplier,
        }

    req_mins = int(round(float(approved_req.get("expected_hours", 0) or 0) * 60)) if approved_req else raw_ot
    eligible_mins = min(raw_ot, req_mins) if (approved_req and raw_ot > 0) else 0
    eligible_hours = round(eligible_mins / 60.0, 2)
    is_mgr = is_managerial_or_supervisory(user_doc)
    comp_type = "comp_off" if is_mgr else "double_pay"
    hourly_wage = await get_employee_hourly_wage_inr(user_id) if not is_mgr else 0.0
    ot_amount_inr = int(round(eligible_hours * hourly_wage * multiplier)) if (not is_mgr and eligible_hours > 0) else 0

    if approved_req:
        await overtime_requests_col.update_one(
            {"id": approved_req["id"]},
            {
                "$set": {
                    "actual_worked_overtime_minutes": raw_ot,
                    "payable_overtime_minutes": eligible_mins,
                    "payable_overtime_hours": eligible_hours,
                    "compensation_type": comp_type,
                    "hourly_wage_inr": hourly_wage,
                    "rate_multiplier": multiplier if not is_mgr else 1.0,
                    "overtime_amount_inr": ot_amount_inr,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
        if is_mgr and eligible_hours > 0:
            await credit_comp_off_for_overtime(
                user_id=user_id,
                overtime_req_id=approved_req["id"],
                hours=eligible_hours,
                work_date=date_str,
            )

    return {
        "has_prior_approval": bool(approved_req),
        "approved_request_id": approved_req["id"] if approved_req else None,
        "approved_overtime_minutes": eligible_mins,
        "payable_overtime_minutes": eligible_mins,
        "payable_overtime_hours": eligible_hours,
        "unapproved_overtime_minutes": max(0, raw_ot - eligible_mins),
        "compensation_type": comp_type,
        "overtime_amount_inr": ot_amount_inr,
        "rate_multiplier": multiplier if not is_mgr else 1.0,
    }


# ────────────────────────────────────────────────────────
# Policy 6: Hybrid Work / Work From Home Helpers
# ────────────────────────────────────────────────────────
def is_user_eligible_for_regular_wfh(user_doc: dict, settings: Optional[dict] = None) -> dict:
    """Checks if user's department/role or explicit override is eligible for regular WFH."""
    cfg = settings or {}
    if user_doc.get("wfh_eligible") is True:
        return {"eligible": True, "reason": "Explicitly enabled for employee"}
    if user_doc.get("wfh_eligible") is False:
        return {"eligible": False, "reason": "Disabled for employee by HR"}

    dept = str(user_doc.get("department") or "").strip().lower()
    role = str(user_doc.get("role") or "").strip().lower()
    eligible_depts = [
        str(d).strip().lower()
        for d in (cfg.get("wfh_eligible_departments") or [
            "it", "it_systems", "it & systems", "marketing",
            "accounts", "accounts_finance", "accounts & finance", "accounts reporting",
        ])
    ]
    dept_norm = dept.replace("&", "and").replace(" ", "_")
    for cand in eligible_depts:
        cand_norm = cand.replace("&", "and").replace(" ", "_")
        if dept == cand or dept_norm == cand_norm or cand in dept or (dept and dept in cand):
            return {"eligible": True, "reason": f"Department '{user_doc.get('department')}' is WFH-eligible"}
    if role in ("it", "marketing", "accounts", "accountant"):
        return {"eligible": True, "reason": f"Role '{user_doc.get('role')}' is WFH-eligible"}
    return {
        "eligible": False,
        "reason": f"Regular WFH is restricted to HR-approved departments ({', '.join(eligible_depts[:4])}); emergency same-day WFH can still be requested with Reporting Manager approval.",
    }


async def get_wfh_monthly_usage(user_id: str, year_month: Optional[str] = None, settings: Optional[dict] = None) -> dict:
    """Returns separate counts for regular vs emergency WFH in YYYY-MM and remaining monthly regular quota (max 4)."""
    ym = year_month or year_month_str()
    cfg = settings or await get_settings()
    monthly_limit = int(cfg.get("wfh_monthly_limit_days", 4) or 4)

    regular_approved = 0
    regular_pending = 0
    emergency_approved = 0
    emergency_pending = 0
    approved_dates = set()

    async for r in wfh_requests_col.find(
        {"user_id": user_id, "year_month": ym, "status": {"$in": ["approved", "pending"]}},
        {"_id": 0},
    ):
        days = int(r.get("total_days", 1) or 1)
        wtype = r.get("wfh_type", "regular")
        st = r.get("status")
        if wtype == "emergency":
            if st == "approved":
                emergency_approved += days
                for dt_s in (r.get("dates") or [r.get("from_date")]):
                    if dt_s:
                        approved_dates.add(dt_s)
            else:
                emergency_pending += days
        else:
            if st == "approved":
                regular_approved += days
                for dt_s in (r.get("dates") or [r.get("from_date")]):
                    if dt_s:
                        approved_dates.add(dt_s)
            else:
                regular_pending += days

    return {
        "year_month": ym,
        "monthly_limit": monthly_limit,
        "regular_approved_days": regular_approved,
        "regular_pending_days": regular_pending,
        "regular_remaining_days": max(0, monthly_limit - regular_approved),
        "emergency_approved_days": emergency_approved,
        "emergency_pending_days": emergency_pending,
        "total_approved_days": regular_approved + emergency_approved,
        "approved_dates": sorted(approved_dates),
    }


# ────────────────────────────────────────────────────────
# Policy 6: Flexi-Time Validation & Team Coverage
# ────────────────────────────────────────────────────────
def validate_flexi_time_window(
    requested_start_time: str,
    settings: Optional[dict] = None,
) -> dict:
    """Validate requested start time (8:30-10:30), calculate end time (+8h work +1h meal = +9h),
    and verify core working hours (10:30 AM - 5:30 PM) are covered.
    """
    cfg = settings or {}
    min_start = str(cfg.get("flexi_time_min_start", "08:30"))
    max_start = str(cfg.get("flexi_time_max_start", "10:30"))
    core_start = str(cfg.get("flexi_core_start", "10:30"))
    core_end = str(cfg.get("flexi_core_end", "17:30"))
    work_hrs = float(cfg.get("min_work_hours", 8.0) or 8.0)
    meal_mins = int(cfg.get("meal_break_minutes", 60) or 60)

    def _to_mins(t: str) -> int:
        hh, mm = map(int, str(t).strip().split(":"))
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError("Invalid HH:MM")
        return hh * 60 + mm

    s_min = _to_mins(requested_start_time)
    lo_min = _to_mins(min_start)
    hi_min = _to_mins(max_start)
    c_start = _to_mins(core_start)
    c_end = _to_mins(core_end)

    span_mins = int(round(work_hrs * 60)) + meal_mins
    e_min = s_min + span_mins
    calc_end_str = f"{(e_min // 60) % 24:02d}:{e_min % 60:02d}"

    errors = []
    if s_min < lo_min or s_min > hi_min:
        errors.append(f"Requested start time must be between {min_start} and {max_start}.")
    core_covered = (s_min <= c_start) and (e_min >= c_end)
    if not core_covered:
        errors.append(f"Core working hours ({core_start} - {core_end}) must be fully covered.")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "requested_start_time": f"{s_min // 60:02d}:{s_min % 60:02d}",
        "calculated_end_time": calc_end_str,
        "work_hours": work_hrs,
        "meal_break_hours": round(meal_mins / 60.0, 2),
        "total_span_minutes": span_mins,
        "core_hours_covered": core_covered,
        "core_window": f"{core_start} - {core_end}",
    }


async def check_team_client_coverage(
    user_doc: dict,
    effective_from: str,
    effective_to: str,
    settings: Optional[dict] = None,
) -> dict:
    """Checks department teammates with overlapping approved/pending flexi-time to guard client coverage."""
    cfg = settings or await get_settings()
    min_cov_pct = float(cfg.get("flexi_min_team_coverage_pct", 50) or 50)
    dept = (user_doc.get("department") or "").strip()
    if not dept:
        return {"team_size": 1, "flexi_count": 0, "standard_coverage_pct": 100.0, "coverage_ok": True, "warning": None}

    teammates = await users_col.find(
        {"user_type": "internal", "status": "active", "department": {"$regex": f"^{dept}$", "$options": "i"}},
        {"_id": 0, "id": 1},
    ).to_list(200)
    team_ids = [t["id"] for t in teammates if t.get("id") and t["id"] != user_doc.get("id")]
    team_size = len(team_ids) + 1
    overlapping = 0
    if team_ids:
        overlapping = await flexi_time_requests_col.count_documents({
            "user_id": {"$in": team_ids},
            "status": {"$in": ["approved", "pending"]},
            "effective_from": {"$lte": effective_to},
            "effective_to": {"$gte": effective_from},
        })
    remaining_standard = max(0, team_size - (overlapping + 1))
    cov_pct = round((remaining_standard / team_size) * 100.0, 1) if team_size > 0 else 100.0
    coverage_ok = team_size <= 1 or cov_pct >= min_cov_pct
    warning = None if coverage_ok else (
        f"Team client coverage on standard schedule would drop to {cov_pct}% ({remaining_standard}/{team_size} remaining, minimum {min_cov_pct}%)."
    )
    return {
        "department": dept,
        "team_size": team_size,
        "other_flexi_members": overlapping,
        "standard_coverage_pct": cov_pct,
        "min_required_coverage_pct": min_cov_pct,
        "coverage_ok": coverage_ok,
        "warning": warning,
    }


# ────────────────────────────────────────────────────────
# Policy 6: Auto Punch-Out (11:00 PM IST) & Missed Check-Out Guard
# ────────────────────────────────────────────────────────
def _parse_auto_punch_out_time(raw_time: Optional[str]) -> Tuple[int, int, str, str]:
    """Parse HH:MM string (default 23:00) into (hour, minute, readable_label, source_key)."""
    h, m = 23, 0
    if raw_time:
        try:
            parts = str(raw_time).strip().split(":")
            cand_h = int(parts[0])
            cand_m = int(parts[1]) if len(parts) > 1 else 0
            if 0 <= cand_h <= 23 and 0 <= cand_m <= 59:
                h, m = cand_h, cand_m
        except Exception:
            pass
    t_obj = time(h, m, 0)
    readable = t_obj.strftime("%I:%M %p").lstrip("0")
    hour_12 = h % 12 or 12
    ampm = "am" if h < 12 else "pm"
    source_key = f"auto_{hour_12}{ampm}" if m == 0 else f"auto_{h:02d}{m:02d}"
    return h, m, readable, source_key


async def auto_punch_out_unclosed_shifts(
    user_id: Optional[str] = None,
    target_date: Optional[str] = None,
    force: bool = False,
) -> dict:
    """Automatically punch out employees who did not manually punch out by 11:00 PM IST (23:00).

    Safety guarantee:
    - When called without target_date before the daily cutoff (11:00 PM IST) and force=False,
      ONLY past-date unclosed shifts (date < today) are auto-closed. Currently active shifts
      for today are NEVER disturbed.
    - At or after 11:00 PM IST (or when force=True), today's unclosed shifts are also closed.
    """
    now_local = now_ist()
    today_str = now_local.strftime("%Y-%m-%d")

    settings = await get_settings()
    cutoff_h, cutoff_m, cutoff_label, source_key = _parse_auto_punch_out_time(
        settings.get("auto_punch_out_time") or DEFAULT_AUTO_PUNCH_OUT_TIME
    )
    past_cutoff_today = (now_local.hour, now_local.minute) >= (cutoff_h, cutoff_m)

    if target_date:
        if not force and target_date == today_str and not past_cutoff_today:
            return {"auto_punched_out": 0, "skipped_before_cutoff": True, "date": target_date}
        date_filter = target_date
    else:
        # Always catch up any unclosed past-date shifts (date < today).
        # Only include today once 10:00 PM IST is reached (or explicitly forced).
        date_filter = {"$lte": today_str} if (force or past_cutoff_today) else {"$lt": today_str}

    query = {
        "date": date_filter,
        "punch_in_at": {"$ne": None},
        "punch_out_at": None,
        "missed_punch_out": {"$ne": True},
    }
    if user_id:
        query["user_id"] = user_id

    exclude_meal = settings.get("exclude_meal_break_from_work_hours", True) is not False
    configured_meal = int(settings.get("meal_break_minutes", 60) or 60)
    ot_grace = int(settings.get("overtime_grace_minutes", 0) or 0)
    ot_enabled = settings.get("overtime_enabled", True) is not False

    try:
        from core.attendance_activity_service import (
            compute_activity_summary,
            generate_rule_based_ai_insights,
            get_activity_meta,
            fmt_mins_to_str,
        )
    except Exception:
        compute_activity_summary = None
        generate_rule_based_ai_insights = None
        get_activity_meta = None
        fmt_mins_to_str = lambda m: f"{m // 60}h {m % 60}m"

    from core.database import db as _db
    activity_audit_col = _db["attendance_activity_logs"]

    count = 0
    punched_user_ids = []
    closed_dates = set()

    async for lg in attendance_logs_col.find(query, {"_id": 0}):
        u_id = lg["user_id"]
        lg_date_str = lg.get("date")
        punch_in_raw = lg.get("punch_in_at")
        if not punch_in_raw or not lg_date_str:
            continue
        try:
            shift_date = date.fromisoformat(lg_date_str)
            punch_in_at = datetime.fromisoformat(punch_in_raw)
            if punch_in_at.tzinfo is None:
                punch_in_at = punch_in_at.replace(tzinfo=IST_TIMEZONE)
        except Exception:
            continue

        user_doc = await users_col.find_one({"id": u_id}, {"_id": 0, "password": 0}) or {"id": u_id}
        active_shift = await get_employee_active_shift(u_id, shift_date)
        min_span = get_shift_inclusive_hours(active_shift, settings)

        cutoff_dt = datetime.combine(shift_date, time(cutoff_h, cutoff_m, 0), tzinfo=IST_TIMEZONE)
        effective_out_dt = cutoff_dt if cutoff_dt >= punch_in_at else punch_in_at

        shift_end_str = active_shift.get("end_time") or settings.get("office_end_time") or "19:00"
        try:
            sh_h, sh_m = map(int, str(shift_end_str).split(":")[:2])
            shift_end_dt = datetime.combine(shift_date, time(sh_h, sh_m, 0), tzinfo=IST_TIMEZONE)
        except Exception:
            shift_end_dt = datetime.combine(shift_date, time(19, 0, 0), tzinfo=IST_TIMEZONE)
            shift_end_str = "19:00"

        if shift_end_dt >= punch_in_at and shift_end_dt <= effective_out_dt:
            calc_end_dt = shift_end_dt
            calc_rule = f"Capped at Shift End ({shift_end_str}) — Auto {cutoff_label} IST pending regularization"
        else:
            calc_end_dt = effective_out_dt
            calc_rule = f"Auto {cutoff_label} IST cutoff (punch-in after Shift End)"

        gross_minutes = max(0, int((calc_end_dt - punch_in_at).total_seconds() // 60))

        # Close open activity timeline interval at calc_end_dt before calculating net working minutes
        curr_act = lg.get("current_activity", "working")
        curr_started = lg.get("current_activity_started_at") or lg.get("punch_in_at")
        timeline = list(lg.get("activity_timeline") or [])
        last_duration_mins = 0
        if curr_act and curr_act != "punched_out" and curr_started:
            try:
                started_dt = datetime.fromisoformat(curr_started)
                if started_dt.tzinfo is None:
                    started_dt = started_dt.replace(tzinfo=IST_TIMEZONE)
                last_duration_mins = max(0, int((calc_end_dt - started_dt).total_seconds() // 60))
                act_label = get_activity_meta(curr_act).get("label", curr_act) if get_activity_meta else curr_act
                timeline.append({
                    "activity": curr_act,
                    "label": act_label,
                    "started_at": curr_started,
                    "ended_at": calc_end_dt.isoformat(),
                    "duration_minutes": last_duration_mins,
                    "notes": f"Auto punched out at {cutoff_label} IST ({calc_rule})",
                    "ip_address": lg.get("punch_in_ip"),
                })
            except Exception:
                pass

        summary = compute_activity_summary(timeline, "punched_out", None, calc_end_dt) if compute_activity_summary else {}
        net_info = compute_net_working_minutes(
            gross_minutes,
            meal_break_minutes=configured_meal,
            exclude_meal_break=exclude_meal,
            actual_break_minutes=summary.get("total_break_minutes", 0) if summary else 0,
            personal_work_minutes=summary.get("personal_work_minutes", 0) if summary else 0,
        )
        total_minutes = net_info["net_minutes"]
        meal_break_minutes = net_info["meal_break_minutes"]

        ot_info = compute_daily_overtime(
            total_minutes,
            daily_target_hours=min_span,
            grace_minutes=ot_grace,
            overtime_enabled=ot_enabled,
        )
        ot_approval = await evaluate_approved_overtime_for_date(
            user_doc,
            lg_date_str,
            ot_info["overtime_minutes"],
            settings=settings,
        )
        status_info = classify_attendance_status(
            total_minutes,
            gross_minutes,
            daily_target_minutes=ot_info["daily_target_minutes"],
            force_half_day=bool(lg.get("late_marked_half_day")),
        )
        status = status_info["status"]

        ai_insights = None
        if generate_rule_based_ai_insights and summary:
            try:
                ai_insights = generate_rule_based_ai_insights(
                    user_name=user_doc.get("name", "Employee"),
                    department=user_doc.get("department", "General"),
                    summary=summary,
                    is_late=lg.get("is_late", False),
                    late_by_min=lg.get("late_by_minutes", 0),
                    switches_count=len(timeline),
                )
            except Exception:
                pass

        upd = {
            "punch_out_at": effective_out_dt.isoformat(),
            "original_punch_out_at": effective_out_dt.isoformat(),
            "original_auto_punched_out": True,
            "auto_punched_out": True,
            "auto_punch_out_reason": f"Auto punched out at {cutoff_label} IST · Hours calculated up to Shift End ({shift_end_str})",
            "punch_out_source": source_key,
            "calculated_until_at": calc_end_dt.isoformat(),
            "calculated_time_rule": calc_rule,
            "notes_out": f"Automatically punched out at {cutoff_label} IST ({calc_rule})",
            "gross_minutes": gross_minutes,
            "meal_break_minutes": meal_break_minutes,
            "actual_break_minutes": net_info["actual_break_minutes"],
            "excess_break_minutes": net_info["excess_break_minutes"],
            "personal_work_minutes": net_info["personal_work_minutes"],
            "extra_required_minutes": net_info["extra_required_minutes"],
            "total_minutes": total_minutes,
            "daily_target_minutes": ot_info["daily_target_minutes"],
            "short_hours": status_info["short_hours"],
            "is_half_day": status_info["is_half_day"],
            "attendance_day_value": status_info["attendance_day_value"],
            "overtime_minutes": ot_info["overtime_minutes"],
            "overtime_hours": ot_info["overtime_hours"],
            "overtime_str": ot_info["overtime_str"],
            "is_overtime": ot_info["is_overtime"],
            "has_approved_overtime": ot_approval["has_prior_approval"],
            "approved_overtime_request_id": ot_approval["approved_request_id"],
            "approved_overtime_minutes": ot_approval["approved_overtime_minutes"],
            "payable_overtime_minutes": ot_approval["payable_overtime_minutes"],
            "payable_overtime_hours": ot_approval["payable_overtime_hours"],
            "unapproved_overtime_minutes": ot_approval["unapproved_overtime_minutes"],
            "overtime_compensation_type": ot_approval["compensation_type"],
            "overtime_amount_inr": ot_approval["overtime_amount_inr"],
            "status": status,
            "mfa_verified": False,
            "current_activity": "punched_out",
            "current_activity_started_at": None,
            "activity_timeline": timeline,
            "activity_summary": summary,
            "updated_at": datetime.now(timezone.utc),
        }
        if ai_insights is not None:
            upd["ai_efficiency"] = ai_insights

        res = await attendance_logs_col.update_one(
            {"id": lg["id"], "punch_out_at": None},
            {"$set": upd},
        )
        if not res.modified_count:
            continue

        # Never disturb MFA/TOTP session of an employee who is currently punched in today
        should_reset_totp = True
        if lg_date_str < today_str:
            active_today = await attendance_logs_col.find_one(
                {"user_id": u_id, "date": today_str, "punch_in_at": {"$ne": None}, "punch_out_at": None},
                {"_id": 1},
            )
            if active_today:
                should_reset_totp = False

        if should_reset_totp:
            await users_col.update_one(
                {"id": u_id},
                {"$set": {"totp_verified_session": False}},
            )
        try:
            await activity_audit_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": u_id,
                "user_name": user_doc.get("name"),
                "employee_id": user_doc.get("employee_id"),
                "department": user_doc.get("department"),
                "designation": user_doc.get("designation") or user_doc.get("role"),
                "date": lg_date_str,
                "timestamp": effective_out_dt.isoformat(),
                "readable_time": effective_out_dt.strftime("%I:%M %p"),
                "readable_date_time": effective_out_dt.strftime("%d %b %Y, %I:%M %p"),
                "previous_activity": curr_act,
                "previous_duration_minutes": last_duration_mins,
                "previous_duration_str": fmt_mins_to_str(last_duration_mins),
                "new_activity": "punched_out",
                "new_activity_label": f"Auto Punched Out ({cutoff_label})",
                "action": "auto_punch_out",
                "notes": f"Automatically punched out at {cutoff_label} IST ({calc_rule})",
                "system_punch_out_at": effective_out_dt.isoformat(),
                "calculated_until_at": calc_end_dt.isoformat(),
                "calculated_time_rule": calc_rule,
                "source": f"auto_scheduler_{source_key}",
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass
        try:
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": u_id,
                "title": f"Auto Punch-Out Completed ({cutoff_label})",
                "message": (
                    f"You did not punch out manually on {lg_date_str}, so the system automatically punched you out at {cutoff_label} IST "
                    f"(hours counted up to Shift End {shift_end_str}). Submit Attendance Regularization if you want to report your real punch-out time."
                ),
                "type": "auto_punch_out",
                "read": False,
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass
        try:
            await _db["audit_logs"].insert_one({
                "id": str(uuid.uuid4()),
                "user_id": u_id,
                "action": f"auto_punch_out_{source_key}",
                "entity_type": "attendance",
                "entity_id": lg["id"],
                "details": {
                    "date": lg_date_str,
                    "punch_out_at": effective_out_dt.isoformat(),
                    "calculated_until_at": calc_end_dt.isoformat(),
                    "calculated_time_rule": calc_rule,
                    "total_minutes": total_minutes,
                },
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass
        count += 1
        punched_user_ids.append(u_id)
        closed_dates.add(lg_date_str)

    return {
        "auto_punched_out": count,
        "date": target_date or today_str,
        "closed_dates": sorted(closed_dates),
        "cutoff_time": f"{cutoff_h:02d}:{cutoff_m:02d}",
        "user_ids": punched_user_ids,
        "reconciled_shift_cap": await reconcile_uncapped_auto_punch_outs(user_id=user_id, target_date=target_date),
    }


async def reconcile_uncapped_auto_punch_outs(
    user_id: Optional[str] = None,
    target_date: Optional[str] = None,
) -> int:
    """Backfill Shift-End cap onto any older auto_punched_out record missing calculated_until_at."""
    q: Dict[str, Any] = {
        "auto_punched_out": True,
        "punch_out_regularized": {"$ne": True},
        "calculated_until_at": None,
    }
    if user_id:
        q["user_id"] = user_id
    if target_date:
        q["date"] = target_date

    existing_count = await attendance_logs_col.count_documents(q)
    if existing_count == 0:
        return 0

    settings = await get_settings()
    exclude_meal = settings.get("exclude_meal_break_from_work_hours", True) is not False
    configured_meal = int(settings.get("meal_break_minutes", 60) or 60)
    ot_grace = int(settings.get("overtime_grace_minutes", 0) or 0)
    ot_enabled = settings.get("overtime_enabled", True) is not False

    from core.database import db as _db
    fixed = 0
    async for lg in attendance_logs_col.find(q, {"_id": 0}):
        u_id = lg.get("user_id")
        lg_date_str = lg.get("date")
        pin_raw = lg.get("punch_in_at")
        pout_raw = lg.get("punch_out_at")
        if not u_id or not lg_date_str or not pin_raw or not pout_raw:
            continue
        try:
            shift_date = date.fromisoformat(lg_date_str)
            punch_in_at = datetime.fromisoformat(pin_raw)
            if punch_in_at.tzinfo is None:
                punch_in_at = punch_in_at.replace(tzinfo=IST_TIMEZONE)
            out_dt = datetime.fromisoformat(pout_raw)
            if out_dt.tzinfo is None:
                out_dt = out_dt.replace(tzinfo=IST_TIMEZONE)
        except Exception:
            continue

        user_doc = await users_col.find_one({"id": u_id}, {"_id": 0, "password": 0}) or {"id": u_id}
        active_shift = await get_employee_active_shift(u_id, shift_date)
        min_span = get_shift_inclusive_hours(active_shift, settings)
        shift_end_str = active_shift.get("end_time") or settings.get("office_end_time") or "19:00"
        try:
            sh_h, sh_m = map(int, str(shift_end_str).split(":")[:2])
            shift_end_dt = datetime.combine(shift_date, time(sh_h, sh_m, 0), tzinfo=IST_TIMEZONE)
        except Exception:
            shift_end_dt = datetime.combine(shift_date, time(19, 0, 0), tzinfo=IST_TIMEZONE)
            shift_end_str = "19:00"

        if shift_end_dt >= punch_in_at and shift_end_dt <= out_dt:
            calc_end_dt = shift_end_dt
            calc_rule = f"Capped at Shift End ({shift_end_str}) — Auto 11:00 PM pending regularization"
        else:
            calc_end_dt = out_dt
            calc_rule = "Auto 11:00 PM cutoff (punch-in after Shift End)"

        gross_minutes = max(0, int((calc_end_dt - punch_in_at).total_seconds() // 60))
        net_info = compute_net_working_minutes(
            gross_minutes,
            meal_break_minutes=configured_meal,
            exclude_meal_break=exclude_meal,
            actual_break_minutes=int(lg.get("actual_break_minutes") or 0),
            personal_work_minutes=int(lg.get("personal_work_minutes") or 0),
        )
        total_minutes = net_info["net_minutes"]
        ot_info = compute_daily_overtime(
            total_minutes,
            daily_target_hours=min_span,
            grace_minutes=ot_grace,
            overtime_enabled=ot_enabled,
        )
        ot_approval = await evaluate_approved_overtime_for_date(
            user_doc, lg_date_str, ot_info["overtime_minutes"], settings=settings
        )
        status_info = classify_attendance_status(
            total_minutes,
            gross_minutes,
            daily_target_minutes=ot_info["daily_target_minutes"],
            force_half_day=bool(lg.get("late_marked_half_day")),
        )
        status = status_info["status"]

        res = await attendance_logs_col.update_one(
            {"id": lg["id"], "calculated_until_at": None, "punch_out_regularized": {"$ne": True}},
            {"$set": {
                "original_punch_out_at": lg.get("original_punch_out_at") or pout_raw,
                "original_auto_punched_out": True,
                "auto_punch_out_reason": f"Auto punched out at 11:00 PM IST · Hours calculated up to Shift End ({shift_end_str})",
                "calculated_until_at": calc_end_dt.isoformat(),
                "calculated_time_rule": calc_rule,
                "gross_minutes": gross_minutes,
                "meal_break_minutes": net_info["meal_break_minutes"],
                "total_minutes": total_minutes,
                "short_hours": status_info["short_hours"],
                "is_half_day": status_info["is_half_day"],
                "attendance_day_value": status_info["attendance_day_value"],
                "overtime_minutes": ot_info["overtime_minutes"],
                "overtime_hours": ot_info["overtime_hours"],
                "overtime_str": ot_info["overtime_str"],
                "is_overtime": ot_info["is_overtime"],
                "payable_overtime_minutes": ot_approval["payable_overtime_minutes"],
                "payable_overtime_hours": ot_approval["payable_overtime_hours"],
                "unapproved_overtime_minutes": ot_approval["unapproved_overtime_minutes"],
                "status": status,
                "updated_at": datetime.now(timezone.utc),
            }},
        )
        if res.modified_count:
            fixed += 1
            try:
                await _db["audit_logs"].insert_one({
                    "id": str(uuid.uuid4()),
                    "user_id": u_id,
                    "action": "auto_punch_out_shift_cap_reconciled",
                    "entity_type": "attendance",
                    "entity_id": lg["id"],
                    "details": {
                        "date": lg_date_str,
                        "original_punch_out_at": pout_raw,
                        "calculated_until_at": calc_end_dt.isoformat(),
                        "calculated_time_rule": calc_rule,
                        "previous_total_minutes": lg.get("total_minutes"),
                        "capped_total_minutes": total_minutes,
                    },
                    "created_at": datetime.now(timezone.utc),
                })
            except Exception:
                pass
    return fixed


async def flag_missed_checkouts(user_id: Optional[str] = None) -> dict:
    """Flag past-date unclosed punch-ins so forgotten check-outs never inflate hours or overtime."""
    today_s = today_ist_str()
    query = {
        "date": {"$lt": today_s},
        "punch_in_at": {"$ne": None},
        "punch_out_at": None,
        "missed_punch_out": {"$ne": True},
    }
    if user_id:
        query["user_id"] = user_id

    flagged = 0
    async for lg in attendance_logs_col.find(query, {"_id": 0}):
        await attendance_logs_col.update_one(
            {"id": lg["id"]},
            {
                "$set": {
                    "missed_punch_out": True,
                    "status": "incomplete",
                    "total_minutes": 0,
                    "gross_minutes": 0,
                    "overtime_minutes": 0,
                    "payable_overtime_minutes": 0,
                    "is_overtime": False,
                    "short_hours": True,
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": lg["user_id"],
            "title": "Missed Check-Out Flagged",
            "message": f"You did not punch out on {lg['date']}. Working hours were not credited; please submit an attendance regularization request.",
            "type": "missed_checkout",
            "read": False,
            "created_at": datetime.now(timezone.utc),
        })
        flagged += 1
    return {"flagged": flagged}


async def scan_unauthorised_absences(lookback_days: int = 21) -> dict:
    """Detect employees absent for > 3 consecutive working days without approved leave/WFH/info.
    Creates HR review alert without auto-marking misconduct.
    """
    settings = await get_settings()
    threshold = int(settings.get("unauthorised_absence_threshold_days", 3) or 3)
    today = now_ist().date()
    start_d = today - timedelta(days=max(7, lookback_days))
    end_d = today - timedelta(days=1)

    holiday_dates = set(await get_holiday_dates(today.year))
    if start_d.year != today.year:
        holiday_dates |= set(await get_holiday_dates(start_d.year))

    dept_policies = settings.get("department_saturday_policies", {})
    weekly_off = settings.get("weekly_off_days", [6])

    hr_admins = await users_col.find(
        {"user_type": "internal", "status": "active", "$or": [
            {"role": {"$in": ["admin", "hr", "hr_head", "hr_manager", "super_admin"]}},
            {"rbac_role": {"$in": ["admin_owner", "hr_head", "hr_manager", "admin", "super_admin"]}},
        ]},
        {"_id": 0, "id": 1},
    ).to_list(50)
    hr_ids = [h["id"] for h in hr_admins if h.get("id")]

    alerts_created = 0
    alerts_updated = 0
    scanned_users = 0

    async for u in users_col.find(
        {"user_type": "internal", "status": "active"},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1, "department": 1, "reports_to": 1, "emergency_contact": 1, "phone": 1},
    ):
        scanned_users += 1
        uid = u["id"]
        dept = u.get("department")
        start_s = start_d.strftime("%Y-%m-%d")
        end_s = end_d.strftime("%Y-%m-%d")

        punched = set()
        async for lg in attendance_logs_col.find(
            {"user_id": uid, "date": {"$gte": start_s, "$lte": end_s}},
            {"_id": 0, "date": 1},
        ):
            if lg.get("date"):
                punched.add(lg["date"])

        leave_covered = set()
        async for lr in leave_requests_col.find(
            {"user_id": uid, "status": {"$in": ["approved", "pending", "pending_l1", "pending_final"]}, "from_date": {"$lte": end_s}, "to_date": {"$gte": start_s}},
            {"_id": 0, "from_date": 1, "to_date": 1},
        ):
            try:
                cur = parse_date(lr["from_date"])
                to_dt = parse_date(lr["to_date"])
                while cur <= to_dt:
                    leave_covered.add(cur.strftime("%Y-%m-%d"))
                    cur += timedelta(days=1)
            except Exception:
                pass

        wfh_covered = set()
        async for wr in wfh_requests_col.find(
            {"user_id": uid, "status": "approved", "from_date": {"$lte": end_s}, "to_date": {"$gte": start_s}},
            {"_id": 0, "dates": 1, "from_date": 1, "to_date": 1},
        ):
            for ds in (wr.get("dates") or []):
                wfh_covered.add(ds)

        reg_covered = set()
        async for rg in attendance_regularizations_col.find(
            {"user_id": uid, "status": {"$in": ["approved", "pending"]}, "date": {"$gte": start_s, "$lte": end_s}},
            {"_id": 0, "date": 1},
        ):
            if rg.get("date"):
                reg_covered.add(rg["date"])

        streak = []
        d_cur = start_d
        all_streaks = []
        while d_cur <= end_d:
            ds = d_cur.strftime("%Y-%m-%d")
            is_wo = is_weekly_off(d_cur, weekly_off, dept, dept_policies)
            is_hol = ds in holiday_dates
            if not is_wo and not is_hol:
                if ds in punched or ds in leave_covered or ds in wfh_covered or ds in reg_covered:
                    if len(streak) > threshold:
                        all_streaks.append(list(streak))
                    streak = []
                else:
                    streak.append(ds)
            d_cur += timedelta(days=1)
        if len(streak) > threshold:
            all_streaks.append(list(streak))

        for st_dates in all_streaks:
            s_start = st_dates[0]
            s_end = st_dates[-1]
            existing_alert = await unauthorised_absence_alerts_col.find_one(
                {"user_id": uid, "streak_start_date": s_start}, {"_id": 0}
            )
            if existing_alert:
                if existing_alert.get("streak_end_date") != s_end or existing_alert.get("consecutive_working_days") != len(st_dates):
                    await unauthorised_absence_alerts_col.update_one(
                        {"id": existing_alert["id"]},
                        {"$set": {
                            "streak_end_date": s_end,
                            "absent_dates": st_dates,
                            "consecutive_working_days": len(st_dates),
                            "updated_at": datetime.now(timezone.utc),
                        }},
                    )
                    alerts_updated += 1
            else:
                alert_id = str(uuid.uuid4())
                await unauthorised_absence_alerts_col.insert_one({
                    "id": alert_id,
                    "user_id": uid,
                    "user_name": u.get("name"),
                    "employee_id": u.get("employee_id"),
                    "department": dept,
                    "email": u.get("email"),
                    "phone": u.get("phone"),
                    "emergency_contact": u.get("emergency_contact"),
                    "streak_start_date": s_start,
                    "streak_end_date": s_end,
                    "absent_dates": st_dates,
                    "consecutive_working_days": len(st_dates),
                    "status": "open_pending_contact",
                    "misconduct_classified": False,
                    "contact_attempts": [],
                    "employee_contact_attempted": False,
                    "emergency_contact_attempted": False,
                    "hr_review_notes": None,
                    "reviewed_by": None,
                    "reviewed_at": None,
                    "created_at": datetime.now(timezone.utc),
                    "updated_at": datetime.now(timezone.utc),
                })
                alerts_created += 1
                for hid in hr_ids:
                    await notifications_col.insert_one({
                        "id": str(uuid.uuid4()),
                        "user_id": hid,
                        "title": f"Unauthorised Absence Alert: {u.get('name')}",
                        "message": f"{u.get('name')} has {len(st_dates)} consecutive working days absent ({s_start} to {s_end}) without leave/notification. Attempt employee & emergency contact before review.",
                        "type": "unauthorised_absence_alert",
                        "entity_id": alert_id,
                        "read": False,
                        "created_at": datetime.now(timezone.utc),
                    })

    return {
        "scanned_users": scanned_users,
        "alerts_created": alerts_created,
        "alerts_updated": alerts_updated,
        "threshold_days": threshold,
    }
