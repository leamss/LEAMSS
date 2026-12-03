"""Verify effective-dated PF/ESI statutory toggle supersedes conflicting dates and updates dashboard/structures."""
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
from core.database import db, users_col, salary_structures_col, payslips_col, statutory_configs_col
from core.payroll_engine import DEFAULT_STATUTORY_CONFIG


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


def test_statutory_pf_disable_effective_from_date_and_dashboard_refresh():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    prefix = f"test-stat-{uuid.uuid4().hex[:8]}"
    admin_id = f"{prefix}-adm"
    emp_id = f"{prefix}-emp"
    dept_key = f"{prefix}_dept"
    desig = f"{prefix} Developer"
    now = datetime.now(timezone.utc)

    admin_doc = {
        "id": admin_id,
        "name": "Payroll Admin",
        "email": f"{admin_id}@leamss.test",
        "role": "admin",
        "rbac_role": "admin_owner",
        "permissions": ["*"],
        "status": "active",
        "user_type": "internal",
        "created_at": now,
    }
    emp_doc = {
        "id": emp_id,
        "name": "Dev Staff",
        "email": f"{emp_id}@leamss.test",
        "role": "it_support",
        "rbac_role": "it_support",
        "department": dept_key,
        "designation": desig,
        "status": "active",
        "employment_status": "active",
        "user_type": "internal",
        "created_at": now,
    }

    orig_configs = []

    async def setup_data():
        nonlocal orig_configs
        orig_configs = await statutory_configs_col.find({}, {"_id": 0}).to_list(200)
        await statutory_configs_col.delete_many({})
        await statutory_configs_col.insert_many([
            {
                **DEFAULT_STATUTORY_CONFIG,
                "id": f"{prefix}-v1",
                "version": 1,
                "effective_from": "2025-04-01",
                "status": "active",
                "pf": {**DEFAULT_STATUTORY_CONFIG["pf"], "enabled": True},
                "esi": {**DEFAULT_STATUTORY_CONFIG["esi"], "enabled": True},
            },
            {
                **DEFAULT_STATUTORY_CONFIG,
                "id": f"{prefix}-v2",
                "version": 2,
                "effective_from": "2026-12-03",
                "status": "active",
                "pf": {**DEFAULT_STATUTORY_CONFIG["pf"], "enabled": True},
                "esi": {**DEFAULT_STATUTORY_CONFIG["esi"], "enabled": True},
            },
        ])
        await users_col.insert_many([admin_doc, emp_doc])

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [admin_id, emp_id]}})
        await salary_structures_col.delete_many({"employee_id": emp_id})
        await payslips_col.delete_many({"employee_id": emp_id})
        await db["payroll_audit_log"].delete_many({"actor_id": admin_id})
        await statutory_configs_col.delete_many({})
        if orig_configs:
            await statutory_configs_col.insert_many(orig_configs)

    loop.run_until_complete(setup_data())
    try:
        headers = _auth_headers(admin_doc)

        # 1) Save salary structure initially with PF & ESI enabled (Gross 20,000, Basic 10,000)
        r_sal = client.post(
            f"/api/employees/{emp_id}/salary-structure",
            headers=headers,
            json={
                "effective_from": "2025-04-01",
                "components": {"basic": 10000, "hra": 5000, "special_allowance": 5000},
                "deductions": {"statutory_mode": "govt_auto", "pt_mode": "auto_slab", "tds_mode": "auto"},
            },
        )
        assert r_sal.status_code == 200, r_sal.text
        assert r_sal.json()["pf_employee_monthly_inr"] == 1200
        assert r_sal.json()["esi_employee_monthly_inr"] == 150

        # 2) Uncheck PF and ESI with effective_from = 2025-12-01 (backdated relative to v2 2026-12-03)
        r_cfg = client.post(
            "/api/payroll/statutory-settings",
            headers=headers,
            json={
                "effective_from": "2025-12-01",
                "financial_year": "2025-26",
                "pf": {**DEFAULT_STATUTORY_CONFIG["pf"], "enabled": False},
                "esi": {**DEFAULT_STATUTORY_CONFIG["esi"], "enabled": False},
                "professional_tax": {**DEFAULT_STATUTORY_CONFIG["professional_tax"], "enabled": True},
            },
        )
        assert r_cfg.status_code == 200, r_cfg.text

        # 3) Future-dated rule (2028-01-01) with PF=True must NOT override current active config
        r_fut = client.post(
            "/api/payroll/statutory-settings",
            headers=headers,
            json={
                "effective_from": "2028-01-01",
                "financial_year": "2027-28",
                "pf": {**DEFAULT_STATUTORY_CONFIG["pf"], "enabled": True},
                "esi": {**DEFAULT_STATUTORY_CONFIG["esi"], "enabled": True},
                "professional_tax": {**DEFAULT_STATUTORY_CONFIG["professional_tax"], "enabled": True},
            },
        )
        assert r_fut.status_code == 200, r_fut.text

        # Active config today reflects 2025-12-01 (PF off, ESI off)
        r_active = client.get("/api/payroll/statutory-settings", headers=headers)
        assert r_active.status_code == 200, r_active.text
        assert r_active.json()["effective_from"] == "2025-12-01"
        assert r_active.json()["pf"]["enabled"] is False
        assert r_active.json()["esi"]["enabled"] is False

        # 4) Dashboard Dept/Designation summary & salary structures immediately reflect PF=0, ESI=0
        r_dash = client.get(f"/api/payroll/dashboard?department={dept_key}", headers=headers)
        assert r_dash.status_code == 200, r_dash.text
        dash = r_dash.json()
        assert dash["active_statutory_config"]["pf"]["enabled"] is False
        desig_row = next((d for d in dash["designation_summary"] if d["label"] == desig), None)
        assert desig_row is not None
        assert desig_row["pf_employee_inr"] == 0
        assert desig_row["esi_employee_inr"] == 0
        assert desig_row["pt_inr"] == 200
        assert desig_row["deductions_inr"] == 200

        r_structs = client.get("/api/salary-structures", headers=headers)
        assert r_structs.status_code == 200, r_structs.text
        my_st = next((s for s in r_structs.json() if s["employee_id"] == emp_id), None)
        assert my_st is not None and my_st["pf_employee_monthly_inr"] == 0 and my_st["esi_employee_monthly_inr"] == 0

        # 5) Payslip in 2025-12+ has PF=0, ESI=0, whereas historical 2025-11 keeps PF=1200, ESI=150
        r_gen_dec = client.post("/api/payslips/generate", headers=headers, json={"employee_ids": [emp_id], "period": "2025-12"})
        assert r_gen_dec.status_code == 200, r_gen_dec.text
        ps_dec = loop.run_until_complete(payslips_col.find_one({"employee_id": emp_id, "period": "2025-12"}, {"_id": 0}))
        assert ps_dec["deductions"]["pf_employee"] == 0
        assert ps_dec["deductions"]["esi_employee"] == 0

        r_gen_nov = client.post("/api/payslips/generate", headers=headers, json={"employee_ids": [emp_id], "period": "2025-11"})
        assert r_gen_nov.status_code == 200, r_gen_nov.text
        ps_nov = loop.run_until_complete(payslips_col.find_one({"employee_id": emp_id, "period": "2025-11"}, {"_id": 0}))
        assert ps_nov["deductions"]["pf_employee"] == 1200
        assert ps_nov["deductions"]["esi_employee"] == 150
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
