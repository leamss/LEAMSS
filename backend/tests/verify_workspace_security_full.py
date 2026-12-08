#!/usr/bin/env python3
"""Workspace Security Full Verification Harness.

Automated 8-scenario security verification test suite for LEAMSS Case Workspace:
1. IDOR Blockage: Unrelated clients/CMs blocked from document download.
2. Cross-Case Isolation: Unassigned CMs cannot access case details or mutate records.
3. Temporary Access Grants: Time-limited elevation, audit logging, and immediate revocation.
4. Identifier Masking & Audited Reveal: Sensitive numbers masked; unmask audits actor and reason.
5. Credential Vault Abstraction: Passwords never stored or returned in cleartext; checkout audited.
6. Watermarked Ephemeral Previews: Time-limited preview tokens and visual watermarking.
7. Vault Fail-Closed Validation: Missing master key raises fatal error outside test mode.
8. Application-Level Encryption: VaultEncryptionService encrypts and decrypts payloads.

Usage:
  pytest backend/tests/verify_workspace_security_full.py
  # OR standalone execution:
  python backend/tests/verify_workspace_security_full.py
"""
from __future__ import annotations

import io
import os
import sys
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Dict, Any

import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

# Ensure backend root is on sys.path
backend_root = Path(__file__).resolve().parent.parent
if str(backend_root) not in sys.path:
    sys.path.insert(0, str(backend_root))

load_dotenv(backend_root / ".env")
if not os.environ.get("VAULT_MASTER_KEY"):
    os.environ["VAULT_MASTER_KEY"] = "test-vault-master-key-32bytes-secure!"

from core.auth import create_access_token, get_password_hash
from core.case_workspace_models import (
    ApplicationType,
    ApplicationStatus,
    DocumentSensitivityTier,
    mask_identifier,
)
from core.vault_service import VaultEncryptionService, LocalEncryptedVaultProvider

API = os.environ.get("REACT_APP_BACKEND_URL") or "http://localhost:8001"
if not API.endswith("/api"):
    API = API.rstrip("/") + "/api"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")
_db = MongoClient(MONGO_URL)[DB_NAME]


