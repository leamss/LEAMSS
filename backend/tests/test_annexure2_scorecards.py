"""Unit tests for Annexure 2: Quarterly Scorecard Templates & Department Activity Engine."""

import pytest
import pytest_asyncio
from core.scorecard_templates import (
    ANNEXURE_2_DEPARTMENT_TEMPLATES,
    COMMON_KPIS_CONFIG,
    normalize_department,
    compute_kpi_score,
    resolve_employee_scorecard,
)
from core.database import users_col, scorecard_overrides_col


def test_department_templates_structure_and_points():
    """Verify all 9 departments have exactly 50 total role points and 4 KPIs."""
    expected_departments = [
        "sales",
        "case_management",
        "operations",
        "marketing",
        "it",
        "accounts",
        "hr",
        "trainers",
        "front_office",
    ]

    for dept_key in expected_departments:
        assert dept_key in ANNEXURE_2_DEPARTMENT_TEMPLATES, f"Missing template for {dept_key}"
        dept_data = ANNEXURE_2_DEPARTMENT_TEMPLATES[dept_key]
        assert dept_data["total_role_points"] == 50.0

        role_kpis = dept_data["role_kpis"]
        assert len(role_kpis) == 4, f"{dept_key} should have 4 KPIs"

        sum_points = sum(kpi["max_points"] for kpi in role_kpis)
        assert sum_points == 50.0, f"{dept_key} KPIs sum to {sum_points}, expected 50.0"

        # Check each KPI has required metadata
        for kpi in role_kpis:
            assert "key" in kpi
            assert "label" in kpi
            assert "max_points" in kpi
            assert "type" in kpi
            assert "unit" in kpi
            assert "default_target" in kpi
            assert "default_actual" in kpi
            assert "description" in kpi
            assert "activity_source" in kpi


def test_common_kpis_structure_and_points():
    """Verify Common KPIs blocks total exactly 50 points."""
    assert COMMON_KPIS_CONFIG["total_common_points"] == 50.0
    blocks = COMMON_KPIS_CONFIG["blocks"]
    assert len(blocks) == 3

    block_map = {b["block_id"]: b for b in blocks}
    assert "quality_and_compliance" in block_map
    assert "one_leamss_teamwork" in block_map
    assert "discipline_and_learning" in block_map

    assert block_map["quality_and_compliance"]["max_points"] == 20.0
    assert block_map["one_leamss_teamwork"]["max_points"] == 15.0
    assert block_map["discipline_and_learning"]["max_points"] == 15.0

    total_pts = sum(b["max_points"] for b in blocks)
    assert total_pts == 50.0


def test_department_normalization():
    """Verify department normalization handles aliases and variations."""
    assert normalize_department("Sales", "sales_consultant") == "sales"
    assert normalize_department("Case Processing", "case_manager") == "case_management"
    assert normalize_department("Operations", "doc_verifier") == "operations"
    assert normalize_department("Digital Marketing", "seo_specialist") == "marketing"
    assert normalize_department("IT Engineering", "software_engineer") == "it"
    assert normalize_department("Finance & Accounts", "accountant") == "accounts"
    assert normalize_department("Human Resources", "hr_executive") == "hr"
    assert normalize_department("Coaching", "ielts_trainer") == "trainers"
    assert normalize_department("Front Desk", "receptionist") == "front_office"


def test_kpi_score_computation():
    """Test standard scoring rules (min 50% gate, higher vs lower target)."""
    # Higher is better: 100% target met
    assert compute_kpi_score("higher", 15.0, 100.0, 100.0) == 15.0
    # Higher is better: 80% met
    assert compute_kpi_score("higher", 20.0, 100.0, 80.0) == 16.0
    # Higher is better: below 50% -> 0
    assert compute_kpi_score("higher", 20.0, 100.0, 40.0) == 0.0

    # Lower is better: at or below target gets full points
    assert compute_kpi_score("lower", 10.0, 3.0, 1.2) == 10.0
    # Lower is better: above target gets pro-rated
    assert compute_kpi_score("lower", 10.0, 3.0, 4.0) == 7.5


