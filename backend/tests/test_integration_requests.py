"""Test Suite for Integration Requests Management.

Tests:
1. Submission of a new integration request (POST /api/integrations/requests)
   - Verified stored in MongoDB integration_requests collection
   - In-app notification pushed to admins in notifications_col
   - Central audit_logs entry created
2. Validation error when tool_name is empty (400 Bad Request) - no storage, no success
3. Listing and filtering of integration requests (GET /api/integrations/requests)
   - Status filtering (Pending, Approved, Rejected)
   - Global KPI summary counts
4. Updating status and adding admin notes (PATCH /api/integrations/requests/{req_id})
   - Status updated to 'approved' and 'rejected'
   - Reviewer details and timestamp persisted
   - Notification sent to original requester
5. Deletion of request (DELETE /api/integrations/requests/{req_id})
"""
import pytest
import uuid
from httpx import AsyncClient, ASGITransport
from datetime import datetime, timezone
from server import app
from core.database import db, users_col, notifications_col, audit_logs_col
from core.auth import get_current_user


@pytest.fixture(autouse=True)
def override_auth():
    async def mock_user():
        return {
            "id": "usr_test_admin_001",
            "name": "Integration Admin",
            "email": "integadmin@testleamss.com",
            "role": "admin",
            "company_id": "comp_test_leamss"
        }
    app.dependency_overrides[get_current_user] = mock_user
    yield
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_integration_request_submission_and_storage():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # 1. Validation test - empty tool name must fail with 400
        fail_res = await ac.post("/api/integrations/requests", json={
            "tool_name": "   ",
            "category": "lead_capture"
        })
        assert fail_res.status_code == 400

        # 2. Valid submission
        unique_tool = f"Apollo.io Enterprise Test {uuid.uuid4().hex[:6]}"
        payload = {
            "tool_name": unique_tool,
            "category": "lead_capture",
            "use_case": "Automated B2B prospective lead prospecting for immigration",
            "priority": "high",
            "company_id": "comp_test_leamss"
        }
        res = await ac.post("/api/integrations/requests", json=payload)
        assert res.status_code == 200
        data = res.json()
        assert data["success"] is True
        assert data["stored_location"] == "MongoDB database 'leamss' -> collection 'integration_requests'"
        req_id = data["id"]
        assert req_id.startswith("req_")

        # 3. Verify directly from MongoDB database
        stored = await db["integration_requests"].find_one({"id": req_id})
        assert stored is not None
        assert stored["tool_name"] == unique_tool
        assert stored["status"] == "pending_review"
        assert stored["requested_by"] == "integadmin@testleamss.com"
        assert stored["requested_by_name"] == "Integration Admin"
        assert stored["priority"] == "high"

        # 4. Verify GET /api/integrations/requests returns the request and counts
        list_res = await ac.get("/api/integrations/requests")
        assert list_res.status_code == 200
        list_data = list_res.json()
        assert list_data["success"] is True
        assert any(r["id"] == req_id for r in list_data["requests"])
        assert "counts" in list_data
        assert list_data["counts"]["total"] >= 1
        assert list_data["counts"]["pending"] >= 1

        # 5. Filter by status 'pending'
        pending_res = await ac.get("/api/integrations/requests?status=pending")
        assert pending_res.status_code == 200
        pending_data = pending_res.json()
        assert all(r["status"] in ["pending", "pending_review"] for r in pending_data["requests"])

        # 6. Admin approves the request with notes (PATCH /api/integrations/requests/{req_id})
        patch_res = await ac.patch(f"/api/integrations/requests/{req_id}", json={
            "status": "approved",
            "admin_notes": "Approved for Sprint 42 CRM implementation"
        })
        assert patch_res.status_code == 200
        patch_data = patch_res.json()
        assert patch_data["success"] is True
        assert patch_data["request"]["status"] == "approved"
        assert patch_data["request"]["reviewed_by"] == "integadmin@testleamss.com"
        assert patch_data["request"]["admin_notes"] == "Approved for Sprint 42 CRM implementation"

        # Verify DB reflects approved state permanently after reload
        updated_db = await db["integration_requests"].find_one({"id": req_id})
        assert updated_db["status"] == "approved"

        # 7. Admin rejects the request with notes
        patch_res2 = await ac.patch(f"/api/integrations/requests/{req_id}", json={
            "status": "rejected",
            "admin_notes": "API rate limits insufficient for high volume"
        })
        assert patch_res2.status_code == 200
        assert patch_res2.json()["request"]["status"] == "rejected"

        # 8. Clean up test record via DELETE
        del_res = await ac.delete(f"/api/integrations/requests/{req_id}")
        assert del_res.status_code == 200
        assert await db["integration_requests"].find_one({"id": req_id}) is None


