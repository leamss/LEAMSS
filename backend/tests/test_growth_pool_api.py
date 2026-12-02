"""Integration tests for Growth Pool API Endpoints and End-to-End Workflow."""

import pytest
import pytest_asyncio
from core.database import users_col, growth_pools_col, growth_pool_policy_col, incentive_calculations_col
from routers.growth_pool import (
    get_policy_configuration,
    update_role_assessment,
    approve_all_pending_assessments,
    list_growth_pools,
    calculate_pool_incentives,
    transition_pool_workflow,
    get_employee_incentive_statement,
    RoleAssessmentPayload,
    WorkflowTransitionPayload,
)


@pytest.mark.asyncio
async def test_policy_config_and_rcw_update():
    """Test policy config retrieval, pending role detection, and RCW calibration."""
    from core.growth_pool_engine import compute_weighted_score, compute_rcw
    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}

    # 1. Get Policy Config & snapshot original accounts entry
    cfg = await get_policy_configuration(current_user=admin_user)
    assert cfg["status"] == "success"
    assert "rcw_matrix" in cfg
    assert "case_management" in cfg["rcw_matrix"]
    orig_accounts = dict(cfg["rcw_matrix"]["accounts"])
    weights = cfg.get("value_factor_weights")

    try:
        # 2. Update Role Assessment for Accounts
        payload = RoleAssessmentPayload(
            role_key="accounts",
            F1=2, F2=2, F3=5, F4=4, F5=2,
            notes="High risk and statutory compliance protection"
        )
        res = await update_role_assessment(payload, current_user=admin_user)
        expected_ws = compute_weighted_score(2, 2, 5, 4, 2, weights=weights)
        expected_rcw = compute_rcw(expected_ws)
        assert res["status"] == "success"
        assert res["role_data"]["weighted_score"] == expected_ws
        assert res["role_data"]["rcw"] == expected_rcw
        assert res["role_data"]["is_assessed"] is True

        # 3. Approve all proposed pending assessments
        app_res = await approve_all_pending_assessments(current_user=admin_user)
        assert app_res["status"] == "success"
        assert app_res["rcw_matrix"]["hr"]["is_assessed"] is True
        assert app_res["rcw_matrix"]["trainers"]["is_assessed"] is True
        assert app_res["rcw_matrix"]["front_office"]["is_assessed"] is True
    finally:
        # Restore original accounts entry with active weights
        await update_role_assessment(
            RoleAssessmentPayload(
                role_key="accounts",
                F1=orig_accounts["F1"], F2=orig_accounts["F2"],
                F3=orig_accounts["F3"], F4=orig_accounts["F4"], F5=orig_accounts["F5"],
            ),
            current_user=admin_user,
        )


