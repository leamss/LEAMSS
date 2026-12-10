"""Tests for Department Create, Read, Update, Delete (CRUD) endpoints."""
import asyncio
import os
import sys
import uuid

import httpx

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from server import app
from core.auth import build_token_payload, create_access_token
from core.database import db

users_col = db["users"]
departments_col = db["departments"]
roles_col = db["roles"]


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


def _headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_departments_full_crud():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    uid_adm = f"test_dept_adm_{uuid.uuid4().hex[:8]}"
    dept_key = f"cust_succ_{uuid.uuid4().hex[:6]}"
    dept_name = f"Customer Success {uuid.uuid4().hex[:4]}"

    adm_doc = {
        "id": uid_adm,
        "name": "Dept Admin",
        "email": f"{uid_adm}@leamss.test",
        "employee_id": f"DADM-{uuid.uuid4().hex[:4].upper()}",
        "department": "admin",
        "role": "admin",
        "rbac_role": "admin_owner",
        "user_type": "internal",
        "status": "active",
        "employment_status": "active",
        "permissions": ["*"],
    }

    async def seed():
        await users_col.insert_one(dict(adm_doc))

    async def cleanup():
        await users_col.delete_many({"id": uid_adm})
        await roles_col.delete_many({"department": dept_key})
        await departments_col.delete_many({"key": dept_key})

    loop.run_until_complete(seed())
    try:
        # 1. Create department
        res_create = client.post(
            "/api/departments",
            headers=_headers(adm_doc),
            json={
                "name": dept_name,
                "key": dept_key,
                "description": "Post-visa onboarding and support",
                "head_user_id": uid_adm,
                "color": "#2563eb",
                "icon": "Users",
            },
        )
        assert res_create.status_code == 200, res_create.text
        created = res_create.json()["department"]
        assert created["key"] == dept_key
        assert created["head_user_id"] == uid_adm

        # Duplicate key blocked (409)
        res_dup = client.post(
            "/api/departments",
            headers=_headers(adm_doc),
            json={"name": f"{dept_name} Dup", "key": dept_key},
        )
        assert res_dup.status_code == 409

        # 2. Read department in list & detail
        res_get = client.get(f"/api/departments/{dept_key}", headers=_headers(adm_doc))
        assert res_get.status_code == 200
        assert res_get.json()["name"] == dept_name
        assert res_get.json()["head"]["id"] == uid_adm

        # 3. Update department (including unassigning head_user_id to None)
        res_patch = client.patch(
            f"/api/departments/{dept_key}",
            headers=_headers(adm_doc),
            json={
                "name": f"{dept_name} Updated",
                "description": "Updated scope",
                "head_user_id": None,
                "color": "#7c3aed",
            },
        )
        assert res_patch.status_code == 200, res_patch.text
        res_after_patch = client.get(f"/api/departments/{dept_key}", headers=_headers(adm_doc))
        assert res_after_patch.json()["name"] == f"{dept_name} Updated"
        assert res_after_patch.json()["head_user_id"] is None

        # 4. Protected admin department cannot be deleted
        res_adm_del = client.delete("/api/departments/admin", headers=_headers(adm_doc))
        assert res_adm_del.status_code == 400

        # 5. Delete empty custom department
        res_del = client.delete(f"/api/departments/{dept_key}", headers=_headers(adm_doc))
        assert res_del.status_code == 200, res_del.text
        res_missing = client.get(f"/api/departments/{dept_key}", headers=_headers(adm_doc))
        assert res_missing.status_code == 404
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
