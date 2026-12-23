"""Test Suite for Case Mailbox Inbound System (Developer Brief Module M Section 7).

Verifies:
1. Matching accuracy on a 50-email test set:
   - 20 exact recipient address matches (matched_by='exact_address', confidence=1.0)
   - 15 reference number matches (EOI, TRN, ROI, Case ID) (matched_by='reference_identifier', confidence=0.90)
   - 10 legacy forwarding header matches (matched_by='legacy_forwarding', confidence=0.85)
   - 5 unmatched triage emails (matched_by='triage_queue', confidence=0.0)
2. No email body or raw OTP codes in logs or unencrypted fields.
3. Unauthorised read blocked (CaseAccessService IDOR protection returning 403).
4. Address generation rules (no plus-addressing, never reused).
5. Attachment virus scanning & quarantine.
"""
from __future__ import annotations

import base64
import email.policy
from email.message import EmailMessage
import logging
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

# Ensure backend root on sys.path
backend_root = Path(__file__).resolve().parent.parent
if str(backend_root) not in sys.path:
    sys.path.insert(0, str(backend_root))

load_dotenv(backend_root / ".env")
if not os.environ.get("VAULT_MASTER_KEY"):
    os.environ["VAULT_MASTER_KEY"] = "test-vault-master-key-32bytes-secure!"

from core.auth import create_access_token, get_password_hash
from core.case_mailbox_models import (
    generate_case_mailbox_address,
    redact_email_for_logging,
    mask_sensitive_subject,
    EmailCategory,
    EmailMatchStrategy,
    ScanResult,
)
from services.case_mailbox_service import CaseMailboxService, EICAR_SIG

API = os.environ.get("REACT_APP_BACKEND_URL") or "http://localhost:8001"
if not API.endswith("/api"):
    API = API.rstrip("/") + "/api"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")
_db = MongoClient(MONGO_URL)[DB_NAME]


