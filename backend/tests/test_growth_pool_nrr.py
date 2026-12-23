"""Unit & integration tests for Admin-controlled Quarterly Company Target (NRR) & Surplus Growth Pool."""

import uuid
from datetime import datetime, timezone
import pytest
from fastapi import HTTPException

from core.database import (
    db, growth_pools_col, incentive_calculations_col,
    sales_col, refunds_col, growth_pool_audit_col,
)
from core.growth_pool_engine import (
    compute_nrr_pool_budget,
    calculate_growth_pool_distribution,
)
from routers.growth_pool import (
    create_growth_pool,
    get_growth_pool_detail,
    get_policy_configuration,
    set_company_nrr_target,
    refresh_pool_live_nrr,
    transition_pool_workflow,
    compute_quarterly_live_nrr,
    update_pool_quarterly_expenses,
    update_recurring_monthly_overheads,
    auto_sync_all_open_nrr_pools,
    CreateGrowthPoolPayload,
    CompanyNrrTargetPayload,
    WorkflowTransitionPayload,
    PoolExpensesUpdatePayload,
    ExpenseLineItemPayload,
    RecurringOverheadsUpdatePayload,
    RecurringOverheadItemPayload,
)


def test_compute_nrr_pool_budget_math():
    """Verify surplus share formula and ₹0 gate below target."""
    # 1. Below target -> gated at ₹0
    below = compute_nrr_pool_budget(target_nrr=5_000_000, actual_nrr=4_200_000, pool_share_pct=10.0)
    assert below["nrr_gate_met"] is False
    assert below["surplus_nrr"] == 0.0
    assert below["shortfall_nrr"] == 800_000.0
    assert below["calculated_pool_amount"] == 0.0
    assert below["nrr_achievement_pct"] == 84.0

    # 2. Equal to target -> gated at ₹0 (no surplus)
    equal = compute_nrr_pool_budget(target_nrr=5_000_000, actual_nrr=5_000_000, pool_share_pct=10.0)
    assert equal["nrr_gate_met"] is False
    assert equal["surplus_nrr"] == 0.0
    assert equal["calculated_pool_amount"] == 0.0

    # 3. Above target -> 15% of ₹20,00,000 surplus = ₹3,00,000
    above = compute_nrr_pool_budget(target_nrr=5_000_000, actual_nrr=7_000_000, pool_share_pct=15.0)
    assert above["nrr_gate_met"] is True
    assert above["surplus_nrr"] == 2_000_000.0
    assert above["shortfall_nrr"] == 0.0
    assert above["calculated_pool_amount"] == 300_000.0
    assert above["nrr_achievement_pct"] == 140.0


def test_zero_pool_distribution_valid():
    """Verify engine handles ₹0 gated pool cleanly."""
    employees = [
        {"id": "e1", "name": "Alice", "department_key": "sales", "designation": "Sales Executive", "quarterly_kpi_score": 90, "eligible_days_factor": 1.0},
        {"id": "e2", "name": "Bob", "department_key": "it", "designation": "Senior Developer", "quarterly_kpi_score": 85, "eligible_days_factor": 0.9},
    ]
    res = calculate_growth_pool_distribution(total_pool_amount=0.0, employees_data=employees, policy_config={})
    assert res["total_growth_pool"] == 0.0
    assert res["total_distributed"] == 0.0
    assert res["validations"]["pool_split_valid"] is True
    assert all(e["final_incentive_amount"] == 0.0 for e in res["employees"])


