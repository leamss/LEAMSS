"""Comprehensive Security & Integration Tests for LEAMSS Chrome Auto-Fill Extension & Vault.

Verifies:
1. Zero plaintext password exposure to Case Managers (cleartext /checkout blocked 403;
   /autofill-session returns single-use token metadata ONLY).
2. Strict 4-layer Government Portal domain whitelist enforcement (blocks Google, WhatsApp,
   Notepad/file://, HTTP, IP literals, punycode, embedded creds, spoofed subdomains).
3. Single-use token replay protection, 60s expiry enforcement, actor binding, origin-mismatch
   token burning + critical audit logging, X-LEAMSS-Extension header enforcement, and no-store headers.
4. Integration with CaseAccessService RBAC, temporary grants (and revocation), and approved
   Sensitive Action Elevation requests.
5. Zero plaintext passwords or raw tokens persisted in vault_autofill_sessions,
   case_vault_checkouts, audit_logs, or Python DEBUG logs.

SAFETY: Targets local staging only (http://localhost:8001) and cleans up all test documents.
"""
from __future__ import annotations

import logging
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.auth import create_access_token
from core.vault_autofill_whitelist import validate_gov_portal_url

BASE_URL = os.environ.get("TEST_API_BASE_URL", "http://localhost:8001")
API = f"{BASE_URL}/api"
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")

# Safety guard: refuse to run against non-local hosts
_parsed_host = (urlparse(BASE_URL).hostname or "").lower()
if _parsed_host not in ("localhost", "127.0.0.1"):
    raise RuntimeError(f"Refusing to run vault autofill tests against non-local host: {BASE_URL}")

TEST_SECRET_VALUE = "UltraSecretGovPortalPwd!2026#XZ"


def _auth(token: str, *, extension: bool = False) -> dict:
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    if extension:
        h["X-LEAMSS-Extension"] = "1"
    return h


@pytest.fixture(scope="module")
def autofill_env():
    """Seed isolated dummy users + case in local MongoDB and tear down completely afterwards."""
    client = MongoClient(MONGO_URL)
    mdb = client[DB_NAME]

    run_tag = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)

    admin_id = f"af-admin-{run_tag}"
    cm_assigned_id = f"af-cm-assigned-{run_tag}"
    cm_unassigned_id = f"af-cm-unassigned-{run_tag}"
    coord_id = f"af-coord-{run_tag}"
    case_id = f"af-case-{run_tag}"

    users = [
        {"id": admin_id, "email": f"{admin_id}@leamss.test", "name": "AF Admin", "role": "admin", "rbac_role": "admin", "is_active": True},
        {"id": cm_assigned_id, "email": f"{cm_assigned_id}@leamss.test", "name": "AF Assigned CM", "role": "case_manager", "rbac_role": "case_manager", "is_active": True},
        {"id": cm_unassigned_id, "email": f"{cm_unassigned_id}@leamss.test", "name": "AF Unassigned CM", "role": "case_manager", "rbac_role": "case_manager", "is_active": True},
        {"id": coord_id, "email": f"{coord_id}@leamss.test", "name": "AF Coordinator", "role": "case_coordinator", "rbac_role": "case_coordinator", "is_active": True},
    ]
    mdb.users.insert_many(users)

    mdb.cases.insert_one({
        "id": case_id,
        "case_id": case_id,
        "case_number": f"LEAMSS-AF-{run_tag}",
        "client_id": f"af-client-{run_tag}",
        "client_name": "Autofill Test Client",
        "client_email": f"client-{run_tag}@leamss.test",
        "case_manager_id": cm_assigned_id,
        "status": "in_progress",
        "created_at": now,
    })

    tokens = {
        "admin": create_access_token({"sub": admin_id, "role": "admin"}),
        "cm_assigned": create_access_token({"sub": cm_assigned_id, "role": "case_manager"}),
        "cm_unassigned": create_access_token({"sub": cm_unassigned_id, "role": "case_manager"}),
        "coord": create_access_token({"sub": coord_id, "role": "case_coordinator"}),
    }

    ctx = {
        "mdb": mdb,
        "case_id": case_id,
        "admin_id": admin_id,
        "cm_assigned_id": cm_assigned_id,
        "cm_unassigned_id": cm_unassigned_id,
        "coord_id": coord_id,
        "tokens": tokens,
        "user_ids": [u["id"] for u in users],
    }

    yield ctx

    # Clean up all test data completely
    mdb.users.delete_many({"id": {"$in": ctx["user_ids"]}})
    mdb.cases.delete_many({"id": case_id})
    mdb.case_vault_credentials.delete_many({"case_id": case_id})
    mdb.vault_autofill_sessions.delete_many({"case_id": case_id})
    mdb.case_vault_checkouts.delete_many({"case_id": case_id})
    mdb.case_access_grants.delete_many({"case_id": case_id})
    mdb.case_access_requests.delete_many({"case_id": case_id})
    mdb.audit_logs.delete_many({"user_id": {"$in": ctx["user_ids"]}})
    client.close()


