"""Comprehensive Test Suite for Prompt 4D: Outbound Case Mailbox Sending.

Verifies every requirement from Developer Brief Module M Section 7.2–7.6 & Prompt 4D:
1. Threading at a Gmail test recipient (Message-ID, In-Reply-To, References, Reply, Reply-All, round-trip).
2. Threading at an Outlook test recipient (Message-ID, In-Reply-To, References, Thread-Topic, round-trip).
3. New Email, Forward, From = case address, Case Signature, and attaching files from Case Documents
   (including cross-case document IDOR block).
4. DKIM signing (`DKIM-Signature` with `a=rsa-sha256` and `d=cases.leamss.com`).
5. Permissions: Admin, Case Head, Assigned CM allowed; Client/Unassigned blocked;
   Coordinator BLOCKED without Case Head approval on that specific case, ALLOWED once granted on
   that case (and still blocked on other cases), BLOCKED again once revoked.
6. Per-user daily send limit configurable by Admin (429 Too Many Requests when exceeded).
7. SES Bounce & Complaint webhooks mark mailbox/email, suspend on complaint, and alert case owner.
8. Every send logged in `case_email_audit` with zero cleartext body leakage.
"""
from __future__ import annotations

import base64
from email.message import EmailMessage
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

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

API = os.environ.get("REACT_APP_BACKEND_URL") or "http://localhost:8001"
if not API.endswith("/api"):
    API = API.rstrip("/") + "/api"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")
_db = MongoClient(MONGO_URL)[DB_NAME]