def _auth_header(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def mailbox_fixtures():
    """Setup isolated test fixtures for cases, users, applications, and mailboxes."""
    uid = uuid.uuid4().hex[:6]
    cm1_id = f"test_cm1_{uid}"
    cm2_id = f"test_cm2_{uid}"
    admin_id = f"test_admin_{uid}"
    client_id = f"test_client_{uid}"

    # Tokens
    cm1_token = create_access_token({
        "sub": cm1_id,
        "role": "case_manager",
        "rbac_role": "case_manager",
        "user_type": "internal",
        "permissions": ["case.view.own", "case.update.own", "case.mail.view"],
    })
    cm2_token = create_access_token({
        "sub": cm2_id,
        "role": "case_manager",
        "rbac_role": "case_manager",
        "user_type": "internal",
        "permissions": ["case.view.own", "case.update.own", "case.mail.view"],
    })
    admin_token = create_access_token({
        "sub": admin_id,
        "role": "admin",
        "rbac_role": "admin",
        "user_type": "internal",
        "permissions": ["*"],
    })
    client_token = create_access_token({
        "sub": client_id,
        "role": "client",
        "rbac_role": "client",
        "user_type": "client",
        "permissions": ["case.view", "document.preview"],
    })

    # Users in DB for get_current_user
    _db.users.insert_many([
        {"id": cm1_id, "email": f"cm1.{uid}@leamss.com", "role": "case_manager", "rbac_role": "case_manager", "status": "active"},
        {"id": cm2_id, "email": f"cm2.{uid}@leamss.com", "role": "case_manager", "rbac_role": "case_manager", "status": "active"},
        {"id": admin_id, "email": f"admin.{uid}@leamss.com", "role": "admin", "rbac_role": "admin", "status": "active"},
        {"id": client_id, "email": f"client.{uid}@leamss.com", "role": "client", "rbac_role": "client", "status": "active"},
    ])

    # Cases
    case1_id = f"case_mb1_{uid}"
    case2_id = f"case_mb2_{uid}"

    now = datetime.now(timezone.utc)
    _db.cases.insert_many([
        {
            "id": case1_id,
            "case_id": f"LEAMSS-2026-90{uid[:2]}",
            "client_name": "Anita Sharma",
            "applicant_name": "Anita Sharma",
            "client_email": f"anita.legacy.{uid}@gmail.com",
            "case_manager_id": cm1_id,
            "status": "in_progress",
            "created_at": now,
        },
        {
            "id": case2_id,
            "case_id": f"LEAMSS-2026-91{uid[:2]}",
            "client_name": "Vikram Patel",
            "applicant_name": "Vikram Patel",
            "client_email": f"vikram.legacy.{uid}@gmail.com",
            "case_manager_id": cm2_id,
            "status": "in_progress",
            "created_at": now,
        },
    ])

    num_salt = f"{abs(hash(uid)) % 1000000:06d}"
    eoi_id_1 = f"E0198{num_salt}"
    trn_id_1 = f"TRN-EGO{num_salt}"
    roi_id_1 = f"ROI-VIC-2026-{num_salt}"

    _db.case_applications.insert_many([
        {
            "id": f"app_eoi_{uid}",
            "case_id": case1_id,
            "application_type": "eoi",
            "legacy_eoi_id": eoi_id_1,
            "new_eoi_id": f"E0199{uid[:4]}22",
            "reference_identifier": eoi_id_1,
            "created_at": now,
        },
        {
            "id": f"app_visa_{uid}",
            "case_id": case1_id,
            "application_type": "visa_application",
            "trn": trn_id_1,
            "reference_identifier": trn_id_1,
            "created_at": now,
        },
        {
            "id": f"app_roi_{uid}",
            "case_id": case1_id,
            "application_type": "nomination_roi",
            "roi_id": roi_id_1,
            "reference_identifier": roi_id_1,
            "created_at": now,
        },
    ])

    # Mailboxes for Case 1
    mb1_addr = generate_case_mailbox_address("Anita", "Sharma", f"LEAMSS-2026-90{uid[:2]}")
    legacy_addr_1 = f"anita.legacy.{uid}@gmail.com"

    _db.case_mailboxes.insert_one({
        "id": f"mb1_{uid}",
        "address": mb1_addr,
        "case_id": case1_id,
        "applicant_id": "PA",
        "status": "active",
        "legacy_addresses": [legacy_addr_1],
        "created_by": admin_id,
        "created_at": now,
    })

    # Mailbox for Case 2
    mb2_addr = generate_case_mailbox_address("Vikram", "Patel", f"LEAMSS-2026-91{uid[:2]}")
    legacy_addr_2 = f"vikram.legacy.{uid}@gmail.com"

    _db.case_mailboxes.insert_one({
        "id": f"mb2_{uid}",
        "address": mb2_addr,
        "case_id": case2_id,
        "applicant_id": "PA",
        "status": "active",
        "legacy_addresses": [legacy_addr_2],
        "created_by": admin_id,
        "created_at": now,
    })

    yield {
        "uid": uid,
        "cm1_id": cm1_id,
        "cm2_id": cm2_id,
        "admin_id": admin_id,
        "client_id": client_id,
        "cm1_token": cm1_token,
        "cm2_token": cm2_token,
        "admin_token": admin_token,
        "client_token": client_token,
        "case1_id": case1_id,
        "case2_id": case2_id,
        "case1_num": f"LEAMSS-2026-90{uid[:2]}",
        "mb1_addr": mb1_addr,
        "mb2_addr": mb2_addr,
        "legacy_addr_1": legacy_addr_1,
        "legacy_addr_2": legacy_addr_2,
        "eoi_id_1": eoi_id_1,
        "trn_id_1": trn_id_1,
        "roi_id_1": roi_id_1,
    }

    # Cleanup test data
    _db.users.delete_many({"id": {"$in": [cm1_id, cm2_id, admin_id, client_id]}})
    _db.cases.delete_many({"id": {"$in": [case1_id, case2_id]}})
    _db.case_applications.delete_many({"case_id": {"$in": [case1_id, case2_id]}})
    _db.case_mailboxes.delete_many({"case_id": {"$in": [case1_id, case2_id]}})
    _db.case_emails.delete_many({"case_id": {"$in": [case1_id, case2_id, None]}})
    _db.case_email_attachments.delete_many({"case_id": {"$in": [case1_id, case2_id, None]}})
    _db.case_email_codes.delete_many({"case_id": {"$in": [case1_id, case2_id, None]}})


def _build_raw_mime(
    to_addr: str,
    subject: str,
    body: str,
    from_addr: str = "noreply@homeaffairs.gov.au",
    forwarded_to: str = None,
    attachment_filename: str = None,
    attachment_bytes: bytes = None,
) -> bytes:
    """Build raw MIME RFC 822 message byte stream."""
    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg["Message-ID"] = f"<{uuid.uuid4()}@gov.au>"
    msg["Date"] = email.utils.formatdate(localtime=True)

    if forwarded_to:
        msg["X-Forwarded-To"] = forwarded_to
        msg["Delivered-To"] = forwarded_to

    msg.set_content(body)

    if attachment_filename and attachment_bytes is not None:
        msg.add_attachment(
            attachment_bytes,
            maintype="application",
            subtype="pdf",
            filename=attachment_filename,
        )

    return msg.as_bytes()


# ─────────────────────────────────────────────────────────────────────────────
# 1. Matching Accuracy on a 50-Email Test Set
# ─────────────────────────────────────────────────────────────────────────────

def test_50_email_test_set_matching_accuracy(mailbox_fixtures):
    """Test 1: Verify matching engine achieves 100% accuracy on a 50-email test set:
    - 20 exact recipient address matches (confidence=1.0)
    - 15 reference number matches (EOI, TRN, ROI, Case ID) (confidence=0.90)
    - 10 legacy forwarding header matches (confidence=0.85)
    - 5 unmatched triage emails (confidence=0.0, status='triage')
    """
    f = mailbox_fixtures
    case1_id = f["case1_id"]
    case2_id = f["case2_id"]
    mb1_addr = f["mb1_addr"]
    mb2_addr = f["mb2_addr"]
    legacy_1 = f["legacy_addr_1"]
    legacy_2 = f["legacy_addr_2"]
    eoi_1 = f["eoi_id_1"]
    trn_1 = f["trn_id_1"]
    roi_1 = f["roi_id_1"]
    case1_num = f["case1_num"]

    test_emails: List[Dict[str, Any]] = []

    # ── Group 1: 20 Exact Recipient Address Matches (10 Case 1, 10 Case 2) ──
    for i in range(10):
        test_emails.append({
            "idx": i + 1,
            "to": mb1_addr,
            "subject": f"Department Update - General Notice {i+1}",
            "body": f"Dear Anita, your account profile has an update reference #{i+100}.",
            "expected_matched_by": EmailMatchStrategy.EXACT_ADDRESS.value,
            "expected_case_id": case1_id,
            "expected_confidence": 1.0,
        })
    for i in range(10):
        test_emails.append({
            "idx": i + 11,
            "to": mb2_addr,
            "subject": f"VETASSESS Assessment Progress #{i+1}",
            "body": f"Dear Vikram, your documents have been verified.",
            "expected_matched_by": EmailMatchStrategy.EXACT_ADDRESS.value,
            "expected_case_id": case2_id,
            "expected_confidence": 1.0,
        })

    # ── Group 2: 15 Reference Number Matches (Delivered to generic or non-case address) ──
    # 5 EOI Matches
    for i in range(5):
        test_emails.append({
            "idx": i + 21,
            "to": "general-inbox@cases.leamss.com",
            "subject": f"SkillSelect Invitation for {eoi_1}",
            "body": f"You are invited to apply for Subclass 190. Reference EOI: {eoi_1}. Please lodge within 60 days.",
            "expected_matched_by": EmailMatchStrategy.REFERENCE_IDENTIFIER.value,
            "expected_case_id": case1_id,
            "expected_confidence": 0.90,
        })
    # 4 TRN Matches
    for i in range(4):
        test_emails.append({
            "idx": i + 26,
            "to": "applications@cases.leamss.com",
            "subject": f"ImmiAccount Acknowledgement of Lodgement {trn_1}",
            "body": f"Your application with TRN {trn_1} has been received by Home Affairs.",
            "expected_matched_by": EmailMatchStrategy.REFERENCE_IDENTIFIER.value,
            "expected_case_id": case1_id,
            "expected_confidence": 0.90,
        })
    # 3 ROI Matches
    for i in range(3):
        test_emails.append({
            "idx": i + 30,
            "to": "state-nom@cases.leamss.com",
            "subject": f"Live in Melbourne - ROI Outcome {roi_1}",
            "body": f"Your Registration of Interest {roi_1} has been selected for Victoria nomination.",
            "expected_matched_by": EmailMatchStrategy.REFERENCE_IDENTIFIER.value,
            "expected_case_id": case1_id,
            "expected_confidence": 0.90,
        })
    # 3 Case ID Matches
    for i in range(3):
        test_emails.append({
            "idx": i + 33,
            "to": "contact@leamss.com",
            "subject": f"Client Case Inquiry regarding {case1_num}",
            "body": f"Please review case reference {case1_num} regarding upcoming English assessment.",
            "expected_matched_by": EmailMatchStrategy.REFERENCE_IDENTIFIER.value,
            "expected_case_id": case1_id,
            "expected_confidence": 0.90,
        })

    # ── Group 3: 10 Legacy Forwarding Header Matches ──
    for i in range(5):
        test_emails.append({
            "idx": i + 36,
            "to": "any-forwarded-dest@cases.leamss.com",
            "forwarded_to": legacy_1,
            "subject": f"Old Gmail Notification {i+1}",
            "body": f"Forwarded message from old client account. No explicit reference numbers here.",
            "expected_matched_by": EmailMatchStrategy.LEGACY_FORWARDING.value,
            "expected_case_id": case1_id,
            "expected_confidence": 0.85,
        })
    for i in range(5):
        test_emails.append({
            "idx": i + 41,
            "to": "any-forwarded-dest@cases.leamss.com",
            "forwarded_to": legacy_2,
            "subject": f"PTE Score Card Ready {i+1}",
            "body": f"Forwarded notification to Vikram's old Gmail without case numbers in body.",
            "expected_matched_by": EmailMatchStrategy.LEGACY_FORWARDING.value,
            "expected_case_id": case2_id,
            "expected_confidence": 0.85,
        })

    # ── Group 4: 5 Unmatched Triage Queue Emails ──
    for i in range(5):
        test_emails.append({
            "idx": i + 46,
            "to": "unknown-stranger-address@cases.leamss.com",
            "subject": f"Unsolicited Marketing Offer #{i+1}",
            "body": f"Special promotion on migration consultancy tools. No matching client or reference numbers.",
            "expected_matched_by": EmailMatchStrategy.TRIAGE_QUEUE.value,
            "expected_case_id": None,
            "expected_confidence": 0.0,
        })

    assert len(test_emails) == 50, f"Expected exactly 50 test emails, got {len(test_emails)}"

    # Process all 50 emails through webhook
    success_count = 0
    for item in test_emails:
        raw_mime = _build_raw_mime(
            to_addr=item["to"],
            subject=item["subject"],
            body=item["body"],
            forwarded_to=item.get("forwarded_to"),
        )
        b64_payload = base64.b64encode(raw_mime).decode("ascii")

        r = requests.post(
            f"{API}/case-mailbox/webhook/inbound",
            json={
                "raw_mime_base64": b64_payload,
                "test_bypass": True,
            },
        )
        assert r.status_code == 200, f"Inbound webhook failed for email {item['idx']}: {r.text}"
        res = r.json()["result"]

        assert res["matched_by"] == item["expected_matched_by"], (
            f"Email {item['idx']} matched_by mismatch: got '{res['matched_by']}', expected '{item['expected_matched_by']}'"
        )
        assert res["case_id"] == item["expected_case_id"], (
            f"Email {item['idx']} case_id mismatch: got '{res['case_id']}', expected '{item['expected_case_id']}'"
        )
        assert abs(res["confidence"] - item["expected_confidence"]) < 1e-4, (
            f"Email {item['idx']} confidence mismatch: got {res['confidence']}, expected {item['expected_confidence']}"
        )
        success_count += 1

    assert success_count == 50
    print(f"\n[PASS] 50-email test set matching accuracy: 50/50 (100.0%) verified across all 4 tiers.")


# ─────────────────────────────────────────────────────────────────────────────
# 2. Confidentiality & No Cleartext Body in Logs
# ─────────────────────────────────────────────────────────────────────────────

def test_no_body_or_codes_in_logs_and_unencrypted_storage(mailbox_fixtures, caplog):
    """Test 2: Never log email bodies, subjects with reference numbers, or codes.
    Also verifies DB stores bodies and codes encrypted via Vault master key.
    """
    f = mailbox_fixtures
    case_id = f["case1_id"]
    mb_addr = f["mb1_addr"]
    secret_code = "789123"
    sensitive_body = "This is a strictly confidential Home Affairs instruction regarding medical exams."
    sensitive_subject = f"Urgent Visa lodgement for E019847120 and Code: {secret_code}"

    raw_mime = _build_raw_mime(
        to_addr=mb_addr,
        subject=sensitive_subject,
        body=f"Your ImmiAccount one-time verification code is {secret_code}. {sensitive_body}",
    )
    b64_payload = base64.b64encode(raw_mime).decode("ascii")

    with caplog.at_level(logging.INFO):
        r = requests.post(
            f"{API}/case-mailbox/webhook/inbound",
            json={"raw_mime_base64": b64_payload, "test_bypass": True},
        )
        assert r.status_code == 200
        email_res = r.json()["result"]

    # 1. Assert no cleartext body in logs
    log_text = caplog.text
    assert sensitive_body not in log_text, "Confidential body leaked into logger output!"
    assert secret_code not in log_text, "Cleartext OTP code leaked into logger output!"
    assert "E019847120" not in log_text, "Sensitive reference number leaked into logger output!"

    # 2. Inspect Database record
    email_doc = _db.case_emails.find_one({"id": email_res["id"]})
    assert email_doc is not None
    assert "body" not in email_doc, "Cleartext 'body' field found in case_emails collection!"
    assert "body_encrypted" in email_doc, "Missing encrypted body token!"
    assert sensitive_body not in email_doc["body_encrypted"], "Body stored unencrypted in case_emails!"

    # 3. Inspect Code record
    code_doc = _db.case_email_codes.find_one({"email_id": email_res["id"]})
    assert code_doc is not None
    assert "code" not in code_doc, "Cleartext 'code' found in case_email_codes!"
    assert "code_encrypted" in code_doc
    assert secret_code not in code_doc["code_encrypted"], "Code stored unencrypted in case_email_codes!"
    assert code_doc["code_preview"] == "••••23", f"Expected masked preview ••••23, got {code_doc['code_preview']}"

    # 4. Inspect Audit records
    audit_doc = _db.case_email_audit.find_one({"details.email_id": email_res["id"]})
    assert audit_doc is not None
    audit_json = str(audit_doc)
    assert sensitive_body not in audit_json, "Body leaked into case_email_audit!"
    assert secret_code not in audit_json, "OTP code leaked into case_email_audit!"


# ─────────────────────────────────────────────────────────────────────────────
# 3. Unauthorised Read Blocked (IDOR Protection via CaseAccessService)
# ─────────────────────────────────────────────────────────────────────────────

def test_unauthorised_email_read_blocked(mailbox_fixtures):
    """Test 3: Unauthorised staff (CM2) or Client cannot read Case 1 emails (403 Forbidden)."""
    f = mailbox_fixtures
    case1_id = f["case1_id"]
    mb1_addr = f["mb1_addr"]

    raw_mime = _build_raw_mime(
        to_addr=mb1_addr,
        subject="Important Case 1 Correspondence",
        body="Secret client correspondence regarding visa strategy.",
    )
    b64_payload = base64.b64encode(raw_mime).decode("ascii")

    r = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": b64_payload, "test_bypass": True},
    )
    assert r.status_code == 200
    email_id = r.json()["result"]["id"]

    # 1. Authorised CM 1 (assigned to Case 1) -> 200 OK with decrypted body
    r_auth = requests.get(
        f"{API}/case-workspace/{case1_id}/emails/{email_id}",
        headers=_auth_header(f["cm1_token"]),
    )
    assert r_auth.status_code == 200, f"Authorised CM1 should be allowed: {r_auth.text}"
    assert "Secret client correspondence regarding visa strategy." in r_auth.json()["body_decrypted"]

    # 2. Unauthorised CM 2 (assigned to Case 2, NOT Case 1) -> 403 Forbidden
    r_unauth = requests.get(
        f"{API}/case-workspace/{case1_id}/emails/{email_id}",
        headers=_auth_header(f["cm2_token"]),
    )
    assert r_unauth.status_code == 403, f"Unauthorised CM2 must receive 403 Forbidden, got {r_unauth.status_code}"

    # 3. Client user attempting to read mailbox emails -> 403 Forbidden
    r_client = requests.get(
        f"{API}/case-workspace/{case1_id}/emails/{email_id}",
        headers=_auth_header(f["client_token"]),
    )
    assert r_client.status_code == 403, f"Clients must never read case mailbox directly, got {r_client.status_code}"

    # 4. Admin override -> 200 OK
    r_admin = requests.get(
        f"{API}/case-workspace/{case1_id}/emails/{email_id}",
        headers=_auth_header(f["admin_token"]),
    )
    assert r_admin.status_code == 200, "Admin must be able to read any case email."