@pytest.mark.asyncio
async def test_growth_pool_e2e_calculation_and_workflow():
    """Test full Growth Pool calculation run, workflow advancement, and individual statement."""
    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}
    cfg = await get_policy_configuration(current_user=admin_user)
    eq_split = float(cfg.get("equal_share_split", 0.30))
    ct_split = float(cfg.get("contribution_share_split", 0.70))

    # 1. List pools
    pools_res = await list_growth_pools(current_user=admin_user)
    assert pools_res["status"] == "success"
    assert len(pools_res["pools"]) > 0
    pool_id = pools_res["pools"][0]["id"]

    # 2. Run Calculation on Live Database Employees
    calc_res = await calculate_pool_incentives(pool_id=pool_id, current_user=admin_user)
    assert calc_res["status"] == "success"
    calc = calc_res["calculation"]
    assert calc["total_growth_pool"] > 0
    assert calc["equal_share_pool"] == round(calc["total_growth_pool"] * eq_split, 2)
    assert calc["contribution_share_pool"] == round(calc["total_growth_pool"] * ct_split, 2)
    assert len(calc["employees"]) > 0

    # Verify mathematical integrity
    assert calc["validations"]["pool_split_valid"] is True
    assert calc["validations"]["all_ineligible_zero"] is True

    first_emp = calc["employees"][0]
    emp_id = first_emp["employee_id"]

    # 3. Test Statement Retrieval
    statement = await get_employee_incentive_statement(pool_id=pool_id, employee_id=emp_id, current_user=admin_user)
    assert statement["framework"] == "LEAMSS Shared Success Incentive Statement"
    assert "calculation_steps" in statement
    assert statement["employee"]["final_incentive_amount"] >= 0

    # 4. Advance Workflow Stages (calculated -> HR Review)
    orig_pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    try:
        t_payload = WorkflowTransitionPayload(target_status="hr_reviewed", notes="HR Head verified day factors")
        w_res = await transition_pool_workflow(pool_id=pool_id, payload=t_payload, current_user=admin_user)
        assert w_res["status"] == "success"
        assert w_res["new_status"] == "hr_reviewed"
    finally:
        if orig_pool:
            await growth_pools_col.update_one(
                {"id": pool_id},
                {
                    "$set": {
                        "status": orig_pool.get("status", "calculated"),
                        "status_label": orig_pool.get("status_label", "Incentives Calculated"),
                        "workflow_history": orig_pool.get("workflow_history", []),
                    }
                },
            )


@pytest.mark.asyncio
async def test_role_gated_hr_finance_admin_workflow():
    """Verify full role-gated workflow chain:
    calculated -> HR Review (HR Head) -> Finance Verify (Accounts Head) -> Mgmt Approval (Admin) -> Paid Out (Accounts Head).
    """
    from fastapi import HTTPException
    from routers.growth_pool import get_growth_pool_detail

    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}
    hr_head_user = {"id": "usr-hrhead-01", "name": "HR Head", "role": "hr_head"}
    finance_user = {"id": "usr-fin-01", "name": "Accounts Head", "role": "accounts_head"}

    pools_res = await list_growth_pools(current_user=admin_user)
    pool_id = pools_res["pools"][0]["id"]
    orig_pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})

    try:
        # Ensure pool starts in calculated stage
        await calculate_pool_incentives(pool_id=pool_id, current_user=admin_user)

        # Detail flags distinguish Admin, HR Head, and Finance
        admin_detail = await get_growth_pool_detail(pool_id=pool_id, current_user=admin_user)
        hr_detail = await get_growth_pool_detail(pool_id=pool_id, current_user=hr_head_user)
        fin_detail = await get_growth_pool_detail(pool_id=pool_id, current_user=finance_user)
        assert admin_detail["is_admin"] is True
        assert hr_detail["is_admin"] is False
        assert hr_detail["is_hr_head"] is True
        assert fin_detail["is_admin"] is False
        assert fin_detail["is_finance"] is True
        assert fin_detail["has_governance_access"] is True
        assert hr_detail["pool"]["status"] == "calculated"

        # 1. Finance cannot verify before HR Review
        with pytest.raises(HTTPException) as exc_fin_early:
            await transition_pool_workflow(
                pool_id=pool_id,
                payload=WorkflowTransitionPayload(target_status="finance_verified"),
                current_user=finance_user,
            )
        assert exc_fin_early.value.status_code == 400

        # 2. Finance cannot perform HR Review
        with pytest.raises(HTTPException) as exc_fin_hr:
            await transition_pool_workflow(
                pool_id=pool_id,
                payload=WorkflowTransitionPayload(target_status="hr_reviewed"),
                current_user=finance_user,
            )
        assert exc_fin_hr.value.status_code == 403

        # 3. HR Head completes HR Review right after calculation
        hr_res = await transition_pool_workflow(
            pool_id=pool_id,
            payload=WorkflowTransitionPayload(target_status="hr_reviewed"),
            current_user=hr_head_user,
        )
        assert hr_res["new_status"] == "hr_reviewed"

        # 4. HR Head cannot perform Finance Verify
        with pytest.raises(HTTPException) as exc_hr_fin:
            await transition_pool_workflow(
                pool_id=pool_id,
                payload=WorkflowTransitionPayload(target_status="finance_verified"),
                current_user=hr_head_user,
            )
        assert exc_hr_fin.value.status_code == 403

        # 5. Accounts Head / Finance verifies payout
        fin_res = await transition_pool_workflow(
            pool_id=pool_id,
            payload=WorkflowTransitionPayload(target_status="finance_verified"),
            current_user=finance_user,
        )
        assert fin_res["new_status"] == "finance_verified"

        # 6. Finance cannot disburse before Management Approval
        with pytest.raises(HTTPException) as exc_paid_early:
            await transition_pool_workflow(
                pool_id=pool_id,
                payload=WorkflowTransitionPayload(target_status="paid"),
                current_user=finance_user,
            )
        assert exc_paid_early.value.status_code == 400

        # 7. Finance & HR Head cannot grant Management Final Approval (Admin only)
        for non_admin in (finance_user, hr_head_user):
            with pytest.raises(HTTPException) as exc_mgmt_non_admin:
                await transition_pool_workflow(
                    pool_id=pool_id,
                    payload=WorkflowTransitionPayload(target_status="approved"),
                    current_user=non_admin,
                )
            assert exc_mgmt_non_admin.value.status_code == 403

        # 8. Admin grants Management Final Approval
        mgmt_res = await transition_pool_workflow(
            pool_id=pool_id,
            payload=WorkflowTransitionPayload(target_status="approved"),
            current_user=admin_user,
        )
        assert mgmt_res["new_status"] == "approved"

        # 9. HR Head cannot mark Paid Out
        with pytest.raises(HTTPException) as exc_hr_paid:
            await transition_pool_workflow(
                pool_id=pool_id,
                payload=WorkflowTransitionPayload(target_status="paid"),
                current_user=hr_head_user,
            )
        assert exc_hr_paid.value.status_code == 403

        # 10. Accounts Head / Finance marks Paid Out after Admin Approval
        paid_res = await transition_pool_workflow(
            pool_id=pool_id,
            payload=WorkflowTransitionPayload(target_status="paid"),
            current_user=finance_user,
        )
        assert paid_res["new_status"] == "paid"
    finally:
        if orig_pool:
            await growth_pools_col.update_one(
                {"id": pool_id},
                {
                    "$set": {
                        "status": orig_pool.get("status", "calculated"),
                        "status_label": orig_pool.get("status_label", "Incentives Calculated"),
                        "workflow_history": orig_pool.get("workflow_history", []),
                    }
                },
            )