@pytest.mark.asyncio
async def test_admin_only_nrr_target_live_collections_and_gate():
    """Verify Admin-only target setting, live Sales-Refunds NRR aggregation, surplus pool calc, and workflow gate."""
    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}
    hr_user = {"id": "usr-hrhead-01", "name": "HR Head", "role": "hr_head"}
    finance_user = {"id": "usr-fin-01", "name": "Finance Head", "role": "accounts_head"}
    emp_user = {"id": "usr-emp-99", "name": "Regular Staff", "role": "employee"}

    test_year = 2098
    test_quarter = 1
    pool_id = f"gp_q{test_quarter}_{test_year}"
    sale_id = f"test_sale_nrr_{uuid.uuid4().hex[:8]}"
    refund_id = f"test_ref_nrr_{uuid.uuid4().hex[:8]}"
    q_date = datetime(test_year, 2, 15, 10, 0, 0, tzinfo=timezone.utc)

    try:
        # Clean any leftover test docs
        await growth_pools_col.delete_many({"id": pool_id})
        await incentive_calculations_col.delete_many({"pool_id": pool_id})

        # 1. Insert live Q1 2098 sale (₹12,00,000) and processed refund (₹2,00,000) -> Live NRR = ₹10,00,000
        await sales_col.insert_one({
            "id": sale_id,
            "status": "approved",
            "fee_amount": 1200000.0,
            "amount_received": 1000000.0,
            "total_refunded": 200000.0,
            "payment_history": [{"amount": 1200000.0, "date": q_date.isoformat()}],
            "created_at": q_date,
        })
        await refunds_col.insert_one({
            "id": refund_id,
            "sale_id": sale_id,
            "status": "processed",
            "amount": 200000.0,
            "processed_at": q_date,
            "created_at": q_date,
        })

        live = await compute_quarterly_live_nrr(test_year, test_quarter)
        assert live["gross_collections"] >= 1200000.0
        assert live["refunds_deducted"] >= 200000.0
        assert live["live_actual_nrr"] == round(live["gross_collections"] - live["refunds_deducted"], 2)

        # 2. Non-Admin cannot create NRR Surplus pool
        with pytest.raises(HTTPException) as exc_hr_create:
            await create_growth_pool(
                CreateGrowthPoolPayload(
                    quarter=test_quarter,
                    financial_year=test_year,
                    pool_budget_mode="nrr_surplus",
                    company_target_nrr=1500000.0,
                    nrr_pool_share_pct=10.0,
                ),
                current_user=hr_user,
            )
        assert exc_hr_create.value.status_code == 403

        # 3. Admin creates NRR Surplus pool with Target ₹15,00,000 (above live ₹10,00,000 -> gated at ₹0)
        created = await create_growth_pool(
            CreateGrowthPoolPayload(
                quarter=test_quarter,
                financial_year=test_year,
                pool_budget_mode="nrr_surplus",
                company_target_nrr=1500000.0,
                nrr_pool_share_pct=10.0,
            ),
            current_user=admin_user,
        )
        assert created["status"] == "success"
        pool = created["pool"]
        assert pool["pool_budget_mode"] == "nrr_surplus"
        assert pool["total_pool_amount"] == 0.0
        assert pool["nrr_summary"]["nrr_gate_met"] is False

        # 4. HR Head & Employee cannot change Company NRR Target
        for non_admin in (hr_user, finance_user, emp_user):
            with pytest.raises(HTTPException) as exc_target:
                await set_company_nrr_target(
                    pool_id=pool_id,
                    payload=CompanyNrrTargetPayload(company_target_nrr=500000.0),
                    current_user=non_admin,
                )
            assert exc_target.value.status_code == 403

        # 5. Gated pool cannot be approved while Actual NRR <= Target NRR (pool == ₹0)
        await transition_pool_workflow(pool_id, WorkflowTransitionPayload(target_status="hr_reviewed"), current_user=hr_user)
        await transition_pool_workflow(pool_id, WorkflowTransitionPayload(target_status="finance_verified"), current_user=finance_user)
        with pytest.raises(HTTPException) as exc_gate:
            await transition_pool_workflow(pool_id, WorkflowTransitionPayload(target_status="approved"), current_user=admin_user)
        assert exc_gate.value.status_code == 400
        assert "not been surpassed" in exc_gate.value.detail

        # Reset status back to calculated so Admin can adjust target
        await growth_pools_col.update_one({"id": pool_id}, {"$set": {"status": "calculated"}})

        # 6. Admin lowers Target NRR to ₹6,00,000 with 20% share -> Surplus = ₹4,00,000 -> Pool = ₹80,000
        updated = await set_company_nrr_target(
            pool_id=pool_id,
            payload=CompanyNrrTargetPayload(company_target_nrr=600000.0, nrr_pool_share_pct=20.0),
            current_user=admin_user,
        )
        assert updated["pool"]["total_pool_amount"] == 80000.0
        assert updated["pool"]["nrr_summary"]["nrr_gate_met"] is True
        assert updated["pool"]["nrr_summary"]["surplus_nrr"] == 400000.0

        # 7. Finance can adjust Actual NRR Override (e.g. ₹11,00,000 -> Surplus ₹5,00,000 -> Pool ₹1,00,000)
        fin_ovr = await set_company_nrr_target(
            pool_id=pool_id,
            payload=CompanyNrrTargetPayload(actual_nrr_override=1100000.0, actual_nrr_override_note="Reconciled wire"),
            current_user=finance_user,
        )
        assert fin_ovr["pool"]["total_pool_amount"] == 100000.0
        assert fin_ovr["pool"]["nrr_summary"]["actual_nrr_source"] == "manual_override"

        # 8. Clear override -> reverts to live collections (₹10,00,000 -> Pool ₹80,000)
        cleared = await set_company_nrr_target(
            pool_id=pool_id,
            payload=CompanyNrrTargetPayload(clear_actual_nrr_override=True),
            current_user=finance_user,
        )
        assert cleared["pool"]["total_pool_amount"] == 80000.0
        assert cleared["pool"]["nrr_summary"]["actual_nrr_source"] == "live_collections"

        # 8b. Set Total Revenue override (₹15,00,000 minus ₹2,00,000 refunds = ₹13,00,000 NRR -> Surplus ₹7,00,000 -> Pool ₹1,40,000)
        rev_ovr = await set_company_nrr_target(
            pool_id=pool_id,
            payload=CompanyNrrTargetPayload(total_revenue_override=1500000.0),
            current_user=admin_user,
        )
        assert rev_ovr["pool"]["nrr_summary"]["total_revenue"] == 1500000.0
        assert rev_ovr["pool"]["nrr_summary"]["total_revenue_source"] == "manual_override"
        assert rev_ovr["pool"]["nrr_summary"]["actual_nrr_source"] == "from_total_revenue"
        assert rev_ovr["pool"]["nrr_summary"]["actual_nrr"] == 1300000.0
        assert rev_ovr["pool"]["total_pool_amount"] == 140000.0

        # Clear Total Revenue override -> reverts back to ₹80,000 pool
        rev_cleared = await set_company_nrr_target(
            pool_id=pool_id,
            payload=CompanyNrrTargetPayload(clear_total_revenue_override=True),
            current_user=admin_user,
        )
        assert rev_cleared["pool"]["total_pool_amount"] == 80000.0
        assert rev_cleared["pool"]["nrr_summary"]["total_revenue_source"] == "live_collections"

        # 9. Detail & Refresh NRR endpoints reflect exact state
        refreshed = await refresh_pool_live_nrr(pool_id=pool_id, current_user=admin_user)
        assert refreshed["status"] == "success"
        detail = await get_growth_pool_detail(pool_id=pool_id, current_user=admin_user)
        assert detail["pool"]["total_pool_amount"] == 80000.0
        assert detail["calculation"]["total_growth_pool"] == 80000.0
    finally:
        await sales_col.delete_one({"id": sale_id})
        await refunds_col.delete_one({"id": refund_id})
        await growth_pools_col.delete_many({"id": pool_id})
        await incentive_calculations_col.delete_many({"pool_id": pool_id})
        await growth_pool_audit_col.delete_many({"pool_id": pool_id})


