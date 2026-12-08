"""Comprehensive Test Suite for Prompt 4C: Mailbox Screens, Codes Panel, Team Mailbox,
Triage Queue, Admin Per-Country Recognition Rules, Zero-PII AI & Staff Alerts.

Tests EVERY permission rule from Developer Brief Module M Sections 6 & 7.6:
1. Case -> Emails tab: Inbox, Sent, Drafts, search, labels, unread counts.
2. Save attachment to Case Documents (clean vs infected, RBAC enforcement, audit).
3. Share single letter to Client Portal (staff RBAC, OTP share blocked, client-safe /shared-letters).
4. Codes Panel & Vault Tier rules (Tier A coordinator blocked without approval, allowed after approval;
   Tier B coordinator direct with reason; email body redacts OTP; every view logged in case_email_audit
   with zero cleartext code).
5. Mailbox address creation permissions (Admin/Case Head/CM allowed; Coordinator & Client blocked).
6. Team Mailbox (Admin all cases; Case Head permitted area only; CM/Coordinator/Client blocked;
   unread counts, filters, assign, mark done).
7. Triage Queue (Admin/Case Head manual file to case with audit; CM/Coordinator/Client blocked).
8. Admin-configurable per-country Recognition Rules (Admin CRUD; non-Admin blocked; downstream
   timeline entry, task, My Today alert).
9. Zero-PII AI classification (strips names, emails, IDs, and ALL numbers before calling AI).
10. Optional staff email alert ("New email in case <no.> – open the portal" — NEVER includes content).
"""
from __future__ import annotations

import asyncio
import base64
from email.message import EmailMessage
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

backend_root = Path(__file__).resolve().parent.parent
if str(backend_root) not in sys.path:
    sys.path.insert(0, str(backend_root))

load_dotenv(backend_root / ".env")
if not os.environ.get("VAULT_MASTER_KEY"):
    os.environ["VAULT_MASTER_KEY"] = "test-vault-master-key-32bytes-secure!"

from core.auth import create_access_token
from core.case_mailbox_models import strip_pii_for_ai, EmailCategory
from services.case_mailbox_service import CaseMailboxService, EICAR_SIG
from services.case_mailbox_recognition import CaseMailboxRecognitionService

API = os.environ.get("REACT_APP_BACKEND_URL") or "http://localhost:8001"
if not API.endswith("/api"):
    API = API.rstrip("/") + "/api"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")
_db = MongoClient(MONGO_URL)[DB_NAME]


