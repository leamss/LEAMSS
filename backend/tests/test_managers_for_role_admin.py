"""Verify Admin users appear in /api/employees/managers-for-role across all departments/roles."""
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

    def get(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("GET", path, **kwargs))

    def patch(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("PATCH", path, **kwargs))


def _auth_headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_admin_visible_for_all_roles_and_departments():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-mgr-{uuid.uuid4().hex[:8]}"

    admin_internal_id = f"{prefix}-adm-int"
    admin_system_id = f"{prefix}-adm-sys"
    inactive_admin_id = f"{prefix}-adm-inact"
    mkt_head_role = f"{prefix}_mkt_head"
    top_level_role = f"{prefix}_top_role"
    emp_id = f"{prefix}-emp"
    now = datetime.now(timezone.utc)

    admin_internal = {
        "id": admin_internal_id,
        "employee_id": f"{prefix.upper()}-A1",
        "name": "Active Internal Admin",
        "email": f"{admin_internal_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin",
        "permissions": ["*"],
        "department": "admin",
        "user_type": "internal",
        "status": "active",
        "employment_status": "active",
        "created_at": now,
    }
    admin_system = {
        "id": admin_system_id,
        "employee_id": f"{prefix.upper()}-A2",
        "name": "Active System Admin",
        "email": f"{admin_system_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin",
        "permissions": ["*"],
        "department": "admin",
        "user_type": "system",
        "status": "active",
        "employment_status": "active",
        "created_at": now,
    }
    inactive_admin = {
        "id": inactive_admin_id,
        "employee_id": f"{prefix.upper()}-A3",
        "name": "Inactive Admin",
        "email": f"{inactive_admin_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin",
        "permissions": ["*"],
        "department": "admin",
        "user_type": "internal",
        "status": "inactive",
        "employment_status": "inactive",
        "created_at": now,
    }
    emp_doc = {
        "id": emp_id,
        "employee_id": f"{prefix.upper()}-E1",
        "name": "Marketing Staff",
        "email": f"{emp_id}@leamss.test",
        "role": "sales_executive",
        "rbac_role": "sales_executive",
        "department": "marketing",
        "reports_to": admin_internal_id,
        "reporting_manager_id": admin_internal_id,
        "user_type": "internal",
        "status": "active",
        "employment_status": "active",
        "created_at": now,
    }
    role_mkt_head_doc = {
        "key": mkt_head_role,
        "name": "Test Marketing Head",
        "department": "marketing",
        "reports_to_roles": ["admin_owner"],
        "permissions": ["employee.view.own"],
        "ui_modules": [],
    }
    role_top_doc = {
        "key": top_level_role,
        "name": "Test Top Role",
        "department": "operations",
        "reports_to_roles": [],
        "permissions": ["employee.view.own"],
        "ui_modules": [],
    }

    async def seed():
        await users_col.insert_many([admin_internal, admin_system, inactive_admin, emp_doc])
        await db["roles"].insert_many([role_mkt_head_doc, role_top_doc])

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_internal_id, admin_system_id, inactive_admin_id, emp_id]}})
        await db["roles"].delete_many({"key": {"$in": [mkt_head_role, top_level_role]}})
        await db["user_role_history"].delete_many({"user_id": emp_id})

    loop.run_until_complete(seed())
    try:
        headers = _auth_headers(admin_internal)

        # 1) Role whose reports_to_roles says ['admin_owner'] still returns active 'admin' users
        r1 = client.get(f"/api/employees/managers-for-role/{mkt_head_role}", headers=headers)
        assert r1.status_code == 200, r1.text
        ids1 = {m["id"] for m in r1.json()}
        assert admin_internal_id in ids1
        assert admin_system_id in ids1
        assert inactive_admin_id not in ids1

        # 2) Top-level role with empty reports_to_roles=[] also includes active Admin users
        r2 = client.get(f"/api/employees/managers-for-role/{top_level_role}", headers=headers)
        assert r2.status_code == 200, r2.text
        ids2 = {m["id"] for m in r2.json()}
        assert admin_internal_id in ids2
        assert admin_system_id in ids2

        # 3) Changing role preserves an Admin reporting manager
        r3 = client.patch(
            f"/api/employees/{emp_id}/role",
            headers=headers,
            json={"new_role": mkt_head_role, "reason": "Promoted to lead marketing operations cleanly"},
        )
        assert r3.status_code == 200, r3.text
        updated_emp = loop.run_until_complete(users_col.find_one({"id": emp_id}, {"_id": 0, "reports_to": 1}))
        assert updated_emp["reports_to"] == admin_internal_id
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
