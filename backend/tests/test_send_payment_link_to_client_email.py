import os
import uuid
import pytest
import requests
from pymongo import MongoClient

BASE_URL = "http://localhost:8001"
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")

@pytest.fixture(scope="module")
def sync_db():
    client = MongoClient(MONGO_URL)
    return client[DB_NAME]

@pytest.fixture(scope="module")
def partner_token():
    res = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": "partner@leamss.com",
        "password": "Partner@123"
    })
    assert res.status_code == 200, f"Partner login failed: {res.text}"
    return res.json().get("token")

def test_generate_public_link_sends_to_client_email_and_includes_login_details(sync_db, partner_token):
    """When a partner generates a payment link for a client, the email MUST be sent
    to the client's registered email address (NOT the partner's email), containing
    both the payment link and their portal login credentials.
    """
    unique_suffix = uuid.uuid4().hex[:8]
    client_email = f"pooja_client_{unique_suffix}@example.com"
    client_name = f"Pooja Test {unique_suffix}"
    partner_email = "partner@leamss.com"

    # 1. Partner creates a new placement / pre-assessment
    pa_payload = {
        "client_name": client_name,
        "client_email": client_email,
        "client_mobile": "+91-9876543219",
        "country": "Canada",
        "service_type": "PR",
        "pre_assessment_fee": 200,
        "notes": "Testing payment link sending to client email",
    }
    create_res = requests.post(
        f"{BASE_URL}/api/pre-assessment/create",
        headers={"Authorization": f"Bearer {partner_token}"},
        json=pa_payload,
    )
    assert create_res.status_code == 200, f"Failed to create PA: {create_res.text}"
    pa_id = create_res.json()["id"]

    # Clear any previous email logs for this run
    sync_db["email_logs"].delete_many({"to": client_email})
    sync_db["email_logs"].delete_many({"to": partner_email, "subject": {"$regex": "Payment Link"}})

    # 2. Partner generates payment link with GST
    link_res = requests.post(
        f"{BASE_URL}/api/pre-assess-portal/generate-public-link",
        headers={"Authorization": f"Bearer {partner_token}"},
        json={
            "pa_id": pa_id,
            "include_gst": True,
        },
    )
    assert link_res.status_code == 200, f"Generate public link failed: {link_res.text}"
    link_data = link_res.json()
    assert link_data.get("ok") is True
    assert "public_url" in link_data
    public_url = link_data["public_url"]
    assert link_data.get("email_sent_to") == client_email, (
        f"Email was not sent to client email! Got: {link_data.get('email_sent_to')}"
    )

    # 3. Verify in database: NO payment link email was sent to partner
    partner_email_logs = list(sync_db["email_logs"].find({
        "to": partner_email,
        "subject": {"$regex": "Payment Link"}
    }))
    assert len(partner_email_logs) == 0, f"Payment link was improperly sent to partner: {partner_email_logs}"

    # 4. Verify in database: Email WAS sent to client_email
    client_email_logs = list(sync_db["email_logs"].find({
        "to": client_email,
        "subject": {"$regex": "Pre-Assessment Payment Link"}
    }))
    assert len(client_email_logs) >= 1, f"No payment link email found for client {client_email}"
    payment_email = client_email_logs[-1]

    # Verify content of the email
    body = payment_email.get("body", "")
    assert public_url in body, "Payment link URL was not included in the email body"
    assert link_data.get("amount_label") in body, f"Payment amount {link_data.get('amount_label')} not found in body"
    assert client_email in body, "Client login ID was not included in the email body"
    assert "Log In to Client Portal" in body, "Portal login button not found in email"

    # Temporary password should be present in the email
    mini_doc = sync_db["client_mini_portals"].find_one({"client_email": client_email})
    assert mini_doc is not None
    temp_password = mini_doc.get("temp_password")
    assert temp_password is not None
    assert temp_password in body, "Temporary password was not included in the email body"

    # 5. Verify the client can successfully log in with the credentials received in the email
    login_res = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": client_email,
        "password": temp_password,
    })
    assert login_res.status_code == 200, f"Client could not log in with credentials: {login_res.text}"
    assert login_res.json().get("user", {}).get("role") == "client"

    # 6. Verify pre_assessment document audit log and fields
    pa_doc = sync_db["pre_assessments"].find_one({"id": pa_id})
    assert pa_doc is not None
    assert pa_doc.get("payment_link_emailed_to") == client_email
    audit_actions = [x.get("action") for x in pa_doc.get("audit_log", [])]
    assert "payment_link_and_credentials_emailed" in audit_actions