def _hdr(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _inbound_mime_b64(
    from_addr: str,
    to_addr: str,
    subject: str,
    body: str,
    message_id: str,
    cc_addr: str | None = None,
    in_reply_to: str | None = None,
    references: str | None = None,
) -> str:
    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to_addr
    if cc_addr:
        msg["Cc"] = cc_addr
    msg["Subject"] = subject
    msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    return base64.b64encode(msg.as_bytes()).decode("ascii")


@pytest.fixture(scope="module")
def fx():
    uid = uuid.uuid4().hex[:6]

    admin_id = f"p4d_admin_{uid}"
    head_id = f"p4d_head_{uid}"
    cm1_id = f"p4d_cm1_{uid}"
    cm2_id = f"p4d_cm2_{uid}"
    coord1_id = f"p4d_coord1_{uid}"
    client1_id = f"p4d_client1_{uid}"

    case1_id = f"p4d-case1-{uid}"
    case2_id = f"p4d-case2-{uid}"
    case1_num = f"LEAMSS-2026-4D1-{uid}"
    case2_num = f"LEAMSS-2026-4D2-{uid}"

    users = [
        {"id": admin_id, "email": f"admin4d.{uid}@leamss.com", "full_name": "Rohit Director", "role": "admin", "rbac_role": "admin", "status": "active"},
        {"id": head_id, "email": f"head4d.{uid}@leamss.com", "full_name": "Khushii Head", "role": "case_head", "rbac_role": "case_head", "permitted_case_ids": [case1_id], "status": "active"},
        {"id": cm1_id, "email": f"cm14d.{uid}@leamss.com", "full_name": "Priya Manager", "role": "case_manager", "rbac_role": "case_manager", "status": "active"},
        {"id": cm2_id, "email": f"cm24d.{uid}@leamss.com", "full_name": "Arjun Manager", "role": "case_manager", "rbac_role": "case_manager", "status": "active"},
        {"id": coord1_id, "email": f"coord4d.{uid}@leamss.com", "full_name": "Yogini Coordinator", "role": "coordinator", "rbac_role": "coordinator", "status": "active"},
        {"id": client1_id, "email": f"client4d.{uid}@gmail.com", "full_name": "Anita Sharma", "role": "client", "rbac_role": "client", "status": "active"},
    ]
    _db.users.insert_many(users)

    tokens = {
        "admin": create_access_token({"sub": admin_id, "role": "admin", "rbac_role": "admin", "permissions": ["*"]}),
        "head": create_access_token({"sub": head_id, "role": "case_head", "rbac_role": "case_head"}),
        "cm1": create_access_token({"sub": cm1_id, "role": "case_manager", "rbac_role": "case_manager"}),
        "cm2": create_access_token({"sub": cm2_id, "role": "case_manager", "rbac_role": "case_manager"}),
        "coord1": create_access_token({"sub": coord1_id, "role": "coordinator", "rbac_role": "coordinator"}),
        "client1": create_access_token({"sub": client1_id, "role": "client", "rbac_role": "client"}),
    }

    now = datetime.now(timezone.utc)
    # Note: coord1 is assigned to BOTH case1 and case2 to prove per-case send permission isolation
    _db.cases.insert_many([
        {
            "id": case1_id,
            "case_id": case1_num,
            "client_id": client1_id,
            "client_name": "Anita Sharma",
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
            "client_id": f"other_client_{uid}",
            "client_name": "Vikram Mehta",
            "case_manager_id": cm2_id,
            "coordinator_id": coord1_id,
            "country": "AU",
            "status": "in_progress",
            "created_at": now,
        },
    ])

    # Case documents for attachment tests
    doc1_id = f"p4d-doc1-{uid}"
    doc2_id = f"p4d-doc2-{uid}"
    _db.documents.insert_many([
        {
            "id": doc1_id,
            "case_id": case1_id,
            "filename": "Skills_Assessment_Reference.pdf",
            "content_type": "application/pdf",
            "document_type": "skills_assessment",
            "status": "approved",
            "uploaded_at": now,
        },
        {
            "id": doc2_id,
            "case_id": case2_id,
            "filename": "Other_Case_Passport.pdf",
            "content_type": "application/pdf",
            "document_type": "passport",
            "status": "approved",
            "uploaded_at": now,
        },
    ])

    # Allocate dedicated mailboxes
    r1 = requests.post(
        f"{API}/case-workspace/{case1_id}/mailbox",
        json={"applicant_id": "PA", "first_name": "Anita", "last_name": f"Out{uid}"},
        headers=_hdr(tokens["admin"]),
    )
    assert r1.status_code == 200, r1.text
    mb1 = r1.json()["mailbox"]["address"]

    r2 = requests.post(
        f"{API}/case-workspace/{case2_id}/mailbox",
        json={"applicant_id": "PA", "first_name": "Vikram", "last_name": f"Out{uid}"},
        headers=_hdr(tokens["admin"]),
    )
    assert r2.status_code == 200, r2.text
    mb2 = r2.json()["mailbox"]["address"]

    data = {
        "uid": uid,
        "ids": {
            "admin": admin_id,
            "head": head_id,
            "cm1": cm1_id,
            "cm2": cm2_id,
            "coord1": coord1_id,
            "client1": client1_id,
            "case1": case1_id,
            "case2": case2_id,
            "case1_num": case1_num,
            "case2_num": case2_num,
            "doc1": doc1_id,
            "doc2": doc2_id,
        },
        "tokens": tokens,
        "mb1": mb1,
        "mb2": mb2,
    }

    yield data

    # Cleanup
    user_ids = [u["id"] for u in users]
    case_ids = [case1_id, case2_id]
    _db.users.delete_many({"id": {"$in": user_ids}})
    _db.cases.delete_many({"id": {"$in": case_ids}})
    _db.documents.delete_many({"id": {"$in": [doc1_id, doc2_id]}})
    _db.case_mailboxes.delete_many({"case_id": {"$in": case_ids}})
    _db.case_emails.delete_many({"case_id": {"$in": case_ids}})
    _db.case_email_attachments.delete_many({"case_id": {"$in": case_ids}})
    _db.case_email_audit.delete_many({"case_id": {"$in": case_ids}})
    _db.case_timeline_events.delete_many({"case_id": {"$in": case_ids}})
    _db.employee_tasks.delete_many({"case_id": {"$in": case_ids}})
    _db.notifications.delete_many({"user_id": {"$in": user_ids}})
    _db.case_mailbox_send_limits.delete_many({"user_id": {"$in": user_ids}})


# ─────────────────────────────────────────────────────────────────────────────
# TEST 1: Threading at a Gmail Test Recipient (Reply, Round-Trip & Reply-All)
# ─────────────────────────────────────────────────────────────────────────────

def test_threading_at_gmail_recipient(fx):
    case1 = fx["ids"]["case1"]
    gmail_msg1_id = f"<CABcGmailRoot-{fx['uid']}@mail.gmail.com>"

    # 1. Inbound email arrives from a Gmail test recipient with a CC participant
    raw_in1 = _inbound_mime_b64(
        from_addr="anita.gmail.test@gmail.com",
        to_addr=fx["mb1"],
        cc_addr="spouse.gmail.test@gmail.com",
        subject="Subclass 190 Document Question",
        body="Hi team, please confirm whether my ACS letter is attached.",
        message_id=gmail_msg1_id,
    )
    r_in1 = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": raw_in1, "test_bypass": True})
    assert r_in1.status_code == 200, r_in1.text
    in1_id = r_in1.json()["result"]["id"]
    root_thread_id = r_in1.json()["result"]["thread_id"]

    # 2. Case Manager sends Reply from the case address
    r_reply = requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json={
            "mode": "reply",
            "parent_email_id": in1_id,
            "body": "Yes, your ACS letter is verified and attached.",
            "document_ids": [fx["ids"]["doc1"]],
        },
        headers=_hdr(fx["tokens"]["cm1"]),
    )
    assert r_reply.status_code == 200, r_reply.text
    rep_data = r_reply.json()
    rep_email = rep_data["email"]
    rep_headers = rep_data["rfc_headers"]

    # Verify From = case address, RFC 5322 threading headers, and DKIM signature
    assert rep_email["from"] == fx["mb1"]
    assert rep_email["to"] == ["anita.gmail.test@gmail.com"]
    assert rep_email["subject"] == "Re: Subclass 190 Document Question"
    assert rep_email["thread_id"] == root_thread_id
    assert rep_email["in_reply_to"] == gmail_msg1_id
    assert rep_email["references"] == gmail_msg1_id
    assert rep_headers["Message-ID"].startswith("<") and rep_headers["Message-ID"].endswith("@cases.leamss.com>")
    assert rep_headers["In-Reply-To"] == gmail_msg1_id
    assert rep_headers["References"] == gmail_msg1_id
    assert "a=rsa-sha256" in rep_headers["DKIM-Signature"]
    assert "d=cases.leamss.com" in rep_headers["DKIM-Signature"]

    # 3. Gmail recipient replies back to our outbound Message-ID
    gmail_msg2_id = f"<CABcGmailReply2-{fx['uid']}@mail.gmail.com>"
    raw_in2 = _inbound_mime_b64(
        from_addr="anita.gmail.test@gmail.com",
        to_addr=fx["mb1"],
        cc_addr="spouse.gmail.test@gmail.com",
        subject="Re: Subclass 190 Document Question",
        body="Thanks! Received cleanly in the same Gmail thread.",
        message_id=gmail_msg2_id,
        in_reply_to=rep_email["message_id"],
        references=f"{gmail_msg1_id} {rep_email['message_id']}",
    )
    r_in2 = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": raw_in2, "test_bypass": True})
    assert r_in2.status_code == 200, r_in2.text
    in2_res = r_in2.json()["result"]
    assert in2_res["thread_id"] == root_thread_id, "Inbound Gmail reply must join the exact same thread_id!"

    # 4. Case Manager sends Reply-All -> verifies full References chain & CC preservation (excluding self)
    r_reply_all = requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json={
            "mode": "reply_all",
            "parent_email_id": in2_res["id"],
            "body": "Great, copying your spouse as well for next steps.",
        },
        headers=_hdr(fx["tokens"]["cm1"]),
    )
    assert r_reply_all.status_code == 200, r_reply_all.text
    ra_email = r_reply_all.json()["email"]
    assert ra_email["thread_id"] == root_thread_id
    assert ra_email["to"] == ["anita.gmail.test@gmail.com"]
    assert "spouse.gmail.test@gmail.com" in ra_email["cc"]
    assert fx["mb1"] not in ra_email["cc"]
    assert ra_email["in_reply_to"] == gmail_msg2_id
    expected_refs = f"{gmail_msg1_id} {rep_email['message_id']} {gmail_msg2_id}"
    assert ra_email["references"] == expected_refs


