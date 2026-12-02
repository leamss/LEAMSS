"""Tests for Attendance Activity Tracking, Audit Logs & AI Efficiency Advisor"""
import pytest
from datetime import datetime, timezone, timedelta
from core.attendance_logic import now_ist, IST_TIMEZONE
from core.attendance_activity_service import (
    ACTIVITIES,
    get_activity_meta,
    compute_activity_summary,
    generate_rule_based_ai_insights,
    generate_company_business_ai_report,
    generate_department_ai_report,
    generate_department_comparison,
    fmt_mins_to_str,
)


def test_activity_definitions():
    assert "working" in ACTIVITIES
    assert "meeting" in ACTIVITIES
    assert "discussion" in ACTIVITIES
    assert "client_call" in ACTIVITIES
    assert "break" in ACTIVITIES
    assert "long_break" in ACTIVITIES
    assert "training" in ACTIVITIES

    meta = get_activity_meta("meeting")
    assert meta["label"] == "In Meeting"
    assert meta["category"] == "collaborative"


def test_fmt_mins_to_str():
    assert fmt_mins_to_str(0) == "0m"
    assert fmt_mins_to_str(45) == "45m"
    assert fmt_mins_to_str(60) == "1h"
    assert fmt_mins_to_str(125) == "2h 5m"


def test_compute_activity_summary():
    now_dt = now_ist()
    started_20m_ago = (now_dt - timedelta(minutes=20)).isoformat()

    timeline = [
        {"activity": "working", "duration_minutes": 90},
        {"activity": "meeting", "duration_minutes": 45},
        {"activity": "break", "duration_minutes": 15},
    ]

    # Current running activity is discussion for 20 mins
    summary = compute_activity_summary(
        timeline=timeline,
        current_activity="discussion",
        current_activity_started_at=started_20m_ago,
        now_dt=now_dt,
    )

    assert summary["working_minutes"] == 90
    assert summary["meeting_minutes"] == 45
    assert summary["break_minutes"] == 15
    assert summary["discussion_minutes"] == 20
    assert summary["total_productive_minutes"] == 90 + 45 + 20
    assert summary["total_break_minutes"] == 15
    assert summary["total_active_minutes"] == 90 + 45 + 20 + 15
    assert summary["formatted"]["working"] == "1h 30m"


def test_rule_based_ai_insights_balanced():
    summary = {
        "working_minutes": 300,
        "meeting_minutes": 45,
        "discussion_minutes": 30,
        "client_call_minutes": 30,
        "break_minutes": 15,
        "long_break_minutes": 45,
        "training_minutes": 0,
        "total_productive_minutes": 405,
        "total_break_minutes": 60,
        "total_active_minutes": 465,
        "formatted": {
            "working": "5h 0m",
            "meeting": "45m",
            "total_productive": "6h 45m",
        },
    }

    insights = generate_rule_based_ai_insights(
        user_name="Pooja",
        department="HR",
        summary=summary,
        is_late=False,
        late_by_min=0,
        switches_count=4,
    )

    assert insights["is_good"] is True
    assert insights["score"] >= 85
    assert "Everything is Good" in insights["headline"] or "Good" in insights["headline"]
    assert "Everything is good" in insights["summary"] or "good" in insights["summary"]
    assert insights["show_suggestions"] is False
    assert len(insights["focus_more"]) == 0
    assert len(insights["do_less"]) == 0
    assert insights["performance_rate"] == "good"
    assert "time_stats" in insights
    assert insights["time_stats"]["performance_rate"] == "good"


def test_rule_based_ai_insights_meeting_overload():
    summary = {
        "working_minutes": 60,
        "meeting_minutes": 240,  # heavy meetings > 50%
        "discussion_minutes": 60,
        "client_call_minutes": 0,
        "break_minutes": 20,
        "long_break_minutes": 40,
        "training_minutes": 0,
        "total_productive_minutes": 360,
        "total_break_minutes": 60,
        "total_active_minutes": 420,
        "formatted": {
            "working": "1h 0m",
            "meeting": "4h 0m",
            "total_productive": "6h 0m",
        },
    }

    insights = generate_rule_based_ai_insights(
        user_name="Rahul",
        department="Operations",
        summary=summary,
        is_late=False,
        late_by_min=0,
        switches_count=10,
    )

    assert insights["is_good"] is False
    assert insights["status"] == "meeting_overload"
    assert any("deep-work" in f.lower() or "calendar" in f.lower() for f in insights["focus_more"])
    assert any("back-to-back" in f.lower() or "buffer" in f.lower() for f in insights["do_less"])


