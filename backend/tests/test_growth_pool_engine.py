"""Unit tests for LEAMSS Shared Success Incentive & Growth Pool Engine."""

import pytest
from core.growth_pool_engine import (
    EQUAL_SHARE_RATIO,
    CONTRIBUTION_SHARE_RATIO,
    INITIAL_ROLE_FAMILIES_MATRIX,
    DEFAULT_LEVEL_FACTORS,
    DEFAULT_SCORECARD_STRUCTURE,
    DEFAULT_PERFORMANCE_MULTIPLIERS,
    NOT_ELIGIBLE_LEVEL_CODE,
    compute_weighted_score,
    compute_rcw,
    compute_contribution_points,
    resolve_employee_level,
    resolve_level_factor,
    resolve_performance_slab,
    resolve_performance_multiplier,
    calculate_growth_pool_distribution,
)


def test_growth_pool_split_ratios():
    """Verify 30% Equal Share and 70% Contribution Share split."""
    assert EQUAL_SHARE_RATIO == 0.30
    assert CONTRIBUTION_SHARE_RATIO == 0.70
    assert EQUAL_SHARE_RATIO + CONTRIBUTION_SHARE_RATIO == 1.00


def test_rcw_formula_and_initial_matrix():
    """Verify the 5 approved roles produce exact Weighted Scores and RCWs from policy."""
    # Case Management: (3×.30)+(5×.25)+(4×.15)+(2×.15)+(3×.15) = 3.50 -> RCW = 0.4 + (0.2×3.50) = 1.10
    cm_score = compute_weighted_score(3, 5, 4, 2, 3)
    assert cm_score == 3.50
    assert compute_rcw(cm_score) == 1.10

    # Sales: (5×.30)+(3×.25)+(2×.15)+(2×.15)+(3×.15) = 3.30 -> RCW = 1.06
    sales_score = compute_weighted_score(5, 3, 2, 2, 3)
    assert sales_score == 3.30
    assert compute_rcw(sales_score) == 1.06

    # Operations: (2×.30)+(4×.25)+(4×.15)+(3×.15)+(2×.15) = 2.95 -> RCW = 0.99
    ops_score = compute_weighted_score(2, 4, 4, 3, 2)
    assert ops_score == 2.95
    assert compute_rcw(ops_score) == 0.99

    # IT: (2×.30)+(2×.25)+(4×.15)+(5×.15)+(3×.15) = 2.90 -> RCW = 0.98
    it_score = compute_weighted_score(2, 2, 4, 5, 3)
    assert it_score == 2.90
    assert compute_rcw(it_score) == 0.98

    # Marketing: (4×.30)+(1×.25)+(2×.15)+(2×.15)+(5×.15) = 2.80 -> RCW = 0.96
    mkt_score = compute_weighted_score(4, 1, 2, 2, 5)
    assert mkt_score == 2.80
    assert compute_rcw(mkt_score) == 0.96


def test_official_role_families_matrix_values():
    """Verify Trainers, Accounts, HR, and Front Office have exact official F1-F5, Weighted Score, and RCW."""
    expected = {
        "trainers": (2, 4, 1, 1, 3, 2.35, 0.87),
        "accounts": (2, 1, 5, 3, 1, 2.20, 0.84),
        "hr": (1, 1, 4, 3, 4, 2.20, 0.84),
        "front_office": (2, 2, 2, 2, 2, 2.00, 0.80),
    }
    for role_key, (f1, f2, f3, f4, f5, ws, rcw) in expected.items():
        role = INITIAL_ROLE_FAMILIES_MATRIX[role_key]
        assert role["is_assessed"] is True
        assert role["assessment_status"] == "APPROVED"
        assert (role["F1"], role["F2"], role["F3"], role["F4"], role["F5"]) == (f1, f2, f3, f4, f5)
        assert compute_weighted_score(f1, f2, f3, f4, f5) == ws
        assert role["weighted_score"] == ws
        assert compute_rcw(ws) == rcw
        assert role["rcw"] == rcw


