"""Attendance Router — Phase 3A

Endpoints:
- POST /attendance/punch-in
- POST /attendance/punch-out
- GET  /attendance/current-status
- GET  /attendance/my-month?year=&month=
- GET  /attendance/today (HR/admin — all employees today)
- GET  /attendance/late-marks/my
- POST /attendance/regularize
- GET  /attendance/regularizations/inbox  (manager)
- POST /attendance/regularizations/{id}/decide
- GET  /attendance/dashboard (HR — dept stats)
"""
import asyncio
import time
import uuid
from datetime import datetime, timezone, timedelta, date
from io import BytesIO
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Request, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core.auth import get_current_user
from core.rbac.dependencies import require_any_permission
from core.database import (
    attendance_logs_col, attendance_activity_logs_col, audit_logs_col, users_col, notifications_col, holidays_col,
    attendance_regularizations_col, lwp_records_col,
    late_marks_tracker_col, leave_requests_col, employee_shift_preferences_col,
    leave_balances_col, leave_balance_history_col,
    overtime_requests_col, wfh_requests_col, wfh_acknowledgements_col, flexi_time_requests_col,
    db,
)
from core.attendance_activity_service import (
    ACTIVITIES, get_activity_meta, compute_activity_summary, splice_activity_interval,
    generate_ai_efficiency_advisor, fmt_mins_to_str,
    generate_rule_based_ai_insights,
    generate_company_business_ai_report,
    generate_department_ai_report,
    generate_department_comparison,
)
from core.attendance_export_service import (
    resolve_export_period,
    build_attendance_excel_bytes,
)
from core.attendance_logic import (
    now_ist, today_ist_str, IST_TIMEZONE,
    get_settings, compute_late_status, compute_expected_clock_out,
    compute_daily_overtime, compute_weekly_hours_summary, format_duration_minutes,
    compute_net_working_minutes, evaluate_punctuality, evaluate_approved_overtime_for_date,
    classify_attendance_status, compute_multi_session_gross_minutes, HALF_DAY_GROSS_THRESHOLD_MINUTES,
    get_shift_inclusive_hours,
    auto_punch_out_unclosed_shifts, flag_missed_checkouts, get_wfh_monthly_usage, is_user_eligible_for_regular_wfh,
    record_late_mark, get_late_marks_count, is_working_day,
    has_approved_leave_on, mark_lwp_for_date, parse_date,
    revert_late_mark_for_date,
    AVAILABLE_SHIFTS, SHIFTS_BY_ID, DEFAULT_SHIFT,
    get_week_monday, get_week_range, get_next_week_range,
    get_employee_active_shift, is_weekly_off, is_department_saturday_off,
    get_all_shifts_master, get_shifts_for_department, get_shift_by_id, compute_grace_cutoff,
    calculate_distance_meters, compute_office_distance_info, DEFAULT_OFFICE_SETTINGS,
    get_effective_office_ips,
)

router = APIRouter(prefix="/attendance", tags=["Attendance"])

_catchup_checked_at: dict = {}
_CATCHUP_TTL_SECONDS = 120.0


async def _maybe_run_user_catchup(user_id: str, today_str: str, settings: dict, now_local: datetime) -> None:
    """Run missed-checkout & past-cutoff catch-up once per user every 120s unless past daily cutoff."""
    cutoff_raw = str(settings.get("auto_punch_out_time") or "23:00")
    try:
        ch, cm = [int(p) for p in cutoff_raw.split(":", 1)]
        past_cutoff = (now_local.hour, now_local.minute) >= (ch, cm)
    except Exception:
        past_cutoff = now_local.hour >= 23
    now_mono = time.monotonic()
    key = (user_id, today_str)
    if not past_cutoff and (now_mono - _catchup_checked_at.get(key, 0.0) < _CATCHUP_TTL_SECONDS):
        return
    await asyncio.gather(
        auto_punch_out_unclosed_shifts(user_id=user_id),
        flag_missed_checkouts(user_id=user_id),
    )
    _catchup_checked_at[key] = now_mono


class PunchInRequest(BaseModel):
    work_mode: str = Field(default="office")  # office | wfh | field
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    accuracy: Optional[float] = None
    location_label: Optional[str] = None
    notes: Optional[str] = None
    ip_address: Optional[str] = None
    maps_url: Optional[str] = None
    device_session_id: Optional[str] = None


class PunchOutRequest(BaseModel):
    notes: Optional[str] = None
    confirm_short_hours: bool = False
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    accuracy: Optional[float] = None
    location_label: Optional[str] = None
    ip_address: Optional[str] = None
    maps_url: Optional[str] = None
    device_session_id: Optional[str] = None


class RegularizeRequest(BaseModel):
    date: str  # YYYY-MM-DD
    reason: str = Field(min_length=10)
    request_type: str = Field(default="missed_punch")
    correct_punch_in: Optional[str] = None
    correct_punch_out: Optional[str] = None
    activity: Optional[str] = None
    activity_start_time: Optional[str] = None  # HH:MM
    activity_end_time: Optional[str] = None    # HH:MM


class RegularizationDecide(BaseModel):
    decision: str
    note: Optional[str] = None


class ShiftSelectPayload(BaseModel):
    shift_id: str
    target_week: str = "next"  # "next" or "current"
    notes: Optional[str] = None


class ActivityChangeRequest(BaseModel):
    activity: str = Field(default="working")  # working | meeting | break | long_break | discussion | client_call | training | personal_work | other
    notes: Optional[str] = None
    ip_address: Optional[str] = None
    custom_label: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    accuracy: Optional[float] = None
    location_label: Optional[str] = None
    maps_url: Optional[str] = None
    occurred_at: Optional[str] = None  # ISO timestamp captured offline
    offline_queued: bool = False


class AdminActivityAdjustRequest(BaseModel):
    user_ids: List[str] = Field(min_length=1)
    date: Optional[str] = None  # YYYY-MM-DD, defaults to today IST
    activity: str = Field(default="personal_work")
    start_time: str  # HH:MM
    end_time: str    # HH:MM
    reason: str = Field(min_length=5)


class LocationPingRequest(BaseModel):
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    accuracy: Optional[float] = None
    location_label: Optional[str] = None
    maps_url: Optional[str] = None
    ip_address: Optional[str] = None
    activity: Optional[str] = None
    source: str = Field(default="periodic")  # periodic | manual | activity_change | watch
    notes: Optional[str] = None
    device_session_id: Optional[str] = None


class AIEfficiencyRequest(BaseModel):
    user_id: Optional[str] = None
    date: Optional[str] = None


def _strip_log(log: dict) -> dict:
    return {
        k: v for k, v in log.items()
        if k not in ("_id", "created_at", "updated_at",
                     "punch_in_user_agent", "punch_out_user_agent")
    }


def _resolve_client_ip(request: Optional[Request], payload_ip: Optional[str] = None, fallback_ip: Optional[str] = None) -> Optional[str]:
    if payload_ip:
        return payload_ip
    if request:
        fwd = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if fwd:
            return fwd
        real_ip = request.headers.get("x-real-ip")
        if real_ip:
            return real_ip
        if request.client:
            return request.client.host
    return fallback_ip


async def _resolve_location_snapshot(
    *,
    latitude: Optional[float],
    longitude: Optional[float],
    accuracy: Optional[float],
    location_label: Optional[str],
    maps_url: Optional[str],
    ip_address: Optional[str],
    settings: dict,
    today_str: str,
    request: Optional[Request] = None,
    fallback_ip: Optional[str] = None,
) -> dict:
    """Resolve coordinates, human label, Google Maps link, client IP, and office geofence distance (GPS + Office Wi-Fi)."""
    resolved_ip = _resolve_client_ip(request, ip_address, fallback_ip)
    off_lat = float(settings.get("office_latitude", DEFAULT_OFFICE_SETTINGS["office_latitude"]))
    off_lng = float(settings.get("office_longitude", DEFAULT_OFFICE_SETTINGS["office_longitude"]))
    off_radius = float(settings.get("office_radius_meters", DEFAULT_OFFICE_SETTINGS["office_radius_meters"]))
    off_name = str(settings.get("office_name", DEFAULT_OFFICE_SETTINGS["office_name"]))
    off_addr = str(settings.get("office_address", DEFAULT_OFFICE_SETTINGS["office_address"]))
    effective_office_ips = await get_effective_office_ips(settings, today_str)

    resolved_label = location_label
    if not resolved_label and latitude is not None and longitude is not None:
        resolved_label = f"{latitude:.4f}, {longitude:.4f}"

    resolved_maps = maps_url
    if not resolved_maps and latitude is not None and longitude is not None:
        resolved_maps = f"https://www.google.com/maps?q={latitude},{longitude}"

    off_info = compute_office_distance_info(
        latitude, longitude, off_lat, off_lng, off_radius, off_name,
        ip_address=resolved_ip, accuracy=accuracy, office_allowed_ips=effective_office_ips,
    )
    raw_label = location_label or resolved_label
    if off_info.get("is_at_office"):
        resolved_label = "Ladhani Education & Migration Services, Laxmi Chambers, Naupada, Thane (400602)"

    return {
        "latitude": latitude,
        "longitude": longitude,
        "accuracy": accuracy,
        "location_label": resolved_label,
        "raw_location_label": raw_label,
        "maps_url": resolved_maps,
        "ip_address": resolved_ip,
        "distance_meters": off_info.get("distance_meters"),
        "distance_label": off_info.get("distance_label"),
        "is_at_office": off_info.get("is_at_office"),
        "verified_by": off_info.get("verified_by"),
        "office_name": off_name,
        "office_address": off_addr,
        "office_lat": off_lat,
        "office_lng": off_lng,
        "office_radius_meters": off_radius,
    }


def _summarize_user_agent(ua: Optional[str]) -> Optional[str]:
    if not ua:
        return None
    u = ua.lower()
    browser = "Chrome" if "chrome" in u and "edg" not in u else ("Edge" if "edg" in u else ("Safari" if "safari" in u else ("Firefox" if "firefox" in u else "Browser")))
    os_name = "iOS" if ("iphone" in u or "ipad" in u) else ("Android" if "android" in u else ("macOS" if "mac os" in u or "macintosh" in u else ("Windows" if "windows" in u else ("Linux" if "linux" in u else "Device"))))
    return f"{browser} / {os_name}"


def _enrich_ping_freshness(
    ping: Optional[dict],
    now_local: datetime,
    punch_in_ip: Optional[str] = None,
    punch_in_device_id: Optional[str] = None,
) -> Optional[dict]:
    if not ping or not isinstance(ping, dict):
        return ping
    out = dict(ping)
    age_mins = None
    try:
        cap = ping.get("captured_at")
        if cap:
            cap_dt = datetime.fromisoformat(cap)
            if cap_dt.tzinfo is None:
                cap_dt = cap_dt.replace(tzinfo=IST_TIMEZONE)
            age_mins = max(0, int((now_local - cap_dt).total_seconds() // 60))
    except Exception:
        age_mins = None
    out["age_minutes"] = age_mins
    if age_mins is None:
        out["freshness_status"] = "unknown"
    elif age_mins <= 5:
        out["freshness_status"] = "live"
    elif age_mins <= 15:
        out["freshness_status"] = "recent"
    else:
        out["freshness_status"] = "stale"
    if out.get("ip_changed") is None:
        out["ip_changed"] = bool(
            punch_in_ip and punch_in_ip != "—" and out.get("ip_address") and out.get("ip_address") != punch_in_ip
        )
    if out.get("device_changed") is None:
        out["device_changed"] = bool(
            punch_in_device_id and out.get("device_session_id") and out.get("device_session_id") != punch_in_device_id
        )
    return out


async def _append_mid_shift_ping(
    *,
    log: dict,
    current_user: dict,
    now_local: datetime,
    snap: dict,
    source: str = "periodic",
    activity: Optional[str] = None,
    notes: Optional[str] = None,
    min_interval_seconds: int = 120,
    device_session_id: Optional[str] = None,
    device_label: Optional[str] = None,
) -> dict:
    """Append an in-between shift location checkpoint to today's attendance log & audit trail."""
    punch_in_ip = log.get("punch_in_ip")
    punch_in_dev = log.get("punch_in_device_session_id")
    ip_changed = bool(punch_in_ip and snap.get("ip_address") and snap.get("ip_address") != punch_in_ip)
    device_changed = bool(punch_in_dev and device_session_id and device_session_id != punch_in_dev)
    has_fresh_coords = snap.get("latitude") is not None and snap.get("longitude") is not None

    existing_pings = list(log.get("mid_shift_locations") or [])
    if existing_pings and source in ("periodic", "watch"):
        if not has_fresh_coords:
            return {"recorded": False, "reason": "no_fresh_gps", "total_checkpoints": len(existing_pings)}
        last = existing_pings[-1]
        try:
            last_dt = datetime.fromisoformat(last.get("captured_at"))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=IST_TIMEZONE)
            elapsed_sec = (now_local - last_dt).total_seconds()
            moved = calculate_distance_meters(
                last.get("latitude"), last.get("longitude"),
                snap.get("latitude"), snap.get("longitude"),
            )
            if elapsed_sec < min_interval_seconds and moved is not None and moved < 50:
                refreshed = {
                    **last,
                    "captured_at": now_local.isoformat(),
                    "readable_time": now_local.strftime("%I:%M %p"),
                    "latitude": snap.get("latitude"),
                    "longitude": snap.get("longitude"),
                    "accuracy": snap.get("accuracy") if snap.get("accuracy") is not None else last.get("accuracy"),
                    "location_label": snap.get("location_label") or last.get("location_label"),
                    "raw_location_label": snap.get("raw_location_label") or last.get("raw_location_label"),
                    "maps_url": snap.get("maps_url") or last.get("maps_url"),
                    "distance_meters": snap.get("distance_meters"),
                    "distance_label": snap.get("distance_label"),
                    "is_at_office": snap.get("is_at_office"),
                    "verified_by": snap.get("verified_by"),
                    "ip_address": snap.get("ip_address") or last.get("ip_address"),
                    "device_session_id": device_session_id or last.get("device_session_id"),
                    "device_label": device_label or last.get("device_label"),
                    "ip_changed": ip_changed,
                    "device_changed": device_changed,
                }
                await attendance_logs_col.update_one(
                    {"id": log["id"]},
                    {"$set": {"last_location_ping": refreshed, "updated_at": datetime.now(timezone.utc)}},
                )
                return {"recorded": False, "refreshed": True, "skipped_recent": True, "checkpoint": refreshed, "total_checkpoints": len(existing_pings)}
        except Exception:
            pass

    checkpoint = {
        "id": str(uuid.uuid4()),
        "captured_at": now_local.isoformat(),
        "readable_time": now_local.strftime("%I:%M %p"),
        "source": source,
        "activity": activity or log.get("current_activity") or "working",
        "latitude": snap.get("latitude"),
        "longitude": snap.get("longitude"),
        "accuracy": snap.get("accuracy"),
        "location_label": snap.get("location_label"),
        "raw_location_label": snap.get("raw_location_label") or snap.get("location_label"),
        "maps_url": snap.get("maps_url"),
        "ip_address": snap.get("ip_address"),
        "distance_meters": snap.get("distance_meters"),
        "distance_label": snap.get("distance_label"),
        "is_at_office": snap.get("is_at_office"),
        "verified_by": snap.get("verified_by"),
        "device_session_id": device_session_id,
        "device_label": device_label,
        "ip_changed": ip_changed,
        "device_changed": device_changed,
        "notes": notes,
    }
    await attendance_logs_col.update_one(
        {"id": log["id"]},
        {
            "$push": {"mid_shift_locations": checkpoint},
            "$set": {"last_location_ping": checkpoint, "updated_at": datetime.now(timezone.utc)},
        },
    )
    try:
        act_key = checkpoint["activity"]
        await attendance_activity_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": current_user["id"],
            "user_name": current_user.get("name"),
            "employee_id": current_user.get("employee_id"),
            "department": current_user.get("department"),
            "designation": current_user.get("designation") or current_user.get("role"),
            "date": log.get("date") or now_local.strftime("%Y-%m-%d"),
            "timestamp": now_local.isoformat(),
            "readable_time": checkpoint["readable_time"],
            "readable_date_time": now_local.strftime("%d %b %Y, %I:%M %p"),
            "previous_activity": act_key,
            "previous_duration_minutes": 0,
            "new_activity": act_key,
            "new_activity_label": get_activity_meta(act_key).get("label", act_key),
            "action": "location_ping",
            "notes": notes or f"Mid-shift location checkpoint ({source}): {snap.get('location_label') or snap.get('ip_address') or 'Recorded'}",
            "ip_address": snap.get("ip_address"),
            "location_label": snap.get("location_label"),
            "latitude": snap.get("latitude"),
            "longitude": snap.get("longitude"),
            "maps_url": snap.get("maps_url"),
            "distance_label": snap.get("distance_label"),
            "is_at_office": snap.get("is_at_office"),
            "source": "portal_web",
            "created_at": datetime.now(timezone.utc),
        })
    except Exception:
        pass
    return {"recorded": True, "checkpoint": checkpoint, "total_checkpoints": len(existing_pings) + 1}


# ──────────────────────────────────────────────────────────────
# Punch IN
# ──────────────────────────────────────────────────────────────
@router.post("/punch-in")
async def punch_in(
    payload: PunchInRequest,
    request: Request,
    current_user: dict = Depends(require_any_permission("attendance.clock.own")),
):
    user_id = current_user["id"]
    settings = await get_settings()
    now_local = now_ist()
    today_str = now_local.strftime("%Y-%m-%d")

    existing = await attendance_logs_col.find_one(
        {"user_id": user_id, "date": today_str}, {"_id": 0}
    )
    if existing and existing.get("punch_in_at"):
        if not existing.get("punch_out_at"):
            return {
                "message": "Already punched in",
                "already_punched": True,
                "log": _strip_log(existing),
            }
        # Re-Punch In within the same day (after an earlier punch-out)
        effective_office_ips = await get_effective_office_ips(settings, today_str)
        in_snap = await _resolve_location_snapshot(
            latitude=payload.latitude,
            longitude=payload.longitude,
            accuracy=payload.accuracy,
            location_label=payload.location_label,
            maps_url=payload.maps_url,
            ip_address=payload.ip_address,
            settings=settings,
            today_str=today_str,
            request=request,
            fallback_ip=existing.get("punch_in_ip"),
        )
        in_ip = in_snap["ip_address"]
        loc_label = in_snap["location_label"]
        maps_url = in_snap["maps_url"]

        sessions = list(existing.get("sessions") or [])
        if not sessions:
            s1_in = existing.get("punch_in_at")
            s1_out = existing.get("punch_out_at") or existing.get("last_punch_out_at") or now_local.isoformat()
            s1_gross = existing.get("gross_minutes")
            if s1_gross is None and s1_in and s1_out:
                try:
                    d_in = datetime.fromisoformat(s1_in)
                    d_out = datetime.fromisoformat(s1_out)
                    s1_gross = max(0, int((d_out - d_in).total_seconds() // 60))
                except Exception:
                    s1_gross = 0
            sessions.append({
                "session_number": 1,
                "punch_in_at": s1_in,
                "punch_out_at": s1_out,
                "work_mode": existing.get("work_mode", "office"),
                "gross_minutes": s1_gross or 0,
                "punch_in_ip": existing.get("punch_in_ip"),
                "punch_in_location": existing.get("punch_in_location"),
                "punch_out_ip": existing.get("punch_out_ip"),
                "punch_out_location": existing.get("punch_out_location"),
            })
        else:
            if not sessions[-1].get("punch_out_at"):
                sessions[-1]["punch_out_at"] = existing.get("punch_out_at") or existing.get("last_punch_out_at") or now_local.isoformat()

        session_num = len(sessions) + 1
        sessions.append({
            "session_number": session_num,
            "punch_in_at": now_local.isoformat(),
            "punch_out_at": None,
            "work_mode": payload.work_mode,
            "punch_in_ip": in_ip,
            "punch_in_location": loc_label,
            "punch_in_lat": payload.latitude,
            "punch_in_lng": payload.longitude,
        })
        re_punch_count = len(sessions) - 1

        active_shift = await get_employee_active_shift(user_id, now_local.date())
        daily_hrs = get_shift_inclusive_hours(active_shift, settings)
        prev_net = int(existing.get("total_minutes") or 0)
        rem_net = max(0, int(round(daily_hrs * 60)) - prev_net)
        expected_out = now_local + timedelta(minutes=rem_net)

        timeline = list(existing.get("activity_timeline") or [])
        live_summary = compute_activity_summary(timeline, "working", now_local.isoformat(), now_local)

        re_upd = {
            "last_punch_out_at": existing.get("punch_out_at"),
            "punch_out_at": None,
            "current_session_punch_in_at": now_local.isoformat(),
            "sessions": sessions,
            "re_punch_count": re_punch_count,
            "status": "in_progress",
            "is_half_day": False,
            "short_hours": False,
            "attendance_day_value": None,
            "current_activity": "working",
            "current_activity_started_at": now_local.isoformat(),
            "current_activity_notes": payload.notes or f"Re-punched in (Session {session_num})",
            "activity_summary": live_summary,
            "expected_clock_out_at": expected_out.isoformat(),
            "updated_at": datetime.now(timezone.utc),
        }
        await attendance_logs_col.update_one(
            {"user_id": user_id, "date": today_str},
            {"$set": re_upd},
        )
        updated_log = {**existing, **re_upd}
        try:
            await attendance_activity_logs_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": user_id,
                "user_name": current_user.get("name"),
                "employee_id": current_user.get("employee_id"),
                "department": current_user.get("department"),
                "date": today_str,
                "timestamp": now_local.isoformat(),
                "readable_time": now_local.strftime("%I:%M %p"),
                "previous_activity": "punched_out",
                "previous_duration_minutes": 0,
                "new_activity": "working",
                "new_activity_label": "Desk Work / General",
                "action": "re_punch_in",
                "notes": payload.notes or f"Re-punched in for Session {session_num}",
                "ip_address": in_ip,
                "source": "portal_web",
                "created_at": datetime.now(timezone.utc),
            })
        except Exception as e:
            logger.warning(f"Error logging re-punch-in activity audit: {e}")

        return {
            "message": f"Re-punched in successfully (Session {session_num})",
            "is_re_punch": True,
            "re_punch_count": re_punch_count,
            "session_number": session_num,
            "log": _strip_log(updated_log),
            "shift": active_shift,
            "is_late": bool(existing.get("is_late")),
            "within_grace": bool(existing.get("within_grace")),
            "raw_delay_minutes": existing.get("raw_delay_minutes", 0),
            "late_by_minutes": existing.get("late_by_minutes", 0),
            "expected_clock_out_at": expected_out.isoformat(),
            "late_marks_this_month": None,
        }

    _catchup_checked_at.pop((user_id, today_str), None)
    _, _, active_shift, late_state, effective_office_ips, is_wday, wfh_req = await asyncio.gather(
        auto_punch_out_unclosed_shifts(user_id=user_id),
        flag_missed_checkouts(user_id=user_id),
        get_employee_active_shift(user_id, now_local.date()),
        get_late_marks_count(user_id, today_str[:7]),
        get_effective_office_ips(settings, today_str),
        is_working_day(parse_date(today_str), settings, current_user.get("department")),
        (
            wfh_requests_col.find_one(
                {
                    "user_id": user_id,
                    "status": "approved",
                    "from_date": {"$lte": today_str},
                    "to_date": {"$gte": today_str},
                },
                {"_id": 0},
            )
            if payload.work_mode == "wfh"
            else asyncio.sleep(0, result=None)
        ),
    )
    punc = evaluate_punctuality(
        now_local,
        settings,
        active_shift.get("start_time"),
        active_shift.get("late_threshold_minutes", 15),
        grace_used_this_month=late_state.get("grace_used", 0),
    )
    is_late = punc["is_late"]
    late_min = punc["late_by_minutes"]
    daily_hrs = get_shift_inclusive_hours(active_shift, settings)
    expected_out = now_local + timedelta(minutes=int(round(daily_hrs * 60)))

    loc_label = payload.location_label
    if not loc_label and payload.latitude is not None and payload.longitude is not None:
        loc_label = f"{payload.latitude:.4f}, {payload.longitude:.4f}"

    in_ip = (
        payload.ip_address
        or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or request.headers.get("x-real-ip")
        or (request.client.host if request.client else None)
    )
    maps_url = payload.maps_url
    if not maps_url and payload.latitude is not None and payload.longitude is not None:
        maps_url = f"https://www.google.com/maps?q={payload.latitude},{payload.longitude}"

    # Calculate distance to LEAMSS Office (GPS + verified Office Wi-Fi IP)
    off_lat = float(settings.get("office_latitude", DEFAULT_OFFICE_SETTINGS["office_latitude"]))
    off_lng = float(settings.get("office_longitude", DEFAULT_OFFICE_SETTINGS["office_longitude"]))
    off_radius = float(settings.get("office_radius_meters", DEFAULT_OFFICE_SETTINGS["office_radius_meters"]))
    off_name = str(settings.get("office_name", DEFAULT_OFFICE_SETTINGS["office_name"]))
    off_addr = str(settings.get("office_address", DEFAULT_OFFICE_SETTINGS["office_address"]))
    off_info = compute_office_distance_info(
        payload.latitude, payload.longitude, off_lat, off_lng, off_radius, off_name,
        ip_address=in_ip, accuracy=payload.accuracy, office_allowed_ips=effective_office_ips,
    )

    if off_info.get("is_at_office"):
        loc_label = "Ladhani Education & Migration Services, Laxmi Chambers, Naupada, Thane (400602)"

    in_ua = request.headers.get("user-agent", "")[:300]
    log_id = str(uuid.uuid4())
    log = {
        "id": log_id,
        "user_id": user_id,
        "user_name": current_user.get("name"),
        "department": current_user.get("department"),
        "date": today_str,
        "year_month": today_str[:7],
        "punch_in_at": now_local.isoformat(),
        "punch_in_ip": in_ip,
        "punch_in_user_agent": in_ua,
        "punch_in_device_session_id": payload.device_session_id,
        "punch_in_device_label": _summarize_user_agent(in_ua),
        "punch_in_lat": payload.latitude,
        "punch_in_lng": payload.longitude,
        "punch_in_accuracy": payload.accuracy,
        "punch_in_location": loc_label,
        "punch_in_maps_url": maps_url,
        "punch_in_distance_meters": off_info["distance_meters"],
        "punch_in_distance_label": off_info["distance_label"],
        "punch_in_is_at_office": off_info["is_at_office"],
        "office_name": off_name,
        "office_address": off_addr,
        "office_lat": off_lat,
        "office_lng": off_lng,
        "office_radius_meters": off_radius,
        "work_mode": payload.work_mode,
        "wfh_approved": bool(wfh_req) if payload.work_mode == "wfh" else False,
        "wfh_request_id": wfh_req.get("id") if wfh_req else None,
        "wfh_type": wfh_req.get("wfh_type") if wfh_req else None,
        "notes_in": payload.notes,
        "shift_id": active_shift.get("id"),
        "shift_name": active_shift.get("name"),
        "shift_start": active_shift.get("start_time"),
        "shift_end": active_shift.get("end_time"),
        "is_flexi_time": bool(active_shift.get("is_flexi_time")),
        "is_late": is_late,
        "within_grace": punc["within_grace"],
        "grace_exhausted": punc["grace_exhausted"],
        "raw_delay_minutes": punc["raw_delay_minutes"],
        "late_by_minutes": late_min,
        "expected_clock_out_at": expected_out.isoformat(),
        "punch_out_at": None,
        "current_session_punch_in_at": now_local.isoformat(),
        "sessions": [{
            "session_number": 1,
            "punch_in_at": now_local.isoformat(),
            "punch_out_at": None,
            "work_mode": payload.work_mode,
            "punch_in_ip": in_ip,
            "punch_in_location": loc_label,
            "punch_in_lat": payload.latitude,
            "punch_in_lng": payload.longitude,
        }],
        "re_punch_count": 0,
        "total_minutes": None,
        "status": "in_progress",
        "is_half_day": False,
        "mfa_verified": False,
        "mfa_verified_at": None,
        "current_activity": "working",
        "current_activity_started_at": now_local.isoformat(),
        "current_activity_notes": payload.notes or "Started day (Punch In)",
        "activity_timeline": [],
        "activity_summary": compute_activity_summary([], "working", now_local.isoformat(), now_local),
        "mid_shift_locations": [],
        "last_location_ping": None,
        "ai_efficiency": None,
        "is_holiday": not is_wday,
        "created_at": datetime.now(timezone.utc),
    }
    await attendance_logs_col.insert_one(log)
    await users_col.update_one(
        {"id": user_id},
        {"$set": {"totp_verified_session": False}},
    )

    # Record initial punch-in activity audit log
    try:
        await attendance_activity_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "user_name": current_user.get("name"),
            "employee_id": current_user.get("employee_id"),
            "department": current_user.get("department"),
            "date": today_str,
            "timestamp": now_local.isoformat(),
            "readable_time": now_local.strftime("%I:%M %p"),
            "previous_activity": None,
            "previous_duration_minutes": 0,
            "new_activity": "working",
            "new_activity_label": "Desk Work / General",
            "action": "punch_in",
            "notes": payload.notes or "Punched in for work",
            "ip_address": in_ip,
            "source": "portal_web",
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as e:
        logger.warning(f"Error logging initial activity audit: {e}")

    late_result = None
    if is_late:
        late_result = await record_late_mark(user_id, today_str, late_min, uses_grace_only=False)
        if late_result and late_result.get("late_half_day"):
            await attendance_logs_col.update_one(
                {"id": log_id},
                {"$set": {"late_marked_half_day": True, "is_half_day": True, "attendance_day_value": 0.5}},
            )
            log["late_marked_half_day"] = True
            log["is_half_day"] = True
            log["attendance_day_value"] = 0.5
    elif punc["uses_grace_instance"]:
        late_result = await record_late_mark(user_id, today_str, 0, uses_grace_only=True)

    return {
        "message": "Punched in successfully",
        "is_re_punch": False,
        "re_punch_count": 0,
        "session_number": 1,
        "log": _strip_log(log),
        "shift": active_shift,
        "is_late": is_late,
        "within_grace": punc["within_grace"],
        "raw_delay_minutes": punc["raw_delay_minutes"],
        "late_by_minutes": late_min,
        "expected_clock_out_at": expected_out.isoformat(),
        "late_marks_this_month": late_result,
    }