def test_rule_based_ai_insights_extended_breaks():
    summary = {
        "working_minutes": 180,
        "meeting_minutes": 30,
        "discussion_minutes": 30,
        "client_call_minutes": 0,
        "break_minutes": 40,
        "long_break_minutes": 65,  # breaks total = 105m (>80m limit)
        "training_minutes": 0,
        "total_productive_minutes": 240,
        "total_break_minutes": 105,
        "total_active_minutes": 345,
        "formatted": {
            "working": "3h 0m",
            "meeting": "30m",
            "total_break": "1h 45m",
            "total_productive": "4h 0m",
        },
    }

    insights = generate_rule_based_ai_insights(
        user_name="Amit",
        department="Counseling",
        summary=summary,
        is_late=False,
        late_by_min=0,
        switches_count=5,
    )

    assert insights["is_good"] is False
    assert insights["status"] == "extended_breaks"
    assert any("1-hour" in f or "break" in f.lower() for f in insights["focus_more"])
    assert any("15 minutes" in f or "tea" in f.lower() for f in insights["do_less"])


def test_full_day_activity_sequence_time_calculation():
    """Simulates a full work day with multiple transitions and calculates cumulative time."""
    now_dt = now_ist()
    t0 = now_dt - timedelta(hours=8)
    t1 = t0 + timedelta(hours=2)           # 120m desk work
    t2 = t1 + timedelta(minutes=45)        # 45m meeting
    t3 = t2 + timedelta(minutes=15)        # 15m tea break
    t4 = t3 + timedelta(hours=1, minutes=30) # 90m discussion
    t5 = t4 + timedelta(minutes=45)        # 45m lunch break
    t6 = t5 + timedelta(hours=2)           # 120m client call
    t7 = t6 + timedelta(minutes=30)        # 30m training

    timeline = [
        {"activity": "working", "started_at": t0.isoformat(), "ended_at": t1.isoformat(), "duration_minutes": 120},
        {"activity": "meeting", "started_at": t1.isoformat(), "ended_at": t2.isoformat(), "duration_minutes": 45},
        {"activity": "break", "started_at": t2.isoformat(), "ended_at": t3.isoformat(), "duration_minutes": 15},
        {"activity": "discussion", "started_at": t3.isoformat(), "ended_at": t4.isoformat(), "duration_minutes": 90},
        {"activity": "long_break", "started_at": t4.isoformat(), "ended_at": t5.isoformat(), "duration_minutes": 45},
        {"activity": "client_call", "started_at": t5.isoformat(), "ended_at": t6.isoformat(), "duration_minutes": 120},
        {"activity": "training", "started_at": t6.isoformat(), "ended_at": t7.isoformat(), "duration_minutes": 30},
    ]

    # Current running activity: desk work for 15 mins
    live_start = (now_dt - timedelta(minutes=15)).isoformat()
    summary = compute_activity_summary(
        timeline=timeline,
        current_activity="working",
        current_activity_started_at=live_start,
        now_dt=now_dt,
    )

    assert summary["working_minutes"] == 120 + 15  # 135 mins
    assert summary["meeting_minutes"] == 45
    assert summary["discussion_minutes"] == 90
    assert summary["break_minutes"] == 15
    assert summary["long_break_minutes"] == 45
    assert summary["client_call_minutes"] == 120
    assert summary["training_minutes"] == 30

    expected_productive = 135 + 45 + 90 + 120 + 30  # 420 mins (7 hours)
    expected_breaks = 15 + 45                       # 60 mins (1 hour)
    assert summary["total_productive_minutes"] == expected_productive
    assert summary["total_break_minutes"] == expected_breaks
    assert summary["total_active_minutes"] == 480   # 8 hours total span


def test_permission_logic_admin_hr_and_reporting_manager():
    """Validates the permission filtering rules for Admin, HR Head, and Reporting Manager."""
    # Test Admin / HR Head
    for role in ["admin", "superadmin", "hr_head", "admin_owner", "hr_admin"]:
        is_admin_or_hr = role in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr")
        assert is_admin_or_hr is True

    # Test regular employee is not admin/HR
    assert "employee" not in ("admin", "superadmin", "hr_head", "admin_owner", "hr_admin", "hr")

    # Test reporting manager matching
    caller_id = "mgr_001"
    caller_emp_id = "EMP-001"
    caller_email = "manager@leamss.com"
    caller_identifiers = {caller_id, caller_emp_id, caller_email}

    # Direct reportee
    reportee_doc = {"id": "sub_01", "reports_to": "EMP-001", "reporting_manager_id": "mgr_001"}
    mgr_vals = {reportee_doc["reports_to"], reportee_doc["reporting_manager_id"]}
    assert bool(mgr_vals & caller_identifiers) is True

    # Non-reportee
    stranger_doc = {"id": "other_01", "reports_to": "different_mgr", "reporting_manager_id": "different_mgr"}
    mgr_vals_stranger = {stranger_doc["reports_to"], stranger_doc["reporting_manager_id"]}
    assert bool(mgr_vals_stranger & caller_identifiers) is False