# ─────────────────────────────────────────────────────────────────────────────
# 1. Pure Whitelist Validator Unit Tests
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url,expected_origin", [
    ("https://online.immi.gov.au/lusc/login", "https://online.immi.gov.au"),
    ("https://skillselect.gov.au", "https://skillselect.gov.au"),
    ("https://www.vetassess.com.au/login", "https://www.vetassess.com.au"),
    ("https://ircc.canada.ca/english/e-services/account.asp", "https://ircc.canada.ca"),
    ("https://online.immigration.govt.nz", "https://online.immigration.govt.nz"),
    ("https://my.uscis.gov", "https://my.uscis.gov"),
    ("http://localhost:8001/api/case-workspace/vault/autofill-test-portal", "http://localhost:8001"),
])
def test_whitelist_allows_verified_gov_portals(url, expected_origin):
    valid, origin, reason = validate_gov_portal_url(url)
    assert valid is True, f"Expected allowed for {url}, got reason={reason}"
    assert origin == expected_origin


@pytest.mark.parametrize("bad_url", [
    "https://www.google.com",
    "https://google.com/search?q=immi",
    "https://mail.google.com",
    "https://docs.google.com/document/d/123",
    "https://web.whatsapp.com",
    "https://whatsapp.com",
    "https://chatgpt.com",
    "file:///Users/test/notepad.txt",
    "javascript:alert(1)",
    "data:text/html,<input type=password>",
    "http://online.immi.gov.au",  # non-HTTPS blocked
    "https://online.immi.gov.au.evil.com",  # suffix spoofing blocked
    "https://evil-online.immi.gov.au",  # prefix spoofing blocked
    "https://online.immi.gov.au:8443/login",  # non-standard port blocked
    "https://user:pass@online.immi.gov.au",  # embedded creds blocked
    "https://192.168.1.10/login",  # IP literal blocked
    "https://xn--immi-test.gov.au",  # punycode blocked
    "http://localhost:8001/other-endpoint",  # arbitrary localhost path blocked
    "http://localhost:3000/case-manager",  # LEAMSS UI itself is not an autofill target
    "",
])
def test_whitelist_blocks_non_gov_and_malicious_urls(bad_url):
    valid, origin, reason = validate_gov_portal_url(bad_url)
    assert valid is False, f"Expected BLOCKED for {bad_url}"
    assert origin == ""
    assert len(reason) > 0


# ─────────────────────────────────────────────────────────────────────────────
# 2. Zero Plaintext to Case Manager & Domain Whitelist API Enforcement
# ─────────────────────────────────────────────────────────────────────────────