def test_send_payment_link_direct_endpoint(sync_db, partner_token):
    """Test the direct POST /api/pre-assessment/{pa_id}/send-payment-link endpoint
    also sends to the client's registered email address.
    """
    unique_suffix = uuid.uuid4().hex[:8]
    client_email = f"direct_pay_{unique_suffix}@example.com"
    client_name = f"Direct Pay {unique_suffix}"

    create_res = requests.post(
        f"{BASE_URL}/api/pre-assessment/create",
        headers={"Authorization": f"Bearer {partner_token}"},
        json={
            "client_name": client_name,
            "client_email": client_email,
            "country": "Australia",
            "service_type": "Skilled",
            "pre_assessment_fee": 500,
        },
    )
    assert create_res.status_code == 200
    pa_id = create_res.json()["id"]

    # Send payment link via direct endpoint
    send_res = requests.post(
        f"{BASE_URL}/api/pre-assessment/{pa_id}/send-payment-link",
        headers={"Authorization": f"Bearer {partner_token}"},
    )
    assert send_res.status_code == 200, f"Direct send failed: {send_res.text}"
    send_data = send_res.json()
    assert send_data.get("email_sent_to") == client_email

    # Check email log in db
    email_doc = sync_db["email_logs"].find_one({
        "to": client_email,
        "subject": {"$regex": "Payment Link"}
    })
    assert email_doc is not None
    assert client_email in email_doc.get("body", "")


def test_partner_without_permissions_array_can_generate_link(sync_db):
    """Regression test for Image 3 bug:
    A partner user with permissions: None in DB must NOT be blocked with
    HTTP 403 'Not allowed to share this pre-assessment' when sharing their own PA.
    """
    unique_suffix = uuid.uuid4().hex[:8]
    test_partner_email = f"partner_unseeded_{unique_suffix}@example.com"
    test_client_email = f"pooja_reg_{unique_suffix}@example.com"
    partner_id = str(uuid.uuid4())

    from passlib.context import CryptContext
    pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
    hashed = pwd_context.hash("TestPass@123")

    # Create partner with permissions: None (identical to tech@leamss.com in production)
    sync_db["users"].insert_one({
        "id": partner_id,
        "email": test_partner_email,
        "password": hashed,
        "name": "Unseeded Partner",
        "role": "partner",
        "rbac_role": None,
        "permissions": None,
        "status": "active",
    })

    # Login as this partner
    login_res = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": test_partner_email,
        "password": "TestPass@123"
    })
    assert login_res.status_code == 200
    token = login_res.json()["token"]

    # Partner creates pre-assessment
    create_res = requests.post(
        f"{BASE_URL}/api/pre-assessment/create",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "client_name": "Pooja Ghat",
            "client_email": test_client_email,
            "country": "Australia",
            "service_type": "TR",
            "pre_assessment_fee": 430,
        },
    )
    assert create_res.status_code == 200
    pa_id = create_res.json()["id"]

    # Partner generates public payment link — MUST NOT return 403
    link_res = requests.post(
        f"{BASE_URL}/api/pre-assess-portal/generate-public-link",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "pa_id": pa_id,
            "include_gst": False,
            "send_email": True,
        },
    )
    assert link_res.status_code == 200, f"Expected 200, got {link_res.status_code}: {link_res.text}"
    data = link_res.json()
    assert data.get("ok") is True
    assert "public_url" in data
    assert data.get("email_sent_to") == test_client_email

