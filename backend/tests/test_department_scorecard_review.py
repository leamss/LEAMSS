import pytest
from routers.performance import (
    get_department_scorecard_roster,
    approve_single_scorecard,
    bulk_approve_department_scorecards,
    ApproveScorecardPayload,
    BulkApproveDepartmentPayload,
)

@pytest.mark.asyncio
async def test_department_roster_and_approvals():
    admin_user = {"id": "usr-admin-01", "name": "Admin User", "role": "admin"}

    # 1. Fetch Department Roster
    roster_res = await get_department_scorecard_roster(
        period="quarterly",
        year=2026,
        quarter=4,
        current_user=admin_user,
    )
    assert roster_res["status"] == "success"
    assert "summary" in roster_res
    assert "departments" in roster_res
    assert len(roster_res["departments"]) >= 9
    assert len(roster_res["all_records"]) > 0

    first_emp = roster_res["all_records"][0]
    u_id = first_emp["user_id"]
    dept_key = first_emp["department_key"]
    period_key = roster_res["period_key"]

    # 2. Approve Single Scorecard
    app_payload = ApproveScorecardPayload(
        user_id=u_id,
        period=period_key,
        action="approve",
        notes="Admin approved for Q4",
    )
    single_res = await approve_single_scorecard(payload=app_payload, current_user=admin_user)
    assert single_res["status"] == "success"
    assert single_res["record"]["status"] == "approved"

    # 3. Bulk Approve Department Scorecards
    bulk_payload = BulkApproveDepartmentPayload(
        department=dept_key,
        period=period_key,
        action="approve",
        notes="Department bulk approved by HR Head",
    )
    bulk_res = await bulk_approve_department_scorecards(payload=bulk_payload, current_user=admin_user)
    assert bulk_res["status"] == "success"
    assert bulk_res["approved_count"] > 0