# ─────────────────────────────────────────────────────────────────────────────
# TEST 2: Threading at an Outlook Test Recipient (Thread-Topic + References)
# ─────────────────────────────────────────────────────────────────────────────

def test_threading_at_outlook_recipient(fx):
    case1 = fx["ids"]["case1"]
    outlook_msg1_id = f"<BYAPR01MB1234-{fx['uid']}@BYAPR01MB1234.prod.outlook.com>"

    # 1. Inbound email arrives from an Outlook / Exchange test recipient
    raw_out1 = _inbound_mime_b64(
        from_addr="officer.test@outlook.com",
        to_addr=fx["mb1"],
        subject="Victoria Nomination Query - Case Check",
        body="Please confirm applicant onshore address details.",
        message_id=outlook_msg1_id,
    )
    r_in = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": raw_out1, "test_bypass": True})
    assert r_in.status_code == 200, r_in.text
    in_id = r_in.json()["result"]["id"]
    thread_id = r_in.json()["result"]["thread_id"]

    # 2. Case Head sends Reply to Outlook recipient
    r_rep = requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json={
            "mode": "reply",
            "parent_email_id": in_id,
            "body": "Confirmed: applicant resides in Melbourne VIC.",
        },
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_rep.status_code == 200, r_rep.text
    rep_email = r_rep.json()["email"]
    rep_headers = r_rep.json()["rfc_headers"]

    # Verify Outlook-required threading headers: Message-ID, In-Reply-To, References, Thread-Topic, DKIM
    assert rep_email["thread_id"] == thread_id
    assert rep_headers["In-Reply-To"] == outlook_msg1_id
    assert rep_headers["References"] == outlook_msg1_id
    assert rep_headers["Thread-Topic"] == "Victoria Nomination Query - Case Check"
    assert rep_headers["Subject"] == "Re: Victoria Nomination Query - Case Check"
    assert "d=cases.leamss.com" in rep_headers["DKIM-Signature"]

    # 3. Outlook recipient replies back -> joins the exact same thread_id
    outlook_msg2_id = f"<BYAPR01MB9999-{fx['uid']}@BYAPR01MB9999.prod.outlook.com>"
    raw_out2 = _inbound_mime_b64(
        from_addr="officer.test@outlook.com",
        to_addr=fx["mb1"],
        subject="Re: Victoria Nomination Query - Case Check",
        body="Thank you, noted on file.",
        message_id=outlook_msg2_id,
        in_reply_to=rep_email["message_id"],
        references=f"{outlook_msg1_id} {rep_email['message_id']}",
    )
    r_in2 = requests.post(f"{API}/case-mailbox/webhook/inbound", json={"raw_mime_base64": raw_out2, "test_bypass": True})
    assert r_in2.status_code == 200
    assert r_in2.json()["result"]["thread_id"] == thread_id