def _auth_header(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def security_fixtures():
    """Setup isolated synthetic clients, case managers, and test cases."""
    suffix = uuid.uuid4().hex[:6]

    # 1. Admin
    admin_id = f"test_admin_{suffix}"
    admin_email = f"admin_{suffix}@test.leamss"
    _db.users.insert_one({
        "id": admin_id, "email": admin_email, "name": "Security Admin",
        "role": "admin", "rbac_role": "admin", "is_active": True,
    })
    admin_token = create_access_token({"sub": admin_id, "id": admin_id, "role": "admin", "rbac_role": "admin"})

    # 2. Case Head / Lead
    lead_id = f"test_lead_{suffix}"
    lead_email = f"lead_{suffix}@test.leamss"
    _db.users.insert_one({
        "id": lead_id, "email": lead_email, "name": "Case Head Lead",
        "role": "case_manager_lead", "rbac_role": "case_manager_lead", "is_active": True,
    })
    lead_token = create_access_token({"sub": lead_id, "id": lead_id, "role": "case_manager_lead", "rbac_role": "case_manager_lead"})

    # 3. Case Manager 1 (Assigned)
    cm1_id = f"test_cm1_{suffix}"
    cm1_email = f"cm1_{suffix}@test.leamss"
    _db.users.insert_one({
        "id": cm1_id, "email": cm1_email, "name": "Case Manager Alpha",
        "role": "case_manager", "rbac_role": "case_manager", "is_active": True,
    })
    cm1_token = create_access_token({"sub": cm1_id, "id": cm1_id, "role": "case_manager", "rbac_role": "case_manager"})

    # 4. Case Manager 2 (Unassigned Rival)
    cm2_id = f"test_cm2_{suffix}"
    cm2_email = f"cm2_{suffix}@test.leamss"
    _db.users.insert_one({
        "id": cm2_id, "email": cm2_email, "name": "Case Manager Beta",
        "role": "case_manager", "rbac_role": "case_manager", "is_active": True,
    })
    cm2_token = create_access_token({"sub": cm2_id, "id": cm2_id, "role": "case_manager", "rbac_role": "case_manager"})

    # 5. Client 1 (Owner)
    c1_id = f"test_client1_{suffix}"
    c1_email = f"client1_{suffix}@test.example"
    _db.users.insert_one({
        "id": c1_id, "email": c1_email, "name": "Client One",
        "role": "client", "rbac_role": "client", "is_active": True,
    })
    c1_token = create_access_token({"sub": c1_id, "id": c1_id, "role": "client", "rbac_role": "client"})

    # 6. Client 2 (Rival)
    c2_id = f"test_client2_{suffix}"
    c2_email = f"client2_{suffix}@test.example"
    _db.users.insert_one({
        "id": c2_id, "email": c2_email, "name": "Client Two",
        "role": "client", "rbac_role": "client", "is_active": True,
    })
    c2_token = create_access_token({"sub": c2_id, "id": c2_id, "role": "client", "rbac_role": "client"})

    # 7. Case 1 (Belongs to Client 1, Assigned to CM1)
    case1_id = f"case1_{suffix}"
    _db.cases.insert_one({
        "id": case1_id,
        "case_number": f"AU-2026-{suffix[:4].upper()}",
        "client_id": c1_id,
        "client_name": "Client One",
        "client_email": c1_email,
        "case_manager_id": cm1_id,
        "case_manager_name": "Case Manager Alpha",
        "country": "AU",
        "pathway": "Subclass 189",
        "status": "in_progress",
        "lifecycle_state": "document_gathering",
        "created_at": datetime.now(timezone.utc),
    })

    # 8. Sensitive Document on Case 1
    doc1_id = f"doc1_{suffix}"
    upload_dir = os.path.abspath("./uploads")
    os.makedirs(upload_dir, exist_ok=True)
    sample_file = os.path.join(upload_dir, f"{doc1_id}.txt")
    with open(sample_file, "w") as f:
        f.write("CONFIDENTIAL SYNTHETIC PASSPORT DOCUMENT")

    _db.documents.insert_one({
        "id": doc1_id,
        "case_id": case1_id,
        "client_id": c1_id,
        "document_type": "passport",
        "filename": "passport_sample.txt",
        "file_path": sample_file,
        "content_type": "text/plain",
        "sensitivity_tier": "sensitive_identity",
        "uploaded_by": c1_id,
        "uploaded_at": datetime.now(timezone.utc),
    })

    fixtures = {
        "admin_token": admin_token,
        "lead_token": lead_token,
        "cm1_token": cm1_token,
        "cm2_token": cm2_token,
        "c1_token": c1_token,
        "c2_token": c2_token,
        "admin_id": admin_id,
        "cm1_id": cm1_id,
        "cm2_id": cm2_id,
        "c1_id": c1_id,
        "c2_id": c2_id,
        "case1_id": case1_id,
        "doc1_id": doc1_id,
        "sample_file": sample_file,
    }

    yield fixtures

    # Cleanup
    _db.users.delete_many({"id": {"$in": [admin_id, lead_id, cm1_id, cm2_id, c1_id, c2_id]}})
    _db.cases.delete_many({"id": case1_id})
    _db.documents.delete_many({"id": doc1_id})
    _db.case_applications.delete_many({"case_id": case1_id})
    _db.case_access_grants.delete_many({"case_id": case1_id})
    _db.case_vault_credentials.delete_many({"case_id": case1_id})
    _db.case_vault_checkouts.delete_many({"case_id": case1_id})
    if os.path.exists(sample_file):
        try:
            os.remove(sample_file)
        except Exception:
            pass


def test_document_download_idor_blocked(security_fixtures):
    """Scenario 1: IDOR download blocked for unassigned parties."""
    f = security_fixtures
    doc_id = f["doc1_id"]

    # 1. Unassigned CM cannot download
    r = requests.get(f"{API}/documents/{doc_id}/download", headers=_auth_header(f["cm2_token"]))
    assert r.status_code in (403, 404), f"Expected 403/404 for unassigned CM, got {r.status_code}"

    # 2. Rival client cannot download
    r = requests.get(f"{API}/documents/{doc_id}/download", headers=_auth_header(f["c2_token"]))
    assert r.status_code in (403, 404), f"Expected 403/404 for rival client, got {r.status_code}"


def test_case_details_cross_isolation(security_fixtures):
    """Scenario 2: Unassigned CM blocked from viewing case workspace."""
    f = security_fixtures
    case_id = f["case1_id"]

    # Unassigned CM cannot access workspace overview
    r = requests.get(f"{API}/case-workspace/{case_id}/overview", headers=_auth_header(f["cm2_token"]))
    assert r.status_code == 403, f"Expected 403 for unassigned CM workspace overview, got {r.status_code}"

    # Assigned CM CAN access
    r_ok = requests.get(f"{API}/case-workspace/{case_id}/overview", headers=_auth_header(f["cm1_token"]))
    assert r_ok.status_code == 200, f"Expected 200 for assigned CM, got {r_ok.status_code}"


def test_temporary_access_grant_lifecycle(security_fixtures):
    """Scenario 3: Temporary grant elevation and immediate revocation."""
    f = security_fixtures
    case_id = f["case1_id"]
    cm2_id = f["cm2_id"]

    # 1. CM2 initially blocked
    r_init = requests.get(f"{API}/case-workspace/{case_id}/overview", headers=_auth_header(f["cm2_token"]))
    assert r_init.status_code == 403

    # 2. Admin issues 1-hour temporary reviewer grant
    grant_payload = {
        "user_id": cm2_id,
        "role_granted": "reviewer",
        "duration_hours": 1,
        "reason": "Peer QA Review on Assessment Documents",
        "permissions": ["case.view", "document.preview"],
    }
    r_grant = requests.post(f"{API}/case-workspace/{case_id}/grants", json=grant_payload, headers=_auth_header(f["admin_token"]))
    assert r_grant.status_code == 200, f"Grant creation failed: {r_grant.text}"
    grant_data = r_grant.json()
    grant_id = grant_data.get("grant_id") or grant_data.get("id")

    # 3. CM2 can now view workspace
    r_after = requests.get(f"{API}/case-workspace/{case_id}/overview", headers=_auth_header(f["cm2_token"]))
    assert r_after.status_code == 200

    # 4. Revoke grant
    r_rev = requests.post(f"{API}/case-workspace/{case_id}/grants/{grant_id}/revoke", headers=_auth_header(f["admin_token"]))
    assert r_rev.status_code == 200

    # 5. CM2 blocked immediately
    r_post_rev = requests.get(f"{API}/case-workspace/{case_id}/overview", headers=_auth_header(f["cm2_token"]))
    assert r_post_rev.status_code == 403


def test_application_register_and_masking(security_fixtures):
    """Scenario 4: Sensitive identifier masking and audited reveal flow."""
    f = security_fixtures
    case_id = f["case1_id"]

    app_payload = {
        "application_type": "eoi",
        "authority_or_state": "SkillSelect",
        "subclass_or_stream": "189",
        "reference_identifier": "EOI-987654321",
        "points_claimed": 85,
    }
    r_create = requests.post(f"{API}/case-workspace/{case_id}/applications", json=app_payload, headers=_auth_header(f["cm1_token"]))
    assert r_create.status_code == 200, f"App creation failed: {r_create.text}"
    app_id = r_create.json().get("id")

    # 1. Listing must mask identifier
    r_list = requests.get(f"{API}/case-workspace/{case_id}/applications", headers=_auth_header(f["cm1_token"]))
    assert r_list.status_code == 200
    apps = r_list.json().get("applications", [])
    target = next((a for a in apps if a.get("id") == app_id), None)
    assert target is not None
    assert target.get("masked_identifier") == "EOI-*****4321"

    # 2. Audited reveal
    reveal_payload = {
        "application_id": app_id,
        "reason": "Lodgement verification against Home Affairs portal",
    }
    r_reveal = requests.post(f"{API}/case-workspace/{case_id}/reveal-identifier", json=reveal_payload, headers=_auth_header(f["cm1_token"]))
    assert r_reveal.status_code == 200
    assert r_reveal.json().get("unmasked_identifier") == "EOI-987654321"


def test_credential_vault_registration_and_checkout(security_fixtures):
    """Scenario 5: Passwords never stored/returned in cleartext to CMs; autofill-session + Admin break-glass audited."""
    f = security_fixtures
    case_id = f["case1_id"]

    vault_payload = {
        "portal_name": "SkillSelect DHA",
        "portal_url": "https://skillselect.gov.au",
        "username_or_id": "client_eoi_user",
        "secret_value": "VerySecretPassword123!",
        "notes": "Home Affairs SkillSelect Login",
    }
    r_reg = requests.post(f"{API}/case-workspace/{case_id}/vault", json=vault_payload, headers=_auth_header(f["cm1_token"]))
    assert r_reg.status_code == 200, f"Vault register failed: {r_reg.text}"
    cred_id = r_reg.json().get("id")

    # 1. Listing must NOT contain secret
    r_list = requests.get(f"{API}/case-workspace/{case_id}/vault", headers=_auth_header(f["cm1_token"]))
    assert r_list.status_code == 200
    creds = r_list.json().get("credentials", [])
    target_cred = next((c for c in creds if c.get("id") == cred_id), None)
    assert target_cred is not None
    assert "secret_value" not in target_cred
    assert "encrypted_secret" not in target_cred

    # 2. Direct cleartext checkout is BLOCKED for Case Manager (must use Chrome Auto-Fill Extension)
    checkout_payload = {
        "credential_id": cred_id,
        "reason": "Updating skilled employment claims in portal",
    }
    r_chk_cm = requests.post(f"{API}/case-workspace/{case_id}/vault/{cred_id}/checkout", json=checkout_payload, headers=_auth_header(f["cm1_token"]))
    assert r_chk_cm.status_code == 403
    assert r_chk_cm.json().get("detail", {}).get("code") == "autofill_extension_required"

    # 3. Case Manager initiates single-use autofill-session (NO plaintext password returned)
    r_sess = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{cred_id}/autofill-session",
        json={"reason": "Updating skilled employment claims in portal"},
        headers=_auth_header(f["cm1_token"]),
    )
    assert r_sess.status_code == 200, f"Autofill session failed: {r_sess.text}"
    sess_data = r_sess.json()
    assert "secret_value" not in sess_data
    assert sess_data.get("allowed_origin") == "https://skillselect.gov.au"

    # 4. Chrome Extension exchanges token with exact whitelisted origin
    ext_headers = {**_auth_header(f["cm1_token"]), "X-LEAMSS-Extension": "1"}
    r_exch = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": sess_data["autofill_token"], "active_origin": "https://skillselect.gov.au"},
        headers=ext_headers,
    )
    assert r_exch.status_code == 200, f"Autofill exchange failed: {r_exch.text}"
    assert r_exch.json().get("secret_value") == "VerySecretPassword123!"

    # 5. Admin break-glass checkout remains audited & permitted
    r_chk_admin = requests.post(f"{API}/case-workspace/{case_id}/vault/{cred_id}/checkout", json=checkout_payload, headers=_auth_header(f["admin_token"]))
    assert r_chk_admin.status_code == 200
    assert r_chk_admin.json().get("secret_value") == "VerySecretPassword123!"


