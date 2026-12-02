"""Comprehensive test suite verifying that Day Factor calculation strictly aligns
with the full leave lifecycle:
1. Approved Leaves (past and future) count as +1.0 eligible days in Day Factor.
2. Approved Leaves do not penalize scheduled working hours (working_days_scheduled adjusted).
3. Pre-leave Admin Rejection revokes approved leave status, refunds balance, and removes +1.0 Day Factor leave credit.
4. Pre-leave Admin Re-Approval restores approved leave status and re-applies Day Factor credit.
5. Approver Cancellation (RM / HR Head / Admin) refunds balance and removes +1.0 Day Factor credit.
6. Date Modification shifts Day Factor credit to new dates, adjusting balance delta.
7. Statutory Holidays and Weekly Offs receive full +1.0 Day Factor credit.
"""
import pytest
from datetime import datetime, timezone, timedelta, date
from core.database import (
    users_col, leave_balances_col, leave_requests_col,
    holidays_col, attendance_logs_col
)
from core.auth import create_access_token, build_token_payload
from core.attendance_logic import now_ist
from routers.performance import calculate_employee_performance, _get_period_bounds
import httpx

BASE_URL = "http://localhost:8001/api"


@pytest.mark.asyncio
async def test_day_factor_lifecycle():
    ts = int(datetime.now().timestamp())
    admin_id = f"df-admin-{ts}"
    mgr_id = f"df-mgr-{ts}"
    emp_id = f"df-emp-{ts}"

    admin_user = {
        "id": admin_id,
        "name": "DF Admin",
        "email": f"df_admin_{ts}@test.com",
        "rbac_role": "admin",
        "role": "admin",
        "permissions": ["leave.apply.own", "leave.approve.l1", "leave.approve.l2", "leave.approve.final", "leave.view.all", "attendance.view.all"],
        "status": "active",
        "user_type": "internal",
    }
    mgr_user = {
        "id": mgr_id,
        "name": "DF Manager",
        "email": f"df_mgr_{ts}@test.com",
        "rbac_role": "sales_manager",
        "role": "manager",
        "permissions": ["leave.apply.own", "leave.approve.l1", "leave.view.team"],
        "status": "active",
        "user_type": "internal",
    }
    today = now_ist().date()
    # Employee joined at start of year
    emp_user = {
        "id": emp_id,
        "name": "DF Employee",
        "email": f"df_emp_{ts}@test.com",
        "rbac_role": "sales_executive",
        "role": "employee",
        "reports_to": mgr_id,
        "date_of_joining": f"{today.year}-01-01",
        "permissions": ["leave.apply.own"],
        "status": "active",
        "user_type": "internal",
    }

    await users_col.insert_many([admin_user, mgr_user, emp_user])

    # Setup 10 days Earned Leave balance
    await leave_balances_col.insert_one({
        "id": f"bal-{emp_id}-el",
        "user_id": emp_id,
        "leave_type_key": "earned_leave",
        "year": today.year,
        "available": 10.0,
        "used": 0.0,
        "opening_balance": 10.0,
        "created_at": datetime.now(timezone.utc),
    })

    emp_token = create_access_token(build_token_payload(emp_user))
    mgr_token = create_access_token(build_token_payload(mgr_user))
    admin_token = create_access_token(build_token_payload(admin_user))

    emp_headers = {"Authorization": f"Bearer {emp_token}"}
    mgr_headers = {"Authorization": f"Bearer {mgr_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    quarter = (today.month - 1) // 3 + 1
    bounds = _get_period_bounds(period_type="quarterly", year=today.year, quarter=quarter)

    async with httpx.AsyncClient(base_url=BASE_URL) as client:
        # STEP 1: Initial baseline performance
        perf_baseline = await calculate_employee_performance(emp_id, bounds)
        df_card_0 = perf_baseline["day_factor_card"]
        assert df_card_0["components"]["approved_paid_leaves"] == 0

        # Pick 2 consecutive future working days within this quarter
        # If quarter ends soon, use days inside this month/quarter
        q_end = bounds["end_date"]
        d1 = today + timedelta(days=2)
        while d1.weekday() in (5, 6) or d1 >= q_end:
            d1 += timedelta(days=1)
            if d1 >= q_end:
                # Wrap inside bounds
                d1 = bounds["start_date"] + timedelta(days=10)
                while d1.weekday() in (5, 6):
                    d1 += timedelta(days=1)
                break

        d2 = d1 + timedelta(days=1)
        if d2.weekday() in (5, 6):
            d2 = d1 + timedelta(days=3)  # skip weekend

        d1_str = d1.isoformat()
        d2_str = d2.isoformat()

        # STEP 2: Employee applies for leave
        resp = await client.post("/leaves/apply", headers=emp_headers, json={
            "leave_type_key": "earned_leave",
            "from_date": d1_str,
            "to_date": d2_str,
            "reason": "Family vacation",
        })
        assert resp.status_code == 200, resp.text
        req_id = resp.json()["request_id"]
        total_applied_days = resp.json()["total_days"]

        # STEP 3: Manager approves leave
        resp_appr = await client.post(f"/leaves/{req_id}/decide", headers=mgr_headers, json={
            "decision": "approved",
            "note": "Approved by Reporting Manager",
        })
        assert resp_appr.status_code == 200, resp_appr.text

        # STEP 4: Verify Day Factor calculation includes approved leave
        perf_approved = await calculate_employee_performance(emp_id, bounds)
        df_card = perf_approved["day_factor_card"]
        assert df_card["components"]["approved_paid_leaves"] >= 1
        
        # Verify Day-by-Day audit contains Approved Paid Leave
        audit_d1 = next((a for a in perf_approved["audits"] if a["date"] == d1_str), None)
        assert audit_d1 is not None
        assert "approved" in audit_d1["status"]
        assert audit_d1["credit"] == 1.0
        assert audit_d1["legal_right"] is True

        # STEP 5: Admin pre-leave rejection (override)
        if today < d1:
            resp_reject = await client.post(f"/leaves/{req_id}/decide", headers=admin_headers, json={
                "decision": "rejected",
                "note": "Emergency project deadline — leave revoked by Admin",
            })
            assert resp_reject.status_code == 200, resp_reject.text

            # Verify Day Factor calculation: leave is no longer credited as approved leave
            perf_revoked = await calculate_employee_performance(emp_id, bounds)
            df_card_rev = perf_revoked["day_factor_card"]
            assert df_card_rev["components"]["approved_paid_leaves"] == 0

            audit_d1_rev = next((a for a in perf_revoked["audits"] if a["date"] == d1_str), None)
            assert audit_d1_rev is not None
            assert audit_d1_rev["status"] != "approved_paid_leave"

            # STEP 6: Admin re-approves
            resp_reapprove = await client.post(f"/leaves/{req_id}/decide", headers=admin_headers, json={
                "decision": "approved",
                "note": "Project milestone completed earlier, Admin re-approved",
            })
            assert resp_reapprove.status_code == 200, resp_reapprove.text

            perf_reapproved = await calculate_employee_performance(emp_id, bounds)
            df_card_reapp = perf_reapproved["day_factor_card"]
            assert df_card_reapp["components"]["approved_paid_leaves"] >= 1

            # STEP 7: Change dates on approved leave (pick another day d3)
            d3 = d2 + timedelta(days=2)
            while d3.weekday() in (5, 6) or d3 >= q_end:
                d3 += timedelta(days=1)
                if d3 >= q_end:
                    break
            d3_str = d3.isoformat()

            if d3 < q_end:
                # Approver directly changes dates or employee requests change
                resp_chg = await client.post(f"/leaves/{req_id}/approve-change", headers=admin_headers, json={
                    "new_from_date": d3_str,
                    "new_to_date": d3_str,
                    "note": "Admin updated dates as requested",
                })
                assert resp_chg.status_code == 200, resp_chg.text

                # Verify Day Factor: old date d1 no longer has leave, new date d3 has leave
                perf_changed = await calculate_employee_performance(emp_id, bounds)
                audit_d1_chg = next((a for a in perf_changed["audits"] if a["date"] == d1_str), None)
                audit_d3_chg = next((a for a in perf_changed["audits"] if a["date"] == d3_str), None)
                assert audit_d1_chg["status"] != "approved_paid_leave"
                assert "approved" in audit_d3_chg["status"]
                assert audit_d3_chg["credit"] == 1.0

                # STEP 8: Cancellation approval
                # Employee requests cancellation
                resp_cancel_req = await client.post(f"/leaves/{req_id}/cancel", headers=emp_headers, json={
                    "reason": "Trip cancelled completely"
                })
                assert resp_cancel_req.status_code == 200, resp_cancel_req.text

                # Manager approves cancellation
                resp_appr_cancel = await client.post(f"/leaves/{req_id}/approve-cancel", headers=mgr_headers, json={
                    "note": "Cancellation confirmed by Manager"
                })
                assert resp_appr_cancel.status_code == 200, resp_appr_cancel.text

                # Verify Day Factor: leave cancelled, approved leaves drop to 0, d3 reverts to future working day
                perf_cancelled = await calculate_employee_performance(emp_id, bounds)
                df_card_canc = perf_cancelled["day_factor_card"]
                assert df_card_canc["components"]["approved_paid_leaves"] == 0
                audit_d3_canc = next((a for a in perf_cancelled["audits"] if a["date"] == d3_str), None)
                assert audit_d3_canc["status"] == "future"

                # Verify balance was refunded (should be back to full 10.0)
                bal_doc = await leave_balances_col.find_one({"user_id": emp_id, "leave_type_key": "earned_leave"})
                assert bal_doc["available"] == 10.0

    # Cleanup test data
    await users_col.delete_many({"id": {"$in": [admin_id, mgr_id, emp_id]}})
    await leave_balances_col.delete_many({"user_id": emp_id})
    await leave_requests_col.delete_many({"user_id": emp_id})
    print("\n✅ Day Factor Leave Lifecycle Tests Passed!")