@pytest.mark.asyncio
async def test_quarterly_expenses_auto_and_deduction():
    """Verify Total Revenue minus Refunds minus Expenses (Salaries, PF/ESI, Incentives, Rent, Other) = Net Achieved Amount."""
    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}
    hr_user = {"id": "usr-hrhead-01", "name": "HR Head", "role": "hr_head"}
    finance_user = {"id": "usr-fin-01", "name": "Finance Head", "role": "accounts_head"}

    test_year = 2097
    test_quarter = 2  # 2097-04, 2097-05, 2097-06
    pool_id = f"gp_q{test_quarter}_{test_year}"
    ps_id = f"test_ps_{uuid.uuid4().hex[:8]}"
    ce_id = f"test_ce_{uuid.uuid4().hex[:8]}"
    rc_id = f"test_rc_{uuid.uuid4().hex[:8]}"
    snap_cfg = await get_policy_configuration(current_user=admin_user)
    orig_overheads = snap_cfg.get("recurring_monthly_overheads") or []

    try:
        await growth_pools_col.delete_many({"id": pool_id})
        await incentive_calculations_col.delete_many({"pool_id": pool_id})

        # 1. Seed Q2 2097 Payslip (Salary ₹2,00,000 + Employer PF/ESI ₹24,000), Commission (₹30,000), Reimbursement (₹10,000)
        await db["payslips"].insert_one({
            "id": ps_id,
            "employee_id": "emp-test-1",
            "period": f"{test_year}-04",
            "gross_inr": 200000,
            "pf_employer_inr": 24000,
            "esi_employer_inr": 0,
            "earnings": {"bonus": 0, "reimbursements": 0},
            "deductions": {"pf_employee": 24000},
            "status": "paid",
        })
        await db["sales_commission_entries"].insert_one({
            "id": ce_id,
            "user_id": "emp-test-1",
            "period": f"{test_year}-05",
            "commission_amount": 30000.0,
            "status": "approved",
        })
        await db["reimbursement_claims"].insert_one({
            "id": rc_id,
            "user_id": "emp-test-1",
            "amount_inr": 10000,
            "expense_date": f"{test_year}-06-10",
            "status": "hr_approved",
        })

        # 2. Configure Recurring Monthly Overhead: Monthly Rent ₹50,000 -> ₹1,50,000 per quarter
        await update_recurring_monthly_overheads(
            RecurringOverheadsUpdatePayload(overheads=[
                RecurringOverheadItemPayload(category="rent", label="Office Lease", monthly_amount=50000.0),
            ]),
            current_user=finance_user,
        )

        # 3. Create Pool with Total Revenue ₹20,00,000, Target ₹10,00,000, Share 10%
        # Auto expenses = 2,00,000 (Sal) + 24,000 (PF) + 30,000 (Inc) + 1,50,000 (Rent) + 10,000 (Reimb) = ₹4,14,000
        # Net Achieved = 20,00,000 - 4,14,000 = ₹15,86,000
        # Surplus = 15,86,000 - 10,00,000 = ₹5,86,000 -> Pool = ₹58,600
        created = await create_growth_pool(
            CreateGrowthPoolPayload(
                quarter=test_quarter,
                financial_year=test_year,
                pool_budget_mode="nrr_surplus",
                company_target_nrr=1000000.0,
                nrr_pool_share_pct=10.0,
                total_revenue_override=2000000.0,
            ),
            current_user=admin_user,
        )
        pool = created["pool"]
        nrr = pool["nrr_summary"]
        exp = nrr["expense_breakdown"]
        assert exp["effective"]["salaries"] == 200000.0
        assert exp["effective"]["pf_esi"] == 24000.0
        assert exp["effective"]["incentives"] == 30000.0
        assert exp["effective"]["rent"] == 150000.0
        assert exp["effective"]["other_expenses"] == 10000.0
        assert exp["total_expenses"] == 414000.0
        assert nrr["net_achieved_amount"] == 1586000.0
        assert nrr["actual_nrr"] == 1586000.0
        assert nrr["actual_nrr_source"] == "net_after_expenses"
        assert pool["total_pool_amount"] == 58600.0

        # 4. HR Head cannot modify expenses (only Admin or Finance)
        with pytest.raises(HTTPException) as exc_hr:
            await update_pool_quarterly_expenses(
                pool_id=pool_id,
                payload=PoolExpensesUpdatePayload(rent_override=100000.0),
                current_user=hr_user,
            )
        assert exc_hr.value.status_code == 403

        # 5. Finance adds a ₹86,000 quarter ad-hoc expense -> Total Expenses = ₹5,00,000
        # Net Achieved = 20,00,000 - 5,00,000 = ₹15,00,000 -> Surplus = ₹5,00,000 -> Pool = ₹50,000
        upd = await update_pool_quarterly_expenses(
            pool_id=pool_id,
            payload=PoolExpensesUpdatePayload(
                quarterly_expense_items=[
                    ExpenseLineItemPayload(category="other_expenses", label="Marketing Ads", amount=86000.0),
                ],
            ),
            current_user=finance_user,
        )
        assert upd["pool"]["nrr_summary"]["total_expenses"] == 500000.0
        assert upd["pool"]["nrr_summary"]["net_achieved_amount"] == 1500000.0
        assert upd["pool"]["total_pool_amount"] == 50000.0

        # 6. Auto-sync hook picks up a newly approved commission in the quarter automatically
        ce_id_2 = f"test_ce2_{uuid.uuid4().hex[:8]}"
        try:
            await db["sales_commission_entries"].insert_one({
                "id": ce_id_2,
                "user_id": "emp-test-1",
                "period": f"{test_year}-06",
                "commission_amount": 100000.0,
                "status": "paid",
            })
            await auto_sync_all_open_nrr_pools(reason="Test automated commission sync")
            synced_detail = await get_growth_pool_detail(pool_id=pool_id, current_user=admin_user)
            assert synced_detail["pool"]["nrr_summary"]["total_expenses"] == 600000.0
            assert synced_detail["pool"]["nrr_summary"]["net_achieved_amount"] == 1400000.0
            assert synced_detail["pool"]["total_pool_amount"] == 40000.0
        finally:
            await db["sales_commission_entries"].delete_one({"id": ce_id_2})
    finally:
        await db["payslips"].delete_one({"id": ps_id})
        await db["sales_commission_entries"].delete_one({"id": ce_id})
        await db["reimbursement_claims"].delete_one({"id": rc_id})
        await growth_pools_col.delete_many({"id": pool_id})
        await incentive_calculations_col.delete_many({"pool_id": pool_id})
        await growth_pool_audit_col.delete_many({"pool_id": pool_id})
        await update_recurring_monthly_overheads(
            RecurringOverheadsUpdatePayload(overheads=[
                RecurringOverheadItemPayload(
                    id=o.get("id"),
                    category=o.get("category", "other_expenses"),
                    label=o.get("label", "Overhead"),
                    monthly_amount=float(o.get("monthly_amount") or 0.0),
                )
                for o in orig_overheads
            ]),
            current_user=admin_user,
        )
