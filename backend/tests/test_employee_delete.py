"""End-to-end verification of DELETE /api/employees/{employee_id} (hard delete + audit + guards)."""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone

import httpx

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from server import app
from core.auth import build_token_payload, create_access_token
from core.database import db, users_col


class AsgiClient:
    def __init__(self, asgi_app, loop):
        self.app = asgi_app
        self.loop = loop

    async def _req(self, method, path, **kwargs):
        transport = httpx.ASGITransport(app=self.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, **kwargs)

    def delete(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("DELETE", path, **kwargs))


def _auth_headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_employee_hard_delete_guards_cleanup_and_audit():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-del-{uuid.uuid4().hex[:8]}"

    admin_id = f"{prefix}-admin"
    other_admin_id = f"{prefix}-other-admin"
    target_id = f"{prefix}-target"
    sub_id = f"{prefix}-sub"
    now = datetime.now(timezone.utc)

    admin_doc = {
        "id": admin_id,
        "employee_id": f"{prefix.upper()}-ADM",
        "name": "Test Admin",
        "email": f"{admin_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin",
        "status": "active",
        "employment_status": "active",
        "created_at": now,
    }
    other_admin_doc = {
        "id": other_admin_id,
        "employee_id": f"{prefix.upper()}-ADM2",
        "name": "Protected Admin",
        "email": f"{other_admin_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin_owner",
        "status": "active",
        "employment_status": "active",
        "created_at": now,
    }
    target_doc = {
        "id": target_id,
        "employee_id": f"{prefix.upper()}-EMP1",
        "name": "Disposable Test User",
        "email": f"{target_id}@leamss.test",
        "role": "sales_executive",
        "rbac_role": "sales_executive",
        "status": "active",
        "employment_status": "active",
        "created_at": now,
    }
    sub_doc = {
        "id": sub_id,
        "employee_id": f"{prefix.upper()}-SUB1",
        "name": "Subordinate Test User",
        "email": f"{sub_id}@leamss.test",
        "role": "sales_executive",
        "rbac_role": "sales_executive",
        "reports_to": target_id,
        "reporting_manager_id": target_id,
        "status": "active",
        "employment_status": "active",
        "created_at": now,
    }

    async def seed():
        await users_col.insert_many([admin_doc, other_admin_doc, target_doc, sub_doc])
        await db["attendance_logs"].insert_one({"id": f"{prefix}-att", "user_id": target_id, "date": "2026-12-01"})
        await db["leave_requests"].insert_one({"id": f"{prefix}-lr", "user_id": target_id, "status": "approved"})
        await db["leave_balances"].insert_one({"id": f"{prefix}-lb", "user_id": target_id, "leave_type": "CL", "balance": 5})
        await db["lwp_records"].insert_one({"id": f"{prefix}-lwp", "user_id": target_id, "lwp_days": 1.0})
        await db["salary_structures"].insert_one({"id": f"{prefix}-sal", "employee_id": target_id, "ctc": 600000})
        await db["payslips"].insert_one({"id": f"{prefix}-ps", "employee_id": target_id, "month": "2026-12"})
        await db["notifications"].insert_one({"id": f"{prefix}-notif", "user_id": target_id, "message": "hi"})

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_id, other_admin_id, target_id, sub_id]}})
        for col_name in ("attendance_logs", "leave_requests", "leave_balances", "lwp_records", "notifications"):
            await db[col_name].delete_many({"user_id": target_id})
        for col_name in ("salary_structures", "payslips"):
            await db[col_name].delete_many({"employee_id": target_id})
        await db["activity_log"].delete_many({"entity_id": target_id})
        await db["audit_logs"].delete_many({"target_id": target_id})

    async def inspect_after_delete():
        return {
            "target_user": await users_col.find_one({"id": target_id}),
            "sub_user": await users_col.find_one({"id": sub_id}, {"_id": 0}),
            "att_count": await db["attendance_logs"].count_documents({"user_id": target_id}),
            "leave_count": await db["leave_requests"].count_documents({"user_id": target_id}),
            "bal_count": await db["leave_balances"].count_documents({"user_id": target_id}),
            "lwp_count": await db["lwp_records"].count_documents({"user_id": target_id}),
            "sal_count": await db["salary_structures"].count_documents({"employee_id": target_id}),
            "ps_count": await db["payslips"].count_documents({"employee_id": target_id}),
            "notif_count": await db["notifications"].count_documents({"user_id": target_id}),
            "activity_log": await db["activity_log"].find_one({"entity_id": target_id, "action": "employee_deleted"}, {"_id": 0}),
            "audit_log": await db["audit_logs"].find_one({"target_id": target_id, "action": "employee_deleted"}, {"_id": 0}),
        }

    loop.run_until_complete(seed())
    try:
        # 1) Regular employee cannot delete another employee
        r_emp = client.delete(f"/api/employees/{target_id}", headers=_auth_headers(sub_doc))
        assert r_emp.status_code == 403, f"Expected 403 for employee, got {r_emp.status_code}: {r_emp.text}"

        # 2) Admin cannot delete self
        r_self = client.delete(f"/api/employees/{admin_id}", headers=_auth_headers(admin_doc))
        assert r_self.status_code == 400, f"Expected 400 for self-delete, got {r_self.status_code}: {r_self.text}"

        # 3) Admin cannot delete primary Admin account
        r_other_adm = client.delete(f"/api/employees/{other_admin_id}", headers=_auth_headers(admin_doc))
        assert r_other_adm.status_code == 403, f"Expected 403 for admin target, got {r_other_adm.status_code}: {r_other_adm.text}"

        # 4) Admin deletes synthetic non-admin employee cleanly
        r_del = client.delete(f"/api/employees/{target_id}", headers=_auth_headers(admin_doc))
        assert r_del.status_code == 200, f"Expected 200 for delete, got {r_del.status_code}: {r_del.text}"
        body = r_del.json()
        assert body["deleted_employee_id"] == target_id
        assert body["cleared_reports_to_count"] == 1

        state = loop.run_until_complete(inspect_after_delete())
        assert state["target_user"] is None
        assert state["sub_user"]["reports_to"] is None
        assert state["sub_user"]["reporting_manager_id"] is None
        assert state["att_count"] == 0
        assert state["leave_count"] == 0
        assert state["bal_count"] == 0
        assert state["lwp_count"] == 0
        assert state["sal_count"] == 0
        assert state["ps_count"] == 0
        assert state["notif_count"] == 0
        assert state["activity_log"] is not None
        assert state["audit_log"] is not None
        assert state["audit_log"]["details"]["deleted_employee_email"] == target_doc["email"]
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
