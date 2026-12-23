"""Tests for Client Case Mailbox — Google Workspace Group (@case.leamss.com),
Admin & Case Head-Only Creation/Editing, and Automatic Full Email Forwarding
to Assigned Case Manager's Email ID.

SAFETY: Targets local staging only (http://localhost:8001) and cleans up all test records.
"""
from __future__ import annotations

import base64
import os
import sys
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.auth import create_access_token

BASE_URL = os.environ.get("TEST_API_BASE_URL", "http://localhost:8001")
API = f"{BASE_URL}/api"
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")

_host = (urlparse(BASE_URL).hostname or "").lower()
if _host not in ("localhost", "127.0.0.1"):
    raise RuntimeError(f"Refusing to run against non-local host: {BASE_URL}")

TEST_APP_PASSWORD = "abcd efgh ijkl mnop"


def _hdr(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def ws_env():
    client = MongoClient(MONGO_URL)
    mdb = client[DB_NAME]
    tag = uuid.uuid4().hex[:8]
    now = datetime.now(timezone.utc)

    # Snapshot any existing global workspace, SES & WorkMail configs so we restore them cleanly on teardown
    prev_ws_cfg = mdb.case_mailbox_workspace_config.find_one({"id": "primary_google_workspace_group"})
    prev_ses_cfg = mdb.case_mailbox_workspace_config.find_one({"id": "primary_amazon_ses_config"})
    prev_wm_cfg = mdb.case_mailbox_workspace_config.find_one({"id": "primary_amazon_workmail_config"})
    mdb.case_mailbox_workspace_config.delete_many(
        {"id": {"$in": ["primary_google_workspace_group", "primary_amazon_ses_config", "primary_amazon_workmail_config"]}}
    )

    admin_id = f"ws-admin-{tag}"
    head_id = f"ws-head-{tag}"
    cm1_id = f"ws-cm1-{tag}"
    cm2_id = f"ws-cm2-{tag}"
    coord_id = f"ws-coord-{tag}"
    client_id = f"ws-client-{tag}"
    case_id = f"ws-case-{tag}"

    cm1_email = f"cm1.{tag}@leamss.com"
    cm2_email = f"cm2.{tag}@leamss.com"

    users = [
        {"id": admin_id, "email": f"admin.{tag}@leamss.com", "name": "WS Admin", "role": "admin", "rbac_role": "admin", "is_active": True},
        {"id": head_id, "email": f"head.{tag}@leamss.com", "name": "WS Case Head", "role": "case_head", "rbac_role": "case_head", "is_active": True},
        {"id": cm1_id, "email": cm1_email, "name": "WS CM One", "role": "case_manager", "rbac_role": "case_manager", "is_active": True},
        {"id": cm2_id, "email": cm2_email, "name": "WS CM Two", "role": "case_manager", "rbac_role": "case_manager", "is_active": True},
        {"id": coord_id, "email": f"coord.{tag}@leamss.com", "name": "WS Coord", "role": "case_coordinator", "rbac_role": "case_coordinator", "is_active": True},
        {"id": client_id, "email": f"client.{tag}@example.com", "name": "WS Client", "role": "client", "rbac_role": "client", "is_active": True},
    ]
    mdb.users.insert_many(users)

    mdb.cases.insert_one({
        "id": case_id,
        "case_id": f"LEAMSS-2026-{tag[:4]}",
        "case_number": f"LEAMSS-2026-{tag[:4]}",
        "client_id": client_id,
        "client_name": f"Aarav {tag}",
        "client_email": f"client.{tag}@example.com",
        "case_manager_id": cm1_id,
        "case_head_id": head_id,
        "coordinator_id": coord_id,
        "status": "in_progress",
        "created_at": now,
    })

    tokens = {
        "admin": create_access_token({"sub": admin_id, "role": "admin"}),
        "head": create_access_token({"sub": head_id, "role": "case_head"}),
        "cm1": create_access_token({"sub": cm1_id, "role": "case_manager"}),
        "cm2": create_access_token({"sub": cm2_id, "role": "case_manager"}),
        "coord": create_access_token({"sub": coord_id, "role": "case_coordinator"}),
        "client": create_access_token({"sub": client_id, "role": "client"}),
    }

    ctx = {
        "mdb": mdb,
        "tag": tag,
        "case_id": case_id,
        "cm1_email": cm1_email,
        "cm2_email": cm2_email,
        "user_ids": [u["id"] for u in users],
        "tokens": tokens,
    }
    yield ctx

    # Restore global workspace, SES & WorkMail configs cleanly
    mdb.case_mailbox_workspace_config.delete_many(
        {"id": {"$in": ["primary_google_workspace_group", "primary_amazon_ses_config", "primary_amazon_workmail_config"]}}
    )
    if prev_ws_cfg:
        prev_ws_cfg.pop("_id", None)
        mdb.case_mailbox_workspace_config.insert_one(prev_ws_cfg)
    if prev_ses_cfg:
        prev_ses_cfg.pop("_id", None)
        mdb.case_mailbox_workspace_config.insert_one(prev_ses_cfg)
    if prev_wm_cfg:
        prev_wm_cfg.pop("_id", None)
        mdb.case_mailbox_workspace_config.insert_one(prev_wm_cfg)

    mdb.users.delete_many({"id": {"$in": ctx["user_ids"]}})
    mdb.cases.delete_many({"id": case_id})
    mdb.case_mailboxes.delete_many({"case_id": case_id})
    mdb.case_emails.delete_many({"case_id": case_id})
    mdb.case_email_attachments.delete_many({"case_id": case_id})
    mdb.case_email_codes.delete_many({"case_id": case_id})
    mdb.case_email_audit.delete_many({"case_id": {"$in": [case_id, "workspace_global"]}})
    mdb.case_timeline.delete_many({"case_id": case_id})
    mdb.tasks.delete_many({"case_id": case_id})
    mdb.notifications.delete_many({"case_id": case_id})
    client.close()


def test_workspace_config_admin_and_case_head_only_and_encrypted_password(ws_env):
    """Only Admin & Case Head may view/save Google Workspace Group settings; App Password encrypted at rest."""
    for forbidden in ("cm1", "coord", "client"):
        assert requests.get(f"{API}/case-mailbox/workspace-config", headers=_hdr(ws_env["tokens"][forbidden])).status_code == 403
        assert requests.put(
            f"{API}/case-mailbox/workspace-config",
            json={"case_domain": "case.leamss.com", "workspace_group_email": "cases@case.leamss.com"},
            headers=_hdr(ws_env["tokens"][forbidden]),
        ).status_code == 403

    r_put = requests.put(
        f"{API}/case-mailbox/workspace-config",
        json={
            "case_domain": "case.leamss.com",
            "workspace_group_email": "cases@case.leamss.com",
            "imap_host": "imap.gmail.com",
            "imap_port": 993,
            "imap_username": "cases-routing@leamss.com",
            "imap_app_password": TEST_APP_PASSWORD,
            "sync_enabled": True,
            "default_forward_enabled": True,
        },
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_put.status_code == 200, r_put.text
    cfg = r_put.json()["config"]
    assert cfg["case_domain"] == "case.leamss.com"
    assert cfg["workspace_group_email"] == "cases@case.leamss.com"
    assert cfg["has_imap_password"] is True
    assert "imap_password_encrypted" not in cfg
    assert TEST_APP_PASSWORD.replace(" ", "") not in r_put.text

    # Case Head can also read Workspace config
    r_get_head = requests.get(f"{API}/case-mailbox/workspace-config", headers=_hdr(ws_env["tokens"]["head"]))
    assert r_get_head.status_code == 200
    assert r_get_head.json()["has_imap_password"] is True
    assert TEST_APP_PASSWORD.replace(" ", "") not in r_get_head.text

    # Verify MongoDB stores ONLY encrypted password (zero plaintext)
    raw_doc = ws_env["mdb"].case_mailbox_workspace_config.find_one({"id": "primary_google_workspace_group"})
    assert raw_doc is not None
    assert raw_doc.get("imap_password_encrypted")
    assert TEST_APP_PASSWORD.replace(" ", "") not in str(raw_doc)


def test_only_admin_and_case_head_can_create_client_mailbox_under_case_leamss_com(ws_env):
    """Case Manager, Coordinator, and Client are blocked (403); Case Head creates @case.leamss.com mailbox."""
    case_id = ws_env["case_id"]
    payload = {
        "applicant_id": "PA",
        "first_name": "Aarav",
        "last_name": ws_env["tag"],
        "legacy_addresses": [f"old.{ws_env['tag']}@gmail.com"],
    }

    # Case Manager (even assigned!), Coordinator, and Client MUST be blocked 403
    for role_key in ("cm1", "cm2", "coord", "client"):
        r = requests.post(f"{API}/case-workspace/{case_id}/mailbox", json=payload, headers=_hdr(ws_env["tokens"][role_key]))
        assert r.status_code == 403, f"Expected 403 for {role_key}, got {r.status_code}: {r.text}"

    # Case Head succeeds and auto-uses @case.leamss.com + Workspace Group + assigned CM forwarding email
    r_ok = requests.post(f"{API}/case-workspace/{case_id}/mailbox", json=payload, headers=_hdr(ws_env["tokens"]["head"]))
    assert r_ok.status_code == 200, r_ok.text
    mb = r_ok.json()["mailbox"]
    assert mb["address"].endswith("@case.leamss.com")
    assert mb["workspace_group_email"] == "cases@case.leamss.com"
    assert mb["forward_to_email"] == ws_env["cm1_email"]
    assert mb["forwarding_enabled"] is True

    ws_env["mailbox_id"] = mb["id"]
    ws_env["mailbox_address"] = mb["address"]

    # GET /mailbox exposes can_manage_mailbox accurately per role
    r_list_cm = requests.get(f"{API}/case-workspace/{case_id}/mailbox", headers=_hdr(ws_env["tokens"]["cm1"]))
    assert r_list_cm.status_code == 200
    assert r_list_cm.json()["can_manage_mailbox"] is False
    assert r_list_cm.json()["assigned_case_manager_email"] == ws_env["cm1_email"]

    r_list_admin = requests.get(f"{API}/case-workspace/{case_id}/mailbox", headers=_hdr(ws_env["tokens"]["admin"]))
    assert r_list_admin.status_code == 200
    assert r_list_admin.json()["can_manage_mailbox"] is True


def test_inbound_email_forwards_full_email_to_case_manager_and_supports_admin_edit(ws_env):
    """Inbound ImmiAccount email delivered via Google Workspace Group routes to case and forwards to Case Manager's email ID."""
    case_id = ws_env["case_id"]
    mb_id = ws_env["mailbox_id"]
    mb_addr = ws_env["mailbox_address"]

    # 1. Simulate inbound email delivered via Google Workspace Group (Delivered-To = client @case.leamss.com)
    raw_mime = (
        f"From: Department of Home Affairs <noreply@homeaffairs.gov.au>\r\n"
        f"To: cases@case.leamss.com\r\n"
        f"Delivered-To: {mb_addr}\r\n"
        f"Subject: ImmiAccount Application Update\r\n"
        f"Message-ID: <immi-ws-{ws_env['tag']}-1@homeaffairs.gov.au>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        f"Dear Applicant, your ImmiAccount update is ready for review.\r\n"
    ).encode("utf-8")

    r_in = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": base64.b64encode(raw_mime).decode("ascii"), "test_bypass": True},
    )
    assert r_in.status_code == 200, r_in.text
    res1 = r_in.json()["result"]
    assert res1["case_id"] == case_id
    assert res1["matched_by"] == "exact_address"
    assert res1["cm_forwarding"]["target_email"] == ws_env["cm1_email"]
    assert res1["cm_forwarding"]["status"] in ("sent", "simulated")

    # 2. Case Manager CANNOT edit forwarding settings -> 403
    r_cm_patch = requests.patch(
        f"{API}/case-workspace/{case_id}/mailbox/{mb_id}",
        json={"forward_to_email": ws_env["cm2_email"]},
        headers=_hdr(ws_env["tokens"]["cm1"]),
    )
    assert r_cm_patch.status_code == 403

    # 3. Admin updates forward_to_email to CM2 -> next inbound email forwards to CM2
    r_adm_patch = requests.patch(
        f"{API}/case-workspace/{case_id}/mailbox/{mb_id}",
        json={"forward_to_email": ws_env["cm2_email"], "forwarding_enabled": True},
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_adm_patch.status_code == 200, r_adm_patch.text
    assert r_adm_patch.json()["mailbox"]["forward_to_email"] == ws_env["cm2_email"]

    raw_mime_2 = (
        f"From: Department of Home Affairs <noreply@homeaffairs.gov.au>\r\n"
        f"To: {mb_addr}\r\n"
        f"Subject: Second ImmiAccount Correspondence\r\n"
        f"Message-ID: <immi-ws-{ws_env['tag']}-2@homeaffairs.gov.au>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        f"Second official message body.\r\n"
    ).encode("utf-8")
    r_in2 = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": base64.b64encode(raw_mime_2).decode("ascii"), "test_bypass": True},
    )
    assert r_in2.status_code == 200, r_in2.text
    res2 = r_in2.json()["result"]
    assert res2["cm_forwarding"]["target_email"] == ws_env["cm2_email"]
    assert res2["cm_forwarding"]["status"] in ("sent", "simulated")

    # 4. Admin pauses forwarding -> next inbound email records status="disabled"
    r_pause = requests.patch(
        f"{API}/case-workspace/{case_id}/mailbox/{mb_id}",
        json={"forwarding_enabled": False},
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_pause.status_code == 200

    raw_mime_3 = (
        f"From: Department of Home Affairs <noreply@homeaffairs.gov.au>\r\n"
        f"To: {mb_addr}\r\n"
        f"Subject: Third Message While Forwarding Paused\r\n"
        f"Message-ID: <immi-ws-{ws_env['tag']}-3@homeaffairs.gov.au>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        f"Third message body.\r\n"
    ).encode("utf-8")
    r_in3 = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": base64.b64encode(raw_mime_3).decode("ascii"), "test_bypass": True},
    )
    assert r_in3.status_code == 200
    assert r_in3.json()["result"]["cm_forwarding"]["status"] == "disabled"

    # 5. Verify Case Manager sees forwarded_to_cm_email on GET /emails
    r_emails = requests.get(f"{API}/case-workspace/{case_id}/emails", headers=_hdr(ws_env["tokens"]["cm1"]))
    assert r_emails.status_code == 200
    emails = r_emails.json()["emails"]
    assert any(e.get("forwarded_to_cm_email") == ws_env["cm2_email"] for e in emails)
    assert any(e.get("forwarded_to_cm_email") == ws_env["cm1_email"] for e in emails)


def test_multi_case_manager_forwarding_and_client_address_update(ws_env):
    """Admin/Case Head can rename the client @case.leamss.com address and forward every inbound email to multiple Case Managers."""
    case_id = ws_env["case_id"]
    mb_id = ws_env["mailbox_id"]
    new_addr = f"panu.{ws_env['tag']}@case.leamss.com"
    multi_recipients = [ws_env["cm1_email"], ws_env["cm2_email"]]

    # Invalid plus-addressing must still be rejected (400)
    r_bad = requests.patch(
        f"{API}/case-workspace/{case_id}/mailbox/{mb_id}",
        json={"address": f"panu+test.{ws_env['tag']}@case.leamss.com"},
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_bad.status_code == 400

    # Admin updates client address to panu.<tag>@case.leamss.com and adds BOTH Case Managers to forwarding list
    r_patch = requests.patch(
        f"{API}/case-workspace/{case_id}/mailbox/{mb_id}",
        json={
            "address": new_addr,
            "forward_to_emails": multi_recipients,
            "forwarding_enabled": True,
        },
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_patch.status_code == 200, r_patch.text
    mb_updated = r_patch.json()["mailbox"]
    assert mb_updated["address"] == new_addr
    assert mb_updated["forward_to_emails"] == multi_recipients
    assert mb_updated["forward_to_email"] == ws_env["cm1_email"]

    # GET /mailbox exposes effective_forward_to_emails with both Case Managers
    r_list = requests.get(f"{API}/case-workspace/{case_id}/mailbox", headers=_hdr(ws_env["tokens"]["head"]))
    assert r_list.status_code == 200
    mb_listed = next(m for m in r_list.json()["mailboxes"] if m["id"] == mb_id)
    assert mb_listed["address"] == new_addr
    assert mb_listed["effective_forward_to_emails"] == multi_recipients

    # Inbound ImmiAccount email delivered to the updated @case.leamss.com address forwards to BOTH Case Managers
    raw_mime_multi = (
        f"From: Department of Home Affairs <noreply@homeaffairs.gov.au>\r\n"
        f"To: cases@case.leamss.com\r\n"
        f"Delivered-To: {new_addr}\r\n"
        f"Subject: ImmiAccount Multi-CM Forwarding Verification\r\n"
        f"Message-ID: <immi-ws-{ws_env['tag']}-multi@homeaffairs.gov.au>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        f"Full government email body delivered to all assigned Case Managers.\r\n"
    ).encode("utf-8")

    r_in = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": base64.b64encode(raw_mime_multi).decode("ascii"), "test_bypass": True},
    )
    assert r_in.status_code == 200, r_in.text
    res = r_in.json()["result"]
    assert res["case_id"] == case_id
    assert res["matched_by"] == "exact_address"
    assert res["cm_forwarding"]["target_emails"] == multi_recipients
    assert res["cm_forwarding"]["delivered_count"] == 2
    assert res["cm_forwarding"]["failed_recipients"] == []
    assert res["cm_forwarding"]["status"] in ("sent", "simulated")

    # Verify GET /emails records forwarded_to_cm_emails with both Case Managers
    r_emails = requests.get(f"{API}/case-workspace/{case_id}/emails", headers=_hdr(ws_env["tokens"]["cm1"]))
    assert r_emails.status_code == 200
    multi_email_doc = next(
        (e for e in r_emails.json()["emails"] if e.get("subject") == "ImmiAccount Multi-CM Forwarding Verification"),
        None,
    )
    assert multi_email_doc is not None
    assert multi_email_doc.get("forwarded_to_cm_emails") == multi_recipients
    assert multi_email_doc.get("forwarded_to_cm_status") in ("sent", "simulated")


def test_amazon_ses_config_vault_encryption_and_sns_subscription_confirmation(ws_env):
    """Amazon SES config is strictly Admin & Case Head only, encrypts AWS Secret Key in Vault, validates region, and handles SNS confirmation."""
    test_aws_secret = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYTESTSECRETKEY"

    # Case Manager, Coordinator, and Client MUST be blocked (403) from viewing/editing SES config or syncing
    for forbidden in ("cm1", "coord", "client"):
        assert requests.get(f"{API}/case-mailbox/ses-config", headers=_hdr(ws_env["tokens"][forbidden])).status_code == 403
        assert requests.put(
            f"{API}/case-mailbox/ses-config",
            json={"case_domain": "cases.leamss.com", "aws_region": "ap-southeast-2", "s3_bucket": "leamss-test"},
            headers=_hdr(ws_env["tokens"][forbidden]),
        ).status_code == 403
        assert requests.post(f"{API}/case-mailbox/ses-sync", headers=_hdr(ws_env["tokens"][forbidden])).status_code == 403

    # Region without SES Inbound Receiving (e.g. ap-south-1) must be rejected with helpful 400 error
    r_bad_region = requests.put(
        f"{API}/case-mailbox/ses-config",
        json={"case_domain": "cases.leamss.com", "aws_region": "ap-south-1", "s3_bucket": "leamss-test"},
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_bad_region.status_code == 400

    # Admin saves valid Amazon SES config -> secret encrypted in Vault, never returned in API or plaintext MongoDB
    r_save = requests.put(
        f"{API}/case-mailbox/ses-config",
        json={
            "provider": "amazon_ses",
            "case_domain": "cases.leamss.com",
            "aws_region": "ap-southeast-2",
            "s3_bucket": "leamss-case-emails-ap-southeast-2",
            "s3_prefix": "inbound/",
            "aws_access_key_id": "AKIATESTLEAMSS000001",
            "aws_secret_access_key": test_aws_secret,
            "ses_configuration_set": "leamss-case-mailbox",
            "sync_enabled": True,
            "default_forward_enabled": True,
        },
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_save.status_code == 200, r_save.text
    cfg = r_save.json()["config"]
    assert cfg["provider"] == "amazon_ses"
    assert cfg["case_domain"] == "cases.leamss.com"
    assert cfg["aws_region"] == "ap-southeast-2"
    assert cfg["inbound_mx_endpoint"] == "inbound-smtp.ap-southeast-2.amazonaws.com"
    assert cfg["has_aws_secret"] is True
    assert "aws_secret_access_key_encrypted" not in cfg
    assert test_aws_secret not in r_save.text

    # Case Head can read SES config safely with zero secret exposure
    r_head = requests.get(f"{API}/case-mailbox/ses-config", headers=_hdr(ws_env["tokens"]["head"]))
    assert r_head.status_code == 200
    assert r_head.json()["has_aws_secret"] is True
    assert test_aws_secret not in r_head.text

    # Raw MongoDB document has ONLY encrypted secret, never plaintext
    raw_ses = ws_env["mdb"].case_mailbox_workspace_config.find_one({"id": "primary_amazon_ses_config"})
    assert raw_ses is not None
    assert raw_ses.get("aws_secret_access_key_encrypted")
    assert test_aws_secret not in str(raw_ses)

    # AWS SNS SubscriptionConfirmation webhook is handled cleanly without crashing
    r_sns = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={
            "Type": "SubscriptionConfirmation",
            "TopicArn": "arn:aws:sns:ap-southeast-2:123456789012:leamss-case-emails-topic",
            "SubscribeURL": "https://example.invalid/not-aws",
        },
    )
    assert r_sns.status_code == 200, r_sns.text
    assert r_sns.json()["type"] == "SubscriptionConfirmation"
    assert r_sns.json()["confirmed"] is False


def test_amazon_workmail_config_password_encryption_and_admin_webmail_reveal(ws_env):
    """Amazon WorkMail config & per-client standalone mailbox passwords are Vault-encrypted and strictly Admin/Case Head only."""
    case_id = ws_env["case_id"]
    mb_id = ws_env["mailbox_id"]
    test_wm_secret = "WorkMailAwsSecretKeyTest1234567890"
    test_client_pwd = "PanuWorkMail#2026!"

    # Case Manager, Coordinator, and Client blocked (403) from WorkMail config & sync
    for forbidden in ("cm1", "coord", "client"):
        assert requests.get(f"{API}/case-mailbox/workmail-config", headers=_hdr(ws_env["tokens"][forbidden])).status_code == 403
        assert requests.put(
            f"{API}/case-mailbox/workmail-config",
            json={"case_domain": "cases.leamss.com", "aws_region": "eu-west-1"},
            headers=_hdr(ws_env["tokens"][forbidden]),
        ).status_code == 403
        assert requests.post(f"{API}/case-mailbox/workmail-sync", headers=_hdr(ws_env["tokens"][forbidden])).status_code == 403

    # Region without AWS WorkMail (e.g. ap-south-1 or ap-southeast-2) rejected cleanly with 400
    r_bad_reg = requests.put(
        f"{API}/case-mailbox/workmail-config",
        json={"case_domain": "cases.leamss.com", "aws_region": "ap-southeast-2"},
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_bad_reg.status_code == 400

    # Admin saves valid Amazon WorkMail config (eu-west-1)
    r_wm = requests.put(
        f"{API}/case-mailbox/workmail-config",
        json={
            "provider": "amazon_workmail",
            "case_domain": "cases.leamss.com",
            "aws_region": "eu-west-1",
            "organization_id": "m-testorg1234567890",
            "webmail_url": "https://leamss.awsapps.com/mail",
            "aws_access_key_id": "AKIATESTWORKMAIL001",
            "aws_secret_access_key": test_wm_secret,
            "sync_enabled": True,
            "default_forward_enabled": True,
        },
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_wm.status_code == 200, r_wm.text
    wm_cfg = r_wm.json()["config"]
    assert wm_cfg["provider"] == "amazon_workmail"
    assert wm_cfg["imap_host"] == "imap.mail.eu-west-1.awsapps.com"
    assert wm_cfg["smtp_host"] == "smtp.mail.eu-west-1.awsapps.com"
    assert wm_cfg["webmail_url"] == "https://leamss.awsapps.com/mail"
    assert wm_cfg["has_aws_secret"] is True
    assert test_wm_secret not in r_wm.text

    # Admin sets a standalone WorkMail password on the client's mailbox -> encrypted in Vault, NEVER exposed on GET /mailbox
    r_patch = requests.patch(
        f"{API}/case-workspace/{case_id}/mailbox/{mb_id}",
        json={"mailbox_password": test_client_pwd},
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_patch.status_code == 200, r_patch.text
    assert r_patch.json()["mailbox"]["has_mailbox_password"] is True
    assert test_client_pwd not in r_patch.text
    assert "mailbox_password_encrypted" not in r_patch.text

    # Raw MongoDB document has ONLY encrypted password, zero plaintext
    raw_mb = ws_env["mdb"].case_mailboxes.find_one({"id": mb_id})
    assert raw_mb is not None
    assert raw_mb.get("mailbox_password_encrypted")
    assert test_client_pwd not in str(raw_mb)

    # GET /mailbox never leaks plaintext or ciphertext to anyone (including CM)
    r_list = requests.get(f"{API}/case-workspace/{case_id}/mailbox", headers=_hdr(ws_env["tokens"]["cm1"]))
    assert r_list.status_code == 200
    assert test_client_pwd not in r_list.text
    assert "mailbox_password_encrypted" not in r_list.text

    # Case Manager, Coordinator, and Client MUST be blocked (403) from revealing client webmail password
    for forbidden in ("cm1", "cm2", "coord", "client"):
        r_forb = requests.post(
            f"{API}/case-workspace/{case_id}/mailbox/{mb_id}/reveal-webmail-credentials",
            json={"reason": "Unauthorized attempt"},
            headers=_hdr(ws_env["tokens"][forbidden]),
        )
        assert r_forb.status_code == 403, f"Expected 403 for {forbidden}, got {r_forb.status_code}"

    # Admin & Case Head CAN reveal Chrome webmail login credentials with audit trail
    r_rev = requests.post(
        f"{API}/case-workspace/{case_id}/mailbox/{mb_id}/reveal-webmail-credentials",
        json={"reason": "Admin Chrome WorkMail login test"},
        headers=_hdr(ws_env["tokens"]["head"]),
    )
    assert r_rev.status_code == 200, r_rev.text
    creds = r_rev.json()["credentials"]
    assert creds["password"] == test_client_pwd
    assert creds["webmail_url"] == "https://leamss.awsapps.com/mail"
    assert creds["imap_host"] == "imap.mail.eu-west-1.awsapps.com"
    assert creds["smtp_host"] == "smtp.mail.eu-west-1.awsapps.com"

    # Confirm immutable audit record was written (without logging password!)
    audit_doc = ws_env["mdb"].case_email_audit.find_one({"case_id": case_id, "action": "mailbox.webmail_credentials_revealed"})
    assert audit_doc is not None
    assert test_client_pwd not in str(audit_doc)


def test_standalone_webmail_login_isolation_inbox_and_send(ws_env):
    """Standalone Chrome Webmail (/api/webmail/*) authenticates via Vault-encrypted password,
    enforces strict derived-key JWT isolation from LEAMSS staff APIs, reads inbox/OTP codes, and sends replies.
    """
    case_id = ws_env["case_id"]
    # Clear dummy SES test credentials left by earlier test in this module so send uses local simulator
    ws_env["mdb"].case_mailbox_workspace_config.delete_one({"id": "primary_amazon_ses_config"})
    mb_id = ws_env["mdb"].case_mailboxes.find_one({"case_id": case_id})["id"]
    mb_addr = ws_env["mdb"].case_mailboxes.find_one({"id": mb_id})["address"]
    wm_pwd = "StandaloneWebmail!8899"

    # Set standalone webmail password via Admin PATCH
    r_patch = requests.patch(
        f"{API}/case-workspace/{case_id}/mailbox/{mb_id}",
        json={"mailbox_password": wm_pwd},
        headers=_hdr(ws_env["tokens"]["admin"]),
    )
    assert r_patch.status_code == 200, r_patch.text

    # Wrong password MUST return 401
    r_bad = requests.post(
        f"{API}/webmail/login",
        json={"email": mb_addr, "password": "WrongPassword999!"},
    )
    assert r_bad.status_code == 401

    # Valid email + password returns isolated webmail JWT
    r_login = requests.post(
        f"{API}/webmail/login",
        json={"email": mb_addr, "password": wm_pwd},
    )
    assert r_login.status_code == 200, r_login.text
    wm_token = r_login.json()["access_token"]
    assert r_login.json()["mailbox"]["address"] == mb_addr

    wm_hdr = {"Authorization": f"Bearer {wm_token}"}

    # Cross-surface isolation: webmail JWT MUST be rejected (401) by staff endpoints!
    assert requests.get(f"{API}/case-mailbox/ses-config", headers=wm_hdr).status_code == 401
    assert requests.get(f"{API}/auth/me", headers=wm_hdr).status_code == 401

    # Ingest a real government OTP inbound email to this mailbox
    raw_mime = (
        f"From: noreply@homeaffairs.gov.au\r\n"
        f"To: {mb_addr}\r\n"
        f"Subject: ImmiAccount Verification Code\r\n"
        f"Message-ID: <webmail-otp-{uuid.uuid4().hex}@homeaffairs.gov.au>\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        f"Your ImmiAccount security verification code is 749205. It expires in 10 minutes.\r\n"
    )
    r_in = requests.post(
        f"{API}/case-mailbox/webhook/inbound",
        json={"raw_mime_base64": base64.b64encode(raw_mime.encode("utf-8")).decode("ascii"), "test_bypass": True},
    )
    assert r_in.status_code == 200, r_in.text
    ingested_id = r_in.json()["result"]["id"]

    # /webmail/me & /webmail/messages return the inbox message
    r_me = requests.get(f"{API}/webmail/me", headers=wm_hdr)
    assert r_me.status_code == 200, r_me.text
    assert r_me.json()["mailbox"]["address"] == mb_addr
    assert r_me.json()["folder_counts"]["inbox"] >= 1

    r_msgs = requests.get(f"{API}/webmail/messages?folder=inbox", headers=wm_hdr)
    assert r_msgs.status_code == 200, r_msgs.text
    ids = [m["id"] for m in r_msgs.json()["messages"]]
    assert ingested_id in ids

    # Opening the message decrypts body & shows detected OTP code
    r_detail = requests.get(f"{API}/webmail/messages/{ingested_id}", headers=wm_hdr)
    assert r_detail.status_code == 200, r_detail.text
    detail = r_detail.json()
    assert "749205" in (detail.get("body_text") or "")
    assert (detail.get("detected_code") or {}).get("code") == "749205"

    # Cross-mailbox isolation: cannot read a non-existent or foreign email ID
    assert requests.get(f"{API}/webmail/messages/foreign-email-id-999", headers=wm_hdr).status_code == 404

    # Sending an email from standalone webmail dispatches and files into Sent folder
    r_send = requests.post(
        f"{API}/webmail/send",
        json={
            "to": ["officer@homeaffairs.gov.au"],
            "cc": [],
            "subject": "Re: ImmiAccount Verification Code",
            "body_text": "Thank you, verification received.",
            "reply_to_message_id": ingested_id,
        },
        headers=wm_hdr,
    )
    assert r_send.status_code == 200, r_send.text
    sent_id = r_send.json()["id"]

    r_sent = requests.get(f"{API}/webmail/messages?folder=sent", headers=wm_hdr)
    assert r_sent.status_code == 200, r_sent.text
    assert sent_id in [m["id"] for m in r_sent.json()["messages"]]

    r_thread = requests.get(f"{API}/webmail/messages/{ingested_id}", headers=wm_hdr)
    assert r_thread.status_code == 200
    thread_ids = [t["id"] for t in (r_thread.json().get("thread_messages") or [])]
    assert ingested_id in thread_ids and sent_id in thread_ids

    # 1. Admin & Case Head Client Mailboxes Directory RBAC + zero password leak
    for forbidden in ("cm1", "cm2", "coord", "client"):
        assert requests.get(f"{API}/case-mailbox/directory", headers=_hdr(ws_env["tokens"][forbidden])).status_code == 403
    r_dir = requests.get(f"{API}/case-mailbox/directory", headers=_hdr(ws_env["tokens"]["admin"]))
    assert r_dir.status_code == 200, r_dir.text
    dir_data = r_dir.json()
    assert dir_data["total_count"] >= 1
    assert wm_pwd not in r_dir.text
    assert "mailbox_password_encrypted" not in r_dir.text
    assert any(row["address"] == mb_addr and row["has_mailbox_password"] is True for row in dir_data["mailboxes"])

    # 2. Star, Mark Unread, Move to Trash & Restore
    r_star = requests.patch(f"{API}/webmail/messages/{ingested_id}", json={"is_starred": True}, headers=wm_hdr)
    assert r_star.status_code == 200
    assert ingested_id in [m["id"] for m in requests.get(f"{API}/webmail/messages?folder=starred", headers=wm_hdr).json()["messages"]]

    r_trash = requests.patch(f"{API}/webmail/messages/{ingested_id}", json={"trashed": True}, headers=wm_hdr)
    assert r_trash.status_code == 200
    assert ingested_id in [m["id"] for m in requests.get(f"{API}/webmail/messages?folder=trash", headers=wm_hdr).json()["messages"]]
    assert requests.patch(f"{API}/webmail/messages/{ingested_id}", json={"trashed": False}, headers=wm_hdr).status_code == 200

    # 3. Draft save -> update -> send with Bcc, Rich HTML & Attachment -> draft deleted
    r_draft = requests.post(
        f"{API}/webmail/drafts",
        json={"to": ["officer@homeaffairs.gov.au"], "subject": "Draft Visa Docs", "body_text": "Initial draft"},
        headers=wm_hdr,
    )
    assert r_draft.status_code == 200, r_draft.text
    draft_id = r_draft.json()["id"]
    assert draft_id in [m["id"] for m in requests.get(f"{API}/webmail/messages?folder=drafts", headers=wm_hdr).json()["messages"]]

    # Dangerous .exe attachment MUST be rejected (400)
    r_exe = requests.post(
        f"{API}/webmail/send",
        json={
            "to": ["officer@homeaffairs.gov.au"],
            "subject": "Bad attachment",
            "body_html": "<p>Test</p>",
            "attachments": [{"filename": "malware.exe", "content_type": "application/octet-stream", "content_base64": base64.b64encode(b"MZ").decode("ascii")}],
        },
        headers=wm_hdr,
    )
    assert r_exe.status_code == 400

    # Valid send with Bcc, HTML signature, PDF-style attachment & draft cleanup
    sample_att_bytes = b"%PDF-1.4\n%LEAMSS test attachment\n"
    r_send2 = requests.post(
        f"{API}/webmail/send",
        json={
            "to": ["officer@homeaffairs.gov.au"],
            "cc": ["pooja.ghatkar@leamss.com"],
            "bcc": ["audit@leamss.com"],
            "subject": "SkillSelect Passport Copy",
            "body_text": "Please find attached passport copy.",
            "body_html": "<div><strong>Please find attached passport copy.</strong></div>",
            "draft_id": draft_id,
            "attachments": [
                {
                    "filename": "passport.pdf",
                    "content_type": "application/pdf",
                    "content_base64": base64.b64encode(sample_att_bytes).decode("ascii"),
                }
            ],
        },
        headers=wm_hdr,
    )
    assert r_send2.status_code == 200, r_send2.text
    sent2_id = r_send2.json()["id"]
    assert r_send2.json()["attachment_count"] == 1
    assert draft_id not in [m["id"] for m in requests.get(f"{API}/webmail/messages?folder=drafts", headers=wm_hdr).json()["messages"]]

    # Detail shows rich HTML & downloadable attachment
    r_det2 = requests.get(f"{API}/webmail/messages/{sent2_id}", headers=wm_hdr)
    assert r_det2.status_code == 200
    det2 = r_det2.json()
    assert "<strong>Please find attached passport copy.</strong>" in (det2.get("body_html") or "")
    assert len(det2["attachments"]) == 1
    assert det2["attachments"][0]["can_download"] is True
    att_dl = requests.get(f"{API}/webmail/messages/{sent2_id}/attachments/{det2['attachments'][0]['id']}", headers=wm_hdr)
    assert att_dl.status_code == 200
    assert att_dl.content == sample_att_bytes


def test_ses_s3_root_fallback_and_sandbox_smtp_forward_fallback(monkeypatch):
    """Verify S3 sync discovers root-level SES objects when s3_prefix='inbound/' and forwarding falls back to gmail_dwd/SMTP if SES rejects."""
    import asyncio
    from unittest.mock import AsyncMock, MagicMock, patch
    from services import case_mailbox_service as svc_mod
    from services.case_mailbox_service import CaseMailboxService

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "development")

    # 1. Mock S3 bucket returning empty for 'inbound/' prefix, and a real message at root (Delimiter='/')
    fake_s3 = MagicMock()

    def _list_objects_v2(**kwargs):
        if kwargs.get("Prefix") == "inbound/":
            return {"Contents": []}
        if kwargs.get("Delimiter") == "/":
            return {
                "Contents": [
                    {"Key": "AMAZON_SES_SETUP_NOTIFICATION", "LastModified": datetime.now(timezone.utc)},
                    {"Key": "root-ses-msg-001", "LastModified": datetime.now(timezone.utc)},
                ]
            }
        return {"Contents": []}

    fake_s3.list_objects_v2.side_effect = _list_objects_v2
    raw_test_mime = (
        b"From: Gov Portal <noreply@homeaffairs.gov.au>\r\n"
        b"To: panu@cases.leamss.com\r\n"
        b"Subject: Root Delivery Check\r\n"
        b"Message-ID: <root-check-001@homeaffairs.gov.au>\r\n\r\n"
        b"Hello from portal.\r\n"
    )

    fake_col = MagicMock()
    fake_col.find_one = AsyncMock(return_value=None)
    fake_col.update_one = AsyncMock(return_value=None)
    fake_col.insert_one = AsyncMock(return_value=None)

    class _FakeDB:
        def __getitem__(self, _name):
            return fake_col

    monkeypatch.setattr(svc_mod, "db", _FakeDB())

    async def _run_sync_test():
        with patch.object(
            CaseMailboxService,
            "get_ses_config",
            new=AsyncMock(
                return_value={
                    "configured": True,
                    "aws_region": "eu-west-1",
                    "s3_bucket": "leamss-case-emails-test",
                    "s3_prefix": "inbound/",
                    "aws_access_key_id": "AKIATEST",
                    "aws_secret_access_key_encrypted": "enc",
                }
            ),
        ), patch.object(
            CaseMailboxService,
            "_build_boto3_client_from_cfg",
            return_value=fake_s3,
        ), patch.object(
            CaseMailboxService,
            "fetch_s3_raw_mime",
            new=AsyncMock(return_value=raw_test_mime),
        ), patch.object(
            CaseMailboxService,
            "process_inbound_email",
            new=AsyncMock(return_value={"id": "e1", "matched_by": "exact_address", "cm_forwarding": {"status": "sent"}}),
        ) as proc_mock, patch.object(
            CaseMailboxService,
            "_log_audit",
            new=AsyncMock(return_value=None),
        ):
            res = await CaseMailboxService.sync_from_amazon_ses_s3(actor_id="test", limit=10)
            assert res["ingested"] == 1
            assert res["fetched"] == 1
            assert proc_mock.await_args.kwargs["raw_s3_key"] == "root-ses-msg-001"

    asyncio.run(_run_sync_test())

    # 2. Verify Case Manager forwarding falls back to gmail_dwd.send when SES send_email raises MessageRejected
    fake_ses_client = MagicMock()
    fake_ses_client.send_email.side_effect = RuntimeError("MessageRejected: Email address is not verified")

    mb_col = MagicMock()
    mb_col.find_one = AsyncMock(
        return_value={
            "id": "mb-1",
            "case_id": "case-1",
            "address": "panu@cases.leamss.com",
            "forwarding_enabled": True,
            "forward_to_emails": ["manager@leamss.com"],
        }
    )
    emails_col = MagicMock()
    emails_col.update_one = AsyncMock(return_value=None)
    ws_col = MagicMock()
    ws_col.find_one = AsyncMock(return_value=None)
    ws_col.insert_one = AsyncMock(return_value=None)

    class _FakeForwardDB:
        def __getitem__(self, name):
            if name == svc_mod.MAILBOXES_COL:
                return mb_col
            if name == svc_mod.EMAILS_COL:
                return emails_col
            return ws_col

    monkeypatch.setattr(svc_mod, "db", _FakeForwardDB())
    for k in ("GMAIL_EMAIL", "SMTP_USER", "GMAIL_APP_PASSWORD", "SMTP_PASS", "SMTP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)

    async def _run_fwd_test():
        with patch.object(
            CaseMailboxService,
            "get_workmail_config",
            new=AsyncMock(return_value={"configured": False}),
        ), patch.object(
            CaseMailboxService,
            "get_ses_config",
            new=AsyncMock(
                return_value={
                    "configured": True,
                    "case_domain": "cases.leamss.com",
                    "aws_secret_access_key_encrypted": "enc-secret",
                    "default_forward_to_emails": ["tech@leamss.com"],
                }
            ),
        ), patch.object(
            CaseMailboxService,
            "_build_boto3_client_from_cfg",
            return_value=fake_ses_client,
        ), patch("core.gmail_dwd.send", new=AsyncMock(return_value=None)) as dwd_send_mock:
            fwd_res = await CaseMailboxService._forward_inbound_to_case_manager(
                email_id="email-1",
                case_id="case-1",
                mailbox_id="mb-1",
                case_doc={"case_number": "LEAMSS-2026-0041", "client_name": "Panu"},
                parsed={"from_address": "pgmodel29@gmail.com", "subject": "Ttt", "body_text": "Hi", "body_html": "", "attachments": []},
                scanned_attachments=[],
                category="correspondence",
                sns_envelope={"source": "amazon_ses_s3", "live_forward": True},
            )
            assert fwd_res["status"] == "sent"
            assert fwd_res["target_emails"] == ["manager@leamss.com", "tech@leamss.com"]
            assert dwd_send_mock.await_count == 2
            called_rcpts = [c.kwargs["recipient"] for c in dwd_send_mock.await_args_list]
            assert called_rcpts == ["manager@leamss.com", "tech@leamss.com"]

    asyncio.run(_run_fwd_test())