@pytest.mark.asyncio
async def test_permissions_admin_and_regular_employee_access():
    """Verify strict access control:
    - Only Admin and HR Head can calculate, transition workflow, calibrate RCW, and view all employees.
    - Regular employee can only view their own employee-wise incentive record and cannot see others.
    """
    from fastapi import HTTPException
    from routers.growth_pool import get_growth_pool_detail, get_my_incentive

    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}
    hr_head_user = {"id": "usr-hrhead-01", "name": "HR Head", "role": "hr_head"}
    regular_emp = {"id": "usr-emp-99", "name": "Regular Staff", "role": "employee", "email": "staff@leamss.com"}

    pools_res = await list_growth_pools(current_user=admin_user)
    pool_id = pools_res["pools"][0]["id"]

    # 1. Regular employee forbidden from running calculations
    with pytest.raises(HTTPException) as exc_info:
        await calculate_pool_incentives(pool_id=pool_id, current_user=regular_emp)
    assert exc_info.value.status_code == 403

    # 2. Regular employee forbidden from workflow transitions
    with pytest.raises(HTTPException) as exc_info:
        await transition_pool_workflow(
            pool_id=pool_id,
            payload=WorkflowTransitionPayload(target_status="approved"),
            current_user=regular_emp
        )
    assert exc_info.value.status_code == 403

    # 3. Regular employee forbidden from updating RCW matrix
    with pytest.raises(HTTPException) as exc_info:
        await update_role_assessment(
            RoleAssessmentPayload(role_key="it", F1=3, F2=3, F3=3, F4=3, F5=3),
            current_user=regular_emp
        )
    assert exc_info.value.status_code == 403

    # 4. In pool details, Admin gets overall + ALL employees
    admin_detail = await get_growth_pool_detail(pool_id=pool_id, current_user=admin_user)
    assert admin_detail["is_admin_or_hr"] is True
    assert len(admin_detail["calculation"]["employees"]) > 1

    # 5. In pool details, Regular employee data is redacted to own record only
    emp_detail = await get_growth_pool_detail(pool_id=pool_id, current_user=regular_emp)
    assert emp_detail["is_admin_or_hr"] is False
    # Cannot see company-wide roster
    assert len(emp_detail["calculation"]["employees"]) <= 1

    # 6. HR Head has admin-level access
    hr_detail = await get_growth_pool_detail(pool_id=pool_id, current_user=hr_head_user)
    assert hr_detail["is_admin_or_hr"] is True


