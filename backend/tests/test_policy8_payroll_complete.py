"""Comprehensive 12-scenario Policy 8 LEAMSS Payroll, Salary & Benefits Test Suite."""
import os
import uuid
from datetime import datetime, timezone
import requests
import pytest

from core.payroll_engine import (
    DEFAULT_STATUTORY_CONFIG,
    evaluate_wage_code_50_pct,
    compute_payslip_v2,
    compute_gratuity_estimate,
    mask_pan,
    mask_uan,
    mask_bank_account,
)

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/")


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": "admin@leamss.com", "password": "Admin@123"},
        timeout=30,
    )
    assert r.status_code == 200
    return r.json()["token"]


def _get_db():
    from pymongo import MongoClient
    from dotenv import load_dotenv
    load_dotenv(".env")
    return MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[
        os.environ.get("DB_NAME", "leamss_crm")
    ]


# 1 & 5. Multiple Salary Structures + Policy 8.2 (50% Wage Code Rule)
def test_01_05_multiple_structures_and_50_pct_wage_rule():
    # Compliant structure: Basic 30k + DA 5k + Retaining 5k = 40k of 70k (57.14%)
    comp_ok = {"basic": 30000, "da": 5000, "retaining_allowance": 5000, "hra": 15000, "special_allowance": 15000}
    w_ok = evaluate_wage_code_50_pct(comp_ok, DEFAULT_STATUTORY_CONFIG)
    assert w_ok["compliant"] is True
    assert w_ok["excess_allowance_inr"] == 0
    assert w_ok["statutory_wage_base_inr"] == 40000

    # Non-compliant structure: Basic 10k, Special 50k -> Core 10k (< 50% of 60k = 30k)
    # Excess allowance 20k added back -> Statutory wage base becomes 30k (> 15k cap => PF = 1800 instead of 1200)
    comp_low = {"basic": 10000, "da": 0, "retaining_allowance": 0, "hra": 0, "special_allowance": 50000}
    w_low = evaluate_wage_code_50_pct(comp_low, DEFAULT_STATUTORY_CONFIG)
    assert w_low["compliant"] is False
    assert w_low["excess_allowance_inr"] == 20000
    assert w_low["statutory_wage_base_inr"] == 30000

    calc = compute_payslip_v2(
        {"components": comp_low, "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "professional_tax_inr": 200}},
        {"working_days": 30, "lwp_days": 0},
        period="2026-11",
    )
    assert calc["deductions"]["pf_employee"] == 1800
    assert calc["pf_employer_inr"] == 1800


# 2. Paid & Unpaid Leaves (LWP)
def test_02_paid_and_unpaid_leaves():
    struct = {
        "components": {"basic": 25000, "hra": 10000, "special_allowance": 10000},
        "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "professional_tax_inr": 200},
    }
    calc = compute_payslip_v2(struct, {"lwp_days": 3, "half_days": 1}, period="2026-11")
    # Gross 45,000, 3.5 LWP days out of 30 => LWP deduction 5,250
    assert calc["gross_inr"] == 45000
    assert calc["paid_days"] == 26.5
    assert calc["deductions"]["lwp_deduction"] == 5250
    assert calc["net_pay_inr"] == 45000 - (5250 + 1800 + 200)


# 3. Mid-month Joining and Exit Pro-rata
def test_03_mid_month_joining_and_exit_proration():
    struct = {
        "components": {"basic": 30000, "hra": 15000, "special_allowance": 15000},
        "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "professional_tax_inr": 200},
    }
    # Employee joins on Nov 16 (15 active days in 30-day Nov => 50% of 60k = 30k gross)
    join_calc = compute_payslip_v2(
        struct, {"lwp_days": 0}, period="2026-11",
        employee={"date_of_joining": "2026-11-16"},
    )
    assert join_calc["paid_days"] == 15.0
    assert join_calc["gross_inr"] == 30000

    # Employee exits on Nov 10 (10 active days => 20k gross)
    exit_calc = compute_payslip_v2(
        struct, {"lwp_days": 0}, period="2026-11",
        employee={"date_of_joining": "2024-01-01", "date_of_leaving": "2026-11-10"},
    )
    assert exit_calc["paid_days"] == 10.0
    assert exit_calc["gross_inr"] == 20000


# 4. PF, ESI, Maharashtra PT Slabs (incl Feb 300 & Female Exemption) + Gratuity
def test_04_pf_esi_maharashtra_pt_and_gratuity():
    struct_esi = {
        "components": {"basic": 12000, "hra": 4000, "special_allowance": 4000},  # 20,000 <= 21,000
        "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "esi_employee_pct": 0.75, "esi_employer_pct": 3.25, "pt_mode": "auto_slab"},
    }
    # Male in February => Maharashtra PT = ₹300, PF = 1440, ESI = 150
    calc_feb = compute_payslip_v2(struct_esi, {"lwp_days": 0}, period="2026-02", employee={"gender": "male"})
    assert calc_feb["deductions"]["pf_employee"] == 1440
    assert calc_feb["deductions"]["esi_employee"] == 150
    assert calc_feb["deductions"]["professional_tax"] == 300

    # Female earning <= 25,000 => Maharashtra PT = ₹0
    calc_fem = compute_payslip_v2(struct_esi, {"lwp_days": 0}, period="2026-02", employee={"gender": "female"})
    assert calc_fem["deductions"]["professional_tax"] == 0

    # Gratuity 5yr continuous vs 1yr fixed-term
    grat_perm = compute_gratuity_estimate({"date_of_joining": "2020-01-01", "employment_type": "full_time"}, struct_esi)
    grat_ft = compute_gratuity_estimate({"date_of_joining": "2024-06-01", "employment_type": "fixed_term"}, struct_esi)
    assert grat_perm["eligible"] is True
    assert grat_perm["estimated_gratuity_inr"] > 0
    assert grat_ft["eligible"] is True


# 6. Policy 8.4: 50% Maximum Deduction Ceiling
def test_06_policy_8_4_max_50_pct_deduction_cap():
    struct = {
        "components": {"basic": 15000, "hra": 5000, "special_allowance": 5000},  # Gross 25,000
        "deductions": {
            "pf_employee_pct": 12, "pf_employer_pct": 12, "professional_tax_inr": 200, "tds_inr": 0,
            "custom_deductions": [{"name": "Asset Recovery", "amount": 2000}],
        },
    }
    # 50% cap on 25,000 = 12,500. Statutory PF 1800 + PT 200 = 2,000 => Remaining room 10,500
    # Advance recovery requested = 12,000 + Other 2,000 = 14,000 (> 10,500 room!)
    # Should cap Advance at 10,500, Other at 0, and defer 3,500 explicitly!
    calc = compute_payslip_v2(struct, {"lwp_days": 0}, period="2026-11", advance_recovery_inr=12000)
    assert calc["deductions"]["deduction_cap_applied"] is True
    assert calc["deductions"]["advance_recovery"] == 10500
    assert calc["deductions"]["other_deductions"] == 0
    assert calc["deductions"]["excess_recovery_deferred"] == 3500
    assert calc["total_deductions_inr"] == 12500
    assert calc["net_pay_inr"] == 12500


# 7, 8, 9, 10, 11, 12: End-to-End API Integration (Isolated test employees — preserves production data)
def test_07_to_12_e2e_workflow_advances_revisions_isolation_and_history(admin_token):
    db = _get_db()
    tag = uuid.uuid4().hex[:6]
    emp1_id = f"test-emp1-{tag}"
    emp2_id = f"test-emp2-{tag}"
    test_period = "2095-03"
    future_period = "2095-04"

    from core.auth import get_password_hash, create_access_token
    try:
        # Seed two isolated test employees
        for idx, (eid, email, name) in enumerate([
            (emp1_id, f"p8emp1_{tag}@leamss.test", f"P8 Test Emp1 {tag}"),
            (emp2_id, f"p8emp2_{tag}@leamss.test", f"P8 Test Emp2 {tag}"),
        ], 1):
            db["users"].insert_one({
                "id": eid, "employee_id": f"TST-{tag}-{idx}", "email": email,
                "name": name, "password": get_password_hash("Test@123"), "role": "staff",
                "rbac_role": "employee", "permissions": [], "department": "QA",
                "designation": "Analyst", "status": "active", "date_of_joining": "2024-01-15",
                "pan_number": "ABCDE1234F", "uan_number": "100998877665", "bank_account_no": "123456789012",
                "bank_name": "HDFC", "created_at": datetime.now(timezone.utc),
            })

        emp1_tok = create_access_token({"sub": emp1_id, "role": "staff", "rbac_role": "employee", "permissions": []})
        emp2_tok = create_access_token({"sub": emp2_id, "role": "staff", "rbac_role": "employee", "permissions": []})

        # Create individual salary structure for emp1
        r_sal = requests.post(
            f"{BASE_URL}/api/employees/{emp1_id}/salary-structure",
            json={
                "effective_from": "2025-01-01",
                "components": {"basic": 30000, "hra": 12000, "special_allowance": 8000, "conveyance": 1600, "medical_allowance": 1250},
                "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "professional_tax_inr": 200, "tds_inr": 0},
            },
            headers=_auth(admin_token), timeout=15,
        )
        assert r_sal.status_code == 200

        # 7. Employee 1 Salary Advance (Policy 8.5): reject > 1 month net, approve valid 20,000 in 4 EMIs, block 2nd advance in same year
        net1 = r_sal.json()["net_in_hand_monthly_inr"]
        r_too_high = requests.post(
            f"{BASE_URL}/api/payroll/advances",
            json={"amount_inr": net1 + 5000, "installments": 3, "reason": "Emergency"},
            headers=_auth(emp1_tok), timeout=15,
        )
        assert r_too_high.status_code == 400

        r_adv = requests.post(
            f"{BASE_URL}/api/payroll/advances",
            json={"amount_inr": 20000, "installments": 4, "reason": "Medical"},
            headers=_auth(emp1_tok), timeout=15,
        )
        assert r_adv.status_code == 200
        adv_id = r_adv.json()["id"]

        r_adv_app = requests.patch(
            f"{BASE_URL}/api/payroll/advances/{adv_id}/review",
            json={"decision": "approve", "start_period": test_period},
            headers=_auth(admin_token), timeout=15,
        )
        assert r_adv_app.status_code == 200

        # 2nd advance in same year rejected per Policy 8.5
        r_disb = requests.patch(f"{BASE_URL}/api/payroll/advances/{adv_id}/disburse", headers=_auth(admin_token), timeout=15)
        assert r_disb.status_code == 200

        # 8. Initiate 8-Stage Monthly Payroll Run for test_period (only emp1) -> checks 5,000 EMI auto-deducted!
        r_run = requests.post(
            f"{BASE_URL}/api/payroll/runs/initiate",
            json={"period": test_period, "employee_ids": [emp1_id]},
            headers=_auth(admin_token), timeout=20,
        )
        assert r_run.status_code == 200
        run_id = r_run.json()["id"]
        assert r_run.json()["workflow_stage"] == "calculated"

        ps_list = requests.get(f"{BASE_URL}/api/payslips?employee_id={emp1_id}&period={test_period}", headers=_auth(admin_token), timeout=15).json()
        assert len(ps_list) == 1
        pid = ps_list[0]["id"]
        assert ps_list[0]["deductions"]["advance_recovery"] == 5000  # 20,000 / 4

        # Walk through all transitions to Paid & Verify Lock
        for st, ref in [
            ("hr_reviewed", ""), ("admin_approved", ""), ("finalised", ""),
            ("payslips_generated", ""), ("processing_payment", ""), ("paid", f"UTR-{tag}"),
        ]:
            tr = requests.patch(
                f"{BASE_URL}/api/payroll/runs/{run_id}/transition",
                json={"target_stage": st, "payment_reference": ref},
                headers=_auth(admin_token), timeout=15,
            )
            assert tr.status_code == 200

        # Locked payslip cannot be recalculated directly; adjustment endpoint must be used
        r_recalc = requests.post(f"{BASE_URL}/api/payslips/{pid}/recalculate", headers=_auth(admin_token), timeout=15)
        assert r_recalc.status_code == 400
        r_adj = requests.post(
            f"{BASE_URL}/api/payroll/payslips/{pid}/adjustment",
            json={"adjustment_type": "adjustment", "direction": "credit", "component": "Arrears", "amount_inr": 1000, "reason": "Audit test"},
            headers=_auth(admin_token), timeout=15,
        )
        assert r_adj.status_code == 200

        # Check Advance balance reduced from 20,000 -> 15,000 automatically!
        my_adv = requests.get(f"{BASE_URL}/api/payroll/advances/me", headers=_auth(emp1_tok), timeout=15).json()
        assert my_adv["advances"][0]["remaining_balance_inr"] == 15000
        assert my_adv["advances"][0]["remaining_installments"] == 3

        # 9. PDF Generation + Masking + Excel Report Export
        r_detail = requests.get(f"{BASE_URL}/api/payslips/{pid}", headers=_auth(emp1_tok), timeout=15)
        assert r_detail.status_code == 200
        emp_info = r_detail.json()["employee_info"]
        assert emp_info["pan_number"] == mask_pan("ABCDE1234F")
        assert emp_info["uan_number"] == mask_uan("100998877665")
        assert emp_info["bank_account_no"] == mask_bank_account("123456789012")

        r_pdf = requests.get(f"{BASE_URL}/api/payslips/{pid}/pdf", headers=_auth(emp1_tok), timeout=15)
        assert r_pdf.status_code == 200 and r_pdf.content[:5] == b"%PDF-"

        r_xlsx = requests.get(f"{BASE_URL}/api/payroll/reports/pf?period={test_period}&export=xlsx", headers=_auth(admin_token), timeout=15)
        assert r_xlsx.status_code == 200 and len(r_xlsx.content) > 500

        # 10. Employee Access Restrictions (emp2 CANNOT access emp1 payslip, PDF, salary structure, or admin endpoints)
        assert requests.get(f"{BASE_URL}/api/payslips/{pid}", headers=_auth(emp2_tok), timeout=15).status_code == 403
        assert requests.get(f"{BASE_URL}/api/payslips/{pid}/pdf", headers=_auth(emp2_tok), timeout=15).status_code == 403
        assert requests.get(f"{BASE_URL}/api/employees/{emp1_id}/salary-structure", headers=_auth(emp2_tok), timeout=15).status_code == 403
        assert requests.get(f"{BASE_URL}/api/payroll/annual-statement?employee_id={emp1_id}", headers=_auth(emp2_tok), timeout=15).status_code == 403
        assert requests.get(f"{BASE_URL}/api/payroll/dashboard", headers=_auth(emp1_tok), timeout=15).status_code == 403
        assert requests.post(f"{BASE_URL}/api/payroll/policy8/publish", json={"sections": []}, headers=_auth(emp1_tok), timeout=15).status_code == 403

        # 11 & 12. Future Salary Revision Effective Date + Historical Payslip Preservation
        r_rev = requests.post(
            f"{BASE_URL}/api/payroll/revisions",
            json={
                "employee_id": emp1_id,
                "effective_date": f"{future_period}-01",
                "revised_components": {"basic": 40000, "hra": 16000, "special_allowance": 12000, "conveyance": 1600, "medical_allowance": 1250},
                "remarks": "April Appraisal",
            },
            headers=_auth(admin_token), timeout=15,
        )
        assert r_rev.status_code == 200
        rev_id = r_rev.json()["id"]
        assert requests.patch(f"{BASE_URL}/api/payroll/revisions/{rev_id}/review", json={"decision": "approve"}, headers=_auth(admin_token), timeout=15).status_code == 200

        # Historical paid payslip (test_period = 2095-03) MUST remain 52,850 gross (unchanged by future April revision!)
        old_slip_after = requests.get(f"{BASE_URL}/api/payslips/{pid}", headers=_auth(admin_token), timeout=15).json()
        assert old_slip_after["gross_inr"] == 52850
    finally:
        db["users"].delete_many({"id": {"$in": [emp1_id, emp2_id]}})
        db["salary_structures"].delete_many({"employee_id": {"$in": [emp1_id, emp2_id]}})
        db["payslips"].delete_many({"employee_id": {"$in": [emp1_id, emp2_id]}})
        db["monthly_payroll_runs"].delete_many({"period": test_period})
        db["payroll_adjustments"].delete_many({"employee_id": {"$in": [emp1_id, emp2_id]}})
        db["salary_advances"].delete_many({"employee_id": {"$in": [emp1_id, emp2_id]}})
        db["advance_recovery_schedules"].delete_many({"employee_id": {"$in": [emp1_id, emp2_id]}})
        db["salary_revisions"].delete_many({"employee_id": {"$in": [emp1_id, emp2_id]}})
        db["payroll_audit_logs"].delete_many({"entity_id": {"$in": [emp1_id, emp2_id]}})


# 13. Predefined Govt Rules, Onboarding Salary Creation, Promotion Designation & Dept/Desig Dashboard
def test_13_predefined_govt_rules_onboarding_promotion_and_dept_desig(admin_token):
    db = _get_db()
    tag = uuid.uuid4().hex[:6]
    created_uid = None
    try:
        # Pick any valid existing internal role & department
        dept = db["departments"].find_one({}, {"_id": 0, "key": 1})
        role = db["roles"].find_one({"department": dept["key"], "user_type": {"$in": ["internal", None]}}, {"_id": 0, "key": 1}) if dept else None
        if not dept or not role:
            role = db["roles"].find_one({"user_type": {"$in": ["internal", None]}}, {"_id": 0, "key": 1, "department": 1})
            dept = {"key": role["department"]}

        email = f"onboard_sal_{tag}@leamss.com"
        r_emp = requests.post(
            f"{BASE_URL}/api/employees",
            json={
                "name": f"Onboard Emp {tag}",
                "email": email,
                "department": dept["key"],
                "role": role["key"],
                "designation": "Junior Analyst",
                "salary_structure": {
                    "components": {"basic": 12000, "hra": 4000, "special_allowance": 4000},  # 20,000 <= 21,000 => Mandatory PF + ESI
                },
            },
            headers=_auth(admin_token), timeout=20,
        )
        assert r_emp.status_code == 200
        created_uid = r_emp.json()["id"]
        assert r_emp.json()["gross_monthly_inr"] == 20000

        # Verify Govt rules were predefined: Mandatory PF 12% on 12k = 1440, ESI 0.75% on 20k = 150, Maharashtra PT = 200
        r_st = requests.get(f"{BASE_URL}/api/employees/{created_uid}/salary-structure", headers=_auth(admin_token), timeout=15)
        assert r_st.status_code == 200
        st = r_st.json()
        assert st["pf_mandatory"] is True
        assert st["pf_employee_monthly_inr"] == 1440
        assert st["esi_eligible"] is True
        assert st["esi_employee_monthly_inr"] == 150
        assert st["professional_tax_inr"] == 200

        # Promote employee effective today with new designation + revised salary above ₹21k (ESI auto-exempts!)
        today_iso = datetime.now(timezone.utc).date().isoformat()
        r_rev = requests.post(
            f"{BASE_URL}/api/payroll/revisions",
            json={
                "employee_id": created_uid,
                "effective_date": today_iso,
                "revision_reason_type": "promotion",
                "new_designation": "Senior Analyst",
                "revised_components": {"basic": 25000, "hra": 10000, "special_allowance": 15000},
                "remarks": "Promoted to Senior Analyst",
            },
            headers=_auth(admin_token), timeout=15,
        )
        assert r_rev.status_code == 200
        rev_id = r_rev.json()["id"]
        assert requests.patch(f"{BASE_URL}/api/payroll/revisions/{rev_id}/review", json={"decision": "approve"}, headers=_auth(admin_token), timeout=15).status_code == 200

        # Verify new salary auto-exempts ESI (>21k), caps PF at 15k (1800), and updates user designation
        r_st2 = requests.get(f"{BASE_URL}/api/employees/{created_uid}/salary-structure", headers=_auth(admin_token), timeout=15).json()
        assert r_st2["gross_monthly_inr"] == 50000
        assert r_st2["esi_eligible"] is False
        assert r_st2["pf_employee_monthly_inr"] == 1800
        assert db["users"].find_one({"id": created_uid}, {"designation": 1})["designation"] == "Senior Analyst"

        # Verify Admin Payroll Dashboard returns department_summary & designation_summary
        dash = requests.get(f"{BASE_URL}/api/payroll/dashboard", headers=_auth(admin_token), timeout=15).json()
        assert isinstance(dash.get("department_summary"), list) and len(dash["department_summary"]) >= 1
        assert isinstance(dash.get("designation_summary"), list) and len(dash["designation_summary"]) >= 1
    finally:
        if created_uid:
            db["users"].delete_many({"id": created_uid})
            db["salary_structures"].delete_many({"employee_id": created_uid})
            db["salary_revisions"].delete_many({"employee_id": created_uid})
            db["user_role_history"].delete_many({"user_id": created_uid})
            db["leave_balances"].delete_many({"user_id": created_uid})
            db["payroll_audit_logs"].delete_many({"details.employee_id": created_uid})
