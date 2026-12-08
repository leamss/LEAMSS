"""Comprehensive Test Suite for Prompt 4E: Mailbox Migration Tools (Section 7.8 / M063–M066).

Verifies:
1. MBOX import of 2,000 unique emails (+ 50 in-file duplicates + idempotent re-import) without duplicates,
   recognition on past government emails, Vault encryption, and guaranteed temp file deletion.
2. Retire workflow strictly blocked while ANY portal registration is pending AND while < 90 days quiet;
   succeeds once all registrations are updated and >= 90 days quiet — rotating password in Vault,
   keeping forwarding ON, creating a recurring 12-month keepalive sign-in task, and NEVER deleting account.
3. Gmail Forwarding Confirmation email detected and shown (code + link) in the audited Codes Panel.
4. Every forwarded email tagged with the exact legacy address it came through + Leftover-Mail Watch.
5. Client's own personal email can be recorded but can NEVER be migrated, forwarded, imported, or retired.
6. Mailbox Migration Register CSV export/import matching the tracker sheet + RBAC enforcement.
"""
from __future__ import annotations

import base64
from email.message import EmailMessage
import io
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict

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
from core.vault_service import VaultEncryptionService, VAULT_COLLECTION

API = os.environ.get("REACT_APP_BACKEND_URL") or "http://localhost:8001"
if not API.endswith("/api"):
    API = API.rstrip("/") + "/api"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")
_db = MongoClient(MONGO_URL)[DB_NAME]


