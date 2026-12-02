"""Policy 6: Attendance, Working Hours and Hybrid Work — Comprehensive Verification Suite."""
import os
import sys
import uuid
from datetime import datetime, timezone, timedelta, date
import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import asyncio
import httpx
from server import app
from core.auth import create_access_token, build_token_payload
from core.database import (
    users_col, attendance_logs_col, attendance_settings_col,
    late_marks_tracker_col, leave_balances_col, leave_balance_history_col,
    lwp_records_col, overtime_requests_col, wfh_requests_col,
    wfh_acknowledgements_col, flexi_time_requests_col,
    unauthorised_absence_alerts_col, salary_structures_col, notifications_col,
)
from core.attendance_logic import (
    compute_net_working_minutes, compute_daily_overtime,
    evaluate_punctuality, record_late_mark, get_late_marks_count,
    validate_flexi_time_window, flag_missed_checkouts,
    scan_unauthorised_absences, now_ist,
)


TEST_PREFIX = f"test-p6-{uuid.uuid4().hex[:8]}"
EMP_ID = f"{TEST_PREFIX}-emp"
MGR_ID = f"{TEST_PREFIX}-mgr"
ADMIN_ID = f"{TEST_PREFIX}-admin"
NON_WFH_EMP_ID = f"{TEST_PREFIX}-sales"


def _make_user(uid, name, role, rbac_role, dept, reports_to=None, perms=None):
    return {
        "id": uid,
        "name": name,
        "email": f"{uid}@test.leamss.local",
        "employee_id": uid.upper(),
        "role": role,
        "rbac_role": rbac_role,
        "department": dept,
        "user_type": "internal",
        "status": "active",
        "reports_to": reports_to,
        "permissions": perms or ["attendance.clock.own", "attendance.view.own"],
    }


def _auth_headers(user_doc):
    token = create_access_token(build_token_payload(user_doc))
    return {"Authorization": f"Bearer {token}"}


class AsgiClient:
    def __init__(self, asgi_app, loop):
        self.app = asgi_app
        self.loop = loop

    def _req(self, method, path, **kwargs):
        async def _call():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://testserver",
            ) as ac:
                return await ac.request(method, path, **kwargs)
        return self.loop.run_until_complete(_call())

    def get(self, path, **kwargs):
        return self._req("GET", path, **kwargs)

    def post(self, path, **kwargs):
        return self._req("POST", path, **kwargs)


@pytest.fixture(scope="module")
def test_env():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    client = AsgiClient(app, loop)

    mgr = _make_user(
        MGR_ID, "P6 Manager", "manager", "reporting_manager", "IT",
        perms=["attendance.clock.own", "attendance.view.team", "attendance.update.team", "leave.approve.l1"],
    )
    emp = _make_user(
        EMP_ID, "P6 IT Executive", "employee", "employee", "IT",
        reports_to=MGR_ID,
        perms=["attendance.clock.own", "attendance.view.own"],
    )
    sales_emp = _make_user(
        NON_WFH_EMP_ID, "P6 Sales Executive", "employee", "employee", "Sales",
        reports_to=MGR_ID,
        perms=["attendance.clock.own", "attendance.view.own"],
    )
    admin = _make_user(
        ADMIN_ID, "P6 HR Admin", "admin", "admin_owner", "Human Resources",
        perms=["*"],
    )

    async def _setup():
        await users_col.insert_many([mgr, emp, sales_emp, admin])
        today_year = now_ist().year
        await leave_balances_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": EMP_ID,
            "leave_type_key": "casual_leave",
            "leave_type_name": "Casual Leave",
            "year": today_year,
            "annual_quota": 12,
            "opening": 12,
            "used": 0,
            "available": 1.0,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        })
        await salary_structures_col.insert_one({
            "id": str(uuid.uuid4()),
            "employee_id": EMP_ID,
            "status": "active",
            "effective_from": "2026-01-01",
            "components": {"basic": 20800, "hra": 10400, "special_allowance": 10400},
            "created_at": datetime.now(timezone.utc),
        })

    async def _teardown():
        uids = [EMP_ID, MGR_ID, ADMIN_ID, NON_WFH_EMP_ID]
        for col in [
            users_col, attendance_logs_col, late_marks_tracker_col,
            leave_balances_col, leave_balance_history_col, lwp_records_col,
            overtime_requests_col, wfh_requests_col, wfh_acknowledgements_col,
            flexi_time_requests_col, unauthorised_absence_alerts_col,
            salary_structures_col, notifications_col,
        ]:
            await col.delete_many({"$or": [{"id": {"$in": uids}}, {"user_id": {"$in": uids}}, {"employee_id": {"$in": uids}}]})

    loop.run_until_complete(_setup())
    try:
        yield {
            "client": client,
            "loop": loop,
            "emp": emp,
            "mgr": mgr,
            "sales_emp": sales_emp,
            "admin": admin,
            "emp_h": _auth_headers(emp),
            "mgr_h": _auth_headers(mgr),
            "sales_h": _auth_headers(sales_emp),
            "admin_h": _auth_headers(admin),
        }
    finally:
        loop.run_until_complete(_teardown())
        loop.close()


