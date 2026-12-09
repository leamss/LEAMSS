"""Tests for Punch-Out Location, Mid-Shift Location Checkpoints, Attendance Excel Export, and Growth Pool Level Sync."""
import asyncio
from datetime import datetime, timezone
from io import BytesIO
import os
import sys
import uuid

import httpx
from openpyxl import load_workbook

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from server import app
from core.auth import build_token_payload, create_access_token
from core.attendance_logic import now_ist
from core.database import (
    attendance_logs_col,
    attendance_activity_logs_col,
    departments_col,
    growth_pool_audit_col,
    growth_pool_policy_col,
    roles_col,
    users_col,
)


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

    def put(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("PUT", path, **kwargs))

    def delete(self, path, **kwargs):
        return self.loop.run_until_complete(self._req("DELETE", path, **kwargs))


def _headers(user_doc):
    return {"Authorization": f"Bearer {create_access_token(build_token_payload(user_doc))}"}


def test_punch_in_mid_shift_punch_out_locations_and_excel_export():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    uid_emp = f"test_loc_emp_{uuid.uuid4().hex[:8]}"
    uid_adm = f"test_loc_adm_{uuid.uuid4().hex[:8]}"
    today_str = now_ist().strftime("%Y-%m-%d")

    emp_doc = {
        "id": uid_emp,
        "name": "Location Tester",
        "email": f"{uid_emp}@leamss.test",
        "employee_id": f"TST-{uuid.uuid4().hex[:5].upper()}",
        "department": "sales",
        "role": "sales_executive",
        "rbac_role": "sales_executive",
        "user_type": "internal",
        "status": "active",
        "permissions": ["attendance.clock.own", "attendance.view.own"],
    }
    adm_doc = {
        "id": uid_adm,
        "name": "Report Admin",
        "email": f"{uid_adm}@leamss.test",
        "employee_id": f"ADM-{uuid.uuid4().hex[:5].upper()}",
        "department": "admin",
        "role": "admin",
        "rbac_role": "admin_owner",
        "user_type": "internal",
        "status": "active",
        "permissions": ["*"],
    }

    async def seed():
        await users_col.insert_many([emp_doc, adm_doc])

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [uid_emp, uid_adm]}})
        await attendance_logs_col.delete_many({"user_id": uid_emp})
        await attendance_activity_logs_col.delete_many({"user_id": uid_emp})

    loop.run_until_complete(seed())
    try:
        # Snapshot existing open punch-ins so we prove zero disruption
        existing_open = loop.run_until_complete(
            attendance_logs_col.count_documents({"date": today_str, "punch_in_at": {"$ne": None}, "punch_out_at": None})
        )

        # 1. Punch In near office
        res_in = client.post(
            "/api/attendance/punch-in",
            headers=_headers(emp_doc),
            json={
                "work_mode": "office",
                "latitude": 19.189210,
                "longitude": 72.975428,
                "accuracy": 12,
                "location_label": "Naupada, Thane West",
            },
        )
        assert res_in.status_code == 200, res_in.text
        log_in = res_in.json()["log"]
        assert log_in["punch_in_is_at_office"] is True
        assert log_in["punch_in_lat"] == 19.189210

        # 2. Mid-shift location ping (client visit off-site)
        res_ping = client.post(
            "/api/attendance/location-ping",
            headers=_headers(emp_doc),
            json={
                "latitude": 19.0760,
                "longitude": 72.8777,
                "accuracy": 18,
                "location_label": "BKC, Mumbai Client Meeting",
                "source": "manual",
                "notes": "On-site university fair",
            },
        )
        assert res_ping.status_code == 200, res_ping.text
        ping_data = res_ping.json()
        assert ping_data["recorded"] is True
        assert ping_data["checkpoint"]["is_at_office"] is False
        assert ping_data["checkpoint"]["maps_url"].startswith("https://www.google.com/maps?q=")

        # 3. Activity switch with location also adds mid-shift checkpoint
        res_act = client.post(
            "/api/attendance/activity/change",
            headers=_headers(emp_doc),
            json={
                "activity": "meeting",
                "notes": "Partner debrief",
                "latitude": 19.1136,
                "longitude": 72.8697,
                "location_label": "Andheri East Hub",
            },
        )
        assert res_act.status_code == 200, res_act.text
        assert res_act.json()["mid_shift_checkpoint"]["location_label"] == "Andheri East Hub"

        # 4. Punch Out with fresh GPS coordinates (back near Thane / different point)
        res_out = client.post(
            "/api/attendance/punch-out",
            headers=_headers(emp_doc),
            json={
                "confirm_short_hours": True,
                "latitude": 19.2050,
                "longitude": 72.9710,
                "accuracy": 15,
                "location_label": "Ghodbunder Road, Thane West",
            },
        )
        assert res_out.status_code == 200, res_out.text

        # Verify current-status / today / my-month / team-history expose all 3 location stages
        cur = client.get("/api/attendance/current-status", headers=_headers(emp_doc))
        assert cur.status_code == 200
        clog = cur.json()["log"]
        assert clog["punch_out_location"] == "Ghodbunder Road, Thane West"
        assert clog["punch_out_maps_url"] == "https://www.google.com/maps?q=19.205,72.971"
        assert clog["punch_out_distance_meters"] is not None
        assert clog["punch_out_is_at_office"] is False
        assert len(clog["mid_shift_locations"]) == 2

        team_res = client.get(
            f"/api/attendance/team-history?target_date={today_str}&department=sales",
            headers=_headers(adm_doc),
        )
        assert team_res.status_code == 200, team_res.text
        recs = [r for r in team_res.json()["records"] if r["user_id"] == uid_emp]
        assert len(recs) == 1
        assert recs[0]["punch_out_location"] == "Ghodbunder Road, Thane West"
        assert recs[0]["mid_shift_locations_count"] == 2

        # 5. Export Excel for weekly/monthly/quarterly/yearly/custom & all/single dept
        for params in [
            "period_type=weekly&department=all",
            "period_type=monthly&department=sales",
            "period_type=quarterly&quarter=Q4&year=2026&department=all",
            "period_type=yearly&year=2026&department=all",
            f"period_type=custom&start_date={today_str}&end_date={today_str}&department=all",
        ]:
            xres = client.get(f"/api/attendance/export-excel?{params}", headers=_headers(adm_doc))
            assert xres.status_code == 200, f"Excel export failed for {params}: {xres.text}"
            wb = load_workbook(BytesIO(xres.content))
            assert "Department Summary" in wb.sheetnames
            assert "Employee Summary" in wb.sheetnames
            assert "Daily Punch & Location Logs" in wb.sheetnames

        # Check specific workbook row contains our test user's punch-out & mid-shift data
        x_sales = client.get(
            f"/api/attendance/export-excel?period_type=custom&start_date={today_str}&end_date={today_str}&department=sales",
            headers=_headers(adm_doc),
        )
        wb_sales = load_workbook(BytesIO(x_sales.content))
        ws_logs = wb_sales["Daily Punch & Location Logs"]
        all_rows = list(ws_logs.iter_rows(values_only=True))
        matching = [row for row in all_rows if row[2] == "Location Tester"]
        assert len(matching) == 1
        assert matching[0][13] == 2  # Mid-Shift Checkpoints count
        assert "Ghodbunder Road, Thane West" in str(matching[0][16])  # Punch Out Location

        # Confirm pre-existing active punch-ins untouched (minus our test user who already punched out)
        after_open = loop.run_until_complete(
            attendance_logs_col.count_documents({"date": today_str, "punch_in_at": {"$ne": None}, "punch_out_at": None})
        )
        assert after_open == existing_open
    finally:
        loop.run_until_complete(cleanup())
        loop.close()