def _hdr(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _build_mbox_bytes(unique_count: int = 2000, dup_count: int = 50, uid: str = "test") -> bytes:
    """Build a valid Google Takeout MBOX archive with 2,000 unique emails + 50 intentional duplicates."""
    chunks = []
    for i in range(unique_count):
        msg_id = f"<takeout-{uid}-{i:05d}@mail.gmail.com>"
        if i < 100:
            sender = "noreply@homeaffairs.gov.au"
            subj = f"SkillSelect - Invitation to Apply for Subclass 190 (#{i})"
            body = f"You are invited to lodge a subclass 190 visa within 60 days. Record #{i}."
        elif i < 150:
            sender = "noreply@homeaffairs.gov.au"
            subj = f"ImmiAccount - Request for Information (s56) (#{i})"
            body = f"Please provide additional documents within 28 days. Record #{i}."
        elif i < 200:
            sender = "noreply@homeaffairs.gov.au"
            subj = f"Department of Home Affairs - Receipt for Payment (#{i})"
            body = f"Official receipt for payment confirmation. Record #{i}."
        else:
            sender = f"sender{i % 20}@example.org"
            subj = f"Historical Case Update #{i}"
            body = f"General historical email body for message #{i}."

        chunks.append(
            f"From {sender} Mon Jan 01 10:00:00 2026\n"
            f"From: {sender}\n"
            f"To: legacy.{uid}@gmail.com\n"
            f"Subject: {subj}\n"
            f"Date: Mon, 01 Jan 2026 10:00:00 +0000\n"
            f"Message-ID: {msg_id}\n"
            f"Content-Type: text/plain; charset=utf-8\n\n"
            f"{body}\n\n"
        )

    # Append intentional duplicates reusing the first `dup_count` Message-IDs
    for d in range(dup_count):
        msg_id = f"<takeout-{uid}-{d:05d}@mail.gmail.com>"
        chunks.append(
            f"From noreply@homeaffairs.gov.au Mon Jan 01 10:00:00 2026\n"
            f"From: noreply@homeaffairs.gov.au\n"
            f"To: legacy.{uid}@gmail.com\n"
            f"Subject: Duplicate Copy #{d}\n"
            f"Date: Mon, 01 Jan 2026 10:00:00 +0000\n"
            f"Message-ID: {msg_id}\n"
            f"Content-Type: text/plain; charset=utf-8\n\n"
            f"Duplicate copy of message #{d}.\n\n"
        )

    return "".join(chunks).encode("utf-8")


@pytest.fixture(scope="module")
def fx():
    uid = uuid.uuid4().hex[:6]

    admin_id = f"p4e_admin_{uid}"
    head_id = f"p4e_head_{uid}"
    cm1_id = f"p4e_cm1_{uid}"
    coord1_id = f"p4e_coord1_{uid}"
    client1_id = f"p4e_client1_{uid}"

    case1_id = f"p4e-case1-{uid}"
    case2_id = f"p4e-case2-{uid}"
    case1_num = f"LEAMSS-2026-4E1-{uid}"
    case2_num = f"LEAMSS-2026-4E2-{uid}"

    users = [
        {"id": admin_id, "email": f"admin4e.{uid}@leamss.com", "full_name": "Rohit Director", "role": "admin", "rbac_role": "admin", "status": "active"},
        {"id": head_id, "email": f"head4e.{uid}@leamss.com", "full_name": "Khushii Head", "role": "case_head", "rbac_role": "case_head", "permitted_case_ids": [case1_id, case2_id], "status": "active"},
        {"id": cm1_id, "email": f"cm4e.{uid}@leamss.com", "full_name": "Case Manager", "role": "case_manager", "rbac_role": "case_manager", "status": "active"},
        {"id": coord1_id, "email": f"coord4e.{uid}@leamss.com", "full_name": "Yogini Coordinator", "role": "coordinator", "rbac_role": "coordinator", "status": "active"},
        {"id": client1_id, "email": f"client4e.{uid}@yahoo.com", "full_name": "Anita Sharma", "role": "client", "rbac_role": "client", "status": "active"},
    ]
    _db.users.insert_many(users)

    tokens = {
        "admin": create_access_token({"sub": admin_id, "role": "admin", "rbac_role": "admin", "permissions": ["*"]}),
        "head": create_access_token({"sub": head_id, "role": "case_head", "rbac_role": "case_head"}),
        "cm1": create_access_token({"sub": cm1_id, "role": "case_manager", "rbac_role": "case_manager"}),
        "coord1": create_access_token({"sub": coord1_id, "role": "coordinator", "rbac_role": "coordinator"}),
        "client1": create_access_token({"sub": client1_id, "role": "client", "rbac_role": "client"}),
    }

    now = datetime.now(timezone.utc)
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
            "client_id": f"client2_{uid}",
            "client_name": "Rohan Verma",
            "case_manager_id": cm1_id,
            "coordinator_id": coord1_id,
            "case_head_id": head_id,
            "country": "AU",
            "status": "in_progress",
            "created_at": now,
        },
    ])

    proof_doc_id = f"p4e-proof-{uid}"
    _db.documents.insert_one({
        "id": proof_doc_id,
        "case_id": case1_id,
        "filename": "ImmiAccount_Email_Change_Proof.pdf",
        "content_type": "application/pdf",
        "document_type": "portal_change_proof",
        "status": "approved",
        "uploaded_at": now,
    })

    # Seed an existing Vault credential for legacy Gmail to verify password rotation on retire
    legacy1 = f"anita.leamss.{uid}@gmail.com"
    old_pw = f"SharedOldPass_{uid}!"
    vault_cred_id = f"p4e-vault-{uid}"
    _db[VAULT_COLLECTION].insert_one({
        "id": vault_cred_id,
        "case_id": case1_id,
        "portal_name": "Legacy Gmail",
        "username_or_id": legacy1,
        "secret_reference": VaultEncryptionService.encrypt(old_pw),
        "status": "active",
        "created_at": now,
    })

    data = {
        "uid": uid,
        "ids": {
            "admin": admin_id,
            "head": head_id,
            "cm1": cm1_id,
            "coord1": coord1_id,
            "client1": client1_id,
            "case1": case1_id,
            "case2": case2_id,
            "case1_num": case1_num,
            "case2_num": case2_num,
            "proof_doc": proof_doc_id,
            "vault_cred": vault_cred_id,
        },
        "tokens": tokens,
        "legacy1": legacy1,
        "old_pw": old_pw,
        "legacy2": f"rohan.leamss.{uid}@gmail.com",
        "personal_email": f"anita.personal.{uid}@yahoo.com",
    }

    yield data

    # Cleanup all test artifacts
    user_ids = [u["id"] for u in users]
    case_ids = [case1_id, case2_id]
    _db.users.delete_many({"id": {"$in": user_ids}})
    _db.cases.delete_many({"id": {"$in": case_ids}})
    _db.documents.delete_many({"case_id": {"$in": case_ids}})
    _db.case_mailboxes.delete_many({"case_id": {"$in": case_ids}})
    _db.mailbox_migration.delete_many({"case_id": {"$in": case_ids}})
    _db.mailbox_import_jobs.delete_many({"case_id": {"$in": case_ids}})
    _db.case_emails.delete_many({"case_id": {"$in": case_ids}})
    _db.case_email_attachments.delete_many({"case_id": {"$in": case_ids}})
    _db.case_email_codes.delete_many({"case_id": {"$in": case_ids}})
    _db.case_email_audit.delete_many({"case_id": {"$in": case_ids}})
    _db.case_timeline_events.delete_many({"case_id": {"$in": case_ids}})
    _db.employee_tasks.delete_many({"case_id": {"$in": case_ids}})
    _db.notifications.delete_many({"user_id": {"$in": user_ids}})
    _db[VAULT_COLLECTION].delete_many({"case_id": {"$in": case_ids}})


