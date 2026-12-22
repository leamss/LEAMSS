"""Tests for accurate salary, statutory deduction, LWP, auto-TDS, custom deduction, and reimbursement calculations."""
import os
import uuid
import requests
import pytest

from routers.payroll import _compute_payslip, _compute_structure_summary, _calculate_annual_tds_new_regime

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/")


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": "admin@leamss.com", "password": "Admin@123"},
        timeout=30,
    )
    assert r.status_code == 200
    return r.json()["token"]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_lwp_deduction_prorates_full_fixed_gross_and_fractional_days():
    structure = {
        "components": {"basic": 30000, "hra": 12000, "special_allowance": 8000, "conveyance": 0, "medical_allowance": 0, "lta": 0},
        "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "pf_wage_cap": True, "professional_tax_inr": 200, "tds_inr": 0},
    }
    # 30-day period (2026-11), 3.0 LWP days + 1 half-day = 3.5 effective LWP days
    # Fixed gross = 50,000 => LWP = round(50000 * 3.5 / 30) = 5833
    # Earned basic = round(30000 * 26.5 / 30) = 26500 (> 15000 cap -> PF = 1800)
    calc = _compute_payslip(structure, {"lwp_days": 3, "half_days": 1}, 0, 0, period="2026-11")
    assert calc["gross_inr"] == 50000
    assert calc["deductions"]["lwp_deduction"] == 5833
    assert calc["deductions"]["pf_employee"] == 1800
    assert calc["deductions"]["professional_tax"] == 200
    assert calc["total_deductions_inr"] == 5833 + 1800 + 200
    assert calc["net_pay_inr"] == 50000 - (5833 + 1800 + 200)


def test_lwp_prorates_pf_when_earned_basic_drops_below_cap():
    structure = {
        "components": {"basic": 15000, "hra": 3000, "special_allowance": 2000},
        "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "pf_wage_cap": True, "esi_employee_pct": 0.75, "esi_employer_pct": 3.25, "professional_tax_inr": 200},
    }
    # Gross = 20,000 <= 21,000 => ESI applies! 3 LWP days in 30-day month: paid = 27/30 = 90%
    # Earned gross = 18,000; earned basic = 13,500 (< 15k cap => PF = 12% of 13,500 = 1,620)
    # ESI emp = 0.75% of 18,000 = 135; ESI employer = 3.25% of 18,000 = 585
    calc = _compute_payslip(structure, {"lwp_days": 3, "half_days": 0}, 0, 0, period="2026-11")
    assert calc["deductions"]["lwp_deduction"] == 2000
    assert calc["deductions"]["pf_employee"] == 1620
    assert calc["pf_employer_inr"] == 1620
    assert calc["deductions"]["esi_employee"] == 135
    assert calc["esi_employer_inr"] == 585
    assert calc["deductions"]["professional_tax"] == 200
    assert calc["net_pay_inr"] == 20000 - (2000 + 1620 + 135 + 200)


def test_esi_boundary_inclusive_at_21000():
    comp = {"basic": 12000, "hra": 5000, "special_allowance": 4000}  # Gross = 21,000
    ded = {"pf_employee_pct": 12, "pf_employer_pct": 12, "esi_employee_pct": 0.75, "esi_employer_pct": 3.25, "professional_tax_inr": 200}
    summary = _compute_structure_summary(comp, ded)
    assert summary["gross_monthly_inr"] == 21000
    assert summary["esi_eligible"] is True
    assert summary["esi_employee_monthly_inr"] == round(21000 * 0.0075)
    assert summary["esi_employer_monthly_inr"] == round(21000 * 0.0325)
    assert summary["ctc_monthly_inr"] == 21000 + summary["pf_employer_monthly_inr"] + summary["esi_employer_monthly_inr"]


def test_full_month_lwp_skips_statutory_deductions_and_avoids_negative_net():
    structure = {
        "components": {"basic": 25000, "hra": 10000, "special_allowance": 5000},
        "deductions": {"pf_employee_pct": 12, "pf_employer_pct": 12, "professional_tax_inr": 200, "tds_inr": 1500},
    }
    calc = _compute_payslip(structure, {"lwp_days": 30}, 0, 0, period="2026-11")
    assert calc["deductions"]["lwp_deduction"] == 40000
    assert calc["deductions"]["pf_employee"] == 0
    assert calc["deductions"]["professional_tax"] == 0
    assert calc["deductions"]["tds"] == 0
    assert calc["net_pay_inr"] == 0


def test_new_regime_fy25_26_auto_tds_with_87a_rebate_and_cess():
    # Gross 12,75,000 - Std Ded 75,000 = 12,00,000 taxable -> Zero tax u/s 87A
    res_exempt = _calculate_annual_tds_new_regime(1_275_000)
    assert res_exempt["annual_tax_inr"] == 0
    assert res_exempt["monthly_tds_inr"] == 0

    # Gross 15,00,000 -> Taxable 14,25,000 -> Slab tax 93,750 + 4% cess 3,750 = 97,500/yr => 8,125/mo
    res_taxable = _calculate_annual_tds_new_regime(1_500_000)
    assert res_taxable["taxable_income_inr"] == 1_425_000
    assert res_taxable["slab_tax_inr"] == 93_750
    assert res_taxable["cess_inr"] == 3_750
    assert res_taxable["annual_tax_inr"] == 97_500
    assert res_taxable["monthly_tds_inr"] == 8_125


