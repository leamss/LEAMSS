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
def partner_token():
    res = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "partner@leamss.com", "password": "Partner@123"})
    assert res.status_code == 200, f"Partner login failed: {res.text}"
    return res.json().get("token")

@pytest.fixture(scope="module")
def admin_token():
    res = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "admin@leamss.com", "password": "Admin@123"})
    assert res.status_code == 200, f"Admin login failed: {res.text}"
    return res.json().get("token")

def test_package_selected_no_payment_method_until_partner_configures(sync_db, partner_token, admin_token):
    """Verify requirement:
    1. After package selection, DO NOT show any previous or default payment method.
    2. Payment method is hidden until the Partner explicitly configures and shares it.
    """
    unique_suffix = uuid.uuid4().hex[:8]
    client_email = f"client_pkg_{unique_suffix}@example.com"
    client_name = f"Pkg Client {unique_suffix}"
    pa_id = f"pa_test_pkg_{unique_suffix}"
    product_id = "prod_test_pkg_1"

    # 1. Setup a test product with packages
    pkg_id = f"pkg_{unique_suffix}"
    sync_db["products"].update_one(
        {"id": product_id},
        {"$set": {
            "id": product_id,
            "name": "Skilled Migration Product",
            "country": "Australia",
            "service_type": "PR",
            "packages": [
                {
                    "id": pkg_id,
                    "name": "Standard Package",
                    "price": 60000,
                    "package_type": "standard",
                    "payment_methods": {
                        "full_payment": {"enabled": True},
                        "split_50_50": {"enabled": True, "first_pct": 50},
                        "installments": {"enabled": True, "max_installments": 3}
                    }
                }
            ]
        }},
        upsert=True
    )

    # 2. Setup user and pre-assessment in awaiting_package_selection
    sync_db["users"].update_one(
        {"email": client_email},
        {"$set": {
            "name": client_name,
            "email": client_email,
            "role": "client",
            "id": f"user_client_{unique_suffix}",
        }},
        upsert=True
    )

    # Note: intentionally populate default/stale proposal_payment_parts to simulate an existing default
    sync_db["pre_assessments"].update_one(
        {"id": pa_id},
        {"$set": {
            "id": pa_id,
            "pa_number": f"PA-20261022-{unique_suffix[:6].upper()}",
            "client_name": client_name,
            "client_email": client_email,
            "product_id": product_id,
            "product_name": "Skilled Migration Product",
            "stage": "awaiting_package_selection",
            "country": "Australia",
            "service_type": "PR",
            "partner_id": "ebb9bf7d-9a3b-47fe-ad48-4119e06af267", # partner@leamss.com id
            "available_packages_snapshot": [
                {
                    "id": pkg_id,
                    "name": "Standard Package",
                    "price": 60000,
                    "package_type": "standard",
                }
            ],
            # Stale previous payment fields
            "proposal_payment_method_type": "split_50_50",
            "proposal_payment_parts": [
                {"index": 0, "label": "1st Installment (50%)", "amount": 30000, "status": "pending"},
                {"index": 1, "label": "2nd Installment (50%)", "amount": 30000, "status": "locked"}
            ],
            "proposal_fee": 60000,
        }},
        upsert=True
    )

    # Client logs in
    # Generate client auth token via login or temporary bypass
    # Since we need client token, let's set password or login as client
    temp_pass = "TestClient@123"
    sync_db["users"].update_one(
        {"email": client_email},
        {"$set": {"hashed_password": "$2b$12$D1kK58q2u9sE1kQxH.Hh9eBfUqK0Wq/R5Qk9M6wY0z9z2.9.J/5/a"}} # known hash or set via endpoint
    )

    # Or test directly with client select package endpoint using client_email user
    # 3. Simulate package selection in MongoDB / API
    # Call select-package via requests:
    # First get a client login token
    from core.auth import create_access_token
    client_user_doc = sync_db["users"].find_one({"email": client_email})
    client_jwt = create_access_token({"sub": client_user_doc.get("id"), "email": client_email, "role": "client"})

    sel_res = requests.post(
        f"{BASE_URL}/api/pre-assess-portal/client/select-package/{pa_id}",
        headers={"Authorization": f"Bearer {client_jwt}"},
        json={"package_id": pkg_id}
    )
    assert sel_res.status_code == 200, f"Select package failed: {sel_res.text}"
    sel_data = sel_res.json()
    assert sel_data.get("stage") == "package_selected"

    # 4. Verify MongoDB state: previous/default payment method MUST be cleared!
    pa_after = sync_db["pre_assessments"].find_one({"id": pa_id})
    assert pa_after.get("stage") == "package_selected"
    assert pa_after.get("payment_method_configured") is False
    assert pa_after.get("proposal_payment_parts") is None
    assert pa_after.get("proposal_payment_method_type") is None
    assert pa_after.get("proposal_installment_schedule") is None
    assert pa_after.get("proposal_fee") is None

    # 5. Verify Client API GET /api/pre-assess-portal/client/my-assessments:
    # Payment method fields MUST be None/empty, ensuring client sees NO payment method or installment card!
    my_pa_res = requests.get(
        f"{BASE_URL}/api/pre-assess-portal/client/my-assessments",
        headers={"Authorization": f"Bearer {client_jwt}"}
    )
    assert my_pa_res.status_code == 200, f"Client my-assessments failed: {my_pa_res.text}"
    my_pas = my_pa_res.json().get("assessments", [])
    target = next((p for p in my_pas if p.get("id") == pa_id), None)
    assert target is not None
    assert target.get("stage") == "package_selected"
    assert target.get("proposal_payment_parts") is None
    assert target.get("proposal_payment_method_type") is None
    assert target.get("proposal_installment_schedule") is None

    # 6. Now Partner configures and shares the payment method
    fin_res = requests.post(
        f"{BASE_URL}/api/pre-assessment/{pa_id}/finalize-payment-method",
        headers={"Authorization": f"Bearer {partner_token}"},
        json={
            "payment_method_type": "split_50_50",
            "include_gst": True,
            "deduct_pre_assessment_fee": False,
        }
    )
    assert fin_res.status_code == 200, f"Finalize payment method failed: {fin_res.text}"

    # 7. Verify that ONLY NOW after partner configures and shares it, the proposal and payment details exist
    pa_configured = sync_db["pre_assessments"].find_one({"id": pa_id})
    assert pa_configured.get("stage") == "proposal_sent"
    assert pa_configured.get("payment_method_configured") is True
    assert pa_configured.get("proposal_payment_method_type") == "split_50_50"
    assert len(pa_configured.get("proposal_payment_parts") or []) == 2

    # Cleanup
    sync_db["pre_assessments"].delete_one({"id": pa_id})
    sync_db["users"].delete_one({"email": client_email})
    sync_db["products"].delete_one({"id": product_id})
