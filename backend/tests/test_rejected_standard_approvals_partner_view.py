import pytest
import uuid
from datetime import datetime, timezone
from pymongo import MongoClient
import httpx
from server import app
from core.auth import create_access_token, build_token_payload

@pytest.mark.asyncio
async def test_rejected_standard_sale_appears_in_partner_rejected_section():
    client = MongoClient("mongodb://localhost:27017")
    db = client["leamss"]

    partner = db.users.find_one({"role": "partner"})
    assert partner is not None, "Partner user not found"
    admin = db.users.find_one({"role": "admin"})
    assert admin is not None, "Admin user not found"

    partner_token = create_access_token(build_token_payload(partner))
    admin_token = create_access_token(build_token_payload(admin))

    test_id = str(uuid.uuid4())
    pa_number = f"PA-TEST-{test_id[:6].upper()}"

    test_pa = {
        "id": test_id,
        "pa_number": pa_number,
        "custom_id": pa_number,
        "partner_id": partner["id"],
        "partner_name": partner.get("name", "Partner User"),
        "created_by_user_id": partner["id"],
        "client_name": "Test Rejected Client",
        "client_email": f"test_rejected_{test_id[:8]}@example.com",
        "country": "Australia",
        "service_type": "PR",
        "product_name": "Australia PR Skilled Worker",
        "stage": "documents_submitted",
        "sale_type": "standard",
        "fee_payment_status": "paid",
        "pre_assessment_fee": 999,
        "fee_amount_paid": 999.0,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc)
    }

    db.pre_assessments.insert_one(test_pa)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver/api") as http:
            # 1. Admin rejects the first approval in standard sale approvals
            reject_resp = await http.put(
                f"/pre-assessment/{test_id}/review",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={
                    "decision": "rejected",
                    "reason": "Documents inadequate for skilled worker stream",
                    "notes": "Please provide certified transcripts"
                }
            )
            assert reject_resp.status_code == 200, f"Rejection failed: {reject_resp.text}"

            # 2. Check pre-assessment in DB
            db_pa = db.pre_assessments.find_one({"id": test_id})
            assert db_pa["admin_decision"] == "rejected"
            assert db_pa["standard_sale_approval_status"] == "rejected"
            assert "Documents inadequate" in (db_pa.get("admin_reason") or db_pa.get("standard_sale_approval_remarks") or "")

            # 3. Check Partner endpoint GET /api/pre-assessment/my-assessments?stage=rejected
            pa_resp = await http.get(
                "/pre-assessment/my-assessments?stage=rejected",
                headers={"Authorization": f"Bearer {partner_token}"}
            )
            assert pa_resp.status_code == 200
            rejected_items = pa_resp.json()
            matching = [p for p in rejected_items if p["id"] == test_id]
            assert len(matching) == 1, f"Rejected PA not found in partner's rejected stage: {rejected_items}"
            assert matching[0]["admin_decision"] == "rejected"
            assert matching[0]["standard_sale_approval_status"] == "rejected"

            # 4. Check stats/overview
            stats_resp = await http.get(
                "/pre-assessment/stats/overview",
                headers={"Authorization": f"Bearer {partner_token}"}
            )
            assert stats_resp.status_code == 200
            stats_data = stats_resp.json()
            assert stats_data.get("rejected", 0) >= 1

            # 5. Partner resubmits for approval
            resend_resp = await http.post(
                f"/pre-assess-portal/partner/resend-approval/{test_id}",
                headers={"Authorization": f"Bearer {partner_token}"}
            )
            assert resend_resp.status_code == 200, f"Resend failed: {resend_resp.text}"

            # Verify PA is back in documents_submitted
            db_pa_after = db.pre_assessments.find_one({"id": test_id})
            assert db_pa_after["stage"] == "documents_submitted"
            assert db_pa_after["admin_decision"] is None
            assert db_pa_after["standard_sale_approval_status"] is None

    finally:
        db.pre_assessments.delete_one({"id": test_id})
        client.close()