def _hdr(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _build_mime_b64(
    to_addr: str,
    subject: str,
    body: str,
    from_addr: str = "noreply@homeaffairs.gov.au",
    attachment: tuple | None = None,
) -> str:
    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg["Message-ID"] = f"<{uuid.uuid4()}@test.gov.au>"
    msg.set_content(body)
    if attachment:
        filename, content_bytes, maintype, subtype = attachment
        msg.add_attachment(content_bytes, maintype=maintype, subtype=subtype, filename=filename)
    return base64.b64encode(msg.as_bytes()).decode("ascii")


@pytest.fixture(scope="module")
def fx():
    """Create isolated users across every role and two cases across two areas."""
    uid = uuid.uuid4().hex[:6]

    admin_id = f"p4c_admin_{uid}"
    head_id = f"p4c_head_{uid}"
    cm1_id = f"p4c_cm1_{uid}"
    cm2_id = f"p4c_cm2_{uid}"
    coord1_id = f"p4c_coord1_{uid}"
    coord2_id = f"p4c_coord2_{uid}"
    client1_id = f"p4c_client1_{uid}"
    client2_id = f"p4c_client2_{uid}"
    reviewer_id = f"p4c_reviewer_{uid}"

    case1_id = f"p4c-case1-{uid}"
    case2_id = f"p4c-case2-{uid}"
    case1_num = f"LEAMSS-2026-4C1-{uid}"
    case2_num = f"LEAMSS-2026-4C2-{uid}"

    users = [
        {"id": admin_id, "email": f"admin.{uid}@leamss.com", "full_name": "Rohit Admin", "role": "admin", "rbac_role": "admin", "status": "active"},
        # Case Head explicitly scoped to Area A (case1_id only)
        {"id": head_id, "email": f"khushii.{uid}@leamss.com", "full_name": "Khushii Head", "role": "case_head", "rbac_role": "case_head", "permitted_case_ids": [case1_id], "status": "active"},
        {"id": cm1_id, "email": f"cm1.{uid}@leamss.com", "full_name": "CM One", "role": "case_manager", "rbac_role": "case_manager", "status": "active", "mailbox_email_alerts": True},
        {"id": cm2_id, "email": f"cm2.{uid}@leamss.com", "full_name": "CM Two", "role": "case_manager", "rbac_role": "case_manager", "status": "active"},
        {"id": coord1_id, "email": f"yogini.{uid}@leamss.com", "full_name": "Yogini Coordinator", "role": "coordinator", "rbac_role": "coordinator", "status": "active"},
        {"id": coord2_id, "email": f"coord2.{uid}@leamss.com", "full_name": "Other Coordinator", "role": "coordinator", "rbac_role": "coordinator", "status": "active"},
        {"id": client1_id, "email": f"anita.{uid}@example.com", "full_name": "Anita Sharma", "role": "client", "rbac_role": "client", "status": "active"},
        {"id": client2_id, "email": f"other.{uid}@example.com", "full_name": "Other Client", "role": "client", "rbac_role": "client", "status": "active"},
        {"id": reviewer_id, "email": f"rev.{uid}@leamss.com", "full_name": "Temp Reviewer", "role": "case_manager", "rbac_role": "case_manager", "status": "active"},
    ]
    _db.users.insert_many(users)

    tokens = {
        "admin": create_access_token({"sub": admin_id, "role": "admin", "rbac_role": "admin", "permissions": ["*"]}),
        "head": create_access_token({"sub": head_id, "role": "case_head", "rbac_role": "case_head"}),
        "cm1": create_access_token({"sub": cm1_id, "role": "case_manager", "rbac_role": "case_manager"}),
        "cm2": create_access_token({"sub": cm2_id, "role": "case_manager", "rbac_role": "case_manager"}),
        "coord1": create_access_token({"sub": coord1_id, "role": "coordinator", "rbac_role": "coordinator"}),
        "coord2": create_access_token({"sub": coord2_id, "role": "coordinator", "rbac_role": "coordinator"}),
        "client1": create_access_token({"sub": client1_id, "role": "client", "rbac_role": "client"}),
        "client2": create_access_token({"sub": client2_id, "role": "client", "rbac_role": "client"}),
        "reviewer": create_access_token({"sub": reviewer_id, "role": "case_manager", "rbac_role": "case_manager"}),
    }

    now = datetime.now(timezone.utc)
    _db.cases.insert_many([
        {
            "id": case1_id,
            "case_id": case1_num,
            "client_id": client1_id,
            "client_name": "Anita Sharma",
            "client_email": f"anita.{uid}@example.com",
            "case_manager_id": cm1_id,
            "coordinator_id": coord1_id,
            "case_head_id": head_id,
            "country": "AU",
            "status": "in_progress",
            "created_at": now,
        },
        {
            "id": case2_id,
            "case_id": case2_num,
            "client_id": client2_id,
            "client_name": "Rajesh Patel",
            "client_email": f"other.{uid}@example.com",
            "case_manager_id": cm2_id,
            "coordinator_id": coord2_id,
            "country": "CA",
            "status": "in_progress",
            "created_at": now,
        },
    ])

    # Create mailboxes for Case 1 and Case 2
    r1 = requests.post(
        f"{API}/case-workspace/{case1_id}/mailbox",
        json={"applicant_id": "PA", "first_name": "Anita", "last_name": f"Sharma{uid}"},
        headers=_hdr(tokens["admin"]),
    )
    assert r1.status_code == 200, r1.text
    mb1_addr = r1.json()["mailbox"]["address"]

    r2 = requests.post(
        f"{API}/case-workspace/{case2_id}/mailbox",
        json={"applicant_id": "PA", "first_name": "Rajesh", "last_name": f"Patel{uid}"},
        headers=_hdr(tokens["admin"]),
    )
    assert r2.status_code == 200, r2.text
    mb2_addr = r2.json()["mailbox"]["address"]

    data = {
        "uid": uid,
        "ids": {
            "admin": admin_id,
            "head": head_id,
            "cm1": cm1_id,
            "cm2": cm2_id,
            "coord1": coord1_id,
            "coord2": coord2_id,
            "client1": client1_id,
            "client2": client2_id,
            "reviewer": reviewer_id,
            "case1": case1_id,
            "case2": case2_id,
            "case1_num": case1_num,
            "case2_num": case2_num,
        },
        "tokens": tokens,
        "mb1": mb1_addr,
        "mb2": mb2_addr,
        "created_email_ids": [],
        "created_rule_ids": [],
    }

    yield data

    # Cleanup all test artifacts
    user_ids = [u["id"] for u in users]
    case_ids = [case1_id, case2_id]
    _db.users.delete_many({"id": {"$in": user_ids}})
    _db.cases.delete_many({"id": {"$in": case_ids}})
    _db.case_mailboxes.delete_many({"case_id": {"$in": case_ids}})
    _db.case_emails.delete_many({"$or": [{"case_id": {"$in": case_ids}}, {"id": {"$in": data["created_email_ids"]}}]})
    _db.case_email_attachments.delete_many({"$or": [{"case_id": {"$in": case_ids}}, {"email_id": {"$in": data["created_email_ids"]}}]})
    _db.case_email_codes.delete_many({"$or": [{"case_id": {"$in": case_ids}}, {"email_id": {"$in": data["created_email_ids"]}}]})
    _db.case_email_audit.delete_many({"$or": [{"case_id": {"$in": case_ids}}, {"email_id": {"$in": data["created_email_ids"]}}]})
    _db.documents.delete_many({"case_id": {"$in": case_ids}})
    _db.case_timeline_events.delete_many({"case_id": {"$in": case_ids}})
    _db.employee_tasks.delete_many({"case_id": {"$in": case_ids}})
    _db.notifications.delete_many({"user_id": {"$in": user_ids}})
    _db.case_access_requests.delete_many({"case_id": {"$in": case_ids}})
    _db.case_access_grants.delete_many({"case_id": {"$in": case_ids}})
    if data["created_rule_ids"]:
        _db.email_recognition_rules.delete_many({"id": {"$in": data["created_rule_ids"]}})


# ─────────────────────────────────────────────────────────────────────────────
# TEST 1: Mailbox Address Creation Permissions (Section 7.6)
# ─────────────────────────────────────────────────────────────────────────────

def test_mailbox_address_creation_permissions(fx):
    case1 = fx["ids"]["case1"]
    payload = {"applicant_id": "partner", "first_name": "Partner", "last_name": f"Test{fx['uid']}"}

    # Client -> 403
    assert requests.post(f"{API}/case-workspace/{case1}/mailbox", json=payload, headers=_hdr(fx["tokens"]["client1"])).status_code == 403
    # Coordinator -> 403 (Section 7.6: Coordinator cannot create mailbox addresses)
    assert requests.post(f"{API}/case-workspace/{case1}/mailbox", json=payload, headers=_hdr(fx["tokens"]["coord1"])).status_code == 403
    # Unassigned CM -> 403
    assert requests.post(f"{API}/case-workspace/{case1}/mailbox", json=payload, headers=_hdr(fx["tokens"]["cm2"])).status_code == 403
    # Assigned CM -> 403 (Only Admin & Case Head may create Client Case Mailboxes under Google Workspace)
    assert requests.post(f"{API}/case-workspace/{case1}/mailbox", json=payload, headers=_hdr(fx["tokens"]["cm1"])).status_code == 403
    # Case Head -> 200
    res_head = requests.post(f"{API}/case-workspace/{case1}/mailbox", json=payload, headers=_hdr(fx["tokens"]["head"]))
    assert res_head.status_code == 200, res_head.text
    # Client cannot list internal mailbox addresses -> 403
    assert requests.get(f"{API}/case-workspace/{case1}/mailbox", headers=_hdr(fx["tokens"]["client1"])).status_code == 403


# ─────────────────────────────────────────────────────────────────────────────
# TEST 2: Case Emails Tab (Inbox, Sent, Drafts, Search, Labels & Access Control)
# ─────────────────────────────────────────────────────────────────────────────

def test_case_emails_folders_search_labels_and_read_permissions(fx):
    case1 = fx["ids"]["case1"]

    # Ingest an expiry email and a receipt email into Case 1
    b64_exp = _build_mime_b64(
        fx["mb1"],
        "SkillSelect EOI Expiring Soon - Expiry Notice",
        "Your EOI will expire in 14 days. Please review immediately.",
    )
    r_exp = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_exp, "test_bypass": True})
    assert r_exp.status_code == 200, r_exp.text
    exp_id = r_exp.json()["result"]["id"]
    fx["created_email_ids"].append(exp_id)
    assert r_exp.json()["result"]["category"] == "expiry"

    b64_rcpt = _build_mime_b64(
        fx["mb1"],
        "Department of Home Affairs - Receipt for Payment",
        "Official receipt for payment confirmation AUD 4765.",
    )
    r_rcpt = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_rcpt, "test_bypass": True})
    assert r_rcpt.status_code == 200, r_rcpt.text
    rcpt_id = r_rcpt.json()["result"]["id"]
    fx["created_email_ids"].append(rcpt_id)
    assert r_rcpt.json()["result"]["category"] == "receipt"

    # Save a Draft (body encrypted at rest)
    r_draft = requests.post(
        f"{API}/case-workspace/{case1}/emails/drafts",
        json={"to": ["skilled@liveinmelbourne.vic.gov.au"], "subject": "Draft ROI Inquiry", "body": "Confidential draft body"},
        headers=_hdr(fx["tokens"]["cm1"]),
    )
    assert r_draft.status_code == 200, r_draft.text
    draft_id = r_draft.json()["draft"]["id"]
    fx["created_email_ids"].append(draft_id)

    # Verify draft body is encrypted in MongoDB (no cleartext!)
    raw_draft_db = _db.case_emails.find_one({"id": draft_id})
    assert "Confidential draft body" not in str(raw_draft_db.get("body_encrypted", ""))

    # Verify folder separation & folder_counts
    inbox_res = requests.get(f"{API}/case-workspace/{case1}/emails?folder=inbox", headers=_hdr(fx["tokens"]["cm1"]))
    assert inbox_res.status_code == 200
    assert inbox_res.json()["folder_counts"]["inbox"] >= 2
    assert inbox_res.json()["folder_counts"]["drafts"] >= 1
    assert all(e["status"] != "draft" for e in inbox_res.json()["emails"])

    drafts_res = requests.get(f"{API}/case-workspace/{case1}/emails?folder=drafts", headers=_hdr(fx["tokens"]["cm1"]))
    assert drafts_res.status_code == 200
    assert any(e["id"] == draft_id for e in drafts_res.json()["emails"])

    # Search & category label filter
    search_res = requests.get(
        f"{API}/case-workspace/{case1}/emails?folder=inbox&category=expiry&search=Expiring",
        headers=_hdr(fx["tokens"]["cm1"]),
    )
    assert search_res.status_code == 200
    assert len(search_res.json()["emails"]) == 1
    assert search_res.json()["emails"][0]["id"] == exp_id

    # Read permissions matrix
    assert requests.get(f"{API}/case-workspace/{case1}/emails", headers=_hdr(fx["tokens"]["admin"])).status_code == 200
    assert requests.get(f"{API}/case-workspace/{case1}/emails", headers=_hdr(fx["tokens"]["head"])).status_code == 200
    assert requests.get(f"{API}/case-workspace/{case1}/emails", headers=_hdr(fx["tokens"]["coord1"])).status_code == 200
    # Unassigned CM2, Unassigned Coord2, Client1, Temp Reviewer (no grant) -> ALL 403
    assert requests.get(f"{API}/case-workspace/{case1}/emails", headers=_hdr(fx["tokens"]["cm2"])).status_code == 403
    assert requests.get(f"{API}/case-workspace/{case1}/emails", headers=_hdr(fx["tokens"]["coord2"])).status_code == 403
    assert requests.get(f"{API}/case-workspace/{case1}/emails", headers=_hdr(fx["tokens"]["client1"])).status_code == 403
    assert requests.get(f"{API}/case-workspace/{case1}/emails", headers=_hdr(fx["tokens"]["reviewer"])).status_code == 403

    # Case Head trying to read Case 2 (outside her permitted_case_ids area) -> 403
    assert requests.get(f"{API}/case-workspace/{fx['ids']['case2']}/emails", headers=_hdr(fx["tokens"]["head"])).status_code == 403

    # Delete draft works for authorized CM
    assert requests.delete(f"{API}/case-workspace/{case1}/emails/drafts/{draft_id}", headers=_hdr(fx["tokens"]["cm1"])).status_code == 200