# ─────────────────────────────────────────────────────────────────────────────
# TEST 1: MBOX Import of 2,000 Emails Without Duplicates + Temp File Cleanup
# ─────────────────────────────────────────────────────────────────────────────

def test_mbox_import_2000_emails_without_duplicates_and_temp_cleanup(fx):
    case2 = fx["ids"]["case2"]

    # Register Case 2's LEAMSS-created legacy address
    r_init = requests.post(
        f"{API}/mailbox-migration/initialize",
        json={
            "case_id": case2,
            "legacy_address": fx["legacy2"],
            "account_ownership": "leamss_created",
            "wave": "Wave 0",
            "portals": ["ImmiAccount", "SkillSelect EOI"],
        },
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_init.status_code == 200, r_init.text
    mig2_id = r_init.json()["record"]["id"]

    # Build a 2,000-unique-email (+ 50 duplicates = 2,050 total) MBOX archive
    mbox_bytes = _build_mbox_bytes(unique_count=2000, dup_count=50, uid=fx["uid"])

    # First MBOX upload
    r_imp1 = requests.post(
        f"{API}/mailbox-migration/{mig2_id}/import-mbox",
        files={"file": ("takeout_2000.mbox", io.BytesIO(mbox_bytes), "application/mbox")},
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_imp1.status_code == 200, r_imp1.text
    job1 = r_imp1.json()["job"]
    assert job1["total_messages"] == 2050
    assert job1["imported_count"] == 2000
    assert job1["duplicate_count"] == 50
    assert job1["recognized_gov_count"] == 200  # 100 invitations + 50 RFIs + 50 receipts
    assert job1["error_count"] == 0
    assert job1["temp_file_deleted"] is True

    # Verify exact MongoDB count = 2,000 (zero duplicates) & bodies encrypted at rest
    db_count = _db.case_emails.count_documents({"case_id": case2, "imported_from_mbox": True})
    assert db_count == 2000
    sample_em = _db.case_emails.find_one({"case_id": case2, "category": "invitation"})
    assert sample_em is not None
    assert "invited to lodge" not in str(sample_em.get("body_encrypted", ""))

    # Verify timeline entries created for recognized historical government emails
    tl_count = _db.case_timeline_events.count_documents({"case_id": case2})
    assert tl_count == 200

    # Second MBOX upload of the EXACT same file -> 0 imported, 2,050 duplicates skipped!
    r_imp2 = requests.post(
        f"{API}/mailbox-migration/{mig2_id}/import-mbox",
        files={"file": ("takeout_2000_again.mbox", io.BytesIO(mbox_bytes), "application/mbox")},
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_imp2.status_code == 200, r_imp2.text
    job2 = r_imp2.json()["job"]
    assert job2["imported_count"] == 0
    assert job2["duplicate_count"] == 2050
    assert job2["temp_file_deleted"] is True
    assert _db.case_emails.count_documents({"case_id": case2, "imported_from_mbox": True}) == 2000


# ─────────────────────────────────────────────────────────────────────────────
# TEST 2: Gmail Forwarding Confirmation in Codes Panel + Forwarded Tagging + Watch
# ─────────────────────────────────────────────────────────────────────────────

def test_forwarding_confirmation_codes_panel_and_legacy_tagging_watch(fx):
    case1 = fx["ids"]["case1"]

    # Register Case 1's LEAMSS-created legacy address with 3 portals
    r_init = requests.post(
        f"{API}/mailbox-migration/initialize",
        json={
            "case_id": case1,
            "legacy_address": fx["legacy1"],
            "account_ownership": "leamss_created",
            "wave": "Wave 0",
            "portals": ["ImmiAccount", "SkillSelect EOI", "ACS"],
        },
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_init.status_code == 200, r_init.text
    rec1 = r_init.json()["record"]
    mig1_id = rec1["id"]
    new_addr1 = rec1["new_address"]
    fx["mig1_id"] = mig1_id
    fx["new_addr1"] = new_addr1

    # 1. Gmail Forwarding Confirmation arrives at the new portal address
    confirm_code = "849201345"
    confirm_link = "https://mail-settings.google.com/mail/vf-abc123xyz-confirm"
    msg_fwd_conf = EmailMessage()
    msg_fwd_conf["From"] = "Gmail Team <forwarding-noreply@google.com>"
    msg_fwd_conf["To"] = new_addr1
    msg_fwd_conf["Subject"] = f"Gmail Forwarding Confirmation - Receive Mail from {fx['legacy1']}"
    msg_fwd_conf.set_content(
        f"Confirmation code: {confirm_code}\n"
        f"Please click the link below to confirm forwarding:\n{confirm_link}\n"
    )
    r_conf = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": base64.b64encode(msg_fwd_conf.as_bytes()).decode("ascii"), "test_bypass": True},
    )
    assert r_conf.status_code == 200, r_conf.text
    conf_res = r_conf.json()["result"]
    assert conf_res["category"] == "login_code"
    assert conf_res["has_code"] is True
    code_id = conf_res["code_id"]

    # Verify migration record transitioned to confirmation_received
    mig_db = _db.mailbox_migration.find_one({"id": mig1_id})
    assert mig_db["forwarding_status"] == "confirmation_received"

    # Verify email body redacts BOTH code and confirmation link; Codes Panel reveals both with audit!
    r_detail = requests.get(f"{API}/case-workspace/{case1}/emails/{conf_res['id']}", headers=_hdr(fx["tokens"]["coord1"]))
    assert r_detail.status_code == 200
    assert confirm_code not in (r_detail.json().get("body_decrypted") or "")
    assert confirm_link not in (r_detail.json().get("body_decrypted") or "")

    # Coordinator reveals Tier B Gmail Forwarding Confirmation via Codes Panel (audited)
    r_rev = requests.post(
        f"{API}/case-workspace/{case1}/codes/{code_id}/reveal",
        json={"reason": "Confirming Gmail forwarding setup for Wave 0 migration"},
        headers=_hdr(fx["tokens"]["coord1"]),
    )
    assert r_rev.status_code == 200, r_rev.text
    assert r_rev.json()["code"] == confirm_code
    assert r_rev.json()["confirmation_link"] == confirm_link
    assert r_rev.json()["is_forwarding_confirmation"] is True

    # Audit log recorded reveal_code with ZERO cleartext code or link!
    aud = _db.case_email_audit.find_one({"email_id": conf_res["id"], "action": "reveal_code"})
    assert aud is not None
    assert confirm_code not in str(aud)
    assert confirm_link not in str(aud)

    # 2. Forwarded email arrives via legacy address -> tagged with legacy address & populates Leftover-Mail Watch
    msg_forwarded = EmailMessage()
    msg_forwarded["From"] = "Live in Melbourne <skilled@liveinmelbourne.vic.gov.au>"
    msg_forwarded["To"] = new_addr1
    msg_forwarded["X-Forwarded-For"] = f"{fx['legacy1']} {new_addr1}"
    msg_forwarded["Subject"] = "Victoria State Nomination - ROI Update"
    msg_forwarded.set_content("Your Victoria ROI is currently under review.")
    r_fwd = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": base64.b64encode(msg_forwarded.as_bytes()).decode("ascii"), "test_bypass": True},
    )
    assert r_fwd.status_code == 200, r_fwd.text
    fwd_res = r_fwd.json()["result"]
    assert fwd_res["via_legacy_address"] is True
    assert fwd_res["forwarded_from_legacy_address"] == fx["legacy1"]

    # Verify forwarding auto-verified & test_received=True
    mig_after = _db.mailbox_migration.find_one({"id": mig1_id})
    assert mig_after["forwarding_status"] == "verified"
    assert mig_after["test_received"] is True
    assert mig_after["last_mail_via_old_address"] is not None

    # Verify Leftover-Mail Watch lists the sender still writing to the old address
    r_watch = requests.get(f"{API}/mailbox-migration/{mig1_id}/leftover-senders", headers=_hdr(fx["tokens"]["head"]))
    assert r_watch.status_code == 200, r_watch.text
    senders = r_watch.json()["leftover_senders"]
    assert any("liveinmelbourne.vic.gov.au" in s["sender"].lower() and s["legacy_address"] == fx["legacy1"] for s in senders)


# ─────────────────────────────────────────────────────────────────────────────
# TEST 3: Retire Blocked While Registration Pending & <90d, Succeeds Once Ready
# ─────────────────────────────────────────────────────────────────────────────

def test_retire_blocked_while_registration_pending_then_rotates_vault_and_creates_keepalive(fx):
    mig1_id = fx["mig1_id"]
    case1 = fx["ids"]["case1"]

    # Update only 2 of 3 portals (ImmiAccount + SkillSelect EOI), leaving ACS pending
    for portal_name in ("ImmiAccount", "SkillSelect EOI"):
        r_upd = requests.put(
            f"{API}/mailbox-migration/{mig1_id}/registrations/{portal_name}",
            json={"status": "updated", "evidence_doc_id": fx["ids"]["proof_doc"], "notes": "Updated & proof uploaded"},
            headers=_hdr(fx["tokens"]["head"]),
        )
        assert r_upd.status_code == 200, r_upd.text

    # 1. Retire MUST BE BLOCKED while ACS registration is still pending -> 400!
    r_block_reg = requests.post(f"{API}/mailbox-migration/{mig1_id}/retire", headers=_hdr(fx["tokens"]["head"]))
    assert r_block_reg.status_code == 400
    assert r_block_reg.json()["detail"]["error"] == "registrations_still_pending"
    assert "ACS" in r_block_reg.json()["detail"]["pending_portals"]

    # Update final portal (ACS) to verified
    r_acs = requests.put(
        f"{API}/mailbox-migration/{mig1_id}/registrations/ACS",
        json={"status": "verified", "evidence_doc_id": fx["ids"]["proof_doc"]},
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_acs.status_code == 200

    # 2. Retire MUST STILL BE BLOCKED because last mail via old address was < 90 days ago -> 400!
    r_block_90d = requests.post(f"{API}/mailbox-migration/{mig1_id}/retire", headers=_hdr(fx["tokens"]["head"]))
    assert r_block_90d.status_code == 400
    assert r_block_90d.json()["detail"]["error"] == "retire_90_day_wait_not_met"
    assert r_block_90d.json()["detail"]["days_remaining_90d"] > 0

    # Simulate 91 days quiet since last mail via old address
    _db.mailbox_migration.update_one(
        {"id": mig1_id},
        {"$set": {"last_mail_via_old_address": datetime.now(timezone.utc) - timedelta(days=91)}},
    )

    # 3. Now Retire SUCCEEDS -> rotates password in Vault, keeps forwarding ON, creates 12-month task, NEVER deletes!
    r_retire = requests.post(f"{API}/mailbox-migration/{mig1_id}/retire", headers=_hdr(fx["tokens"]["head"]))
    assert r_retire.status_code == 200, r_retire.text
    ret_data = r_retire.json()
    assert ret_data["vault_password_rotated"] is True
    assert ret_data["forwarding_kept_on"] is True
    assert ret_data["account_deleted"] is False
    assert ret_data["record"]["retire_status"] == "retired"

    # Verify Vault credential password actually rotated and decrypted value != old_pw
    cred_after = _db[VAULT_COLLECTION].find_one({"id": fx["ids"]["vault_cred"]})
    assert cred_after is not None
    decrypted_new_pw = VaultEncryptionService.decrypt(cred_after["secret_reference"])
    assert decrypted_new_pw and decrypted_new_pw != fx["old_pw"]
    assert len(decrypted_new_pw) >= 20

    # Verify recurring 12-month keepalive sign-in task created in employee_tasks
    task_doc = _db.employee_tasks.find_one({"id": ret_data["annual_keepalive_task_id"]})
    assert task_doc is not None
    assert task_doc["recurrence"] == "annual_12_months"
    assert task_doc["recurrence_interval_months"] == 12
    assert fx["legacy1"] in task_doc["title"]

    # Verify forwarding address is STILL present on case_mailboxes (never deleted!)
    mb_doc = _db.case_mailboxes.find_one({"case_id": case1})
    assert fx["legacy1"] in (mb_doc.get("legacy_addresses") or [])

    # Verify audit log has mailbox.retired and ZERO cleartext password
    ret_aud = _db.case_email_audit.find_one({"case_id": case1, "action": "mailbox.retired"})
    assert ret_aud is not None
    assert decrypted_new_pw not in str(ret_aud)


# ─────────────────────────────────────────────────────────────────────────────
# TEST 4: Client Personal Email Recorded ONLY — Never Migrated, Forwarded, or Retired
# ─────────────────────────────────────────────────────────────────────────────

def test_client_personal_email_cannot_be_migrated_or_forwarded(fx):
    case1 = fx["ids"]["case1"]

    r_pers = requests.post(
        f"{API}/mailbox-migration/initialize",
        json={
            "case_id": case1,
            "legacy_address": fx["personal_email"],
            "account_ownership": "client_personal",
            "wave": "Wave 2",
        },
        headers=_hdr(fx["tokens"]["head"]),
    )
    assert r_pers.status_code == 200, r_pers.text
    pers_rec = r_pers.json()["record"]
    assert pers_rec["account_ownership"] == "client_personal"
    assert pers_rec["retire_status"] == "personal_excluded"
    assert pers_rec["forwarding_status"] == "not_applicable"
    assert pers_rec["new_address"] is None

    # Confirm personal email was NOT linked to case_mailboxes.legacy_addresses
    mb_doc = _db.case_mailboxes.find_one({"case_id": case1})
    assert fx["personal_email"] not in (mb_doc.get("legacy_addresses") or [])

    # ALL migration actions strictly blocked with 400 (personal_email_cannot_be_migrated)!
    pers_id = pers_rec["id"]
    assert requests.post(f"{API}/mailbox-migration/{pers_id}/verify-forwarding", headers=_hdr(fx["tokens"]["admin"])).status_code == 400
    assert requests.put(
        f"{API}/mailbox-migration/{pers_id}/registrations/ImmiAccount",
        json={"status": "updated"},
        headers=_hdr(fx["tokens"]["admin"]),
    ).status_code == 400
    assert requests.post(f"{API}/mailbox-migration/{pers_id}/retire", headers=_hdr(fx["tokens"]["admin"])).status_code == 400
    r_mbox_pers = requests.post(
        f"{API}/mailbox-migration/{pers_id}/import-mbox",
        files={"file": ("tiny.mbox", io.BytesIO(b"From a@b.com Mon Jan 01 00:00:00 2026\nSubject: Hi\n\nHi\n"), "application/mbox")},
        headers=_hdr(fx["tokens"]["admin"]),
    )
    assert r_mbox_pers.status_code == 400
    assert r_mbox_pers.json()["detail"]["error"] == "personal_email_cannot_be_migrated"


# ─────────────────────────────────────────────────────────────────────────────
# TEST 5: Tracker CSV Export & Import + RBAC Enforcement
# ─────────────────────────────────────────────────────────────────────────────

def test_migration_register_csv_export_import_and_rbac(fx):
    # CM, Coordinator, Client cannot access Migration Register -> 403
    for forbidden in ("cm1", "coord1", "client1"):
        assert requests.get(f"{API}/mailbox-migration/register", headers=_hdr(fx["tokens"][forbidden])).status_code == 403

    # Export CSV matches official Mailbox Migration Register tracker headers
    r_exp = requests.get(f"{API}/mailbox-migration/export", headers=_hdr(fx["tokens"]["admin"]))
    assert r_exp.status_code == 200
    csv_text = r_exp.text
    assert "Case ID,Client Name,Legacy Address,Account Ownership,New Portal Address,Wave,Forwarding Status,Test Received,History Import Status" in csv_text
    assert fx["legacy1"] in csv_text
    assert fx["personal_email"] in csv_text

    # Import new rows from tracker CSV (one LEAMSS-created + one Client Personal)
    csv_import = (
        "Case ID,Client Name,Legacy Address,Account Ownership,Wave\n"
        f"{fx['ids']['case2_num']},Rohan Verma,rohan.extra.{fx['uid']}@gmail.com,leamss_created,Wave 3\n"
        f"{fx['ids']['case2_num']},Rohan Verma,rohan.own.{fx['uid']}@outlook.com,client_personal,Wave 3\n"
    ).encode("utf-8")
    r_imp = requests.post(
        f"{API}/mailbox-migration/import-csv",
        files={"file": ("tracker.csv", io.BytesIO(csv_import), "text/csv")},
        headers=_hdr(fx["tokens"]["admin"]),
    )
    assert r_imp.status_code == 200, r_imp.text
    assert r_imp.json()["created_count"] == 2
    assert r_imp.json()["error_count"] == 0
    pers_imported = _db.mailbox_migration.find_one({"legacy_address": f"rohan.own.{fx['uid']}@outlook.com"})
    assert pers_imported["retire_status"] == "personal_excluded"
