"""Verification for automated 10:00 PM IST punch-out, past-day catch-up, and office Wi-Fi geofence."""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from io import BytesIO
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook
from core.attendance_logic import (
    auto_punch_out_unclosed_shifts,
    compute_office_distance_info,
    now_ist,
    reconcile_uncapped_auto_punch_outs,
)
from core.auth import build_token_payload, create_access_token
from core.database import attendance_logs_col, audit_logs_col, db, notifications_col, users_col
from server import app


def test_office_wifi_ip_and_coarse_gps_detection():
    # Pranali scenario: in Thane office on office Wi-Fi IP 202.177.238.110 with +-2553m coarse desktop GPS (~854m drift)
    pranali_info = compute_office_distance_info(
        19.19688, 72.975428,
        ip_address="202.177.238.110",
        accuracy=2553,
    )
    assert pranali_info["is_at_office"] is True
    assert pranali_info["distance_label"] == "At Office"
    assert pranali_info["verified_by"] == "office_wifi"

    # Disha scenario: genuinely remote in Kalyan (~18.1 km away) on home/mobile IP 103.184.104.144
    disha_info = compute_office_distance_info(
        19.2470, 73.1360,
        ip_address="103.184.104.144",
        accuracy=98,
    )
    assert disha_info["is_at_office"] is False
    assert "away from Office" in disha_info["distance_label"]

    # Manali / Pooja scenario: at office with accurate GPS + office Wi-Fi
    manali_info = compute_office_distance_info(
        19.189210, 72.975428,
        ip_address="202.177.238.110",
        accuracy=35,
    )
    assert manali_info["is_at_office"] is True
    assert manali_info["distance_label"] == "At Office"
    assert manali_info["verified_by"] == "gps_and_wifi"

    # Remote GPS (18.1 km away) with high ISP accuracy (20000m) must NEVER be overridden to At Office
    remote_high_acc = compute_office_distance_info(
        19.2470, 73.1360,
        ip_address="202.177.238.110",
        accuracy=20000,
    )
    assert remote_high_acc["is_at_office"] is False
    assert "away from Office" in remote_high_acc["distance_label"]