# 1 & 2. Check-in, check-out, meal-break exclusion, daily 8h & weekly 48h
def test_01_02_punch_in_out_meal_break_and_weekly_hours(test_env):
    c = test_env["client"]
    h = test_env["emp_h"]

    # Reset first
    c.post("/api/attendance/reset-today", headers=h)

    r_in = c.post("/api/attendance/punch-in", json={"work_mode": "office"}, headers=h)
    assert r_in.status_code == 200, r_in.text
    assert r_in.json()["log"]["status"] == "in_progress"

    # Simulate 9h30m span (570 min -> -60m meal break = 510m net = 8h30m, 30m raw OT)
    import asyncio
    nine_half_ago = (now_ist() - timedelta(minutes=570)).isoformat()

    async def _backdate():
        await attendance_logs_col.update_one(
            {"user_id": EMP_ID, "date": now_ist().strftime("%Y-%m-%d")},
            {"$set": {"punch_in_at": nine_half_ago}},
        )

    test_env["loop"].run_until_complete(_backdate())

    r_out = c.post("/api/attendance/punch-out", json={"confirm_short_hours": False}, headers=h)
    assert r_out.status_code == 200, r_out.text
    d = r_out.json()
    assert d["meal_break_minutes"] == 60
    assert d["gross_minutes"] >= 570
    assert d["total_minutes"] >= 510
    assert d["short_hours"] is False
    # No prior overtime request -> unapproved overtime MUST NOT become payable!
    assert d["has_approved_overtime"] is False
    assert d["payable_overtime_minutes"] == 0
    assert d["overtime_amount_inr"] == 0
    assert d["weekly_summary"]["weekly_target_hours"] == 48.0

    # Check net working helper directly
    net = compute_net_working_minutes(540, 60, True)
    assert net["net_minutes"] == 480 and net["meal_break_minutes"] == 60


# 3, 4 & 5. 15-min grace (3/month), every 3rd late arrival -> 0.5 CL, insufficient CL -> 0.5 LWP, no duplicate deductions
def test_03_04_05_grace_period_and_every_third_late_deduction(test_env):
    import asyncio
    ym = "2026-08"

    # Evaluate punctuality: 15m grace up to 3 times
    p_grace = evaluate_punctuality("09:42", {"late_threshold_minutes": 15, "allowed_late_marks_per_month": 3}, "09:30", 15, grace_used_this_month=0)
    assert p_grace["within_grace"] is True and p_grace["is_late"] is False and p_grace["uses_grace_instance"] is True

    p_exhausted = evaluate_punctuality("09:42", {"late_threshold_minutes": 15, "allowed_late_marks_per_month": 3}, "09:30", 15, grace_used_this_month=3)
    assert p_exhausted["within_grace"] is False and p_exhausted["is_late"] is True

    async def _run_late_cycle():
        # Clear any existing tracker for 2026-08
        await late_marks_tracker_col.delete_many({"user_id": EMP_ID, "year_month": ym})
        # Reset CL balance to 0.5 so 1st deduction uses CL (leaving 0), 2nd uses LWP!
        await leave_balances_col.update_one(
            {"user_id": EMP_ID, "leave_type_key": "casual_leave"},
            {"$set": {"available": 0.5, "used": 0}},
        )
        # Use 3 grace instances
        for day in ["2026-08-01", "2026-08-02", "2026-08-03"]:
            res = await record_late_mark(EMP_ID, day, 0, uses_grace_only=True)
            assert res["deduction_applied"] is False

        # 1st & 2nd applicable late arrivals -> NO deduction yet
        r1 = await record_late_mark(EMP_ID, "2026-08-04", 20)
        r2 = await record_late_mark(EMP_ID, "2026-08-05", 25)
        assert r1["deduction_applied"] is False and r2["deduction_applied"] is False

        # 3rd applicable late arrival -> 0.5 CL deduction!
        r3 = await record_late_mark(EMP_ID, "2026-08-06", 22)
        assert r3["deduction_applied"] is True and r3["deduction_type"] == "half_day_cl" and r3["remaining_cl"] == 0.0

        # Duplicate call for same date -> MUST NOT duplicate deduction!
        r3_dup = await record_late_mark(EMP_ID, "2026-08-06", 22)
        assert r3_dup["already_counted"] is True and r3_dup["deduction_applied"] is False

        # 4th & 5th -> no deduction; 6th -> insufficient CL (0.0), falls back to 0.5 LWP!
        r4 = await record_late_mark(EMP_ID, "2026-08-07", 20)
        r5 = await record_late_mark(EMP_ID, "2026-08-08", 20)
        assert r4["deduction_applied"] is False and r5["deduction_applied"] is False
        r6 = await record_late_mark(EMP_ID, "2026-08-10", 20)
        assert r6["deduction_applied"] is True and r6["deduction_type"] == "unpaid_absence"

        summary = await get_late_marks_count(EMP_ID, ym)
        assert summary["grace_used"] == 3
        assert summary["count"] == 6
        assert summary["cl_half_days"] == 1
        assert summary["unpaid_half_days"] == 1

    test_env["loop"].run_until_complete(_run_late_cycle())


