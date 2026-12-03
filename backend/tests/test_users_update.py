"""Verify PUT /api/users/{user_id} and PUT /api/users/{user_id}/reset-password validation & duplicate email guard."""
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
from core.database import users_col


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

    def put(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("PUT", path, **kwargs))

    def delete(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("DELETE", path, **kwargs))


def _auth_headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_update_user_email_conflict_and_success():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-usr-{uuid.uuid4().hex[:8]}"

    admin_id = f"{prefix}-admin"
    conflict_id = f"{prefix}-conflict"
    emp_id = f"{prefix}-emp"
    now = datetime.now(timezone.utc)

    admin_doc = {
        "id": admin_id,
        "name": "Admin User",
        "email": f"{admin_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin_owner",
        "permissions": ["*"],
        "status": "active",
        "created_at": now,
    }
    conflict_doc = {
        "id": conflict_id,
        "name": "Existing Conflict User",
        "email": f"{conflict_id}@leamss.test",
        "role": "partner",
        "status": "inactive",
        "created_at": now,
    }
    emp_doc = {
        "id": emp_id,
        "name": "Regular User",
        "email": f"{emp_id}@leamss.test",
        "role": "client",
        "status": "active",
        "created_at": now,
    }

    async def seed():
        await users_col.insert_many([admin_doc, conflict_doc, emp_doc])

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_id, conflict_id, emp_id]}})
        await users_col.delete_many({"email": f"{prefix}-legacy@leamss.test"})

    loop.run_until_complete(seed())
    try:
        # 1) Non-admin blocked
        r_forbid = client.put(
            f"/api/users/{admin_id}",
            headers=_auth_headers(emp_doc),
            json={"name": "Nope"},
        )
        assert r_forbid.status_code == 403

        # 2) Duplicate email gives clean 400 telling which account holds it (not 500!)
        r_dup = client.put(
            f"/api/users/{admin_id}",
            headers=_auth_headers(admin_doc),
            json={"name": "Rohit Alluri", "email": f"{conflict_id}@leamss.test".upper()},
        )
        assert r_dup.status_code == 400, f"Expected 400, got {r_dup.status_code}: {r_dup.text}"
        assert "Existing Conflict User" in r_dup.json()["detail"]

        # 3) Clean email + profile + password update succeeds
        new_email = f"{prefix}-rohit@leamss.test"
        r_ok = client.put(
            f"/api/users/{admin_id}",
            headers=_auth_headers(admin_doc),
            json={"name": "Rohit Alluri", "mobile": "7718882427", "email": new_email, "role": "admin", "status": "active"},
        )
        assert r_ok.status_code == 200, r_ok.text

        r_pwd = client.put(
            f"/api/users/{admin_id}/reset-password",
            headers=_auth_headers(admin_doc),
            json={"new_password": "NewPass@123"},
        )
        assert r_pwd.status_code == 200, r_pwd.text

        updated = loop.run_until_complete(users_col.find_one({"id": admin_id}, {"_id": 0, "email": 1, "name": 1}))
        assert updated["email"] == new_email
        assert updated["name"] == "Rohit Alluri"

        # 4) Delete conflicting client/partner user permanently -> frees their email for Admin reuse
        r_del_self = client.delete(f"/api/users/{admin_id}", headers=_auth_headers(admin_doc))
        assert r_del_self.status_code == 400

        freed_email = f"{conflict_id}@leamss.test"
        r_del_conflict = client.delete(f"/api/users/{conflict_id}", headers=_auth_headers(admin_doc))
        assert r_del_conflict.status_code == 200, r_del_conflict.text

        r_reuse = client.put(
            f"/api/users/{admin_id}",
            headers=_auth_headers(admin_doc),
            json={"email": freed_email},
        )
        assert r_reuse.status_code == 200, r_reuse.text
        updated2 = loop.run_until_complete(users_col.find_one({"id": admin_id}, {"_id": 0, "email": 1}))
        assert updated2["email"] == freed_email

        # 5) Legacy user without 'id' field gets ObjectId fallback from GET /api/users and deletes cleanly
        legacy_email = f"{prefix}-legacy@leamss.test"
        loop.run_until_complete(users_col.insert_one({
            "name": "Legacy Client",
            "email": legacy_email,
            "role": "client",
            "status": "active",
            "created_at": now,
        }))
        r_list = client.get("/api/users", headers=_auth_headers(admin_doc))
        assert r_list.status_code == 200
        legacy_row = next((u for u in r_list.json() if u.get("email") == legacy_email), None)
        assert legacy_row is not None and legacy_row.get("id")
        r_del_legacy = client.delete(f"/api/users/{legacy_row['id']}", headers=_auth_headers(admin_doc))
        assert r_del_legacy.status_code == 200, r_del_legacy.text
        assert loop.run_until_complete(users_col.find_one({"email": legacy_email})) is None

        # 6) Promoting a partner/client user to Admin via PUT /api/users/{id} syncs rbac_role, user_type, permissions
        loop.run_until_complete(users_col.update_one({"id": emp_id}, {"$set": {"user_type": "partner", "rbac_role": "partner"}}))
        r_promote = client.put(
            f"/api/users/{emp_id}",
            headers=_auth_headers(admin_doc),
            json={"role": "admin"},
        )
        assert r_promote.status_code == 200, r_promote.text
        promoted = loop.run_until_complete(users_col.find_one({"id": emp_id}, {"_id": 0, "role": 1, "rbac_role": 1, "user_type": 1, "permissions": 1}))
        assert promoted["role"] == "admin"
        assert promoted["rbac_role"] == "admin"
        assert promoted["user_type"] == "internal"
        assert "*" in promoted.get("permissions", [])
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