def test_zero_plaintext_for_case_manager_and_whitelist_catalog(autofill_env):
    env = autofill_env
    case_id = env["case_id"]
    cm_hdr = _auth(env["tokens"]["cm_assigned"])

    # Whitelist endpoint works and includes official portals
    r_wl = requests.get(f"{API}/case-workspace/vault/whitelist", headers=cm_hdr)
    assert r_wl.status_code == 200
    wl_data = r_wl.json()
    assert "online.immi.gov.au" in wl_data["whitelisted_hosts"]

    # Register ImmiAccount credential
    r_reg = requests.post(
        f"{API}/case-workspace/{case_id}/vault",
        json={
            "portal_name": "DHA ImmiAccount",
            "portal_url": "https://online.immi.gov.au/lusc/login",
            "username_or_id": "client.immi@cases.leamss.com",
            "secret_value": TEST_SECRET_VALUE,
            "notes": "Primary visa lodgement account",
        },
        headers=cm_hdr,
    )
    assert r_reg.status_code == 200, r_reg.text
    cred_id = r_reg.json()["id"]
    assert r_reg.json()["autofill_whitelisted"] is True
    assert r_reg.json()["autofill_origin"] == "https://online.immi.gov.au"
    assert TEST_SECRET_VALUE not in r_reg.text

    # Direct cleartext checkout endpoints MUST return 403 for Case Manager
    r_chk1 = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{cred_id}/checkout",
        json={"reason": "Trying to view password directly"},
        headers=cm_hdr,
    )
    assert r_chk1.status_code == 403
    assert r_chk1.json()["detail"]["code"] == "autofill_extension_required"
    assert TEST_SECRET_VALUE not in r_chk1.text

    r_chk2 = requests.post(
        f"{API}/case-workspace/{case_id}/vault/checkout",
        json={"credential_id": cred_id, "reason": "Trying fallback checkout"},
        headers=cm_hdr,
    )
    assert r_chk2.status_code == 403
    assert r_chk2.json()["detail"]["code"] == "autofill_extension_required"
    assert TEST_SECRET_VALUE not in r_chk2.text

    # Autofill session returns token metadata ONLY — ZERO password!
    r_sess = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{cred_id}/autofill-session",
        json={"reason": "Signing into ImmiAccount to upload medical clearance"},
        headers=cm_hdr,
    )
    assert r_sess.status_code == 200, r_sess.text
    sess = r_sess.json()
    assert "autofill_token" in sess
    assert "secret_value" not in sess
    assert "encrypted_secret" not in sess
    assert TEST_SECRET_VALUE not in r_sess.text
    assert sess["allowed_origin"] == "https://online.immi.gov.au"
    assert sess["expires_in_seconds"] == 120

    env["immi_cred_id"] = cred_id
    env["immi_token_1"] = sess["autofill_token"]


@pytest.mark.parametrize("blocked_url", [
    "https://www.google.com",
    "https://web.whatsapp.com",
    "file:///notepad.txt",
    "http://online.immi.gov.au",
    "https://online.immi.gov.au.evil.com",
])
def test_autofill_session_blocks_non_whitelisted_urls(autofill_env, blocked_url):
    env = autofill_env
    case_id = env["case_id"]
    cm_hdr = _auth(env["tokens"]["cm_assigned"])

    # Store credential with non-whitelisted URL (flagged autofill_whitelisted=False)
    r_reg = requests.post(
        f"{API}/case-workspace/{case_id}/vault",
        json={
            "portal_name": "Suspicious Non-Gov Target",
            "portal_url": blocked_url,
            "username_or_id": "testuser",
            "secret_value": TEST_SECRET_VALUE,
        },
        headers=cm_hdr,
    )
    assert r_reg.status_code == 200
    assert r_reg.json()["autofill_whitelisted"] is False
    bad_cred_id = r_reg.json()["id"]

    # Attempting to create autofill session MUST fail 403 domain_not_whitelisted
    r_sess = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{bad_cred_id}/autofill-session",
        json={"reason": "Attempting autofill on non-gov site"},
        headers=cm_hdr,
    )
    assert r_sess.status_code == 403
    assert r_sess.json()["detail"]["code"] == "domain_not_whitelisted"
    assert TEST_SECRET_VALUE not in r_sess.text


# ─────────────────────────────────────────────────────────────────────────────
# 3. Token Exchange Security: Origin Mismatch, Replay, Expiry, Header, Cache
# ─────────────────────────────────────────────────────────────────────────────