def test_growth_pool_add_level_and_role_sync():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    uid_adm = f"test_lvl_adm_{uuid.uuid4().hex[:8]}"
    dept_key = f"test_dept_{uuid.uuid4().hex[:6]}"
    custom_level_code = f"L4_T{uuid.uuid4().hex[:3].upper()}"
    role_key = f"role_{uuid.uuid4().hex[:6]}"

    adm_doc = {
        "id": uid_adm,
        "name": "Level Admin",
        "email": f"{uid_adm}@leamss.test",
        "employee_id": f"LAD-{uuid.uuid4().hex[:4].upper()}",
        "department": "admin",
        "role": "admin",
        "rbac_role": "admin_owner",
        "user_type": "internal",
        "status": "active",
        "permissions": ["*"],
    }

    async def seed():
        await users_col.insert_one(adm_doc)
        await departments_col.insert_one({
            "key": dept_key,
            "name": "Test Level Dept",
            "is_active": True,
            "created_at": datetime.now(timezone.utc),
        })

    async def cleanup():
        await roles_col.delete_many({"key": role_key})
        await departments_col.delete_many({"key": dept_key})
        await users_col.delete_many({"id": uid_adm})
        await growth_pool_policy_col.update_many(
            {"is_active": True},
            {"$pull": {"level_factors": {"level_code": custom_level_code}}},
        )
        await growth_pool_audit_col.delete_many({"summary": {"$regex": custom_level_code}})

    loop.run_until_complete(seed())
    try:
        # 1. Create custom level in Growth Pool
        res_lvl = client.post(
            "/api/growth-pool/policy-config/level-factors",
            headers=_headers(adm_doc),
            json={
                "level_code": custom_level_code,
                "level_name": "Principal Consultant / AVP",
                "level_factor": 1.85,
                "is_eligible": True,
                "match_keywords": ["principal", "avp"],
                "description": "Custom senior band",
            },
        )
        assert res_lvl.status_code == 200, res_lvl.text
        levels = res_lvl.json()["level_factors"]
        assert any(lf["level_code"] == custom_level_code and lf["level_factor"] == 1.85 for lf in levels)

        # 2. Policy config returns new level immediately
        cfg = client.get("/api/growth-pool/policy-config", headers=_headers(adm_doc))
        assert cfg.status_code == 200
        assert any(lf["level_code"] == custom_level_code for lf in cfg.json()["level_factors"])

        # 3. Create an Employee Role assigned to the newly added Growth Pool level
        res_role = client.post(
            "/api/roles",
            headers=_headers(adm_doc),
            json={
                "key": role_key,
                "name": "Principal Advisor",
                "department": dept_key,
                "hierarchy_level": 4,
                "growth_pool_level": custom_level_code,
            },
        )
        assert res_role.status_code == 200, res_role.text
        created_role = res_role.json()["role"]
        assert created_role["growth_pool_level"] == custom_level_code

        # 4. Cannot delete level while active role uses it; once role deleted, level deletes cleanly
        del_blocked = client.delete(
            f"/api/growth-pool/policy-config/level-factors/{custom_level_code}",
            headers=_headers(adm_doc),
        )
        assert del_blocked.status_code == 400

        del_role = client.delete(f"/api/roles/{role_key}", headers=_headers(adm_doc))
        assert del_role.status_code == 200

        del_ok = client.delete(
            f"/api/growth-pool/policy-config/level-factors/{custom_level_code}",
            headers=_headers(adm_doc),
        )
        assert del_ok.status_code == 200
        assert not any(lf["level_code"] == custom_level_code for lf in del_ok.json()["level_factors"])
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