def test_scorecard_structure_sums_to_100():
    """Verify D5 Scorecard Structure weights sum to 100."""
    assert sum(b["weight"] for b in DEFAULT_SCORECARD_STRUCTURE) == 100.0
    by_key = {b["key"]: b["weight"] for b in DEFAULT_SCORECARD_STRUCTURE}
    assert by_key["role_kpis"] == 50.0
    assert by_key["quality_and_compliance"] == 20.0
    assert by_key["one_leamss_teamwork"] == 15.0
    assert by_key["discipline_and_learning"] == 15.0


def test_contribution_points_formula():
    """Verify Contribution Points = RCW × Level Factor × Performance Multiplier × Eligible Days Factor."""
    # Example: Case Management (1.10), Senior Specialist L3 (1.20), Grade A+ (1.30), 100% Day Factor (1.0)
    # CP = 1.10 * 1.20 * 1.30 * 1.0 = 1.716
    cp = compute_contribution_points(
        rcw=1.10,
        level_factor=1.20,
        performance_multiplier=1.30,
        eligible_days_factor=1.00
    )
    assert cp == 1.716

    # Mid-quarter joiner (50% day factor): CP = 1.10 * 1.20 * 1.30 * 0.50 = 0.858
    cp_mid = compute_contribution_points(
        rcw=1.10,
        level_factor=1.20,
        performance_multiplier=1.30,
        eligible_days_factor=0.50
    )
    assert cp_mid == 0.858


def test_performance_multiplier_mapping():
    """Verify D5 performance score mapping to multipliers and Equal Share eligibility."""
    # 95 to 100 -> 1.30, Equal Share: Yes
    slab = resolve_performance_slab(96.0, DEFAULT_PERFORMANCE_MULTIPLIERS)
    assert slab["multiplier"] == 1.30
    assert slab["grade"] == "A+"
    assert slab["equal_share_eligible"] is True

    # 85 to 94 (including decimals like 94.5) -> 1.20, Equal Share: Yes
    slab = resolve_performance_slab(94.5, DEFAULT_PERFORMANCE_MULTIPLIERS)
    assert slab["multiplier"] == 1.20
    assert slab["grade"] == "A"
    assert slab["equal_share_eligible"] is True

    # 70 to 84 -> 1.00, Equal Share: Yes
    slab = resolve_performance_slab(75.0, DEFAULT_PERFORMANCE_MULTIPLIERS)
    assert slab["multiplier"] == 1.00
    assert slab["grade"] == "B"
    assert slab["equal_share_eligible"] is True

    # Below 70 -> 0.00, Equal Share: No
    mult, grade, _ = resolve_performance_multiplier(65.0, DEFAULT_PERFORMANCE_MULTIPLIERS)
    assert mult == 0.00
    assert grade == "C"
    assert resolve_performance_slab(65.0, DEFAULT_PERFORMANCE_MULTIPLIERS)["equal_share_eligible"] is False