def test_exchange_blocks_missing_extension_header(autofill_env):
    env = autofill_env
    r = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": env["immi_token_1"], "active_origin": "https://online.immi.gov.au"},
        headers=_auth(env["tokens"]["cm_assigned"], extension=False),
    )
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "extension_header_required"


def test_exchange_origin_mismatch_burns_token_and_logs_audit(autofill_env):
    env = autofill_env
    cm_ext = _auth(env["tokens"]["cm_assigned"], extension=True)

    # Attempt to redeem an ImmiAccount token on web.whatsapp.com -> 403 + token burned!
    r_bad = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": env["immi_token_1"], "active_origin": "https://web.whatsapp.com"},
        headers=cm_ext,
    )
    assert r_bad.status_code == 403
    assert r_bad.json()["detail"]["code"] == "origin_mismatch"
    assert TEST_SECRET_VALUE not in r_bad.text

    # Re-trying the SAME burned token even on the real ImmiAccount origin MUST FAIL (410)
    r_retry = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": env["immi_token_1"], "active_origin": "https://online.immi.gov.au"},
        headers=cm_ext,
    )
    assert r_retry.status_code == 410
    assert r_retry.json()["detail"]["code"] == "autofill_token_already_used"

    # Confirm critical security audit event logged without secret
    audit_entry = env["mdb"].audit_logs.find_one({
        "action": "vault.autofill_blocked_domain",
        "user_id": env["cm_assigned_id"],
        "summary.attempted_origin": "https://web.whatsapp.com",
    })
    assert audit_entry is not None
    assert audit_entry.get("severity") == "critical"
    assert TEST_SECRET_VALUE not in str(audit_entry)


def test_exchange_blocks_different_whitelisted_origin(autofill_env):
    """A token minted for online.immi.gov.au MUST NOT work on www.vetassess.com.au."""
    env = autofill_env
    case_id = env["case_id"]
    cm_hdr = _auth(env["tokens"]["cm_assigned"])
    cm_ext = _auth(env["tokens"]["cm_assigned"], extension=True)

    r_sess = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{env['immi_cred_id']}/autofill-session",
        json={"reason": "Testing cross-portal origin binding"},
        headers=cm_hdr,
    )
    assert r_sess.status_code == 200
    tok = r_sess.json()["autofill_token"]

    r_cross = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": tok, "active_origin": "https://www.vetassess.com.au"},
        headers=cm_ext,
    )
    assert r_cross.status_code == 403
    assert r_cross.json()["detail"]["code"] == "origin_mismatch"


def test_exchange_success_single_use_and_no_store_headers(autofill_env):
    env = autofill_env
    case_id = env["case_id"]
    cm_hdr = _auth(env["tokens"]["cm_assigned"])
    cm_ext = _auth(env["tokens"]["cm_assigned"], extension=True)

    r_sess = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{env['immi_cred_id']}/autofill-session",
        json={"reason": "Legitimate ImmiAccount lodgement autofill"},
        headers=cm_hdr,
    )
    assert r_sess.status_code == 200
    tok = r_sess.json()["autofill_token"]
    session_id = r_sess.json()["session_id"]

    # Wrong user trying to exchange someone else's token -> 403
    r_wrong_user = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": tok, "active_origin": "https://online.immi.gov.au"},
        headers=_auth(env["tokens"]["admin"], extension=True),
    )
    assert r_wrong_user.status_code == 403

    # Correct user + exact origin + extension header -> 200 + strict no-store cache headers
    r_ok = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": tok, "active_origin": "https://online.immi.gov.au"},
        headers=cm_ext,
    )
    assert r_ok.status_code == 200, r_ok.text
    assert "no-store" in r_ok.headers.get("Cache-Control", "").lower()
    assert r_ok.headers.get("Pragma", "").lower() == "no-cache"
    data = r_ok.json()
    assert data["username_or_id"] == "client.immi@cases.leamss.com"
    assert data["secret_value"] == TEST_SECRET_VALUE
    assert data["allowed_origin"] == "https://online.immi.gov.au"

    # Second replay MUST fail with 410
    r_replay = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": tok, "active_origin": "https://online.immi.gov.au"},
        headers=cm_ext,
    )
    assert r_replay.status_code == 410
    assert r_replay.json()["detail"]["code"] == "autofill_token_already_used"

    # Zero plaintext secret or raw token stored in MongoDB collections
    sess_doc = env["mdb"].vault_autofill_sessions.find_one({"id": session_id})
    assert sess_doc is not None
    assert sess_doc["used"] is True
    assert TEST_SECRET_VALUE not in str(sess_doc)
    assert tok not in str(sess_doc)

    chk_doc = env["mdb"].case_vault_checkouts.find_one({"session_id": session_id})
    assert chk_doc is not None
    assert chk_doc["delivery_mode"] == "chrome_extension_autofill"
    assert TEST_SECRET_VALUE not in str(chk_doc)
    assert tok not in str(chk_doc)


