"""Unit tests for non-destructive offline activity splicing and regularization."""
from datetime import datetime, timedelta
import pytest

from core.attendance_activity_service import (
    ACTIVITIES,
    compute_activity_summary,
    splice_activity_interval,
)
from core.attendance_logic import (
    IST_TIMEZONE,
    compute_net_working_minutes,
    classify_attendance_status,
    compute_multi_session_gross_minutes,
)
from routers.attendance import (
    ActivityChangeRequest,
    AdminActivityAdjustRequest,
    RegularizeRequest,
)


def _ist(hour: int, minute: int, day: int = 14) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=IST_TIMEZONE)


def test_splice_into_live_punched_in_session_preserves_active_work():
    """Splicing Personal Work into an active punched-in day keeps live Desk Work running."""
    punch_in = _ist(9, 29)
    now_dt = _ist(11, 45)
    res = splice_activity_interval(
        timeline=[],
        current_activity="working",
        current_activity_started_at=punch_in.isoformat(),
        punch_in_at=punch_in.isoformat(),
        punch_out_at=None,
        new_activity="personal_work",
        interval_start=_ist(10, 30),
        interval_end=_ist(11, 15),
        notes="Office Wi-Fi down during personal errand",
        source="regularized_activity",
        now_dt=now_dt,
    )

    tl = res["activity_timeline"]
    assert len(tl) == 2
    assert tl[0]["activity"] == "working"
    assert tl[0]["duration_minutes"] == 61
    assert tl[1]["activity"] == "personal_work"
    assert tl[1]["duration_minutes"] == 45
    assert tl[1]["regularized"] is True
    assert tl[1]["source"] == "regularized_activity"

    # Live session continues seamlessly from 11:15 without resetting punch-in
    assert res["current_activity"] == "working"
    assert res["current_activity_started_at"] == _ist(11, 15).isoformat()

    summary = res["activity_summary"]
    assert summary["personal_work_minutes"] == 45
    assert summary["working_minutes"] == 61 + 30  # 09:29->10:30 + 11:15->11:45
    assert summary["extra_work_required_minutes"] == 45


def test_splice_splits_existing_completed_segment():
    """Splicing across an existing closed Desk Work block splits it cleanly on both sides."""
    punch_in = _ist(9, 30)
    existing = [
        {
            "activity": "working",
            "label": ACTIVITIES["working"]["label"],
            "started_at": _ist(9, 30).isoformat(),
            "ended_at": _ist(12, 0).isoformat(),
            "duration_minutes": 150,
            "duration_str": "2h 30m",
            "notes": "",
        }
    ]
    res = splice_activity_interval(
        timeline=existing,
        current_activity="meeting",
        current_activity_started_at=_ist(12, 0).isoformat(),
        punch_in_at=punch_in.isoformat(),
        punch_out_at=None,
        new_activity="personal_work",
        interval_start=_ist(10, 30),
        interval_end=_ist(11, 0),
        notes="Bank work",
        source="hr_manual_override",
        now_dt=_ist(12, 30),
    )

    tl = res["activity_timeline"]
    assert [(x["activity"], x["duration_minutes"]) for x in tl] == [
        ("working", 60),
        ("personal_work", 30),
        ("working", 60),
    ]
    # Live meeting starting at 12:00 must remain untouched
    assert res["current_activity"] == "meeting"
    assert res["current_activity_started_at"] == _ist(12, 0).isoformat()


def test_splice_rejects_invalid_bounds():
    punch_in = _ist(9, 30)
    with pytest.raises(ValueError, match="Punch In"):
        splice_activity_interval(
            timeline=[],
            current_activity="working",
            current_activity_started_at=punch_in.isoformat(),
            punch_in_at=punch_in.isoformat(),
            punch_out_at=None,
            new_activity="personal_work",
            interval_start=_ist(9, 0),
            interval_end=_ist(9, 45),
            now_dt=_ist(11, 0),
        )

    with pytest.raises(ValueError, match="current time"):
        splice_activity_interval(
            timeline=[],
            current_activity="working",
            current_activity_started_at=punch_in.isoformat(),
            punch_in_at=punch_in.isoformat(),
            punch_out_at=None,
            new_activity="personal_work",
            interval_start=_ist(10, 0),
            interval_end=_ist(12, 0),
            now_dt=_ist(11, 0),
        )