def test_growth_pool_full_distribution_simulation():
    """
    Test full ₹10,00,000 Growth Pool distribution across sample employees from multiple departments:
    - Equal Share Pool = ₹3,00,000 (30%)
    - Contribution Share Pool = ₹7,00,000 (70%)
    - Verifies mathematical integrity: Sum of payouts equals ₹10,00,000.
    """
    sample_employees = [
        # Employee 1: Case Manager (Senior L3, Score 95, 100% Day Factor)
        {
            "id": "EMP001",
            "name": "Rahul Sharma",
            "department_key": "case_management",
            "designation": "Senior Visa Specialist",
            "level_code": "L3",
            "quarterly_kpi_score": 95.0,
            "eligible_days_factor": 1.0,
            "status": "active",
        },
        # Employee 2: Sales Consultant (Core L2, Score 92, 100% Day Factor)
        {
            "id": "EMP002",
            "name": "Priya Patel",
            "department_key": "sales",
            "designation": "Sales Consultant",
            "level_code": "L2",
            "quarterly_kpi_score": 92.0,
            "eligible_days_factor": 1.0,
            "status": "active",
        },
        # Employee 3: IT Developer (Senior L3, Score 88, 100% Day Factor)
        {
            "id": "EMP003",
            "name": "Amit Kumar",
            "department_key": "it",
            "designation": "Fullstack Developer",
            "level_code": "L3",
            "quarterly_kpi_score": 88.0,
            "eligible_days_factor": 1.0,
            "status": "active",
        },
        # Employee 4: Operations Executive (Core L2, Score 82, Mid-Quarter Joiner: 60% Day Factor)
        {
            "id": "EMP004",
            "name": "Sneha Roy",
            "department_key": "operations",
            "designation": "Document Verifier",
            "level_code": "L2",
            "quarterly_kpi_score": 82.0,
            "eligible_days_factor": 0.60,
            "status": "active",
        },
        # Employee 5: Marketing Specialist (Core L2, Score 75, 100% Day Factor)
        {
            "id": "EMP005",
            "name": "Karan Verma",
            "department_key": "marketing",
            "designation": "Growth Specialist",
            "level_code": "L2",
            "quarterly_kpi_score": 75.0,
            "eligible_days_factor": 1.0,
            "status": "active",
        },
        # Employee 6: Disciplinary Suspension (Ineligible -> 0 payout)
        {
            "id": "EMP006",
            "name": "Ineligible Employee",
            "department_key": "sales",
            "designation": "Sales Consultant",
            "level_code": "L2",
            "quarterly_kpi_score": 50.0,
            "eligible_days_factor": 0.20,
            "is_suspended": True,
            "status": "active",
        },
    ]

    policy_config = {
        "rcw_matrix": INITIAL_ROLE_FAMILIES_MATRIX,
        "level_factors": DEFAULT_LEVEL_FACTORS,
        "performance_multiplier_slabs": DEFAULT_PERFORMANCE_MULTIPLIERS,
        "eligibility_rules": {"min_eligible_days_factor": 0.50},
    }

    result = calculate_growth_pool_distribution(
        total_pool_amount=1000000.0,
        employees_data=sample_employees,
        policy_config=policy_config,
    )

    assert result["status"] == "success"
    assert result["total_growth_pool"] == 1000000.0
    assert result["equal_share_pool"] == 300000.0
    assert result["contribution_share_pool"] == 700000.0
    assert result["eligible_employees"] == 5
    assert result["ineligible_employees"] == 1

    # Ineligible employee gets exactly 0
    ineligible_emp = next(e for e in result["employees"] if e["employee_id"] == "EMP006")
    assert ineligible_emp["is_eligible"] is False
    assert ineligible_emp["final_incentive_amount"] == 0.0

    # Total distributed equal share must equal ~300,000 (within 50 paise due to rounding)
    assert abs(result["total_distributed_equal"] - 300000.0) < 1.0

    # Total distributed contribution share must equal ~700,000
    assert abs(result["total_distributed_contrib"] - 700000.0) < 1.0

    # Grand total distributed must equal ~10,00,000
    assert abs(result["total_distributed"] - 1000000.0) < 2.0

    # Verify all 9 official departments from rcw_matrix appear in department_reports
    assert len(result["department_reports"]) == len(INITIAL_ROLE_FAMILIES_MATRIX)
    dept_by_key = {d["department_key"]: d for d in result["department_reports"]}
    assert set(dept_by_key.keys()) == set(INITIAL_ROLE_FAMILIES_MATRIX.keys())
    assert dept_by_key["hr"]["total_employees"] == 0
    assert dept_by_key["hr"]["eligible_employees"] == 0
    assert dept_by_key["hr"]["total_payout"] == 0.0

    # Rahul Sharma has highest contribution points -> receives highest contribution share
    emp1 = next(e for e in result["employees"] if e["employee_id"] == "EMP001")
    assert emp1["final_incentive_amount"] > 200000.0
    assert emp1["equal_share_amount"] > 0
    assert emp1["contribution_share_amount"] > 0
    assert round(emp1["equal_share_amount"] + emp1["contribution_share_amount"], 2) == emp1["final_incentive_amount"]


