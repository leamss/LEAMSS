import os
import sys
import uuid
import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

BASE_URL = "http://localhost:8001"
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")

@pytest.fixture(scope="module")
def sync_db():
    client = MongoClient(MONGO_URL)
    return client[DB_NAME]

@pytest.fixture(scope="module")
def partner1_token(sync_db):
    """Ensure partner 1 exists and log in."""
    email = "partner1_dynamic@testleamss.com"
    pwd = "PartnerPass@123"
    sync_db["users"].update_one(
        {"email": email},
        {"$set": {
            "name": "Partner One",
            "email": email,
            "role": "partner",
            "hashed_password": "$2b$12$eXAMP1eHash1234567890abcdefghijklmnopqrstuvwxyzABCD", # will be overwritten by auth if created
        }},
        upsert=True
    )
    # Register/login or use standard test partner
    res = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "partner@leamss.com", "password": "Partner@123"})
    assert res.status_code == 200, f"Login failed: {res.text}"
    return res.json().get("token")

def test_partner_mailbox_config_get_and_put(sync_db, partner1_token):
    """Verify GET and PUT /api/crm/emails/my-mailbox:
    1. Saves custom SMTP/Gmail settings.
    2. Never exposes passwords in plaintext in GET or PUT response.
    """
    # 1. Save mailbox settings
    put_payload = {
        "provider": "gmail",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_user": "partner.john@gmail.com",
        "sender_email": "partner.john@gmail.com",
        "sender_name": "John Immigration Partner",
        "smtp_pass": "abcd efgh ijkl mnop",
    }
    put_res = requests.put(
        f"{BASE_URL}/api/crm/emails/my-mailbox",
        headers={"Authorization": f"Bearer {partner1_token}"},
        json=put_payload,
    )
    assert put_res.status_code == 200, f"PUT mailbox failed: {put_res.text}"
    put_data = put_res.json()
    assert put_data.get("success") is True
    mailbox_info = put_data.get("mailbox", {})
    assert mailbox_info.get("sender_email") == "partner.john@gmail.com"
    assert mailbox_info.get("sender_name") == "John Immigration Partner"
    assert mailbox_info.get("has_password") is True
    assert mailbox_info.get("smtp_pass") is None or mailbox_info.get("smtp_pass") == ""
    # Password must never be exposed
    assert "abcd efgh ijkl mnop" not in str(put_res.text)

    # 2. GET mailbox settings
    get_res = requests.get(
        f"{BASE_URL}/api/crm/emails/my-mailbox",
        headers={"Authorization": f"Bearer {partner1_token}"},
    )
    assert get_res.status_code == 200, f"GET mailbox failed: {get_res.text}"
    get_data = get_res.json()
    assert get_data.get("success") is True
    get_mb = get_data.get("mailbox", {})
    assert get_mb.get("sender_email") == "partner.john@gmail.com"
    assert get_mb.get("masked_password") == "••••••••••••"
    assert "abcd efgh ijkl mnop" not in str(get_res.text)

