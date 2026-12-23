"""Verify PATCH /api/employees/{id} edits all employee fields (role, level_grade, dept, etc.) while locking email."""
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

    def patch(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("PATCH", path, **kwargs))


def _auth_headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_employee_full_edit_updates_role_level_and_locks_email():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-emp-edit-{uuid.uuid4().hex[:8]}"

    admin_id = f"{prefix}-adm"
    emp_id = f"{prefix}-emp"
    mgr_id = f"{prefix}-mgr"
    dept_a = f"{prefix}_a"
    dept_b = f"{prefix}_b"
    role_a = f"{prefix}_role_a"
    role_b = f"{prefix}_role_b"
    orig_email = f"{emp_id}@leamss.test"
    now = datetime.now(timezone.utc)

    users = [
        {
            "id": admin_id,
            "name": "Edit Admin",
            "email": f"{admin_id}@leamss.test",
            "role": "admin",
            "rbac_role": "admin_owner",
            "permissions": ["*"],
            "status": "active",
            "user_type": "internal",
            "created_at": now,
        },
        {
            "id": mgr_id,
            "name": "Target Manager",
            "email": f"{mgr_id}@leamss.test",
            "role": role_b,
            "rbac_role": role_b,
            "department": dept_b,
            "status": "active",
            "employment_status": "active",
            "user_type": "internal",
            "created_at": now,
        },
        {
            "id": emp_id,
            "name": "Old Name",
            "email": orig_email,
            "mobile": "9000000000",
            "role": role_a,
            "rbac_role": role_a,
            "department": dept_a,
            "designation": "Role A",
            "level_grade": "L1",
            "permissions": ["employee.view.own"],
            "ui_modules": ["my_profile"],
            "status": "active",
            "employment_status": "active",
            "user_type": "internal",
            "created_at": now,
        },
    ]

    async def seed():
        await db["departments"].insert_many([
            {"key": dept_a, "name": "Dept A", "is_active": True},
            {"key": dept_b, "name": "Dept B", "is_active": True},
        ])
        await db["roles"].insert_many([
            {"key": role_a, "name": "Role A", "department": dept_a, "hierarchy_level": 1, "growth_pool_level": "L1", "permissions": ["employee.view.own"], "ui_modules": ["my_profile"], "is_active": True},
            {"key": role_b, "name": "Role B", "department": dept_b, "hierarchy_level": 2, "growth_pool_level": "L2", "permissions": ["employee.view.own", "lead.view.all"], "ui_modules": ["my_profile", "leads"], "is_active": True},
        ])
        await users_col.insert_many(users)

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_id, emp_id, mgr_id]}})
        await db["roles"].delete_many({"key": {"$in": [role_a, role_b]}})
        await db["departments"].delete_many({"key": {"$in": [dept_a, dept_b]}})
        await db["user_role_history"].delete_many({"user_id": emp_id})
        await db["activity_log"].delete_many({"entity_id": emp_id})
        await db["notifications"].delete_many({"employee_id": emp_id})

    loop.run_until_complete(seed())
    try:
        headers = _auth_headers(users[0])
        r = client.patch(
            f"/api/employees/{emp_id}",
            headers=headers,
            json={
                "email": "attacker@evil.test",
                "name": "Updated Employee",
                "mobile": "9876543210",
                "department": dept_b,
                "rbac_role": role_b,
                "level_grade": "L3",
                "designation": "Senior Lead B",
                "reports_to": mgr_id,
                "date_of_joining": "2026-06-15",
                "employment_type": "contract",
                "work_mode": "hybrid",
                "work_location": "Mumbai HQ",
                "gender": "female",
                "date_of_birth": "1996-03-10",
                "pan_number": "ABCDE1234F",
                "uan_number": "100123456789",
                "address": "Thane West",
            },
        )
        assert r.status_code == 200, r.text

        updated = loop.run_until_complete(users_col.find_one({"id": emp_id}, {"_id": 0}))
        assert updated["email"] == orig_email  # Email remains locked
        assert updated["name"] == "Updated Employee"
        assert updated["department"] == dept_b
        assert updated["rbac_role"] == role_b
        assert updated["level_grade"] == "L3"
        assert updated["level_grade_manual_override"] is True
        assert updated["designation"] == "Senior Lead B"
        assert updated["reports_to"] == mgr_id
        assert updated["employment_type"] == "contract"
        assert updated["work_mode"] == "hybrid"
        assert updated["gender"] == "female"
        assert updated["pan_number"] == "ABCDE1234F"
        assert set(updated["permissions"]) == {"employee.view.own", "lead.view.all"}
        assert "leads" in updated["ui_modules"]

        hist = loop.run_until_complete(db["user_role_history"].find_one({"user_id": emp_id}, {"_id": 0}))
        assert hist is not None and hist["changed_from"] == role_a and hist["changed_to"] == role_b
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
