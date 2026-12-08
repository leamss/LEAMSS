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

from core.attendance_logic import (
    auto_punch_out_unclosed_shifts,
    compute_office_distance_info,
    now_ist,
)
from core.database import attendance_logs_col, db, notifications_col, users_col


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


def test_auto_punch_out_at_10pm_ist_and_past_day_catchup():
    loop = asyncio.new_event_loop()
    uid = f"test-autopunch-{uuid.uuid4().hex[:8]}"
    now_local = now_ist()
    today_s = now_local.strftime("%Y-%m-%d")
    yest_s = (now_local.date() - timedelta(days=1)).strftime("%Y-%m-%d")

    async def setup_and_run():
        await users_col.insert_one({
            "id": uid,
            "name": "Auto Punch Employee",
            "email": f"{uid}@test.leamss.local",
            "employee_id": uid.upper(),
            "role": "staff",
            "rbac_role": "staff",
            "department": "it",
            "user_type": "internal",
            "status": "active",
            "totp_verified_session": True,
            "created_at": datetime.now(timezone.utc),
        })
        # Insert unclosed shift from YESTERDAY AND active shift for TODAY
        await attendance_logs_col.insert_many([
            {
                "id": str(uuid.uuid4()),
                "user_id": uid,
                "user_name": "Auto Punch Employee",
                "date": yest_s,
                "year_month": yest_s[:7],
                "punch_in_at": f"{yest_s}T09:30:00+05:30",
                "punch_out_at": None,
                "status": "in_progress",
                "current_activity": "working",
                "current_activity_started_at": f"{yest_s}T09:30:00+05:30",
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
                "punch_in_at": f"{today_s}T09:30:00+05:30",
                "punch_out_at": None,
                "status": "in_progress",
                "current_activity": "working",
                "current_activity_started_at": f"{today_s}T09:30:00+05:30",
                "activity_timeline": [],
                "mfa_verified": True,
                "created_at": datetime.now(timezone.utc),
            },
        ])

        # 1. Non-forced catch-up before 10:00 PM IST closes YESTERDAY ONLY and preserves TODAY's active punch-in & TOTP
        if now_local.hour < 22:
            res_yest = await auto_punch_out_unclosed_shifts(user_id=uid, force=False)
            assert res_yest["auto_punched_out"] == 1
            assert yest_s in res_yest["closed_dates"]

            yest_log = await attendance_logs_col.find_one({"user_id": uid, "date": yest_s}, {"_id": 0})
            assert yest_log["auto_punched_out"] is True
            assert yest_log["punch_out_at"].startswith(f"{yest_s}T22:00:00")

            today_log_still_open = await attendance_logs_col.find_one({"user_id": uid, "date": today_s}, {"_id": 0})
            assert today_log_still_open["punch_out_at"] is None
            assert today_log_still_open["status"] == "in_progress"
            assert today_log_still_open["mfa_verified"] is True

            u_doc = await users_col.find_one({"id": uid}, {"_id": 0})
            assert u_doc["totp_verified_session"] is True

        # 2. Force triggers the 10:00 PM IST job deterministically for today
        res = await auto_punch_out_unclosed_shifts(user_id=uid, target_date=today_s, force=True)
        assert res["auto_punched_out"] == 1
        assert uid in res["user_ids"]

        log = await attendance_logs_col.find_one({"user_id": uid, "date": today_s}, {"_id": 0})
        assert log is not None
        assert log["auto_punched_out"] is True
        assert log["punch_out_source"] == "auto_10pm"
        assert log["punch_out_at"].startswith(f"{today_s}T22:00:00")
        assert log["current_activity"] == "punched_out"
        assert log["mfa_verified"] is False
        # Without prior approved overtime, payable overtime must remain 0
        assert log["payable_overtime_minutes"] == 0
        # Gross 09:30 -> 22:00 = 12h30m (750 mins), net after 60m meal break = 690 mins
        assert log["gross_minutes"] == 750
        assert log["total_minutes"] == 690

        # Idempotent: re-running does not double punch out
        res2 = await auto_punch_out_unclosed_shifts(user_id=uid, target_date=today_s, force=True)
        assert res2["auto_punched_out"] == 0

        notif = await notifications_col.find_one({"user_id": uid, "type": "auto_punch_out"}, {"_id": 0})
        assert notif is not None and "10:00 PM" in notif["message"]

    async def cleanup():
        await users_col.delete_many({"id": uid})
        await attendance_logs_col.delete_many({"user_id": uid})
        await notifications_col.delete_many({"user_id": uid})
        await db["attendance_activity_logs"].delete_many({"user_id": uid})

    try:
        loop.run_until_complete(setup_and_run())
    finally:
        loop.run_until_complete(cleanup())
        loop.close()