def test_position_level_mapping_and_director_owner_ineligibility():
    """Verify L1/L2/L3/Not Eligible mapping across all specified positions."""
    # L1: Intern, Trainee (if eligible), Associate, Executive
    assert resolve_employee_level(designation="Intern") == "L1"
    assert resolve_employee_level(designation="Trainee") == "L1"
    assert resolve_employee_level(designation="Associate") == "L1"
    assert resolve_employee_level(designation="Hr Executive", rbac_role="hr_executive", role="hr_executive") == "L1"
    assert resolve_employee_level(rbac_role="sales_executive", role="employee") == "L1"

    # L2: Senior Executive, Senior Counsellor, Senior Developer, Senior Accountant
    assert resolve_employee_level(designation="Senior Executive") == "L2"
    assert resolve_employee_level(designation="Senior Counsellor") == "L2"
    assert resolve_employee_level(designation="Senior Developer") == "L2"
    assert resolve_employee_level(designation="Senior Accountant") == "L2"

    # L3: Lead, Manager, Team Leader, Department Head
    assert resolve_employee_level(designation="Lead") == "L3"
    assert resolve_employee_level(designation="Manager") == "L3"
    assert resolve_employee_level(designation="Team Leader") == "L3"
    assert resolve_employee_level(designation="Department Head") == "L3"
    assert resolve_employee_level(designation="HR Head", rbac_role="hr_head", role="hr_head") == "L3"
    assert resolve_employee_level(rbac_role="sales_manager", role="manager") == "L3"

    # Director / Owner: Not Eligible
    assert resolve_employee_level(designation="Director") == NOT_ELIGIBLE_LEVEL_CODE
    assert resolve_employee_level(designation="Owner") == NOT_ELIGIBLE_LEVEL_CODE
    assert resolve_employee_level(rbac_role="admin_owner", role="admin_owner") == NOT_ELIGIBLE_LEVEL_CODE
    assert resolve_employee_level(rbac_role="admin", role="admin") == NOT_ELIGIBLE_LEVEL_CODE

    # Distribution excludes Director/Owner and respects Trainee eligibility
    employees = [
        {"id": "E1", "name": "HR Exec", "department_key": "hr", "designation": "HR Executive", "quarterly_kpi_score": 90.0, "eligible_days_factor": 1.0, "status": "active"},
        {"id": "E2", "name": "Sr Dev", "department_key": "it", "designation": "Senior Developer", "quarterly_kpi_score": 90.0, "eligible_days_factor": 1.0, "status": "active"},
        {"id": "E3", "name": "HR Head", "department_key": "hr", "designation": "HR Head", "quarterly_kpi_score": 90.0, "eligible_days_factor": 1.0, "status": "active"},
        {"id": "E4", "name": "Eligible Trainee", "department_key": "sales", "designation": "Trainee", "quarterly_kpi_score": 85.0, "eligible_days_factor": 1.0, "status": "active"},
        {"id": "E5", "name": "Ineligible Trainee", "department_key": "sales", "designation": "Trainee", "incentive_eligible": False, "quarterly_kpi_score": 85.0, "eligible_days_factor": 1.0, "status": "active"},
        {"id": "E6", "name": "Director", "department_key": "sales", "designation": "Director", "quarterly_kpi_score": 100.0, "eligible_days_factor": 1.0, "status": "active"},
        {"id": "E7", "name": "Owner", "department_key": "sales", "designation": "Owner", "quarterly_kpi_score": 100.0, "eligible_days_factor": 1.0, "status": "active"},
    ]
    res = calculate_growth_pool_distribution(
        total_pool_amount=100000.0,
        employees_data=employees,
        policy_config={
            "rcw_matrix": INITIAL_ROLE_FAMILIES_MATRIX,
            "level_factors": DEFAULT_LEVEL_FACTORS,
            "performance_multiplier_slabs": DEFAULT_PERFORMANCE_MULTIPLIERS,
            "eligibility_rules": {"min_eligible_days_factor": 0.50},
        },
    )
    by_id = {e["employee_id"]: e for e in res["employees"]}
    assert by_id["E1"]["level_code"] == "L1" and by_id["E1"]["is_eligible"] is True
    assert by_id["E2"]["level_code"] == "L2" and by_id["E2"]["is_eligible"] is True
    assert by_id["E3"]["level_code"] == "L3" and by_id["E3"]["is_eligible"] is True
    assert by_id["E4"]["level_code"] == "L1" and by_id["E4"]["is_eligible"] is True
    assert by_id["E5"]["level_code"] == "L1" and by_id["E5"]["is_eligible"] is False and by_id["E5"]["final_incentive_amount"] == 0.0
    assert by_id["E6"]["level_code"] == NOT_ELIGIBLE_LEVEL_CODE and by_id["E6"]["is_eligible"] is False and by_id["E6"]["final_incentive_amount"] == 0.0
    assert by_id["E7"]["level_code"] == NOT_ELIGIBLE_LEVEL_CODE and by_id["E7"]["is_eligible"] is False and by_id["E7"]["final_incentive_amount"] == 0.0

    # Verify D4 default level factors (L1=1.00, L2=1.25, L3=1.50, Director/Owner=0.00)
    assert by_id["E1"]["level_factor"] == 1.00
    assert by_id["E2"]["level_factor"] == 1.25
    assert by_id["E3"]["level_factor"] == 1.50
    assert by_id["E6"]["level_factor"] == 0.00


