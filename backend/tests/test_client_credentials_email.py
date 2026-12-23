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

@pytest.fixture(scope="module")
def admin_token():
    res = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": "admin@leamss.com",
        "password": "Admin@123"
    })
    assert res.status_code == 200, f"Admin login failed: {res.text}"
    return res.json().get("token")

def test_auto_send_client_credentials_on_pa_create(sync_db, partner_token):
    """Test that creating a pre-assessment automatically provisions client credentials,
    records the welcome email, and allows the client to immediately log in.
    """
    unique_suffix = uuid.uuid4().hex[:8]
    test_email = f"client_auto_{unique_suffix}@example.com"
    test_name = f"Test Client {unique_suffix}"

    # 1. Partner creates a pre-assessment
    pa_payload = {
        "client_name": test_name,
        "client_email": test_email,
        "client_mobile": "+91-9876543210",
        "country": "Canada",
        "service_type": "PR",
        "notes": "Testing automatic credentials issuance and email notification",
        "sale_type": "standard",
        "client_age": 30,
        "education": "Master's Degree",
        "work_experience": "5 years software engineering",
    }

    create_res = requests.post(
        f"{BASE_URL}/api/pre-assessment/create",
        headers={"Authorization": f"Bearer {partner_token}"},
        json=pa_payload,
    )
    assert create_res.status_code == 200, f"PA creation failed: {create_res.text}"
    pa_data = create_res.json()
    assert "id" in pa_data
    pa_id = pa_data["id"]

    # 2. Directly verify user account created in database
    user_doc = sync_db["users"].find_one({"email": test_email})
    assert user_doc is not None, f"User account was not created for {test_email}"
    assert user_doc.get("role") == "client"
    assert user_doc.get("name") == test_name

    email_doc = sync_db["email_logs"].find_one(
        {"to": test_email, "subject": "Your LEAMSS Client Portal Login Details"}
    )
    assert email_doc is not None, f"Welcome credentials email was not logged for {test_email}"
    assert email_doc.get("status") in ("sent", "mock_sent", "failed")
    assert "LEAMSS Client Portal Login Details" in email_doc.get("subject", "")

    # Extract temporary password from the mini_portal doc
    mini_doc = sync_db["client_mini_portals"].find_one({"client_email": test_email})
    assert mini_doc is not None, "Mini portal doc was not created"
    temp_password = mini_doc.get("temp_password")
    assert temp_password is not None, "Temporary password was not recorded in client_mini_portals"
    assert temp_password.startswith("Leamss@")

    # 3. Client logs in with the newly sent credentials
    login_res = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": test_email, "password": temp_password},
    )
    assert login_res.status_code == 200, f"Client login failed with credentials: {login_res.text}"
    login_data = login_res.json()
    assert "token" in login_data
    client_jwt = login_data["token"]
    assert login_data.get("user", {}).get("role") == "client"

    # 4. Client accesses their pre-assessment workflow / steps
    my_pa_res = requests.get(
        f"{BASE_URL}/api/pre-assess-portal/client/my-assessments",
        headers={"Authorization": f"Bearer {client_jwt}"},
    )
    assert my_pa_res.status_code == 200
    my_pa_data = my_pa_res.json()
    assessments = my_pa_data.get("assessments", [])
    matching_pa = next((p for p in assessments if p["id"] == pa_id), None)
    assert matching_pa is not None, f"Client cannot see their created pre-assessment {pa_id}"
    assert matching_pa.get("country") == "Canada"
    assert matching_pa.get("stage") == "new"

def test_idempotent_credentials_issuance(sync_db, partner_token):
    """Test creating a second PA with the same client email does not crash or duplicate user."""
    unique_suffix = uuid.uuid4().hex[:8]
    test_email = f"client_repeat_{unique_suffix}@example.com"
    test_name = f"Repeat Client {unique_suffix}"

    # First PA
    pa1 = requests.post(
        f"{BASE_URL}/api/pre-assessment/create",
        headers={"Authorization": f"Bearer {partner_token}"},
        json={
            "client_name": test_name,
            "client_email": test_email,
            "country": "Australia",
            "service_type": "Student Visa",
        },
    )
    assert pa1.status_code == 200

    count_users = sync_db["users"].count_documents({"email": test_email})
    assert count_users == 1

    # Second PA with same client email
    pa2 = requests.post(
        f"{BASE_URL}/api/pre-assessment/create",
        headers={"Authorization": f"Bearer {partner_token}"},
        json={
            "client_name": test_name,
            "client_email": test_email,
            "country": "Canada",
            "service_type": "PR",
        },
    )
    assert pa2.status_code == 200

    # User count must still be 1
    count_users_after = sync_db["users"].count_documents({"email": test_email})
    assert count_users_after == 1