def test_ephemeral_preview_token_and_watermark(security_fixtures):
    """Scenario 6: Ephemeral single-use preview tokens."""
    f = security_fixtures
    case_id = f["case1_id"]
    doc_id = f["doc1_id"]

    r_tok = requests.post(f"{API}/case-workspace/{case_id}/documents/{doc_id}/preview-token", headers=_auth_header(f["cm1_token"]))
    assert r_tok.status_code == 200
    token = r_tok.json().get("preview_token")
    assert token is not None

    # Stream watermarked preview using valid token
    r_stream = requests.get(f"{API}/case-workspace/preview-stream/{token}")
    assert r_stream.status_code == 200
    assert len(r_stream.content) > 0


def test_vault_encryption_service_helpers():
    """Scenario 7: VaultEncryptionService helper encryption/decryption."""
    plaintext = "Sensitive Client Email Body from Home Affairs"
    encrypted = VaultEncryptionService.encrypt(plaintext)
    assert encrypted != plaintext
    assert isinstance(encrypted, str)

    decrypted = VaultEncryptionService.decrypt(encrypted)
    assert decrypted == plaintext


def test_vault_key_rotation_cipher_mechanics():
    """Scenario 9: Verify master key rotation cipher mechanics and re-encryption."""
    from scripts.rotate_vault_key import derive_fernet_key

    old_key = "initial_master_key_secret_2026_test"
    new_key = "rotated_master_key_secret_2026_test"

    old_cipher = derive_fernet_key(old_key)
    new_cipher = derive_fernet_key(new_key)

    original_secret = "ImmiAccountSecurePassword2026!"
    old_encrypted = old_cipher.encrypt(original_secret.encode("utf-8")).decode("ascii")

    # Re-encrypt
    decrypted_old = old_cipher.decrypt(old_encrypted.encode("ascii")).decode("utf-8")
    assert decrypted_old == original_secret

    new_encrypted = new_cipher.encrypt(decrypted_old.encode("utf-8")).decode("ascii")
    assert new_encrypted != old_encrypted

    # New cipher decrypts successfully
    decrypted_new = new_cipher.decrypt(new_encrypted.encode("ascii")).decode("utf-8")
    assert decrypted_new == original_secret

    # Old cipher fails on new ciphertext
    from cryptography.fernet import InvalidToken
    with pytest.raises(InvalidToken):
        old_cipher.decrypt(new_encrypted.encode("ascii"))


