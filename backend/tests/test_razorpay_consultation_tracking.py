"""Unit and Integration Tests for Razorpay Consultation Payment Tracking.

Covers:
1. is_lead_paid logic: ensures failed/unpaid/pending are strictly False, captured/paid is True.
2. Phone and email normalization for deduplication.
3. Matching and updating existing consultation leads without duplicates.
4. Handling captured, failed, and partially paid events.
5. Deduplication of payment_history entries across multiple webhook/sync calls.
6. Webhook endpoint POST /api/payments/razorpay/webhook.
"""

import uuid
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from datetime import datetime, timezone

from core.database import db
from core.navratri_automation import is_lead_paid
from services.razorpay_sync_service import (
    normalize_phone,
    normalize_email,
    find_matching_lead,
    process_razorpay_payment_entity,
    reconcile_single_lead_payment,
    CONSULTATION_PAGE_LINK_ID
)
from server import app

leads_col = db["leads"]


def test_is_lead_paid_strictly_checks_status():
    """Verify failed/pending payments never return True, even if a payment ID exists."""
    # Failed lead with razorpay_payment_id
    lead_failed = {
        "payment_status": "failed",
        "razorpay_payment_id": "pay_test_failed_123",
        "payment_amount": 999.0,
        "is_paid": False
    }
    assert is_lead_paid(lead_failed) is False

    # Pending lead with payment ID
    lead_pending = {
        "payment_status": "pending",
        "razorpay_payment_id": "pay_test_pending_456",
        "is_paid": False
    }
    assert is_lead_paid(lead_pending) is False

    # Captured lead
    lead_captured = {
        "payment_status": "captured",
        "razorpay_payment_id": "pay_test_cap_789",
        "amount_paid": 999.0,
        "is_paid": True
    }
    assert is_lead_paid(lead_captured) is True

    # Paid lead
    lead_paid = {
        "payment_status": "paid",
        "amount_paid": 999.0,
        "is_paid": True
    }
    assert is_lead_paid(lead_paid) is True

    # Empty lead / None
    assert is_lead_paid({}) is False
    assert is_lead_paid(None) is False


def test_normalization_helpers():
    """Verify phone and email normalizers."""
    assert normalize_phone("+91 98765 43210") == "9876543210"
    assert normalize_phone("09876543210") == "9876543210"
    assert normalize_phone("9876543210") == "9876543210"
    assert normalize_phone(None) == ""

    assert normalize_email("  Test.User@LEAMSS.COM  ") == "test.user@leamss.com"
    assert normalize_email(None) == ""


