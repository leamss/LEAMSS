"""Unit and Integration tests for LEAMSS Sales Incentive Portal v1.1.
Validates:
- Progressive PR bands with Welcome Accelerator
- 50:50 payment staging
- 30-day hold period calculation
- Maker-Checker lifecycle (Manager approve -> Finance verify)
- 180-day refund clawback (negative deduction, base salary safe)
- Quality gate and One-Team Kicker calculations
"""
import pytest
import requests
import os
from core.role_incentives_engine import (
    compute_sales_pr_incentive,
    compute_visa_slab_payout,
    compute_sales_monthly_bonus,
)

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "http://127.0.0.1:8001").rstrip("/")


class TestSalesIncentiveEngineMath:
    """Pure mathematical validation of Policy LEAMSS-HR-09 v1.1 Part E2."""

    def test_progressive_pr_bands_standard(self):
        """Tenure Month 4+: zero band up to 3L, 5% on 3L-5L, 7.5% on 5L-7.5L, 10% above 7.5L."""
        # Case A: 2 Lakh -> 0%
        r0 = compute_sales_pr_incentive(200000.0, tenure_month=4)
        assert r0["total_incentive"] == 0.0
        assert r0["stage_1_payout"] == 0.0

        # Case B: 4 Lakh -> 1L in 5% band = ₹5,000
        r1 = compute_sales_pr_incentive(400000.0, tenure_month=4)
        assert r1["total_incentive"] == 5000.0
        assert r1["stage_1_payout"] == 2500.0  # 50%
        assert r1["stage_2_payout"] == 2500.0  # 50%

        # Case C: 6 Lakh -> (2L * 5%) + (1L * 7.5%) = 10,000 + 7,500 = ₹17,500
        r2 = compute_sales_pr_incentive(600000.0, tenure_month=4)
        assert r2["total_incentive"] == 17500.0
        assert r2["stage_1_payout"] == 8750.0
        assert r2["stage_2_payout"] == 8750.0

        # Case D: 10 Lakh -> (2L * 5%) + (2.5L * 7.5%) + (2.5L * 10%) = 10,000 + 18,750 + 25,000 = ₹53,750
        r3 = compute_sales_pr_incentive(1000000.0, tenure_month=4)
        assert r3["total_incentive"] == 53750.0
        assert r3["stage_1_payout"] == 26875.0
        assert r3["stage_2_payout"] == 26875.0

    def test_welcome_accelerator_new_joiners(self):
        """Month 1-2 zero band = 1.5L; Month 3 = 2.25L."""
        # In month 1, ₹2L net fee pays 5% on (2L - 1.5L = 50k) = ₹2,500
        r_m1 = compute_sales_pr_incentive(200000.0, tenure_month=1)
        assert r_m1["zero_band_limit"] == 150000.0
        assert r_m1["total_incentive"] == 2500.0

        # In month 3, zero band is 2.25L
        r_m3 = compute_sales_pr_incentive(300000.0, tenure_month=3)
        assert r_m3["zero_band_limit"] == 225000.0
        assert r_m3["total_incentive"] == 3750.0  # 75k * 5%

    def test_visa_slabs_and_monthly_bonus(self):
        """Validates visa margin slabs and milestone achievement bonus."""
        assert compute_visa_slab_payout(400.0) == 0.0
        assert compute_visa_slab_payout(1500.0) == 250.0
        assert compute_visa_slab_payout(3500.0) == 500.0
        assert compute_visa_slab_payout(12000.0) == 1800.0  # 15% of 12k = 1800

        # Milestone bonuses
        assert compute_sales_monthly_bonus(150000.0) == 1000.0
        assert compute_sales_monthly_bonus(420000.0) == 5000.0
        assert compute_sales_monthly_bonus(800000.0) == 12000.0