@router.post("/re-punch-in")
async def re_punch_in(
    payload: PunchInRequest,
    request: Request,
    current_user: dict = Depends(require_any_permission("attendance.clock.own")),
):
    """Explicit alias for re-punching in within the same day after an earlier punch-out."""
    return await punch_in(payload=payload, request=request, current_user=current_user)


# ──────────────────────────────────────────────────────────────
# Punch OUT
# ──────────────────────────────────────────────────────────────
@router.post("/punch-out")
async def punch_out(
    payload: PunchOutRequest,
    request: Request,
    current_user: dict = Depends(require_any_permission("attendance.clock.own")),
):
    user_id = current_user["id"]
    settings = await get_settings()
    now_local = now_ist()
    today_str = now_local.strftime("%Y-%m-%d")

    log = await attendance_logs_col.find_one(
        {"user_id": user_id, "date": today_str}, {"_id": 0}
    )
    if not log:
        raise HTTPException(status_code=400, detail="No punch-in found for today")
    if log.get("punch_out_at"):
        raise HTTPException(status_code=400, detail="Already punched out")

    punch_in_at = datetime.fromisoformat(log["punch_in_at"])
    if punch_in_at.tzinfo is None:
        punch_in_at = punch_in_at.replace(tzinfo=IST_TIMEZONE)
    gross_minutes = compute_multi_session_gross_minutes(log, now_local)
    exclude_meal = settings.get("exclude_meal_break_from_work_hours", True) is not False
    configured_meal = int(settings.get("meal_break_minutes", 60) or 60)

    # Compute exact activity summary up to punch-out (including active break / personal work interval)
    pre_curr_act = log.get("current_activity", "working")
    pre_curr_started = log.get("current_activity_started_at") or log.get("punch_in_at")
    pre_timeline = list(log.get("activity_timeline") or [])
    pre_summary = compute_activity_summary(pre_timeline, pre_curr_act, pre_curr_started, now_local)

    net_info = compute_net_working_minutes(
        gross_minutes,
        meal_break_minutes=configured_meal,
        exclude_meal_break=exclude_meal,
        actual_break_minutes=pre_summary.get("total_break_minutes", 0),
        personal_work_minutes=pre_summary.get("personal_work_minutes", 0),
    )
    total_minutes = net_info["net_minutes"]
    meal_break_minutes = net_info["meal_break_minutes"]

    active_shift = await get_employee_active_shift(user_id, now_local.date())
    min_span = get_shift_inclusive_hours(active_shift, settings)
    dept_policies = settings.get("department_saturday_policies", {})
    _, cur_sat_str = get_week_range(now_local.date())
    is_sat_off = is_department_saturday_off(current_user.get("department"), parse_date(cur_sat_str), dept_policies)
    weekly_target = 40.0 if is_sat_off else 48.0
    ot_grace = int(settings.get("overtime_grace_minutes", 0) or 0)
    ot_enabled = settings.get("overtime_enabled", True) is not False
    ot_info = compute_daily_overtime(
        total_minutes,
        daily_target_hours=min_span,
        grace_minutes=ot_grace,
        overtime_enabled=ot_enabled,
    )
    ot_approval = await evaluate_approved_overtime_for_date(
        current_user,
        today_str,
        ot_info["overtime_minutes"],
        settings=settings,
    )
    min_required = ot_info["daily_target_minutes"]
    status_info = classify_attendance_status(
        total_minutes,
        gross_minutes,
        daily_target_minutes=min_required,
        force_half_day=bool(log.get("late_marked_half_day")),
    )
    short_hours = status_info["short_hours"]
    is_half_day = status_info["is_half_day"]

    if short_hours and not payload.confirm_short_hours:
        shortfall = ot_info["shortfall_minutes"]
        deduction_parts = []
        if net_info["actual_break_minutes"] > 0:
            deduction_parts.append(f"{net_info['actual_break_minutes']}m break")
        elif meal_break_minutes > 0:
            deduction_parts.append(f"{meal_break_minutes}m meal break")
        if net_info["personal_work_minutes"] > 0:
            deduction_parts.append(f"{net_info['personal_work_minutes']}m personal work")
        deduction_note = ", ".join(deduction_parts) if deduction_parts else "0m break"
        if is_half_day:
            msg = (
                f"⚠️ Half Day Notice: You have {gross_minutes // 60}h {gross_minutes % 60}m total shift time "
                f"(≥5h incl. break; {total_minutes // 60}h {total_minutes % 60}m net work after {deduction_note}), "
                f"which is short by {shortfall // 60}h {shortfall % 60}m for a full day. "
                f"Punching out now will mark today as a HALF DAY (0.5 day). You can re-punch in later today if needed."
            )
        else:
            msg = (
                f"⚠️ Short Hours Notice: You have {gross_minutes // 60}h {gross_minutes % 60}m total shift time "
                f"(<5h incl. break; {total_minutes // 60}h {total_minutes % 60}m net work after {deduction_note}). "
                f"Punching out now will mark today as SHORT HOURS. You can re-punch in later today if needed."
            )
        return {
            "requires_confirmation": True,
            "short_hours": True,
            "is_half_day": is_half_day,
            "projected_status": status_info["status"],
            "shortfall_minutes": shortfall,
            "total_minutes": total_minutes,
            "gross_minutes": gross_minutes,
            "meal_break_minutes": meal_break_minutes,
            "excess_break_minutes": net_info["excess_break_minutes"],
            "personal_work_minutes": net_info["personal_work_minutes"],
            "extra_required_minutes": net_info["extra_required_minutes"],
            "min_required_minutes": min_required,
            "message": msg,
        }

    status = status_info["status"]

    out_snap = await _resolve_location_snapshot(
        latitude=payload.latitude,
        longitude=payload.longitude,
        accuracy=payload.accuracy,
        location_label=payload.location_label,
        maps_url=payload.maps_url,
        ip_address=payload.ip_address,
        settings=settings,
        today_str=today_str,
        request=request,
        fallback_ip=log.get("punch_in_ip"),
    )
    out_ip = out_snap["ip_address"]
    out_loc_label = out_snap["location_label"]
    out_maps_url = out_snap["maps_url"]

    # Close active session in sessions array
    sessions = list(log.get("sessions") or [])
    if not sessions:
        s_gross = max(0, int((now_local - punch_in_at).total_seconds() // 60))
        sessions = [{
            "session_number": 1,
            "punch_in_at": log.get("punch_in_at"),
            "punch_out_at": now_local.isoformat(),
            "work_mode": log.get("work_mode", "office"),
            "gross_minutes": s_gross,
            "punch_in_ip": log.get("punch_in_ip"),
            "punch_in_location": log.get("punch_in_location"),
            "punch_out_ip": out_ip,
            "punch_out_location": out_loc_label,
        }]
    else:
        for sess in reversed(sessions):
            if not sess.get("punch_out_at"):
                sess["punch_out_at"] = now_local.isoformat()
                sess["punch_out_ip"] = out_ip
                sess["punch_out_location"] = out_loc_label
                try:
                    s_in = datetime.fromisoformat(sess["punch_in_at"])
                    if s_in.tzinfo is None:
                        s_in = s_in.replace(tzinfo=IST_TIMEZONE)
                    sess["gross_minutes"] = max(0, int((now_local - s_in).total_seconds() // 60))
                except Exception:
                    sess["gross_minutes"] = 0
                break

    update_fields = {
        "punch_out_at": now_local.isoformat(),
        "punch_out_ip": out_ip,
        "punch_out_user_agent": request.headers.get("user-agent", "")[:300],
        "notes_out": payload.notes,
        "sessions": sessions,
        "gross_minutes": gross_minutes,
        "meal_break_minutes": meal_break_minutes,
        "actual_break_minutes": net_info["actual_break_minutes"],
        "excess_break_minutes": net_info["excess_break_minutes"],
        "personal_work_minutes": net_info["personal_work_minutes"],
        "extra_required_minutes": net_info["extra_required_minutes"],
        "total_minutes": total_minutes,
        "daily_target_minutes": min_required,
        "short_hours": short_hours,
        "is_half_day": is_half_day,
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
        "office_name": out_snap["office_name"],
        "office_address": out_snap["office_address"],
        "updated_at": datetime.now(timezone.utc),
    }
    if payload.latitude is not None:
        update_fields["punch_out_lat"] = payload.latitude
    if payload.longitude is not None:
        update_fields["punch_out_lng"] = payload.longitude
    if payload.accuracy is not None:
        update_fields["punch_out_accuracy"] = payload.accuracy
    if out_loc_label:
        update_fields["punch_out_location"] = out_loc_label
    if out_maps_url:
        update_fields["punch_out_maps_url"] = out_maps_url
    if out_snap["distance_meters"] is not None or out_snap["is_at_office"] is not None:
        update_fields["punch_out_distance_meters"] = out_snap["distance_meters"]
        update_fields["punch_out_distance_label"] = out_snap["distance_label"]
        update_fields["punch_out_is_at_office"] = out_snap["is_at_office"]

    # Close active activity interval on punch-out
    curr_act = log.get("current_activity", "working")
    curr_started = log.get("current_activity_started_at") or log.get("punch_in_at")
    timeline = list(log.get("activity_timeline") or [])
    last_duration_mins = 0

    if curr_act and curr_act != "punched_out" and curr_started:
        try:
            started_dt = datetime.fromisoformat(curr_started)
            if started_dt.tzinfo is None:
                started_dt = started_dt.replace(tzinfo=IST_TIMEZONE)
            last_duration_mins = max(0, int((now_local - started_dt).total_seconds() // 60))
            timeline.append({
                "activity": curr_act,
                "label": get_activity_meta(curr_act).get("label", curr_act),
                "started_at": curr_started,
                "ended_at": now_local.isoformat(),
                "duration_minutes": last_duration_mins,
                "notes": log.get("current_activity_notes") or "Completed until punch out",
                "ip_address": out_ip,
            })
        except Exception as e:
            logger.warning(f"Error closing activity interval on punch out: {e}")

    summary = compute_activity_summary(timeline, "punched_out", None, now_local)
    update_fields["current_activity"] = "punched_out"
    update_fields["current_activity_started_at"] = None
    update_fields["activity_timeline"] = timeline
    update_fields["activity_summary"] = summary

    # Generate final AI efficiency insights for the completed day
    final_insights = None
    try:
        final_insights = generate_rule_based_ai_insights(
            user_name=current_user.get("name", "Employee"),
            department=current_user.get("department", "General"),
            summary=summary,
            is_late=log.get("is_late", False),
            late_by_min=log.get("late_by_minutes", 0),
            switches_count=len(timeline),
        )
        update_fields["ai_efficiency"] = final_insights
    except Exception as e:
        logger.warning(f"Error computing final AI efficiency at punch out: {e}")

    _catchup_checked_at.pop((user_id, today_str), None)
    await asyncio.gather(
        attendance_logs_col.update_one(
            {"id": log["id"]},
            {"$set": update_fields},
        ),
        users_col.update_one(
            {"id": user_id},
            {"$set": {"totp_verified_session": False}},
        ),
    )

    # Record punch-out activity audit log
    try:
        await attendance_activity_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": user_id,
            "user_name": current_user.get("name"),
            "employee_id": current_user.get("employee_id"),
            "department": current_user.get("department"),
            "designation": current_user.get("designation") or current_user.get("role"),
            "date": today_str,
            "timestamp": now_local.isoformat(),
            "readable_time": now_local.strftime("%I:%M %p"),
            "readable_date_time": now_local.strftime("%d %b %Y, %I:%M %p"),
            "previous_activity": curr_act,
            "previous_duration_minutes": last_duration_mins,
            "previous_duration_str": fmt_mins_to_str(last_duration_mins),
            "new_activity": "punched_out",
            "new_activity_label": "Punched Out",
            "action": "punch_out",
            "notes": payload.notes or (
                f"Punched out with {ot_info['overtime_str']} overtime" if ot_info["is_overtime"] else "Punched out for the day"
            ),
            "ip_address": out_ip,
            "location_label": out_loc_label,
            "latitude": payload.latitude,
            "longitude": payload.longitude,
            "maps_url": out_maps_url,
            "distance_label": out_snap.get("distance_label"),
            "is_at_office": out_snap.get("is_at_office"),
            "source": "portal_web",
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as e:
        logger.warning(f"Error logging punch out activity audit: {e}")

    weekly_summary = await compute_weekly_hours_summary(
        user_id=user_id,
        target_date=now_local.date(),
        daily_target_hours=min_span,
        weekly_target_hours=weekly_target,
        overtime_grace_minutes=ot_grace,
        overtime_enabled=ot_enabled,
    )

    return {
        "message": "Punched out successfully",
        "total_minutes": total_minutes,
        "gross_minutes": gross_minutes,
        "meal_break_minutes": meal_break_minutes,
        "total_hours_str": f"{total_minutes // 60}h {total_minutes % 60}m",
        "short_hours": short_hours,
        "is_half_day": is_half_day,
        "attendance_day_value": status_info["attendance_day_value"],
        "overtime_minutes": ot_info["overtime_minutes"],
        "overtime_hours": ot_info["overtime_hours"],
        "overtime_str": ot_info["overtime_str"],
        "is_overtime": ot_info["is_overtime"],
        "has_approved_overtime": ot_approval["has_prior_approval"],
        "payable_overtime_minutes": ot_approval["payable_overtime_minutes"],
        "unapproved_overtime_minutes": ot_approval["unapproved_overtime_minutes"],
        "overtime_amount_inr": ot_approval["overtime_amount_inr"],
        "overtime_compensation_type": ot_approval["compensation_type"],
        "weekly_summary": weekly_summary,
        "status": status,
        "activity_summary": summary,
        "ai_efficiency": final_insights,
    }


# ──────────────────────────────────────────────────────────────
# Reset Today's Attendance (for testing or reset day option)
# ──────────────────────────────────────────────────────────────
@router.post("/reset-today")
async def reset_today(
    target_date: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """Resets today's attendance log for the current user and reverts any late mark/deduction for today."""
    user_id = current_user["id"]
    date_to_reset = target_date or today_ist_str()

    # 1. Delete attendance log for the target date and clear shift MFA verification
    del_res = await attendance_logs_col.delete_many({
        "user_id": user_id,
        "date": date_to_reset,
    })
    await users_col.update_one(
        {"id": user_id},
        {"$set": {"totp_verified_session": False}},
    )

    # 2. Delete any LWP records for this date
    await lwp_records_col.delete_many({
        "user_id": user_id,
        "date": date_to_reset,
    })

    # 3. Delete activity audit logs for this date
    await attendance_activity_logs_col.delete_many({
        "user_id": user_id,
        "date": date_to_reset,
    })

    # 3. Revert late mark if recorded for this date
    ym = date_to_reset[:7]
    year = int(date_to_reset[:4])
    tracker = await late_marks_tracker_col.find_one(
        {"user_id": user_id, "year_month": ym}
    )
    if tracker and date_to_reset in tracker.get("grace_dates", []):
        g_was = tracker.get("grace_used_count", 1)
        await late_marks_tracker_col.update_one(
            {"user_id": user_id, "year_month": ym},
            {
                "$pull": {"grace_dates": date_to_reset},
                "$set": {"grace_used_count": max(0, g_was - 1)},
            },
        )
    if tracker and date_to_reset in tracker.get("late_dates", []):
        count_was = tracker.get("late_marks_count", 1)
        every_n = max(1, int((await get_settings()).get("late_deduction_every_n_arrivals", 3)))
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
                {"$pull": {"deducted_milestones": count_was}},
            )

        new_count = max(0, count_was - 1)
        await late_marks_tracker_col.update_one(
            {"user_id": user_id, "year_month": ym},
            {
                "$pull": {"late_dates": date_to_reset},
                "$set": {"late_marks_count": new_count},
            },
        )

    return {
        "success": True,
        "message": f"Attendance for {date_to_reset} has been reset. You can now punch in again.",
        "deleted_count": del_res.deleted_count,
    }


# ──────────────────────────────────────────────────────────────
# Current status
# ──────────────────────────────────────────────────────────────
@router.get("/current-status")
async def current_status(current_user: dict = Depends(get_current_user)):
    user_id = current_user["id"]
    now_local = now_ist()
    today_str = now_local.strftime("%Y-%m-%d")
    settings = await get_settings()
    await _maybe_run_user_catchup(user_id, today_str, settings, now_local)

    cur_mon, cur_sat = get_week_range(now_local.date())
    next_mon, next_sat = get_next_week_range(now_local.date())
    dept = current_user.get("department")

    (
        active_shift,
        next_pref,
        default_shift_doc,
        log,
        late_marks,
        wfh_usage,
        wfh_ack,
        missed_checkout_doc,
        auto_punch_out_doc,
        effective_office_ips,
        available_shifts,
    ) = await asyncio.gather(
        get_employee_active_shift(user_id, now_local.date()),
        employee_shift_preferences_col.find_one(
            {"user_id": user_id, "week_start_date": next_mon}, {"_id": 0}
        ),
        get_shift_by_id("shift_standard"),
        attendance_logs_col.find_one(
            {"user_id": user_id, "date": today_str}, {"_id": 0}
        ),
        get_late_marks_count(user_id),
        get_wfh_monthly_usage(user_id, today_str[:7], settings),
        wfh_acknowledgements_col.find_one({"user_id": user_id}, {"_id": 0, "acknowledged_at": 1}),
        attendance_logs_col.find_one(
            {"user_id": user_id, "missed_punch_out": True},
            {"_id": 0, "date": 1},
            sort=[("date", -1)],
        ),
        attendance_logs_col.find_one(
            {"user_id": user_id, "auto_punched_out": True, "punch_out_regularized": {"$ne": True}},
            {"_id": 0, "date": 1, "punch_out_at": 1, "calculated_until_at": 1, "calculated_time_rule": 1},
            sort=[("date", -1)],
        ),
        get_effective_office_ips(settings, today_str),
        get_shifts_for_department(dept),
    )

    if next_pref and next_pref.get("shift_id"):
        matched_shift = await get_shift_by_id(next_pref["shift_id"])
        next_shift = {
            **(matched_shift or DEFAULT_SHIFT),
            "selected_at": next_pref.get("updated_at"),
            "is_custom_selected": True,
        }
    else:
        next_shift = {**(default_shift_doc or DEFAULT_SHIFT), "is_default": True, "is_custom_selected": False}

    dept_policies = settings.get("department_saturday_policies", {})
    saturday_policy = dept_policies.get(str(dept or "").lower(), "alternate_saturdays_off")
    is_sat_off_this_week = is_department_saturday_off(dept, parse_date(cur_sat), dept_policies)

    wfh_elig = is_user_eligible_for_regular_wfh(current_user, settings)
    auto_out_pending = False
    if auto_punch_out_doc and auto_punch_out_doc.get("date"):
        pending_reg = await attendance_regularizations_col.find_one(
            {"user_id": user_id, "date": auto_punch_out_doc["date"], "status": "pending"},
            {"_id": 0, "id": 1},
        )
        auto_out_pending = bool(pending_reg)
    threshold = int(settings.get("late_marks_for_leave_deduction", 3))
    daily_target_hours = get_shift_inclusive_hours(active_shift, settings)
    weekly_target_hours = 40.0 if is_sat_off_this_week else 48.0
    ot_grace = int(settings.get("overtime_grace_minutes", 0) or 0)
    ot_enabled = settings.get("overtime_enabled", True) is not False
    exclude_meal = settings.get("exclude_meal_break_from_work_hours", True) is not False
    configured_meal = int(settings.get("meal_break_minutes", 60) or 60) if exclude_meal else 0
    is_monday_today = now_local.weekday() == 0
    has_selected_next = bool(next_pref and next_pref.get("shift_id"))

    base_context = {
        "today": today_str,
        "now_ist": now_local.isoformat(),
        "is_monday": is_monday_today,
        "should_prompt_next_week_shift": is_monday_today and not has_selected_next,
        "active_shift": active_shift,
        "next_week_shift": next_shift,
        "available_shifts": available_shifts,
        "has_selected_next_week": has_selected_next,
        "saturday_policy": saturday_policy,
        "is_sat_off_this_week": is_sat_off_this_week,
        "current_week_range": {"start": cur_mon, "end": cur_sat},
        "next_week_range": {"start": next_mon, "end": next_sat},
        "office_start_time": active_shift.get("start_time", settings.get("office_start_time", "10:00")),
        "office_end_time": active_shift.get("end_time", settings.get("office_end_time", "19:00")),
        "min_work_hours": daily_target_hours,
        "daily_target_hours": daily_target_hours,
        "weekly_target_hours": weekly_target_hours,
        "meal_break_minutes": configured_meal,
        "exclude_meal_break_from_work_hours": exclude_meal,
        "overtime_enabled": ot_enabled,
        "overtime_grace_minutes": ot_grace,
        "late_threshold_minutes": active_shift.get("late_threshold_minutes", 15),
        "late_marks": late_marks,
        "late_threshold": threshold,
        "wfh_usage": wfh_usage,
        "wfh_acknowledged": bool(wfh_ack),
        "wfh_eligibility": wfh_elig,
        "last_missed_checkout_date": missed_checkout_doc.get("date") if missed_checkout_doc else None,
        "last_auto_punch_out_date": auto_punch_out_doc.get("date") if auto_punch_out_doc else None,
        "last_auto_punch_out_pending": auto_out_pending,
        "last_auto_punch_out_calc_until": auto_punch_out_doc.get("calculated_until_at") if auto_punch_out_doc else None,
        "auto_punch_out_time": settings.get("auto_punch_out_time", "23:00"),
        "office_info": {
            "name": settings.get("office_name", DEFAULT_OFFICE_SETTINGS["office_name"]),
            "address": settings.get("office_address", DEFAULT_OFFICE_SETTINGS["office_address"]),
            "latitude": float(settings.get("office_latitude", DEFAULT_OFFICE_SETTINGS["office_latitude"])),
            "longitude": float(settings.get("office_longitude", DEFAULT_OFFICE_SETTINGS["office_longitude"])),
            "radius_meters": float(settings.get("office_radius_meters", DEFAULT_OFFICE_SETTINGS["office_radius_meters"])),
            "allowed_ips": effective_office_ips,
            "maps_url": settings.get("office_maps_url", DEFAULT_OFFICE_SETTINGS["office_maps_url"]),
        },
        "available_activities": list(ACTIVITIES.values()),
    }

    if not log:
        weekly_summary = await compute_weekly_hours_summary(
            user_id=user_id,
            target_date=now_local.date(),
            daily_target_hours=daily_target_hours,
            weekly_target_hours=weekly_target_hours,
            overtime_grace_minutes=ot_grace,
            overtime_enabled=ot_enabled,
        )
        return {
            "status": "not_punched",
            "current_activity": None,
            "activity_summary": compute_activity_summary([]),
            "activity_timeline": [],
            "ai_efficiency": None,
            "weekly_summary": weekly_summary,
            **base_context,
        }

    # Enrich/re-evaluate log with office distance + Office Wi-Fi IP verification
    if (log.get("punch_in_lat") is not None and log.get("punch_in_lng") is not None) or log.get("punch_in_ip"):
        off_lat = float(settings.get("office_latitude", DEFAULT_OFFICE_SETTINGS["office_latitude"]))
        off_lng = float(settings.get("office_longitude", DEFAULT_OFFICE_SETTINGS["office_longitude"]))
        off_radius = float(settings.get("office_radius_meters", DEFAULT_OFFICE_SETTINGS["office_radius_meters"]))
        off_name = str(settings.get("office_name", DEFAULT_OFFICE_SETTINGS["office_name"]))
        in_info = compute_office_distance_info(
            log.get("punch_in_lat"), log.get("punch_in_lng"), off_lat, off_lng, off_radius, off_name,
            ip_address=log.get("punch_in_ip"), accuracy=log.get("punch_in_accuracy"),
            office_allowed_ips=effective_office_ips,
        )
        if in_info["distance_meters"] is not None or in_info["is_at_office"] is not None:
            log["punch_in_distance_meters"] = in_info["distance_meters"]
            log["punch_in_distance_label"] = in_info["distance_label"]
            log["punch_in_is_at_office"] = in_info["is_at_office"]
            if in_info.get("is_at_office"):
                log["punch_in_location"] = "Ladhani Education & Migration Services, Laxmi Chambers, Naupada, Thane (400602)"
        log["office_name"] = off_name
        log["office_address"] = settings.get("office_address", DEFAULT_OFFICE_SETTINGS["office_address"])

    curr_act = log.get("current_activity", "working")
    curr_started = log.get("current_activity_started_at") or log.get("punch_in_at")
    timeline = log.get("activity_timeline") or []

    if log.get("punch_out_at"):
        completed_summary = log.get("activity_summary") or compute_activity_summary(timeline, "punched_out", None, now_local)
        if log.get("overtime_minutes") is None and log.get("total_minutes") is not None:
            ot_done = compute_daily_overtime(
                log["total_minutes"],
                daily_target_hours=daily_target_hours,
                grace_minutes=ot_grace,
                overtime_enabled=ot_enabled,
            )
            log["overtime_minutes"] = ot_done["overtime_minutes"]
            log["overtime_hours"] = ot_done["overtime_hours"]
            log["overtime_str"] = ot_done["overtime_str"]
            log["is_overtime"] = ot_done["is_overtime"]
        weekly_summary = await compute_weekly_hours_summary(
            user_id=user_id,
            target_date=now_local.date(),
            daily_target_hours=daily_target_hours,
            weekly_target_hours=weekly_target_hours,
            overtime_grace_minutes=ot_grace,
            overtime_enabled=ot_enabled,
        )
        return {
            "status": "completed",
            "day_status": log.get("status", "complete"),
            "is_half_day": bool(log.get("is_half_day") or log.get("status") == "half_day"),
            "can_re_punch": True,
            "re_punch_count": int(log.get("re_punch_count") or 0),
            "sessions": log.get("sessions") or [],
            "gross_minutes": log.get("gross_minutes"),
            "log": _strip_log(log),
            "current_activity": "punched_out",
            "current_activity_meta": {"id": "punched_out", "label": "Punched Out", "color": "slate"},
            "current_activity_started_at": None,
            "current_activity_notes": log.get("notes_out"),
            "activity_timeline": timeline,
            "activity_summary": completed_summary,
            "ai_efficiency": log.get("ai_efficiency"),
            "excess_break_minutes": log.get("excess_break_minutes", completed_summary.get("excess_break_minutes", 0)),
            "personal_work_minutes": log.get("personal_work_minutes", completed_summary.get("personal_work_minutes", 0)),
            "extra_required_minutes": log.get("extra_required_minutes", completed_summary.get("extra_work_required_minutes", 0)),
            "total_break_minutes": completed_summary.get("total_break_minutes", 0),
            "overtime_minutes": log.get("overtime_minutes", 0),
            "overtime_hours": log.get("overtime_hours", 0.0),
            "overtime_str": log.get("overtime_str", "0h 0m"),
            "is_overtime": bool(log.get("is_overtime")),
            "weekly_summary": weekly_summary,
            **base_context,
        }

    punch_in_at = datetime.fromisoformat(log["punch_in_at"])
    if punch_in_at.tzinfo is None:
        punch_in_at = punch_in_at.replace(tzinfo=IST_TIMEZONE)
    gross_elapsed = compute_multi_session_gross_minutes(log, now_local)
    live_summary = compute_activity_summary(timeline, curr_act, curr_started, now_local)
    net_live = compute_net_working_minutes(
        gross_elapsed,
        meal_break_minutes=configured_meal,
        exclude_meal_break=exclude_meal,
        actual_break_minutes=live_summary.get("total_break_minutes", 0),
        personal_work_minutes=live_summary.get("personal_work_minutes", 0),
    )
    elapsed = net_live["net_minutes"]
    shift_span = daily_target_hours
    ot_live = compute_daily_overtime(
        elapsed,
        daily_target_hours=shift_span,
        grace_minutes=ot_grace,
        overtime_enabled=ot_enabled,
    )
    min_required = ot_live["daily_target_minutes"]
    remaining_net = max(0, min_required - elapsed)
    expected_out = now_local + timedelta(minutes=remaining_net)

    live_productive_minutes = max(
        0,
        gross_elapsed - int(live_summary.get("total_break_minutes", 0) or 0) - int(live_summary.get("personal_work_minutes", 0) or 0),
    )

    weekly_summary = await compute_weekly_hours_summary(
        user_id=user_id,
        target_date=now_local.date(),
        daily_target_hours=shift_span,
        weekly_target_hours=weekly_target_hours,
        live_elapsed_minutes=live_productive_minutes,
        live_date_str=today_str,
        overtime_grace_minutes=ot_grace,
        overtime_enabled=ot_enabled,
    )

    return {
        "status": "in_progress",
        "log": _strip_log(log),
        "elapsed_minutes": elapsed,
        "gross_elapsed_minutes": gross_elapsed,
        "applied_meal_break_minutes": net_live["meal_break_minutes"],
        "total_break_minutes": live_summary.get("total_break_minutes", 0),
        "excess_break_minutes": net_live["excess_break_minutes"],
        "personal_work_minutes": net_live["personal_work_minutes"],
        "extra_required_minutes": net_live["extra_required_minutes"],
        "min_required_minutes": min_required,
        "remaining_minutes": remaining_net,
        "half_day_eligible": gross_elapsed >= HALF_DAY_GROSS_THRESHOLD_MINUTES,
        "half_day_threshold_minutes": HALF_DAY_GROSS_THRESHOLD_MINUTES,
        "re_punch_count": int(log.get("re_punch_count") or 0),
        "sessions": log.get("sessions") or [],
        "overtime_minutes": ot_live["overtime_minutes"],
        "overtime_hours": ot_live["overtime_hours"],
        "overtime_str": ot_live["overtime_str"],
        "is_overtime": ot_live["is_overtime"],
        "weekly_summary": weekly_summary,
        "expected_clock_out_at": expected_out.isoformat(),
        "current_activity": curr_act,
        "current_activity_meta": get_activity_meta(curr_act),
        "current_activity_started_at": curr_started,
        "current_activity_notes": log.get("current_activity_notes"),
        "activity_timeline": timeline,
        "activity_summary": live_summary,
        "ai_efficiency": log.get("ai_efficiency"),
        **base_context,
    }


# ──────────────────────────────────────────────────────────────
# Activity Tracking & Status Switching
# ──────────────────────────────────────────────────────────────
@router.post("/activity/change")
async def change_activity(
    payload: ActivityChangeRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """
    Switches the active work status/activity (e.g. working, meeting, break, long break, discussion).
    Computes duration of the previous activity, updates today's timeline & time breakdown,
    and records an immutable audit log with exact timestamp, date, time, duration, and IP.
    """
    user_id = current_user["id"]
    now_local = now_ist()
    today_str = now_local.strftime("%Y-%m-%d")

    log = await attendance_logs_col.find_one(
        {"user_id": user_id, "date": today_str}, {"_id": 0}
    )
    if not log or not log.get("punch_in_at"):
        raise HTTPException(status_code=400, detail="You must punch in before switching activities.")
    if log.get("punch_out_at"):
        raise HTTPException(status_code=400, detail="You have already punched out for today.")

    new_act = payload.activity
    if new_act not in ACTIVITIES and new_act != "other":
        new_act = "other"

    curr_act = log.get("current_activity", "working")
    curr_started = log.get("current_activity_started_at") or log.get("punch_in_at")
    timeline = list(log.get("activity_timeline") or [])
    prev_duration_mins = 0

    # Resolve effective switch timestamp (supports offline-queued clicks replayed on reconnect)
    effective_dt = now_local
    act_source = "portal_web"
    if payload.offline_queued and payload.occurred_at:
        try:
            parsed_occ = datetime.fromisoformat(str(payload.occurred_at))
            if parsed_occ.tzinfo is None:
                parsed_occ = parsed_occ.replace(tzinfo=IST_TIMEZONE)
            else:
                parsed_occ = parsed_occ.astimezone(IST_TIMEZONE)
            pin_dt = datetime.fromisoformat(log["punch_in_at"])
            if pin_dt.tzinfo is None:
                pin_dt = pin_dt.replace(tzinfo=IST_TIMEZONE)
            if parsed_occ.strftime("%Y-%m-%d") == today_str and parsed_occ >= pin_dt and parsed_occ <= now_local + timedelta(seconds=90):
                effective_dt = min(parsed_occ, now_local)
                act_source = "offline_queued"
        except Exception:
            effective_dt = now_local

    # If an offline switch happened strictly earlier than an already-synced online switch,
    # do not overwrite the newer live status; let the client drop the stale queued item cleanly.
    if act_source == "offline_queued" and curr_started:
        try:
            curr_started_chk = datetime.fromisoformat(curr_started)
            if curr_started_chk.tzinfo is None:
                curr_started_chk = curr_started_chk.replace(tzinfo=IST_TIMEZONE)
            if effective_dt < curr_started_chk:
                summary_existing = compute_activity_summary(timeline, curr_act, curr_started, now_local)
                return {
                    "success": True,
                    "skipped_out_of_order": True,
                    "current_activity": curr_act,
                    "current_activity_meta": get_activity_meta(curr_act),
                    "current_activity_started_at": curr_started,
                    "activity_summary": summary_existing,
                    "activity_timeline": timeline,
                    "excess_break_minutes": summary_existing.get("excess_break_minutes", 0),
                    "personal_work_minutes": summary_existing.get("personal_work_minutes", 0),
                    "extra_required_minutes": summary_existing.get("extra_work_required_minutes", 0),
                    "expected_clock_out_at": log.get("expected_clock_out_at"),
                }
        except Exception:
            pass

    settings = await get_settings()
    act_loc, active_shift = await asyncio.gather(
        _resolve_location_snapshot(
            latitude=payload.latitude,
            longitude=payload.longitude,
            accuracy=payload.accuracy,
            location_label=payload.location_label,
            maps_url=payload.maps_url,
            ip_address=payload.ip_address,
            settings=settings,
            today_str=today_str,
            request=request,
            fallback_ip=log.get("punch_in_ip"),
        ),
        get_employee_active_shift(user_id, now_local.date()),
    )
    in_ip = act_loc["ip_address"]

    if curr_act and curr_started:
        try:
            started_dt = datetime.fromisoformat(curr_started)
            if started_dt.tzinfo is None:
                started_dt = started_dt.replace(tzinfo=IST_TIMEZONE)
            prev_duration_mins = max(0, int((effective_dt - started_dt).total_seconds() // 60))
            seg = {
                "activity": curr_act,
                "label": get_activity_meta(curr_act).get("label", curr_act),
                "started_at": curr_started,
                "ended_at": effective_dt.isoformat(),
                "duration_minutes": prev_duration_mins,
                "duration_str": fmt_mins_to_str(prev_duration_mins),
                "notes": log.get("current_activity_notes") or "",
                "ip_address": in_ip,
            }
            if act_source == "offline_queued":
                seg["offline_queued"] = True
                seg["source"] = "offline_queued"
            timeline.append(seg)
        except Exception as e:
            logger.warning(f"Error closing previous activity: {e}")

    summary = compute_activity_summary(timeline, new_act, effective_dt.isoformat(), now_local)

    update_activity_fields = {
        "current_activity": new_act,
        "current_activity_started_at": effective_dt.isoformat(),
        "current_activity_notes": payload.notes,
        "activity_timeline": timeline,
        "activity_summary": summary,
        "excess_break_minutes": summary.get("excess_break_minutes", 0),
        "personal_work_minutes": summary.get("personal_work_minutes", 0),
        "extra_required_minutes": summary.get("extra_work_required_minutes", 0),
        "updated_at": datetime.now(timezone.utc),
    }
    try:
        exclude_meal = settings.get("exclude_meal_break_from_work_hours", True) is not False
        configured_meal = int(settings.get("meal_break_minutes", 60) or 60) if exclude_meal else 0
        daily_hrs = get_shift_inclusive_hours(active_shift, settings)
        p_in = datetime.fromisoformat(log["punch_in_at"])
        if p_in.tzinfo is None:
            p_in = p_in.replace(tzinfo=IST_TIMEZONE)
        extra_req = int(summary.get("extra_work_required_minutes", 0) or 0)
        update_activity_fields["expected_clock_out_at"] = (
            p_in + timedelta(minutes=int(round(daily_hrs * 60)) + extra_req)
        ).isoformat()
    except Exception:
        pass

    # Insert immutable audit log
    audit_id = str(uuid.uuid4())
    audit_entry = {
        "id": audit_id,
        "user_id": user_id,
        "user_name": current_user.get("name"),
        "employee_id": current_user.get("employee_id"),
        "department": current_user.get("department"),
        "designation": current_user.get("designation") or current_user.get("role"),
        "date": today_str,
        "timestamp": effective_dt.isoformat(),
        "readable_time": effective_dt.strftime("%I:%M %p"),
        "readable_date_time": effective_dt.strftime("%d %b %Y, %I:%M %p"),
        "previous_activity": curr_act,
        "previous_activity_label": get_activity_meta(curr_act).get("label", curr_act),
        "previous_duration_minutes": prev_duration_mins,
        "previous_duration_str": fmt_mins_to_str(prev_duration_mins),
        "new_activity": new_act,
        "new_activity_label": get_activity_meta(new_act).get("label", new_act),
        "action": "switch_activity",
        "notes": payload.notes,
        "custom_label": payload.custom_label,
        "ip_address": in_ip,
        "source": act_source,
        "offline_queued": act_source == "offline_queued",
        "synced_at": now_local.isoformat() if act_source == "offline_queued" else None,
        "created_at": datetime.now(timezone.utc),
    }

    async def _insert_audit():
        try:
            await attendance_activity_logs_col.insert_one(audit_entry)
        except Exception as e:
            logger.warning(f"Error inserting activity audit log: {e}")

    await asyncio.gather(
        attendance_logs_col.update_one(
            {"user_id": user_id, "date": today_str},
            {"$set": update_activity_fields},
        ),
        _insert_audit(),
    )

    ping_result = None
    if payload.latitude is not None or payload.longitude is not None or payload.location_label:
        ping_result = await _append_mid_shift_ping(
            log=log,
            current_user=current_user,
            now_local=now_local,
            snap=act_loc,
            source="activity_change",
            activity=new_act,
            notes=payload.notes or f"Location captured during switch to {get_activity_meta(new_act).get('label', new_act)}",
            min_interval_seconds=0,
        )

    return {
        "success": True,
        "current_activity": new_act,
        "current_activity_meta": get_activity_meta(new_act),
        "current_activity_started_at": effective_dt.isoformat(),
        "previous_activity": curr_act,
        "previous_duration_str": fmt_mins_to_str(prev_duration_mins),
        "activity_summary": summary,
        "activity_timeline": timeline,
        "excess_break_minutes": update_activity_fields.get("excess_break_minutes", 0),
        "personal_work_minutes": update_activity_fields.get("personal_work_minutes", 0),
        "extra_required_minutes": update_activity_fields.get("extra_required_minutes", 0),
        "expected_clock_out_at": update_activity_fields.get("expected_clock_out_at"),
        "mid_shift_checkpoint": ping_result.get("checkpoint") if ping_result else None,
        "audit_entry": {k: v for k, v in audit_entry.items() if k != "_id"},
    }


def _parse_hhmm_on_date(d: date, hhmm: str) -> datetime:
    """Parse HH:MM string on a specific date in IST timezone."""
    try:
        parts = str(hhmm or "").strip().split(":")
        if len(parts) < 2:
            raise ValueError("Invalid HH:MM")
        h, m = int(parts[0]), int(parts[1])
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError("Hour/minute out of range")
        return datetime(d.year, d.month, d.day, h, m, tzinfo=IST_TIMEZONE)
    except Exception:
        raise HTTPException(status_code=400, detail=f"Invalid time format '{hhmm}' (expected HH:MM)")


async def _apply_activity_adjustment(
    *,
    target_user_id: str,
    target_date_str: str,
    activity: str,
    start_time_str: str,
    end_time_str: str,
    reason: str,
    approved_by: dict,
    source: str,
    reg_id: Optional[str] = None,
    decision_note: Optional[str] = None,
) -> dict:
    """Shared non-destructive helper for retroactive activity regularization and HR/Manager overrides.

    Never resets or disrupts an active punched-in employee's punch_in_at or running session.
    """
    if activity not in ACTIVITIES and activity != "other":
        raise HTTPException(status_code=400, detail=f"Unsupported activity '{activity}'")

    d = parse_date(target_date_str)
    interval_start = _parse_hhmm_on_date(d, start_time_str)
    interval_end = _parse_hhmm_on_date(d, end_time_str)
    if interval_start >= interval_end:
        raise HTTPException(status_code=400, detail="End time must be after start time.")

    existing_log = await attendance_logs_col.find_one(
        {"user_id": target_user_id, "date": target_date_str}, {"_id": 0}
    )
    if not existing_log or not existing_log.get("punch_in_at"):
        raise HTTPException(
            status_code=400,
            detail=f"Employee has not punched in on {target_date_str}. Use Missed Punch regularization instead.",
        )

    now_local = now_ist()
    try:
        spliced = splice_activity_interval(
            timeline=list(existing_log.get("activity_timeline") or []),
            current_activity=existing_log.get("current_activity"),
            current_activity_started_at=existing_log.get("current_activity_started_at"),
            punch_in_at=existing_log.get("punch_in_at"),
            punch_out_at=existing_log.get("punch_out_at"),
            new_activity=activity,
            interval_start=interval_start,
            interval_end=interval_end,
            notes=reason,
            source=source,
            ip_address=existing_log.get("punch_in_ip"),
            current_activity_notes=existing_log.get("current_activity_notes"),
            now_dt=now_local,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    settings = await get_settings()
    active_shift = await get_employee_active_shift(target_user_id, d)
    exclude_meal = settings.get("exclude_meal_break_from_work_hours", True) is not False
    configured_meal = int(settings.get("meal_break_minutes", 60) or 60) if exclude_meal else 0
    daily_target = get_shift_inclusive_hours(active_shift, settings)

    summary = spliced["activity_summary"]
    extra_req = int(summary.get("extra_work_required_minutes", 0) or 0)
    personal_mins = int(summary.get("personal_work_minutes", 0) or 0)
    excess_break_mins = int(summary.get("excess_break_minutes", 0) or 0)
    actual_break_mins = int(summary.get("total_break_minutes", 0) or 0)

    set_fields = {
        "activity_timeline": spliced["activity_timeline"],
        "current_activity": spliced["current_activity"],
        "current_activity_started_at": spliced["current_activity_started_at"],
        "activity_summary": summary,
        "actual_break_minutes": actual_break_mins,
        "excess_break_minutes": excess_break_mins,
        "personal_work_minutes": personal_mins,
        "extra_required_minutes": extra_req,
        "has_activity_regularization": True,
        "updated_at": datetime.now(timezone.utc),
    }

    try:
        p_in = datetime.fromisoformat(existing_log["punch_in_at"])
        if p_in.tzinfo is None:
            p_in = p_in.replace(tzinfo=IST_TIMEZONE)
        set_fields["expected_clock_out_at"] = (
            p_in + timedelta(minutes=int(round(daily_target * 60)) + extra_req)
        ).isoformat()
    except Exception:
        pass

    # If the day already has a completed manual punch-out, recompute net hours & overtime cleanly
    if existing_log.get("punch_out_at") and not existing_log.get("auto_punched_out"):
        try:
            p_in = datetime.fromisoformat(existing_log["punch_in_at"])
            if p_in.tzinfo is None:
                p_in = p_in.replace(tzinfo=IST_TIMEZONE)
            p_out = datetime.fromisoformat(existing_log["punch_out_at"])
            if p_out.tzinfo is None:
                p_out = p_out.replace(tzinfo=IST_TIMEZONE)
            gross_min = max(0, int((p_out - p_in).total_seconds() // 60))
            net_info = compute_net_working_minutes(
                gross_min,
                int(settings.get("meal_break_minutes", 60) or 60),
                exclude_meal,
                actual_break_minutes=actual_break_mins,
                personal_work_minutes=personal_mins,
            )
            ot_info = compute_daily_overtime(
                net_info["net_minutes"],
                daily_target_hours=daily_target,
                grace_minutes=int(settings.get("overtime_grace_minutes", 0) or 0),
                overtime_enabled=settings.get("overtime_enabled", True) is not False,
            )
            emp_doc = await users_col.find_one({"id": target_user_id}, {"_id": 0}) or {"id": target_user_id}
            ot_approval = await evaluate_approved_overtime_for_date(
                emp_doc,
                target_date_str,
                ot_info["overtime_minutes"],
                settings=settings,
            )
            set_fields.update({
                "gross_minutes": gross_min,
                "meal_break_minutes": net_info["meal_break_minutes"],
                "total_minutes": net_info["net_minutes"],
                "daily_target_minutes": ot_info["daily_target_minutes"],
                "short_hours": ot_info["short_hours"],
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
            })
        except Exception as exc:
            logger.warning(f"Error recalculating closed-day totals during activity adjustment: {exc}")

    act_meta = get_activity_meta(activity)
    history_entry = {
        "regularization_id": reg_id or str(uuid.uuid4()),
        "request_type": "activity_correction",
        "activity": activity,
        "activity_label": act_meta.get("label", activity),
        "start_time": start_time_str,
        "end_time": end_time_str,
        "duration_minutes": spliced["spliced_duration_minutes"],
        "reason": reason,
        "decision_note": decision_note,
        "source": source,
        "approved_by_id": approved_by.get("id"),
        "approved_by_name": approved_by.get("name"),
        "approved_at": now_local.isoformat(),
    }

    await attendance_logs_col.update_one(
        {"user_id": target_user_id, "date": target_date_str},
        {
            "$set": set_fields,
            "$push": {"regularization_history": history_entry},
        },
    )

    try:
        await attendance_activity_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": target_user_id,
            "user_name": existing_log.get("user_name"),
            "employee_id": existing_log.get("employee_id"),
            "department": existing_log.get("department"),
            "date": target_date_str,
            "timestamp": now_local.isoformat(),
            "readable_time": now_local.strftime("%I:%M %p"),
            "readable_date_time": now_local.strftime("%d %b %Y, %I:%M %p"),
            "previous_activity": existing_log.get("current_activity") or "working",
            "new_activity": activity,
            "new_activity_label": f"{act_meta.get('label', activity)} ({start_time_str}–{end_time_str})",
            "previous_duration_minutes": spliced["spliced_duration_minutes"],
            "previous_duration_str": spliced["spliced_duration_str"],
            "action": "activity_adjusted",
            "notes": f"[{start_time_str}–{end_time_str}] {reason} · Approved by {approved_by.get('name')}",
            "source": source,
            "created_at": datetime.now(timezone.utc),
        })
    except Exception as exc:
        logger.warning(f"Error logging activity adjustment audit: {exc}")

    return {
        "spliced_duration_minutes": spliced["spliced_duration_minutes"],
        "spliced_duration_str": spliced["spliced_duration_str"],
        "activity_summary": summary,
        "expected_clock_out_at": set_fields.get("expected_clock_out_at"),
        "personal_work_minutes": personal_mins,
        "excess_break_minutes": excess_break_mins,
        "extra_required_minutes": extra_req,
    }


@router.post("/activity/admin-adjust")
async def admin_adjust_activity(
    payload: AdminActivityAdjustRequest,
    current_user: dict = Depends(require_any_permission(
        "attendance.update.team", "attendance.update.all"
    )),
):
    """HR / Admin / Reporting Manager direct offline activity entry (single or bulk Wi-Fi outage)."""
    now_local = now_ist()
    target_date_str = payload.date or now_local.strftime("%Y-%m-%d")
    try:
        d = parse_date(target_date_str)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format (YYYY-MM-DD)")
    if d > now_local.date():
        raise HTTPException(status_code=400, detail="Cannot adjust activity for a future date")

    role_lower = str(current_user.get("rbac_role") or current_user.get("role") or "").lower()
    perms = set(current_user.get("permissions") or [])
    is_admin_or_hr = (
        role_lower in ("admin", "admin_owner", "superadmin", "hr_head", "hr_admin", "hr")
        or "attendance.update.all" in perms
        or "*" in perms
    )

    allowed_ids = None
    if not is_admin_or_hr:
        caller_id = current_user["id"]
        caller_identifiers = [x for x in (caller_id, current_user.get("employee_id"), current_user.get("email")) if x]
        subs = await users_col.find(
            {
                "user_type": "internal",
                "$or": [
                    {"reports_to": {"$in": caller_identifiers}},
                    {"reporting_manager_id": {"$in": caller_identifiers}},
                ],
            },
            {"_id": 0, "id": 1},
        ).to_list(300)
        allowed_ids = {s["id"] for s in subs} | {caller_id}

    act_meta = get_activity_meta(payload.activity)
    updated = []
    skipped = []

    for uid in dict.fromkeys(payload.user_ids):
        if allowed_ids is not None and uid not in allowed_ids:
            skipped.append({"user_id": uid, "reason": "Not in your reporting team"})
            continue
        try:
            res = await _apply_activity_adjustment(
                target_user_id=uid,
                target_date_str=target_date_str,
                activity=payload.activity,
                start_time_str=payload.start_time,
                end_time_str=payload.end_time,
                reason=payload.reason,
                approved_by=current_user,
                source="hr_manual_override",
            )
            updated.append({"user_id": uid, **res})
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "title": f"Attendance Status Updated ({act_meta.get('label', payload.activity)})",
                "message": (
                    f"{current_user.get('name')} recorded {act_meta.get('label', payload.activity)} "
                    f"({payload.start_time}–{payload.end_time}) on {target_date_str}. Reason: {payload.reason}"
                ),
                "type": "attendance_activity_override",
                "read": False,
                "created_at": datetime.now(timezone.utc),
            })
        except HTTPException as exc:
            skipped.append({"user_id": uid, "reason": exc.detail})

    try:
        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": current_user["id"],
            "action": "attendance_activity_admin_adjust",
            "entity_type": "attendance_log",
            "entity_id": target_date_str,
            "details": {
                "date": target_date_str,
                "activity": payload.activity,
                "start_time": payload.start_time,
                "end_time": payload.end_time,
                "reason": payload.reason,
                "updated_count": len(updated),
                "skipped": skipped,
            },
            "created_at": datetime.now(timezone.utc),
        })
    except Exception:
        pass

    if not updated and skipped:
        raise HTTPException(status_code=400, detail=skipped[0]["reason"])

    return {
        "success": True,
        "updated_count": len(updated),
        "skipped_count": len(skipped),
        "updated": updated,
        "skipped": skipped,
    }


@router.post("/location-ping")
async def record_mid_shift_location_ping(
    payload: LocationPingRequest,
    request: Request,
    current_user: dict = Depends(require_any_permission("attendance.clock.own")),
):
    """Records an in-between shift GPS location checkpoint while the employee is actively punched in."""
    user_id = current_user["id"]
    now_local = now_ist()
    today_str = now_local.strftime("%Y-%m-%d")

    log = await attendance_logs_col.find_one(
        {"user_id": user_id, "date": today_str}, {"_id": 0}
    )
    if not log or not log.get("punch_in_at") or log.get("punch_out_at"):
        return {"recorded": False, "reason": "not_punched_in"}

    source = (payload.source or "periodic").strip().lower()
    if source in ("periodic", "watch") and (payload.latitude is None or payload.longitude is None):
        return {"recorded": False, "reason": "no_fresh_gps"}

    settings = await get_settings()
    snap = await _resolve_location_snapshot(
        latitude=payload.latitude,
        longitude=payload.longitude,
        accuracy=payload.accuracy,
        location_label=payload.location_label,
        maps_url=payload.maps_url,
        ip_address=payload.ip_address,
        settings=settings,
        today_str=today_str,
        request=request,
        fallback_ip=None,
    )
    if snap["latitude"] is None and not snap["location_label"] and not snap["ip_address"]:
        return {"recorded": False, "reason": "no_location_data"}

    res = await _append_mid_shift_ping(
        log=log,
        current_user=current_user,
        now_local=now_local,
        snap=snap,
        source=source,
        activity=payload.activity,
        notes=payload.notes,
        min_interval_seconds=0 if source == "manual" else 120,
        device_session_id=payload.device_session_id,
        device_label=_summarize_user_agent(request.headers.get("user-agent", "")[:300]),
    )
    return {
        "status": "success",
        **res,
    }


# ──────────────────────────────────────────────────────────────
# Activity Audit Logs (Scoped: Employee, Reporting Manager, Admin/HR Head)
# ──────────────────────────────────────────────────────────────
@router.get("/activity/audit-logs")
async def get_activity_audit_logs(
    target_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    user_id: Optional[str] = None,
    department: Optional[str] = None,
    activity: Optional[str] = None,
    limit: int = Query(default=100, le=500),
    current_user: dict = Depends(get_current_user),
):
    """
    Returns activity audit logs with full date & time history, duration, notes, and IP.
    Scope:
    - Admin, HR Head: can view all company employees across all departments.
    - Reporting Manager: can view their particular assigned subordinates.
    - Regular Employee: can view only their own activity audit log.
    """
    caller_id = current_user["id"]
    caller_emp_id = current_user.get("employee_id")
    caller_email = current_user.get("email")
    role = str(current_user.get("role", "")).lower()
    rbac_role = str(current_user.get("rbac_role", "")).lower()
    perms = set(current_user.get("permissions", []))

    is_admin_or_hr = (
        role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr") or
        rbac_role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr") or
        "system.view.all" in perms or
        "attendance.view.all" in perms
    )

    query: Dict[str, Any] = {}

    if is_admin_or_hr:
        if user_id and user_id != "all":
            query["user_id"] = user_id
        if department and department != "all":
            query["department"] = department.strip().lower()
    else:
        # Check if caller is reporting manager of anyone
        reports_match = [
            {"reports_to": caller_id},
            {"reporting_manager_id": caller_id},
        ]
        if caller_emp_id:
            reports_match.append({"reports_to": caller_emp_id})
            reports_match.append({"reporting_manager_id": caller_emp_id})
        if caller_email:
            reports_match.append({"reports_to": caller_email})
            reports_match.append({"reporting_manager_id": caller_email})

        subordinates = await users_col.find(
            {"user_type": "internal", "$or": reports_match},
            {"_id": 0, "id": 1, "name": 1}
        ).to_list(300)

        subordinate_ids = {s["id"] for s in subordinates}
        allowed_ids = {caller_id} | subordinate_ids

        if user_id and user_id != "all":
            if user_id not in allowed_ids:
                raise HTTPException(
                    status_code=403,
                    detail="Access restricted: You can only view audit logs for yourself and your direct reportees."
                )
            query["user_id"] = user_id
        else:
            query["user_id"] = {"$in": list(allowed_ids)}

    if target_date and target_date != "all":
        query["date"] = target_date
    elif start_date and end_date:
        query["date"] = {"$gte": start_date, "$lte": end_date}
    elif start_date:
        query["date"] = {"$gte": start_date}

    if activity and activity != "all":
        query["$or"] = [{"new_activity": activity}, {"previous_activity": activity}]

    logs = await attendance_activity_logs_col.find(
        query, {"_id": 0}
    ).sort("timestamp", -1).to_list(limit)

    return {
        "total": len(logs),
        "target_date": target_date,
        "logs": logs,
    }


# ──────────────────────────────────────────────────────────────
# AI Workforce Efficiency Advisor (Focus More / Do Less / Good)
# ──────────────────────────────────────────────────────────────
@router.post("/activity/ai-insights")
async def get_ai_efficiency_insights(
    payload: AIEfficiencyRequest,
    current_user: dict = Depends(get_current_user),
):
    """
    Evaluates employee activity distribution and generates actionable AI efficiency advice:
    - What to focus more on
    - What to do less of
    - If balanced, gives praise and confirms everything is good.
    Accessible to:
    - The Employee themselves
    - Their Reporting Manager
    - Admin & HR Head (can view any employee)
    """
    target_uid = payload.user_id or current_user["id"]
    target_date = payload.date or today_ist_str()

    caller_id = current_user["id"]
    role = str(current_user.get("role", "")).lower()
    rbac_role = str(current_user.get("rbac_role", "")).lower()
    perms = set(current_user.get("permissions", []))
    is_admin_or_hr = (
        role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr") or
        rbac_role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr") or
        "system.view.all" in perms or
        "attendance.view.all" in perms
    )

    if target_uid != caller_id and not is_admin_or_hr:
        target_doc = await users_col.find_one(
            {"id": target_uid},
            {"_id": 0, "reports_to": 1, "reporting_manager_id": 1, "reporting_manager": 1}
        )
        mgr_vals = set(filter(None, [
            target_doc.get("reports_to") if target_doc else None,
            target_doc.get("reporting_manager_id") if target_doc else None,
            target_doc.get("reporting_manager") if target_doc else None,
        ]))
        caller_identifiers = set(filter(None, [
            caller_id,
            current_user.get("employee_id"),
            current_user.get("email"),
            current_user.get("name"),
        ]))
        is_my_subordinate = bool(mgr_vals & caller_identifiers)
        if not is_my_subordinate:
            raise HTTPException(
                status_code=403,
                detail="Access restricted: You can only view AI insights for yourself and your direct reportees."
            )

    target_user_doc = await users_col.find_one(
        {"id": target_uid},
        {"_id": 0, "name": 1, "department": 1, "designation": 1, "role": 1, "employee_id": 1}
    )
    if not target_user_doc:
        target_user_doc = current_user

    log = await attendance_logs_col.find_one(
        {"user_id": target_uid, "date": target_date}, {"_id": 0}
    )
    if not log:
        raise HTTPException(
            status_code=404,
            detail=f"No attendance record found for {target_user_doc.get('name', 'Employee')} on {target_date}."
        )

    timeline = log.get("activity_timeline") or []
    curr_act = log.get("current_activity", "working")
    curr_started = log.get("current_activity_started_at")
    now_local = now_ist()

    summary = compute_activity_summary(timeline, curr_act, curr_started, now_local)

    # Generate AI insights using Perplexity / heuristic fallback
    insights = await generate_ai_efficiency_advisor(
        user_doc=target_user_doc,
        attendance_log=log,
        summary=summary,
        timeline=timeline,
    )

    # Persist in attendance log for quick display
    await attendance_logs_col.update_one(
        {"user_id": target_uid, "date": target_date},
        {"$set": {
            "ai_efficiency": insights,
            "activity_summary": summary,
        }}
    )

    return {
        "success": True,
        "employee_name": target_user_doc.get("name"),
        "employee_id": target_user_doc.get("employee_id"),
        "department": target_user_doc.get("department"),
        "date": target_date,
        "activity_summary": summary,
        "insights": insights,
    }


# ──────────────────────────────────────────────────────────────
# My month — calendar view
# ──────────────────────────────────────────────────────────────
async def _get_month_data(user_id: str, year: int, month: int):
    import calendar
    ym = f"{year:04d}-{month:02d}"
    settings = await get_settings()
    weekly_off = settings.get("weekly_off_days", [6])

    user_doc = await users_col.find_one({"id": user_id}, {"_id": 0, "department": 1})
    department = user_doc.get("department") if user_doc else None
    dept_policies = settings.get("department_saturday_policies", {})

    logs_by_date = {}
    async for log in attendance_logs_col.find(
        {"user_id": user_id, "year_month": ym}, {"_id": 0}
    ):
        logs_by_date[log["date"]] = log

    holidays = {}
    async for h in holidays_col.find({"year": year}, {"_id": 0}):
        if h["date"].startswith(ym):
            holidays[h["date"]] = h

    leaves_by_date = {}
    async for lr in leave_requests_col.find({
        "user_id": user_id,
        "status": {"$in": ["approved", "pending", "pending_l1", "pending_final"]},
    }, {"_id": 0}):
        try:
            counted = lr.get("counted_dates")
            if counted and isinstance(counted, list) and len(counted) > 0:
                for cd in counted:
                    if cd.startswith(ym):
                        leaves_by_date[cd] = lr
            else:
                from_d = parse_date(lr["from_date"])
                to_d = parse_date(lr["to_date"])
                d = from_d
                while d <= to_d:
                    if d.strftime("%Y-%m") == ym:
                        leaves_by_date[d.strftime("%Y-%m-%d")] = lr
                    d = d + timedelta(days=1)
        except Exception:
            continue

    lwp_dates = set()
    async for lw in lwp_records_col.find(
        {"user_id": user_id, "date": {"$regex": f"^{ym}"}}, {"_id": 0, "date": 1}
    ):
        lwp_dates.add(lw["date"])

    wfh_by_date = {}
    async for wr in wfh_requests_col.find(
        {"user_id": user_id, "year_month": ym, "status": "approved"}, {"_id": 0}
    ):
        for ds in (wr.get("dates") or []):
            wfh_by_date[ds] = wr

    # Policy 14.6: Suspension windows — days marked 'Suspended', NOT 'Absent' (unless cleared -> normal duty)
    suspension_windows = []
    async for sw in db["policy14_subsistence_payroll"].find(
        {"employee_user_id": user_id, "status": {"$ne": "cleared_backpay_credited"}},
        {"_id": 0, "start_date": 1, "end_date": 1, "case_number": 1},
    ):
        if sw.get("start_date"):
            suspension_windows.append(sw)

    await auto_punch_out_unclosed_shifts(user_id=user_id)
    await flag_missed_checkouts(user_id=user_id)

    _, days_in_month = calendar.monthrange(year, month)

    days = []
    counters = {
        "present": 0, "absent": 0, "late": 0, "half_day": 0, "leave": 0,
        "holiday": 0, "weekly_off": 0, "lwp": 0, "future": 0,
        "wfh": 0, "incomplete": 0, "grace_used": 0,
        "total_hours": 0,
        "overtime_days": 0,
        "total_overtime_minutes": 0,
        "total_overtime_hours": 0.0,
        "approved_overtime_minutes": 0,
        "approved_overtime_hours": 0.0,
    }
    raw_daily = float(settings.get("min_work_hours") or 9.0)
    daily_target_hours = 9.0 if raw_daily == 8.0 else raw_daily
    weekly_target_hours = float(settings.get("weekly_work_hours") or 48.0)
    ot_grace = int(settings.get("overtime_grace_minutes", 0) or 0)
    ot_enabled = settings.get("overtime_enabled", True) is not False

    today = now_ist().date()
    for dnum in range(1, days_in_month + 1):
        d = date(year, month, dnum)
        date_str = d.strftime("%Y-%m-%d")
        is_future = d > today
        is_wo = is_weekly_off(d, weekly_off, department, dept_policies)
        is_h = date_str in holidays
        log = logs_by_date.get(date_str)
        leave = leaves_by_date.get(date_str)
        is_lwp = date_str in lwp_dates
        is_paid = bool(is_wo or is_h)

        day = {
            "date": date_str,
            "day_of_month": dnum,
            "day_of_week": d.weekday(),
            "is_future": is_future,
            "is_weekly_off": is_wo,
            "is_holiday": is_h,
            "holiday_name": holidays[date_str]["name"] if is_h else None,
            "is_lwp": is_lwp,
            "is_paid": is_paid,
        }

        if is_future:
            day["status"] = "future"
            counters["future"] += 1
        elif is_wo:
            day["status"] = "weekly_off"
            day["is_paid"] = True  # Weekly offs (Sundays + authorized Saturdays) are paid monthly leaves, no salary cut
            counters["weekly_off"] += 1
        elif is_h:
            day["status"] = "holiday"
            day["is_paid"] = True
            counters["holiday"] += 1
        elif is_lwp:
            day["status"] = "lwp"
            counters["lwp"] += 1
        elif leave:
            day["status"] = "leave"
            day["leave_type"] = leave.get("leave_type_key")
            day["leave_status"] = leave.get("status")
            counters["leave"] += 1
        elif log:
            if log.get("missed_punch_out") or log.get("status") == "incomplete":
                day["status"] = "incomplete"
                counters["incomplete"] += 1
            elif log.get("status") == "half_day":
                day["status"] = "half_day"
                counters["half_day"] += 1
            elif log.get("is_late"):
                day["status"] = "late"
                counters["late"] += 1
                counters["present"] += 1
            elif log.get("work_mode") == "wfh" or date_str in wfh_by_date:
                day["status"] = "wfh"
                counters["wfh"] += 1
                counters["present"] += 1
            else:
                day["status"] = "present"
                counters["present"] += 1
            if log.get("within_grace"):
                day["within_grace"] = True
                day["raw_delay_minutes"] = log.get("raw_delay_minutes", 0)
                counters["grace_used"] += 1
            day["missed_punch_out"] = bool(log.get("missed_punch_out"))
            day["gross_minutes"] = log.get("gross_minutes")
            day["meal_break_minutes"] = log.get("meal_break_minutes", 0)
            day["wfh_approved"] = bool(log.get("wfh_approved") or (date_str in wfh_by_date))
            day["punch_in"] = log.get("punch_in_at", "")[11:16] if log.get("punch_in_at") else None
            day["punch_out"] = log.get("punch_out_at", "")[11:16] if log.get("punch_out_at") else None
            day["punch_in_at"] = log.get("punch_in_at")
            day["punch_out_at"] = log.get("punch_out_at")
            day["punch_in_location"] = log.get("punch_in_location")
            day["punch_in_lat"] = log.get("punch_in_lat")
            day["punch_in_lng"] = log.get("punch_in_lng")
            day["punch_in_accuracy"] = log.get("punch_in_accuracy")
            day["punch_in_maps_url"] = log.get("punch_in_maps_url") or (f"https://www.google.com/maps?q={log['punch_in_lat']},{log['punch_in_lng']}" if log.get("punch_in_lat") and log.get("punch_in_lng") else None)
            day["punch_in_ip"] = log.get("punch_in_ip")

            # Enrich/re-evaluate with office distance + Office Wi-Fi IP verification
            off_lat = float(settings.get("office_latitude", DEFAULT_OFFICE_SETTINGS["office_latitude"]))
            off_lng = float(settings.get("office_longitude", DEFAULT_OFFICE_SETTINGS["office_longitude"]))
            off_radius = float(settings.get("office_radius_meters", DEFAULT_OFFICE_SETTINGS["office_radius_meters"]))
            off_name = str(settings.get("office_name", DEFAULT_OFFICE_SETTINGS["office_name"]))
            month_office_ips = await get_effective_office_ips(settings, log.get("date"))
            in_dist = log.get("punch_in_distance_meters")
            in_label = log.get("punch_in_distance_label")
            in_is_off = log.get("punch_in_is_at_office")
            if (log.get("punch_in_lat") is not None and log.get("punch_in_lng") is not None) or log.get("punch_in_ip"):
                in_info = compute_office_distance_info(
                    log.get("punch_in_lat"), log.get("punch_in_lng"), off_lat, off_lng, off_radius, off_name,
                    ip_address=log.get("punch_in_ip"), accuracy=log.get("punch_in_accuracy"),
                    office_allowed_ips=month_office_ips,
                )
                if in_info["distance_meters"] is not None or in_info["is_at_office"] is not None:
                    in_dist = in_info["distance_meters"]
                    in_label = in_info["distance_label"]
                    in_is_off = in_info["is_at_office"]
                    if in_is_off:
                        day["punch_in_location"] = "Ladhani Education & Migration Services, Laxmi Chambers, Naupada, Thane (400602)"
            day["punch_in_distance_meters"] = in_dist
            day["punch_in_distance_label"] = in_label
            day["punch_in_is_at_office"] = in_is_off
            day["office_name"] = off_name

            day["punch_out_location"] = log.get("punch_out_location")
            day["punch_out_lat"] = log.get("punch_out_lat")
            day["punch_out_lng"] = log.get("punch_out_lng")
            day["punch_out_accuracy"] = log.get("punch_out_accuracy")
            day["punch_out_maps_url"] = log.get("punch_out_maps_url") or (f"https://www.google.com/maps?q={log['punch_out_lat']},{log['punch_out_lng']}" if log.get("punch_out_lat") and log.get("punch_out_lng") else None)
            day["punch_out_ip"] = log.get("punch_out_ip")
            out_dist = log.get("punch_out_distance_meters")
            out_label = log.get("punch_out_distance_label")
            out_is_off = log.get("punch_out_is_at_office")
            if out_dist is None and log.get("punch_out_lat") and log.get("punch_out_lng"):
                out_info = compute_office_distance_info(
                    log["punch_out_lat"], log["punch_out_lng"], off_lat, off_lng, off_radius, off_name,
                    ip_address=log.get("punch_out_ip"), accuracy=log.get("punch_out_accuracy"),
                    office_allowed_ips=await get_effective_office_ips(settings, date_str),
                )
                out_dist = out_info["distance_meters"]
                out_label = out_info["distance_label"]
                out_is_off = out_info["is_at_office"]
            day["punch_out_distance_meters"] = out_dist
            day["punch_out_distance_label"] = out_label
            day["punch_out_is_at_office"] = out_is_off
            day["mid_shift_locations"] = log.get("mid_shift_locations") or []
            day["mid_shift_locations_count"] = len(day["mid_shift_locations"])
            day["last_location_ping"] = _enrich_ping_freshness(
                log.get("last_location_ping"),
                now_ist(),
                punch_in_ip=log.get("punch_in_ip"),
                punch_in_device_id=log.get("punch_in_device_session_id"),
            )
            day["total_minutes"] = log.get("total_minutes")
            day["late_by_minutes"] = log.get("late_by_minutes", 0)
            day["work_mode"] = log.get("work_mode")
            day["short_hours"] = log.get("short_hours", False)
            day["auto_punched_out"] = bool(log.get("auto_punched_out", False))
            day["auto_punch_out_reason"] = log.get("auto_punch_out_reason")
            day["punch_out_source"] = log.get("punch_out_source")
            day["calculated_until_at"] = log.get("calculated_until_at")
            day["calculated_time_rule"] = log.get("calculated_time_rule")
            day["original_punch_in_at"] = log.get("original_punch_in_at")
            day["original_punch_out_at"] = log.get("original_punch_out_at")
            day["original_auto_punched_out"] = bool(log.get("original_auto_punched_out", False))
            day["punch_in_regularized"] = bool(log.get("punch_in_regularized", False))
            day["punch_out_regularized"] = bool(log.get("punch_out_regularized", False))
            day["real_punch_in_at"] = log.get("real_punch_in_at")
            day["real_punch_out_at"] = log.get("real_punch_out_at")
            day["regularization_type"] = log.get("regularization_type")
            day["regularization_reason"] = log.get("regularization_reason")
            day["regularized_by_name"] = log.get("regularized_by_name")
            day["regularized_at"] = log.get("regularized_at")
            day["regularization_history"] = log.get("regularization_history") or []
            tot_m = log.get("total_minutes")
            if log.get("overtime_minutes") is not None:
                ot_mins = int(log.get("overtime_minutes") or 0)
            elif tot_m is not None:
                ot_calc = compute_daily_overtime(
                    tot_m,
                    daily_target_hours=daily_target_hours,
                    grace_minutes=ot_grace,
                    overtime_enabled=ot_enabled,
                )
                ot_mins = ot_calc["overtime_minutes"]
            else:
                ot_mins = 0
            day["overtime_minutes"] = ot_mins
            day["overtime_hours"] = round(ot_mins / 60.0, 2)
            day["overtime_str"] = format_duration_minutes(ot_mins)
            day["is_overtime"] = ot_mins > 0
            app_ot = int(log.get("payable_overtime_minutes") or log.get("approved_overtime_minutes") or 0)
            day["approved_overtime_minutes"] = app_ot
            day["approved_overtime_str"] = format_duration_minutes(app_ot)
            day["overtime_amount_inr"] = int(log.get("overtime_amount_inr") or 0)
            day["overtime_compensation_type"] = log.get("overtime_compensation_type")
            if app_ot > 0:
                counters["approved_overtime_minutes"] += app_ot
            if ot_mins > 0:
                counters["overtime_days"] += 1
                counters["total_overtime_minutes"] += ot_mins
            if tot_m:
                counters["total_hours"] += tot_m / 60
        elif date_str in wfh_by_date:
            day["status"] = "wfh"
            day["wfh_approved"] = True
            day["wfh_type"] = wfh_by_date[date_str].get("wfh_type", "regular")
            counters["wfh"] += 1
        else:
            day["status"] = "absent"
            counters["absent"] += 1

        days.append(day)

    counters["total_hours"] = round(counters["total_hours"], 1)
    counters["total_overtime_hours"] = round(counters["total_overtime_minutes"] / 60.0, 1)
    counters["total_overtime_str"] = format_duration_minutes(counters["total_overtime_minutes"])
    counters["approved_overtime_hours"] = round(counters["approved_overtime_minutes"] / 60.0, 1)
    counters["approved_overtime_str"] = format_duration_minutes(counters["approved_overtime_minutes"])

    # Weekly breakdown for this month (Mon-Sun against 48h/week standard)
    weekly_target_mins = max(1, int(round(weekly_target_hours * 60)))
    seen_week_starts = []
    weekly_map = {}
    for day in days:
        d_obj = parse_date(day["date"])
        mon_d = get_week_monday(d_obj)
        mon_s = mon_d.strftime("%Y-%m-%d")
        if mon_s not in weekly_map:
            seen_week_starts.append(mon_s)
            sun_s = (mon_d + timedelta(days=6)).strftime("%Y-%m-%d")
            sat_s = (mon_d + timedelta(days=5)).strftime("%Y-%m-%d")
            weekly_map[mon_s] = {
                "week_start": mon_s,
                "week_end": sat_s,
                "week_end_sunday": sun_s,
                "worked_minutes": 0,
                "daily_overtime_minutes": 0,
                "days_worked": 0,
            }
        tot_m = int(day.get("total_minutes") or 0)
        if tot_m > 0:
            weekly_map[mon_s]["worked_minutes"] += tot_m
            weekly_map[mon_s]["days_worked"] += 1
        weekly_map[mon_s]["daily_overtime_minutes"] += int(day.get("overtime_minutes") or 0)

    weekly_breakdown = []
    for mon_s in seen_week_starts:
        wb = weekly_map[mon_s]
        wm = wb["worked_minutes"]
        w_ot = max(0, wm - weekly_target_mins) if ot_enabled else 0
        if ot_enabled and ot_grace > 0 and w_ot <= ot_grace:
            w_ot = 0
        weekly_breakdown.append({
            **wb,
            "worked_hours": round(wm / 60.0, 1),
            "worked_str": format_duration_minutes(wm),
            "weekly_target_hours": weekly_target_hours,
            "remaining_minutes": max(0, weekly_target_mins - wm),
            "remaining_str": format_duration_minutes(max(0, weekly_target_mins - wm)),
            "weekly_overtime_minutes": w_ot,
            "weekly_overtime_hours": round(w_ot / 60.0, 1),
            "weekly_overtime_str": format_duration_minutes(w_ot),
            "daily_overtime_str": format_duration_minutes(wb["daily_overtime_minutes"]),
            "is_weekly_target_met": wm >= weekly_target_mins,
            "is_weekly_overtime": w_ot > 0,
            "progress_pct": min(100.0, round((wm / weekly_target_mins) * 100.0, 1)),
        })

    current_week_summary = await compute_weekly_hours_summary(
        user_id=user_id,
        target_date=today,
        daily_target_hours=daily_target_hours,
        weekly_target_hours=weekly_target_hours,
        overtime_grace_minutes=ot_grace,
        overtime_enabled=ot_enabled,
    )
    late_marks = await get_late_marks_count(user_id, ym)
    wfh_usage = await get_wfh_monthly_usage(user_id, ym, settings)

    return {
        "year": year,
        "month": month,
        "year_month": ym,
        "days": days,
        "counters": counters,
        "weekly_breakdown": weekly_breakdown,
        "current_week_summary": current_week_summary,
        "late_marks": late_marks,
        "wfh_usage": wfh_usage,
        "settings": {
            "office_start_time": settings["office_start_time"],
            "office_end_time": settings["office_end_time"],
            "min_work_hours": daily_target_hours,
            "weekly_work_hours": weekly_target_hours,
            "overtime_enabled": ot_enabled,
            "overtime_grace_minutes": ot_grace,
            "late_threshold_minutes": settings["late_threshold_minutes"],
            "late_marks_for_leave_deduction": settings["late_marks_for_leave_deduction"],
        },
    }


@router.get("/my-month")
async def my_month(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    current_user: dict = Depends(get_current_user),
):
    return await _get_month_data(current_user["id"], year, month)


@router.get("/user/{user_id}/month")
async def user_month(
    user_id: str,
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    current_user: dict = Depends(require_any_permission(
        "attendance.view.team", "attendance.view.dept", "attendance.view.all"
    )),
):
    return await _get_month_data(user_id, year, month)


# ──────────────────────────────────────────────────────────────
# Today's attendance (HR/admin)
# ──────────────────────────────────────────────────────────────
@router.get("/today")
async def today_attendance(
    department: Optional[str] = None,
    current_user: dict = Depends(require_any_permission(
        "attendance.view.team", "attendance.view.dept", "attendance.view.all"
    )),
):
    today_str = today_ist_str()
    user_query = {"user_type": "internal", "status": "active"}
    if department:
        user_query["department"] = department

    employees = []
    async for u in users_col.find(user_query, {
        "_id": 0, "id": 1, "name": 1, "email": 1, "department": 1,
        "rbac_role": 1, "designation": 1, "employee_id": 1, "avatar_url": 1,
    }):
        employees.append(u)

    user_ids = [u["id"] for u in employees]
    logs = {}
    async for log in attendance_logs_col.find(
        {"user_id": {"$in": user_ids}, "date": today_str}, {"_id": 0}
    ):
        logs[log["user_id"]] = log

    on_leave = set()
    async for lr in leave_requests_col.find({
        "user_id": {"$in": user_ids},
        "status": "approved",
        "from_date": {"$lte": today_str},
        "to_date": {"$gte": today_str},
    }, {"_id": 0, "user_id": 1}):
        on_leave.add(lr["user_id"])

    out = []
    counts = {"present": 0, "late": 0, "absent": 0, "leave": 0, "wfh": 0, "half_day": 0}
    for e in employees:
        log = logs.get(e["id"])
        if e["id"] in on_leave:
            status = "leave"
            counts["leave"] += 1
        elif log:
            if log.get("status") == "half_day" or log.get("late_marked_half_day"):
                status = "half_day"
                counts["half_day"] += 1
            elif log.get("is_late"):
                status = "late"
                counts["late"] += 1
            else:
                status = "present"
                counts["present"] += 1
            if log.get("work_mode") == "wfh":
                counts["wfh"] += 1
        else:
            status = "absent"
            counts["absent"] += 1
        in_lat = log.get("punch_in_lat") if log else None
        in_lng = log.get("punch_in_lng") if log else None
        out_lat = log.get("punch_out_lat") if log else None
        out_lng = log.get("punch_out_lng") if log else None
        tot_mins = log.get("total_minutes") if log else None
        work_str = (f"{tot_mins // 60}h {tot_mins % 60}m" if tot_mins is not None else ("In Progress" if log and log.get("punch_in_at") and not log.get("punch_out_at") else "0h 0m"))

        out.append({
            **e,
            "status": status,
            "punch_in": (log.get("punch_in_at", "")[11:16] if log and log.get("punch_in_at") else None),
            "punch_out": (log.get("punch_out_at", "")[11:16] if log and log.get("punch_out_at") else None),
            "punch_in_at": log.get("punch_in_at") if log else None,
            "punch_out_at": log.get("punch_out_at") if log else None,
            "punch_in_location": log.get("punch_in_location") if log else None,
            "punch_in_lat": in_lat,
            "punch_in_lng": in_lng,
            "punch_in_accuracy": log.get("punch_in_accuracy") if log else None,
            "punch_in_maps_url": (log.get("punch_in_maps_url") or (f"https://www.google.com/maps?q={in_lat},{in_lng}" if in_lat and in_lng else None)) if log else None,
            "punch_in_ip": log.get("punch_in_ip") if log else None,
            "punch_out_location": log.get("punch_out_location") if log else None,
            "punch_out_lat": out_lat,
            "punch_out_lng": out_lng,
            "punch_out_accuracy": log.get("punch_out_accuracy") if log else None,
            "punch_out_maps_url": (log.get("punch_out_maps_url") or (f"https://www.google.com/maps?q={out_lat},{out_lng}" if out_lat and out_lng else None)) if log else None,
            "punch_out_ip": log.get("punch_out_ip") if log else None,
            "punch_out_distance_meters": log.get("punch_out_distance_meters") if log else None,
            "punch_out_distance_label": log.get("punch_out_distance_label") if log else None,
            "punch_out_is_at_office": log.get("punch_out_is_at_office") if log else None,
            "mid_shift_locations": (log.get("mid_shift_locations") or []) if log else [],
            "mid_shift_locations_count": len(log.get("mid_shift_locations") or []) if log else 0,
            "last_location_ping": _enrich_ping_freshness(
                log.get("last_location_ping"),
                now_ist(),
                punch_in_ip=log.get("punch_in_ip"),
                punch_in_device_id=log.get("punch_in_device_session_id"),
            ) if log else None,
            "late_by_minutes": log.get("late_by_minutes", 0) if log else 0,
            "work_mode": log.get("work_mode") if log else None,
            "total_minutes": tot_mins,
            "work_hours_str": work_str,
            "short_hours": log.get("short_hours", False) if log else False,
            "overtime_minutes": (log.get("overtime_minutes") or 0) if log else 0,
            "overtime_str": (log.get("overtime_str") or format_duration_minutes(log.get("overtime_minutes") or 0)) if log else "0h 0m",
            "is_overtime": bool(log.get("is_overtime")) if log else False,
        })

    return {
        "date": today_str,
        "total_employees": len(employees),
        "counts": counts,
        "employees": out,
    }


# ──────────────────────────────────────────────────────────────
# Team & Organization Attendance Punch History
# (Visible to Admin, HR Head, and Employee Reporting Managers)
# ──────────────────────────────────────────────────────────────
@router.get("/team-history")
async def get_team_attendance_history(
    target_date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    department: Optional[str] = None,
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """
    Returns full punch-in / punch-out attendance history with exact location,
    coordinates, Google Maps links, completed work hours, and IP addresses.
    Scope:
    - Admin, HR Head, HR Executive: All employees across company or department
    - Department Lead: All employees in their department
    - Reporting Manager: Direct reports assigned under them
    """
    user_id = current_user["id"]
    emp_id = current_user.get("employee_id")
    email = current_user.get("email")
    role = str(current_user.get("role", "")).lower()
    rbac_role = str(current_user.get("rbac_role", "")).lower()
    perms = set(current_user.get("permissions", []))

    # Strictly Admin and HR Head only for organization-wide oversight
    is_admin_or_hr = (
        role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr") or
        rbac_role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr") or
        "system.view.all" in perms or
        "attendance.view.all" in perms
    )
    is_dept_head = "attendance.view.dept" in perms
    has_team_view = "attendance.view.team" in perms

    # Build user query based on permissions
    if is_admin_or_hr:
        user_query = {"user_type": "internal"}
        if department and department != "all":
            user_query["department"] = department.strip().lower()
    elif is_dept_head:
        user_dept = str(current_user.get("department", "")).strip().lower()
        user_query = {"user_type": "internal", "department": user_dept}
    else:
        # Reporting manager: verify if this user actually has assigned subordinates
        reports_match = [
            {"reports_to": user_id},
            {"reporting_manager_id": user_id},
        ]
        if emp_id:
            reports_match.append({"reports_to": emp_id})
            reports_match.append({"reporting_manager_id": emp_id})
        if email:
            reports_match.append({"reports_to": email})
            reports_match.append({"reporting_manager_id": email})

        subordinates_count = await users_col.count_documents({
            "user_type": "internal",
            "$or": reports_match
        })
        if subordinates_count == 0 and not has_team_view:
            raise HTTPException(
                status_code=403,
                detail="Access restricted: Only HR Head and Admin can view this."
            )

        user_query = {"user_type": "internal", "$or": reports_match}

    # Fetch all internal managers for name lookup
    managers_map = {}
    async for u in users_col.find(
        {"user_type": "internal"},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1}
    ):
        managers_map[u["id"]] = u.get("name")
        if u.get("employee_id"):
            managers_map[u["employee_id"]] = u.get("name")
        if u.get("email"):
            managers_map[u["email"]] = u.get("name")

    users_map = {}
    async for u in users_col.find(
        user_query,
        {"_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1, "reports_to": 1, "department": 1, "designation": 1, "role": 1, "status": 1}
    ):
        users_map[u["id"]] = u

    # If reporting manager also wants to see their own status or has no reports yet
    if not is_admin_or_hr:
        users_map[user_id] = {
            "id": user_id,
            "name": current_user.get("name"),
            "email": current_user.get("email"),
            "employee_id": current_user.get("employee_id"),
            "department": current_user.get("department"),
            "role": current_user.get("role"),
            "designation": current_user.get("designation"),
            "status": "active",
        }

    allowed_user_ids = list(users_map.keys())

    # Build attendance query
    log_query = {"user_id": {"$in": allowed_user_ids}}

    if employee_id and employee_id != "all":
        matched_id = next((uid for uid, u in users_map.items() if uid == employee_id or u.get("employee_id") == employee_id), employee_id)
        log_query["user_id"] = matched_id

    # Date filter
    if target_date and target_date != "all":
        log_query["date"] = target_date
    elif start_date and end_date:
        log_query["date"] = {"$gte": start_date, "$lte": end_date}
    elif start_date:
        log_query["date"] = {"$gte": start_date}

    if status and status != "all":
        log_query["status"] = status

    # Catch up any past-date unclosed shifts (never touches today's active shifts before 10:00 PM IST)
    await auto_punch_out_unclosed_shifts(force=False)

    logs = await attendance_logs_col.find(log_query, {"_id": 0}).sort([("date", -1), ("punch_in_at", -1)]).to_list(1000)

    settings = await get_settings()
    off_lat = float(settings.get("office_latitude", DEFAULT_OFFICE_SETTINGS["office_latitude"]))
    off_lng = float(settings.get("office_longitude", DEFAULT_OFFICE_SETTINGS["office_longitude"]))
    off_radius = float(settings.get("office_radius_meters", DEFAULT_OFFICE_SETTINGS["office_radius_meters"]))
    off_name = str(settings.get("office_name", DEFAULT_OFFICE_SETTINGS["office_name"]))
    off_addr = str(settings.get("office_address", DEFAULT_OFFICE_SETTINGS["office_address"]))
    effective_office_ips = await get_effective_office_ips(settings, target_date if (target_date and target_date != "all") else today_ist_str())

    records = []
    punched_user_ids_on_target_date = set()
    summary = {
        "total_records": len(logs),
        "present": 0,
        "late": 0,
        "short_hours": 0,
        "half_day": 0,
        "overtime_count": 0,
        "total_overtime_minutes": 0,
        "total_overtime_hours": 0.0,
        "in_progress": 0,
        "completed": 0,
        "total_hours": 0.0,
    }
    raw_daily = float(settings.get("min_work_hours") or 9.0)
    daily_target_hours = 9.0 if raw_daily == 8.0 else raw_daily
    ot_grace = int(settings.get("overtime_grace_minutes", 0) or 0)
    ot_enabled = settings.get("overtime_enabled", True) is not False

    now_local = now_ist()

    for log in logs:
        uid = log["user_id"]
        u = users_map.get(uid, {})
        mgr_key = u.get("reports_to")
        mgr_name = managers_map.get(mgr_key) or mgr_key or "—"
        tot_mins = log.get("total_minutes")
        if tot_mins is not None:
            summary["total_hours"] += tot_mins / 60
            hrs_str = f"{tot_mins // 60}h {tot_mins % 60}m"
            if log.get("overtime_minutes") is not None:
                ot_mins = int(log.get("overtime_minutes") or 0)
            else:
                ot_mins = compute_daily_overtime(
                    tot_mins,
                    daily_target_hours=daily_target_hours,
                    grace_minutes=ot_grace,
                    overtime_enabled=ot_enabled,
                )["overtime_minutes"]
            if ot_mins > 0:
                summary["overtime_count"] += 1
                summary["total_overtime_minutes"] += ot_mins
        else:
            hrs_str = "In Progress" if log.get("punch_in_at") and not log.get("punch_out_at") else "0h 0m"
            ot_mins = 0

        rec_status = log.get("status", "present")
        if rec_status == "completed":
            summary["completed"] += 1
        elif rec_status == "in_progress":
            summary["in_progress"] += 1
        elif rec_status == "short_hours":
            summary["short_hours"] += 1
        elif rec_status == "half_day":
            summary["half_day"] += 1

        if log.get("is_late"):
            summary["late"] += 1
        else:
            summary["present"] += 1

        if target_date and log["date"] == target_date:
            punched_user_ids_on_target_date.add(uid)

        in_lat = log.get("punch_in_lat")
        in_lng = log.get("punch_in_lng")
        in_maps = log.get("punch_in_maps_url") or (f"https://www.google.com/maps?q={in_lat},{in_lng}" if in_lat and in_lng else None)

        out_lat = log.get("punch_out_lat")
        out_lng = log.get("punch_out_lng")
        out_maps = log.get("punch_out_maps_url") or (f"https://www.google.com/maps?q={out_lat},{out_lng}" if out_lat and out_lng else None)

        # Calculate / re-evaluate distance to office for punch in (GPS + Office Wi-Fi IP)
        in_dist = log.get("punch_in_distance_meters")
        in_label = log.get("punch_in_distance_label")
        in_is_off = log.get("punch_in_is_at_office")
        in_loc_resolved = log.get("punch_in_location")
        if (in_lat is not None and in_lng is not None) or log.get("punch_in_ip"):
            off_info_in = compute_office_distance_info(
                in_lat, in_lng, off_lat, off_lng, off_radius, off_name,
                ip_address=log.get("punch_in_ip"), accuracy=log.get("punch_in_accuracy"),
                office_allowed_ips=effective_office_ips,
            )
            if off_info_in["distance_meters"] is not None or off_info_in["is_at_office"] is not None:
                in_dist = off_info_in["distance_meters"]
                in_label = off_info_in["distance_label"]
                in_is_off = off_info_in["is_at_office"]
                if in_is_off:
                    in_loc_resolved = "Ladhani Education & Migration Services, Laxmi Chambers, Naupada, Thane (400602)"

        # Calculate / re-evaluate distance to office for punch out (GPS + Office Wi-Fi IP)
        out_dist = log.get("punch_out_distance_meters")
        out_label = log.get("punch_out_distance_label")
        out_is_off = log.get("punch_out_is_at_office")
        out_loc_resolved = log.get("punch_out_location")
        if (out_lat is not None and out_lng is not None) or log.get("punch_out_ip"):
            off_info_out = compute_office_distance_info(
                out_lat, out_lng, off_lat, off_lng, off_radius, off_name,
                ip_address=log.get("punch_out_ip"), accuracy=log.get("punch_out_accuracy"),
                office_allowed_ips=effective_office_ips,
            )
            if off_info_out["distance_meters"] is not None or off_info_out["is_at_office"] is not None:
                out_dist = off_info_out["distance_meters"]
                out_label = off_info_out["distance_label"]
                out_is_off = off_info_out["is_at_office"]
                if out_is_off:
                    out_loc_resolved = "Ladhani Education & Migration Services, Laxmi Chambers, Naupada, Thane (400602)"

        # Re-evaluate latest live checkpoint with current office geofence & Wi-Fi rules
        last_ping = log.get("last_location_ping")
        if isinstance(last_ping, dict) and (
            (last_ping.get("latitude") is not None and last_ping.get("longitude") is not None)
            or last_ping.get("ip_address")
        ):
            off_info_live = compute_office_distance_info(
                last_ping.get("latitude"),
                last_ping.get("longitude"),
                off_lat,
                off_lng,
                off_radius,
                off_name,
                ip_address=last_ping.get("ip_address"),
                accuracy=last_ping.get("accuracy"),
                office_allowed_ips=effective_office_ips,
            )
            if off_info_live.get("distance_meters") is not None or off_info_live.get("is_at_office") is not None:
                live_at_off = bool(off_info_live.get("is_at_office"))
                last_ping = {
                    **last_ping,
                    "distance_meters": off_info_live.get("distance_meters"),
                    "distance_label": off_info_live.get("distance_label"),
                    "is_at_office": live_at_off,
                    "verified_by": off_info_live.get("verified_by"),
                    "location_label": (
                        "Ladhani Education & Migration Services, Laxmi Chambers, Naupada, Thane (400602)"
                        if live_at_off
                        else (last_ping.get("raw_location_label") or last_ping.get("location_label"))
                    ),
                }

        timeline = log.get("activity_timeline") or []
        curr_act = log.get("current_activity", "working" if rec_status == "in_progress" else "punched_out")
        curr_started = log.get("current_activity_started_at") or log.get("punch_in_at")
        act_summary = log.get("activity_summary")
        if rec_status == "in_progress" or not act_summary:
            act_summary = compute_activity_summary(timeline, curr_act, curr_started, now_local)

        ai_eff = log.get("ai_efficiency")
        if (not ai_eff or rec_status == "in_progress") and act_summary:
            try:
                ai_eff = generate_rule_based_ai_insights(
                    user_name=u.get("name") or log.get("user_name") or "Employee",
                    department=u.get("department") or log.get("department") or "General",
                    summary=act_summary,
                    is_late=bool(log.get("is_late")),
                    late_by_min=int(log.get("late_by_minutes") or 0),
                    switches_count=len(timeline),
                )
            except Exception:
                ai_eff = log.get("ai_efficiency")

        perf_rate = (ai_eff.get("performance_rate") if ai_eff else None) or ("good" if not log.get("is_late") else "needs_improvement")
        perf_label = (ai_eff.get("performance_rate_label") if ai_eff else None) or ("Good (Balanced)" if not log.get("is_late") else "Needs Improvement")
        time_stats = ai_eff.get("time_stats") if ai_eff else None

        records.append({
            "id": log.get("id"),
            "user_id": uid,
            "employee_name": u.get("name") or log.get("user_name") or "Employee",
            "employee_id": u.get("employee_id") or "—",
            "email": u.get("email"),
            "department": u.get("department") or log.get("department") or "General",
            "designation": u.get("designation") or (u.get("role") or "").replace("_", " ").title(),
            "manager_name": mgr_name,
            "date": log.get("date"),
            "shift_name": log.get("shift_name") or "Standard Shift",
            "shift_start": log.get("shift_start") or "10:00",
            "shift_end": log.get("shift_end") or "19:00",
            "punch_in_at": log.get("punch_in_at"),
            "punch_in_time": log.get("punch_in_at", "")[11:16] if log.get("punch_in_at") else None,
            "punch_out_at": log.get("punch_out_at"),
            "punch_out_time": log.get("punch_out_at", "")[11:16] if log.get("punch_out_at") else None,
            "work_mode": log.get("work_mode", "office"),
            "status": rec_status,
            "is_half_day": bool(log.get("is_half_day") or rec_status == "half_day"),
            "re_punch_count": int(log.get("re_punch_count") or 0),
            "sessions": log.get("sessions") or [],
            "gross_minutes": log.get("gross_minutes"),
            "is_late": bool(log.get("is_late")),
            "late_by_minutes": log.get("late_by_minutes", 0),
            "short_hours": bool(log.get("short_hours")),
            "total_minutes": tot_mins,
            "work_hours_str": hrs_str,
            "overtime_minutes": ot_mins,
            "overtime_hours": round(ot_mins / 60.0, 2),
            "overtime_str": format_duration_minutes(ot_mins),
            "is_overtime": ot_mins > 0,
            "punch_in_location": in_loc_resolved,
            "punch_in_lat": in_lat,
            "punch_in_lng": in_lng,
            "punch_in_accuracy": log.get("punch_in_accuracy"),
            "punch_in_maps_url": in_maps,
            "punch_in_ip": log.get("punch_in_ip") or "—",
            "punch_in_distance_meters": in_dist,
            "punch_in_distance_label": in_label,
            "punch_in_is_at_office": in_is_off,
            "punch_out_location": out_loc_resolved,
            "punch_out_lat": out_lat,
            "punch_out_lng": out_lng,
            "punch_out_accuracy": log.get("punch_out_accuracy"),
            "punch_out_maps_url": out_maps,
            "punch_out_ip": log.get("punch_out_ip") or "—",
            "punch_out_distance_meters": out_dist,
            "punch_out_distance_label": out_label,
            "punch_out_is_at_office": out_is_off,
            "mid_shift_locations": log.get("mid_shift_locations") or [],
            "mid_shift_locations_count": len(log.get("mid_shift_locations") or []),
            "last_location_ping": _enrich_ping_freshness(
                last_ping,
                now_local,
                punch_in_ip=log.get("punch_in_ip"),
                punch_in_device_id=log.get("punch_in_device_session_id"),
            ),
            "punch_in_device_label": log.get("punch_in_device_label"),
            "office_name": off_name,
            "office_address": off_addr,
            "notes_in": log.get("notes_in"),
            "notes_out": log.get("notes_out"),
            "auto_punched_out": bool(log.get("auto_punched_out", False)),
            "auto_punch_out_reason": log.get("auto_punch_out_reason"),
            "punch_out_source": log.get("punch_out_source"),
            "calculated_until_at": log.get("calculated_until_at"),
            "calculated_time_rule": log.get("calculated_time_rule"),
            "original_punch_in_at": log.get("original_punch_in_at"),
            "original_punch_out_at": log.get("original_punch_out_at"),
            "original_auto_punched_out": bool(log.get("original_auto_punched_out", False)),
            "punch_in_regularized": bool(log.get("punch_in_regularized", False)),
            "punch_out_regularized": bool(log.get("punch_out_regularized", False)),
            "real_punch_in_at": log.get("real_punch_in_at"),
            "real_punch_out_at": log.get("real_punch_out_at"),
            "regularization_type": log.get("regularization_type"),
            "regularization_reason": log.get("regularization_reason"),
            "regularized_by_name": log.get("regularized_by_name"),
            "regularized_at": log.get("regularized_at"),
            "regularization_history": log.get("regularization_history") or [],
            "current_activity": curr_act,
            "current_activity_meta": get_activity_meta(curr_act),
            "current_activity_started_at": curr_started,
            "current_activity_notes": log.get("current_activity_notes"),
            "activity_timeline": timeline,
            "activity_summary": act_summary,
            "excess_break_minutes": log.get("excess_break_minutes", act_summary.get("excess_break_minutes", 0) if act_summary else 0),
            "personal_work_minutes": log.get("personal_work_minutes", act_summary.get("personal_work_minutes", 0) if act_summary else 0),
            "extra_required_minutes": log.get("extra_required_minutes", act_summary.get("extra_work_required_minutes", 0) if act_summary else 0),
            "ai_efficiency": ai_eff,
            "performance_rate": perf_rate,
            "performance_rate_label": perf_label,
            "show_suggestions": bool(ai_eff.get("show_suggestions")) if ai_eff else False,
            "time_stats": time_stats,
        })

    summary["total_hours"] = round(summary["total_hours"], 1)
    summary["total_overtime_hours"] = round(summary["total_overtime_minutes"] / 60.0, 1)
    summary["total_overtime_str"] = format_duration_minutes(summary["total_overtime_minutes"])

    # Not punched today calculation
    not_punched = []
    effective_date = target_date or today_ist_str()
    for uid, u in users_map.items():
        if uid not in punched_user_ids_on_target_date and u.get("status") == "active":
            mgr_key = u.get("reports_to")
            not_punched.append({
                "user_id": uid,
                "name": u.get("name") or "Employee",
                "employee_id": u.get("employee_id") or "—",
                "email": u.get("email"),
                "department": u.get("department") or "General",
                "designation": u.get("designation") or (u.get("role") or "").replace("_", " ").title(),
                "manager_name": managers_map.get(mgr_key) or mgr_key or "—",
                "status": "not_punched",
            })
    summary["not_punched"] = len(not_punched)

    dept_set = {u.get("department") for u in users_map.values() if u.get("department")}
    emp_list = [
        {"id": uid, "name": u.get("name"), "employee_id": u.get("employee_id"), "department": u.get("department")}
        for uid, u in sorted(users_map.items(), key=lambda x: (x[1].get("name") or ""))
    ]

    return {
        "target_date": effective_date,
        "can_view_all": is_admin_or_hr,
        "is_manager": not is_admin_or_hr and (len(users_map) > 1 or has_team_view),
        "total_team_members": len(users_map),
        "office_info": {
            "name": off_name,
            "address": off_addr,
            "latitude": off_lat,
            "longitude": off_lng,
            "radius_meters": off_radius,
            "allowed_ips": effective_office_ips,
            "maps_url": settings.get("office_maps_url", DEFAULT_OFFICE_SETTINGS["office_maps_url"]),
        },
        "summary": summary,
        "records": records,
        "not_punched_members": not_punched,
        "departments": sorted(list(dept_set)),
        "employees_filter": emp_list,
    }


# ──────────────────────────────────────────────────────────────
# My late marks
# ──────────────────────────────────────────────────────────────
@router.get("/late-marks/my")
async def my_late_marks(
    year_month: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    settings = await get_settings()
    data = await get_late_marks_count(current_user["id"], year_month)
    data["threshold"] = int(settings.get("late_marks_for_leave_deduction", 3))
    return data


# ──────────────────────────────────────────────────────────────
# Regularization
# ──────────────────────────────────────────────────────────────
@router.post("/regularize")
async def regularize_attendance(
    payload: RegularizeRequest,
    current_user: dict = Depends(get_current_user),
):
    settings = await get_settings()
    grace_days = int(settings.get("regularization_grace_days", 3))
    try:
        d = parse_date(payload.date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format (YYYY-MM-DD)")

    today = now_ist().date()
    if d > today:
        raise HTTPException(status_code=400, detail="Cannot regularize future date")
    if (today - d).days > grace_days:
        raise HTTPException(
            status_code=400,
            detail=f"Regularization window expired ({grace_days} days). Contact HR for manual fix."
        )

    from core.attendance_logic import resolve_approvers
    approvers = await resolve_approvers(current_user)
    existing_log = await attendance_logs_col.find_one(
        {"user_id": current_user["id"], "date": payload.date}, {"_id": 0}
    )

    act_id = payload.activity
    act_label = None
    if payload.request_type == "activity_correction":
        if not act_id or (act_id not in ACTIVITIES and act_id != "other"):
            raise HTTPException(status_code=400, detail="Valid activity is required for activity regularization")
        if not payload.activity_start_time or not payload.activity_end_time:
            raise HTTPException(status_code=400, detail="Start time and end time are required for activity regularization")
        if not existing_log or not existing_log.get("punch_in_at"):
            raise HTTPException(status_code=400, detail=f"No Punch-In record found for {payload.date}.")
        s_dt = _parse_hhmm_on_date(d, payload.activity_start_time)
        e_dt = _parse_hhmm_on_date(d, payload.activity_end_time)
        if s_dt >= e_dt:
            raise HTTPException(status_code=400, detail="Activity end time must be after start time")
        act_label = get_activity_meta(act_id).get("label", act_id)

    req = {
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "user_name": current_user.get("name"),
        "employee_id": current_user.get("employee_id"),
        "department": current_user.get("department"),
        "date": payload.date,
        "reason": payload.reason,
        "request_type": payload.request_type,
        "correct_punch_in": payload.correct_punch_in,
        "correct_punch_out": payload.correct_punch_out,
        "activity": act_id,
        "activity_label": act_label,
        "activity_start_time": payload.activity_start_time,
        "activity_end_time": payload.activity_end_time,
        "system_punch_in_at": existing_log.get("punch_in_at") if existing_log else None,
        "system_punch_out_at": existing_log.get("punch_out_at") if existing_log else None,
        "was_auto_punched_out": bool(existing_log.get("auto_punched_out")) if existing_log else False,
        "manager_id": approvers["l1_manager_id"],
        "manager_name": approvers["l1_manager_name"],
        "status": "pending",
        "created_at": datetime.now(timezone.utc),
    }
    await attendance_regularizations_col.insert_one(req)

    try:
        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": current_user["id"],
            "action": "attendance_regularization_submitted",
            "entity_type": "attendance_regularization",
            "entity_id": req["id"],
            "details": {
                "date": payload.date,
                "request_type": payload.request_type,
                "correct_punch_in": payload.correct_punch_in,
                "correct_punch_out": payload.correct_punch_out,
                "was_auto_punched_out": req["was_auto_punched_out"],
                "system_punch_out_at": req["system_punch_out_at"],
                "reason": payload.reason,
            },
            "created_at": datetime.now(timezone.utc),
        })
    except Exception:
        pass

    if approvers["l1_manager_id"]:
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": approvers["l1_manager_id"],
            "title": "Attendance regularization request",
            "message": f"{current_user.get('name')} requested regularization ({payload.request_type}) for {payload.date}.",
            "type": "regularization",
            "entity_id": req["id"],
            "read": False,
            "created_at": datetime.now(timezone.utc),
        })

    return {"message": "Regularization submitted", "request_id": req["id"]}


@router.get("/regularizations/inbox")
async def regularizations_inbox(
    status: str = "pending",
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l1", "attendance.update.team", "attendance.update.all"
    )),
):
    role_lower = str(current_user.get("rbac_role") or current_user.get("role") or "").lower()
    perms = set(current_user.get("permissions") or [])
    is_admin_or_hr = role_lower in ("admin", "admin_owner", "superadmin", "hr_head", "hr") or "attendance.update.all" in perms or "*" in perms
    q = {"status": status} if is_admin_or_hr else {"manager_id": current_user["id"], "status": status}
    items = []
    async for r in attendance_regularizations_col.find(q, {"_id": 0}).sort("created_at", -1).limit(100):
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
        items.append(r)
    return items


@router.get("/regularizations/my")
async def my_regularizations(current_user: dict = Depends(get_current_user)):
    items = []
    async for r in attendance_regularizations_col.find(
        {"user_id": current_user["id"]}, {"_id": 0}
    ).sort("created_at", -1).limit(50):
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
        items.append(r)
    return items


@router.post("/regularizations/{reg_id}/decide")
async def decide_regularization(
    reg_id: str,
    payload: RegularizationDecide,
    current_user: dict = Depends(require_any_permission(
        "leave.approve.l1", "attendance.update.team", "attendance.update.all"
    )),
):
    if payload.decision not in ("approved", "rejected"):
        raise HTTPException(status_code=400, detail="decision must be approved or rejected")

    reg = await attendance_regularizations_col.find_one({"id": reg_id}, {"_id": 0})
    if not reg:
        raise HTTPException(status_code=404, detail="Regularization not found")
    role_lower = str(current_user.get("rbac_role") or current_user.get("role") or "").lower()
    perms = set(current_user.get("permissions") or [])
    is_admin_or_hr = role_lower in ("admin", "admin_owner", "superadmin", "hr_head", "hr") or "attendance.update.all" in perms or "*" in perms
    if reg.get("manager_id") != current_user["id"] and not is_admin_or_hr:
        raise HTTPException(status_code=403, detail="Only the assigned manager or HR/Admin can decide")
    if reg["status"] != "pending":
        raise HTTPException(status_code=400, detail=f"Already {reg['status']}")

    await attendance_regularizations_col.update_one(
        {"id": reg_id},
        {"$set": {
            "status": payload.decision,
            "decided_by": current_user["id"],
            "decided_by_name": current_user.get("name"),
            "decision_note": payload.note,
            "decided_at": datetime.now(timezone.utc),
        }}
    )

    if payload.decision == "approved":
        d = parse_date(reg["date"])
        date_str = reg["date"]
        if reg["request_type"] in ("missed_punch", "wrong_time", "auto_punch_out_correction", "system_error_punch_in", "system_error"):
            settings = await get_settings()
            existing_log = await attendance_logs_col.find_one(
                {"user_id": reg["user_id"], "date": date_str}, {"_id": 0}
            ) or {}
            active_shift = await get_employee_active_shift(reg["user_id"], d)
            shift_start_str = active_shift.get("start_time") or settings.get("office_start_time", "10:00")
            shift_end_str = active_shift.get("end_time") or settings.get("office_end_time", "19:00")

            # Preserve original system timestamps before updating
            orig_in = existing_log.get("original_punch_in_at") or existing_log.get("punch_in_at")
            orig_out = existing_log.get("original_punch_out_at") or existing_log.get("punch_out_at")
            orig_auto_out = bool(existing_log.get("original_auto_punched_out") or existing_log.get("auto_punched_out"))

            if reg.get("correct_punch_in"):
                pin_h, pin_m = map(int, reg["correct_punch_in"].split(":")[:2])
                punch_in = datetime(d.year, d.month, d.day, pin_h, pin_m, tzinfo=IST_TIMEZONE)
                pin_reg_flag = True
                pin_source = f"regularized_{reg['request_type']}"
                real_in_iso = punch_in.isoformat()
            elif existing_log.get("punch_in_at"):
                punch_in = datetime.fromisoformat(existing_log["punch_in_at"])
                if punch_in.tzinfo is None:
                    punch_in = punch_in.replace(tzinfo=IST_TIMEZONE)
                pin_reg_flag = bool(existing_log.get("punch_in_regularized"))
                pin_source = existing_log.get("punch_in_source") or "manual_web"
                real_in_iso = existing_log.get("real_punch_in_at")
            else:
                sh_h, sh_m = map(int, str(shift_start_str).split(":")[:2])
                punch_in = datetime(d.year, d.month, d.day, sh_h, sh_m, tzinfo=IST_TIMEZONE)
                pin_reg_flag = True
                pin_source = f"regularized_{reg['request_type']}"
                real_in_iso = punch_in.isoformat()

            if reg.get("correct_punch_out"):
                pout_h, pout_m = map(int, reg["correct_punch_out"].split(":")[:2])
                punch_out = datetime(d.year, d.month, d.day, pout_h, pout_m, tzinfo=IST_TIMEZONE)
                pout_reg_flag = True
                pout_source = f"regularized_{reg['request_type']}"
                real_out_iso = punch_out.isoformat()
            elif existing_log.get("punch_out_at") and not existing_log.get("auto_punched_out"):
                punch_out = datetime.fromisoformat(existing_log["punch_out_at"])
                if punch_out.tzinfo is None:
                    punch_out = punch_out.replace(tzinfo=IST_TIMEZONE)
                pout_reg_flag = bool(existing_log.get("punch_out_regularized"))
                pout_source = existing_log.get("punch_out_source") or "manual_web"
                real_out_iso = existing_log.get("real_punch_out_at")
            else:
                se_h, se_m = map(int, str(shift_end_str).split(":")[:2])
                punch_out = datetime(d.year, d.month, d.day, se_h, se_m, tzinfo=IST_TIMEZONE)
                pout_reg_flag = True
                pout_source = f"regularized_{reg['request_type']}"
                real_out_iso = punch_out.isoformat()

            gross_min = max(0, int((punch_out - punch_in).total_seconds() // 60))
            exclude_meal = settings.get("exclude_meal_break_from_work_hours", True) is not False
            configured_meal = int(settings.get("meal_break_minutes", 60) or 60)
            existing_sum = existing_log.get("activity_summary") or {}
            net_info = compute_net_working_minutes(
                gross_min,
                configured_meal,
                exclude_meal,
                actual_break_minutes=existing_sum.get("total_break_minutes", existing_log.get("actual_break_minutes", 0)),
                personal_work_minutes=existing_sum.get("personal_work_minutes", existing_log.get("personal_work_minutes", 0)),
            )
            total_min = net_info["net_minutes"]
            daily_target = get_shift_inclusive_hours(active_shift, settings)
            ot_info = compute_daily_overtime(
                total_min,
                daily_target_hours=daily_target,
                grace_minutes=int(settings.get("overtime_grace_minutes", 0) or 0),
                overtime_enabled=settings.get("overtime_enabled", True) is not False,
            )
            emp_doc = await users_col.find_one({"id": reg["user_id"]}, {"_id": 0}) or {"id": reg["user_id"]}
            ot_approval = await evaluate_approved_overtime_for_date(
                emp_doc,
                date_str,
                ot_info["overtime_minutes"],
                settings=settings,
            )

            now_local = now_ist()
            calc_rule = (
                f"Real Time Approved ({reg['request_type'].replace('_', ' ')}) by {current_user.get('name')}"
            )
            reg_history_entry = {
                "regularization_id": reg_id,
                "request_type": reg["request_type"],
                "reason": reg.get("reason"),
                "decision_note": payload.note,
                "previous_punch_in_at": existing_log.get("punch_in_at"),
                "previous_punch_out_at": existing_log.get("punch_out_at"),
                "was_auto_punched_out": bool(existing_log.get("auto_punched_out")),
                "approved_punch_in_at": punch_in.isoformat(),
                "approved_punch_out_at": punch_out.isoformat(),
                "calculated_minutes": total_min,
                "approved_by_id": current_user["id"],
                "approved_by_name": current_user.get("name"),
                "approved_at": now_local.isoformat(),
            }

            await attendance_logs_col.update_one(
                {"user_id": reg["user_id"], "date": date_str},
                {
                    "$set": {
                        "user_id": reg["user_id"],
                        "user_name": reg.get("user_name"),
                        "department": reg.get("department"),
                        "date": date_str,
                        "year_month": date_str[:7],
                        "punch_in_at": punch_in.isoformat(),
                        "punch_out_at": punch_out.isoformat(),
                        "original_punch_in_at": orig_in,
                        "original_punch_out_at": orig_out,
                        "original_auto_punched_out": orig_auto_out,
                        "auto_punched_out": False,
                        "punch_in_source": pin_source,
                        "punch_out_source": pout_source,
                        "punch_in_regularized": pin_reg_flag,
                        "punch_out_regularized": pout_reg_flag,
                        "real_punch_in_at": real_in_iso,
                        "real_punch_out_at": real_out_iso,
                        "calculated_until_at": punch_out.isoformat(),
                        "calculated_time_rule": calc_rule,
                        "gross_minutes": gross_min,
                        "meal_break_minutes": net_info["meal_break_minutes"],
                        "actual_break_minutes": net_info["actual_break_minutes"],
                        "excess_break_minutes": net_info["excess_break_minutes"],
                        "personal_work_minutes": net_info["personal_work_minutes"],
                        "extra_required_minutes": net_info["extra_required_minutes"],
                        "total_minutes": total_min,
                        "daily_target_minutes": ot_info["daily_target_minutes"],
                        "short_hours": ot_info["short_hours"],
                        "missed_punch_out": False,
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
                        "is_late": False,
                        "late_by_minutes": 0,
                        "status": "regularized",
                        "regularization_type": reg["request_type"],
                        "regularization_reason": reg.get("reason"),
                        "regularized_by": current_user["id"],
                        "regularized_by_name": current_user.get("name"),
                        "regularized_at": now_local.isoformat(),
                        "regularization_id": reg_id,
                        "updated_at": datetime.now(timezone.utc),
                    },
                    "$push": {
                        "regularization_history": reg_history_entry,
                    },
                    "$setOnInsert": {
                        "id": str(uuid.uuid4()),
                        "created_at": datetime.now(timezone.utc),
                    },
                },
                upsert=True,
            )

            # Revert late mark for this date if it was marked late
            await revert_late_mark_for_date(reg["user_id"], date_str)

            try:
                await attendance_activity_logs_col.insert_one({
                    "id": str(uuid.uuid4()),
                    "user_id": reg["user_id"],
                    "user_name": reg.get("user_name"),
                    "department": reg.get("department"),
                    "date": date_str,
                    "timestamp": now_local.isoformat(),
                    "readable_time": now_local.strftime("%I:%M %p"),
                    "readable_date_time": now_local.strftime("%d %b %Y, %I:%M %p"),
                    "previous_activity": "auto_punched_out" if existing_log.get("auto_punched_out") else (existing_log.get("current_activity") or "unknown"),
                    "new_activity": "regularized",
                    "new_activity_label": f"Regularized ({reg['request_type'].replace('_', ' ').title()})",
                    "action": "attendance_regularized",
                    "notes": f"Approved by {current_user.get('name')}: {calc_rule}. Reason: {reg.get('reason')}",
                    "previous_punch_in_at": existing_log.get("punch_in_at"),
                    "previous_punch_out_at": existing_log.get("punch_out_at"),
                    "approved_punch_in_at": punch_in.isoformat(),
                    "approved_punch_out_at": punch_out.isoformat(),
                    "source": "regularization_approval",
                    "created_at": datetime.now(timezone.utc),
                })
            except Exception:
                pass

        if reg["request_type"] == "activity_correction":
            await _apply_activity_adjustment(
                target_user_id=reg["user_id"],
                target_date_str=date_str,
                activity=reg.get("activity") or "personal_work",
                start_time_str=reg.get("activity_start_time") or "",
                end_time_str=reg.get("activity_end_time") or "",
                reason=reg.get("reason") or "Activity regularization",
                approved_by=current_user,
                source="regularized_activity",
                reg_id=reg_id,
                decision_note=payload.note,
            )

        if reg["request_type"] == "lwp_dispute":
            await lwp_records_col.update_one(
                {"user_id": reg["user_id"], "date": date_str},
                {"$set": {"regularization_status": "approved", "regularization_id": reg_id}},
            )

    try:
        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": current_user["id"],
            "action": f"attendance_regularization_{payload.decision}",
            "entity_type": "attendance_regularization",
            "entity_id": reg_id,
            "details": {
                "target_user_id": reg["user_id"],
                "date": reg["date"],
                "request_type": reg["request_type"],
                "note": payload.note,
            },
            "created_at": datetime.now(timezone.utc),
        })
    except Exception:
        pass

    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": reg["user_id"],
        "title": f"Regularization {payload.decision}",
        "message": f"Your regularization for {reg['date']} was {payload.decision}." +
                   (f" Note: {payload.note}" if payload.note else ""),
        "type": "regularization_decision",
        "read": False,
        "created_at": datetime.now(timezone.utc),
    })

    return {"message": f"Regularization {payload.decision}"}


# ──────────────────────────────────────────────────────────────
# Executive Company Attendance Report & Business AI Analytics
# (Weekly, Monthly, Yearly, Custom & Department-wise Breakdown)
# ──────────────────────────────────────────────────────────────
@router.get("/analytics/company-report")
async def get_company_attendance_report(
    timeframe: str = "weekly",  # weekly | monthly | yearly | custom
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    department: Optional[str] = "all",
    current_user: dict = Depends(get_current_user),
):
    """
    Returns executive company-wide report, weekly/monthly/yearly time-stats,
    department-wise statistics, and tailored Business AI suggestions or
    executive appreciation for strong workforce performance.
    """
    user_id = current_user["id"]
    role = str(current_user.get("role", "")).lower()
    rbac_role = str(current_user.get("rbac_role", "")).lower()
    perms = set(current_user.get("permissions", []))

    is_admin_or_hr = (
        role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr") or
        rbac_role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr") or
        "system.view.all" in perms or
        "attendance.view.all" in perms
    )
    if not is_admin_or_hr:
        raise HTTPException(
            status_code=403,
            detail="Access restricted: Only Admin and HR Head can access company-wide reports & analytics."
        )

    now = now_ist()
    today_str = now.strftime("%Y-%m-%d")
    timeframe_clean = (timeframe or "weekly").lower()

    if timeframe_clean == "weekly":
        mon_dt = now.date() - timedelta(days=now.weekday())
        sun_dt = mon_dt + timedelta(days=6)
        eff_start = mon_dt.strftime("%Y-%m-%d")
        eff_end = sun_dt.strftime("%Y-%m-%d")
        date_range_label = f"Week of {mon_dt.strftime('%b %d')} - {sun_dt.strftime('%b %d, %Y')}"
    elif timeframe_clean == "monthly":
        first_dt = now.date().replace(day=1)
        next_m = (first_dt.replace(day=28) + timedelta(days=4)).replace(day=1)
        last_dt = next_m - timedelta(days=1)
        eff_start = first_dt.strftime("%Y-%m-%d")
        eff_end = last_dt.strftime("%Y-%m-%d")
        date_range_label = f"Month of {first_dt.strftime('%B %Y')}"
    elif timeframe_clean == "quarterly":
        q_num = ((now.month - 1) // 3) + 1
        start_m = (q_num - 1) * 3 + 1
        end_m = start_m + 2
        first_dt = date(now.year, start_m, 1)
        end_first = date(now.year, end_m, 1)
        last_dt = (end_first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        eff_start = first_dt.strftime("%Y-%m-%d")
        eff_end = last_dt.strftime("%Y-%m-%d")
        date_range_label = f"Quarter Q{q_num} {now.year} ({first_dt.strftime('%b')} - {last_dt.strftime('%b')})"
    elif timeframe_clean == "yearly":
        first_dt = now.date().replace(month=1, day=1)
        last_dt = now.date().replace(month=12, day=31)
        eff_start = first_dt.strftime("%Y-%m-%d")
        eff_end = last_dt.strftime("%Y-%m-%d")
        date_range_label = f"Year {first_dt.year}"
    else:  # custom
        eff_start = start_date or today_str
        eff_end = end_date or today_str
        date_range_label = f"{eff_start} to {eff_end}"

    # Load all internal users
    users_map = {}
    dept_users_map = {}
    async for u in users_col.find(
        {"user_type": "internal"},
        {"_id": 0, "id": 1, "name": 1, "department": 1, "role": 1, "status": 1}
    ):
        users_map[u["id"]] = u
        d = (u.get("department") or "general").strip().lower()
        dept_users_map.setdefault(d, []).append(u)

    # Build attendance query
    log_query: Dict[str, Any] = {"date": {"$gte": eff_start, "$lte": eff_end}}
    if department and department != "all":
        log_query["department"] = department.strip().lower()

    logs = await attendance_logs_col.find(log_query, {"_id": 0}).sort("date", 1).to_list(10000)

    # Company totals
    total_logged_minutes = 0
    working_minutes = 0
    meeting_minutes = 0
    discussion_minutes = 0
    client_call_minutes = 0
    break_minutes = 0
    training_minutes = 0
    total_productive_minutes = 0
    present_count = len(logs)
    late_count = 0
    short_hours_count = 0
    unique_employees = set()

    # Department aggregation accumulators
    dept_accumulators: Dict[str, Dict[str, Any]] = {}
    for d in dept_users_map.keys():
        dept_accumulators[d] = {
            "department": d,
            "department_name": d.replace("_", " ").title(),
            "headcount": len(dept_users_map[d]),
            "total_minutes": 0,
            "working_minutes": 0,
            "meeting_minutes": 0,
            "discussion_minutes": 0,
            "break_minutes": 0,
            "client_call_minutes": 0,
            "training_minutes": 0,
            "total_productive_minutes": 0,
            "present_count": 0,
            "late_count": 0,
            "short_hours_count": 0,
            "unique_employees": set(),
        }

    # Daily trend accumulators
    daily_trends: Dict[str, Dict[str, Any]] = {}

    for log in logs:
        uid = log.get("user_id")
        log_date = log.get("date")
        u = users_map.get(uid, {})
        user_dept = (log.get("department") or u.get("department") or "general").strip().lower()

        if user_dept not in dept_accumulators:
            dept_accumulators[user_dept] = {
                "department": user_dept,
                "department_name": user_dept.replace("_", " ").title(),
                "headcount": len(dept_users_map.get(user_dept, [])),
                "total_minutes": 0,
                "working_minutes": 0,
                "meeting_minutes": 0,
                "discussion_minutes": 0,
                "break_minutes": 0,
                "client_call_minutes": 0,
                "training_minutes": 0,
                "total_productive_minutes": 0,
                "present_count": 0,
                "late_count": 0,
                "short_hours_count": 0,
                "unique_employees": set(),
            }

        if uid:
            unique_employees.add(uid)
            dept_accumulators[user_dept]["unique_employees"].add(uid)

        is_late = bool(log.get("is_late"))
        if is_late:
            late_count += 1
            dept_accumulators[user_dept]["late_count"] += 1

        is_short = bool(log.get("short_hours"))
        if is_short:
            short_hours_count += 1
            dept_accumulators[user_dept]["short_hours_count"] += 1

        dept_accumulators[user_dept]["present_count"] += 1

        # Activity breakdown
        act_summary = log.get("activity_summary")
        rec_status = log.get("status", "present")

        if log_date == today_str and rec_status == "in_progress" and log.get("punch_in_at") and not log.get("punch_out_at"):
            act_summary = compute_activity_summary(
                log.get("activity_timeline") or [],
                log.get("current_activity", "working"),
                log.get("current_activity_started_at") or log.get("punch_in_at"),
                now
            )

        log_tot = log.get("total_minutes")
        if log_tot is None:
            if act_summary:
                log_tot = act_summary.get("total_active_minutes", 0)
            else:
                log_tot = 0

        w_mins = act_summary.get("working_minutes", 0) if act_summary else int(log_tot * 0.8)
        m_mins = act_summary.get("meeting_minutes", 0) if act_summary else int(log_tot * 0.1)
        d_mins = act_summary.get("discussion_minutes", 0) if act_summary else 0
        c_mins = act_summary.get("client_call_minutes", 0) if act_summary else 0
        b_mins = act_summary.get("total_break_minutes", 0) if act_summary else int(log_tot * 0.1)
        t_mins = act_summary.get("training_minutes", 0) if act_summary else 0
        p_mins = act_summary.get("total_productive_minutes", 0) if act_summary else (w_mins + m_mins + d_mins + c_mins + t_mins)

        total_logged_minutes += log_tot
        working_minutes += w_mins
        meeting_minutes += m_mins
        discussion_minutes += d_mins
        client_call_minutes += c_mins
        break_minutes += b_mins
        training_minutes += t_mins
        total_productive_minutes += p_mins

        dept_acc = dept_accumulators[user_dept]
        dept_acc["total_minutes"] += log_tot
        dept_acc["working_minutes"] += w_mins
        dept_acc["meeting_minutes"] += m_mins
        dept_acc["discussion_minutes"] += d_mins
        dept_acc["client_call_minutes"] += c_mins
        dept_acc["break_minutes"] += b_mins
        dept_acc["training_minutes"] += t_mins
        dept_acc["total_productive_minutes"] += p_mins

        # Daily Trend Accumulator
        if log_date:
            if log_date not in daily_trends:
                try:
                    dt_obj = datetime.strptime(log_date, "%Y-%m-%d")
                    day_label = dt_obj.strftime("%a, %b %d")
                except Exception:
                    day_label = log_date
                daily_trends[log_date] = {
                    "date": log_date,
                    "day_label": day_label,
                    "total_hours": 0.0,
                    "working_hours": 0.0,
                    "meeting_hours": 0.0,
                    "break_hours": 0.0,
                    "present_count": 0,
                    "late_count": 0,
                    "active_employees": set(),
                }
            daily_trends[log_date]["total_hours"] += round(log_tot / 60, 2)
            daily_trends[log_date]["working_hours"] += round(w_mins / 60, 2)
            daily_trends[log_date]["meeting_hours"] += round(m_mins / 60, 2)
            daily_trends[log_date]["break_hours"] += round(b_mins / 60, 2)
            daily_trends[log_date]["present_count"] += 1
            if is_late:
                daily_trends[log_date]["late_count"] += 1
            if uid:
                daily_trends[log_date]["active_employees"].add(uid)

    # Format daily trends list
    formatted_daily_trends = []
    for d_k in sorted(daily_trends.keys()):
        item = daily_trends[d_k]
        p_cnt = max(1, item["present_count"])
        formatted_daily_trends.append({
            "date": item["date"],
            "day_label": item["day_label"],
            "total_hours": round(item["total_hours"], 1),
            "working_hours": round(item["working_hours"], 1),
            "meeting_hours": round(item["meeting_hours"], 1),
            "break_hours": round(item["break_hours"], 1),
            "present_count": item["present_count"],
            "late_count": item["late_count"],
            "punctuality_rate": round(((item["present_count"] - item["late_count"]) / p_cnt) * 100, 1),
            "active_employees_count": len(item["active_employees"]),
        })

    # Punctuality & Averages
    tot_active_mins = max(1, total_logged_minutes)
    working_pct = round((working_minutes / tot_active_mins) * 100, 1)
    meeting_pct = round((meeting_minutes / tot_active_mins) * 100, 1)
    disc_pct = round((discussion_minutes / tot_active_mins) * 100, 1)
    call_pct = round((client_call_minutes / tot_active_mins) * 100, 1)
    break_pct = round((break_minutes / tot_active_mins) * 100, 1)
    training_pct = round((training_minutes / tot_active_mins) * 100, 1)
    prod_pct = round((total_productive_minutes / tot_active_mins) * 100, 1)

    on_time_count = max(0, present_count - late_count)
    punctuality_rate = round((on_time_count / max(1, present_count)) * 100, 1)

    num_active_emps = max(1, len(unique_employees))
    avg_daily_hours = round((total_logged_minutes / 60) / max(1, len(formatted_daily_trends) * num_active_emps), 1)

    # Format department breakdown
    dept_list = []
    for d, d_acc in dept_accumulators.items():
        d_tot = max(1, d_acc["total_minutes"])
        d_work = round((d_acc["working_minutes"] / d_tot) * 100, 1)
        d_meet = round((d_acc["meeting_minutes"] / d_tot) * 100, 1)
        d_disc = round((d_acc["discussion_minutes"] / d_tot) * 100, 1)
        d_break = round((d_acc["break_minutes"] / d_tot) * 100, 1)
        d_call = round((d_acc["client_call_minutes"] / d_tot) * 100, 1)
        d_prod = round((d_acc["total_productive_minutes"] / d_tot) * 100, 1)
        d_pres = max(1, d_acc["present_count"])
        d_punct = round(((d_acc["present_count"] - d_acc["late_count"]) / d_pres) * 100, 1)

        d_stats = {
            "department": d,
            "department_name": d_acc["department_name"],
            "headcount": max(d_acc["headcount"], len(d_acc["unique_employees"])),
            "active_employees": len(d_acc["unique_employees"]),
            "total_minutes": d_acc["total_minutes"],
            "total_hours": round(d_acc["total_minutes"] / 60, 1),
            "working_hours": round(d_acc["working_minutes"] / 60, 1),
            "working_percentage": d_work,
            "meeting_hours": round(d_acc["meeting_minutes"] / 60, 1),
            "meeting_percentage": d_meet,
            "discussion_hours": round(d_acc["discussion_minutes"] / 60, 1),
            "discussion_percentage": d_disc,
            "break_hours": round(d_acc["break_minutes"] / 60, 1),
            "break_percentage": d_break,
            "client_call_hours": round(d_acc["client_call_minutes"] / 60, 1),
            "client_call_percentage": d_call,
            "productive_hours": round(d_acc["total_productive_minutes"] / 60, 1),
            "productive_percentage": d_prod,
            "present_count": d_acc["present_count"],
            "late_count": d_acc["late_count"],
            "short_hours_count": d_acc["short_hours_count"],
            "punctuality_rate": d_punct,
        }

        # Department AI Report (Appreciation or specific suggestions)
        d_ai = generate_department_ai_report(d_acc["department_name"], d_stats)
        d_stats["ai_evaluation"] = d_ai
        d_stats["score"] = d_ai["score"]
        d_stats["performance_rate"] = d_ai["performance_rate"]
        d_stats["performance_rate_label"] = d_ai["performance_rate_label"]
        d_stats["show_suggestions"] = d_ai["show_suggestions"]
        d_stats["is_appreciated"] = d_ai["is_appreciated"]
        d_stats["appreciation"] = d_ai["appreciation"]
        d_stats["suggestions"] = d_ai["suggestions"]

        dept_list.append(d_stats)

    # Filter out departments with 0 hours unless they have headcount
    dept_list = [d for d in dept_list if d["total_hours"] > 0 or d["headcount"] > 0]
    dept_list.sort(key=lambda x: x["total_hours"], reverse=True)

    company_summary = {
        "total_logged_minutes": total_logged_minutes,
        "working_minutes": working_minutes,
        "meeting_minutes": meeting_minutes,
        "discussion_minutes": discussion_minutes,
        "client_call_minutes": client_call_minutes,
        "break_minutes": break_minutes,
        "training_minutes": training_minutes,
        "total_productive_minutes": total_productive_minutes,
        "present_count": present_count,
        "total_late": late_count,
        "short_hours_count": short_hours_count,
        "total_headcount": len(users_map),
        "unique_employees_count": len(unique_employees),
        "punctuality_rate": punctuality_rate,
    }

    # Generate Company-Wide Business AI Report (Appreciation or Focus Suggestions)
    company_ai = generate_company_business_ai_report(
        company_stats=company_summary,
        timeframe=timeframe_clean,
        date_range_label=date_range_label,
        departments_data=dept_list,
    )

    # Generate Department-to-Department Comparative Ranking & Benchmark Analysis
    dept_comparison = generate_department_comparison(
        departments_data=dept_list,
        company_stats=company_summary,
    )

    return {
        "timeframe": timeframe_clean,
        "date_range": {"start": eff_start, "end": eff_end},
        "date_range_label": date_range_label,
        "department_filter": department,
        "company_stats": {
            "total_headcount": len(users_map),
            "active_employees_count": len(unique_employees),
            "total_logged_minutes": total_logged_minutes,
            "total_logged_hours": round(total_logged_minutes / 60, 1),
            "avg_daily_hours_per_employee": avg_daily_hours,
            "present_count": present_count,
            "late_count": late_count,
            "short_hours_count": short_hours_count,
            "punctuality_rate": punctuality_rate,
            "working_minutes": working_minutes,
            "working_hours": round(working_minutes / 60, 1),
            "working_percentage": working_pct,
            "meeting_minutes": meeting_minutes,
            "meeting_hours": round(meeting_minutes / 60, 1),
            "meeting_percentage": meeting_pct,
            "discussion_minutes": discussion_minutes,
            "discussion_hours": round(discussion_minutes / 60, 1),
            "discussion_percentage": disc_pct,
            "client_call_minutes": client_call_minutes,
            "client_call_hours": round(client_call_minutes / 60, 1),
            "client_call_percentage": call_pct,
            "break_minutes": break_minutes,
            "break_hours": round(break_minutes / 60, 1),
            "break_percentage": break_pct,
            "training_minutes": training_minutes,
            "training_hours": round(training_minutes / 60, 1),
            "training_percentage": training_pct,
            "total_productive_minutes": total_productive_minutes,
            "total_productive_hours": round(total_productive_minutes / 60, 1),
            "productive_percentage": prod_pct,
        },
        "business_ai": company_ai,
        "department_comparison": dept_comparison,
        "department_stats": dept_comparison.get("ranked_departments", dept_list),
        "daily_trends": formatted_daily_trends,
    }


# ──────────────────────────────────────────────────────────────
# HR dashboard
# ──────────────────────────────────────────────────────────────
@router.get("/dashboard")
async def attendance_dashboard(
    current_user: dict = Depends(require_any_permission(
        "attendance.view.all", "attendance.view.dept"
    )),
):
    today_str = today_ist_str()
    ym = today_str[:7]
    today_data = await today_attendance(current_user=current_user)
    counts = today_data["counts"]

    total_late_marks = 0
    total_deductions = 0
    async for lm in late_marks_tracker_col.find({"year_month": ym}, {"_id": 0}):
        total_late_marks += lm.get("late_marks_count", 0)
        total_deductions += lm.get("deductions_applied", 0)

    total_lwp = await lwp_records_col.count_documents({
        "date": {"$regex": f"^{ym}"},
    })

    pending_leaves = await leave_requests_col.count_documents({"status": {"$in": ["pending_l1", "pending_final"]}})

    return {
        "today": today_str,
        "year_month": ym,
        "today_counts": counts,
        "total_late_marks_this_month": total_late_marks,
        "total_cl_auto_deducted_this_month": total_deductions,
        "total_lwp_this_month": total_lwp,
        "pending_leave_requests": pending_leaves,
        "total_employees": today_data["total_employees"],
    }


# ──────────────────────────────────────────────────────────────
# LWP scan (admin trigger)
# ──────────────────────────────────────────────────────────────
@router.post("/lwp/scan")
async def scan_for_lwp(
    target_date: Optional[str] = None,
    current_user: dict = Depends(require_any_permission(
        "attendance.update.all", "leave.approve.final"
    )),
):
    settings = await get_settings()
    if not settings.get("auto_mark_lwp_for_unapproved_absence", True):
        return {"message": "LWP auto-marking is disabled in settings"}

    yesterday = now_ist().date() - timedelta(days=1)
    d = parse_date(target_date) if target_date else yesterday

    if not await is_working_day(d, settings):
        return {"message": f"{d.isoformat()} is not a working day (holiday or weekly off)", "scanned": 0}

    scanned = 0
    marked = 0
    async for u in users_col.find(
        {"user_type": "internal", "status": "active"},
        {"_id": 0, "id": 1, "name": 1},
    ):
        scanned += 1
        from core.attendance_logic import has_punched_on
        if await has_punched_on(u["id"], d):
            continue
        if await has_approved_leave_on(u["id"], d):
            continue
        applied = await mark_lwp_for_date(u["id"], d, reason="no_approval")
        if applied:
            marked += 1

    return {"date": d.isoformat(), "scanned": scanned, "marked_lwp": marked}


# ──────────────────────────────────────────────────────────────
# Shift Management & Selection
# Standard: 10:00 - 19:00 (8h work + 1h lunch = 9h span)
# Second:   11:00 - 20:00 (8h work + 1h lunch = 9h span)
# ──────────────────────────────────────────────────────────────
@router.get("/shifts/available")
async def get_available_shifts(department: Optional[str] = None):
    """Returns available shifts and current/next week ranges, filtered by department permissions."""
    today = now_ist().date()
    cur_mon, cur_sat = get_week_range(today)
    next_mon, next_sat = get_next_week_range(today)
    shifts = await get_shifts_for_department(department)
    return {
        "shifts": shifts,
        "default_shift_id": DEFAULT_SHIFT["id"],
        "normal_work_hours": 8.0,
        "lunch_break_hours": 1.0,
        "total_span_hours": 8.0,
        "weekly_work_hours_standard": 48.0,  # 8h x 6 days (lunch included) or 40h on 5 days
        "current_week": {"start": cur_mon, "end": cur_sat},
        "next_week": {"start": next_mon, "end": next_sat},
    }


@router.get("/shifts/my-preference")
async def get_my_shift_preference(current_user: dict = Depends(get_current_user)):
    """Returns the current user's active shift for this week, selected shift for next week, and reporting manager info."""
    user_id = current_user["id"]
    dept = current_user.get("department")
    today = now_ist().date()
    cur_mon, cur_sat = get_week_range(today)
    next_mon, next_sat = get_next_week_range(today)

    active_shift = await get_employee_active_shift(user_id, today)
    dept_shifts = await get_shifts_for_department(dept)

    next_pref = await employee_shift_preferences_col.find_one(
        {"user_id": user_id, "week_start_date": next_mon}, {"_id": 0}
    )
    if next_pref and next_pref.get("shift_id"):
        matched_shift = await get_shift_by_id(next_pref["shift_id"])
        next_shift = {
            **(matched_shift or DEFAULT_SHIFT),
            "selected_at": next_pref.get("updated_at"),
            "notes": next_pref.get("notes"),
            "is_custom_selected": True,
        }
    else:
        default_shift_doc = (await get_shift_by_id("shift_standard")) or DEFAULT_SHIFT
        next_shift = {**default_shift_doc, "is_custom_selected": False, "is_default": True}

    manager = None
    reports_to = current_user.get("reports_to")
    if reports_to:
        manager_doc = await users_col.find_one(
            {"$or": [{"id": reports_to}, {"employee_id": reports_to}, {"email": reports_to}]},
            {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "department": 1}
        )
        if manager_doc:
            manager = manager_doc

    has_selected_next = bool(next_pref and next_pref.get("shift_id"))
    is_monday_today = today.weekday() == 0

    return {
        "user_id": user_id,
        "user_name": current_user.get("name"),
        "department": dept,
        "is_monday": is_monday_today,
        "should_prompt_next_week_shift": is_monday_today and not has_selected_next,
        "current_week": {
            "range": {"start": cur_mon, "end": cur_sat},
            "shift": active_shift,
        },
        "next_week": {
            "range": {"start": next_mon, "end": next_sat},
            "shift": next_shift,
            "has_selected": has_selected_next,
        },
        "reporting_manager": manager,
        "available_shifts": dept_shifts,
    }


@router.post("/shifts/select")
async def select_shift_preference(
    payload: ShiftSelectPayload,
    current_user: dict = Depends(get_current_user),
):
    """Allows an employee to select their shift for next week (or current week).
    Validates that the shift is permitted for their department.
    Dispatches a notification to the employee's reporting manager.
    """
    chosen_shift = await get_shift_by_id(payload.shift_id)
    if not chosen_shift:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid shift_id '{payload.shift_id}'"
        )

    # Department permission validation
    user_dept = str(current_user.get("department") or "").strip().lower()
    allowed_depts = [str(d).strip().lower() for d in chosen_shift.get("allowed_departments", ["all"])]
    if "all" not in allowed_depts and user_dept not in allowed_depts:
        raise HTTPException(
            status_code=403,
            detail=f"Your department '{current_user.get('department')}' is not permitted to choose {chosen_shift.get('name')}. Allowed: {chosen_shift.get('allowed_departments')}"
        )

    user_id = current_user["id"]
    today = now_ist().date()
    if payload.target_week == "current":
        mon_str, sat_str = get_week_range(today)
    else:
        mon_str, sat_str = get_next_week_range(today)

    now_utc = datetime.now(timezone.utc)
    grace_cutoff = compute_grace_cutoff(chosen_shift.get("start_time", "10:00"), chosen_shift.get("late_threshold_minutes", 15))

    pref_doc = {
        "user_id": user_id,
        "user_name": current_user.get("name"),
        "user_email": current_user.get("email"),
        "department": current_user.get("department"),
        "shift_id": payload.shift_id,
        "shift_name": chosen_shift["name"],
        "shift_start": chosen_shift["start_time"],
        "shift_end": chosen_shift["end_time"],
        "grace_cutoff_time": grace_cutoff,
        "week_start_date": mon_str,
        "week_end_date": sat_str,
        "target_week": payload.target_week,
        "notes": payload.notes,
        "updated_at": now_utc,
    }

    await employee_shift_preferences_col.update_one(
        {"user_id": user_id, "week_start_date": mon_str},
        {
            "$set": pref_doc,
            "$setOnInsert": {"id": str(uuid.uuid4()), "created_at": now_utc},
        },
        upsert=True,
    )

    # Notify reporting manager
    reports_to = current_user.get("reports_to")
    manager_notified = None
    if reports_to:
        manager = await users_col.find_one(
            {"$or": [{"id": reports_to}, {"employee_id": reports_to}, {"email": reports_to}]},
            {"_id": 0, "id": 1, "name": 1, "email": 1}
        )
        if manager:
            notif = {
                "id": str(uuid.uuid4()),
                "user_id": manager["id"],
                "type": "shift_selection",
                "title": f"Shift Selected: {current_user.get('name')}",
                "message": f"{current_user.get('name')} ({current_user.get('department') or 'Team'}) selected {chosen_shift['name']} for week {mon_str} to {sat_str}.",
                "read": False,
                "data": {
                    "employee_id": user_id,
                    "employee_name": current_user.get("name"),
                    "department": current_user.get("department"),
                    "shift_id": payload.shift_id,
                    "shift_name": chosen_shift["name"],
                    "week_start_date": mon_str,
                    "week_end_date": sat_str,
                },
                "created_at": now_utc,
            }
            await notifications_col.insert_one(notif)
            manager_notified = {"id": manager["id"], "name": manager.get("name")}

    return {
        "message": f"Successfully updated your shift to {chosen_shift['name']} for week {mon_str} to {sat_str}",
        "shift": chosen_shift,
        "week_range": {"start": mon_str, "end": sat_str},
        "manager_notified": manager_notified,
    }


@router.get("/shifts/team-schedules")
async def get_team_shift_schedules(
    week: str = "next",  # "current" or "next"
    current_user: dict = Depends(get_current_user),
):
    """Returns shift selections of direct reports for managers."""
    user_id = current_user["id"]
    emp_id = current_user.get("employee_id")
    today = now_ist().date()
    if week == "current":
        mon_str, sat_str = get_week_range(today)
    else:
        mon_str, sat_str = get_next_week_range(today)

    reports_query = [{"reports_to": user_id}]
    if emp_id:
        reports_query.append({"reports_to": emp_id})
    if current_user.get("email"):
        reports_query.append({"reports_to": current_user.get("email")})

    team_members = []
    async for u in users_col.find(
        {"$or": reports_query, "status": "active"},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "department": 1, "role": 1, "employee_id": 1}
    ):
        pref = await employee_shift_preferences_col.find_one(
            {"user_id": u["id"], "week_start_date": mon_str}, {"_id": 0}
        )
        shift = SHIFTS_BY_ID.get(pref["shift_id"]) if (pref and pref.get("shift_id") in SHIFTS_BY_ID) else DEFAULT_SHIFT
        team_members.append({
            "user_id": u["id"],
            "name": u.get("name"),
            "email": u.get("email"),
            "employee_id": u.get("employee_id"),
            "department": u.get("department"),
            "role": u.get("role"),
            "shift": shift,
            "has_selected": bool(pref and pref.get("shift_id")),
            "selected_at": pref.get("updated_at") if pref else None,
            "notes": pref.get("notes") if pref else None,
        })

    return {
        "week_range": {"start": mon_str, "end": sat_str},
        "week_type": week,
        "team_size": len(team_members),
        "members": team_members,
    }


@router.get("/shifts/all-tracking")
async def get_all_shifts_tracking(
    filter_type: str = "week",  # "week" | "date" | "month"
    week: str = "next",  # "current" | "next" | "prev" | "custom"
    week_start: Optional[str] = None,
    target_date: Optional[str] = None,
    month: Optional[int] = None,
    year: Optional[int] = None,
    department: Optional[str] = None,
    shift_id: Optional[str] = None,
    current_user: dict = Depends(require_any_permission("attendance.view.all", "users.view")),
):
    """Returns company-wide shift tracking for HR and Admin with date-wise, week-wise, and month-wise filtering,
    department groupings, and employee designations.
    """
    today = now_ist().date()

    target_date_str = None
    target_day_name = None
    month_val = month or today.month
    year_val = year or today.year

    if filter_type == "date":
        if target_date:
            try:
                t_date = datetime.strptime(target_date.strip(), "%Y-%m-%d").date()
            except Exception:
                t_date = today
        else:
            t_date = today
        target_date_str = t_date.isoformat()
        target_day_name = t_date.strftime("%A")
        mon_str, sat_str = get_week_range(t_date)
        filter_label = f"{target_day_name}, {t_date.strftime('%d %b %Y')}"
    elif filter_type == "month":
        try:
            m_first = date(year_val, month_val, 1)
        except Exception:
            m_first = date(today.year, today.month, 1)
        if today.year == year_val and today.month == month_val:
            mon_str, sat_str = get_week_range(today)
        else:
            mon_str, sat_str = get_week_range(m_first)
        filter_label = f"{m_first.strftime('%B %Y')}"
    else:  # filter_type == "week"
        if week == "current":
            mon_str, sat_str = get_week_range(today)
        elif week == "prev":
            prev_d = today - timedelta(days=7)
            mon_str, sat_str = get_week_range(prev_d)
        elif week_start:
            try:
                ws = datetime.strptime(week_start.strip(), "%Y-%m-%d").date()
                mon_str, sat_str = get_week_range(ws)
            except Exception:
                mon_str, sat_str = get_next_week_range(today)
        else:  # "next"
            mon_str, sat_str = get_next_week_range(today)
        filter_label = f"Week of {mon_str} to {sat_str}"

    prefs_map = {}
    async for p in employee_shift_preferences_col.find({"week_start_date": mon_str}, {"_id": 0}):
        prefs_map[p["user_id"]] = p

    settings = await get_settings()
    off_lat = float(settings.get("office_latitude", DEFAULT_OFFICE_SETTINGS["office_latitude"]))
    off_lng = float(settings.get("office_longitude", DEFAULT_OFFICE_SETTINGS["office_longitude"]))
    off_radius = float(settings.get("office_radius_meters", DEFAULT_OFFICE_SETTINGS["office_radius_meters"]))
    off_name = str(settings.get("office_name", DEFAULT_OFFICE_SETTINGS["office_name"]))
    off_addr = str(settings.get("office_address", DEFAULT_OFFICE_SETTINGS["office_address"]))

    effective_office_ips = await get_effective_office_ips(settings, target_date_str or today_ist_str())

    punch_map = {}
    if target_date_str:
        async for log in attendance_logs_col.find({"date": target_date_str}, {"_id": 0}):
            # Enrich/re-evaluate with office distance + Office Wi-Fi IP verification
            if (log.get("punch_in_lat") is not None and log.get("punch_in_lng") is not None) or log.get("punch_in_ip"):
                in_info = compute_office_distance_info(
                    log.get("punch_in_lat"), log.get("punch_in_lng"), off_lat, off_lng, off_radius, off_name,
                    ip_address=log.get("punch_in_ip"), accuracy=log.get("punch_in_accuracy"),
                    office_allowed_ips=effective_office_ips,
                )
                if in_info["distance_meters"] is not None or in_info["is_at_office"] is not None:
                    log["punch_in_distance_meters"] = in_info["distance_meters"]
                    log["punch_in_distance_label"] = in_info["distance_label"]
                    log["punch_in_is_at_office"] = in_info["is_at_office"]
                    if in_info.get("is_at_office"):
                        log["punch_in_location"] = "Ladhani Education & Migration Services, Laxmi Chambers, Naupada, Thane (400602)"
            log["office_name"] = off_name
            log["office_address"] = off_addr
            punch_map[log["user_id"]] = log

    managers_map = {}
    users_list = []
    all_depts = set()
    async for u in users_col.find(
        {"user_type": "internal", "status": "active"},
        {
            "_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1,
            "department": 1, "role": 1, "rbac_role": 1, "designation": 1,
            "job_title": 1, "reports_to": 1,
        }
    ):
        managers_map[u["id"]] = u.get("name")
        if u.get("employee_id"):
            managers_map[u.get("employee_id")] = u.get("name")

        dept = (u.get("department") or "General").strip()
        all_depts.add(dept)

        if not department or department == "all" or dept.lower() == department.strip().lower():
            users_list.append(u)

    records = []
    stats = {
        "total_employees": len(users_list),
        "shift_standard": 0,
        "shift_late": 0,
        "has_selected": 0,
        "pending_selection": 0,
    }

    dept_groups = {}

    for u in users_list:
        p = prefs_map.get(u["id"])
        chosen_id = p.get("shift_id") if p else DEFAULT_SHIFT["id"]
        shift = await get_shift_by_id(chosen_id) or SHIFTS_BY_ID.get(chosen_id, DEFAULT_SHIFT)
        has_sel = bool(p and p.get("shift_id"))

        if has_sel:
            stats["has_selected"] += 1
        else:
            stats["pending_selection"] += 1

        if chosen_id == "shift_late":
            stats["shift_late"] += 1
        else:
            stats["shift_standard"] += 1

        if shift_id and shift_id != "all" and chosen_id != shift_id:
            continue

        mgr_name = managers_map.get(u.get("reports_to")) or u.get("reports_to") or "—"

        designation = (
            u.get("designation") or
            u.get("job_title") or
            (u.get("role") or "").replace("_", " ").title() or
            "Team Member"
        )
        user_dept = (u.get("department") or "General").strip()

        grace_cutoff = shift.get("grace_cutoff_time") or compute_grace_cutoff(shift.get("start_time", "10:00"), shift.get("late_threshold_minutes", 15))

        rec = {
            "user_id": u["id"],
            "name": u.get("name") or "Employee",
            "email": u.get("email"),
            "employee_id": u.get("employee_id") or "—",
            "designation": designation,
            "department": user_dept,
            "manager_name": mgr_name,
            "shift_id": shift["id"],
            "shift_name": shift["name"],
            "shift_start": shift.get("start_time", "10:00"),
            "shift_end": shift.get("end_time", "19:00"),
            "grace_cutoff_time": grace_cutoff,
            "total_span_hours": 8.0,
            "lunch_break_hours": 1.0,
            "has_selected": has_sel,
            "selected_at": p.get("updated_at").isoformat() if p and isinstance(p.get("updated_at"), datetime) else p.get("updated_at") if p else None,
            "notes": p.get("notes") if p else None,
            "effective_week": f"{mon_str} to {sat_str}",
            "target_date": target_date_str,
            "punch_info": punch_map.get(u["id"]),
        }
        records.append(rec)

        if user_dept not in dept_groups:
            dept_groups[user_dept] = []
        dept_groups[user_dept].append(rec)

    records.sort(key=lambda r: (r["department"].lower(), r["name"].lower()))

    return {
        "filter_type": filter_type,
        "filter_label": filter_label,
        "week_range": {"start": mon_str, "end": sat_str},
        "target_date": target_date_str,
        "target_day_name": target_day_name,
        "month": month_val,
        "year": year_val,
        "week_type": week,
        "stats": stats,
        "departments": sorted(list(all_depts)),
        "office_info": {
            "name": off_name,
            "address": off_addr,
            "latitude": off_lat,
            "longitude": off_lng,
            "radius_meters": off_radius,
            "allowed_ips": effective_office_ips,
            "maps_url": settings.get("office_maps_url", DEFAULT_OFFICE_SETTINGS["office_maps_url"]),
        },
        "records": records,
        "department_groups": dept_groups,
    }


@router.get("/export-excel")
async def export_attendance_excel(
    period_type: str = Query(default="monthly"),  # weekly | monthly | quarterly | yearly | custom
    department: str = Query(default="all"),
    year: Optional[int] = Query(default=None),
    month: Optional[int] = Query(default=None),
    quarter: Optional[str] = Query(default=None),
    week_start: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    current_user: dict = Depends(get_current_user),
):
    """Export department-wise or all-departments attendance + GPS locations as a multi-sheet .xlsx workbook."""
    user_id = current_user["id"]
    emp_id = current_user.get("employee_id")
    email = current_user.get("email")
    role = str(current_user.get("role", "")).lower()
    rbac_role = str(current_user.get("rbac_role", "")).lower()
    perms = set(current_user.get("permissions", []))

    is_admin_or_hr = (
        role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr")
        or rbac_role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr")
        or "system.view.all" in perms
        or "attendance.view.all" in perms
    )
    is_dept_head = "attendance.view.dept" in perms
    has_team_view = "attendance.view.team" in perms

    dept_clean = (department or "all").strip().lower()
    if is_admin_or_hr:
        user_query = {"user_type": "internal"}
        if dept_clean and dept_clean != "all":
            user_query["department"] = dept_clean
    elif is_dept_head:
        user_dept = str(current_user.get("department", "")).strip().lower()
        user_query = {"user_type": "internal", "department": user_dept}
        dept_clean = user_dept or "all"
    else:
        reports_match = [{"reports_to": user_id}, {"reporting_manager_id": user_id}]
        if emp_id:
            reports_match.extend([{"reports_to": emp_id}, {"reporting_manager_id": emp_id}])
        if email:
            reports_match.extend([{"reports_to": email}, {"reporting_manager_id": email}])
        sub_count = await users_col.count_documents({"user_type": "internal", "$or": reports_match})
        if sub_count == 0 and not has_team_view:
            raise HTTPException(
                status_code=403,
                detail="Access restricted: Only Admin, HR Head, HOD, or Reporting Managers can export attendance Excel.",
            )
        user_query = {"user_type": "internal", "$or": reports_match}
        if dept_clean and dept_clean != "all":
            user_query["department"] = dept_clean

    try:
        period_info = resolve_export_period(
            period_type=period_type,
            today=now_ist().date(),
            year=year,
            month=month,
            quarter=quarter,
            week_start=week_start,
            start_date=start_date,
            end_date=end_date,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid date or period parameter: {e}")

    managers_map = {}
    async for m in users_col.find({"user_type": "internal"}, {"_id": 0, "id": 1, "name": 1, "employee_id": 1, "email": 1}):
        managers_map[m["id"]] = m.get("name")
        if m.get("employee_id"):
            managers_map[m["employee_id"]] = m.get("name")
        if m.get("email"):
            managers_map[m["email"]] = m.get("name")

    users_map = {}
    dept_headcount = {}
    async for u in users_col.find(
        user_query,
        {"_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1, "reports_to": 1, "department": 1, "designation": 1, "role": 1, "status": 1},
    ):
        users_map[u["id"]] = u
        d_name = (u.get("department") or "General").strip()
        if u.get("status", "active") == "active":
            dept_headcount[d_name] = dept_headcount.get(d_name, 0) + 1

    log_query = {
        "user_id": {"$in": list(users_map.keys())},
        "date": {"$gte": period_info["start_date"], "$lte": period_info["end_date"]},
    }
    logs = await attendance_logs_col.find(log_query, {"_id": 0}).sort([("department", 1), ("date", 1), ("punch_in_at", 1)]).to_list(25000)

    settings = await get_settings()
    off_lat = float(settings.get("office_latitude", DEFAULT_OFFICE_SETTINGS["office_latitude"]))
    off_lng = float(settings.get("office_longitude", DEFAULT_OFFICE_SETTINGS["office_longitude"]))
    off_radius = float(settings.get("office_radius_meters", DEFAULT_OFFICE_SETTINGS["office_radius_meters"]))
    off_name = str(settings.get("office_name", DEFAULT_OFFICE_SETTINGS["office_name"]))
    raw_daily = float(settings.get("min_work_hours") or 9.0)
    daily_target_hours = 9.0 if raw_daily == 8.0 else raw_daily
    ot_grace = int(settings.get("overtime_grace_minutes", 0) or 0)
    ot_enabled = settings.get("overtime_enabled", True) is not False

    dept_agg = {}
    emp_agg = {}
    for uid, u in users_map.items():
        d_label = (u.get("department") or "General").strip()
        dept_agg.setdefault(d_label, {
            "department": d_label,
            "headcount": dept_headcount.get(d_label, 0),
            "total_logs": 0,
            "completed_days": 0,
            "late_days": 0,
            "wfh_days": 0,
            "short_hours_days": 0,
            "open_or_missed_days": 0,
            "total_minutes": 0,
            "overtime_minutes": 0,
            "mid_shift_pings": 0,
        })
        mgr_key = u.get("reports_to")
        emp_agg[uid] = {
            "user_id": uid,
            "employee_id": u.get("employee_id") or "—",
            "name": u.get("name") or "Employee",
            "department": d_label,
            "designation": u.get("designation") or (u.get("role") or "").replace("_", " ").title() or "Team Member",
            "manager_name": managers_map.get(mgr_key) or mgr_key or "—",
            "days_logged": 0,
            "late_days": 0,
            "wfh_days": 0,
            "short_hours_days": 0,
            "incomplete_days": 0,
            "total_minutes": 0,
            "overtime_minutes": 0,
            "mid_shift_pings": 0,
        }

    daily_records = []
    for log in logs:
        uid = log["user_id"]
        u = users_map.get(uid, {})
        d_label = (u.get("department") or log.get("department") or "General").strip()
        mgr_key = u.get("reports_to")
        mgr_name = managers_map.get(mgr_key) or mgr_key or "—"

        tot_mins = log.get("total_minutes")
        if tot_mins is not None and log.get("overtime_minutes") is not None:
            ot_mins = int(log.get("overtime_minutes") or 0)
        elif tot_mins is not None:
            ot_mins = compute_daily_overtime(
                tot_mins, daily_target_hours=daily_target_hours, grace_minutes=ot_grace, overtime_enabled=ot_enabled
            )["overtime_minutes"]
        else:
            ot_mins = 0

        in_lat, in_lng = log.get("punch_in_lat"), log.get("punch_in_lng")
        in_label = log.get("punch_in_distance_label")
        if in_label is None and in_lat is not None and in_lng is not None:
            in_label = compute_office_distance_info(in_lat, in_lng, off_lat, off_lng, off_radius, off_name)["distance_label"]

        out_lat, out_lng = log.get("punch_out_lat"), log.get("punch_out_lng")
        out_label = log.get("punch_out_distance_label")
        if out_label is None and out_lat is not None and out_lng is not None:
            out_label = compute_office_distance_info(out_lat, out_lng, off_lat, off_lng, off_radius, off_name)["distance_label"]

        pings = log.get("mid_shift_locations") or []
        ping_count = len(pings)
        rec_status = log.get("status") or ("complete" if log.get("punch_out_at") else "in_progress")

        d_bucket = dept_agg.setdefault(d_label, {
            "department": d_label, "headcount": 0, "total_logs": 0, "completed_days": 0,
            "late_days": 0, "wfh_days": 0, "short_hours_days": 0, "open_or_missed_days": 0,
            "total_minutes": 0, "overtime_minutes": 0, "mid_shift_pings": 0,
        })
        d_bucket["total_logs"] += 1
        if log.get("punch_out_at"):
            d_bucket["completed_days"] += 1
        else:
            d_bucket["open_or_missed_days"] += 1
        if log.get("is_late"):
            d_bucket["late_days"] += 1
        if log.get("work_mode") == "wfh":
            d_bucket["wfh_days"] += 1
        if log.get("short_hours"):
            d_bucket["short_hours_days"] += 1
        d_bucket["total_minutes"] += int(tot_mins or 0)
        d_bucket["overtime_minutes"] += ot_mins
        d_bucket["mid_shift_pings"] += ping_count

        if uid in emp_agg:
            eb = emp_agg[uid]
            eb["days_logged"] += 1
            if log.get("is_late"):
                eb["late_days"] += 1
            if log.get("work_mode") == "wfh":
                eb["wfh_days"] += 1
            if log.get("short_hours"):
                eb["short_hours_days"] += 1
            if not log.get("punch_out_at"):
                eb["incomplete_days"] += 1
            eb["total_minutes"] += int(tot_mins or 0)
            eb["overtime_minutes"] += ot_mins
            eb["mid_shift_pings"] += ping_count

        daily_records.append({
            "date": log.get("date"),
            "employee_id": u.get("employee_id") or "—",
            "employee_name": u.get("name") or log.get("user_name") or "Employee",
            "department": d_label,
            "designation": u.get("designation") or (u.get("role") or "").replace("_", " ").title(),
            "manager_name": mgr_name,
            "work_mode": log.get("work_mode", "office"),
            "status": rec_status,
            "shift_name": log.get("shift_name") or "Standard Shift",
            "shift_start": log.get("shift_start") or "10:00",
            "shift_end": log.get("shift_end") or "19:00",
            "punch_in_time": log.get("punch_in_at", "")[11:16] if log.get("punch_in_at") else None,
            "punch_in_at": log.get("punch_in_at"),
            "punch_in_location": log.get("punch_in_location"),
            "punch_in_distance_label": in_label,
            "punch_in_is_at_office": log.get("punch_in_is_at_office"),
            "punch_in_maps_url": log.get("punch_in_maps_url") or (f"https://www.google.com/maps?q={in_lat},{in_lng}" if in_lat and in_lng else None),
            "punch_in_ip": log.get("punch_in_ip"),
            "mid_shift_locations": pings,
            "punch_out_time": log.get("punch_out_at", "")[11:16] if log.get("punch_out_at") else None,
            "punch_out_at": log.get("punch_out_at"),
            "punch_out_location": log.get("punch_out_location"),
            "punch_out_distance_label": out_label,
            "punch_out_is_at_office": log.get("punch_out_is_at_office"),
            "punch_out_maps_url": log.get("punch_out_maps_url") or (f"https://www.google.com/maps?q={out_lat},{out_lng}" if out_lat and out_lng else None),
            "punch_out_ip": log.get("punch_out_ip"),
            "total_minutes": tot_mins,
            "work_hours_str": f"{tot_mins // 60}h {tot_mins % 60}m" if tot_mins is not None else ("In Progress" if log.get("punch_in_at") and not log.get("punch_out_at") else "0h 0m"),
            "overtime_minutes": ot_mins,
            "late_by_minutes": log.get("late_by_minutes", 0),
            "auto_punched_out": bool(log.get("auto_punched_out", False)),
            "auto_punch_out_reason": log.get("auto_punch_out_reason"),
            "punch_out_source": log.get("punch_out_source"),
            "calculated_until_at": log.get("calculated_until_at"),
            "calculated_time_rule": log.get("calculated_time_rule"),
            "original_punch_in_at": log.get("original_punch_in_at"),
            "original_punch_out_at": log.get("original_punch_out_at"),
            "original_auto_punched_out": bool(log.get("original_auto_punched_out", False)),
            "punch_in_regularized": bool(log.get("punch_in_regularized", False)),
            "punch_out_regularized": bool(log.get("punch_out_regularized", False)),
            "real_punch_in_at": log.get("real_punch_in_at"),
            "real_punch_out_at": log.get("real_punch_out_at"),
            "regularization_reason": log.get("regularization_reason"),
            "regularized_by_name": log.get("regularized_by_name"),
        })

    dept_summaries = sorted(dept_agg.values(), key=lambda x: x["department"].lower())
    employee_summaries = sorted(emp_agg.values(), key=lambda x: (x["department"].lower(), x["name"].lower()))

    xlsx_bytes = build_attendance_excel_bytes(
        period_info=period_info,
        department_filter=dept_clean,
        dept_summaries=dept_summaries,
        employee_summaries=employee_summaries,
        daily_records=daily_records,
    )
    dept_slug = dept_clean if dept_clean != "all" else "all_departments"
    filename = f"LEAMSS_Attendance_{dept_slug}_{period_info['slug']}.xlsx"
    return StreamingResponse(
        BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