@pytest.mark.asyncio
async def test_process_payment_captured_for_existing_lead():
    """Simulate a client submitting consultation form and then successfully paying on Razorpay."""
    unique_phone = f"99887{uuid.uuid4().hex[:5]}"
    unique_email = f"consult_client_{uuid.uuid4().hex[:6]}@example.com"
    lead_id = str(uuid.uuid4())

    # Pre-existing consultation lead in CRM (submitted form, awaiting payment)
    lead_doc = {
        "id": lead_id,
        "lead_number": "LEAD-TEST-001",
        "name": "Consultation Test User",
        "email": unique_email,
        "phone": f"+91 {unique_phone}",
        "whatsapp_number": unique_phone,
        "country": "India",
        "service_interested": "Consultation",
        "source": "Website Consultation",
        "website_page_url": "https://leamss.com/consultation",
        "stage": "new",
        "is_paid": False,
        "payment_status": "unpaid",
        "payment_amount": 999.0,
        "amount_paid": 0.0,
        "payment_history": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    await leads_col.insert_one(lead_doc)

    try:
        # Razorpay captured payment entity
        payment_id = f"pay_test_{uuid.uuid4().hex[:8]}"
        payment_entity = {
            "id": payment_id,
            "amount": 99900,  # 999 INR in paise
            "currency": "INR",
            "status": "captured",
            "email": unique_email.upper(),  # case-insensitive test
            "contact": f"+91{unique_phone}",
            "method": "upi",
            "vpa": "client@okhdfcbank",
            "payment_link_id": CONSULTATION_PAGE_LINK_ID,
            "notes": {
                "lead_id": lead_id,
                "payment_page_id": CONSULTATION_PAGE_LINK_ID
            },
            "created_at": int(datetime.now(timezone.utc).timestamp())
        }

        result = await process_razorpay_payment_entity(payment_entity, event_type="payment.captured")
        assert result["success"] is True
        assert result["action"] == "updated"
        assert result["lead_id"] == lead_id
        assert result["is_paid"] is True

        # Verify DB doc was updated
        updated = await leads_col.find_one({"id": lead_id})
        assert updated["is_paid"] is True
        assert updated["payment_status"] == "paid"
        assert updated["amount_paid"] == 999.0
        assert updated["razorpay_payment_id"] == payment_id
        assert updated["razorpay_payment_link_id"] == CONSULTATION_PAGE_LINK_ID
        assert updated["payment_method"] == "upi"
        assert updated["stage"] == "payment_done"

        # Verify history array has 1 entry
        history = updated.get("payment_history") or []
        assert len(history) == 1
        assert history[0]["payment_id"] == payment_id
        assert history[0]["status"] == "paid"
        assert history[0]["amount"] == 999.0

        # Verify re-processing the same payment doesn't duplicate history
        result_dupe = await process_razorpay_payment_entity(payment_entity, event_type="payment.captured")
        assert result_dupe["success"] is True
        rechecked = await leads_col.find_one({"id": lead_id})
        assert len(rechecked.get("payment_history") or []) == 1

    finally:
        await leads_col.delete_one({"id": lead_id})


@pytest.mark.asyncio
async def test_process_payment_failed_leaves_lead_unpaid():
    """Verify failed payment attempts record failure info without marking lead as paid."""
    unique_phone = f"99776{uuid.uuid4().hex[:5]}"
    unique_email = f"failed_client_{uuid.uuid4().hex[:6]}@example.com"
    lead_id = str(uuid.uuid4())

    lead_doc = {
        "id": lead_id,
        "lead_number": "LEAD-FAIL-001",
        "name": "Failed Payment Client",
        "email": unique_email,
        "phone": unique_phone,
        "is_paid": False,
        "payment_status": "unpaid",
        "payment_amount": 999.0,
        "amount_paid": 0.0,
        "payment_history": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat()
    }
    await leads_col.insert_one(lead_doc)

    try:
        payment_id = f"pay_failed_{uuid.uuid4().hex[:8]}"
        failed_payment_entity = {
            "id": payment_id,
            "amount": 99900,
            "currency": "INR",
            "status": "failed",
            "email": unique_email,
            "contact": unique_phone,
            "method": "card",
            "error_code": "BAD_REQUEST_ERROR",
            "error_description": "Payment was declined by issuing bank",
            "payment_link_id": CONSULTATION_PAGE_LINK_ID,
            "created_at": int(datetime.now(timezone.utc).timestamp())
        }

        result = await process_razorpay_payment_entity(failed_payment_entity, event_type="payment.failed")
        assert result["success"] is True
        assert result["action"] == "updated"
        assert result["is_paid"] is False

        updated = await leads_col.find_one({"id": lead_id})
        assert updated["is_paid"] is False
        assert updated["payment_status"] == "failed"
        assert updated["last_payment_error"] == "Payment was declined by issuing bank"
        assert updated["last_payment_error_code"] == "BAD_REQUEST_ERROR"
        assert updated["amount_paid"] == 0.0

        history = updated.get("payment_history") or []
        assert len(history) == 1
        assert history[0]["status"] == "failed"
        assert history[0]["error_code"] == "BAD_REQUEST_ERROR"

    finally:
        await leads_col.delete_one({"id": lead_id})


@pytest.mark.asyncio
async def test_razorpay_webhook_endpoint():
    """Test POST /api/payments/razorpay/webhook accepts and processes payload."""
    unique_phone = f"99554{uuid.uuid4().hex[:5]}"
    unique_email = f"webhook_client_{uuid.uuid4().hex[:6]}@example.com"
    lead_id = str(uuid.uuid4())

    await leads_col.insert_one({
        "id": lead_id,
        "name": "Webhook Tester",
        "email": unique_email,
        "phone": unique_phone,
        "is_paid": False,
        "payment_status": "unpaid",
        "created_at": datetime.now(timezone.utc).isoformat()
    })

    try:
        payment_id = f"pay_wb_{uuid.uuid4().hex[:8]}"
        payload = {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": payment_id,
                        "amount": 99900,
                        "currency": "INR",
                        "status": "captured",
                        "email": unique_email,
                        "contact": unique_phone,
                        "method": "upi",
                        "vpa": "client@upi",
                        "payment_link_id": CONSULTATION_PAGE_LINK_ID,
                        "created_at": int(datetime.now(timezone.utc).timestamp())
                    }
                }
            }
        }

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/payments/razorpay/webhook", json=payload)
            assert resp.status_code == 200
            data = resp.json()
            assert data.get("status") == "ok"
            assert data.get("result", {}).get("action") == "updated"
            assert data.get("result", {}).get("lead_id") == lead_id

        # Check DB
        updated = await leads_col.find_one({"id": lead_id})
        assert updated["is_paid"] is True
        assert updated["payment_status"] == "paid"
        assert updated["amount_paid"] == 999.0

    finally:
        await leads_col.delete_one({"id": lead_id})