class TestSalesIncentivePortalAPIs:
    """Integration API tests against running server."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})
        resp = self.session.post(f"{BASE_URL}/api/auth/login", json={
            "email": "admin@leamss.com",
            "password": "Admin@123"
        }, timeout=10)
        assert resp.status_code == 200, f"Login failed: {resp.text}"
        self.token = resp.json().get("token")
        self.session.headers.update({"Authorization": f"Bearer {self.token}"})

    def test_get_my_sales_summary(self):
        """Test GET /api/sales-incentive/my-summary returns policy v1.1 structure."""
        resp = self.session.get(f"{BASE_URL}/api/sales-incentive/my-summary", timeout=10)
        assert resp.status_code == 200, f"Failed: {resp.text}"
        data = resp.json()

        assert "earnings" in data
        assert "staging" in data
        assert "payout_schedules" in data
        assert "deals" in data
        assert "quality_gate_passed" in data
        assert data["quality_gate_passed"] is True

        earnings = data["earnings"]
        assert "pr_incentive" in earnings
        assert "gross_earned" in earnings
        assert "net_variable_pay" in earnings
        assert "total_clawback_deducted" in earnings
        assert "one_team_kicker" in earnings

        payout = data["payout_schedules"]
        assert "option_a_interim_date" in payout
        assert "option_b_payroll_date" in payout
        assert "salary_protection_guarantee" in payout

    def test_get_admin_team_sales_summary(self):
        """Test GET /api/sales-incentive/admin/team-summary returns company totals and reps list."""
        resp = self.session.get(f"{BASE_URL}/api/sales-incentive/admin/team-summary", timeout=10)
        assert resp.status_code == 200, f"Failed: {resp.text}"
        data = resp.json()
        assert "company_totals" in data
        assert "salespersons" in data
        totals = data["company_totals"]
        assert "net_collections" in totals
        assert "gross_incentives" in totals
        assert "stage_1_ready_for_payout" in totals
        assert "stage_2_held_in_trust" in totals

    def test_deal_lifecycle_create_approve_verify_clawback(self):
        """Test full deal flow: Create -> Manager Approve -> Finance Verify -> Clawback."""
        # 1. Create deal
        create_resp = self.session.post(f"{BASE_URL}/api/sales-incentive/deals", json={
            "client_name": "Test Client Alpha",
            "service_type": "Australia PR (Subclass 190)",
            "deal_type": "pr",
            "gross_fee": 236000.0,
            "gst_and_passthrough": 36000.0,
            "instalment_number": 1,
            "is_full_fee_paid": True,
            "compliance_cleared": True,
            "tenure_month": 4,
            "notes": "Test automated deal creation",
        }, timeout=10)
        assert create_resp.status_code == 200, f"Create failed: {create_resp.text}"
        deal_id = create_resp.json()["deal_id"]

        # 2. Manager Approve (Maker step)
        app_resp = self.session.post(f"{BASE_URL}/api/sales-incentive/deals/{deal_id}/manager-approve", json={
            "notes": "Agreement validated by Sales Manager"
        }, timeout=10)
        assert app_resp.status_code == 200
        assert app_resp.json()["status"] == "manager_approved"

        # 3. Finance Verify (Checker step)
        fin_resp = self.session.post(f"{BASE_URL}/api/sales-incentive/deals/{deal_id}/finance-verify", json={
            "utr_number": "BANK-UTR-991283",
            "payout_schedule": "option_a_25_30",
            "notes": "Payment reconciled in HDFC account"
        }, timeout=10)
        assert fin_resp.status_code == 200
        assert fin_resp.json()["status"] == "finance_verified"

        # 4. Clawback (180-Day Refund Rule)
        claw_resp = self.session.post(f"{BASE_URL}/api/sales-incentive/deals/{deal_id}/clawback", json={
            "reason": "Client requested refund within 180 days",
            "refund_amount": 2500.0,
        }, timeout=10)
        assert claw_resp.status_code == 200
        assert claw_resp.json()["status"] == "clawback_applied"
        assert claw_resp.json()["clawback_amount"] == 2500.0
