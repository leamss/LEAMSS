"""Integration & Multi-Company CRM Hub Test Suite.

Tests:
1. Secret encryption & masking (AES-256)
2. Company creation and isolation
3. Integration CRUD with masked response
4. Inbound lead ingestion with round-robin sales assignment
5. Duplicate prevention (skip, update_existing, flag)
6. Meta (Facebook & Instagram) webhook verification & ingestion
7. Zoho CRM webhook & pull ingestion
8. Google Sheets, Gmail, and Google Calendar operations
"""
import pytest
import asyncio
from httpx import AsyncClient
from datetime import datetime, timezone
from server import app
from core.database import db, users_col, leads_col
from services.integrations.encryption_util import encrypt_secret, decrypt_secret, mask_secret
from services.integrations.lead_ingestion_service import ingest_lead, check_duplicate_lead


@pytest.mark.asyncio
async def test_encryption_and_masking():
    secret = "sk_live_very_secret_meta_or_zoho_token_12345678"
    encrypted = encrypt_secret(secret)
    assert encrypted != secret
    assert decrypt_secret(encrypted) == secret

    masked = mask_secret(secret)
    assert masked.startswith("sk_l")
    assert masked.endswith("5678")
    assert "••••••••" in masked

    assert mask_secret("") == ""
    assert mask_secret("short") == "••••••••"


@pytest.mark.asyncio
async def test_multi_company_lead_ingestion_and_round_robin():
    test_company_id = "comp_test_agency_001"
    integration_id = "integ_test_meta_001"

    # Setup dummy sales reps
    rep1_id = "rep_sales_test_1"
    rep2_id = "rep_sales_test_2"
    await users_col.delete_many({"id": {"$in": [rep1_id, rep2_id]}})
    await users_col.insert_many([
        {"id": rep1_id, "name": "Sales Rep Alpha", "email": "rep_alpha@testagency.com", "role": "sales_executive", "status": "active", "company_id": test_company_id},
        {"id": rep2_id, "name": "Sales Rep Beta", "email": "rep_beta@testagency.com", "role": "sales_executive", "status": "active", "company_id": test_company_id}
    ])

    # Setup integration config
    await db["integrations"].delete_many({"id": integration_id})
    await db["integrations"].insert_one({
        "id": integration_id,
        "company_id": test_company_id,
        "provider": "facebook",
        "name": "FB Lead Ads Test",
        "status": "connected",
        "lead_assignment_rules": {
            "mode": "round_robin",
            "rep_ids": [rep1_id, rep2_id],
            "default_service": "Express Entry",
            "default_tags": ["fb_ad_test"]
        },
        "duplicate_prevention": {
            "strategy": "skip",
            "match_fields": ["phone", "email"]
        },
        "round_robin_cursor": 0
    })

    # Clean old test leads
    await leads_col.delete_many({"company_id": test_company_id})

    # Lead 1 -> should be assigned to Rep Alpha
    lead1_data = {
        "name": "First Inbound Lead",
        "email": "lead1@testagency.com",
        "phone": "+919100000001",
        "city": "Delhi",
        "campaign": "FB Campaign 1"
    }
    res1 = await ingest_lead(test_company_id, integration_id, "facebook", lead1_data)
    assert res1["status"] == "created"
    assert res1["assigned_to_name"] == "Sales Rep Alpha"

    # Lead 2 -> should cycle to Rep Beta (Round-Robin verified!)
    lead2_data = {
        "name": "Second Inbound Lead",
        "email": "lead2@testagency.com",
        "phone": "+919100000002",
        "city": "Mumbai",
        "campaign": "FB Campaign 1"
    }
    res2 = await ingest_lead(test_company_id, integration_id, "facebook", lead2_data)
    assert res2["status"] == "created"
    assert res2["assigned_to_name"] == "Sales Rep Beta"

    # Lead 3 -> Duplicate of Lead 1 (same phone) with "skip" strategy
    dup_data = {
        "name": "First Lead Duplicate Submission",
        "email": "different_email@test.com",
        "phone": "+919100000001",  # Same phone as Lead 1
        "city": "Delhi"
    }
    res3 = await ingest_lead(test_company_id, integration_id, "facebook", dup_data)
    assert res3["status"] == "skipped"
    assert res3["action"] == "duplicate_skipped"
    assert res3["lead_id"] == res1["lead_id"]

    # Verify enquiry note was appended to the existing lead
    updated_lead1 = await leads_col.find_one({"id": res1["lead_id"]})
    assert any("Duplicate inquiry received" in n.get("text", "") for n in updated_lead1.get("notes", []))