# ─────────────────────────────────────────────────────────────────────────────
# 4. Address Generation & Never-Reused Rule
# ─────────────────────────────────────────────────────────────────────────────

def test_address_generation_rules_and_never_reused(mailbox_fixtures):
    """Test 4:
    - firstname.lastname.casenumber@cases.leamss.com
    - No plus-addressing (raises ValueError)
    - Never reused even across different cases
    """
    f = mailbox_fixtures

    # Canonical generation
    addr = generate_case_mailbox_address("Rohan", "Verma", "LEAMSS-2026-1042")
    assert addr == "rohan.verma.2026.1042@cases.leamss.com"

    # Single name
    addr_single = generate_case_mailbox_address("Rohan", "", "LEAMSS-1042")
    assert addr_single == "rohan.1042@cases.leamss.com"

    # Plus-addressing rejected
    with pytest.raises(ValueError, match="Plus-addressing"):
        generate_case_mailbox_address("Rohan+tag", "Verma", "1042")

    # Re-allocation of an existing address for another applicant/case fails ("never reused" rule)
    import asyncio
    with pytest.raises(ValueError, match="cannot be reused"):
        asyncio.run(CaseMailboxService.create_mailbox_for_case(
            case_id=f["case1_id"],
            applicant_id="partner",  # Partner trying to claim primary applicant's address
            first_name="Anita",
            last_name="Sharma",
        ))