# ─────────────────────────────────────────────────────────────────────────────
# TEST 3: New Email, Forward, Case Signature, Case Document Attachment & IDOR Block
# ─────────────────────────────────────────────────────────────────────────────

def test_new_email_forward_signature_and_document_attachments(fx):
    case1 = fx["ids"]["case1"]
    secret_phrase = f"CONFIDENTIAL_OUTBOUND_BODY_{fx['uid']}"

    # 1. Cross-case document attachment IDOR attempt (attaching Case 2's doc from Case 1) -> BLOCKED 403!
    r_idor = requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json={
            "mode": "new",
            "to": ["recipient@example.com"],
            "subject": "Cross-case IDOR Test",
            "body": "Attempt to attach another case document.",
            "document_ids": [fx["ids"]["doc2"]],
        },
        headers=_hdr(fx["tokens"]["cm1"]),
    )
    assert r_idor.status_code == 403, f"Expected 403 on cross-case document attach, got {r_idor.status_code}"

    # 2. Send New Email with Case 1 document attached + Case Signature
    r_new = requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json={
            "mode": "new",
            "to": ["authority@skills.gov.au"],
            "subject": "Additional Reference Letter Attached",
            "body": f"Please find attached {secret_phrase}.",
            "document_ids": [fx["ids"]["doc1"]],
            "include_signature": True,
        },
        headers=_hdr(fx["tokens"]["cm1"]),
    )
    assert r_new.status_code == 200, r_new.text
    sent_id = r_new.json()["email"]["id"]
    assert len(r_new.json()["email"]["attachments"]) == 1
    assert r_new.json()["email"]["attachments"][0]["filename"] == "Skills_Assessment_Reference.pdf"

    # Verify body is encrypted in MongoDB (NEVER cleartext!)
    db_sent = _db.case_emails.find_one({"id": sent_id})
    assert secret_phrase not in str(db_sent.get("body_encrypted", ""))

    # Verify Sent folder returns it and decrypted detail includes Case Signature
    r_sent_list = requests.get(f"{API}/case-workspace/{case1}/emails?folder=sent", headers=_hdr(fx["tokens"]["cm1"]))
    assert r_sent_list.status_code == 200
    assert any(e["id"] == sent_id for e in r_sent_list.json()["emails"])

    r_detail = requests.get(f"{API}/case-workspace/{case1}/emails/{sent_id}", headers=_hdr(fx["tokens"]["cm1"]))
    assert r_detail.status_code == 200
    dec_body = r_detail.json()["body_decrypted"]
    assert secret_phrase in dec_body
    assert "LEAMSS Case Operations" in dec_body
    assert fx["ids"]["case1_num"] in dec_body
    assert fx["mb1"] in dec_body

    # 3. Forward email -> verifies Fwd: prefix, quoted forward block, and audit action = "forward"
    r_fwd = requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json={
            "mode": "forward",
            "parent_email_id": sent_id,
            "to": ["external.reviewer@partner.org"],
            "body": "FYI — forwarding submitted skills documentation.",
        },
        headers=_hdr(fx["tokens"]["cm1"]),
    )
    assert r_fwd.status_code == 200, r_fwd.text
    fwd_id = r_fwd.json()["email"]["id"]
    assert r_fwd.json()["email"]["subject"].startswith("Fwd:")
    assert _db.case_email_audit.find_one({"email_id": fwd_id, "action": "forward"}) is not None

    # Verify zero cleartext body leaked into case_email_audit for both send and forward
    for aud in _db.case_email_audit.find({"email_id": {"$in": [sent_id, fwd_id]}}):
        assert secret_phrase not in str(aud), "Cleartext outbound body leaked into case_email_audit!"


