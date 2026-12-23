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

    def post(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("POST", path, **kwargs))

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


def test_same_dept_higher_level_and_custom_role_managers():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-it-{uuid.uuid4().hex[:8]}"
    dept_key = f"{prefix}_it"
    other_dept = f"{prefix}_mkt"

    admin_id = f"{prefix}-adm"
    it_admin_id = f"{prefix}-it-admin"
    it_exec_id = f"{prefix}-it-exec"
    it_promoted_id = f"{prefix}-it-prom"
    other_head_id = f"{prefix}-mkt-head"

    it_admin_role = f"{prefix}_it_admin"
    it_sec_role = f"{prefix}_sec_analyst"
    it_exec_role = f"{prefix}_it_exec"
    other_head_role = f"{prefix}_mkt_head"
    created_role_key = f"{prefix}_custom_jr"
    now = datetime.now(timezone.utc)

    users = [
        {
            "id": admin_id,
            "employee_id": f"{prefix.upper()}-A",
            "name": "Global Admin",
            "email": f"{admin_id}@leamss.test",
            "role": "admin",
            "rbac_role": "admin",
            "permissions": ["*"],
            "department": "admin",
            "user_type": "internal",
            "status": "active",
            "employment_status": "active",
            "created_at": now,
        },
        {
            "id": it_admin_id,
            "employee_id": f"{prefix.upper()}-IT3",
            "name": "Pranali IT Admin",
            "email": f"{it_admin_id}@leamss.test",
            "role": it_admin_role,
            "rbac_role": it_admin_role,
            "department": dept_key,
            "designation": "IT Admin",
            "level_grade": "L1",  # Simulate stale L1 grade on higher-hierarchy it_admin role
            "user_type": "internal",
            "status": "active",
            "employment_status": "active",
            "created_at": now,
        },
        {
            "id": it_exec_id,
            "employee_id": f"{prefix.upper()}-IT1",
            "name": "IT Support Exec",
            "email": f"{it_exec_id}@leamss.test",
            "role": it_exec_role,
            "rbac_role": it_exec_role,
            "department": dept_key,
            "designation": "IT Executive",
            "level_grade": "L1",
            "reports_to": it_admin_id,
            "reporting_manager_id": it_admin_id,
            "user_type": "internal",
            "status": "active",
            "employment_status": "active",
            "created_at": now,
        },
        {
            "id": it_promoted_id,
            "employee_id": f"{prefix.upper()}-ITP",
            "name": "Promoted IT Lead",
            "email": f"{it_promoted_id}@leamss.test",
            "role": it_exec_role,
            "rbac_role": it_exec_role,
            "department": dept_key,
            "designation": "IT Lead",
            "level_grade": "L3",
            "user_type": "internal",
            "status": "active",
            "employment_status": "active",
            "created_at": now,
        },
        {
            "id": other_head_id,
            "employee_id": f"{prefix.upper()}-MK4",
            "name": "Other Dept Head",
            "email": f"{other_head_id}@leamss.test",
            "role": other_head_role,
            "rbac_role": other_head_role,
            "department": other_dept,
            "designation": "Marketing Head",
            "level_grade": "L3",
            "user_type": "internal",
            "status": "active",
            "employment_status": "active",
            "created_at": now,
        },
    ]
    roles = [
        {"key": it_admin_role, "name": "IT Admin", "department": dept_key, "hierarchy_level": 3, "reports_to_roles": ["admin_owner"], "permissions": ["employee.view.own"], "ui_modules": [], "is_active": True},
        {"key": it_sec_role, "name": "Security Analyst", "department": dept_key, "hierarchy_level": 2, "reports_to_roles": ["admin_owner", "admin"], "permissions": ["employee.view.own"], "ui_modules": [], "is_active": True},
        {"key": it_exec_role, "name": "IT Executive", "department": dept_key, "hierarchy_level": 1, "growth_pool_level": "L1", "reports_to_roles": ["admin_owner"], "permissions": ["employee.view.own"], "ui_modules": [], "is_active": True},
        {"key": other_head_role, "name": "Marketing Head", "department": other_dept, "hierarchy_level": 4, "growth_pool_level": "L3", "reports_to_roles": ["admin_owner"], "permissions": ["employee.view.own"], "ui_modules": [], "is_active": True},
    ]

    async def seed():
        await db["departments"].insert_one({"key": dept_key, "name": "Test IT", "is_active": True})
        await users_col.insert_many(users)
        await db["roles"].insert_many(roles)

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_id, it_admin_id, it_exec_id, it_promoted_id, other_head_id]}})
        await db["roles"].delete_many({"department": dept_key})
        await db["roles"].delete_one({"key": other_head_role})
        await db["departments"].delete_one({"key": dept_key})
        await db["user_role_history"].delete_many({"user_id": it_exec_id})

    loop.run_until_complete(seed())
    try:
        headers = _auth_headers(users[0])

        # 1) Lower role whose reports_to_roles omitted it_admin still shows it_admin & higher-level same-dept users
        r1 = client.get(f"/api/employees/managers-for-role/{it_sec_role}", headers=headers)
        assert r1.status_code == 200, r1.text
        ids1 = {m["id"] for m in r1.json()}
        assert it_admin_id in ids1
        assert it_promoted_id in ids1
        assert admin_id in ids1
        assert it_exec_id not in ids1
        assert other_head_id not in ids1

        # 2) Creating a custom L1 role in the dept auto-populates reports_to_roles with higher-level dept roles
        r2 = client.post(
            "/api/roles",
            headers=headers,
            json={"name": "Custom Junior Dev", "key": created_role_key, "department": dept_key, "growth_pool_level": "L1"},
        )
        assert r2.status_code == 200, r2.text
        created_role = r2.json()["role"]
        created_actual_key = created_role["key"]
        assert it_admin_role in created_role.get("reports_to_roles", [])

        r3 = client.get(f"/api/employees/managers-for-role/{created_actual_key}", headers=headers)
        assert r3.status_code == 200, r3.text
        ids3 = {m["id"] for m in r3.json()}
        assert it_admin_id in ids3
        assert it_exec_id not in ids3

        # 3) Level override query param lets a lower-grade employee under the same role key report to it_admin
        r4 = client.get(f"/api/employees/managers-for-role/{it_admin_role}?level_grade=L1", headers=headers)
        assert r4.status_code == 200, r4.text
        assert it_admin_id in {m["id"] for m in r4.json()}

        r5 = client.get(f"/api/employees/managers-for-role/{it_admin_role}?level_grade=L3", headers=headers)
        assert r5.status_code == 200, r5.text
        assert it_admin_id not in {m["id"] for m in r5.json()}

        # 4) Role change within same department preserves higher-level same-dept manager
        r6 = client.patch(
            f"/api/employees/{it_exec_id}/role",
            headers=headers,
            json={"new_role": it_sec_role, "reason": "Promotion to security analyst"},
        )
        assert r6.status_code == 200, r6.text
        updated_emp = loop.run_until_complete(users_col.find_one({"id": it_exec_id}, {"_id": 0, "reports_to": 1}))
        assert updated_emp["reports_to"] == it_admin_id
    finally:
        loop.run_until_complete(cleanup())
        loop.close()