def test_auto_punch_out_at_11pm_ist_and_past_day_catchup():
    loop = asyncio.new_event_loop()
    uid = f"test-autopunch-{uuid.uuid4().hex[:8]}"
    mgr_id = f"test-autopunch-mgr-{uuid.uuid4().hex[:8]}"
    now_local = now_ist()
    today_s = now_local.strftime("%Y-%m-%d")
    yest_s = (now_local.date() - timedelta(days=1)).strftime("%Y-%m-%d")

    async def setup_and_run():
        await users_col.insert_many([
            {
                "id": mgr_id,
                "name": "Auto Punch Manager",
                "email": f"{mgr_id}@test.leamss.local",
                "employee_id": mgr_id.upper(),
                "role": "hr_head",
                "rbac_role": "hr_head",
                "department": "it",
                "permissions": ["leave.approve.l1", "attendance.update.all", "attendance.view.all"],
                "user_type": "internal",
                "status": "active",
                "created_at": datetime.now(timezone.utc),
            },
            {
                "id": uid,
                "name": "Auto Punch Employee",
                "email": f"{uid}@test.leamss.local",
                "employee_id": uid.upper(),
                "role": "staff",
                "rbac_role": "staff",
                "department": "it",
                "reports_to": mgr_id,
                "permissions": ["attendance.clock.own", "attendance.view.own"],
                "user_type": "internal",
                "status": "active",
                "totp_verified_session": True,
                "created_at": datetime.now(timezone.utc),
            },
        ])
        # Insert unclosed shift from YESTERDAY AND active shift for TODAY
        await attendance_logs_col.insert_many([
            {
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "user_name": "Auto Punch Employee",
                "date": yest_s,
                "year_month": yest_s[:7],
                "shift_start": "10:00",
                "shift_end": "19:00",
                "punch_in_at": f"{yest_s}T10:00:00+05:30",
                "punch_out_at": None,
                "status": "in_progress",
                "current_activity": "working",
                "current_activity_started_at": f"{yest_s}T10:00:00+05:30",
                "activity_timeline": [],
                "mfa_verified": True,
                "created_at": datetime.now(timezone.utc),
            },
            {
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "user_name": "Auto Punch Employee",
                "date": today_s,
                "year_month": today_s[:7],
                "shift_start": "10:00",
                "shift_end": "19:00",
                "punch_in_at": f"{today_s}T10:00:00+05:30",
                "punch_out_at": None,
                "status": "in_progress",
                "current_activity": "working",
                "current_activity_started_at": f"{today_s}T10:00:00+05:30",
                "activity_timeline": [],
                "mfa_verified": True,
                "created_at": datetime.now(timezone.utc),
            },
        ])

        # 1. Non-forced catch-up before 11:00 PM IST closes YESTERDAY ONLY and preserves TODAY's active punch-in & TOTP
        if now_local.hour < 23:
            res_yest = await auto_punch_out_unclosed_shifts(user_id=uid, force=False)
            assert res_yest["auto_punched_out"] == 1
            assert yest_s in res_yest["closed_dates"]

            yest_log = await attendance_logs_col.find_one({"user_id": uid, "date": yest_s}, {"_id": 0})
            assert yest_log["auto_punched_out"] is True
            assert yest_log["punch_out_at"].startswith(f"{yest_s}T23:00:00")
            assert yest_log["calculated_time_rule"].startswith("Capped at Shift End (")

            today_log_still_open = await attendance_logs_col.find_one({"user_id": uid, "date": today_s}, {"_id": 0})
            assert today_log_still_open["punch_out_at"] is None
            assert today_log_still_open["status"] == "in_progress"
            assert today_log_still_open["mfa_verified"] is True

            u_doc = await users_col.find_one({"id": uid}, {"_id": 0})
            assert u_doc["totp_verified_session"] is True

        # 2. Force triggers the 11:00 PM IST job deterministically for today
        res = await auto_punch_out_unclosed_shifts(user_id=uid, target_date=today_s, force=True)
        assert res["auto_punched_out"] == 1
        assert uid in res["user_ids"]

        log = await attendance_logs_col.find_one({"user_id": uid, "date": today_s}, {"_id": 0})
        assert log is not None
        assert log["auto_punched_out"] is True
        assert log["original_auto_punched_out"] is True
        assert log["punch_out_source"] == "auto_11pm"
        assert log["punch_out_at"].startswith(f"{today_s}T23:00:00")
        assert log["original_punch_out_at"].startswith(f"{today_s}T23:00:00")
        assert log["calculated_time_rule"].startswith("Capped at Shift End (")
        assert log["calculated_until_at"] <= log["punch_out_at"]
        assert log["current_activity"] == "punched_out"
        assert log["mfa_verified"] is False
        assert log["payable_overtime_minutes"] == 0
        # Work calculation capped at Shift End (well under 13h raw span)
        assert log["gross_minutes"] <= 600
        assert log["total_minutes"] <= 540

        # Audit log recorded for 11:00 PM auto punch-out
        auto_audit = await audit_logs_col.find_one(
            {"entity_type": "attendance", "action": {"$regex": "^auto_punch_out"}, "user_id": uid},
            {"_id": 0},
        )
        assert auto_audit is not None

        # Idempotent: re-running does not double punch out
        res2 = await auto_punch_out_unclosed_shifts(user_id=uid, target_date=today_s, force=True)
        assert res2["auto_punched_out"] == 0

        notif = await notifications_col.find_one({"user_id": uid, "type": "auto_punch_out"}, {"_id": 0})
        assert notif is not None and "11:00 PM" in notif["message"]

        # Simulate a legacy uncapped auto punch-out record on yest_s and verify Shift-End reconciliation
        await attendance_logs_col.update_one(
            {"user_id": uid, "date": yest_s},
            {"$set": {
                "calculated_until_at": None,
                "gross_minutes": 780,
                "total_minutes": 720,
                "overtime_minutes": 240,
                "is_overtime": True,
            }},
        )
        reconciled = await reconcile_uncapped_auto_punch_outs(user_id=uid, target_date=yest_s)
        assert reconciled == 1
        rec_yest = await attendance_logs_col.find_one({"user_id": uid, "date": yest_s}, {"_id": 0})
        assert rec_yest["calculated_until_at"] is not None
        assert rec_yest["overtime_minutes"] == 0
        assert rec_yest["total_minutes"] <= 540

        # 3. Employee regularizes real punch-out time (19:30), preserving original 11:00 PM & morning punch-in (10:00)
        emp_doc = await users_col.find_one({"id": uid}, {"_id": 0})
        mgr_doc = await users_col.find_one({"id": mgr_id}, {"_id": 0})
        emp_token = create_access_token(build_token_payload(emp_doc))
        mgr_token = create_access_token(build_token_payload(mgr_doc))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r_cur_before = await ac.get("/api/attendance/current-status", headers={"Authorization": f"Bearer {emp_token}"})
            assert r_cur_before.status_code == 200, r_cur_before.text
            assert r_cur_before.json()["last_auto_punch_out_date"] == today_s
            assert r_cur_before.json()["last_auto_punch_out_pending"] is False

            r_reg = await ac.post(
                "/api/attendance/regularize",
                json={
                    "date": today_s,
                    "reason": "Forgot to punch out due to client call; actually left at 19:30",
                    "request_type": "auto_punch_out_correction",
                    "correct_punch_out": "19:30",
                },
                headers={"Authorization": f"Bearer {emp_token}"},
            )
            assert r_reg.status_code == 200, r_reg.text
            reg_id = r_reg.json()["request_id"]

            r_cur_pending = await ac.get("/api/attendance/current-status", headers={"Authorization": f"Bearer {emp_token}"})
            assert r_cur_pending.status_code == 200
            assert r_cur_pending.json()["last_auto_punch_out_pending"] is True

            r_dec = await ac.post(
                f"/api/attendance/regularizations/{reg_id}/decide",
                json={"decision": "approved", "note": "Verified CCTV/door log"},
                headers={"Authorization": f"Bearer {mgr_token}"},
            )
            assert r_dec.status_code == 200, r_dec.text

            # Verify team-history exposes full audit fields
            r_hist = await ac.get(
                f"/api/attendance/team-history?target_date={today_s}",
                headers={"Authorization": f"Bearer {mgr_token}"},
            )
            assert r_hist.status_code == 200, r_hist.text
            recs = [r for r in r_hist.json()["records"] if r["user_id"] == uid]
            assert len(recs) == 1
            rec = recs[0]
            assert rec["punch_in_at"].startswith(f"{today_s}T10:00:00")
            assert rec["punch_out_at"].startswith(f"{today_s}T19:30:00")
            assert rec["punch_out_regularized"] is True
            assert rec["original_auto_punched_out"] is True
            assert rec["original_punch_out_at"].startswith(f"{today_s}T23:00:00")
            assert rec["auto_punched_out"] is False
            assert rec["calculated_time_rule"].startswith("Real Time Approved")
            assert len(rec["regularization_history"]) >= 1

            # 4. Employee also regularizes Punch-In due to technical error (09:45) without losing 19:30 Punch-Out
            r_reg2 = await ac.post(
                "/api/attendance/regularize",
                json={
                    "date": today_s,
                    "reason": "Technical browser/GPS error prevented morning punch in at 09:45",
                    "request_type": "system_error_punch_in",
                    "correct_punch_in": "09:45",
                },
                headers={"Authorization": f"Bearer {emp_token}"},
            )
            assert r_reg2.status_code == 200, r_reg2.text
            reg_id2 = r_reg2.json()["request_id"]

            r_dec2 = await ac.post(
                f"/api/attendance/regularizations/{reg_id2}/decide",
                json={"decision": "approved", "note": "Approved tech error Punch In"},
                headers={"Authorization": f"Bearer {mgr_token}"},
            )
            assert r_dec2.status_code == 200, r_dec2.text

            y, m = today_s.split("-")[:2]
            r_month = await ac.get(
                f"/api/attendance/my-month?year={int(y)}&month={int(m)}",
                headers={"Authorization": f"Bearer {emp_token}"},
            )
            assert r_month.status_code == 200, r_month.text
            day_row = [d for d in r_month.json()["days"] if d["date"] == today_s][0]
            assert day_row["punch_in_regularized"] is True
            assert day_row["punch_out_regularized"] is True
            assert day_row["original_auto_punched_out"] is True

            r_xlsx = await ac.get(
                f"/api/attendance/export-excel?period=custom&start_date={today_s}&end_date={today_s}&department=it",
                headers={"Authorization": f"Bearer {mgr_token}"},
            )
            assert r_xlsx.status_code == 200, r_xlsx.text
            wb = load_workbook(BytesIO(r_xlsx.content))
            ws = wb["Daily Punch & Location Logs"]
            headers = [ws.cell(4, c).value for c in range(1, ws.max_column + 1)]
            assert "Auto Punch-Out / Calc Rule" in headers
            assert "Regularization Audit" in headers
            all_vals = [row[0] for row in ws.iter_rows(values_only=True) if row[0]]
            assert any(str(v).startswith("EMPLOYEE: Auto Punch Employee") for v in all_vals)
            assert "Employee Subtotal" in all_vals

        updated = await attendance_logs_col.find_one({"user_id": uid, "date": today_s}, {"_id": 0})
        assert updated["punch_in_at"].startswith(f"{today_s}T09:45:00")
        assert updated["original_punch_in_at"].startswith(f"{today_s}T10:00:00")
        assert updated["punch_in_regularized"] is True
        assert updated["punch_out_at"].startswith(f"{today_s}T19:30:00")
        assert updated["punch_out_regularized"] is True
        assert len(updated.get("regularization_history") or []) == 2

    async def cleanup():
        await users_col.delete_many({"id": {"$in": [uid, mgr_id]}})
        await attendance_logs_col.delete_many({"user_id": uid})
        await db["attendance_regularizations"].delete_many({"user_id": uid})
        await notifications_col.delete_many({"user_id": {"$in": [uid, mgr_id]}})
        await db["attendance_activity_logs"].delete_many({"user_id": uid})
        await audit_logs_col.delete_many({"user_id": uid})

    try:
        loop.run_until_complete(setup_and_run())
    finally:
        loop.run_until_complete(cleanup())
        loop.close()


