"""Verify Lead Assessment Report enrichment (_enrich_lead_report) & /api/leads/sync-website in live leads router."""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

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


def _auth_headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_lead_assessment_report_enrichment_and_sync_endpoint():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-rep-{uuid.uuid4().hex[:8]}"

    admin_id = f"{prefix}-admin"
    emp_id = f"{prefix}-emp"
    lead_id = f"{prefix}-lead"
    now = datetime.now(timezone.utc)

    admin_doc = {
        "id": admin_id,
        "name": "Report Admin",
        "email": f"{admin_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin",
        "permissions": ["*"],
        "status": "active",
        "created_at": now,
    }
    emp_doc = {
        "id": emp_id,
        "name": "Sales Rep",
        "email": f"{emp_id}@leamss.test",
        "role": "sales_executive",
        "rbac_role": "sales_executive",
        "status": "active",
        "created_at": now,
    }
    lead_doc = {
        "id": lead_id,
        "lead_number": "LD999999",
        "name": "Calculator Lead",
        "email": f"{prefix}@gmail.com",
        "phone": "9999999999",
        "service_interested": "Australia Points Assessment Report (points_report)",
        "country_of_interest": "AU",
        "source": "Eligibility Calculator",
        "message": "Score: 75 Points for Australia.",
        "score_data": {
            "total": 75,
            "passMark": 65,
            "maxScore": 100,
            "unit": "Points",
            "breakdown": [{"id": "age", "label": "Age", "valLabel": "25-32", "pts": 30}],
        },
        "stage": "new",
        "created_at": now,
        "updated_at": now,
    }

    async def seed():
        await users_col.insert_many([admin_doc, emp_doc])
        await db["leads"].insert_one(lead_doc)

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_id, emp_id]}})
        await db["leads"].delete_many({"id": lead_id})

    loop.run_until_complete(seed())
    try:
        r_leads = client.get("/api/leads/", headers=_auth_headers(admin_doc))
        assert r_leads.status_code == 200, r_leads.text
        matches = [l for l in r_leads.json() if l.get("id") == lead_id]
        assert len(matches) == 1
        rep = matches[0].get("assessment_report")
        assert rep is not None
        assert rep["country"] == "AU"
        assert rep["country_name"] == "Australia"
        assert rep["score"] == 75
        assert rep["qualifies"] is True
        assert len(rep["breakdown"]) == 1
        assert len(rep["pathways"]) == 3

        # Regular sales_executive cannot trigger /sync-website
        r_forbid = client.post("/api/leads/sync-website", headers=_auth_headers(emp_doc))
        assert r_forbid.status_code == 403

        # Admin triggers /sync-website cleanly
        with patch(
            "routers.leads.sync_from_production_atlas_api",
            new=AsyncMock(return_value={"status": "success", "synced": 2}),
        ):
            r_sync = client.post("/api/leads/sync-website", headers=_auth_headers(admin_doc))
            assert r_sync.status_code == 200, r_sync.text
            assert r_sync.json()["synced"] == 2
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