# 6. Overtime request, consent, prior approval, 2x wage calculation & managerial comp-off
def test_06_overtime_consent_prior_approval_and_compensation(test_env):
    c = test_env["client"]
    emp_h = test_env["emp_h"]
    mgr_h = test_env["mgr_h"]
    admin_h = test_env["admin_h"]
    today_s = now_ist().strftime("%Y-%m-%d")

    # Without consent -> 400
    r_no_consent = c.post("/api/attendance/overtime/request", json={
        "date": today_s, "expected_hours": 2.0, "reason": "Release deployment", "employee_consent": False
    }, headers=emp_h)
    assert r_no_consent.status_code == 400

    # Reset today and submit with consent
    c.post("/api/attendance/reset-today", headers=emp_h)
    r_ok = c.post("/api/attendance/overtime/request", json={
        "date": today_s, "expected_hours": 2.0, "reason": "Urgent client deployment", "employee_consent": True
    }, headers=emp_h)
    assert r_ok.status_code == 200, r_ok.text
    ot_id = r_ok.json()["request"]["id"]
    assert r_ok.json()["request"]["compensation_type"] == "double_pay"

    # Employee cannot approve own request; sales_emp cannot approve
    r_forbid = c.post(f"/api/attendance/overtime/{ot_id}/decide", json={"decision": "approved"}, headers=emp_h)
    assert r_forbid.status_code == 403

    # Manager approves in advance
    r_app = c.post(f"/api/attendance/overtime/{ot_id}/decide", json={"decision": "approved", "note": "Approved"}, headers=mgr_h)
    assert r_app.status_code == 200, r_app.text

    # Employee punches in & works 11h span (660m - 60m meal = 600m = 10h net -> 2h OT)
    c.post("/api/attendance/punch-in", json={"work_mode": "office"}, headers=emp_h)
    import asyncio
    eleven_h_ago = (now_ist() - timedelta(minutes=660)).isoformat()

    async def _backdate():
        await attendance_logs_col.update_one(
            {"user_id": EMP_ID, "date": today_s},
            {"$set": {"punch_in_at": eleven_h_ago}},
        )

    test_env["loop"].run_until_complete(_backdate())
    r_out = c.post("/api/attendance/punch-out", json={"confirm_short_hours": False}, headers=emp_h)
    assert r_out.status_code == 200, r_out.text
    out_d = r_out.json()
    assert out_d["has_approved_overtime"] is True
    assert out_d["payable_overtime_minutes"] == 120
    # 41600 / (26*8) = 200/hr * 2x * 2h = 800 INR
    assert out_d["overtime_amount_inr"] == 800

    # Managerial category receives comp_off
    next_d = (now_ist().date() + timedelta(days=1)).strftime("%Y-%m-%d")
    r_mgr_ot = c.post("/api/attendance/overtime/request", json={
        "date": next_d, "expected_hours": 4.0, "reason": "Audit supervision", "employee_consent": True
    }, headers=mgr_h)
    assert r_mgr_ot.status_code == 200, r_mgr_ot.text
    assert r_mgr_ot.json()["request"]["compensation_type"] == "comp_off"
    r_hr_rep = c.get("/api/attendance/overtime/report", headers=admin_h)
    assert r_hr_rep.status_code == 200