@pytest.mark.asyncio
async def test_admin_can_edit_all_growth_pool_rules():
    """Verify Admin can update level factors, scorecard rules, and split/eligibility, and calculation uses them."""
    from core.growth_pool_engine import (
        DEFAULT_LEVEL_FACTORS, DEFAULT_SCORECARD_STRUCTURE,
        DEFAULT_PERFORMANCE_MULTIPLIERS, DEFAULT_VALUE_FACTOR_WEIGHTS,
    )
    from routers.growth_pool import (
        update_level_factors, update_scorecard_rules, update_eligibility_and_split,
        update_value_factor_weights,
        LevelFactorsUpdatePayload, LevelFactorItemPayload,
        ScorecardRulesUpdatePayload, ScorecardBlockPayload, PerformanceSlabPayload,
        EligibilitySplitUpdatePayload, ValueFactorWeightsPayload,
    )

    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}
    pools_res = await list_growth_pools(current_user=admin_user)
    pool_id = pools_res["pools"][0]["id"]
    snapshot_cfg = await get_policy_configuration(current_user=admin_user)

    try:
        # 1. Edit Level Factors
        lvl_res = await update_level_factors(
            LevelFactorsUpdatePayload(level_factors=[
                LevelFactorItemPayload(level_code="L1", level_name="Exec", level_factor=1.10, is_eligible=True, match_keywords=["executive"]),
                LevelFactorItemPayload(level_code="L2", level_name="Sr", level_factor=1.35, is_eligible=True, match_keywords=["senior"]),
                LevelFactorItemPayload(level_code="L3", level_name="Lead", level_factor=1.60, is_eligible=True, match_keywords=["manager", "head"]),
                LevelFactorItemPayload(level_code="Not Eligible", level_name="Director / Owner", level_factor=0.0, is_eligible=False, match_keywords=["director", "owner", "admin"]),
            ]),
            current_user=admin_user,
        )
        assert lvl_res["status"] == "success"

        # 2. Edit Split to 40:60
        split_res = await update_eligibility_and_split(
            EligibilitySplitUpdatePayload(
                equal_share_split=0.40,
                contribution_share_split=0.60,
                min_eligible_days_factor=0.50,
                require_probation_completed=False,
                exclude_suspended_employees=True,
            ),
            current_user=admin_user,
        )
        assert split_res["equal_share_split"] == 0.40

        # 3. Edit Scorecard Structure & Slabs
        sc_res = await update_scorecard_rules(
            ScorecardRulesUpdatePayload(
                scorecard_structure=[
                    ScorecardBlockPayload(key="role_kpis", name="Role KPIs", weight=40.0, examples="Dept KPIs"),
                    ScorecardBlockPayload(key="quality_and_compliance", name="Quality and Compliance", weight=30.0, examples="Errors"),
                    ScorecardBlockPayload(key="one_leamss_teamwork", name="One-LEAMSS Teamwork", weight=15.0, examples="Peer"),
                    ScorecardBlockPayload(key="discipline_and_learning", name="Discipline and Learning", weight=15.0, examples="Attendance"),
                ],
                performance_multiplier_slabs=[
                    PerformanceSlabPayload(grade="A+", min_score=95, max_score=100, multiplier=1.40, equal_share_eligible=True, label="Top"),
                    PerformanceSlabPayload(grade="A", min_score=70, max_score=94.99, multiplier=1.10, equal_share_eligible=True, label="Good"),
                    PerformanceSlabPayload(grade="C", min_score=0, max_score=69.99, multiplier=0.00, equal_share_eligible=False, label="Low"),
                ],
            ),
            current_user=admin_user,
        )
        assert sc_res["status"] == "success"

        # 4. Run Calculation & verify edited split & level factors applied
        calc_res = await calculate_pool_incentives(pool_id=pool_id, current_user=admin_user)
        calc = calc_res["calculation"]
        assert calc["equal_share_pool"] == round(calc["total_growth_pool"] * 0.40, 2)
        assert calc["contribution_share_pool"] == round(calc["total_growth_pool"] * 0.60, 2)
        mgr = next((e for e in calc["employees"] if e["level_code"] == "L3"), None)
        assert mgr is not None and mgr["level_factor"] == 1.60

        # 5. Verify Audit History includes IST date, day_of_week, time_ist, category, and summary
        from fastapi import HTTPException
        from routers.growth_pool import get_growth_pool_audit_history
        audit_res = await get_growth_pool_audit_history(pool_id=pool_id, category=None, limit=100, current_user=admin_user)
        assert audit_res["status"] == "success"
        assert len(audit_res["logs"]) > 0
        latest = audit_res["logs"][0]
        assert latest.get("date")
        assert latest.get("day_of_week") in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        assert "IST" in latest.get("time_ist", "")
        assert latest.get("category")
        assert latest.get("summary")

        with pytest.raises(HTTPException) as exc_info:
            await get_growth_pool_audit_history(current_user={"id": "usr-emp", "role": "employee"})
        assert exc_info.value.status_code == 403
    finally:
        # Restore exact pre-test policy snapshot
        await update_value_factor_weights(
            ValueFactorWeightsPayload(**(snapshot_cfg.get("value_factor_weights") or DEFAULT_VALUE_FACTOR_WEIGHTS)),
            current_user=admin_user,
        )
        await update_level_factors(
            LevelFactorsUpdatePayload(level_factors=[LevelFactorItemPayload(**lf) for lf in (snapshot_cfg.get("level_factors") or DEFAULT_LEVEL_FACTORS)]),
            current_user=admin_user,
        )
        await update_scorecard_rules(
            ScorecardRulesUpdatePayload(
                scorecard_structure=[ScorecardBlockPayload(**b) for b in (snapshot_cfg.get("scorecard_structure") or DEFAULT_SCORECARD_STRUCTURE)],
                performance_multiplier_slabs=[PerformanceSlabPayload(**s) for s in (snapshot_cfg.get("performance_multiplier_slabs") or DEFAULT_PERFORMANCE_MULTIPLIERS)],
            ),
            current_user=admin_user,
        )
        er = snapshot_cfg.get("eligibility_rules") or {}
        await update_eligibility_and_split(
            EligibilitySplitUpdatePayload(
                equal_share_split=float(snapshot_cfg.get("equal_share_split", 0.30)),
                contribution_share_split=float(snapshot_cfg.get("contribution_share_split", 0.70)),
                min_eligible_days_factor=float(er.get("min_eligible_days_factor", 0.50)),
                require_probation_completed=bool(er.get("require_probation_completed", False)),
                exclude_suspended_employees=er.get("exclude_suspended_employees", True),
            ),
            current_user=admin_user,
        )
        await calculate_pool_incentives(pool_id=pool_id, current_user=admin_user)