def test_net_working_minutes_accounts_for_spliced_personal_work():
    net = compute_net_working_minutes(
        gross_span_minutes=540,  # 9h span
        meal_break_minutes=60,
        exclude_meal_break=True,
        actual_break_minutes=45,
        personal_work_minutes=45,
    )
    assert net["meal_break_minutes"] == 45
    assert net["excess_break_minutes"] == 0
    assert net["personal_work_minutes"] == 45
    assert net["extra_required_minutes"] == 45
    assert net["net_minutes"] == 450  # 540 - 45 break - 45 personal = 7h 30m


def test_net_working_minutes_screenshot_case_and_excess_break():
    # 9:41 AM to 3:34 PM = 353m gross, 31m tracked break -> 322m net (5h 22m)
    net = compute_net_working_minutes(
        gross_span_minutes=353,
        meal_break_minutes=60,
        exclude_meal_break=True,
        actual_break_minutes=31,
        personal_work_minutes=0,
    )
    assert net["meal_break_minutes"] == 31
    assert net["excess_break_minutes"] == 0
    assert net["net_minutes"] == 322

    # 75m break -> 60m meal + 15m excess = 75m deducted
    net_excess = compute_net_working_minutes(
        gross_span_minutes=540,
        meal_break_minutes=60,
        exclude_meal_break=True,
        actual_break_minutes=75,
        personal_work_minutes=0,
    )
    assert net_excess["meal_break_minutes"] == 60
    assert net_excess["excess_break_minutes"] == 15
    assert net_excess["net_minutes"] == 465

    # Legacy/no-break-tracked fallback: 540m gross with 0 tracked break -> 480m net
    net_fallback = compute_net_working_minutes(540, 60, True)
    assert net_fallback["meal_break_minutes"] == 60
    assert net_fallback["net_minutes"] == 480


def test_half_day_and_multi_session_classification():
    # Full day (>= 480m net)
    full = classify_attendance_status(net_minutes=480, gross_minutes=540, daily_target_minutes=480)
    assert full["status"] == "complete"
    assert full["is_half_day"] is False
    assert full["attendance_day_value"] == 1.0

    # Half day (>= 300m / 5h incl. break, < 480m net)
    half = classify_attendance_status(net_minutes=269, gross_minutes=300, daily_target_minutes=480)
    assert half["status"] == "half_day"
    assert half["is_half_day"] is True
    assert half["short_hours"] is True
    assert half["attendance_day_value"] == 0.5

    # Short hours (< 300m / 5h incl. break)
    short = classify_attendance_status(net_minutes=240, gross_minutes=240, daily_target_minutes=480)
    assert short["status"] == "short_hours"
    assert short["is_half_day"] is False
    assert short["attendance_day_value"] == 0.0

    # Multi-session gross minutes (excludes punched-out gap)
    log = {
        "punch_in_at": _ist(10, 0).isoformat(),
        "sessions": [
            {"session_number": 1, "punch_in_at": _ist(10, 0).isoformat(), "punch_out_at": _ist(15, 0).isoformat()},  # 300m
            {"session_number": 2, "punch_in_at": _ist(16, 0).isoformat(), "punch_out_at": None},  # 120m up to 18:00
        ],
    }
    assert compute_multi_session_gross_minutes(log, _ist(18, 0)) == 420

    # Legacy single-session log (no sessions array)
    legacy_log = {"punch_in_at": _ist(10, 0).isoformat()}
    assert compute_multi_session_gross_minutes(legacy_log, _ist(15, 30)) == 330


def test_request_schemas_accept_offline_and_activity_fields():
    reg = RegularizeRequest(
        date="2026-12-14",
        reason="Office Wi-Fi was down during personal errand",
        request_type="activity_correction",
        activity="personal_work",
        activity_start_time="10:30",
        activity_end_time="11:15",
    )
    assert reg.activity == "personal_work"

    chg = ActivityChangeRequest(
        activity="personal_work",
        occurred_at=_ist(10, 30).isoformat(),
        offline_queued=True,
    )
    assert chg.offline_queued is True

    adj = AdminActivityAdjustRequest(
        user_ids=["u1", "u2"],
        date="2026-12-14",
        activity="personal_work",
        start_time="10:30",
        end_time="11:15",
        reason="Office Wi-Fi outage",
    )
    assert len(adj.user_ids) == 2