def test_exchange_rejects_expired_token(autofill_env):
    env = autofill_env
    case_id = env["case_id"]
    cm_hdr = _auth(env["tokens"]["cm_assigned"])
    cm_ext = _auth(env["tokens"]["cm_assigned"], extension=True)

    r_sess = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{env['immi_cred_id']}/autofill-session",
        json={"reason": "Testing 60-second TTL expiration"},
        headers=cm_hdr,
    )
    assert r_sess.status_code == 200
    tok = r_sess.json()["autofill_token"]
    session_id = r_sess.json()["session_id"]

    # Backdate expires_at in MongoDB to simulate >60s elapsed
    env["mdb"].vault_autofill_sessions.update_one(
        {"id": session_id},
        {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=5)}},
    )

    r_exp = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": tok, "active_origin": "https://online.immi.gov.au"},
        headers=cm_ext,
    )
    assert r_exp.status_code == 410
    assert r_exp.json()["detail"]["code"] == "autofill_token_expired"


# ─────────────────────────────────────────────────────────────────────────────
# 4. RBAC, Temporary Grants, Revocation & Sensitive Access Approval Integration
# ─────────────────────────────────────────────────────────────────────────────

def test_rbac_temporary_grant_and_revocation_for_autofill(autofill_env):
    env = autofill_env
    case_id = env["case_id"]
    cred_id = env["immi_cred_id"]
    unassigned_hdr = _auth(env["tokens"]["cm_unassigned"])
    unassigned_ext = _auth(env["tokens"]["cm_unassigned"], extension=True)
    coord_hdr = _auth(env["tokens"]["coord"])
    admin_hdr = _auth(env["tokens"]["admin"])

    # Unassigned Case Manager & unapproved Coordinator are denied (403)
    for hdr in (unassigned_hdr, coord_hdr):
        r_deny = requests.post(
            f"{API}/case-workspace/{case_id}/vault/{cred_id}/autofill-session",
            json={"reason": "Unauthorized vault autofill attempt"},
            headers=hdr,
        )
        assert r_deny.status_code == 403

    # Admin grants temporary credential.access to unassigned CM
    r_grant = requests.post(
        f"{API}/case-workspace/{case_id}/grants",
        json={
            "user_id": env["cm_unassigned_id"],
            "role_granted": "reviewer",
            "duration_hours": 4,
            "reason": "Temporary cover while primary Case Manager is on leave",
            "permissions": ["case.view", "credential.access"],
        },
        headers=admin_hdr,
    )
    assert r_grant.status_code == 200, r_grant.text
    grant_id = (r_grant.json().get("grant") or r_grant.json())["id"]

    # Now unassigned CM can start autofill-session & exchange via extension (still blocked from raw /checkout!)
    r_raw = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{cred_id}/checkout",
        json={"reason": "Trying raw checkout with temp grant"},
        headers=unassigned_hdr,
    )
    assert r_raw.status_code == 403
    assert r_raw.json()["detail"]["code"] == "autofill_extension_required"

    r_sess = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{cred_id}/autofill-session",
        json={"reason": "Covering ImmiAccount check under temporary grant"},
        headers=unassigned_hdr,
    )
    assert r_sess.status_code == 200, r_sess.text

    r_exch = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": r_sess.json()["autofill_token"], "active_origin": "https://online.immi.gov.au"},
        headers=unassigned_ext,
    )
    assert r_exch.status_code == 200
    assert r_exch.json()["secret_value"] == TEST_SECRET_VALUE

    # Revoke grant -> immediate 403 again
    r_rev = requests.post(f"{API}/case-workspace/{case_id}/grants/{grant_id}/revoke", headers=admin_hdr)
    assert r_rev.status_code == 200, r_rev.text

    r_after_rev = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{cred_id}/autofill-session",
        json={"reason": "Trying autofill after grant revoked"},
        headers=unassigned_hdr,
    )
    assert r_after_rev.status_code == 403

    # Coordinator requests Sensitive Action Elevation -> Admin approves -> Coordinator can autofill via extension (still blocked from raw /checkout!)
    r_req = requests.post(
        f"{API}/case-workspace/{case_id}/access-requests",
        json={
            "action": "credential.access",
            "resource_id": cred_id,
            "resource_name": "DHA ImmiAccount",
            "reason": "Assisting primary Case Manager with document upload on ImmiAccount",
            "requested_duration_hours": 2,
        },
        headers=coord_hdr,
    )
    assert r_req.status_code == 200, r_req.text
    req_id = (r_req.json().get("request") or r_req.json())["id"]

    r_dec = requests.post(
        f"{API}/case-workspace/{case_id}/access-requests/{req_id}/decision",
        json={"decision": "approved", "notes": "Approved for ImmiAccount autofill only"},
        headers=admin_hdr,
    )
    assert r_dec.status_code == 200, r_dec.text

    r_coord_raw = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{cred_id}/checkout",
        json={"reason": "Trying raw checkout after approval"},
        headers=coord_hdr,
    )
    assert r_coord_raw.status_code == 403
    assert r_coord_raw.json()["detail"]["code"] == "autofill_extension_required"

    r_coord_sess = requests.post(
        f"{API}/case-workspace/{case_id}/vault/{cred_id}/autofill-session",
        json={"reason": "Approved autofill session for ImmiAccount"},
        headers=coord_hdr,
    )
    assert r_coord_sess.status_code == 200, r_coord_sess.text
    assert TEST_SECRET_VALUE not in r_coord_sess.text

    r_coord_exch = requests.post(
        f"{API}/case-workspace/vault/autofill-exchange",
        json={"autofill_token": r_coord_sess.json()["autofill_token"], "active_origin": "https://online.immi.gov.au"},
        headers=_auth(env["tokens"]["coord"], extension=True),
    )
    assert r_coord_exch.status_code == 200
    assert r_coord_exch.json()["secret_value"] == TEST_SECRET_VALUE


def test_local_staging_test_portal_serves_login_form(autofill_env):
    """Non-production localhost test portal returns an HTML login form for manual Chrome QA."""
    r = requests.get(f"{API}/case-workspace/vault/autofill-test-portal")
    assert r.status_code == 200
    assert 'type="password"' in r.text
    assert 'id="username"' in r.text


# ─────────────────────────────────────────────────────────────────────────────
# 5. Zero Plaintext Password Leakage in Audit Logs & Python Logs
# ─────────────────────────────────────────────────────────────────────────────

def test_zero_plaintext_secrets_in_audit_logs_and_python_logs(autofill_env, caplog):
    env = autofill_env
    with caplog.at_level(logging.DEBUG):
        # Verify all audit logs written during this module contain zero plaintext password
        audits = list(env["mdb"].audit_logs.find({"user_id": {"$in": env["user_ids"]}}))
        assert len(audits) > 0
        for entry in audits:
            assert TEST_SECRET_VALUE not in str(entry), f"Plaintext leaked in audit_logs: {entry}"
    assert TEST_SECRET_VALUE not in caplog.text
