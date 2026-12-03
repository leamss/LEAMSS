"""Verify full RBAC Roles CRUD: create, read detail + permissions, update, employee sync, and delete."""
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

    def delete(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("DELETE", path, **kwargs))


def _auth_headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_rbac_roles_full_crud():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test_role_crud_{uuid.uuid4().hex[:8]}"
    dept_key = f"{prefix}_dept"
    admin_id = f"{prefix}-adm"
    staff_id = f"{prefix}-staff"
    role_key = f"{prefix}_qa_lead"
    now = datetime.now(timezone.utc)

    admin_doc = {
        "id": admin_id,
        "name": "CRUD Admin",
        "email": f"{admin_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin_owner",
        "permissions": ["*"],
        "status": "active",
        "user_type": "internal",
        "created_at": now,
    }
    staff_doc = {
        "id": staff_id,
        "name": "Assigned QA",
        "email": f"{staff_id}@leamss.test",
        "role": role_key,
        "rbac_role": role_key,
        "department": dept_key,
        "level_grade": "L2",
        "permissions": ["employee.view.own"],
        "custom_permissions_granted": ["leave.create.own"],
        "custom_permissions_revoked": [],
        "status": "active",
        "employment_status": "active",
        "user_type": "internal",
        "created_at": now,
    }

    async def seed():
        await db["departments"].insert_one({"key": dept_key, "name": "QA Dept", "is_active": True})
        await users_col.insert_many([admin_doc, staff_doc])

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_id, staff_id]}})
        await db["roles"].delete_many({"department": dept_key})
        await db["departments"].delete_one({"key": dept_key})

    loop.run_until_complete(seed())
    try:
        headers = _auth_headers(admin_doc)

        # 1) Create role with hierarchy_level=3 (auto-maps growth_pool_level=L3 when omitted)
        r_create = client.post(
            "/api/roles",
            headers=headers,
            json={
                "name": "QA Automation Lead",
                "key": role_key,
                "department": dept_key,
                "hierarchy_level": 3,
                "description": "Owns QA test suite",
            },
        )
        assert r_create.status_code == 200, r_create.text
        created = r_create.json()["role"]
        assert created["key"] == role_key
        assert created["hierarchy_level"] == 3
        assert created["growth_pool_level"] == "L3"
        assert created["is_system"] is False

        # 2) Read role detail & permissions catalog
        r_detail = client.get(f"/api/roles/{role_key}", headers=headers)
        assert r_detail.status_code == 200, r_detail.text
        detail = r_detail.json()
        assert detail["user_count"] == 1

        r_perms = client.get("/api/permissions?grouped=true", headers=headers)
        assert r_perms.status_code == 200, r_perms.text
        assert "grouped" in r_perms.json()

        # 3) Update name, growth_pool_level, reports_to_roles, and permissions -> syncs to employee
        r_patch = client.patch(
            f"/api/roles/{role_key}",
            headers=headers,
            json={
                "name": "Principal QA Lead",
                "description": "Updated QA lead scope",
                "hierarchy_level": 3,
                "growth_pool_level": "L3",
                "reports_to_roles": ["it_admin", "admin_owner"],
                "permissions": ["employee.view.own", "ticket.view.all"],
            },
        )
        assert r_patch.status_code == 200, r_patch.text
        updated_role = r_patch.json()["role"]
        assert updated_role["name"] == "Principal QA Lead"
        assert updated_role["reports_to_roles"] == ["it_admin", "admin_owner"]
        assert set(updated_role["permissions"]) == {"employee.view.own", "ticket.view.all"}

        synced_staff = loop.run_until_complete(
            users_col.find_one({"id": staff_id}, {"_id": 0, "level_grade": 1, "permissions": 1})
        )
        assert synced_staff["level_grade"] == "L3"
        assert {"employee.view.own", "ticket.view.all", "leave.create.own"}.issubset(set(synced_staff["permissions"]))

        # 4) Delete blocked while active employee is assigned
        r_del_blocked = client.delete(f"/api/roles/{role_key}", headers=headers)
        assert r_del_blocked.status_code == 400

        # 5) Delete succeeds once no employees reference role, and can be re-created cleanly
        loop.run_until_complete(users_col.delete_one({"id": staff_id}))
        r_del_ok = client.delete(f"/api/roles/{role_key}", headers=headers)
        assert r_del_ok.status_code == 200, r_del_ok.text
        assert loop.run_until_complete(db["roles"].find_one({"key": role_key})) is None

        r_recreate = client.post(
            "/api/roles",
            headers=headers,
            json={"name": "QA Automation Lead", "key": role_key, "department": dept_key, "hierarchy_level": 2},
        )
        assert r_recreate.status_code == 200, r_recreate.text
        assert r_recreate.json()["role"]["growth_pool_level"] == "L2"
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