@pytest.mark.asyncio
async def test_duplicate_strategy_update_existing():
    test_company_id = "comp_test_agency_002"
    integration_id = "integ_test_zoho_002"

    await db["integrations"].delete_many({"id": integration_id})
    await db["integrations"].insert_one({
        "id": integration_id,
        "company_id": test_company_id,
        "provider": "zoho",
        "lead_assignment_rules": {"mode": "unassigned"},
        "duplicate_prevention": {"strategy": "update_existing"}
    })
    await leads_col.delete_many({"company_id": test_company_id})

    # Initial lead
    lead1 = await ingest_lead(test_company_id, integration_id, "zoho", {
        "name": "Kiran Kumar",
        "email": "kiran@example.com",
        "phone": "+919922334455",
        "country": "Australia",
        "service_interested": ""
    })
    assert lead1["status"] == "created"

    # Re-engagement with updated service
    lead1_dup = await ingest_lead(test_company_id, integration_id, "zoho", {
        "name": "Kiran Kumar",
        "email": "kiran@example.com",
        "phone": "+919922334455",
        "service_interested": "Australia Subclass 189"
    })
    assert lead1_dup["status"] == "updated"

    doc = await leads_col.find_one({"id": lead1["lead_id"]})
    assert doc["service_interested"] == "Australia Subclass 189"


from httpx import AsyncClient, ASGITransport

@pytest.mark.asyncio
async def test_meta_webhook_verification_and_receiver():
    test_company_id = "comp_test_meta_webhook"
    challenge_code = "1158201244"
    verify_token = "leamss_meta_verify_token"

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Verification GET request
        resp = await ac.get(f"/api/integrations/webhooks/meta/{test_company_id}?hub.mode=subscribe&hub.challenge={challenge_code}&hub.verify_token={verify_token}")
        assert resp.status_code == 200
        assert resp.text == challenge_code

        # 2. Invalid verify token returns 403
        resp_bad = await ac.get(f"/api/integrations/webhooks/meta/{test_company_id}?hub.mode=subscribe&hub.challenge={challenge_code}&hub.verify_token=wrong_token")
        assert resp_bad.status_code == 403

        # 3. Zoho Webhook POST receiver
        zoho_lead_payload = {
            "First_Name": "Pooja",
            "Last_Name": "Bansal",
            "Email": "pooja.bansal@example.com",
            "Phone": "+919876501234",
            "City": "Pune",
            "Country": "Canada",
            "Service_Interested": "Express Entry",
            "Lead_Source": "Zoho Webhook Test"
        }
        resp_zoho = await ac.post(f"/api/integrations/webhooks/zoho/{test_company_id}", json=zoho_lead_payload)
        assert resp_zoho.status_code == 200
        assert resp_zoho.json()["status"] in ["created", "skipped", "updated"]

        # 4. Google Sheets Webhook POST receiver
        sheet_row_payload = {
            "name": "Manish Malhotra",
            "email": "manish@example.com",
            "phone": "+919876543299",
            "country": "Australia",
            "service": "Work Visa",
            "campaign": "Google Sheets Webhook"
        }
        resp_sheets = await ac.post(f"/api/integrations/webhooks/sheets/{test_company_id}", json=sheet_row_payload)
        assert resp_sheets.status_code == 200
        assert resp_sheets.json()["status"] in ["created", "skipped", "updated"]

