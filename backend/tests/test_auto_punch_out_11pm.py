"""Verification for automated 11:00 PM IST punch-out when employee forgets to punch out."""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone

import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from core.attendance_logic import auto_punch_out_unclosed_shifts, now_ist
from core.database import attendance_logs_col, db, notifications_col, users_col


def test_auto_punch_out_at_11pm_ist():
    loop = asyncio.new_event_loop()
    uid = f"test-autopunch-{uuid.uuid4().hex[:8]}"
    today_s = now_ist().strftime("%Y-%m-%d")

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
            "created_at": datetime.now(timezone.utc),
        })
        await attendance_logs_col.insert_one({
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
        })

        # Force triggers the 11:00 PM IST job behavior deterministically regardless of test clock
        res = await auto_punch_out_unclosed_shifts(user_id=uid, target_date=today_s, force=True)
        assert res["auto_punched_out"] == 1
        assert uid in res["user_ids"]

        log = await attendance_logs_col.find_one({"user_id": uid, "date": today_s}, {"_id": 0})
        assert log is not None
        assert log["auto_punched_out"] is True
        assert log["punch_out_source"] == "auto_11pm"
        assert log["punch_out_at"].startswith(f"{today_s}T23:00:00")
        assert log["current_activity"] == "punched_out"
        assert log["mfa_verified"] is False
        # Without prior approved overtime, payable overtime must remain 0
        assert log["payable_overtime_minutes"] == 0
        # Gross 09:30 -> 23:00 = 13h30m (810 mins), net after 60m meal break = 750 mins
        assert log["gross_minutes"] == 810
        assert log["total_minutes"] == 750

        # Idempotent: re-running does not double punch out
        res2 = await auto_punch_out_unclosed_shifts(user_id=uid, target_date=today_s, force=True)
        assert res2["auto_punched_out"] == 0

        notif = await notifications_col.find_one({"user_id": uid, "type": "auto_punch_out"}, {"_id": 0})
        assert notif is not None and "11:00 PM" in notif["message"]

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
