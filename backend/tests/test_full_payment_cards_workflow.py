import pytest
import uuid
from datetime import datetime, timezone
from pymongo import MongoClient
import httpx
from server import app
from core.auth import create_access_token, build_token_payload

@pytest.mark.asyncio
async def test_full_payment_cards_appear_in_admin_and_partner_portals():
    client = MongoClient("mongodb://localhost:27017")
    db = client["leamss"]

    partner = db.users.find_one({"role": "partner"})
    assert partner is not None, "Partner user not found"
    admin = db.users.find_one({"role": "admin"})
    assert admin is not None, "Admin user not found"

    partner_token = create_access_token(build_token_payload(partner))
    admin_token = create_access_token(build_token_payload(admin))

    test_id = str(uuid.uuid4())
    client_user_id = str(uuid.uuid4())
    sale_id = str(uuid.uuid4())
    pa_number = f"PA-PAY-{test_id[:6].upper()}"

    now = datetime.now(timezone.utc)

    # 1. Create client user
    client_user = {
        "id": client_user_id,
        "email": f"full_pay_{test_id[:8]}@example.com",
        "name": "Full Payment Test Client",
        "role": "client",
        "status": "active",
        "created_at": now
    }
    db.users.insert_one(client_user)

    # 2. Create a pre-assessment at proposal_sent with pre-assessment fee paid & consent given
    test_pa = {
        "id": test_id,
        "pa_number": pa_number,
        "custom_id": pa_number,
        "partner_id": partner["id"],
        "partner_name": partner.get("name", "Partner User"),
        "created_by_user_id": partner["id"],
        "client_user_id": client_user_id,
        "client_name": client_user["name"],
        "client_email": client_user["email"],
        "client_mobile": "+91 9876543210",
        "country": "Canada",
        "service_type": "PR",
        "product_name": "Canada Express Entry",
        "stage": "proposal_sent",
        "sale_type": "standard",
        "fee_payment_status": "paid",
        "pre_assessment_fee": 1500,
        "fee_amount_paid": 1500.0,
        "proposal_fee": 50000.0,
        "proposal_amount_paid": 0.0,
        "proposal_amount_pending": 50000.0,
        "proposal_consent_given": True,
        "sale_id": sale_id,
        "proposal_payment_parts": [
            {
                "index": 0,
                "label": "Full Payment",
                "amount": 50000.0,
                "status": "pending",
                "due_date": "2026-11-01"
            }
        ],
        "created_at": now,
        "updated_at": now
    }
    db.pre_assessments.insert_one(test_pa)

    # 3. Create the linked sale
    test_sale = {
        "id": sale_id,
        "pre_assessment_id": test_id,
        "client_id": client_user_id,
        "client_name": test_pa["client_name"],
        "client_email": test_pa["client_email"],
        "partner_id": partner["id"],
        "service_type": "Canada Express Entry",
        "fee_amount": 50000.0,
        "amount_received": 0.0,
        "pending_amount": 50000.0,
        "payment_status": "pending",
        "status": "approved",
        "payment_parts": [
            {
                "index": 0,
                "label": "Full Payment",
                "amount": 50000.0,
                "status": "pending",
                "due_date": "2026-11-01"
            }
        ],
        "payment_history": [],
        "created_at": now,
        "updated_at": now
    }
    db.sales.insert_one(test_sale)

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver/api") as http:
            # 4. Simulate client completing the full payment via client portal mock pay
            client_token = create_access_token(build_token_payload(client_user))

            pay_resp = await http.post(
                f"/pre-assess-portal/client/mock-pay-proposal/{test_id}",
                headers={"Authorization": f"Bearer {client_token}"}
            )
            assert pay_resp.status_code == 200, f"Client mock payment failed: {pay_resp.text}"
            pay_data = pay_resp.json()
            assert pay_data.get("ok") is True
            assert pay_data.get("fully_paid") is True
            assert pay_data.get("stage") == "awaiting_final_approval"

            # 5. Verify DB state is awaiting_final_approval with full payment details
            db_pa = db.pre_assessments.find_one({"id": test_id})
            assert db_pa["stage"] == "awaiting_final_approval"
            assert db_pa["proposal_status"] == "paid"
            assert db_pa["proposal_amount_paid"] == 50000.0
            assert db_pa["proposal_amount_pending"] == 0

            # 6. Check Admin Portal queue: GET /api/pre-assessment/admin/queue
            admin_q_resp = await http.get(
                "/pre-assessment/admin/queue",
                headers={"Authorization": f"Bearer {admin_token}"}
            )
            assert admin_q_resp.status_code == 200, f"Admin queue fetch failed: {admin_q_resp.text}"
            admin_items = admin_q_resp.json()
            admin_matching = [p for p in admin_items if p["id"] == test_id]
            assert len(admin_matching) == 1, "Pre-assessment not found in Admin queue"
            admin_card = admin_matching[0]
            assert admin_card["stage"] == "awaiting_final_approval"
            assert admin_card["client_name"] == "Full Payment Test Client"
            assert admin_card["proposal_amount_paid"] == 50000.0
            assert admin_card["pre_assessment_fee"] == 1500
            assert admin_card["fee_payment_status"] == "paid"

            # 7. Check Partner Portal assessments: GET /api/pre-assessment/my-assessments?stage=awaiting_final_approval
            partner_resp = await http.get(
                "/pre-assessment/my-assessments?stage=awaiting_final_approval",
                headers={"Authorization": f"Bearer {partner_token}"}
            )
            assert partner_resp.status_code == 200, f"Partner assessments fetch failed: {partner_resp.text}"
            partner_items = partner_resp.json()
            partner_matching = [p for p in partner_items if p["id"] == test_id]
            assert len(partner_matching) == 1, "Pre-assessment not found in Partner awaiting_final_approval list"
            partner_card = partner_matching[0]
            assert partner_card["stage"] == "awaiting_final_approval"
            assert partner_card["proposal_amount_paid"] == 50000.0

            # 8. Check stats overview includes awaiting_final_approval
            stats_resp = await http.get(
                "/pre-assessment/stats/overview",
                headers={"Authorization": f"Bearer {partner_token}"}
            )
            assert stats_resp.status_code == 200
            stats = stats_resp.json()
            assert stats.get("awaiting_final_approval", 0) >= 1

            # 9. Admin final approval: POST /api/pre-assess-portal/admin/approve-final/{test_id}
            approve_resp = await http.post(
                f"/pre-assess-portal/admin/approve-final/{test_id}",
                headers={"Authorization": f"Bearer {admin_token}"},
                json={}
            )
            assert approve_resp.status_code == 200, f"Admin approve-final failed: {approve_resp.text}"
            approve_data = approve_resp.json()
            assert approve_data.get("ok") is True
            assert "case_code" in approve_data

            # 10. Verify PA is now case_created
            db_pa_final = db.pre_assessments.find_one({"id": test_id})
            assert db_pa_final["stage"] == "case_created"
            assert db_pa_final.get("case_id") is not None

    finally:
        # Cleanup
        db.pre_assessments.delete_one({"id": test_id})
        db.sales.delete_one({"id": sale_id})
        db.users.delete_one({"id": client_user_id})
        db.cases.delete_many({"pre_assessment_id": test_id})
        db.notifications.delete_many({"message": {"$regex": test_id}})