@pytest.mark.asyncio
async def test_department_role_creation_with_level_auto_assigns_to_employee():
    """Verify creating a department role with growth_pool_level auto-assigns level to new employees and Growth Pool."""
    import uuid
    from core.database import db
    from routers.rbac_admin import create_role, update_role, RoleCreatePayload, RoleUpdatePayload
    from routers.employees import create_employee, EmployeeCreate

    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}
    unique_suffix = uuid.uuid4().hex[:6]
    role_key = f"test_sr_counsellor_{unique_suffix}"
    emp_email = f"test_role_lvl_{unique_suffix}@leamss.com"
    created_emp_id = None

    try:
        # 1. Create a role in Sales department with L2
        role_res = await create_role(
            RoleCreatePayload(
                name=f"Senior Counsellor {unique_suffix}",
                key=role_key,
                department="sales",
                growth_pool_level="L2",
                description="Test senior counsellor role",
            ),
            current_user=admin_user,
        )
        assert role_res["status"] == "success"
        assert role_res["role"]["growth_pool_level"] == "L2"

        # 2. Create an employee with that role -> auto gets level_grade = L2
        emp_res = await create_employee(
            EmployeeCreate(
                name="Role Level Test User",
                email=emp_email,
                department="sales",
                role=role_key,
                send_welcome_email=False,
            ),
            current_user=admin_user,
        )
        created_emp_id = emp_res["id"]
        assert emp_res["level_grade"] == "L2"

        # 3. Verify Growth Pool picks up L2
        pools_res = await list_growth_pools(current_user=admin_user)
        pool_id = pools_res["pools"][0]["id"]
        calc_res = await calculate_pool_incentives(pool_id=pool_id, current_user=admin_user)
        emp_calc = next(e for e in calc_res["calculation"]["employees"] if e["employee_id"] == created_emp_id)
        assert emp_calc["level_code"] == "L2"

        # 4. Update the role's level to L3 -> employee auto-syncs to L3
        upd_res = await update_role(
            role_key=role_key,
            payload=RoleUpdatePayload(growth_pool_level="L3"),
            current_user=admin_user,
        )
        assert upd_res["role"]["growth_pool_level"] == "L3"
        user_doc = await users_col.find_one({"id": created_emp_id}, {"_id": 0, "level_grade": 1})
        assert user_doc["level_grade"] == "L3"
    finally:
        if created_emp_id:
            await users_col.delete_one({"id": created_emp_id})
            await db["user_role_history"].delete_many({"user_id": created_emp_id})
            await db["leave_balances"].delete_many({"user_id": created_emp_id})
        await db["roles"].delete_one({"key": role_key})
        pools_res = await list_growth_pools(current_user=admin_user)
        if pools_res["pools"]:
            await calculate_pool_incentives(pool_id=pools_res["pools"][0]["id"], current_user=admin_user)