def test_custom_deductions_and_bonus_compute_cleanly():
    structure = {
        "components": {"basic": 30000, "hra": 12000, "special_allowance": 8000},
        "deductions": {
            "pf_employee_pct": 12,
            "pf_employer_pct": 12,
            "professional_tax_inr": 200,
            "tds_mode": "auto",
            "custom_deductions": [{"name": "Loan EMI", "amount": 2500}],
        },
    }
    calc = _compute_payslip(structure, {"lwp_days": 0}, bonus_inr=5000, reimbursements_inr=1200, period="2026-10")
    assert calc["gross_inr"] == 56200
    assert calc["deductions"]["pf_employee"] == 1800
    assert calc["deductions"]["professional_tax"] == 200
    assert calc["deductions"]["tds"] == 0
    assert calc["deductions"]["custom_total"] == 2500
    assert calc["deductions"]["custom_items"] == [{"name": "Loan EMI", "amount": 2500}]
    assert calc["net_pay_inr"] == 56200 - (1800 + 200 + 2500)


def test_live_calculate_ctc_endpoint_returns_deduction_breakdown(admin_token):
    r = requests.post(
        f"{BASE_URL}/api/salary-structures/calculate-ctc",
        json={
            "components": {"basic": 15000, "hra": 3000, "special_allowance": 2000},
            "deductions": {
                "pf_employee_pct": 12,
                "pf_employer_pct": 12,
                "esi_employee_pct": 0.75,
                "esi_employer_pct": 3.25,
                "pt_mode": "auto_slab",
                "tds_mode": "manual",
                "tds_inr": 0,
                "custom_deductions": [{"name": "Advance", "amount": 500}],
            },
        },
        headers=_auth(admin_token),
        timeout=15,
    )
    assert r.status_code == 200
    d = r.json()
    assert d["gross_monthly_inr"] == 20000
    assert d["esi_eligible"] is True
    assert d["pf_employee_monthly_inr"] == 1800
    assert d["esi_employee_monthly_inr"] == 150
    assert d["professional_tax_inr"] == 200
    assert d["custom_deductions_inr"] == 500
    assert d["total_deductions_monthly_inr"] == 2650
    assert d["net_in_hand_monthly_inr"] == 17350
    assert d["pf_employer_monthly_inr"] == 1800
    assert d["esi_employer_monthly_inr"] == 650
    assert d["ctc_monthly_inr"] == 22450


def test_live_payslip_generate_recalculate_and_pdf(admin_token):
    me = requests.get(f"{BASE_URL}/api/auth/me", headers=_auth(admin_token), timeout=15).json()
    emp_id = me["id"]
    test_period = "2099-01"

    gen = requests.post(
        f"{BASE_URL}/api/payslips/generate",
        json={
            "employee_ids": [emp_id],
            "period": test_period,
            "adjustments": {
                emp_id: {
                    "bonus_inr": 5000,
                    "lwp_days_override": 2.0,
                    "custom_deductions": [{"name": "Advance Recovery", "amount": 1500}],
                }
            },
        },
        headers=_auth(admin_token),
        timeout=15,
    )
    assert gen.status_code == 200
    data = gen.json()
    assert data["count"] == 1
    pid = data["created"][0]["payslip_id"]

    slip = requests.get(f"{BASE_URL}/api/payslips/{pid}", headers=_auth(admin_token), timeout=15).json()
    # 2099-01 has 31 days; usr-admin-01 active fixed gross = 98,850; bonus = 5,000 => gross_inr = 103,850
    assert slip["attendance_summary"]["working_days"] == 31
    assert slip["attendance_summary"]["lwp_days"] == 2.0
    assert slip["gross_inr"] == 103850
    expected_lwp = round(98850 * 2.0 / 31)
    assert slip["deductions"]["lwp_deduction"] == expected_lwp
    assert slip["deductions"]["pf_employee"] == 1800
    assert slip["deductions"]["professional_tax"] == 200
    assert slip["deductions"]["custom_total"] == 1500
    assert slip["total_deductions_inr"] == expected_lwp + 1800 + 200 + 1500
    assert slip["net_pay_inr"] == 103850 - slip["total_deductions_inr"]

    pdf = requests.get(f"{BASE_URL}/api/payslips/{pid}/pdf", headers=_auth(admin_token), timeout=15)
    assert pdf.status_code == 200
    assert pdf.content[:5] == b"%PDF-" and len(pdf.content) > 2000

    recalc = requests.post(f"{BASE_URL}/api/payslips/{pid}/recalculate", headers=_auth(admin_token), timeout=15)
    assert recalc.status_code == 200
    assert recalc.json()["attendance_summary"]["lwp_days"] == 0.0
    assert recalc.json()["deductions"]["lwp_deduction"] == 0

    # Clean up test payslip from MongoDB
    from pymongo import MongoClient
    from dotenv import load_dotenv
    load_dotenv(".env")
    db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "leamss_crm")]
    db["payslips"].delete_one({"id": pid})
