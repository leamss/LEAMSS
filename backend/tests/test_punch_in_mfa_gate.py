"""Tests for Login -> Punch In -> MFA Auth Code -> Access gate and Admin/HR Head/Reporting Manager MFA controls."""

import pytest
from fastapi import HTTPException
from core.database import users_col
from core.attendance_logic import now_ist
from routers.totp import (
    attendance_logs_col,
    get_totp_status,
    get_totp_setup,
    verify_totp_code,
    reset_own_totp,
    list_manageable_mfa_employees,
    manage_employee_mfa,
    VerifyCodePayload,
    ManageEmployeeMfaPayload,
)


@pytest.mark.asyncio
async def test_punch_in_before_mfa_and_manager_hr_admin_controls():
    today_str = now_ist().strftime("%Y-%m-%d")
    emp_id = "test-mfa-gate-emp-01"
    mgr_id = "test-mfa-gate-mgr-01"
    other_mgr_id = "test-mfa-gate-other-mgr-01"
    hr_exec_id = "test-mfa-gate-hrexec-01"
    hr_head_id = "test-mfa-gate-hrhead-01"
    admin_id = "test-mfa-gate-admin-01"

    test_ids = [emp_id, mgr_id, other_mgr_id, hr_exec_id, hr_head_id, admin_id]
    await users_col.delete_many({"id": {"$in": test_ids}})
    await attendance_logs_col.delete_many({"user_id": {"$in": test_ids}, "date": today_str})

    emp_doc = {
        "id": emp_id,
        "name": "Gate Employee",
        "email": "gate_emp@test.com",
        "role": "employee",
        "rbac_role": "sales_executive",
        "user_type": "internal",
        "status": "active",
        "reports_to": mgr_id,
        "two_fa_enabled": True,
        "two_fa_required": True,
        "two_fa_secret": "JBSWY3DPEHPK3PXP",
        "totp_configured": True,
        "totp_verified_session": True,  # Legacy sticky session flag must NOT unlock without Punch In
    }
    mgr_doc = {
        "id": mgr_id,
        "name": "Reporting Manager",
        "email": "gate_mgr@test.com",
        "role": "manager",
        "rbac_role": "sales_manager",
        "user_type": "internal",
        "status": "active",
    }
    other_mgr_doc = {
        "id": other_mgr_id,
        "name": "Other Manager",
        "email": "gate_other_mgr@test.com",
        "role": "manager",
        "rbac_role": "sales_manager",
        "user_type": "internal",
        "status": "active",
    }
    hr_exec_doc = {
        "id": hr_exec_id,
        "name": "HR Exec",
        "email": "gate_hrexec@test.com",
        "role": "hr_executive",
        "rbac_role": "hr_executive",
        "user_type": "internal",
        "status": "active",
    }
    hr_head_doc = {
        "id": hr_head_id,
        "name": "HR Head",
        "email": "gate_hrhead@test.com",
        "role": "hr_head",
        "rbac_role": "hr_head",
        "user_type": "internal",
        "status": "active",
    }
    admin_doc = {
        "id": admin_id,
        "name": "Admin User",
        "email": "gate_admin@test.com",
        "role": "admin",
        "rbac_role": "admin",
        "user_type": "internal",
        "status": "active",
    }

    await users_col.insert_many([emp_doc, mgr_doc, other_mgr_doc, hr_exec_doc, hr_head_doc, admin_doc])

    try:
        # 1. Before Punch In: access is LOCKED, and MFA verification/setup is blocked (403)
        st1 = await get_totp_status(current_user=emp_doc)
        assert st1["requires_punch_in"] is True
        assert st1["is_shift_active"] is False
        assert st1["mfa_verified"] is False
        assert st1["can_self_reset_mfa"] is False

        with pytest.raises(HTTPException) as exc1:
            await verify_totp_code(VerifyCodePayload(code="123456"), current_user=emp_doc)
        assert exc1.value.status_code == 403

        with pytest.raises(HTTPException) as exc_setup:
            await get_totp_setup(current_user=emp_doc)
        assert exc_setup.value.status_code == 403

        # 2. Employee cannot self-reset MFA
        with pytest.raises(HTTPException) as exc_self:
            await reset_own_totp(current_user=emp_doc)
        assert exc_self.value.status_code == 403

        # 3. Simulate Punch In (mfa_verified starts False)
        await attendance_logs_col.insert_one({
            "id": "att-gate-01",
            "user_id": emp_id,
            "date": today_str,
            "punch_in_at": now_ist().isoformat(),
            "punch_out_at": None,
            "mfa_verified": False,
        })

        st2 = await get_totp_status(current_user=emp_doc)
        assert st2["is_shift_active"] is True
        assert st2["mfa_verified"] is False  # Still locked until auth code is entered!

        # 4. Enter MFA auth code after Punch In -> Access UNLOCKED
        ver_res = await verify_totp_code(VerifyCodePayload(code="123456"), current_user=emp_doc)
        assert ver_res["mfa_verified"] is True

        st3 = await get_totp_status(current_user=emp_doc)
        assert st3["is_shift_active"] is True
        assert st3["mfa_verified"] is True

        # 5. Simulate Punch Out -> Access LOCKED again
        await attendance_logs_col.update_one(
            {"id": "att-gate-01"},
            {"$set": {"punch_out_at": now_ist().isoformat(), "mfa_verified": False}},
        )
        st4 = await get_totp_status(current_user=emp_doc)
        assert st4["is_shift_active"] is False
        assert st4["mfa_verified"] is False

        # 6. Only HR Head, Admin, and Reporting Manager of that employee can change MFA
        with pytest.raises(HTTPException) as exc_other_mgr:
            await manage_employee_mfa(
                emp_id,
                ManageEmployeeMfaPayload(action="disable"),
                current_user=other_mgr_doc,
            )
        assert exc_other_mgr.value.status_code == 403

        with pytest.raises(HTTPException) as exc_hr_exec:
            await manage_employee_mfa(
                emp_id,
                ManageEmployeeMfaPayload(action="disable"),
                current_user=hr_exec_doc,
            )
        assert exc_hr_exec.value.status_code == 403

        # Reporting manager sees only direct reports and can disable/enable/reset MFA
        mgr_list = await list_manageable_mfa_employees(current_user=mgr_doc)
        assert mgr_list["scope"] == "direct_reports"
        assert any(e["id"] == emp_id for e in mgr_list["employees"])

        res_mgr = await manage_employee_mfa(
            emp_id,
            ManageEmployeeMfaPayload(action="disable"),
            current_user=mgr_doc,
        )
        assert res_mgr["success"] is True and res_mgr["mfa_enabled"] is False

        # HR Head & Admin can re-enable and reset QR
        res_hr = await manage_employee_mfa(
            emp_id,
            ManageEmployeeMfaPayload(action="enable"),
            current_user=hr_head_doc,
        )
        assert res_hr["success"] is True and res_hr["mfa_enabled"] is True

        res_admin = await manage_employee_mfa(
            emp_id,
            ManageEmployeeMfaPayload(action="reset"),
            current_user=admin_doc,
        )
        assert res_admin["success"] is True and res_admin["totp_configured"] is False
    finally:
        await users_col.delete_many({"id": {"$in": test_ids}})
        await attendance_logs_col.delete_many({"user_id": {"$in": test_ids}, "date": today_str})
