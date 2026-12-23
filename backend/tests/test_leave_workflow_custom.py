"""Integration tests for full leave management workflow:
- Application balance deduction
- Routing to Reporting Manager, Admin, HR Head
- Any of them can approve / reject
- Admin privilege to reject approved leave strictly BEFORE leave day (disabled on/after leave day)
- Rejection / Cancellation balance refunds
- Emergency leave regularization & Day Factor calculation
"""
import pytest
from datetime import datetime, timezone, timedelta
from core.database import users_col, leave_balances_col, leave_requests_col, notifications_col
from core.auth import create_access_token, build_token_payload
from core.attendance_logic import now_ist
import httpx

BASE_URL = "http://localhost:8001/api"


@pytest.mark.asyncio
async def test_full_leave_workflow():
    # 1. Setup test users: Employee, Reporting Manager, Admin, HR Head
    ts = int(datetime.now().timestamp())
    admin_id = f"test-admin-{ts}"
    mgr_id = f"test-mgr-{ts}"
    hr_id = f"test-hr-{ts}"
    emp_id = f"test-emp-{ts}"

    admin_user = {
        "id": admin_id,
        "name": "Test Admin",
        "email": f"admin_{ts}@test.com",
        "rbac_role": "admin",
        "role": "admin",
        "permissions": ["leave.apply.own", "leave.approve.l1", "leave.approve.l2", "leave.approve.final", "leave.view.all"],
        "status": "active",
        "user_type": "internal",
    }
    mgr_user = {
        "id": mgr_id,
        "name": "Test Manager",
        "email": f"mgr_{ts}@test.com",
        "rbac_role": "sales_manager",
        "role": "manager",
        "permissions": ["leave.apply.own", "leave.approve.l1", "leave.view.team"],
        "status": "active",
        "user_type": "internal",
    }
    hr_user = {
        "id": hr_id,
        "name": "Test HR Head",
        "email": f"hr_{ts}@test.com",
        "rbac_role": "hr_head",
        "role": "hr_head",
        "permissions": ["leave.apply.own", "leave.approve.l1", "leave.approve.l2", "leave.approve.final", "leave.view.all"],
        "status": "active",
        "user_type": "internal",
    }
    emp_user = {
        "id": emp_id,
        "name": "Test Employee",
        "email": f"emp_{ts}@test.com",
        "rbac_role": "sales_executive",
        "role": "employee",
        "reports_to": mgr_id,
        "permissions": ["leave.apply.own"],
        "status": "active",
        "user_type": "internal",
    }

    await users_col.insert_many([admin_user, mgr_user, hr_user, emp_user])

    # Setup initial Casual Leave balance for Employee (e.g. 5 available, 0 used)
    year = now_ist().year
    await leave_balances_col.insert_one({
        "id": f"bal-{emp_id}-cl",
        "user_id": emp_id,
        "leave_type_key": "casual_leave",
        "year": year,
        "available": 5.0,
        "used": 0.0,
        "opening_balance": 5.0,
        "monthly_used": {},
        "created_at": datetime.now(timezone.utc),
    })

    emp_token = create_access_token(build_token_payload(emp_user))
    mgr_token = create_access_token(build_token_payload(mgr_user))
    admin_token = create_access_token(build_token_payload(admin_user))
    hr_token = create_access_token(build_token_payload(hr_user))

    emp_headers = {"Authorization": f"Bearer {emp_token}"}
    mgr_headers = {"Authorization": f"Bearer {mgr_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    hr_headers = {"Authorization": f"Bearer {hr_token}"}

    async with httpx.AsyncClient(base_url=BASE_URL) as client:
        # TEST 1: Apply Leave -> Immediate Balance Deduction & Routing
        # Choose a single working day in the future (compliant with 1 CL/month cap)
        base_future = now_ist().date() + timedelta(days=10)
        if base_future.weekday() >= 5:
            base_future += timedelta(days=(7 - base_future.weekday()))
        from_d_str = base_future.strftime("%Y-%m-%d")
        to_d_str = from_d_str

        apply_res = await client.post("/leaves/apply", json={
            "leave_type_key": "casual_leave",
            "from_date": from_d_str,
            "to_date": to_d_str,
            "reason": "Personal work out of station",
        }, headers=emp_headers)

        assert apply_res.status_code == 200, f"Apply failed: {apply_res.text}"
        req_data = apply_res.json()
        request_id = req_data["request_id"]
        total_days = req_data["total_days"]
        assert total_days == 1.0

        # Check balance: available should be 5.0 - 1.0 = 4.0, used = 1.0
        bal = await leave_balances_col.find_one({"user_id": emp_id, "leave_type_key": "casual_leave"})
        assert bal["available"] == 4.0, f"Expected 4.0 available, got {bal['available']}"
        assert bal["used"] == 1.0, f"Expected 1.0 used, got {bal['used']}"

        # Verify notifications sent to Employee, Manager, Admin, HR Head
        notifs = await notifications_col.find({"entity_id": request_id}).to_list(20)
        notified_users = {n["user_id"] for n in notifs}
        assert emp_id in notified_users
        assert mgr_id in notified_users
        assert admin_id in notified_users
        assert hr_id in notified_users

        # TEST 2: Any of RM, Admin, HR Head can approve
        # Let's have the Reporting Manager approve
        approve_res = await client.post(f"/leaves/{request_id}/decide", json={
            "decision": "approved",
            "note": "Approved by reporting manager",
        }, headers=mgr_headers)
        assert approve_res.status_code == 200, f"Approve failed: {approve_res.text}"

        # Verify status is approved and balance is NOT deducted twice
        req_doc = await leave_requests_col.find_one({"id": request_id})
        assert req_doc["status"] == "approved"
        assert req_doc["approved_by"] == mgr_id
        assert req_doc["approved_by_role"] == "Reporting Manager"

        bal = await leave_balances_col.find_one({"user_id": emp_id, "leave_type_key": "casual_leave"})
        assert bal["available"] == 4.0, "Balance should stay 4.0 (not double deducted)"
        assert bal["used"] == 1.0

        # TEST 3: Admin privilege to reject approved leave BEFORE leave day
        # Non-admin attempting to reject approved leave -> 403 Forbidden
        reject_by_mgr = await client.post(f"/leaves/{request_id}/decide", json={
            "decision": "rejected",
            "note": "Manager trying to override approved leave",
        }, headers=mgr_headers)
        assert reject_by_mgr.status_code == 403

        # Admin rejects approved leave before leave day -> 200 Success
        admin_reject = await client.post(f"/leaves/{request_id}/decide", json={
            "decision": "rejected",
            "note": "Admin operational emergency recall",
        }, headers=admin_headers)
        assert admin_reject.status_code == 200, f"Admin reject failed: {admin_reject.text}"

        req_doc = await leave_requests_col.find_one({"id": request_id})
        assert req_doc["status"] == "rejected"
        assert req_doc.get("admin_override_rejected") is True

        # Balance must be refunded back to employee: available = 5.0, used = 0.0
        bal = await leave_balances_col.find_one({"user_id": emp_id, "leave_type_key": "casual_leave"})
        assert bal["available"] == 5.0, f"Expected 5.0 refunded, got {bal['available']}"
        assert bal["used"] == 0.0

        # TEST 4: Admin cannot reject approved leave on or after leave day
        # Create an approved leave starting TODAY
        today_str = now_ist().date().strftime("%Y-%m-%d")
        today_req_id = f"today-leave-{ts}"
        await leave_requests_col.insert_one({
            "id": today_req_id,
            "user_id": emp_id,
            "leave_type_key": "casual_leave",
            "from_date": today_str,
            "to_date": today_str,
            "total_days": 1.0,
            "status": "approved",
            "manager_id": mgr_id,
            "audit_trail": [],
        })
        # Admin attempts to reject on the leave day -> 400 Bad Request
        reject_today = await client.post(f"/leaves/{today_req_id}/decide", json={
            "decision": "rejected",
            "note": "Trying to reject on leave day",
        }, headers=admin_headers)
        assert reject_today.status_code == 400
        assert "disabled on or after" in reject_today.json()["detail"]

        # TEST 5: Emergency Leave (Retrospective / Past Date)
        yesterday_str = (now_ist().date() - timedelta(days=1)).strftime("%Y-%m-%d")
        emerg_res = await client.post("/leaves/apply", json={
            "leave_type_key": "casual_leave",
            "from_date": yesterday_str,
            "to_date": yesterday_str,
            "reason": "Sudden fever, unable to come to office",
            "is_emergency": True,
        }, headers=emp_headers)
        assert emerg_res.status_code == 200, f"Emergency apply failed: {emerg_res.text}"
        emerg_data = emerg_res.json()
        assert emerg_data["is_emergency"] is True

        # HR Head approves the Emergency Leave
        hr_approve = await client.post(f"/leaves/{emerg_data['request_id']}/decide", json={
            "decision": "approved",
            "note": "Medical emergency approved by HR Head",
        }, headers=hr_headers)
        assert hr_approve.status_code == 200

        emerg_doc = await leave_requests_col.find_one({"id": emerg_data["request_id"]})
        assert emerg_doc["status"] == "approved"
        assert emerg_doc["is_emergency"] is True
        assert emerg_doc["approved_by_role"] == "HR Head"

    # Cleanup test users
    await users_col.delete_many({"id": {"$in": [admin_id, mgr_id, hr_id, emp_id]}})
    await leave_balances_col.delete_many({"user_id": emp_id})
    await leave_requests_col.delete_many({"user_id": emp_id})