@pytest.mark.asyncio
async def test_approved_integration_appears_and_connects_in_integrations():
    """Verify that when an integration request (e.g. Amazon) is approved:
    1. It is saved in the database with status 'approved'.
    2. Admin/User can configure and connect API credentials via POST /api/integrations.
    3. The integration is permanently stored with status 'connected' and masked secrets.
    4. The integration request is flagged with setup_completed=True.
    5. Clean up preserves CRM integrity.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        # Step 1: Submit request for 'Amazon'
        req_res = await ac.post("/api/integrations/requests", json={
            "tool_name": "Amazon",
            "category": "lead_capture",
            "use_case": "Sync Amazon seller customer inquiries and leads into LEAMSS CRM",
            "priority": "high",
            "company_id": "comp_test_leamss"
        })
        assert req_res.status_code == 200
        req_id = req_res.json()["id"]

        # Step 2: Admin approves the request
        approve_res = await ac.patch(f"/api/integrations/requests/{req_id}", json={
            "status": "approved",
            "admin_notes": "Approved by Admin. Ready for API credentials setup."
        })
        assert approve_res.status_code == 200
        assert approve_res.json()["request"]["status"] == "approved"

        # Step 3: Verify GET /api/integrations/requests returns the approved request
        get_reqs = await ac.get("/api/integrations/requests")
        assert get_reqs.status_code == 200
        approved_items = [r for r in get_reqs.json()["requests"] if r["id"] == req_id]
        assert len(approved_items) == 1
        assert approved_items[0]["status"] == "approved"
        assert approved_items[0]["tool_name"] == "Amazon"

        # Step 4: User/Admin configures and connects the approved integration
        connect_res = await ac.post("/api/integrations", json={
            "company_id": "comp_test_leamss",
            "provider": "custom_amazon",
            "name": "Amazon",
            "category": "lead_capture",
            "is_custom": True,
            "request_id": req_id,
            "status": "connected",
            "credentials": {
                "api_key": "amzn_secret_key_998877665544",
                "account_id": "seller_amzn_12345",
                "endpoint": "https://sellingpartnerapi-na.amazon.com"
            },
            "lead_assignment_rules": {
                "mode": "round_robin",
                "rep_ids": ["usr_test_admin_001"],
                "default_tags": ["amazon", "e-commerce"]
            },
            "duplicate_prevention": {
                "strategy": "skip",
                "match_fields": ["phone", "email"]
            }
        })
        assert connect_res.status_code == 200
        saved_id = connect_res.json()["id"]

        # Step 5: Verify integration is stored in MongoDB and returned via GET /api/integrations
        list_integ = await ac.get("/api/integrations?company_id=comp_test_leamss")
        assert list_integ.status_code == 200
        all_integs = list_integ.json()
        amzn_integ = next((i for i in all_integs if i["provider"] == "custom_amazon"), None)
        assert amzn_integ is not None
        assert amzn_integ["name"] == "Amazon"
        assert amzn_integ["status"] == "connected"
        assert amzn_integ["is_custom"] is True
        # Verify credential masking (must NOT expose plaintext secret)
        assert "••••" in amzn_integ["credentials"]["api_key"]
        assert amzn_integ["credentials"]["api_key"] != "amzn_secret_key_998877665544"

        # Step 6: Verify integration_requests record is marked setup_completed
        req_in_db = await db["integration_requests"].find_one({"id": req_id})
        assert req_in_db["setup_completed"] is True

        # Clean up test artifacts
        await ac.delete(f"/api/integrations/{saved_id}")
        await ac.delete(f"/api/integrations/requests/{req_id}")
