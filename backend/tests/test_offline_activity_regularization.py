"""Unit tests for non-destructive offline activity splicing and regularization."""
from datetime import datetime, timedelta
import pytest

from core.attendance_activity_service import (
    ACTIVITIES,
    compute_activity_summary,
    splice_activity_interval,
)
from core.attendance_logic import IST_TIMEZONE, compute_net_working_minutes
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
    assert net["meal_break_minutes"] == 60
    assert net["personal_work_minutes"] == 45
    assert net["extra_required_minutes"] == 45
    assert net["net_minutes"] == 435  # 7h 15m (45m short of 8h)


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