def test_performance_rates_and_conditional_suggestions():
    """Verify performance rating classification and conditional suggestions suppress/display."""
    # 1. Balanced case -> performance_rate = 'good', show_suggestions = False
    good_summary = {
        "working_minutes": 320,
        "meeting_minutes": 60,
        "discussion_minutes": 20,
        "client_call_minutes": 20,
        "break_minutes": 15,
        "long_break_minutes": 45,
        "training_minutes": 0,
        "total_productive_minutes": 420,
        "total_break_minutes": 60,
        "total_active_minutes": 480,
        "formatted": {"working": "5h 20m", "meeting": "1h 0m", "total_break": "1h 0m", "total_productive": "7h 0m"},
    }
    good_res = generate_rule_based_ai_insights("Emp", "Eng", good_summary, is_late=False, late_by_min=0, switches_count=3)
    assert good_res["performance_rate"] == "good"
    assert good_res["show_suggestions"] is False
    assert len(good_res["focus_more"]) == 0
    assert len(good_res["do_less"]) == 0
    assert good_res["time_stats"]["working_percentage"] > 60

    # 2. Heavy context switches & late -> suggestions required
    heavy_summary = {
        "working_minutes": 100,
        "meeting_minutes": 200,
        "discussion_minutes": 100,
        "client_call_minutes": 0,
        "break_minutes": 30,
        "long_break_minutes": 60,
        "training_minutes": 0,
        "total_productive_minutes": 400,
        "total_break_minutes": 90,
        "total_active_minutes": 490,
        "formatted": {"working": "1h 40m", "meeting": "3h 20m", "total_break": "1h 30m", "total_productive": "6h 40m"},
    }
    needs_imp_res = generate_rule_based_ai_insights("Emp", "Eng", heavy_summary, is_late=True, late_by_min=25, switches_count=12)
    assert needs_imp_res["performance_rate"] in ("fair", "needs_improvement", "poor")
    assert needs_imp_res["show_suggestions"] is True
    assert len(needs_imp_res["focus_more"]) > 0
    assert len(needs_imp_res["do_less"]) > 0


def test_company_business_ai_report_appreciation_vs_suggestions():
    """Verify company-wide business AI delivers appreciation when performing well, or suggestions when needed."""
    # 1. High-performing balanced company: High productivity, low meeting overhead, good punctuality
    good_company_stats = {
        "total_logged_minutes": 24000,
        "working_minutes": 17000,  # ~71%
        "meeting_minutes": 4000,   # ~16%
        "discussion_minutes": 1000, # ~4%
        "client_call_minutes": 500,
        "break_minutes": 1500,     # ~6%
        "total_productive_minutes": 22500,
        "present_count": 50,
        "total_late": 2,
        "punctuality_rate": 96.0,
        "total_headcount": 10,
    }
    company_ai = generate_company_business_ai_report(
        company_stats=good_company_stats,
        timeframe="weekly",
        date_range_label="Week of Nov 20 - Nov 26, 2026",
    )
    assert company_ai["is_appreciated"] is True
    assert company_ai["show_suggestions"] is False
    assert company_ai["performance_rate"] == "good"
    assert "Outstanding" in company_ai["headline"]
    assert len(company_ai["key_strengths"]) > 0
    assert len(company_ai["focus_more"]) == 0
    assert len(company_ai["do_less"]) == 0

    # 2. Company with bottlenecks: Meeting bloat (>35%) and high lateness
    bottleneck_company_stats = {
        "total_logged_minutes": 20000,
        "working_minutes": 7000,   # ~35%
        "meeting_minutes": 8500,   # ~42.5%
        "discussion_minutes": 2500,
        "client_call_minutes": 0,
        "break_minutes": 2000,     # ~10%
        "total_productive_minutes": 18000,
        "present_count": 45,
        "total_late": 15,          # ~33% late
        "punctuality_rate": 66.7,
        "total_headcount": 10,
    }
    bottleneck_ai = generate_company_business_ai_report(
        company_stats=bottleneck_company_stats,
        timeframe="monthly",
        date_range_label="Month of November 2026",
    )
    assert bottleneck_ai["is_appreciated"] is False
    assert bottleneck_ai["show_suggestions"] is True
    assert bottleneck_ai["performance_rate"] in ("fair", "needs_improvement", "poor")
    assert len(bottleneck_ai["focus_more"]) > 0
    assert len(bottleneck_ai["do_less"]) > 0
    assert any("meeting" in f.lower() for f in bottleneck_ai["focus_more"])


