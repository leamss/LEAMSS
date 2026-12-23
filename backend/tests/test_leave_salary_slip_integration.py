"""End-to-end verification: Leaves (paid + LWP + emergency reversal) + Attendance ("complete", half-day, late 0.5 LWP) + Overtime -> Payslip & PDF."""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timezone

import httpx
import pytest

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from server import app
from core.auth import build_token_payload, create_access_token, get_password_hash
from core.database import (
    attendance_logs_col,
    leave_requests_col,
    lwp_records_col,
    overtime_requests_col,
    payslips_col,
    salary_structures_col,
    users_col,
)
from core.payroll_engine import generate_payslip_pdf_bytes
from routers.payroll import _collect_period_attendance_and_extras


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


def test_leaves_attendance_and_overtime_flow_into_payslip_and_pdf():
    loop = asyncio.new_event_loop()
    client = AsgiClient(app, loop)
    tag = uuid.uuid4().hex[:8]
    admin_id = f"test-ls-adm-{tag}"
    mgr_id = f"test-ls-mgr-{tag}"
    emp_id = f"test-ls-emp-{tag}"
    other_emp_id = f"test-ls-other-{tag}"
    period = "2026-11"  # 30 days
    now = datetime.now(timezone.utc)

    admin_doc = {
        "id": admin_id,
        "name": "Payroll Test Admin",
        "email": f"{admin_id}@test.leamss.local",
        "role": "admin",
        "rbac_role": "admin",
        "user_type": "internal",
        "status": "active",
        "permissions": ["*"],
        "created_at": now,
    }
    mgr_doc = {
        "id": mgr_id,
        "employee_id": f"LSM-{tag.upper()}",
        "name": "Team Manager",
        "email": f"{mgr_id}@test.leamss.local",
        "role": "case_manager",
        "rbac_role": "case_manager",
        "department": "it",
        "designation": "Engineering Manager",
        "user_type": "internal",
        "status": "active",
        "created_at": now,
    }
    emp_doc = {
        "id": emp_id,
        "employee_id": f"LS-{tag.upper()}",
        "name": "Leave Salary Employee",
        "email": f"{emp_id}@test.leamss.local",
        "password": get_password_hash("Emp@123"),
        "role": "staff",
        "rbac_role": "staff",
        "department": "it",
        "designation": "Engineer",
        "reports_to": mgr_id,
        "reporting_manager_id": mgr_id,
        "user_type": "internal",
        "status": "active",
        "date_of_joining": "2025-01-01",
        "created_at": now,
    }
    other_emp_doc = {
        "id": other_emp_id,
        "employee_id": f"LSO-{tag.upper()}",
        "name": "Other Team Employee",
        "email": f"{other_emp_id}@test.leamss.local",
        "role": "staff",
        "rbac_role": "staff",
        "department": "marketing",
        "designation": "Executive",
        "user_type": "internal",
        "status": "active",
        "date_of_joining": "2025-01-01",
        "created_at": now,
    }
    struct_doc = {
        "id": f"struct-{tag}",
        "employee_id": emp_id,
        "effective_from": "2025-01-01",
        "components": {"basic": 30000, "hra": 15000, "special_allowance": 15000},  # Gross 60,000 => 2,000/day in Nov
        "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "professional_tax_inr": 200, "tds_inr": 0, "tds_mode": "manual"},
        "status": "active",
        "created_at": now,
    }

    async def setup_db():
        await users_col.insert_many([admin_doc, mgr_doc, emp_doc, other_emp_doc])
        await salary_structures_col.insert_one(struct_doc)

        # Attendance logs: 2 completed normal days + 1 half_day
        await attendance_logs_col.insert_many([
            {"id": str(uuid.uuid4()), "user_id": emp_id, "date": "2026-11-02", "status": "complete"},
            {"id": str(uuid.uuid4()), "user_id": emp_id, "date": "2026-11-03", "status": "complete"},
            {"id": str(uuid.uuid4()), "user_id": emp_id, "date": "2026-11-04", "status": "half_day"},
        ])

        # Approved paid Casual Leave (2 days) -> no salary deduction
        await leave_requests_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": emp_id,
            "leave_type_key": "casual_leave",
            "leave_type_name": "Casual Leave",
            "from_date": "2026-11-05",
            "to_date": "2026-11-06",
            "counted_dates": ["2026-11-05", "2026-11-06"],
            "total_days": 2,
            "status": "approved",
        })

        # Approved Unpaid LWP Leave spanning month boundary: Nov 29-30 + Dec 1-2 -> ONLY 2 days in 2026-11
        await leave_requests_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": emp_id,
            "leave_type_key": "lwp",
            "leave_type_name": "Leave Without Pay (LWP)",
            "from_date": "2026-11-29",
            "to_date": "2026-12-02",
            "counted_dates": ["2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02"],
            "total_days": 4,
            "status": "approved",
        })

        # Late arrival excess 0.5d unpaid LWP record + 1 reversed emergency LWP record (must NOT be deducted!)
        await lwp_records_col.insert_many([
            {
                "id": str(uuid.uuid4()),
                "user_id": emp_id,
                "date": "2026-11-10",
                "days": 0.5,
                "deduction_type": "late_excess_unpaid_absence",
                "regularization_status": "pending",
            },
            {
                "id": str(uuid.uuid4()),
                "user_id": emp_id,
                "date": "2026-11-12",
                "days": 1.0,
                "regularization_status": "approved_emergency",
            },
        ])

        # Approved double-pay overtime
        await overtime_requests_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": emp_id,
            "date": "2026-11-03",
            "status": "approved",
            "compensation_type": "double_pay",
            "payable_overtime_hours": 2.0,
            "overtime_amount_inr": 1000,
        })

    async def cleanup_db():
        await users_col.delete_many({"id": {"$in": [admin_id, mgr_id, emp_id, other_emp_id]}})
        await salary_structures_col.delete_many({"employee_id": emp_id})
        await attendance_logs_col.delete_many({"user_id": emp_id})
        await leave_requests_col.delete_many({"user_id": emp_id})
        await lwp_records_col.delete_many({"user_id": emp_id})
        await overtime_requests_col.delete_many({"user_id": emp_id})
        await payslips_col.delete_many({"employee_id": {"$in": [emp_id, other_emp_id]}})

    loop.run_until_complete(setup_db())
    try:
        summary, _, _ = loop.run_until_complete(_collect_period_attendance_and_extras(emp_id, period))
        assert summary["present_days"] == 2
        assert summary["paid_leave_days"] == 2
        assert summary["unpaid_leave_days"] == 2.0
        assert summary["late_lwp_days"] == 0.5
        assert summary["lwp_days"] == 2.5  # 2.0 LWP leave + 0.5 late LWP (emergency 1.0 excluded!)
        assert summary["half_days"] == 1    # +0.5 => total effective unpaid = 3.0 days
        assert summary["ot_hours"] == 2.0
        assert summary["approved_overtime_inr"] == 1000

        adm_headers = {"Authorization": f"Bearer {create_access_token(build_token_payload(admin_doc))}"}
        gen = client.post(
            "/api/payslips/generate",
            json={"employee_ids": [emp_id], "period": period},
            headers=adm_headers,
        )
        assert gen.status_code == 200, gen.text
        data = gen.json()
        assert data["count"] == 1
        ps_id = data["created"][0]["payslip_id"]

        ps = loop.run_until_complete(payslips_col.find_one({"id": ps_id}, {"_id": 0}))
        assert ps is not None
        assert ps["paid_days"] == 27.0  # 30 - (2.5 LWP + 0.5 half_day)
        assert ps["earnings"]["overtime"] == 1000
        assert ps["gross_inr"] == 61000
        assert ps["deductions"]["lwp_deduction"] == 6000  # 3.0 days * 2,000/day

        pdf_bytes = generate_payslip_pdf_bytes(ps, emp_doc)
        assert pdf_bytes.startswith(b"%PDF") and len(pdf_bytes) > 1500

        # Visibility + Department & Designation checks:
        emp_headers = {"Authorization": f"Bearer {create_access_token(build_token_payload(emp_doc))}"}
        mgr_headers = {"Authorization": f"Bearer {create_access_token(build_token_payload(mgr_doc))}"}
        other_headers = {"Authorization": f"Bearer {create_access_token(build_token_payload(other_emp_doc))}"}

        # 1) Employee sees self payslip; blocked from /payroll/dashboard and other employee's payslip
        emp_slips = client.get("/api/payslips", headers=emp_headers)
        assert emp_slips.status_code == 200 and len(emp_slips.json()) == 1
        assert client.get(f"/api/payslips/{ps_id}", headers=other_headers).status_code == 403
        assert client.get("/api/payroll/dashboard", headers=other_headers).status_code == 403

        # 2) Reporting manager sees direct report's payslip & dept/designation breakdown, but NOT unrelated dept employee
        mgr_slips = client.get("/api/payslips?department=it&designation=Engineer", headers=mgr_headers)
        assert mgr_slips.status_code == 200 and any(x["id"] == ps_id for x in mgr_slips.json())
        mgr_dash = client.get(f"/api/payroll/dashboard?period={period}", headers=mgr_headers)
        assert mgr_dash.status_code == 200
        assert any(d["key"] == "it" for d in mgr_dash.json()["department_summary"])
        assert any(g["key"] == "Engineer" for g in mgr_dash.json()["designation_summary"])

        # 3) Attendance dashboard department + designation filtering for Admin & Reporting Manager
        att_mgr = client.get(
            "/api/attendance/admin/policy6-dashboard?start_date=2026-11-02&end_date=2026-11-04&department=it&designation=Engineer",
            headers=mgr_headers,
        )
        assert att_mgr.status_code == 200
        att_data = att_mgr.json()
        assert any(r["user_id"] == emp_id and r["designation"] == "Engineer" for r in att_data["records"])
        assert all(r["user_id"] != other_emp_id for r in att_data["records"])
        assert "Engineer" in att_data["filters_meta"]["designations"]

        att_adm = client.get(
            "/api/attendance/admin/policy6-dashboard?start_date=2026-11-02&end_date=2026-11-04",
            headers=adm_headers,
        )
        assert att_adm.status_code == 200
        assert len(att_adm.json()["department_summary"]) >= 1
        assert len(att_adm.json()["designation_summary"]) >= 1
    finally:
        loop.run_until_complete(cleanup_db())
        loop.close()