# ─────────────────────────────────────────────────────────────────────────────
# TEST 4: Permissions — Coordinator Blocked Without Case Head Permission on Case
# ─────────────────────────────────────────────────────────────────────────────

def test_coordinator_blocked_without_case_head_permission_and_per_case_toggle(fx):
    case1 = fx["ids"]["case1"]
    case2 = fx["ids"]["case2"]
    send_body = {"mode": "new", "to": ["test@gmail.com"], "subject": "Permission Test", "body": "Testing RBAC."}

    # 1. Client, Unassigned CM2, and Coordinator (without Case Head approval) -> ALL BLOCKED 403!
    assert requests.post(f"{API}/case-workspace/{case1}/emails/send", json=send_body, headers=_hdr(fx["tokens"]["client1"])).status_code == 403
    assert requests.post(f"{API}/case-workspace/{case1}/emails/send", json=send_body, headers=_hdr(fx["tokens"]["cm2"])).status_code == 403

    r_coord_blocked = requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json=send_body,
        headers=_hdr(fx["tokens"]["coord1"]),
    )
    assert r_coord_blocked.status_code == 403
    assert r_coord_blocked.json()["detail"]["error"] == "coordinator_send_not_allowed"

    # Case Head outside permitted area (Case 2) -> BLOCKED 403!
    assert requests.post(f"{API}/case-workspace/{case2}/emails/send", json=send_body, headers=_hdr(fx["tokens"]["head"])).status_code == 403

    # 2. Only Admin or Case Head can grant Coordinator send permission (CM1, Coordinator, Client -> 403)
    for forbidden in ("cm1", "coord1", "client1"):
        assert requests.post(
            f"{API}/case-workspace/{case1}/mailbox/coordinator-send-permission",
            json={"user_id": fx["ids"]["coord1"], "allowed": True},
            headers=_hdr(fx["tokens"][forbidden]),
        ).status_code == 403

    # 3. Case Head grants Coordinator send permission on Case 1 -> NOW Coordinator CAN send on Case 1!
    r_grant = requests.post(
        f"{API}/case-workspace/{case1}/mailbox/coordinator-send-permission",
        json={"user_id": fx["ids"]["coord1"], "allowed": True, "reason": "Follow-up authorized for this case"},
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_grant.status_code == 200, r_grant.text
    assert fx["ids"]["coord1"] in r_grant.json()["mail_send_allowed_users"]

    r_coord_ok = requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json=send_body,
        headers=_hdr(fx["tokens"]["coord1"]),
    )
    assert r_coord_ok.status_code == 200, r_coord_ok.text

    # 4. Strict per-case isolation: Coordinator is STILL BLOCKED on Case 2 (even though assigned to Case 2)!
    r_coord_case2 = requests.post(
        f"{API}/case-workspace/{case2}/emails/send",
        json=send_body,
        headers=_hdr(fx["tokens"]["coord1"]),
    )
    assert r_coord_case2.status_code == 403
    assert r_coord_case2.json()["detail"]["error"] == "coordinator_send_not_allowed"

    # 5. Case Head revokes Coordinator send permission on Case 1 -> BLOCKED 403 again!
    r_revoke = requests.post(
        f"{API}/case-workspace/{case1}/mailbox/coordinator-send-permission",
        json={"user_id": fx["ids"]["coord1"], "allowed": False},
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_revoke.status_code == 200
    assert requests.post(
        f"{API}/case-workspace/{case1}/emails/send",
        json=send_body,
        headers=_hdr(fx["tokens"]["coord1"]),
    ).status_code == 403


# ─────────────────────────────────────────────────────────────────────────────
# TEST 5: Admin Per-User Daily Send Limit Enforcement (429 Too Many Requests)
# ─────────────────────────────────────────────────────────────────────────────

def test_admin_per_user_daily_send_limit(fx):
    case2 = fx["ids"]["case2"]
    cm2_id = fx["ids"]["cm2"]

    # Non-Admin cannot set daily send limits -> 403
    for non_admin in ("head", "cm1", "coord1", "client1"):
        assert requests.put(
            f"{API}/case-mailbox/send-limits/{cm2_id}",
            json={"daily_limit": 2},
            headers=_hdr(fx["tokens"][non_admin]),
        ).status_code == 403

    # Admin sets daily limit = 2 for CM2
    r_lim = requests.put(
        f"{API}/case-mailbox/send-limits/{cm2_id}",
        json={"daily_limit": 2},
        headers=_hdr(fx["tokens"]["admin"]),
    )
    assert r_lim.status_code == 200, r_lim.text
    assert r_lim.json()["daily_limit"] == 2

    payload = {"mode": "new", "to": ["recipient@outlook.com"], "subject": "Quota Check", "body": "Testing daily send limit."}
    # 1st send -> 200
    r1 = requests.post(f"{API}/case-workspace/{case2}/emails/send", json=payload, headers=_hdr(fx["tokens"]["cm2"]))
    assert r1.status_code == 200, r1.text
    assert r1.json()["quota"]["remaining"] == 1

    # 2nd send -> 200
    r2 = requests.post(f"{API}/case-workspace/{case2}/emails/send", json=payload, headers=_hdr(fx["tokens"]["cm2"]))
    assert r2.status_code == 200, r2.text
    assert r2.json()["quota"]["remaining"] == 0

    # 3rd send -> 429 Too Many Requests!
    r3 = requests.post(f"{API}/case-workspace/{case2}/emails/send", json=payload, headers=_hdr(fx["tokens"]["cm2"]))
    assert r3.status_code == 429, f"Expected 429 on exceeded daily limit, got {r3.status_code}: {r3.text}"
    assert r3.json()["detail"]["error"] == "daily_send_limit_exceeded"
    assert _db.case_email_audit.find_one({"case_id": case2, "action": "send.rate_limited"}) is not None


# ─────────────────────────────────────────────────────────────────────────────
# TEST 6: Bounce & Complaint Webhooks Mark Address, Suspend & Alert Case Owner
# ─────────────────────────────────────────────────────────────────────────────

def test_bounce_and_complaint_webhooks_mark_mailbox_and_alert_owner(fx):
    case2 = fx["ids"]["case2"]
    cm2_id = fx["ids"]["cm2"]

    # Send an email as Admin on Case 2 to obtain provider_message_id
    r_send = requests.post(
        f"{API}/case-workspace/{case2}/emails/send",
        json={"mode": "new", "to": ["invalid.bounce@example.com"], "subject": "Bounce Webhook Test", "body": "Testing bounce event."},
        headers=_hdr(fx["tokens"]["admin"]),
    )
    assert r_send.status_code == 200, r_send.text
    sent_email_id = r_send.json()["email"]["id"]
    provider_msg_id = r_send.json()["email"]["provider_message_id"]

    # 1. Deliver Amazon SES SNS Bounce (Permanent) webhook
    bounce_sns = {
        "Type": "Notification",
        "test_bypass": True,
        "Message": json.dumps({
            "notificationType": "Bounce",
            "mail": {"messageId": provider_msg_id, "source": fx["mb2"]},
            "bounce": {
                "bounceType": "Permanent",
                "bounceSubType": "General",
                "bouncedRecipients": [
                    {"emailAddress": "invalid.bounce@example.com", "diagnosticCode": "550 5.1.1 User Unknown"}
                ],
            },
        }),
    }
    r_bounce = requests.post(f"{API}/case-mailbox/webhook/events", json=bounce_sns)
    assert r_bounce.status_code == 200, r_bounce.text
    assert r_bounce.json()["event_type"] == "bounce"
    assert cm2_id in r_bounce.json()["alerted_users"]

    # Verify email marked bounced, mailbox marked with bounce_alert, case owner alerted, and audit logged
    em_after_bounce = _db.case_emails.find_one({"id": sent_email_id})
    assert em_after_bounce["delivery_status"] == "bounced"
    mb_after_bounce = _db.case_mailboxes.find_one({"address": fx["mb2"]})
    assert mb_after_bounce["health_status"] == "bounce_alert"
    assert "invalid.bounce@example.com" in mb_after_bounce.get("bounced_recipients", [])
    assert _db.notifications.find_one({"user_id": cm2_id, "type": "case_mailbox_bounce_alert", "case_id": case2}) is not None
    assert _db.case_email_audit.find_one({"case_id": case2, "action": "webhook.bounce"}) is not None

    # 2. Deliver Amazon SES SNS Complaint webhook -> suspends mailbox & alerts case owner
    complaint_sns = {
        "Type": "Notification",
        "test_bypass": True,
        "Message": json.dumps({
            "notificationType": "Complaint",
            "mail": {"messageId": provider_msg_id, "source": fx["mb2"]},
            "complaint": {
                "complaintFeedbackType": "abuse",
                "complainedRecipients": [{"emailAddress": "invalid.bounce@example.com"}],
            },
        }),
    }
    r_comp = requests.post(f"{API}/mail-webhook/events", json=complaint_sns)
    assert r_comp.status_code == 200, r_comp.text
    assert r_comp.json()["event_type"] == "complaint"
    assert cm2_id in r_comp.json()["alerted_users"]

    mb_after_comp = _db.case_mailboxes.find_one({"address": fx["mb2"]})
    assert mb_after_comp["status"] == "suspended"
    assert mb_after_comp["health_status"] == "complaint_alert"
    assert _db.notifications.find_one({"user_id": cm2_id, "type": "case_mailbox_complaint_alert", "case_id": case2}) is not None
    assert _db.case_email_audit.find_one({"case_id": case2, "action": "webhook.complaint"}) is not None

    # Sending from suspended mailbox is now blocked with 400!
    r_blocked_suspended = requests.post(
        f"{API}/case-workspace/{case2}/emails/send",
        json={"mode": "new", "to": ["someone@gmail.com"], "subject": "After Suspend", "body": "Should fail."},
        headers=_hdr(fx["tokens"]["admin"]),
    )
    assert r_blocked_suspended.status_code == 400
    assert "suspended" in r_blocked_suspended.json()["detail"].lower()