# 7 & 8. Regular WFH (eligible IT only, max 4 days/month) & Same-Day Emergency WFH + Policy Ack
def test_07_08_wfh_eligibility_4day_limit_and_emergency(test_env):
    c = test_env["client"]
    emp_h = test_env["emp_h"]
    sales_h = test_env["sales_h"]
    mgr_h = test_env["mgr_h"]
    today_s = now_ist().strftime("%Y-%m-%d")
    # Pick 5 future dates in next month so they never collide with today
    nm_year = now_ist().year + (1 if now_ist().month == 12 else 0)
    nm_month = 1 if now_ist().month == 12 else now_ist().month + 1
    d1 = f"{nm_year:04d}-{nm_month:02d}-05"
    d4 = f"{nm_year:04d}-{nm_month:02d}-08"
    d5 = f"{nm_year:04d}-{nm_month:02d}-10"

    # Without policy ack -> 400
    r_no_ack = c.post("/api/attendance/wfh/request", json={
        "wfh_type": "regular", "from_date": d1, "to_date": d1, "reason": "Home setup work"
    }, headers=emp_h)
    assert r_no_ack.status_code == 400

    # Sales (non-eligible) regular WFH -> 403
    r_sales = c.post("/api/attendance/wfh/request", json={
        "wfh_type": "regular", "from_date": d1, "to_date": d1, "reason": "Remote work",
        "policy_acknowledged": True, "reachable_confirmed": True,
        "approved_devices_confirmed": True, "no_physical_docs_confirmed": True,
    }, headers=sales_h)
    assert r_sales.status_code == 403

    # Sales CAN request same-day Emergency WFH
    r_emg = c.post("/api/attendance/wfh/request", json={
        "wfh_type": "emergency", "from_date": today_s, "to_date": today_s,
        "reason": "Transport strike today emergency",
        "policy_acknowledged": True, "reachable_confirmed": True,
        "approved_devices_confirmed": True, "no_physical_docs_confirmed": True,
    }, headers=sales_h)
    assert r_emg.status_code == 200, r_emg.text
    emg_id = r_emg.json()["request"]["id"]
    assert c.post(f"/api/attendance/wfh/{emg_id}/decide", json={"decision": "approved"}, headers=mgr_h).status_code == 200

    # IT employee requests 4 regular WFH days -> approved; 5th day -> blocked by 4-day limit!
    r_4 = c.post("/api/attendance/wfh/request", json={
        "wfh_type": "regular", "from_date": d1, "to_date": d4, "reason": "Deep engineering sprint",
        "policy_acknowledged": True, "reachable_confirmed": True,
        "approved_devices_confirmed": True, "no_physical_docs_confirmed": True,
    }, headers=emp_h)
    assert r_4.status_code == 200, r_4.text
    wfh4_id = r_4.json()["request"]["id"]
    assert c.post(f"/api/attendance/wfh/{wfh4_id}/decide", json={"decision": "approved"}, headers=mgr_h).status_code == 200

    r_5 = c.post("/api/attendance/wfh/request", json={
        "wfh_type": "regular", "from_date": d5, "to_date": d5, "reason": "Fifth day WFH test",
        "policy_acknowledged": True, "reachable_confirmed": True,
        "approved_devices_confirmed": True, "no_physical_docs_confirmed": True,
    }, headers=emp_h)
    assert r_5.status_code == 400 and "limit" in r_5.text.lower()


# 9. Flexi-Time (08:30-10:30), core hours (10:30-17:30), and active shift application
def test_09_flexi_time_and_core_hours(test_env):
    c = test_env["client"]
    emp_h = test_env["emp_h"]
    mgr_h = test_env["mgr_h"]
    today_s = now_ist().strftime("%Y-%m-%d")

    # Invalid start time (07:30) -> 400
    r_bad = c.post("/api/attendance/flexi-time/request", json={
        "requested_start_time": "07:30", "effective_from": today_s, "effective_to": today_s, "reason": "Too early"
    }, headers=emp_h)
    assert r_bad.status_code == 400

    # Valid 08:30 -> end time 17:30 (covers 10:30-17:30 core hours)
    r_prev = c.post("/api/attendance/flexi-time/preview", json={
        "requested_start_time": "08:30", "effective_from": today_s, "effective_to": today_s
    }, headers=emp_h)
    assert r_prev.status_code == 200 and r_prev.json()["valid"] is True
    assert r_prev.json()["calculated_end_time"] == "17:30"
    assert r_prev.json()["core_hours_covered"] is True

    r_req = c.post("/api/attendance/flexi-time/request", json={
        "requested_start_time": "08:30", "effective_from": today_s, "effective_to": today_s, "reason": "Morning commute sync"
    }, headers=emp_h)
    assert r_req.status_code == 200, r_req.text
    fid = r_req.json()["request"]["id"]
    assert c.post(f"/api/attendance/flexi-time/{fid}/decide", json={"decision": "approved"}, headers=mgr_h).status_code == 200

    # Verify active shift reflects Flexi-Time 08:30 - 17:30
    r_st = c.get("/api/attendance/current-status", headers=emp_h)
    assert r_st.status_code == 200
    assert r_st.json()["active_shift"]["start_time"] == "08:30"
    assert r_st.json()["active_shift"]["end_time"] == "17:30"
    assert r_st.json()["active_shift"]["is_flexi_time"] is True