def test_custom_admin_edited_rules_affect_calculation():
    """Verify that custom edited split, level factors, value weights, and equal_share_eligible slabs drive calculation."""
    custom_policy = {
        "rcw_matrix": INITIAL_ROLE_FAMILIES_MATRIX,
        "value_factor_weights": {"F1": 0.40, "F2": 0.20, "F3": 0.20, "F4": 0.10, "F5": 0.10},
        "level_factors": [
            {"level_code": "L1", "level_name": "Exec", "level_factor": 1.00, "is_eligible": True, "match_keywords": ["executive"]},
            {"level_code": "L2", "level_name": "Sr", "level_factor": 1.40, "is_eligible": True, "match_keywords": ["senior"]},
            {"level_code": "L3", "level_name": "Lead", "level_factor": 1.80, "is_eligible": True, "match_keywords": ["head"]},
            {"level_code": NOT_ELIGIBLE_LEVEL_CODE, "level_name": "Owner", "level_factor": 0.00, "is_eligible": False, "match_keywords": ["owner"]},
        ],
        "performance_multiplier_slabs": [
            {"grade": "A+", "min_score": 90.0, "max_score": 100.0, "multiplier": 1.50, "equal_share_eligible": True},
            {"grade": "C", "min_score": 60.0, "max_score": 89.99, "multiplier": 0.50, "equal_share_eligible": False},
        ],
        "equal_share_split": 0.40,
        "contribution_share_split": 0.60,
        "eligibility_rules": {"min_eligible_days_factor": 0.50},
    }
    emps = [
        {"id": "A", "name": "Top Senior", "department_key": "sales", "designation": "Senior Executive", "quarterly_kpi_score": 95.0, "eligible_days_factor": 1.0, "status": "active"},
        {"id": "B", "name": "No Equal Share", "department_key": "hr", "designation": "HR Executive", "quarterly_kpi_score": 75.0, "eligible_days_factor": 1.0, "status": "active"},
    ]
    res = calculate_growth_pool_distribution(100000.0, emps, custom_policy)
    assert res["equal_share_pool"] == 40000.0
    assert res["contribution_share_pool"] == 60000.0
    by_id = {e["employee_id"]: e for e in res["employees"]}
    assert by_id["A"]["level_factor"] == 1.40
    assert by_id["A"]["equal_share_amount"] == 40000.0
    # B has equal_share_eligible=False, but multiplier=0.50 so receives Contribution Share only!
    assert by_id["B"]["equal_share_eligible"] is False
    assert by_id["B"]["equal_share_amount"] == 0.0
    assert by_id["B"]["contribution_share_amount"] > 0.0