def test_excel_segregated_employee_wise():
    from openpyxl import load_workbook
    from io import BytesIO
    from core.attendance_export_service import build_attendance_excel_bytes

    # Pass unsorted / date-interleaved records for 2 employees across 2 dates
    daily = [
        {"date": "2026-12-01", "employee_id": "E002", "employee_name": "Zoya Khan", "department": "sales", "designation": "Exec", "manager_name": "Mgr", "punch_in_at": "2026-12-01T10:00:00+05:30", "punch_out_at": "2026-12-01T19:00:00+05:30", "total_minutes": 480},
        {"date": "2026-12-01", "employee_id": "E001", "employee_name": "Aarav Sharma", "department": "sales", "designation": "Exec", "manager_name": "Mgr", "punch_in_at": "2026-12-01T10:00:00+05:30", "punch_out_at": "2026-12-01T19:00:00+05:30", "total_minutes": 480},
        {"date": "2026-12-02", "employee_id": "E002", "employee_name": "Zoya Khan", "department": "sales", "designation": "Exec", "manager_name": "Mgr", "punch_in_at": "2026-12-02T10:05:00+05:30", "punch_out_at": "2026-12-02T19:05:00+05:30", "total_minutes": 480},
        {"date": "2026-12-02", "employee_id": "E001", "employee_name": "Aarav Sharma", "department": "sales", "designation": "Exec", "manager_name": "Mgr", "punch_in_at": "2026-12-02T10:00:00+05:30", "punch_out_at": "2026-12-02T19:00:00+05:30", "total_minutes": 480},
    ]
    xlsx = build_attendance_excel_bytes(
        period_info={"label": "Dec 2026", "start_date": "2026-12-01", "end_date": "2026-12-31"},
        department_filter="sales",
        dept_summaries=[],
        employee_summaries=[],
        daily_records=daily,
    )
    wb = load_workbook(BytesIO(xlsx))
    ws = wb["Daily Punch & Location Logs"]
    col1 = [row[0] for row in ws.iter_rows(values_only=True) if row[0]]
    aarav_hdr = next(i for i, v in enumerate(col1) if str(v).startswith("EMPLOYEE: Aarav Sharma"))
    zoya_hdr = next(i for i, v in enumerate(col1) if str(v).startswith("EMPLOYEE: Zoya Khan"))
    assert aarav_hdr < zoya_hdr
    # Aarav's 2 dates + subtotal appear strictly BEFORE Zoya's banner
    assert col1[aarav_hdr + 1] == "2026-12-01"
    assert col1[aarav_hdr + 2] == "2026-12-02"
    assert col1[aarav_hdr + 3] == "Employee Subtotal"
    assert aarav_hdr + 4 == zoya_hdr
    assert col1[zoya_hdr + 1] == "2026-12-01"
    assert col1[zoya_hdr + 2] == "2026-12-02"
    assert col1[zoya_hdr + 3] == "Employee Subtotal"