# 10 & 11 & 12. Unauthorised absence alerts (>3 days), contact attempts, HR misconduct gating, missed checkout, permissions
def test_10_11_12_unauthorised_absence_missed_checkout_and_rbac(test_env):
    c = test_env["client"]
    emp_h = test_env["emp_h"]
    admin_h = test_env["admin_h"]
    import asyncio

    # Missed check-out guard: insert unclosed yesterday log, run flag_missed_checkouts
    yest = (now_ist().date() - timedelta(days=1)).strftime("%Y-%m-%d")

    async def _seed_missed():
        sales_uid = NON_WFH_EMP_ID
        await attendance_logs_col.delete_many({"user_id": sales_uid, "date": yest})
        await attendance_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": sales_uid,
            "date": yest,
            "year_month": yest[:7],
            "punch_in_at": f"{yest}T09:30:00+05:30",
            "punch_out_at": None,
            "status": "in_progress",
            "created_at": datetime.now(timezone.utc),
        })
        await flag_missed_checkouts(user_id=sales_uid)
        doc = await attendance_logs_col.find_one({"user_id": sales_uid, "date": yest}, {"_id": 0})
        assert doc["missed_punch_out"] is True
        assert doc["status"] == "incomplete"
        assert doc["total_minutes"] == 0
        assert doc["overtime_minutes"] == 0

    test_env["loop"].run_until_complete(_seed_missed())

    # Employee forbidden from HR/Admin endpoints
    assert c.get("/api/attendance/unauthorised-absence/alerts", headers=emp_h).status_code == 403
    assert c.get("/api/attendance/reports/late-arrivals", headers=emp_h).status_code == 403

    # HR/Admin scans unauthorised absences (>3 consecutive working days for test users with no punches)
    r_scan = c.post("/api/attendance/unauthorised-absence/scan?lookback_days=14", headers=admin_h)
    assert r_scan.status_code == 200, r_scan.text
    assert r_scan.json()["alerts_created"] >= 1

    r_alerts = c.get("/api/attendance/unauthorised-absence/alerts", headers=admin_h)
    assert r_alerts.status_code == 200
    emp_alert = next((a for a in r_alerts.json()["alerts"] if a["user_id"] in (EMP_ID, NON_WFH_EMP_ID)), None)
    assert emp_alert is not None
    assert emp_alert["misconduct_classified"] is False

    # Cannot mark misconduct before contacting employee AND emergency contact!
    r_premature = c.post(f"/api/attendance/unauthorised-absence/{emp_alert['id']}/review", json={
        "status": "misconduct_confirmed", "notes": "Trying before contact"
    }, headers=admin_h)
    assert r_premature.status_code == 400

    # Log both contact attempts, then HR review succeeds
    assert c.post(f"/api/attendance/unauthorised-absence/{emp_alert['id']}/contact-attempt", json={
        "target": "employee", "method": "phone", "outcome": "no_answer", "notes": "Called mobile twice"
    }, headers=admin_h).status_code == 200
    assert c.post(f"/api/attendance/unauthorised-absence/{emp_alert['id']}/contact-attempt", json={
        "target": "emergency_contact", "method": "phone", "outcome": "reached", "notes": "Spoke with family"
    }, headers=admin_h).status_code == 200

    r_rev = c.post(f"/api/attendance/unauthorised-absence/{emp_alert['id']}/review", json={
        "status": "contacted_resolved", "notes": "Employee confirmed medical issue, regularizing leave"
    }, headers=admin_h)
    assert r_rev.status_code == 200

    # Policy 6 HR Admin Dashboard & Late Report
    r_dash = c.get("/api/attendance/admin/policy6-dashboard", headers=admin_h)
    assert r_dash.status_code == 200
    kpis = r_dash.json()["kpis"]
    for key in ("present", "absent", "on_leave", "working_remotely", "late_arrivals", "half_day", "overtime_pending", "pending_wfh", "unauthorised_absence_alerts"):
        assert key in kpis

    r_late = c.get("/api/attendance/reports/late-arrivals?year_month=2026-08", headers=admin_h)
    assert r_late.status_code == 200
    assert r_late.json()["summary"]["monetary_fines_imposed"] == 0