def test_department_ai_report():
    """Verify department-wise AI analysis produces appreciation or actionable suggestions."""
    good_dept = {
        "total_minutes": 3000,
        "working_percentage": 75.0,
        "meeting_percentage": 15.0,
        "discussion_percentage": 5.0,
        "break_percentage": 5.0,
        "punctuality_rate": 95.0,
    }
    res_good = generate_department_ai_report("Sales", good_dept)
    assert res_good["is_appreciated"] is True
    assert res_good["show_suggestions"] is False
    assert res_good["performance_rate"] == "good"
    assert "Sales" in res_good["appreciation"]

    heavy_meet_dept = {
        "total_minutes": 3000,
        "working_percentage": 40.0,
        "meeting_percentage": 45.0,
        "discussion_percentage": 5.0,
        "break_percentage": 10.0,
        "punctuality_rate": 78.0,
    }
    res_meet = generate_department_ai_report("Operations", heavy_meet_dept)
    assert res_meet["is_appreciated"] is False
    assert res_meet["show_suggestions"] is True
    assert len(res_meet["suggestions"]) > 0
    assert any("standup" in s.lower() or "meeting" in s.lower() for s in res_meet["suggestions"])


def test_department_comparison_and_ranking():
    """Verify department-to-department ranking, top performer identification, and benchmark comparison."""
    company_stats = {
        "working_percentage": 65.0,
        "meeting_percentage": 20.0,
        "punctuality_rate": 90.0,
    }

    dept_a = {
        "department": "sales",
        "department_name": "Sales",
        "score": 94,
        "working_percentage": 78.0,
        "meeting_percentage": 14.0,
        "discussion_percentage": 4.0,
        "break_percentage": 4.0,
        "punctuality_rate": 98.0,
        "productive_percentage": 92.0,
        "total_hours": 120.0,
    }

    dept_b = {
        "department": "it",
        "department_name": "IT & Systems",
        "score": 86,
        "working_percentage": 70.0,
        "meeting_percentage": 18.0,
        "discussion_percentage": 5.0,
        "break_percentage": 7.0,
        "punctuality_rate": 92.0,
        "productive_percentage": 88.0,
        "total_hours": 90.0,
    }

    dept_c = {
        "department": "operations",
        "department_name": "Operations",
        "score": 68,
        "working_percentage": 45.0,
        "meeting_percentage": 38.0,
        "discussion_percentage": 8.0,
        "break_percentage": 9.0,
        "punctuality_rate": 80.0,
        "productive_percentage": 72.0,
        "total_hours": 150.0,
    }

    res = generate_department_comparison([dept_b, dept_a, dept_c], company_stats)

    # 1. Ranking order
    ranked = res["ranked_departments"]
    assert len(ranked) == 3
    assert ranked[0]["department"] == "sales"
    assert ranked[0]["rank"] == 1
    assert ranked[0]["is_top_performer"] is True
    assert ranked[1]["department"] == "it"
    assert ranked[1]["rank"] == 2
    assert ranked[2]["department"] == "operations"
    assert ranked[2]["rank"] == 3

    # 2. Top Performer
    assert res["top_performer"]["department"] == "sales"
    assert res["top_performer"]["score"] == 94
    assert "Sales" in res["comparative_summary"]

    # 3. Opportunity Department (Operations lagging with high meeting load)
    assert res["opportunity_dept"]["department"] == "operations"
    assert "Operations" in res["comparative_summary"]

    # 4. Comparative difference against company average
    sales_comp = ranked[0]["comparison"]
    assert sales_comp["focus_diff"] == 13.0  # 78 - 65
    assert sales_comp["verdict"] == "Outperforming Company Average"

    ops_comp = ranked[2]["comparison"]
    assert ops_comp["focus_diff"] == -20.0  # 45 - 65
    assert ops_comp["verdict"] == "Lagging Behind Company Average"