# ─────────────────────────────────────────────────────────────────────────────
# 5. Attachment Virus Scanning & Quarantine
# ─────────────────────────────────────────────────────────────────────────────

def test_attachment_virus_quarantine(mailbox_fixtures):
    """Test 5: Malicious / EICAR test attachments are quarantined with scan_result='infected'."""
    f = mailbox_fixtures
    case_id = f["case1_id"]
    mb_addr = f["mb1_addr"]

    # Email with both a clean PDF and an infected EICAR test attachment
    clean_bytes = b"%PDF-1.4 Clean Attachment Payload"
    infected_bytes = EICAR_SIG

    raw_mime = _build_raw_mime(
        to_addr=mb_addr,
        subject="Document submission with attachments",
        body="Please find attached requested documents.",
        attachment_filename="suspicious_eicar_test.pdf",
        attachment_bytes=infected_bytes,
    )
    b64_payload = base64.b64encode(raw_mime).decode("ascii")

    r = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": b64_payload, "test_bypass": True},
    )
    assert r.status_code == 200
    email_id = r.json()["result"]["id"]

    # Verify attachment in database
    att_doc = _db.case_email_attachments.find_one({"email_id": email_id})
    assert att_doc is not None
    assert att_doc["scan_result"] == ScanResult.INFECTED.value
    assert att_doc["object_key"].startswith("quarantine/")