# ─────────────────────────────────────────────────────────────────────────────
# TEST 3: Save Attachment to Case Documents & Share to Client Portal
# ─────────────────────────────────────────────────────────────────────────────

def test_save_attachment_and_share_to_client_permissions(fx):
    case1 = fx["ids"]["case1"]

    # 1. Ingest Invitation email with a CLEAN PDF attachment
    b64_inv = _build_mime_b64(
        fx["mb1"],
        "SkillSelect - Invitation to Apply for Subclass 190",
        "Congratulations! You are invited to lodge a subclass 190 visa within 60 days.",
        attachment=("Invitation_190.pdf", b"%PDF-1.4 Clean Invitation Content", "application", "pdf"),
    )
    r_inv = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_inv, "test_bypass": True})
    assert r_inv.status_code == 200
    inv_id = r_inv.json()["result"]["id"]
    fx["created_email_ids"].append(inv_id)

    att_doc = _db.case_email_attachments.find_one({"email_id": inv_id})
    assert att_doc is not None and att_doc["scan_result"] == "clean"

    # Unassigned CM & Client cannot save attachment -> 403
    assert requests.post(
        f"{API}/case-workspace/{case1}/emails/{inv_id}/attachments/{att_doc['id']}/save-to-documents",
        headers=_hdr(fx["tokens"]["cm2"]),
    ).status_code == 403
    assert requests.post(
        f"{API}/case-workspace/{case1}/emails/{inv_id}/attachments/{att_doc['id']}/save-to-documents",
        headers=_hdr(fx["tokens"]["client1"]),
    ).status_code == 403

    # Assigned Coordinator CAN save clean attachment to Case Documents -> 200
    r_save = requests.post(
        f"{API}/case-workspace/{case1}/emails/{inv_id}/attachments/{att_doc['id']}/save-to-documents",
        json={"document_type": "invitation_letter"},
        headers=_hdr(fx["tokens"]["coord1"]),
    )
    assert r_save.status_code == 200, r_save.text
    saved_doc_id = r_save.json()["document"]["id"]
    assert _db.documents.find_one({"id": saved_doc_id}) is not None
    assert _db.case_email_attachments.find_one({"id": att_doc["id"]})["saved_as_document_id"] == saved_doc_id
    assert _db.case_email_audit.find_one({"email_id": inv_id, "action": "attachment.saved_to_documents"}) is not None

    # 2. Ingest email with INFECTED EICAR attachment -> save-to-documents MUST block with 400
    b64_bad = _build_mime_b64(
        fx["mb1"],
        "Infected Attachment Test",
        "See attached file.",
        attachment=("malware.pdf", EICAR_SIG, "application", "pdf"),
    )
    r_bad = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_bad, "test_bypass": True})
    bad_id = r_bad.json()["result"]["id"]
    fx["created_email_ids"].append(bad_id)
    bad_att = _db.case_email_attachments.find_one({"email_id": bad_id})
    assert bad_att["scan_result"] == "infected"
    assert requests.post(
        f"{API}/case-workspace/{case1}/emails/{bad_id}/attachments/{bad_att['id']}/save-to-documents",
        headers=_hdr(fx["tokens"]["admin"]),
    ).status_code == 400

    # 3. Share single official letter to Client Portal
    # Coordinator, Unassigned CM, Client -> ALL 403
    assert requests.post(
        f"{API}/case-workspace/{case1}/emails/{inv_id}/share-to-client",
        headers=_hdr(fx["tokens"]["coord1"]),
    ).status_code == 403
    assert requests.post(
        f"{API}/case-workspace/{case1}/emails/{inv_id}/share-to-client",
        headers=_hdr(fx["tokens"]["cm2"]),
    ).status_code == 403
    assert requests.post(
        f"{API}/case-workspace/{case1}/emails/{inv_id}/share-to-client",
        headers=_hdr(fx["tokens"]["client1"]),
    ).status_code == 403

    # Assigned CM1 shares Invitation letter -> 200
    r_share = requests.post(
        f"{API}/case-workspace/{case1}/emails/{inv_id}/share-to-client",
        json={"share_note": "Congratulations on your 190 invitation!"},
        headers=_hdr(fx["tokens"]["cm1"]),
    )
    assert r_share.status_code == 200, r_share.text
    assert r_share.json()["shared_to_client"] is True
    assert _db.case_email_audit.find_one({"email_id": inv_id, "action": "share_client"}) is not None

    # Client1 sees ONLY the shared letter on /shared-letters (NOT unshared emails), and Client2 gets 403
    r_client_letters = requests.get(f"{API}/case-workspace/{case1}/shared-letters", headers=_hdr(fx["tokens"]["client1"]))
    assert r_client_letters.status_code == 200, r_client_letters.text
    shared_ids = [x["id"] for x in r_client_letters.json()["shared_letters"]]
    assert inv_id in shared_ids
    assert bad_id not in shared_ids  # unshared email never leaked to client
    assert requests.get(f"{API}/case-workspace/{case1}/shared-letters", headers=_hdr(fx["tokens"]["client2"])).status_code == 403