@pytest.mark.asyncio
async def test_create_custom_level_and_assign_to_role_and_growth_pool():
    """Verify creating a custom level (L4) persists across reads, binds to a new role, and feeds Growth Pool."""
    import uuid
    from core.database import db
    from routers.growth_pool import (
        create_level_factor,
        update_level_factors,
        get_growth_pool_detail,
        LevelFactorItemPayload,
        LevelFactorsUpdatePayload,
    )
    from routers.rbac_admin import create_role, update_role, RoleCreatePayload, RoleUpdatePayload
    from routers.employees import create_employee, EmployeeCreate

    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}
    unique_suffix = uuid.uuid4().hex[:6]
    custom_code = "L4"
    role_key = f"test_principal_{unique_suffix}"
    emp_email = f"test_custom_lvl_{unique_suffix}@leamss.com"
    created_emp_id = None

    snapshot_cfg = await get_policy_configuration(current_user=admin_user)
    snapshot_levels = list(snapshot_cfg.get("level_factors") or DEFAULT_LEVEL_FACTORS)

    try:
        # Ensure L4 doesn't pre-exist from prior state
        cleaned = [lf for lf in snapshot_levels if lf.get("level_code") != custom_code]
        if len(cleaned) != len(snapshot_levels):
            await update_level_factors(
                LevelFactorsUpdatePayload(level_factors=[LevelFactorItemPayload(**lf) for lf in cleaned]),
                current_user=admin_user,
            )

        # 1. Create custom level L4 (1.75x)
        lvl_res = await create_level_factor(
            LevelFactorItemPayload(
                level_code="l4",
                level_name="Principal / Executive Lead",
                level_factor=1.75,
                is_eligible=True,
                match_keywords=[],
            ),
            current_user=admin_user,
        )
        assert lvl_res["status"] == "success"
        assert lvl_res["level_factor"]["level_code"] == "L4"
        assert lvl_res["level_factor"]["level_factor"] == 1.75

        # 2. Re-reading policy-config preserves L4 (migration guard does not wipe it)
        reloaded_cfg = await get_policy_configuration(current_user=admin_user)
        assert any(lf["level_code"] == "L4" and lf["level_factor"] == 1.75 for lf in reloaded_cfg["level_factors"])

        # 3. Create department role with L4 (no copy_permissions_from)
        role_res = await create_role(
            RoleCreatePayload(
                name=f"Principal Lead {unique_suffix}",
                key=role_key,
                department="operations",
                growth_pool_level="L4",
                description="Custom L4 role",
            ),
            current_user=admin_user,
        )
        assert role_res["role"]["growth_pool_level"] == "L4"

        # 4. Create employee with that role -> auto gets level_grade = L4
        emp_res = await create_employee(
            EmployeeCreate(
                name="Custom Level Test User",
                email=emp_email,
                department="operations",
                role=role_key,
                send_welcome_email=False,
            ),
            current_user=admin_user,
        )
        created_emp_id = emp_res["id"]
        assert emp_res["level_grade"] == "L4"

        # 5. Growth Pool auto-calculated immediately when employee was added (no manual calculate call)
        pools_res = await list_growth_pools(current_user=admin_user)
        pool_id = pools_res["pools"][0]["id"]
        detail_res = await get_growth_pool_detail(pool_id=pool_id, current_user=admin_user)
        emp_calc = next(e for e in detail_res["calculation"]["employees"] if e["employee_id"] == created_emp_id)
        assert emp_calc["level_code"] == "L4"
        assert emp_calc["level_factor"] == 1.75

        # 6. Updating role's Growth Pool level (L4 -> L2) auto-syncs employee AND auto-recalculates pool
        await update_role(
            role_key=role_key,
            payload=RoleUpdatePayload(growth_pool_level="L2"),
            current_user=admin_user,
        )
        detail_after_role_upd = await get_growth_pool_detail(pool_id=pool_id, current_user=admin_user)
        emp_calc_after = next(e for e in detail_after_role_upd["calculation"]["employees"] if e["employee_id"] == created_emp_id)
        assert emp_calc_after["level_code"] == "L2"
        assert emp_calc_after["level_factor"] == 1.25
    finally:
        if created_emp_id:
            await users_col.delete_one({"id": created_emp_id})
            await db["user_role_history"].delete_many({"user_id": created_emp_id})
            await db["leave_balances"].delete_many({"user_id": created_emp_id})
        await db["roles"].delete_one({"key": role_key})
        await update_level_factors(
            LevelFactorsUpdatePayload(level_factors=[LevelFactorItemPayload(**lf) for lf in snapshot_levels]),
            current_user=admin_user,
        )
        pools_res = await list_growth_pools(current_user=admin_user)
        if pools_res["pools"]:
            await calculate_pool_incentives(pool_id=pools_res["pools"][0]["id"], current_user=admin_user)