@pytest.mark.asyncio
async def test_resolve_employee_scorecard_calculation():
    """Test full scorecard computation for an employee across departments."""
    fake_user = {
        "id": "test_emp_001",
        "name": "Pooja Sharma",
        "department": "hr",
        "rbac_role": "hr_executive",
        "designation": "HR Executive",
    }
    bounds = {
        "label": "Q1 2026 (Jan - Mar 2026)",
        "period_key": "quarterly_2026_1",
    }

    # 1. Test HR Department Scorecard (Full Day Factor 1.0)
    scorecard = await resolve_employee_scorecard(
        user_id="test_emp_001",
        user=fake_user,
        bounds=bounds,
        day_factor_elapsed=1.0,
        punctuality_rate=100.0,
        late_penalties=0,
    )

    assert scorecard["department_key"] == "hr"
    assert scorecard["department_name"] == "HR"
    assert scorecard["role_kpis_max"] == 50.0
    assert scorecard["common_kpis_max"] == 50.0
    assert len(scorecard["role_kpis"]) == 4
    assert len(scorecard["common_kpis"]) == 3
    assert 0.0 <= scorecard["total_score"] <= 100.0

    # Check Discipline and Learning linked to Day Factor
    discipline_block = next(b for b in scorecard["common_kpis"] if b["block_id"] == "discipline_and_learning")
    df_metric = next(m for m in discipline_block["metrics"] if m["key"] == "attendance_day_factor")
    assert df_metric["points_awarded"] == 5.0
    assert df_metric["achievement_pct"] == 100.0

    # 2. Test Department Template Switcher Override (e.g. Sales)
    sales_scorecard = await resolve_employee_scorecard(
        user_id="test_emp_001",
        user=fake_user,
        bounds=bounds,
        day_factor_elapsed=0.8,
        punctuality_rate=90.0,
        late_penalties=1,
        department_override="sales",
    )

    assert sales_scorecard["department_key"] == "sales"
    assert sales_scorecard["department_name"] == "Sales"
    assert len(sales_scorecard["role_kpis"]) == 4
    assert sales_scorecard["role_kpis"][0]["key"] == "collections"
    assert sales_scorecard["role_kpis"][0]["max_points"] == 20.0
    assert 0.0 <= sales_scorecard["total_score"] <= 100.0


@pytest.mark.asyncio
async def test_role_and_common_kpi_overrides_full_100_points():
    """Verify editing both Role KPIs and Common KPIs (all 100 points) via scorecard_overrides_col."""
    uid = "test-kpi-100-ovr"
    period_key = "2026-Q4"
    await scorecard_overrides_col.delete_many({"user_id": uid})
    try:
        await scorecard_overrides_col.insert_one({
            "user_id": uid,
            "period": period_key,
            "role_kpis": {
                "collections": {"target": 1000000.0, "actual": 1000000.0},
                "conversion_rate": {"target": 15.0, "actual": 15.0},
                "followup_compliance": {"target": 95.0, "actual": 95.0},
                "refund_rate": {"target": 3.0, "actual": 1.0},
            },
            "common_kpis": {
                "sop_compliance": 10.0,
                "error_free_execution": 10.0,
                "cross_functional_support": 10.0,
                "peer_responsiveness": 5.0,
                "attendance_day_factor": 5.0,
                "punctuality_shift_discipline": 5.0,
                "learning_skill_development": 5.0,
            },
        })
        sc = await resolve_employee_scorecard(
            user_id=uid,
            user={"id": uid, "department": "sales", "designation": "Sales Executive"},
            bounds={"label": "Quarter 4 (2026)", "period_key": period_key},
            day_factor_elapsed=0.4,
            punctuality_rate=50.0,
            late_penalties=2,
        )
        assert sc["role_kpis_points"] == 50.0
        assert sc["common_kpis_points"] == 50.0
        assert sc["total_score"] == 100.0
    finally:
        await scorecard_overrides_col.delete_many({"user_id": uid})