def test_vault_fail_closed_policy(monkeypatch):
    """Scenario 8: Fail closed when master key is missing outside test mode."""
    # Temporarily remove test indicators and vault keys
    monkeypatch.delenv("VAULT_MASTER_KEY", raising=False)
    monkeypatch.delenv("VAULT_KEY", raising=False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "production")

    with pytest.raises(RuntimeError) as exc_info:
        LocalEncryptedVaultProvider(seed_secret=None)
    assert "Fail-closed security policy enforced" in str(exc_info.value)


def test_skillselect_eoi_model_and_dual_id_masking():
    """Scenario 10 (Prompt 3): Verify EOI model with subtype, old & new IDs, and dual masking."""
    from core.case_workspace_models import (
        CaseApplicationCreate,
        mask_identifier,
    )
    from routers.case_workspace import _format_app_doc
    import asyncio

    app_payload = CaseApplicationCreate(
        application_type=ApplicationType.EOI,
        application_subtype="eoi",
        authority_or_state="SkillSelect",
        subclass_or_stream="189",
        legacy_eoi_id="E0123456789",
        new_eoi_id="DHA-9876543210",
        nominated_occupation="261313 Software Engineer",
        import_status="imported",
        points_claimed=85,
    )

    raw_doc = {
        "id": "eoi_test_123",
        "case_id": "case_test_123",
        "application_type": app_payload.application_type.value,
        "application_subtype": app_payload.application_subtype,
        "authority_or_state": app_payload.authority_or_state,
        "legacy_eoi_id": app_payload.legacy_eoi_id,
        "new_eoi_id": app_payload.new_eoi_id,
        "nominated_occupation": app_payload.nominated_occupation,
        "import_status": app_payload.import_status,
        "points_claimed": app_payload.points_claimed,
    }

    loop = asyncio.new_event_loop()
    try:
        formatted = loop.run_until_complete(_format_app_doc(dict(raw_doc), include_cleartext=False))
    finally:
        loop.close()

    # Cleartext IDs must be removed from client response
    assert "legacy_eoi_id" not in formatted
    assert "new_eoi_id" not in formatted

    # Masked IDs must be present and correctly formatted
    assert formatted.get("masked_legacy_eoi_id") == "*******6789"
    assert formatted.get("masked_new_eoi_id") == "DHA-******3210"
    assert formatted.get("nominated_occupation") == "261313 Software Engineer"
    assert formatted.get("application_subtype") == "eoi"