# ─────────────────────────────────────────────────────────────────────────────
# TEST 4: Codes Panel — Encrypted Storage, Body Redaction, Vault Tier A vs B, Audit
# ─────────────────────────────────────────────────────────────────────────────

def test_codes_panel_vault_tier_rules_and_audit(fx):
    case1 = fx["ids"]["case1"]

    # 1. Ingest Tier A (ImmiAccount) OTP email
    tier_a_secret = "741852"
    b64_tier_a = _build_mime_b64(
        fx["mb1"],
        "ImmiAccount Security Verification Code",
        f"Your ImmiAccount one-time verification code is {tier_a_secret}. Expires in 15 minutes.",
        from_addr="noreply@homeaffairs.gov.au",
    )
    ra = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_tier_a, "test_bypass": True})
    assert ra.status_code == 200, ra.text
    tier_a_email_id = ra.json()["result"]["id"]
    tier_a_code_id = ra.json()["result"]["code_id"]
    fx["created_email_ids"].append(tier_a_email_id)
    assert ra.json()["result"]["vault_tier"] == "A"

    # Verify stored encrypted in case_email_codes (NEVER cleartext in MongoDB!)
    db_code_a = _db.case_email_codes.find_one({"id": tier_a_code_id})
    assert db_code_a is not None
    assert tier_a_secret not in str(db_code_a.get("code_encrypted", ""))
    assert db_code_a["code_preview"] == "••••52"

    # Verify Login Code emails CANNOT be shared to client portal -> 400
    assert requests.post(
        f"{API}/case-workspace/{case1}/emails/{tier_a_email_id}/share-to-client",
        headers=_hdr(fx["tokens"]["admin"]),
    ).status_code == 400

    # CRITICAL SECURITY: Opening email detail MUST redact raw OTP from body_decrypted!
    r_detail = requests.get(f"{API}/case-workspace/{case1}/emails/{tier_a_email_id}", headers=_hdr(fx["tokens"]["coord1"]))
    assert r_detail.status_code == 200
    assert tier_a_secret not in (r_detail.json().get("body_decrypted") or "")
    assert "CODE HIDDEN" in (r_detail.json().get("body_decrypted") or "")

    # Verify GET /codes returns masked preview ONLY (never cleartext) and flags Tier A approval needed for Coordinator
    r_codes_coord = requests.get(f"{API}/case-workspace/{case1}/codes", headers=_hdr(fx["tokens"]["coord1"]))
    assert r_codes_coord.status_code == 200
    code_a_meta = next(c for c in r_codes_coord.json()["codes"] if c["id"] == tier_a_code_id)
    assert tier_a_secret not in str(code_a_meta)
    assert code_a_meta["vault_tier"] == "A"
    assert code_a_meta["requires_tier_a_approval"] is True

    # Client cannot list or reveal codes -> 403
    assert requests.get(f"{API}/case-workspace/{case1}/codes", headers=_hdr(fx["tokens"]["client1"])).status_code == 403
    assert requests.post(
        f"{API}/case-workspace/{case1}/codes/{tier_a_code_id}/reveal",
        json={"reason": "Client attempt"},
        headers=_hdr(fx["tokens"]["client1"]),
    ).status_code == 403

    # Unassigned CM2 & Unassigned Coord2 -> 403
    assert requests.post(
        f"{API}/case-workspace/{case1}/codes/{tier_a_code_id}/reveal",
        json={"reason": "Unassigned attempt"},
        headers=_hdr(fx["tokens"]["cm2"]),
    ).status_code == 403
    assert requests.post(
        f"{API}/case-workspace/{case1}/codes/{tier_a_code_id}/reveal",
        json={"reason": "Unassigned coord"},
        headers=_hdr(fx["tokens"]["coord2"]),
    ).status_code == 403

    # Assigned Coordinator WITHOUT Tier A approval -> 403 (tier_a_approval_required)
    r_coord_blocked = requests.post(
        f"{API}/case-workspace/{case1}/codes/{tier_a_code_id}/reveal",
        json={"reason": "Need ImmiAccount login"},
        headers=_hdr(fx["tokens"]["coord1"]),
    )
    assert r_coord_blocked.status_code == 403
    assert r_coord_blocked.json()["detail"]["error"] == "tier_a_approval_required"

    # Assigned CM1, Case Head, and Admin CAN reveal Tier A directly with reason -> 200
    for role_key in ("cm1", "head", "admin"):
        r_ok = requests.post(
            f"{API}/case-workspace/{case1}/codes/{tier_a_code_id}/reveal",
            json={"reason": f"Legitimate Tier A login by {role_key}"},
            headers=_hdr(fx["tokens"][role_key]),
        )
        assert r_ok.status_code == 200, f"{role_key} failed: {r_ok.text}"
        assert r_ok.json()["code"] == tier_a_secret

    # Grant Coordinator an approved Tier A access request -> NOW Coordinator CAN reveal Tier A -> 200!
    _db.case_access_requests.insert_one({
        "id": str(uuid.uuid4()),
        "case_id": case1,
        "requester_id": fx["ids"]["coord1"],
        "action": "case.mail.reveal_code_tier_a",
        "status": "approved",
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=2),
        "created_at": datetime.now(timezone.utc),
    })
    r_coord_approved = requests.post(
        f"{API}/case-workspace/{case1}/codes/{tier_a_code_id}/reveal",
        json={"reason": "Approved Tier A ImmiAccount verification"},
        headers=_hdr(fx["tokens"]["coord1"]),
    )
    assert r_coord_approved.status_code == 200, r_coord_approved.text
    assert r_coord_approved.json()["code"] == tier_a_secret

    # Verify audit trail in case_email_codes.views and case_email_audit (ZERO cleartext code in audit!)
    updated_code_a = _db.case_email_codes.find_one({"id": tier_a_code_id})
    assert len(updated_code_a["views"]) == 4  # cm1, head, admin, approved coord1
    audit_entries = list(_db.case_email_audit.find({"email_id": tier_a_email_id, "action": "reveal_code"}))
    assert len(audit_entries) == 4
    for entry in audit_entries:
        assert tier_a_secret not in str(entry), "Cleartext OTP leaked into case_email_audit!"

    # 2. Ingest Tier B (VETASSESS working portal) OTP email -> Assigned Coordinator reveals DIRECTLY without approval!
    tier_b_secret = "369258"
    b64_tier_b = _build_mime_b64(
        fx["mb1"],
        "VETASSESS Portal Verification Code",
        f"Your VETASSESS security code is {tier_b_secret}. Valid for 15 minutes.",
        from_addr="noreply@vetassess.com.au",
    )
    rb = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_tier_b, "test_bypass": True})
    assert rb.status_code == 200, rb.text
    tier_b_email_id = rb.json()["result"]["id"]
    tier_b_code_id = rb.json()["result"]["code_id"]
    fx["created_email_ids"].append(tier_b_email_id)
    assert rb.json()["result"]["vault_tier"] == "B"

    # Remove Tier A approval to be 100% certain Tier B works directly without any approval
    _db.case_access_requests.delete_many({"case_id": case1, "requester_id": fx["ids"]["coord1"]})

    r_coord_tier_b = requests.post(
        f"{API}/case-workspace/{case1}/emails/{tier_b_email_id}/code/reveal",
        json={"reason": "Routine VETASSESS portal document check"},
        headers=_hdr(fx["tokens"]["coord1"]),
    )
    assert r_coord_tier_b.status_code == 200, r_coord_tier_b.text
    assert r_coord_tier_b.json()["code"] == tier_b_secret
    assert r_coord_tier_b.json()["vault_tier"] == "B"


