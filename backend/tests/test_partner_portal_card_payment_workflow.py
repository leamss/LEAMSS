import os
import sys
import uuid
import pytest
import httpx
from pymongo import MongoClient
from server import app
from core.auth import create_access_token, build_token_payload

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")


@pytest.fixture(scope="module")
def sync_db():
    client = MongoClient(MONGO_URL)
    return client[DB_NAME]


@pytest.mark.asyncio
async def test_payment_updates_correct_pa_and_removes_from_pending_cards(sync_db):
    """
    Verify:
    1. Multiple PAs for same client do not cross-pollinate.
    2. When full payment completes, the correct PA is marked fully paid and stage transitions to proposal_paid.
    3. The completed PA is NOT returned under package_selected pending list.
    """
    partner = sync_db.users.find_one({"role": "partner"})
    assert partner is not None
    partner_token = create_access_token(build_token_payload(partner))
    headers = {"Authorization": f"Bearer {partner_token}"}

    unique = uuid.uuid4().hex[:8]
    client_email = f"test_client_{unique}@example.com"
    pa1_id = f"pa1_{unique}"
    pa2_id = f"pa2_{unique}"
    sale_id = f"sale_{unique}"

    # PA 1: Older assessment in proposal_sent
    sync_db["pre_assessments"].insert_one({
        "id": pa1_id,
        "pa_number": f"PA-OLDER-{unique[:6].upper()}",
        "client_name": f"Client {unique}",
        "client_email": client_email,
        "stage": "proposal_sent",
        "proposal_fee": 50000.0,
        "proposal_amount_paid": 0.0,
        "proposal_amount_pending": 50000.0,
        "payment_method_configured": True,
        "proposal_payment_parts": [
            {"index": 0, "label": "Full Payment", "amount": 50000.0, "status": "pending"}
        ],
        "partner_id": "ebb9bf7d-9a3b-47fe-ad48-4119e06af267",
        "created_at": "2026-10-01T10:00:00Z"
    })

    # PA 2: Newer assessment with selected package
    sync_db["pre_assessments"].insert_one({
        "id": pa2_id,
        "pa_number": f"PA-NEWER-{unique[:6].upper()}",
        "client_name": f"Client {unique}",
        "client_email": client_email,
        "stage": "package_selected",
        "proposal_fee": 80000.0,
        "proposal_amount_paid": 0.0,
        "proposal_amount_pending": 80000.0,
        "sale_id": sale_id,
        "selected_package_snapshot": {"name": "VIP Package", "price": 80000.0},
        "proposal_payment_parts": [
            {"index": 0, "label": "1st Installment (50%)", "amount": 40000.0, "status": "pending"},
            {"index": 1, "label": "2nd Installment (50%)", "amount": 40000.0, "status": "locked"}
        ],
        "partner_id": "ebb9bf7d-9a3b-47fe-ad48-4119e06af267",
        "created_at": "2026-10-10T10:00:00Z"
    })

    # Create linked sale for PA 2
    sync_db["sales"].insert_one({
        "id": sale_id,
        "pre_assessment_id": pa2_id,
        "client_email": client_email,
        "client_name": f"Client {unique}",
        "fee_amount": 80000.0,
        "amount_received": 0.0,
        "pending_amount": 80000.0,
        "payment_status": "pending",
        "partner_id": "ebb9bf7d-9a3b-47fe-ad48-4119e06af267"
    })

    try:
        # Simulate successful payment of full 80,000 for sale_id
        from routers.payments import _process_successful_payment
        await _process_successful_payment(sale_id, 80000.0, f"PAY-{unique}")

        # 1. Verify PA 2 (the linked one) is updated properly
        pa2_after = sync_db["pre_assessments"].find_one({"id": pa2_id})
        assert pa2_after["stage"] in ("awaiting_final_approval", "proposal_paid"), f"Expected stage awaiting_final_approval, got {pa2_after['stage']}"
        assert pa2_after["proposal_amount_paid"] == 80000.0
        assert pa2_after["proposal_amount_pending"] == 0.0
        assert all(p["status"] == "paid" for p in pa2_after["proposal_payment_parts"])
        assert pa2_after["payment_method_configured"] is True

        # 2. Verify PA 1 was NOT modified by the payment
        pa1_after = sync_db["pre_assessments"].find_one({"id": pa1_id})
        assert pa1_after["proposal_amount_paid"] == 0.0
        assert pa1_after["stage"] == "proposal_sent"

        # 3. Verify Partner endpoint get_my_assessments
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver/api") as http:
            res = await http.get("/pre-assessment/my-assessments", headers=headers)
            assert res.status_code == 200
            items = res.json()
            item2 = next((x for x in items if x["id"] == pa2_id), None)
            assert item2 is not None
            assert item2["stage"] in ("awaiting_final_approval", "proposal_paid")
            assert item2["proposal_amount_paid"] == 80000.0

            # Verify PA 2 does not appear under ?stage=package_selected
            res_pkg = await http.get("/pre-assessment/my-assessments?stage=package_selected", headers=headers)
            assert res_pkg.status_code == 200
            pkg_items = res_pkg.json()
            assert not any(x["id"] == pa2_id for x in pkg_items), "Completed PA2 must not appear under package_selected"

    finally:
        sync_db["pre_assessments"].delete_many({"id": {"$in": [pa1_id, pa2_id]}})
        sync_db["sales"].delete_one({"id": sale_id})
        sync_db["payment_transactions"].delete_many({"session_id": f"PAY-{unique}"})