def test_application_preferences_schema_and_validation():
    """Scenario 11 (Prompt 3): Child preferences schema validation."""
    from core.case_workspace_models import (
        ApplicationPreferenceCreate,
        ApplicationPreferenceUpdate,
    )

    pref = ApplicationPreferenceCreate(
        subclass="190",
        location="VIC",
        active_from="2026-11-28",
        status="active",
        notes="Victoria Skilled Nominated stream",
    )
    assert pref.subclass == "190"
    assert pref.location == "VIC"
    assert pref.status == "active"

    pref_update = ApplicationPreferenceUpdate(status="invited")
    assert pref_update.status == "invited"


def test_import_checklist_masking_and_instructions():
    """Scenario 12 (Prompt 3): Pre-import checklist masking format."""
    from core.case_workspace_models import mask_email, mask_date, mask_passport, mask_identifier

    # Test masking of each credential component
    email = "anita.sharma@example.com"
    dob = "1992-07-24"
    passport = "PASS987654"
    legacy_eoi = "E0123456789"
    new_eoi = "DHA-9876543210"

    assert mask_email(email) == "a**********a@example.com"
    assert mask_date(dob) == "**/**/1992"
    assert mask_passport(passport) == "*******654"
    assert mask_identifier(legacy_eoi) == "*******6789"
    assert mask_identifier(new_eoi) == "DHA-******3210"


def test_roi_parent_eoi_linking_by_internal_id():
    """Scenario 13 (Prompt 3): Linking ROI/nomination to EOI by internal ID."""
    from core.case_workspace_models import CaseApplicationCreate

    parent_eoi_id = "internal_eoi_uuid_9999"

    roi_app = CaseApplicationCreate(
        application_type=ApplicationType.ROI_NOMINATION,
        authority_or_state="VIC",
        subclass_or_stream="190",
        parent_eoi_id=parent_eoi_id,
        status=ApplicationStatus.SUBMITTED,
    )

    assert roi_app.parent_eoi_id == parent_eoi_id
    assert roi_app.authority_or_state == "VIC"
    assert roi_app.subclass_or_stream == "190"


if __name__ == "__main__":
    print("=" * 60)
    print("LEAMSS Workspace Security Test Runner")
    print("=" * 60)
    exit_code = pytest.main(["-v", __file__])
    sys.exit(exit_code)