# ─────────────────────────────────────────────────────────────────────────────
# TEST 5: Team Mailbox (Admin All Cases vs Case Head Scoped Area, Assign, Done)
# ─────────────────────────────────────────────────────────────────────────────

def test_team_mailbox_permissions_scoping_assign_and_status(fx):
    # Ingest one email into Case 2 (Area B — outside Case Head's permitted_case_ids)
    b64_c2 = _build_mime_b64(
        fx["mb2"],
        "IRCC Express Entry Invitation to Apply",
        "You have received an Express Entry invitation to apply.",
        from_addr="noreply@cic.gc.ca",
    )
    rc2 = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_c2, "test_bypass": True})
    assert rc2.status_code == 200
    c2_email_id = rc2.json()["result"]["id"]
    fx["created_email_ids"].append(c2_email_id)

    # Case Manager, Coordinator, Client -> ALL 403 on Team Mailbox
    for forbidden_role in ("cm1", "coord1", "client1"):
        assert requests.get(f"{API}/team-mailbox", headers=_hdr(fx["tokens"][forbidden_role])).status_code == 403

    # Admin sees BOTH Case 1 and Case 2 emails + unread_count + status_counts
    r_admin = requests.get(f"{API}/team-mailbox", headers=_hdr(fx["tokens"]["admin"]))
    assert r_admin.status_code == 200, r_admin.text
    admin_case_ids = {e["case_id"] for e in r_admin.json()["emails"]}
    assert fx["ids"]["case1"] in admin_case_ids
    assert fx["ids"]["case2"] in admin_case_ids
    assert "unread_count" in r_admin.json()
    assert "status_counts" in r_admin.json()

    # Case Head sees ONLY permitted Case 1 emails — NEVER Case 2 emails!
    r_head = requests.get(f"{API}/team-mailbox", headers=_hdr(fx["tokens"]["head"]))
    assert r_head.status_code == 200, r_head.text
    head_case_ids = {e["case_id"] for e in r_head.json()["emails"]}
    assert fx["ids"]["case1"] in head_case_ids
    assert fx["ids"]["case2"] not in head_case_ids

    # Case Head attempting to assign or change status on Case 2 email -> 403!
    assert requests.post(
        f"{API}/team-mailbox/{c2_email_id}/assign",
        json={"assigned_to": fx["ids"]["cm1"]},
        headers=_hdr(fx["tokens"]["head"]),
    ).status_code == 403
    assert requests.post(
        f"{API}/team-mailbox/{c2_email_id}/status",
        json={"status": "done"},
        headers=_hdr(fx["tokens"]["head"]),
    ).status_code == 403

    # Case Head assigns a Case 1 email to CM1 & marks it done -> 200 + audit logged
    c1_email_id = r_head.json()["emails"][0]["id"]
    r_assign = requests.post(
        f"{API}/team-mailbox/{c1_email_id}/assign",
        json={"assigned_to": fx["ids"]["cm1"], "notes": "Please action today"},
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_assign.status_code == 200, r_assign.text
    assert r_assign.json()["assigned_to"] == fx["ids"]["cm1"]
    assert _db.case_email_audit.find_one({"email_id": c1_email_id, "action": "assign"}) is not None

    r_done = requests.post(
        f"{API}/team-mailbox/{c1_email_id}/status",
        json={"status": "done"},
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_done.status_code == 200, r_done.text
    assert r_done.json()["status"] == "done"
    assert _db.case_email_audit.find_one({"email_id": c1_email_id, "action": "status_change"}) is not None


# ─────────────────────────────────────────────────────────────────────────────
# TEST 6: Triage Queue Manual Filing & Permissions
# ─────────────────────────────────────────────────────────────────────────────

def test_triage_queue_manual_match_permissions_and_audit(fx):
    # Ingest unmatched email -> routes to triage queue
    b64_unmatched = _build_mime_b64(
        "unmatched.inbox@cases.leamss.com",
        "Request for Information (s56) - Unmatched Case",
        "Please submit police clearance certificate within 28 days.",
        from_addr="noreply@homeaffairs.gov.au",
    )
    rt = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_unmatched, "test_bypass": True})
    assert rt.status_code == 200
    triage_id = rt.json()["result"]["id"]
    fx["created_email_ids"].append(triage_id)
    assert rt.json()["result"]["status"] == "triage"

    # CM, Coordinator, Client -> 403 on triage list & manual match
    for forbidden in ("cm1", "coord1", "client1"):
        assert requests.get(f"{API}/team-mailbox/triage", headers=_hdr(fx["tokens"][forbidden])).status_code == 403
        assert requests.post(
            f"{API}/team-mailbox/triage/{triage_id}/match",
            json={"case_id": fx["ids"]["case1"]},
            headers=_hdr(fx["tokens"][forbidden]),
        ).status_code == 403

    # Case Head CANNOT file triage email into Case 2 (outside her permitted area) -> 403
    assert requests.post(
        f"{API}/team-mailbox/triage/{triage_id}/match",
        json={"case_id": fx["ids"]["case2"]},
        headers=_hdr(fx["tokens"]["head"]),
    ).status_code == 403

    # Case Head CAN file triage email into Case 1 -> 200 + audit logged
    r_match = requests.post(
        f"{API}/team-mailbox/triage/{triage_id}/match",
        json={"case_id": fx["ids"]["case1"], "notes": "Matched manually by client name"},
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_match.status_code == 200, r_match.text
    assert r_match.json()["matched_by"] == "manual_triage"
    assert r_match.json()["case_id"] == fx["ids"]["case1"]
    assert _db.case_email_audit.find_one({"email_id": triage_id, "action": "triage.manual_match"}) is not None


# ─────────────────────────────────────────────────────────────────────────────
# TEST 7: Admin-Configurable Per-Country Recognition Rules + Downstream Automation
# ─────────────────────────────────────────────────────────────────────────────

def test_admin_recognition_rules_and_downstream_automation(fx):
    # Non-Admin roles CANNOT create recognition rules -> 403
    rule_payload = {
        "country": "AU",
        "name": f"Test Custom AU Rule {fx['uid']}",
        "category": "rfi",
        "sender_patterns": ["custom-authority.gov.au"],
        "subject_patterns": ["custom urgent document check"],
        "priority": 5,
        "is_active": True,
    }
    for non_admin in ("head", "cm1", "coord1", "client1"):
        assert requests.post(
            f"{API}/case-mailbox/recognition-rules",
            json=rule_payload,
            headers=_hdr(fx["tokens"][non_admin]),
        ).status_code == 403

    # Admin creates rule -> 200
    r_create = requests.post(
        f"{API}/case-mailbox/recognition-rules",
        json=rule_payload,
        headers=_hdr(fx["tokens"]["admin"]),
    )
    assert r_create.status_code == 200, r_create.text
    rule_id = r_create.json()["rule"]["id"]
    fx["created_rule_ids"].append(rule_id)

    # Case Head can READ rules, CM & Client CANNOT
    assert requests.get(f"{API}/case-mailbox/recognition-rules?country=AU", headers=_hdr(fx["tokens"]["head"])).status_code == 200
    assert requests.get(f"{API}/case-mailbox/recognition-rules?country=AU", headers=_hdr(fx["tokens"]["cm1"])).status_code == 403
    assert requests.get(f"{API}/case-mailbox/recognition-rules?country=AU", headers=_hdr(fx["tokens"]["client1"])).status_code == 403

    # Ingest email matching the Admin-configured custom rule
    b64_custom = _build_mime_b64(
        fx["mb1"],
        "Custom Urgent Document Check Needed",
        "Please upload updated skills reference letters.",
        from_addr="officer@custom-authority.gov.au",
    )
    r_in = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": b64_custom, "test_bypass": True})
    assert r_in.status_code == 200, r_in.text
    res_data = r_in.json()["result"]
    fx["created_email_ids"].append(res_data["id"])
    assert res_data["category"] == "rfi"

    # Verify downstream automation created Timeline Entry, Task, and My Today Alert
    auto = res_data["automation"]
    assert auto["timeline_event_id"] is not None
    assert auto["task_id"] is not None
    assert auto["notification_id"] is not None

    # Verify timeline API exposes event to Staff, but hides internal mailbox event from Client
    r_tl_cm = requests.get(f"{API}/timeline/case/{fx['ids']['case1']}", headers=_hdr(fx["tokens"]["cm1"]))
    assert r_tl_cm.status_code == 200
    assert any(e.get("email_id") == res_data["id"] for e in r_tl_cm.json()["events"])

    r_tl_client = requests.get(f"{API}/timeline/case/{fx['ids']['case1']}", headers=_hdr(fx["tokens"]["client1"]))
    assert r_tl_client.status_code == 200
    assert not any(e.get("email_id") == res_data["id"] for e in r_tl_client.json()["events"])

    # Verify My Today endpoint returns alerts & tasks for CM1, and blocks Client with 403
    r_mt = requests.get(f"{API}/case-mailbox/my-today", headers=_hdr(fx["tokens"]["cm1"]))
    assert r_mt.status_code == 200
    assert any(a.get("email_id") == res_data["id"] for a in r_mt.json()["alerts"])
    assert any(t.get("email_id") == res_data["id"] for t in r_mt.json()["tasks"])
    assert requests.get(f"{API}/case-mailbox/my-today", headers=_hdr(fx["tokens"]["client1"])).status_code == 403

    # Admin updates and deletes rule -> 200
    r_upd = requests.put(
        f"{API}/case-mailbox/recognition-rules/{rule_id}",
        json={"priority": 8},
        headers=_hdr(fx["tokens"]["admin"]),
    )
    assert r_upd.status_code == 200 and r_upd.json()["rule"]["priority"] == 8
    assert requests.delete(f"{API}/case-mailbox/recognition-rules/{rule_id}", headers=_hdr(fx["tokens"]["admin"])).status_code == 200


# ─────────────────────────────────────────────────────────────────────────────
# TEST 8: Zero-PII AI Classification (Strips Names, IDs, Emails & ALL Numbers)
# ─────────────────────────────────────────────────────────────────────────────

def test_zero_pii_ai_classification_strips_all_pii():
    captured_prompts: List[str] = []

    def spy_ai_classifier(sanitized_text: str) -> str:
        captured_prompts.append(sanitized_text)
        return "rfi"

    # Verify direct sanitizer first
    raw_sample = (
        "Dear Anita Sharma, Applicant: Rajesh Patel, email anita.sharma@gmail.com. "
        "Your EOI E019876543 and passport N8765432 on 2026-11-28 require follow-up. "
        "Call +61 412 345 678 or enter code 849201."
    )
    cleaned = strip_pii_for_ai(raw_sample, known_names=["Anita Sharma", "Rajesh Patel"])
    assert "Anita" not in cleaned and "Sharma" not in cleaned
    assert "Rajesh" not in cleaned and "Patel" not in cleaned
    assert "anita.sharma@gmail.com" not in cleaned
    assert "E019876543" not in cleaned
    assert "N8765432" not in cleaned
    assert not re.search(r"\d", cleaned), f"Digits leaked into AI text: {cleaned}"

    # Verify end-to-end classifier calls spy AI ONLY with zero-PII text when no rule matches
    cat, fields, _, _ = asyncio.run(
        CaseMailboxRecognitionService.classify_email_with_rules(
            sender="unknown@neutral-office.org",
            subject="General update for Anita Sharma regarding E019876543",
            body_text="Dear Anita Sharma, please provide clarification about employment history from 2022 to 2026. Contact +61 412 345 678.",
            country="AU",
            known_names=["Anita Sharma"],
            ai_classifier=spy_ai_classifier,
        )
    )
    assert cat == "rfi"
    assert fields["classified_by"] == "zero_pii_ai"
    assert len(captured_prompts) == 1
    sent_to_ai = captured_prompts[0]
    assert "Anita" not in sent_to_ai and "Sharma" not in sent_to_ai
    assert "E019876543" not in sent_to_ai
    assert not re.search(r"\d", sent_to_ai), f"Numbers leaked into AI classifier payload: {sent_to_ai}"


# ─────────────────────────────────────────────────────────────────────────────
# TEST 9: Optional Staff Alert Email — Exact Safe Format, Zero Content Leakage
# ─────────────────────────────────────────────────────────────────────────────

def test_optional_staff_alert_never_includes_content(fx):
    case_doc = _db.cases.find_one({"id": fx["ids"]["case1"]}, {"_id": 0})
    case_num = fx["ids"]["case1_num"]

    secret_subject = "TOP SECRET SkillSelect EOI E099887766 Invitation"
    secret_body = "Confidential client body with OTP 994411 and passport Z9988776."

    mock_send = AsyncMock(return_value={"status": "preview_only"})
    with patch("services.case_mailbox_recognition.send_staff_notification_email", mock_send):
        summary = asyncio.run(
            CaseMailboxRecognitionService.execute_post_recognition_actions(
                email_doc={
                    "id": f"alert-test-{fx['uid']}",
                    "case_id": fx["ids"]["case1"],
                    "category": "invitation",
                    "subject": secret_subject,
                    "from": "noreply@homeaffairs.gov.au",
                },
                case_doc=case_doc,
                matched_rule=None,
            )
        )

    assert mock_send.await_count == 1
    kwargs = mock_send.call_args.kwargs
    expected_msg = f"New email in case {case_num} – open the portal"
    assert kwargs["to"] == f"cm1.{fx['uid']}@leamss.com"
    assert kwargs["subject"] == expected_msg
    assert kwargs["text_body"] == expected_msg

    # Verify ZERO email content, subject, EOI number, or code appears anywhere in the staff alert
    combined_alert = f"{kwargs['subject']} {kwargs['text_body']} {kwargs['html_body']}"
    assert "E099887766" not in combined_alert
    assert "994411" not in combined_alert
    assert "Z9988776" not in combined_alert
    assert "TOP SECRET" not in combined_alert
    assert secret_body not in combined_alert
    assert summary["staff_email_alert"]["subject"] == expected_msg
