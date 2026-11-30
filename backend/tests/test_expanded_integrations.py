"""Tests for Expanded Integrations Hub:
1. Custom/Roadmap Tool Request endpoint (POST & GET /api/integrations/requests)
2. Sample CSV download endpoint (GET /api/integrations/sample-file?format=csv)
3. Connection testing for expanded providers (google_ads, whatsapp_business, razorpay, slack, etc.)
4. Provider config saving with validation
"""
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from server import app
from core.database import db, users_col
from core.auth import create_access_token


@pytest_asyncio.fixture
async def auth_headers():
    test_user_id = "user_integ_test_owner"
    test_company_id = "comp_integ_test_001"
    
    await users_col.delete_many({"id": test_user_id})
    await users_col.insert_one({
        "id": test_user_id,
        "name": "Integration Admin",
        "email": "integadmin@test.com",
        "role": "admin",
        "status": "active",
        "company_id": test_company_id
    })
    
    token = create_access_token({"sub": test_user_id, "company_id": test_company_id, "role": "admin"})
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_integration_requests_flow(auth_headers):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Submit a new integration request
        payload = {
            "tool_name": "HubSpot Marketing",
            "category": "lead_capture",
            "business_use_case": "Sync contacts and deals with Leamss",
            "estimated_leads_volume": "1000/month",
            "contact_email": "integadmin@test.com"
        }
        res = await client.post("/api/integrations/requests", json=payload, headers=auth_headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["success"] is True
        assert data["request"]["tool_name"] == "HubSpot Marketing"

        # List requests
        list_res = await client.get("/api/integrations/requests", headers=auth_headers)
        assert list_res.status_code == 200
        reqs = list_res.json()["requests"]
        assert any(r["tool_name"] == "HubSpot Marketing" for r in reqs)


@pytest.mark.asyncio
async def test_sample_file_download(auth_headers):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/api/integrations/sample-file?format=csv", headers=auth_headers)
        assert res.status_code == 200
        assert "text/csv" in res.headers.get("content-type", "")
        assert "leamss_sample_leads.csv" in res.headers.get("content-disposition", "")
        content = res.text
        assert "Full Name" in content
        assert "Adarsh Goswami" in content


@pytest.mark.asyncio
async def test_expanded_provider_save_and_test_connection(auth_headers):
    test_company_id = "comp_integ_test_001"
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. WhatsApp Business Cloud API
        wa_res = await client.post("/api/integrations", json={
            "company_id": test_company_id,
            "provider": "whatsapp_business",
            "name": "WhatsApp Official Cloud",
            "credentials": {
                "phone_number_id": "10987654321",
                "access_token": "EAAX...dummy_token"
            }
        }, headers=auth_headers)
        assert wa_res.status_code == 200, wa_res.text
        wa_data = wa_res.json()
        assert "id" in wa_data
        wa_id = wa_data["id"]

        # Test WhatsApp connection
        test_wa = await client.post(f"/api/integrations/{wa_id}/test", headers=auth_headers)
        assert test_wa.status_code == 200
        assert test_wa.json()["success"] is True

        # 2. Razorpay Payment Gateway
        rp_res = await client.post("/api/integrations", json={
            "company_id": test_company_id,
            "provider": "razorpay",
            "name": "Razorpay Payments",
            "credentials": {
                "key_id": "rzp_test_12345",
                "key_secret": "rzp_secret_67890"
            }
        }, headers=auth_headers)
        assert rp_res.status_code == 200
        rp_data = rp_res.json()
        rp_id = rp_data["id"]

        test_rp = await client.post(f"/api/integrations/{rp_id}/test", headers=auth_headers)
        assert test_rp.status_code == 200
        assert test_rp.json()["success"] is True

        # 3. Slack Workspace Bot
        sl_res = await client.post("/api/integrations", json={
            "company_id": test_company_id,
            "provider": "slack",
            "name": "Sales Alert Slack Channel",
            "credentials": {
                "webhook_url": "https://hooks.slack.com/services/T00/B00/XXXXX"
            }
        }, headers=auth_headers)
        assert sl_res.status_code == 200
        sl_data = sl_res.json()
        sl_id = sl_data["id"]

        test_sl = await client.post(f"/api/integrations/{sl_id}/test", headers=auth_headers)
        assert test_sl.status_code == 200
        assert test_sl.json()["success"] is True