def test_promoted_admin_with_legacy_user_type_visible_while_partner_excluded():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-prom-{uuid.uuid4().hex[:8]}"

    admin_id = f"{prefix}-adm"
    promoted_partner_admin_id = f"{prefix}-prom-adm"
    regular_partner_id = f"{prefix}-reg-ptr"
    role_key = f"{prefix}_sales_exec"
    now = datetime.now(timezone.utc)

    docs = [
        {
            "id": admin_id,
            "name": "Primary Admin",
            "email": f"{admin_id}@leamss.test",
            "role": "admin",
            "rbac_role": "admin",
            "permissions": ["*"],
            "status": "active",
            "user_type": "internal",
            "created_at": now,
        },
        {
            "id": promoted_partner_admin_id,
            "name": "Promoted Partner Admin",
            "email": f"{promoted_partner_admin_id}@leamss.test",
            "role": "admin",
            "rbac_role": "partner",
            "user_type": "partner",
            "status": "active",
            "created_at": now,
        },
        {
            "id": regular_partner_id,
            "name": "Regular Partner",
            "email": f"{regular_partner_id}@leamss.test",
            "role": "partner",
            "rbac_role": "partner",
            "user_type": "partner",
            "status": "active",
            "created_at": now,
        },
    ]

    async def seed():
        await users_col.insert_many(docs)
        await db["roles"].insert_one({
            "key": role_key,
            "name": "Sales Executive",
            "department": "sales",
            "hierarchy_level": 1,
            "reports_to_roles": [],
            "permissions": ["employee.view.own"],
            "ui_modules": [],
            "is_active": True,
        })

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_id, promoted_partner_admin_id, regular_partner_id]}})
        await db["roles"].delete_one({"key": role_key})

    loop.run_until_complete(seed())
    try:
        headers = _auth_headers(docs[0])
        r = client.get(f"/api/employees/managers-for-role/{role_key}", headers=headers)
        assert r.status_code == 200, r.text
        ids = {m["id"] for m in r.json()}
        assert admin_id in ids
        assert promoted_partner_admin_id in ids
        assert regular_partner_id not in ids
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