def test_dynamic_email_routing_payment_link(sync_db, partner1_token):
    """Verify that when Partner 1 generates a payment link for a new client,
    the client's login credentials and payment link email is sent to the client's email,
    routed through Partner 1's configured sender account.
    """
    unique_suffix = uuid.uuid4().hex[:8]
    client_email = f"client_dynamic_{unique_suffix}@example.com"
    client_name = f"Dynamic Client {unique_suffix}"

    # 1. Configure Partner 1's mailbox to a distinct sender
    partner_sender = f"partner_custom_{unique_suffix}@agency.com"
    partner_name = f"Elite Visas {unique_suffix}"

    sync_db["users"].update_one(
        {"email": "partner@leamss.com"},
        {"$set": {
            "mailbox_settings": {
                "provider": "custom",
                "smtp_host": "smtp.agency.com",
                "smtp_port": 587,
                "smtp_user": partner_sender,
                "sender_email": partner_sender,
                "sender_name": partner_name,
                "smtp_pass": "SecretPartnerPass123",
                "is_configured": True,
            }
        }}
    )

    # 2. Create Pre-Assessment
    pa_payload = {
        "client_name": client_name,
        "client_email": client_email,
        "client_mobile": "+91-9988776655",
        "country": "Australia",
        "service_type": "Skilled Migration",
        "notes": "Testing dynamic email routing per partner",
        "sale_type": "standard",
        "client_age": 28,
        "education": "Bachelor of Engineering",
        "work_experience": "4 years",
    }
    create_res = requests.post(
        f"{BASE_URL}/api/pre-assessment/create",
        headers={"Authorization": f"Bearer {partner1_token}"},
        json=pa_payload,
    )
    assert create_res.status_code == 200, f"PA creation failed: {create_res.text}"
    pa_id = create_res.json()["id"]

    # 3. Generate payment link with send_email=True to client_email
    link_res = requests.post(
        f"{BASE_URL}/api/pre-assess-portal/generate-public-link",
        headers={"Authorization": f"Bearer {partner1_token}"},
        json={
            "pa_id": pa_id,
            "send_email": True,
            "client_email": client_email,
        },
    )
    assert link_res.status_code == 200, f"Generate link failed: {link_res.text}"
    link_data = link_res.json()
    assert link_data.get("email_sent_to") == client_email
    assert link_data.get("partner_has_mailbox") is True
    assert link_data.get("partner_sender_email") == partner_sender
    assert "public_url" in link_data

    # 4. Check email_logs in MongoDB:
    # Verify the email was addressed to client_email and From reflects partner's sender
    email_log = sync_db["email_logs"].find_one(
        {"to": client_email, "subject": {"$regex": "Payment Link"}},
        sort=[("created_at", -1)]
    )
    assert email_log is not None, f"Payment link email log not found for {client_email}"
    assert email_log.get("to") == client_email
    assert partner_sender in str(email_log.get("from_email", "")) or partner_name in str(email_log.get("from_email", ""))
    assert "Payment Link" in email_log.get("subject", "")

    # 5. Client can log in with temporary credentials
    client_mini = sync_db["client_mini_portals"].find_one({"client_email": client_email})
    assert client_mini is not None
    temp_pass = client_mini.get("temp_password")
    assert temp_pass is not None

    login_res = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": client_email, "password": temp_pass},
    )
    assert login_res.status_code == 200, f"Client login failed: {login_res.text}"
    assert login_res.json().get("user", {}).get("role") == "client"

    # Clean up partner mailbox settings so other tests are unpolluted
    sync_db["users"].update_one(
        {"email": "partner@leamss.com"},
        {"$unset": {"mailbox_settings": ""}}
    )

def test_multiple_partners_distinct_senders(sync_db, partner1_token):
    """Verify two different partners sending payment links have their respective
    sender identities independently preserved without any cross-contamination.
    """
    from core.mail_dispatch import get_email_credentials

    # Partner A setup
    partner_a_id = "user_partner_alpha_1"
    sync_db["users"].update_one(
        {"id": partner_a_id},
        {"$set": {
            "id": partner_a_id,
            "email": "partner_alpha@agency.com",
            "name": "Alpha Partner",
            "role": "partner",
            "mailbox_settings": {
                "provider": "gmail",
                "smtp_host": "smtp.gmail.com",
                "smtp_port": 587,
                "smtp_user": "alpha@gmail.com",
                "sender_email": "alpha@gmail.com",
                "sender_name": "Alpha Consult",
                "smtp_pass": "AlphaPass1234",
                "is_configured": True,
            }
        }},
        upsert=True
    )

    # Partner B setup
    partner_b_id = "user_partner_beta_2"
    sync_db["users"].update_one(
        {"id": partner_b_id},
        {"$set": {
            "id": partner_b_id,
            "email": "partner_beta@agency.com",
            "name": "Beta Partner",
            "role": "partner",
            "mailbox_settings": {
                "provider": "outlook",
                "smtp_host": "smtp.office365.com",
                "smtp_port": 587,
                "smtp_user": "beta@outlook.com",
                "sender_email": "beta@outlook.com",
                "sender_name": "Beta Global",
                "smtp_pass": "BetaPass5678",
                "is_configured": True,
            }
        }},
        upsert=True
    )

    import asyncio
    creds_a = asyncio.run(get_email_credentials(partner_a_id))
    creds_b = asyncio.run(get_email_credentials(partner_b_id))

    assert creds_a.get("sender_email") == "alpha@gmail.com"
    assert creds_a.get("sender_name") == "Alpha Consult"
    assert creds_a.get("is_personal") is True

    assert creds_b.get("sender_email") == "beta@outlook.com"
    assert creds_b.get("sender_name") == "Beta Global"
    assert creds_b.get("is_personal") is True

    # Check unconfigured fallback
    unconfigured_id = "user_partner_unconfigured"
    sync_db["users"].update_one(
        {"id": unconfigured_id},
        {"$set": {"id": unconfigured_id, "email": "unconf@agency.com", "role": "partner"}},
        upsert=True
    )
    creds_unconf = asyncio.run(get_email_credentials(unconfigured_id))
    assert creds_unconf.get("is_personal") is False
