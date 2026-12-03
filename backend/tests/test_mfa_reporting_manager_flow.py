"""End-to-end verification of Device MFA -> Reporting Manager OTP routing, Authenticator setup, Manager MFA reset, and Manager reassignment."""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone

import httpx
import jwt
import pyotp
import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from server import app
from core.auth import build_token_payload, create_access_token, get_password_hash
from core.database import attendance_logs_col, notifications_col, users_col


class AsgiClient:
    def __init__(self, asgi_app, loop):
        self.app = asgi_app
        self.loop = loop

    async def _req(self, method, path, **kwargs):
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, **kwargs)

    def get(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("GET", path, **kwargs))

    def post(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("POST", path, **kwargs))

    def patch(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("PATCH", path, **kwargs))


def _auth_headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_mfa_reporting_manager_routing_reset_and_reassignment():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-mfa-{uuid.uuid4().hex[:8]}"

    admin_id = f"{prefix}-admin"
    mgr1_id = f"{prefix}-mgr1"
    mgr2_id = f"{prefix}-mgr2"
    emp_id = f"{prefix}-emp"
    emp_pwd = "EmpPass@123"
    now = datetime.now(timezone.utc)

    admin_doc = {
        "id": admin_id,
        "employee_id": f"{prefix.upper()}-ADM",
        "name": "MFA Test Admin",
        "email": f"{admin_id}@test.leamss.local",
        "password": get_password_hash("AdminPass@123"),
        "role": "admin",
        "rbac_role": "admin",
        "user_type": "internal",
        "status": "active",
        "permissions": ["*"],
        "first_login_completed": True,
        "trusted_devices": [{"device_id": "adm-dev", "name": "Test"}],
        "created_at": now,
    }
    mgr1_doc = {
        "id": mgr1_id,
        "employee_id": f"{prefix.upper()}-M1",
        "name": "Reporting Manager One",
        "email": f"{mgr1_id}@test.leamss.local",
        "password": get_password_hash("MgrPass@123"),
        "role": "case_manager",
        "rbac_role": "case_manager",
        "user_type": "internal",
        "status": "active",
        "permissions": ["attendance.clock.own", "attendance.view.own"],
        "first_login_completed": True,
        "trusted_devices": [{"device_id": "m1-dev", "name": "Test"}],
        "created_at": now,
    }
    mgr2_doc = {
        "id": mgr2_id,
        "employee_id": f"{prefix.upper()}-M2",
        "name": "Reporting Manager Two",
        "email": f"{mgr2_id}@test.leamss.local",
        "password": get_password_hash("MgrPass@123"),
        "role": "case_manager",
        "rbac_role": "case_manager",
        "user_type": "internal",
        "status": "active",
        "permissions": ["attendance.clock.own", "attendance.view.own"],
        "first_login_completed": True,
        "trusted_devices": [{"device_id": "m2-dev", "name": "Test"}],
        "created_at": now,
    }
    emp_doc = {
        "id": emp_id,
        "employee_id": f"{prefix.upper()}-E1",
        "name": "First Time Employee",
        "email": f"{emp_id}@test.leamss.local",
        "password": get_password_hash(emp_pwd),
        "role": "staff",
        "rbac_role": "staff",
        "department": "it",
        "user_type": "internal",
        "status": "active",
        "reports_to": mgr1_id,
        "reporting_manager_id": mgr1_id,
        "permissions": ["attendance.clock.own", "attendance.view.own"],
        "two_fa_required": True,
        "two_fa_enabled": False,
        "totp_configured": False,
        "first_login_completed": False,
        "trusted_devices": [],
        "created_at": now,
    }

    async def setup_db():
        await users_col.insert_many([admin_doc, mgr1_doc, mgr2_doc, emp_doc])

    async def cleanup_db():
        await users_col.delete_many({"id": {"$in": [admin_id, mgr1_id, mgr2_id, emp_id]}})
        await notifications_col.delete_many(
            {"$or": [{"user_id": {"$in": [mgr1_id, mgr2_id, emp_id]}}, {"employee_id": emp_id}]}
        )
        await attendance_logs_col.delete_many({"user_id": emp_id})

    loop.run_until_complete(setup_db())

    try:
        # 1. First-time login from Device A -> Code goes ONLY to Manager 1, NOT displayed in login response
        res1 = client.post(
            "/api/auth/login",
            json={
                "email": emp_doc["email"],
                "password": emp_pwd,
                "device_id": "device-alpha",
                "device_name": "Chrome on MacBook",
            },
        )
        assert res1.status_code == 200, res1.text
        d1 = res1.json()
        assert d1["mfa_required"] is True
        assert d1["sent_to_manager"] is True
        assert d1["manager_name"] == "Reporting Manager One"
        assert d1["mfa_reason"] == "first_time_login"
        assert "demo_code" not in d1
        unverified_claims = jwt.decode(d1["mfa_token"], options={"verify_signature": False})
        assert "otp_code" not in unverified_claims

        # Manager 1 sees the live OTP in Manageable Employees and in notifications; Manager 2 does NOT
        m1_list = client.get("/api/totp/manageable-employees", headers=_auth_headers(mgr1_doc))
        assert m1_list.status_code == 200
        m1_emps = {e["id"]: e for e in m1_list.json()["employees"]}
        assert emp_id in m1_emps
        pending_code_1 = m1_emps[emp_id]["pending_login_mfa"]["code"]
        assert len(pending_code_1) == 6 and pending_code_1.isdigit()

        m2_list = client.get("/api/totp/manageable-employees", headers=_auth_headers(mgr2_doc))
        assert m2_list.status_code == 200
        assert all(e["id"] != emp_id for e in m2_list.json()["employees"])

        mgr1_notif = loop.run_until_complete(
            notifications_col.find_one({"user_id": mgr1_id, "employee_id": emp_id, "type": "security_mfa"}, {"_id": 0})
        )
        assert mgr1_notif is not None and mgr1_notif["code"] == pending_code_1

        # 2. Hardcoded "123456" must be rejected on /api/auth/mfa-verify
        bad_verify = client.post(
            "/api/auth/mfa-verify",
            json={
                "mfa_token": d1["mfa_token"],
                "otp": "123456" if pending_code_1 != "123456" else "654321",
                "device_id": "device-alpha",
                "device_name": "Chrome on MacBook",
            },
        )
        assert bad_verify.status_code == 400

        # Valid code from Reporting Manager 1 succeeds & marks Device A trusted
        good_verify = client.post(
            "/api/auth/mfa-verify",
            json={
                "mfa_token": d1["mfa_token"],
                "otp": pending_code_1,
                "device_id": "device-alpha",
                "device_name": "Chrome on MacBook",
            },
        )
        assert good_verify.status_code == 200, good_verify.text
        emp_jwt = good_verify.json()["token"]
        emp_headers = {"Authorization": f"Bearer {emp_jwt}"}

        # 3. Re-login on SAME trusted Device A skips login OTP
        same_dev_login = client.post(
            "/api/auth/login",
            json={
                "email": emp_doc["email"],
                "password": emp_pwd,
                "device_id": "device-alpha",
                "device_name": "Chrome on MacBook",
            },
        )
        assert same_dev_login.status_code == 200
        assert same_dev_login.json().get("mfa_required") is not True
        assert "token" in same_dev_login.json()

        # Login from NEW Device B triggers new_device OTP to Manager 1
        new_dev_login = client.post(
            "/api/auth/login",
            json={
                "email": emp_doc["email"],
                "password": emp_pwd,
                "device_id": "device-beta",
                "device_name": "Safari on iPhone",
            },
        )
        assert new_dev_login.status_code == 200
        d_beta = new_dev_login.json()
        assert d_beta["mfa_required"] is True
        assert d_beta["mfa_reason"] == "new_device"
        assert "demo_code" not in d_beta

        # 4. First-time Authenticator QR Setup (Punch In -> /totp/setup -> /totp/verify-setup)
        punch_res = client.post("/api/attendance/punch-in", json={"work_mode": "office"}, headers=emp_headers)
        assert punch_res.status_code == 200, punch_res.text

        setup_res = client.get("/api/totp/setup", headers=emp_headers)
        assert setup_res.status_code == 200, setup_res.text
        setup_data = setup_res.json()
        assert setup_data["already_configured"] is False
        assert setup_data["qr_code"].startswith("data:image/png;base64,")
        real_totp_code = pyotp.TOTP(setup_data["secret"]).now()

        verify_setup = client.post(
            "/api/totp/verify-setup",
            json={"secret": setup_data["secret"], "code": real_totp_code},
            headers=emp_headers,
        )
        assert verify_setup.status_code == 200, verify_setup.text
        assert verify_setup.json()["totp_configured"] is True
        assert verify_setup.json()["mfa_verified"] is True

        # 5. Reporting Manager 1 can reset employee MFA; unrelated Manager 2 gets 403
        unauth_reset = client.post(
            f"/api/totp/employee/{emp_id}/manage",
            json={"action": "reset_all"},
            headers=_auth_headers(mgr2_doc),
        )
        assert unauth_reset.status_code == 403

        mgr1_reset = client.post(
            f"/api/totp/employee/{emp_id}/manage",
            json={"action": "reset_all", "reason": "Phone replaced"},
            headers=_auth_headers(mgr1_doc),
        )
        assert mgr1_reset.status_code == 200, mgr1_reset.text
        assert mgr1_reset.json()["totp_configured"] is False
        assert mgr1_reset.json()["devices_reset"] is True

        # After reset_all, employee must verify Device A again via Manager 1 and re-pair QR
        relogin_after_reset = client.post(
            "/api/auth/login",
            json={
                "email": emp_doc["email"],
                "password": emp_pwd,
                "device_id": "device-alpha",
                "device_name": "Chrome on MacBook",
            },
        )
        assert relogin_after_reset.status_code == 200
        d_reset = relogin_after_reset.json()
        assert d_reset["mfa_required"] is True

        m1_list_after = client.get("/api/totp/manageable-employees", headers=_auth_headers(mgr1_doc))
        old_mgr_code = {e["id"]: e for e in m1_list_after.json()["employees"]}[emp_id]["pending_login_mfa"]["code"]

        # 6. Reporting Manager changes from Manager 1 -> Manager 2
        reassign = client.patch(
            f"/api/employees/{emp_id}",
            json={"reports_to": mgr2_id},
            headers=_auth_headers(admin_doc),
        )
        assert reassign.status_code == 200, reassign.text

        # Old manager's challenge code is immediately rejected
        stale_verify = client.post(
            "/api/auth/mfa-verify",
            json={
                "mfa_token": d_reset["mfa_token"],
                "otp": old_mgr_code,
                "device_id": "device-alpha",
                "device_name": "Chrome on MacBook",
            },
        )
        assert stale_verify.status_code == 400

        # Old manager loses access to manage employee MFA; New manager gains access
        m1_after_reassign = client.post(
            f"/api/totp/employee/{emp_id}/manage",
            json={"action": "reset"},
            headers=_auth_headers(mgr1_doc),
        )
        assert m1_after_reassign.status_code == 403

        m1_list_post = client.get("/api/totp/manageable-employees", headers=_auth_headers(mgr1_doc))
        assert all(e["id"] != emp_id for e in m1_list_post.json()["employees"])

        # Resending or logging in now routes OTP strictly to Manager 2
        resend_res = client.post(
            "/api/auth/mfa-resend",
            json={
                "mfa_token": d_reset["mfa_token"],
                "device_id": "device-alpha",
                "device_name": "Chrome on MacBook",
            },
        )
        assert resend_res.status_code == 200, resend_res.text
        d_new_mgr = resend_res.json()
        assert d_new_mgr["manager_name"] == "Reporting Manager Two"
        assert "demo_code" not in d_new_mgr

        m2_list_post = client.get("/api/totp/manageable-employees", headers=_auth_headers(mgr2_doc))
        assert m2_list_post.status_code == 200
        m2_emps = {e["id"]: e for e in m2_list_post.json()["employees"]}
        assert emp_id in m2_emps
        new_mgr_code = m2_emps[emp_id]["pending_login_mfa"]["code"]

        # Verify with Manager 2's code succeeds
        final_verify = client.post(
            "/api/auth/mfa-verify",
            json={
                "mfa_token": d_new_mgr["mfa_token"],
                "otp": new_mgr_code,
                "device_id": "device-alpha",
                "device_name": "Chrome on MacBook",
            },
        )
        assert final_verify.status_code == 200, final_verify.text

        # Manager 2 can reset Employee's MFA now
        m2_reset = client.post(
            f"/api/totp/employee/{emp_id}/manage",
            json={"action": "reset_device"},
            headers=_auth_headers(mgr2_doc),
        )
        assert m2_reset.status_code == 200, m2_reset.text
    finally:
        loop.run_until_complete(cleanup_db())
        loop.close()


def test_renamed_admin_bypasses_reporting_manager_otp():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-adm-login-{uuid.uuid4().hex[:8]}"
    admin_id = f"{prefix}-admin"
    admin_email = f"{prefix}-rohit@leamss.test"
    admin_pwd = "AdminPass@123"
    now = datetime.now(timezone.utc)

    admin_doc = {
        "id": admin_id,
        "employee_id": f"{prefix.upper()}-ADM",
        "name": "Rohit Alluri",
        "email": admin_email,
        "password": get_password_hash(admin_pwd),
        "role": "admin",
        "rbac_role": "admin",
        "user_type": "internal",
        "status": "active",
        "first_login_completed": False,
        "created_at": now,
    }

    async def seed():
        await users_col.insert_one(admin_doc)

    async def cleanup():
        await users_col.delete_many({"id": admin_id})

    loop.run_until_complete(seed())
    try:
        res = client.post(
            "/api/auth/login",
            json={
                "email": admin_email,
                "password": admin_pwd,
                "device_id": "fresh-device-id",
                "device_name": "Chrome on MacBook",
            },
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body.get("mfa_required") is not True, f"Renamed admin should bypass Reporting Manager OTP, got: {body}"
        assert body.get("token"), f"Expected token directly, got: {body}"
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
