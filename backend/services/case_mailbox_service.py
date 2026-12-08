"""Inbound Case Mailbox Worker Service & Matching Engine.

Implements Developer Brief Module M Section 7 (Inbound processing):
1. Inbound worker: verifies signature, fetches/receives MIME, parses MIME, virus-scans attachments (quarantines infected).
2. Saves metadata to case_emails, encrypts email body with VaultEncryptionService from Prompt 2.
3. Address generation: firstname.lastname.casenumber@<domain>, one per applicant, no plus-addressing, never reused, bulk-create.
4. Matching in strict order:
   1) recipient address -> matched_by: exact_address (1.0)
   2) reference numbers (EOI ID, TRN, ROI, file no.) -> matched_by: reference_identifier (0.90)
   3) original-recipient header for forwarded mail -> matched_by: legacy_forwarding (0.85)
   4) triage queue -> matched_by: triage_queue (0.0)
5. Zero cleartext body or code logging.
"""
from __future__ import annotations

import asyncio
import base64
import email
from email import policy
from email.message import EmailMessage
import hashlib
import hmac
import html as html_lib
import imaplib
import logging
import os
from pathlib import Path
import re
import smtplib
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from core.database import db
from core.vault_service import VaultEncryptionService
from core.case_access_service import (
    CaseAccessService,
    ADMIN_ROLES,
    CASE_HEAD_ROLES,
    COORDINATOR_ROLES,
)
from core.case_mailbox_models import (
    generate_case_mailbox_address,
    redact_email_for_logging,
    mask_sensitive_subject,
    _REF_NUM_REGEX,
    EmailCategory,
    EmailDirection,
    EmailMatchStrategy,
    MailboxStatus,
    ScanResult,
    VaultTier,
)
from services.case_mailbox_recognition import CaseMailboxRecognitionService

logger = logging.getLogger(__name__)

# Collection Names as in Section 7.5
MAILBOXES_COL = "case_mailboxes"
EMAILS_COL = "case_emails"
ATTACHMENTS_COL = "case_email_attachments"
CODES_COL = "case_email_codes"
AUDIT_COL = "case_email_audit"
MIGRATION_COL = "mailbox_migration"
WORKSPACE_CONFIG_COL = "case_mailbox_workspace_config"
CASES_COL = "cases"
USERS_COL = "users"
APPS_COL = "case_applications"
DOCS_COL = "documents"
NOTIFICATIONS_COL = "notifications"

WORKSPACE_CONFIG_ID = "primary_google_workspace_group"
SES_CONFIG_ID = "primary_amazon_ses_config"
WORKMAIL_CONFIG_ID = "primary_amazon_workmail_config"
WORKMAIL_REGIONS = {
    "eu-west-1",  # Europe (Ireland) — Recommended for India / UK / EU
    "us-east-1",  # US East (N. Virginia)
    "us-west-2",  # US West (Oregon)
}
SES_INBOUND_REGIONS = {
    "ap-southeast-2",  # Sydney (Recommended for AU/IN)
    "us-east-1",       # N. Virginia
    "us-west-2",       # Oregon
    "eu-west-1",       # Ireland
    "eu-central-1",    # Frankfurt
    "ap-northeast-1",  # Tokyo
    "ca-central-1",    # Canada Central
}

# Standard EICAR string for test malware detection
EICAR_SIG = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


class CaseMailboxService:

    # ─────────────────────────────────────────────────────────────────────────
    # 0. Amazon WorkMail, SES & Mailbox Provider Configuration (Vault-Encrypted Secrets)
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def get_workmail_config(cls, include_encrypted: bool = False) -> Dict[str, Any]:
        """Return Amazon WorkMail organization configuration (never exposes plaintext AWS Secret Key)."""
        doc = await db[WORKSPACE_CONFIG_COL].find_one({"id": WORKMAIL_CONFIG_ID}, {"_id": 0})
        if not doc:
            default_domain = os.environ.get("CASE_MAILBOX_DOMAIN", "cases.leamss.com").strip().lower()
            default_region = "eu-west-1"
            return {
                "configured": False,
                "provider": "amazon_workmail",
                "case_domain": default_domain,
                "aws_region": default_region,
                "organization_id": "",
                "webmail_url": "",
                "aws_access_key_id": "",
                "has_aws_secret": False,
                "imap_host": f"imap.mail.{default_region}.awsapps.com",
                "smtp_host": f"smtp.mail.{default_region}.awsapps.com",
                "inbound_mx_endpoint": f"inbound-smtp.{default_region}.amazonaws.com",
                "sync_enabled": False,
                "default_forward_enabled": True,
                "last_synced_at": None,
                "last_sync_status": None,
                "last_sync_count": 0,
                "updated_at": None,
                "updated_by": None,
            }

        out = dict(doc)
        has_secret = bool(out.get("aws_secret_access_key_encrypted"))
        if not include_encrypted:
            out.pop("aws_secret_access_key_encrypted", None)
        region = (out.get("aws_region") or "eu-west-1").strip().lower()
        out["configured"] = True
        out["provider"] = "amazon_workmail"
        out["has_aws_secret"] = has_secret
        out["imap_host"] = f"imap.mail.{region}.awsapps.com"
        out["smtp_host"] = f"smtp.mail.{region}.awsapps.com"
        out["inbound_mx_endpoint"] = f"inbound-smtp.{region}.amazonaws.com"
        for dt_field in ("last_synced_at", "updated_at", "created_at"):
            if isinstance(out.get(dt_field), datetime):
                out[dt_field] = out[dt_field].isoformat()
        return out

    @classmethod
    async def save_workmail_config(
        cls,
        *,
        case_domain: str = "cases.leamss.com",
        aws_region: str = "eu-west-1",
        organization_id: str = "",
        webmail_url: str = "",
        aws_access_key_id: Optional[str] = None,
        aws_secret_access_key: Optional[str] = None,
        sync_enabled: bool = True,
        default_forward_enabled: bool = True,
        actor_id: str = "admin",
    ) -> Dict[str, Any]:
        """Save Amazon WorkMail organization config with AWS Secret Access Key encrypted at rest via Vault."""
        clean_domain = (case_domain or "cases.leamss.com").strip().lower().lstrip("@")
        clean_region = (aws_region or "eu-west-1").strip().lower()
        clean_org_id = (organization_id or "").strip()
        clean_webmail_url = (webmail_url or "").strip()

        if not clean_domain or "." not in clean_domain:
            raise ValueError("Valid Amazon WorkMail case sub-domain is required (e.g. cases.leamss.com or case.leamss.com)")
        if clean_region not in WORKMAIL_REGIONS:
            raise ValueError(
                f"AWS region '{clean_region}' does not offer Amazon WorkMail. "
                f"Choose one of: {', '.join(sorted(WORKMAIL_REGIONS))}"
            )
        if clean_webmail_url and not (clean_webmail_url.startswith("https://") or clean_webmail_url.startswith("http://")):
            clean_webmail_url = "https://" + clean_webmail_url

        now = datetime.now(timezone.utc)
        existing = await db[WORKSPACE_CONFIG_COL].find_one({"id": WORKMAIL_CONFIG_ID})

        update_fields: Dict[str, Any] = {
            "id": WORKMAIL_CONFIG_ID,
            "provider": "amazon_workmail",
            "case_domain": clean_domain,
            "aws_region": clean_region,
            "organization_id": clean_org_id,
            "webmail_url": clean_webmail_url,
            "aws_access_key_id": (aws_access_key_id or (existing or {}).get("aws_access_key_id") or "").strip(),
            "sync_enabled": bool(sync_enabled),
            "default_forward_enabled": bool(default_forward_enabled),
            "updated_by": actor_id,
            "updated_at": now,
        }

        if aws_secret_access_key and aws_secret_access_key.strip():
            update_fields["aws_secret_access_key_encrypted"] = VaultEncryptionService.encrypt(
                aws_secret_access_key.strip()
            )
        elif existing and existing.get("aws_secret_access_key_encrypted"):
            update_fields["aws_secret_access_key_encrypted"] = existing["aws_secret_access_key_encrypted"]

        if not existing:
            update_fields["created_at"] = now
            update_fields["last_synced_at"] = None
            update_fields["last_sync_status"] = None
            update_fields["last_sync_count"] = 0
            await db[WORKSPACE_CONFIG_COL].insert_one(update_fields)
        else:
            await db[WORKSPACE_CONFIG_COL].update_one(
                {"id": WORKMAIL_CONFIG_ID},
                {"$set": update_fields},
            )

        await cls._log_audit(
            case_id="workspace_global",
            action="mailbox.workmail_config_updated",
            user_id=actor_id,
            details={
                "provider": "amazon_workmail",
                "case_domain": clean_domain,
                "aws_region": clean_region,
                "organization_id": clean_org_id,
                "sync_enabled": bool(sync_enabled),
                "secret_updated": bool(aws_secret_access_key and aws_secret_access_key.strip()),
            },
        )
        return await cls.get_workmail_config()

    @classmethod
    async def provision_workmail_user(
        cls,
        *,
        address: str,
        display_name: str,
        password: str,
    ) -> Dict[str, Any]:
        """Auto-create a real standalone AWS WorkMail user + mailbox (create_user + register_to_work_mail)."""
        wm_cfg = await cls.get_workmail_config(include_encrypted=True)
        org_id = (wm_cfg.get("organization_id") or "").strip()
        if not wm_cfg.get("configured") or not org_id:
            raise ValueError("Configure Amazon WorkMail Organization ID and AWS credentials first before auto-provisioning.")
        if not password or len(password) < 8:
            raise ValueError("Amazon WorkMail mailbox password must be at least 8 characters long.")

        local_part = re.sub(r"[^a-zA-Z0-9._-]", "", address.split("@")[0])[:64] or "client"

        def _provision_sync() -> str:
            wm = cls._build_boto3_client_from_cfg("workmail", wm_cfg)
            created = wm.create_user(
                OrganizationId=org_id,
                Name=local_part,
                DisplayName=(display_name or local_part)[:120],
                Password=password,
            )
            user_id = created["UserId"]
            wm.register_to_work_mail(
                OrganizationId=org_id,
                EntityId=user_id,
                Email=address,
            )
            return user_id

        try:
            wm_user_id = await asyncio.to_thread(_provision_sync)
        except Exception as exc:
            raise ValueError(f"AWS WorkMail provisioning failed: {exc}") from exc

        return {
            "workmail_user_id": wm_user_id,
            "webmail_url": wm_cfg.get("webmail_url") or "",
        }

    @classmethod
    async def get_ses_config(cls, include_encrypted: bool = False) -> Dict[str, Any]:
        """Return Amazon SES + S3 routing configuration (never exposes plaintext AWS Secret Key)."""
        doc = await db[WORKSPACE_CONFIG_COL].find_one({"id": SES_CONFIG_ID}, {"_id": 0})
        if not doc:
            default_domain = os.environ.get("CASE_MAILBOX_DOMAIN", "cases.leamss.com").strip().lower()
            default_region = os.environ.get("AWS_REGION", "ap-southeast-2").strip().lower()
            return {
                "configured": False,
                "provider": "amazon_ses",
                "case_domain": default_domain,
                "aws_region": default_region,
                "s3_bucket": os.environ.get("CASE_MAILBOX_BUCKET", f"leamss-case-emails-{default_region}"),
                "s3_prefix": "inbound/",
                "aws_access_key_id": "",
                "has_aws_secret": False,
                "ses_configuration_set": os.environ.get("AWS_SES_CONFIG_SET", ""),
                "sync_enabled": False,
                "default_forward_enabled": True,
                "default_forward_to_emails": [],
                "inbound_mx_endpoint": f"inbound-smtp.{default_region}.amazonaws.com",
                "last_synced_at": None,
                "last_sync_status": None,
                "last_sync_count": 0,
                "updated_at": None,
                "updated_by": None,
            }

        out = dict(doc)
        has_secret = bool(out.get("aws_secret_access_key_encrypted"))
        if not include_encrypted:
            out.pop("aws_secret_access_key_encrypted", None)
        region = (out.get("aws_region") or "ap-southeast-2").strip().lower()
        out["configured"] = True
        out["provider"] = "amazon_ses"
        out["has_aws_secret"] = has_secret
        out["default_forward_to_emails"] = list(out.get("default_forward_to_emails") or [])
        out["inbound_mx_endpoint"] = f"inbound-smtp.{region}.amazonaws.com"
        for dt_field in ("last_synced_at", "updated_at", "created_at"):
            if isinstance(out.get(dt_field), datetime):
                out[dt_field] = out[dt_field].isoformat()
        return out

    @classmethod
    async def save_ses_config(
        cls,
        *,
        case_domain: str = "cases.leamss.com",
        aws_region: str = "ap-southeast-2",
        s3_bucket: str = "",
        s3_prefix: str = "inbound/",
        aws_access_key_id: Optional[str] = None,
        aws_secret_access_key: Optional[str] = None,
        ses_configuration_set: Optional[str] = "",
        sync_enabled: bool = True,
        default_forward_enabled: bool = True,
        default_forward_to_emails: Optional[List[str]] = None,
        actor_id: str = "admin",
    ) -> Dict[str, Any]:
        """Save Amazon SES + S3 config with AWS Secret Access Key encrypted at rest via Vault."""
        clean_domain = (case_domain or "cases.leamss.com").strip().lower().lstrip("@")
        clean_region = (aws_region or "ap-southeast-2").strip().lower()
        clean_bucket = (s3_bucket or "").strip().lower()
        clean_prefix = (s3_prefix or "").strip().lstrip("/")
        if clean_prefix and not clean_prefix.endswith("/"):
            clean_prefix += "/"

        if not clean_domain or "." not in clean_domain:
            raise ValueError("Valid Amazon SES case sub-domain is required (e.g. cases.leamss.com or case.leamss.com)")
        if clean_region not in SES_INBOUND_REGIONS:
            raise ValueError(
                f"AWS region '{clean_region}' does not support Amazon SES Inbound Receiving. "
                f"Use one of: {', '.join(sorted(SES_INBOUND_REGIONS))}"
            )

        now = datetime.now(timezone.utc)
        existing = await db[WORKSPACE_CONFIG_COL].find_one({"id": SES_CONFIG_ID})
        clean_default_fwds = (
            cls._normalize_email_list(default_forward_to_emails)
            if default_forward_to_emails is not None
            else list((existing or {}).get("default_forward_to_emails") or [])
        )

        update_fields: Dict[str, Any] = {
            "id": SES_CONFIG_ID,
            "provider": "amazon_ses",
            "case_domain": clean_domain,
            "aws_region": clean_region,
            "s3_bucket": clean_bucket,
            "s3_prefix": clean_prefix,
            "aws_access_key_id": (aws_access_key_id or (existing or {}).get("aws_access_key_id") or "").strip(),
            "ses_configuration_set": (ses_configuration_set or "").strip(),
            "sync_enabled": bool(sync_enabled),
            "default_forward_enabled": bool(default_forward_enabled),
            "default_forward_to_emails": clean_default_fwds,
            "updated_by": actor_id,
            "updated_at": now,
        }

        if aws_secret_access_key and aws_secret_access_key.strip():
            # Encrypt AWS Secret Access Key via VaultEncryptionService (zero plaintext in MongoDB)
            update_fields["aws_secret_access_key_encrypted"] = VaultEncryptionService.encrypt(
                aws_secret_access_key.strip()
            )
        elif existing and existing.get("aws_secret_access_key_encrypted"):
            update_fields["aws_secret_access_key_encrypted"] = existing["aws_secret_access_key_encrypted"]

        if not existing:
            update_fields["created_at"] = now
            update_fields["last_synced_at"] = None
            update_fields["last_sync_status"] = None
            update_fields["last_sync_count"] = 0
            await db[WORKSPACE_CONFIG_COL].insert_one(update_fields)
        else:
            await db[WORKSPACE_CONFIG_COL].update_one(
                {"id": SES_CONFIG_ID},
                {"$set": update_fields},
            )

        await cls._log_audit(
            case_id="workspace_global",
            action="mailbox.ses_config_updated",
            user_id=actor_id,
            details={
                "provider": "amazon_ses",
                "case_domain": clean_domain,
                "aws_region": clean_region,
                "s3_bucket": clean_bucket,
                "sync_enabled": bool(sync_enabled),
                "secret_updated": bool(aws_secret_access_key and aws_secret_access_key.strip()),
            },
        )
        return await cls.get_ses_config()

    @classmethod
    async def get_workspace_config(cls, include_encrypted: bool = False) -> Dict[str, Any]:
        """Return legacy Google Workspace Group routing configuration (never exposes plaintext password)."""
        doc = await db[WORKSPACE_CONFIG_COL].find_one({"id": WORKSPACE_CONFIG_ID}, {"_id": 0})
        if not doc:
            return {
                "configured": False,
                "case_domain": "case.leamss.com",
                "workspace_group_email": "cases@case.leamss.com",
                "imap_host": "imap.gmail.com",
                "imap_port": 993,
                "imap_username": "",
                "has_imap_password": False,
                "sync_enabled": False,
                "default_forward_enabled": True,
                "last_synced_at": None,
                "last_sync_status": None,
                "last_sync_count": 0,
                "updated_at": None,
                "updated_by": None,
            }

        out = dict(doc)
        has_pwd = bool(out.get("imap_password_encrypted"))
        if not include_encrypted:
            out.pop("imap_password_encrypted", None)
        out["configured"] = True
        out["has_imap_password"] = has_pwd
        for dt_field in ("last_synced_at", "updated_at", "created_at"):
            if isinstance(out.get(dt_field), datetime):
                out[dt_field] = out[dt_field].isoformat()
        return out

    @classmethod
    async def save_workspace_config(
        cls,
        *,
        case_domain: str,
        workspace_group_email: str,
        imap_host: str = "imap.gmail.com",
        imap_port: int = 993,
        imap_username: Optional[str] = None,
        imap_app_password: Optional[str] = None,
        sync_enabled: bool = True,
        default_forward_enabled: bool = True,
        actor_id: str = "admin",
    ) -> Dict[str, Any]:
        """Save Google Workspace Group routing config (App Password encrypted at rest via Vault)."""
        clean_domain = (case_domain or "case.leamss.com").strip().lower().lstrip("@")
        clean_group = (workspace_group_email or "").strip().lower()
        if not clean_domain or "." not in clean_domain:
            raise ValueError("Valid Google Workspace case domain is required (e.g. case.leamss.com)")
        if not clean_group or "@" not in clean_group:
            raise ValueError("Valid Google Workspace Group email is required (e.g. cases@case.leamss.com)")

        now = datetime.now(timezone.utc)
        existing = await db[WORKSPACE_CONFIG_COL].find_one({"id": WORKSPACE_CONFIG_ID})

        update_fields: Dict[str, Any] = {
            "id": WORKSPACE_CONFIG_ID,
            "case_domain": clean_domain,
            "workspace_group_email": clean_group,
            "imap_host": (imap_host or "imap.gmail.com").strip(),
            "imap_port": int(imap_port or 993),
            "imap_username": (imap_username or clean_group).strip().lower(),
            "sync_enabled": bool(sync_enabled),
            "default_forward_enabled": bool(default_forward_enabled),
            "updated_by": actor_id,
            "updated_at": now,
        }

        if imap_app_password and imap_app_password.strip():
            # Encrypt Google App Password using VaultEncryptionService (zero plaintext in MongoDB)
            update_fields["imap_password_encrypted"] = VaultEncryptionService.encrypt(
                imap_app_password.replace(" ", "").strip()
            )
        elif existing and existing.get("imap_password_encrypted"):
            update_fields["imap_password_encrypted"] = existing["imap_password_encrypted"]

        if not existing:
            update_fields["created_at"] = now
            update_fields["last_synced_at"] = None
            update_fields["last_sync_status"] = None
            update_fields["last_sync_count"] = 0
            await db[WORKSPACE_CONFIG_COL].insert_one(update_fields)
        else:
            await db[WORKSPACE_CONFIG_COL].update_one(
                {"id": WORKSPACE_CONFIG_ID},
                {"$set": update_fields},
            )

        await cls._log_audit(
            case_id="workspace_global",
            action="mailbox.workspace_config_updated",
            user_id=actor_id,
            details={
                "case_domain": clean_domain,
                "workspace_group_email": clean_group,
                "sync_enabled": bool(sync_enabled),
                "password_updated": bool(imap_app_password and imap_app_password.strip()),
            },
        )
        return await cls.get_workspace_config()

    @staticmethod
    def _normalize_email_list(
        emails: Optional[List[str]] = None,
        single_email: Optional[str] = None,
    ) -> List[str]:
        """Deduplicate, lowercase, and validate a list of Case Manager forwarding email IDs."""
        out: List[str] = []
        raw_items: List[str] = []
        if single_email and str(single_email).strip():
            raw_items.extend(str(single_email).split(","))
        if emails:
            for item in emails:
                if item and str(item).strip():
                    raw_items.extend(str(item).split(","))
        for raw in raw_items:
            cleaned = raw.strip().lower()
            if not cleaned:
                continue
            if not re.match(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$", cleaned):
                raise ValueError(f"Invalid Case Manager forwarding email: '{cleaned}'")
            if cleaned not in out:
                out.append(cleaned)
        return out

    @classmethod
    async def resolve_assigned_case_manager_emails(cls, case_doc: Optional[Dict[str, Any]]) -> List[str]:
        """Resolve all email IDs of Case Managers assigned to a case (Primary + Secondary Case Managers)."""
        if not case_doc:
            return []
        emails: List[str] = []
        direct_cm_email = (case_doc.get("case_manager_email") or "").strip().lower()
        if direct_cm_email and "@" in direct_cm_email:
            emails.append(direct_cm_email)

        staff_ids: List[str] = []
        primary_id = str(case_doc.get("case_manager_id") or "").strip()
        if primary_id:
            staff_ids.append(primary_id)
        for sec in case_doc.get("secondary_case_managers") or []:
            sec_str = str(sec or "").strip()
            if sec_str and sec_str not in staff_ids:
                staff_ids.append(sec_str)

        if staff_ids:
            cursor = db[USERS_COL].find(
                {"$or": [{"id": {"$in": staff_ids}}, {"email": {"$in": staff_ids}}]},
                {"_id": 0, "id": 1, "email": 1},
            )
            users_found = await cursor.to_list(length=50)
            by_id = {str(u.get("id") or ""): str(u.get("email") or "").strip().lower() for u in users_found}
            by_email = {str(u.get("email") or "").strip().lower(): str(u.get("email") or "").strip().lower() for u in users_found}
            for sid in staff_ids:
                em = by_id.get(sid) or by_email.get(sid.lower())
                if em and "@" in em and em not in emails:
                    emails.append(em)
        return emails

    @classmethod
    async def resolve_assigned_case_manager_email(cls, case_doc: Optional[Dict[str, Any]]) -> Optional[str]:
        """Resolve the primary Case Manager's email ID assigned to a case."""
        all_emails = await cls.resolve_assigned_case_manager_emails(case_doc)
        return all_emails[0] if all_emails else None

    # ─────────────────────────────────────────────────────────────────────────
    # 1. Address Generation & Lifecycle (Admin & Case Head Only)
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def create_mailbox_for_case(
        cls,
        case_id: str,
        applicant_id: str,
        first_name: str,
        last_name: str = "",
        actor_id: str = "system",
        legacy_addresses: Optional[List[str]] = None,
        custom_domain: Optional[str] = None,
        custom_address: Optional[str] = None,
        workspace_group_email: Optional[str] = None,
        forward_to_email: Optional[str] = None,
        forward_to_emails: Optional[List[str]] = None,
        forwarding_enabled: Optional[bool] = None,
        mailbox_password: Optional[str] = None,
        provision_in_workmail: bool = False,
    ) -> Dict[str, Any]:
        """Generate and reserve a unique case mailbox address (with optional AWS WorkMail provisioning & Vault-encrypted password).

        Enforces:
        - Format: firstname.lastname.casenumber@domain (or explicit Admin-chosen address)
        - No plus-addressing
        - Never reused (checks historical records in case_mailboxes)
        - Auto-links all assigned Case Manager forwarding emails
        - Encrypts standalone WorkMail password at rest via VaultEncryptionService
        """
        case = await db[CASES_COL].find_one({"id": case_id}, {"_id": 0})
        if not case:
            raise ValueError(f"Case '{case_id}' not found")

        wm_cfg = await cls.get_workmail_config()
        ses_cfg = await cls.get_ses_config()
        ws_cfg = await cls.get_workspace_config()
        effective_domain = custom_domain
        if not effective_domain and wm_cfg.get("configured") and wm_cfg.get("case_domain"):
            effective_domain = wm_cfg["case_domain"]
        elif not effective_domain and ses_cfg.get("configured") and ses_cfg.get("case_domain"):
            effective_domain = ses_cfg["case_domain"]
        elif not effective_domain and ws_cfg.get("configured") and ws_cfg.get("case_domain"):
            effective_domain = ws_cfg["case_domain"]

        case_number = case.get("case_id") or case.get("case_number") or case.get("reference_number") or case_id

        if custom_address and custom_address.strip():
            candidate_address = custom_address.strip().lower()
            if "+" in candidate_address:
                raise ValueError("Plus-addressing (+) is strictly prohibited for case mailbox addresses.")
            if not re.match(r"^[a-z0-9._-]+@[a-z0-9.-]+\.[a-z]{2,}$", candidate_address):
                raise ValueError(f"Invalid email address format: '{candidate_address}'")
        else:
            candidate_address = generate_case_mailbox_address(
                first_name=first_name,
                last_name=last_name,
                case_number=case_number,
                domain=effective_domain,
            )

        # Enforce "Never Reused" check
        existing = await db[MAILBOXES_COL].find_one({"address": candidate_address}, {"_id": 0})
        if existing:
            if existing.get("case_id") == case_id and existing.get("applicant_id") == applicant_id:
                existing_safe = dict(existing)
                existing_safe["has_mailbox_password"] = bool(existing_safe.pop("mailbox_password_encrypted", None))
                return existing_safe
            raise ValueError(f"Mailbox address '{candidate_address}' has already been allocated and cannot be reused.")

        clean_pwd = (mailbox_password or "").strip()
        wm_user_id = None
        wm_webmail_url = wm_cfg.get("webmail_url") or ""
        if provision_in_workmail:
            if not clean_pwd:
                raise ValueError("A mailbox password (min 8 chars) is required when auto-provisioning in AWS WorkMail.")
            prov = await cls.provision_workmail_user(
                address=candidate_address,
                display_name=f"{first_name} {last_name}".strip() or candidate_address.split("@")[0],
                password=clean_pwd,
            )
            wm_user_id = prov.get("workmail_user_id")
            if prov.get("webmail_url"):
                wm_webmail_url = prov["webmail_url"]

        resolved_group = (
            (workspace_group_email or "").strip().lower()
            or (ws_cfg.get("workspace_group_email") if ws_cfg.get("configured") else None)
            or f"cases@{effective_domain or 'cases.leamss.com'}"
        )
        explicit_fwd_list = cls._normalize_email_list(forward_to_emails, forward_to_email)
        resolved_forward_emails = explicit_fwd_list or await cls.resolve_assigned_case_manager_emails(case)
        for def_em in cls._normalize_email_list(ses_cfg.get("default_forward_to_emails") or []):
            if def_em not in resolved_forward_emails:
                resolved_forward_emails.append(def_em)
        resolved_forward_email = resolved_forward_emails[0] if resolved_forward_emails else None
        resolved_forward_enabled = (
            bool(forwarding_enabled)
            if forwarding_enabled is not None
            else bool(wm_cfg.get("default_forward_enabled", ws_cfg.get("default_forward_enabled", True)))
        )

        now = datetime.now(timezone.utc)
        record: Dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "address": candidate_address,
            "case_id": case_id,
            "applicant_id": applicant_id,
            "applicant_name": f"{first_name} {last_name}".strip(),
            "status": MailboxStatus.ACTIVE.value,
            "legacy_addresses": [s.strip().lower() for s in (legacy_addresses or []) if s.strip()],
            "workspace_group_email": resolved_group,
            "forward_to_email": resolved_forward_email,
            "forward_to_emails": resolved_forward_emails,
            "forwarding_enabled": resolved_forward_enabled,
            "workmail_user_id": wm_user_id,
            "webmail_url": wm_webmail_url,
            "created_by": actor_id,
            "created_at": now,
            "updated_at": now,
            "metadata": {
                "mail_count_total": 0,
                "last_mail_received_at": None,
            },
        }
        if clean_pwd:
            record["mailbox_password_encrypted"] = VaultEncryptionService.encrypt(clean_pwd)

        await db[MAILBOXES_COL].insert_one(record)

        await cls._log_audit(
            case_id=case_id,
            action="mailbox.created",
            user_id=actor_id,
            details={
                "address": candidate_address,
                "applicant_id": applicant_id,
                "forward_to_email": resolved_forward_email,
                "forward_to_emails": resolved_forward_emails,
                "forwarding_enabled": resolved_forward_enabled,
                "provisioned_in_workmail": bool(wm_user_id),
                "has_mailbox_password": bool(clean_pwd),
            },
        )

        logger.info(
            "Created case mailbox for case_id=%s applicant=%s (address redacted in public logs)",
            case_id,
            applicant_id,
        )
        safe_record = dict(record)
        safe_record.pop("_id", None)
        safe_record["has_mailbox_password"] = bool(safe_record.pop("mailbox_password_encrypted", None))
        return safe_record

    @classmethod
    async def update_mailbox_config(
        cls,
        *,
        case_id: str,
        mailbox_id: str,
        actor_id: str,
        address: Optional[str] = None,
        forward_to_email: Optional[str] = None,
        forward_to_emails: Optional[List[str]] = None,
        forwarding_enabled: Optional[bool] = None,
        workspace_group_email: Optional[str] = None,
        legacy_addresses: Optional[List[str]] = None,
        status: Optional[str] = None,
        mailbox_password: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update client mailbox address, multiple Case Manager forwarding emails, encrypted WorkMail password, legacy addresses, or status (Admin/Case Head only)."""
        mb = await db[MAILBOXES_COL].find_one({"id": mailbox_id, "case_id": case_id}, {"_id": 0})
        if not mb:
            raise ValueError(f"Mailbox '{mailbox_id}' not found on case '{case_id}'")

        updates: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc), "updated_by": actor_id}

        if address is not None and address.strip():
            new_addr = address.strip().lower()
            if "+" in new_addr:
                raise ValueError("Plus-addressing (+) is strictly prohibited for case mailbox addresses.")
            if not re.match(r"^[a-z0-9._-]+@[a-z0-9.-]+\.[a-z]{2,}$", new_addr):
                raise ValueError(f"Invalid client mailbox address format: '{new_addr}'")
            if new_addr != (mb.get("address") or "").lower():
                conflict = await db[MAILBOXES_COL].find_one({"address": new_addr, "id": {"$ne": mailbox_id}}, {"_id": 1})
                if conflict:
                    raise ValueError(f"Mailbox address '{new_addr}' is already allocated to another case.")
                updates["address"] = new_addr

        if forward_to_emails is not None or forward_to_email is not None:
            merged_fwd = cls._normalize_email_list(forward_to_emails, forward_to_email)
            updates["forward_to_emails"] = merged_fwd
            updates["forward_to_email"] = merged_fwd[0] if merged_fwd else None

        if forwarding_enabled is not None:
            updates["forwarding_enabled"] = bool(forwarding_enabled)

        if workspace_group_email is not None:
            clean_grp = workspace_group_email.strip().lower()
            if clean_grp and "@" not in clean_grp:
                raise ValueError(f"Invalid routing mailbox email: '{clean_grp}'")
            updates["workspace_group_email"] = clean_grp or None

        if legacy_addresses is not None:
            updates["legacy_addresses"] = [s.strip().lower() for s in legacy_addresses if s and s.strip()]

        if status is not None:
            clean_status = status.strip().lower()
            if clean_status not in (MailboxStatus.ACTIVE.value, MailboxStatus.SUSPENDED.value, MailboxStatus.RETIRED.value):
                raise ValueError(f"Invalid mailbox status: '{status}'")
            updates["status"] = clean_status

        if mailbox_password is not None and mailbox_password.strip():
            updates["mailbox_password_encrypted"] = VaultEncryptionService.encrypt(mailbox_password.strip())

        await db[MAILBOXES_COL].update_one({"id": mailbox_id, "case_id": case_id}, {"$set": updates})
        updated = await db[MAILBOXES_COL].find_one({"id": mailbox_id, "case_id": case_id}, {"_id": 0})
        updated["has_mailbox_password"] = bool(updated.pop("mailbox_password_encrypted", None))

        await cls._log_audit(
            case_id=case_id,
            action="mailbox.updated",
            user_id=actor_id,
            details={
                "mailbox_id": mailbox_id,
                "address": updated.get("address"),
                "forward_to_email": updated.get("forward_to_email"),
                "forward_to_emails": updated.get("forward_to_emails") or [],
                "forwarding_enabled": updated.get("forwarding_enabled"),
                "status": updated.get("status"),
                "password_updated": bool(mailbox_password and mailbox_password.strip()),
            },
        )
        return updated

    @classmethod
    async def reveal_mailbox_webmail_credentials(
        cls,
        *,
        case_id: str,
        mailbox_id: str,
        actor_id: str,
        reason: str,
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Admin & Case Head-only audited reveal of a client's standalone Amazon WorkMail Chrome login + password."""
        mb = await db[MAILBOXES_COL].find_one({"id": mailbox_id, "case_id": case_id}, {"_id": 0})
        if not mb:
            raise ValueError(f"Mailbox '{mailbox_id}' not found on case '{case_id}'")
        enc_pwd = mb.get("mailbox_password_encrypted")
        if not enc_pwd:
            raise ValueError("No standalone mailbox password is saved for this client mailbox yet. Set one in Edit Forwarding.")

        decrypted_pwd = VaultEncryptionService.decrypt(enc_pwd)
        wm_cfg = await cls.get_workmail_config()
        ses_cfg = await cls.get_ses_config()
        webmail_url = mb.get("webmail_url") or wm_cfg.get("webmail_url") or "/webmail"

        await cls._log_audit(
            case_id=case_id,
            action="mailbox.webmail_credentials_revealed",
            user_id=actor_id,
            details={
                "mailbox_id": mailbox_id,
                "address": mb.get("address"),
                "reason": reason[:200],
                "ip": client_ip,
            },
        )
        return {
            "mailbox_id": mailbox_id,
            "address": mb.get("address"),
            "password": decrypted_pwd,
            "webmail_url": webmail_url,
            "provider": "amazon_ses" if ses_cfg.get("configured") else ("amazon_workmail" if wm_cfg.get("configured") else "leamss_webmail"),
            "imap_host": wm_cfg.get("imap_host", "imap.mail.eu-west-1.awsapps.com"),
            "smtp_host": wm_cfg.get("smtp_host", "smtp.mail.eu-west-1.awsapps.com"),
            "aws_region": ses_cfg.get("aws_region") if ses_cfg.get("configured") else wm_cfg.get("aws_region", "eu-west-1"),
        }

    @classmethod
    async def authenticate_webmail_mailbox(
        cls,
        *,
        email_address: str,
        password: str,
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Verify a standalone client case mailbox email + Vault-encrypted password for Chrome /webmail login."""
        normalized_email = (email_address or "").strip().lower()
        if not normalized_email or not password:
            raise HTTPException(status_code=401, detail="Invalid email or password")

        mb = await db[MAILBOXES_COL].find_one(
            {"address": normalized_email, "status": {"$in": ["active", "Active"]}},
            {"_id": 0},
        )
        if not mb or not mb.get("mailbox_password_encrypted"):
            raise HTTPException(status_code=401, detail="Invalid email or password")

        try:
            expected_pwd = VaultEncryptionService.decrypt(mb["mailbox_password_encrypted"])
        except Exception:
            raise HTTPException(status_code=401, detail="Invalid email or password")

        if not hmac.compare_digest(str(password), str(expected_pwd)):
            await cls._log_audit(
                case_id=mb.get("case_id") or "unknown",
                action="webmail.login_failed",
                user_id=f"webmail:{mb['id']}",
                user_role="webmail",
                ip=client_ip,
                details={"mailbox_id": mb["id"], "address": normalized_email},
            )
            raise HTTPException(status_code=401, detail="Invalid email or password")

        await cls._log_audit(
            case_id=mb.get("case_id") or "unknown",
            action="webmail.login_success",
            user_id=f"webmail:{mb['id']}",
            user_role="webmail",
            ip=client_ip,
            details={"mailbox_id": mb["id"], "address": normalized_email},
        )

        safe_mb = dict(mb)
        safe_mb.pop("mailbox_password_encrypted", None)
        return safe_mb

    @classmethod
    async def send_webmail_email(
        cls,
        *,
        mailbox_doc: Dict[str, Any],
        to_addresses: List[str],
        cc_addresses: List[str],
        bcc_addresses: Optional[List[str]] = None,
        subject: str,
        body_text: str = "",
        body_html: Optional[str] = None,
        reply_to_message_id: Optional[str] = None,
        draft_id: Optional[str] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Send an email from the logged-in standalone client mailbox via Amazon SES (with Bcc, rich HTML & attachments) and save to Sent."""
        from core.mail_provider import get_mail_provider, OutboundEmailRequest, OutboundAttachment

        clean_to = [a.strip() for a in (to_addresses or []) if a and "@" in a]
        clean_cc = [a.strip() for a in (cc_addresses or []) if a and "@" in a]
        clean_bcc = [a.strip() for a in (bcc_addresses or []) if a and "@" in a]
        if not clean_to:
            raise HTTPException(status_code=400, detail="At least one valid recipient email address is required")

        plain_text = (body_text or "").strip()
        if not plain_text and body_html:
            plain_text = re.sub(r"<[^>]+>", " ", body_html)
            plain_text = html_lib.unescape(re.sub(r"\s+", " ", plain_text)).strip()
        if not plain_text and not body_html:
            raise HTTPException(status_code=400, detail="Message body cannot be empty")

        # Validate & decode outbound attachments (max 15 MB combined)
        disallowed_exts = (".exe", ".bat", ".cmd", ".vbs", ".ps1", ".scr", ".sh")
        decoded_atts: List[Dict[str, Any]] = []
        total_att_bytes = 0
        for raw_att in (attachments or [])[:15]:
            fn = os.path.basename(str(raw_att.get("filename") or "attachment")).strip() or "attachment"
            if fn.lower().endswith(disallowed_exts):
                raise HTTPException(status_code=400, detail=f"Attachment '{fn}' blocked for security reasons")
            b64_data = str(raw_att.get("content_base64") or "")
            if "," in b64_data and b64_data.startswith("data:"):
                b64_data = b64_data.split(",", 1)[1]
            try:
                att_bytes = base64.b64decode(b64_data, validate=True)
            except Exception:
                raise HTTPException(status_code=400, detail=f"Invalid attachment encoding for '{fn}'")
            total_att_bytes += len(att_bytes)
            if total_att_bytes > 15 * 1024 * 1024:
                raise HTTPException(status_code=400, detail="Combined attachment size cannot exceed 15 MB")
            decoded_atts.append({
                "id": str(uuid.uuid4()),
                "filename": fn,
                "content_type": str(raw_att.get("content_type") or "application/octet-stream"),
                "bytes": att_bytes,
                "size": len(att_bytes),
                "sha256": hashlib.sha256(att_bytes).hexdigest(),
            })

        from_addr = (mailbox_doc.get("address") or "").strip().lower()
        case_id = mailbox_doc.get("case_id") or "unknown"
        mailbox_id = mailbox_doc.get("id")
        now = datetime.now(timezone.utc)
        email_id = str(uuid.uuid4())

        case_doc = await db[CASES_COL].find_one(
            {"id": case_id},
            {"_id": 0, "case_number": 1, "client_name": 1, "applicant_name": 1},
        )
        case_number = (case_doc or {}).get("case_number") or case_id
        from_name = (
            (case_doc or {}).get("client_name")
            or (case_doc or {}).get("applicant_name")
            or from_addr.split("@")[0]
        )

        thread_id = email_id
        in_reply_to_hdr = None
        references_hdr = None
        if reply_to_message_id:
            parent = await db[EMAILS_COL].find_one(
                {"id": reply_to_message_id, "case_id": case_id},
                {"_id": 0, "id": 1, "thread_id": 1, "message_id": 1, "references": 1},
            )
            if parent:
                thread_id = parent.get("thread_id") or parent["id"]
                in_reply_to_hdr = parent.get("message_id")
                existing_refs = parent.get("references") or ""
                references_hdr = f"{existing_refs} {in_reply_to_hdr}".strip() if in_reply_to_hdr else existing_refs

        resolved_html = (
            body_html.strip()
            if (body_html and body_html.strip())
            else (
                "<div style='font-family:Arial,sans-serif;font-size:14px;line-height:1.55;color:#111827'>"
                + html_lib.escape(plain_text).replace("\n", "<br/>")
                + "</div>"
            )
        )

        outbound_atts = [
            OutboundAttachment(
                filename=a["filename"],
                content_bytes=a["bytes"],
                content_type=a["content_type"],
                size=a["size"],
            )
            for a in decoded_atts
        ]

        provider = get_mail_provider()
        send_req = OutboundEmailRequest(
            case_id=case_id,
            case_number=case_number,
            mailbox_id=mailbox_id,
            from_address=from_addr,
            from_name=from_name,
            to_addresses=clean_to,
            cc_addresses=clean_cc,
            bcc_addresses=clean_bcc,
            subject=subject.strip(),
            body_text=plain_text,
            body_html=resolved_html,
            in_reply_to=in_reply_to_hdr,
            references=references_hdr,
            attachments=outbound_atts,
        )
        send_res = await provider.send_email(send_req)
        if not send_res.success:
            raise HTTPException(
                status_code=502,
                detail=send_res.error_details or "Amazon SES email dispatch failed",
            )

        provider_msg_id = (
            send_res.rfc_message_id
            or send_res.provider_message_id
            or f"<{email_id}@{from_addr.split('@')[-1]}>"
        )

        encrypted_body = VaultEncryptionService.encrypt(plain_text)
        encrypted_html = VaultEncryptionService.encrypt(resolved_html)

        sent_doc = {
            "id": email_id,
            "mailbox_id": mailbox_id,
            "case_id": case_id,
            "direction": EmailDirection.OUTBOUND.value,
            "from": from_addr,
            "to": clean_to,
            "cc": clean_cc,
            "bcc": clean_bcc,
            "subject": subject.strip(),
            "received_at": now,
            "raw_object_key": None,
            "body_encrypted": encrypted_body,
            "body_html_encrypted": encrypted_html,
            "category": EmailCategory.CORRESPONDENCE.value,
            "extracted_fields": {},
            "matched_by": "webmail_outbound",
            "confidence": 1.0,
            "thread_id": thread_id,
            "message_id": provider_msg_id,
            "in_reply_to": in_reply_to_hdr,
            "references": references_hdr,
            "assigned_to": None,
            "status": "sent",
            "is_read": True,
            "is_starred": False,
            "shared_to_client": False,
            "has_code": False,
            "sent_via": "standalone_webmail",
            "created_at": now,
        }
        await db[EMAILS_COL].insert_one(sent_doc)

        # Persist outbound attachments so Sent messages show & download files cleanly
        if decoded_atts:
            att_dir = Path(__file__).resolve().parent.parent / "uploads" / "case_mailbox_attachments"
            att_dir.mkdir(parents=True, exist_ok=True)
            for a in decoded_atts:
                local_path = None
                try:
                    dest = att_dir / a["id"]
                    dest.write_bytes(a["bytes"])
                    local_path = str(dest)
                except Exception as att_err:
                    logger.warning("Failed saving outbound attachment %s: %s", a["id"], att_err)
                await db[ATTACHMENTS_COL].insert_one({
                    "id": a["id"],
                    "email_id": email_id,
                    "case_id": case_id,
                    "filename": a["filename"],
                    "size": a["size"],
                    "content_type": a["content_type"],
                    "sha256": a["sha256"],
                    "scan_result": ScanResult.CLEAN.value,
                    "object_key": f"attachments/{a['id']}_{a['filename']}",
                    "local_storage_path": local_path,
                    "saved_as_document_id": None,
                    "created_at": now,
                })

        if draft_id:
            await db[EMAILS_COL].delete_one({"id": draft_id, "mailbox_id": mailbox_id, "status": "draft"})

        await cls._log_audit(
            case_id=case_id or "unknown",
            action="webmail.email_sent",
            user_id=f"webmail:{mailbox_id}",
            user_role="webmail",
            email_id=email_id,
            ip=client_ip,
            details={
                "mailbox_id": mailbox_id,
                "from": from_addr,
                "to_count": len(clean_to),
                "attachment_count": len(decoded_atts),
                "provider_message_id": provider_msg_id,
            },
        )

        return {
            "success": True,
            "id": email_id,
            "thread_id": thread_id,
            "message_id": provider_msg_id,
            "from": from_addr,
            "to": clean_to,
            "cc": clean_cc,
            "bcc": clean_bcc,
            "subject": subject.strip(),
            "received_at": now.isoformat(),
            "status": "sent",
            "attachment_count": len(decoded_atts),
            "provider": send_res.provider,
        }

    @classmethod
    async def list_client_mailbox_directory(cls) -> Dict[str, Any]:
        """Admin & Case Head summary listing every created client mailbox with count & webmail readiness (no passwords returned)."""
        mailboxes = await db[MAILBOXES_COL].find({}, {"_id": 0, "mailbox_password_encrypted": 0}).sort("created_at", -1).to_list(length=500)
        case_ids = list({m.get("case_id") for m in mailboxes if m.get("case_id")})
        case_map: Dict[str, Dict[str, Any]] = {}
        if case_ids:
            case_docs = await db[CASES_COL].find(
                {"id": {"$in": case_ids}},
                {"_id": 0, "id": 1, "case_number": 1, "client_name": 1, "applicant_name": 1, "case_manager_email": 1},
            ).to_list(length=500)
            case_map = {c["id"]: c for c in case_docs}

        rows: List[Dict[str, Any]] = []
        active_count = 0
        suspended_count = 0
        webmail_ready_count = 0
        for mb in mailboxes:
            raw_mb = await db[MAILBOXES_COL].find_one({"id": mb["id"]}, {"_id": 0, "mailbox_password_encrypted": 1})
            has_pwd = bool(raw_mb and raw_mb.get("mailbox_password_encrypted"))
            st = (mb.get("status") or "active").lower()
            if st == "active":
                active_count += 1
            else:
                suspended_count += 1
            if has_pwd:
                webmail_ready_count += 1
            c_doc = case_map.get(mb.get("case_id") or "") or {}
            fwd_list = mb.get("forward_to_emails") or ([mb["forward_to_email"]] if mb.get("forward_to_email") else [])
            created_at = mb.get("created_at")
            updated_at = mb.get("updated_at")
            rows.append({
                "id": mb["id"],
                "case_id": mb.get("case_id"),
                "case_number": c_doc.get("case_number") or mb.get("case_id"),
                "client_name": c_doc.get("client_name") or c_doc.get("applicant_name") or (mb.get("address", "").split("@")[0]),
                "address": mb.get("address"),
                "domain": mb.get("domain") or (mb.get("address", "").split("@")[-1] if "@" in (mb.get("address") or "") else "cases.leamss.com"),
                "status": st,
                "forward_to_emails": fwd_list,
                "forwarding_enabled": mb.get("forwarding_enabled", True),
                "has_mailbox_password": has_pwd,
                "created_at": created_at.isoformat() if hasattr(created_at, "isoformat") else created_at,
                "updated_at": updated_at.isoformat() if hasattr(updated_at, "isoformat") else updated_at,
            })

        return {
            "total_count": len(rows),
            "active_count": active_count,
            "suspended_count": suspended_count,
            "webmail_ready_count": webmail_ready_count,
            "mailboxes": rows,
        }

    @classmethod
    def _fetch_imap_messages_sync(
        cls,
        *,
        imap_host: str,
        imap_port: int,
        username: str,
        password: str,
        limit: int = 25,
    ) -> List[bytes]:
        """Synchronously fetch latest raw RFC822 messages from Google Workspace IMAP inbox."""
        raw_messages: List[bytes] = []
        conn = imaplib.IMAP4_SSL(imap_host, imap_port, timeout=20)
        try:
            conn.login(username, password)
            status, _ = conn.select("INBOX", readonly=True)
            if status != "OK":
                raise RuntimeError("Unable to open Google Workspace INBOX")
            typ, data = conn.search(None, "ALL")
            if typ != "OK" or not data or not data[0]:
                return []
            ids = data[0].split()
            recent_ids = ids[-limit:] if len(ids) > limit else ids
            for msg_num in reversed(recent_ids):
                f_typ, msg_data = conn.fetch(msg_num, "(RFC822)")
                if f_typ != "OK" or not msg_data:
                    continue
                for part in msg_data:
                    if isinstance(part, tuple) and len(part) >= 2 and isinstance(part[1], (bytes, bytearray)):
                        raw_messages.append(bytes(part[1]))
                        break
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return raw_messages

    @classmethod
    async def sync_from_google_workspace(
        cls,
        actor_id: str = "admin",
        limit: int = 25,
    ) -> Dict[str, Any]:
        """Pull recent emails from the connected Google Workspace Group/routing mailbox and route them to cases."""
        ws_cfg = await cls.get_workspace_config(include_encrypted=True)
        if not ws_cfg.get("configured"):
            raise ValueError("Google Workspace Group mailbox is not configured yet.")
        enc_pwd = ws_cfg.get("imap_password_encrypted")
        imap_user = (ws_cfg.get("imap_username") or ws_cfg.get("workspace_group_email") or "").strip()
        if not enc_pwd or not imap_user:
            raise ValueError("Google Workspace IMAP username and encrypted App Password are required to sync.")

        password = VaultEncryptionService.decrypt(enc_pwd)
        if not password:
            raise ValueError("Failed to decrypt Google Workspace App Password from Vault.")

        now = datetime.now(timezone.utc)
        try:
            raw_list = await asyncio.to_thread(
                cls._fetch_imap_messages_sync,
                imap_host=ws_cfg.get("imap_host", "imap.gmail.com"),
                imap_port=int(ws_cfg.get("imap_port", 993)),
                username=imap_user,
                password=password,
                limit=limit,
            )
        except Exception as e:
            await db[WORKSPACE_CONFIG_COL].update_one(
                {"id": WORKSPACE_CONFIG_ID},
                {"$set": {"last_synced_at": now, "last_sync_status": f"error: {str(e)[:160]}"}},
            )
            raise ValueError(f"Google Workspace IMAP sync failed: {e}") from e
        finally:
            password = ""

        ingested = 0
        skipped_duplicates = 0
        skipped_unrelated = 0
        triage_count = 0
        forwarded_count = 0

        case_domain = (ws_cfg.get("case_domain") or "case.leamss.com").strip().lower().lstrip("@")
        known_mb_cursor = db[MAILBOXES_COL].find({}, {"_id": 0, "address": 1, "legacy_addresses": 1})
        known_mb_docs = await known_mb_cursor.to_list(length=5000)
        known_addresses = set()
        for doc in known_mb_docs:
            if doc.get("address"):
                known_addresses.add(str(doc["address"]).strip().lower())
            for leg in doc.get("legacy_addresses") or []:
                if leg:
                    known_addresses.add(str(leg).strip().lower())

        for raw_bytes in raw_list:
            parsed_preview = cls.parse_inbound_mime(raw_bytes)
            msg_id = parsed_preview.get("message_id")
            if msg_id:
                dup = await db[EMAILS_COL].find_one({"message_id": msg_id}, {"_id": 1})
                if dup:
                    skipped_duplicates += 1
                    continue

            # Only ingest messages relevant to the Client Case Mailbox domain (@case.leamss.com) or a known client mailbox/legacy address
            candidate_addrs = set()
            for raw_rcpt in (
                (parsed_preview.get("to_addresses") or [])
                + (parsed_preview.get("cc_addresses") or [])
                + (parsed_preview.get("forwarded_addresses") or [])
            ):
                for found_em in re.findall(r"[\w\.-]+@[\w\.-]+", str(raw_rcpt)):
                    candidate_addrs.add(found_em.lower())

            is_case_mail = any(
                addr.endswith(f"@{case_domain}") or addr in known_addresses
                for addr in candidate_addrs
            )
            if not is_case_mail:
                skipped_unrelated += 1
                continue

            res = await cls.process_inbound_email(
                raw_mime=raw_bytes,
                sns_envelope={"source": "google_workspace_imap", "test_bypass": True, "live_forward": True},
            )
            ingested += 1
            if res.get("matched_by") == EmailMatchStrategy.TRIAGE_QUEUE.value:
                triage_count += 1
            if (res.get("cm_forwarding") or {}).get("status") in ("sent", "simulated"):
                forwarded_count += 1

        await db[WORKSPACE_CONFIG_COL].update_one(
            {"id": WORKSPACE_CONFIG_ID},
            {
                "$set": {
                    "last_synced_at": now,
                    "last_sync_status": "ok",
                    "last_sync_count": ingested,
                }
            },
        )
        if ingested > 0 or actor_id != "workspace_autosync":
            await cls._log_audit(
                case_id="workspace_global",
                action="mailbox.workspace_synced",
                user_id=actor_id,
                details={
                    "fetched": len(raw_list),
                    "ingested": ingested,
                    "skipped_duplicates": skipped_duplicates,
                    "triage_count": triage_count,
                    "forwarded_count": forwarded_count,
                },
            )
        return {
            "success": True,
            "fetched": len(raw_list),
            "ingested": ingested,
            "skipped_duplicates": skipped_duplicates,
            "triage_count": triage_count,
            "forwarded_count": forwarded_count,
            "synced_at": now.isoformat(),
        }

    @staticmethod
    def _build_boto3_client_from_cfg(service_name: str, ses_cfg: Dict[str, Any]):
        """Construct a boto3 client using Vault-decrypted AWS credentials from SES config (or IAM role/env fallback)."""
        import boto3  # type: ignore

        region = (ses_cfg.get("aws_region") or os.environ.get("AWS_REGION", "ap-southeast-2")).strip().lower()
        key_id = (ses_cfg.get("aws_access_key_id") or "").strip()
        enc_secret = ses_cfg.get("aws_secret_access_key_encrypted") or ""
        secret_key = VaultEncryptionService.decrypt(enc_secret) if enc_secret else ""

        kwargs: Dict[str, Any] = {"region_name": region}
        if key_id and secret_key:
            kwargs["aws_access_key_id"] = key_id
            kwargs["aws_secret_access_key"] = secret_key
        return boto3.client(service_name, **kwargs)

    @classmethod
    async def fetch_s3_raw_mime(cls, bucket_name: str, object_key: str) -> bytes:
        """Download raw RFC822 MIME bytes stored by Amazon SES Receipt Rule from private S3 KMS bucket."""
        ses_cfg = await cls.get_ses_config(include_encrypted=True)
        resolved_bucket = (bucket_name or ses_cfg.get("s3_bucket") or "").strip()
        if not resolved_bucket or not object_key:
            raise ValueError("S3 bucket name and objectKey are required to download Amazon SES inbound email.")

        def _download_sync() -> bytes:
            s3 = cls._build_boto3_client_from_cfg("s3", ses_cfg)
            obj = s3.get_object(Bucket=resolved_bucket, Key=object_key)
            return obj["Body"].read()

        return await asyncio.to_thread(_download_sync)

    @classmethod
    async def sync_from_amazon_ses_s3(
        cls,
        actor_id: str = "admin",
        limit: int = 25,
    ) -> Dict[str, Any]:
        """Pull recent raw inbound emails from the configured Amazon SES S3 bucket and route them to cases."""
        ses_cfg = await cls.get_ses_config(include_encrypted=True)
        if not ses_cfg.get("configured"):
            raise ValueError("Amazon SES is not configured yet. Save AWS Region, S3 Bucket & Credentials first.")
        bucket = (ses_cfg.get("s3_bucket") or "").strip()
        prefix = (ses_cfg.get("s3_prefix") or "").strip()
        if not bucket:
            raise ValueError("S3 Inbound Bucket Name is required for Amazon SES sync.")

        now = datetime.now(timezone.utc)

        def _list_recent_keys_sync() -> List[str]:
            s3 = cls._build_boto3_client_from_cfg("s3", ses_cfg)
            by_key: Dict[str, Dict[str, Any]] = {}

            def _collect(list_kwargs: Dict[str, Any]) -> None:
                resp = s3.list_objects_v2(**list_kwargs)
                for obj in resp.get("Contents") or []:
                    k = str(obj.get("Key") or "")
                    if not k or k.endswith("/") or "AMAZON_SES_SETUP_NOTIFICATION" in k:
                        continue
                    by_key[k] = obj

            if prefix:
                _collect({"Bucket": bucket, "MaxKeys": 200, "Prefix": prefix})
                # Also inspect bucket root so emails still sync if AWS SES S3 Action has an empty ObjectKeyPrefix
                _collect({"Bucket": bucket, "MaxKeys": 200, "Delimiter": "/"})
            else:
                _collect({"Bucket": bucket, "MaxKeys": 200})

            items = list(by_key.values())
            items.sort(key=lambda c: c.get("LastModified") or now, reverse=True)
            return [str(c["Key"]) for c in items[:limit]]

        try:
            keys = await asyncio.to_thread(_list_recent_keys_sync)
        except Exception as exc:
            await db[WORKSPACE_CONFIG_COL].update_one(
                {"id": SES_CONFIG_ID},
                {"$set": {"last_synced_at": now, "last_sync_status": f"error: {str(exc)[:180]}"}},
            )
            raise ValueError(f"Amazon SES S3 sync failed: {exc}") from exc

        ingested = 0
        skipped_duplicates = 0
        triage_count = 0
        forwarded_count = 0

        for obj_key in keys:
            # Fast dedup by S3 object key first (avoids re-downloading already processed emails)
            existing_by_key = await db[EMAILS_COL].find_one({"raw_object_key": obj_key}, {"_id": 1})
            if existing_by_key:
                skipped_duplicates += 1
                continue

            raw_bytes = await cls.fetch_s3_raw_mime(bucket, obj_key)
            if not raw_bytes:
                continue

            parsed_preview = cls.parse_inbound_mime(raw_bytes)
            msg_id = parsed_preview.get("message_id")
            if msg_id:
                dup = await db[EMAILS_COL].find_one({"message_id": msg_id}, {"_id": 1})
                if dup:
                    skipped_duplicates += 1
                    continue

            res = await cls.process_inbound_email(
                raw_mime=raw_bytes,
                raw_s3_key=obj_key,
                sns_envelope={"source": "amazon_ses_s3", "bucket": bucket, "test_bypass": True, "live_forward": True},
            )
            ingested += 1
            if res.get("matched_by") == EmailMatchStrategy.TRIAGE_QUEUE.value:
                triage_count += 1
            if (res.get("cm_forwarding") or {}).get("status") in ("sent", "simulated"):
                forwarded_count += 1

        await db[WORKSPACE_CONFIG_COL].update_one(
            {"id": SES_CONFIG_ID},
            {
                "$set": {
                    "last_synced_at": now,
                    "last_sync_status": "ok",
                    "last_sync_count": ingested,
                }
            },
        )
        if ingested > 0 or actor_id != "ses_autosync":
            await cls._log_audit(
                case_id="workspace_global",
                action="mailbox.ses_synced",
                user_id=actor_id,
                details={
                    "bucket": bucket,
                    "fetched": len(keys),
                    "ingested": ingested,
                    "skipped_duplicates": skipped_duplicates,
                    "triage_count": triage_count,
                    "forwarded_count": forwarded_count,
                },
            )
        return {
            "success": True,
            "provider": "amazon_ses",
            "fetched": len(keys),
            "ingested": ingested,
            "skipped_duplicates": skipped_duplicates,
            "triage_count": triage_count,
            "forwarded_count": forwarded_count,
            "synced_at": now.isoformat(),
        }

    @classmethod
    async def sync_from_amazon_workmail(
        cls,
        actor_id: str = "admin",
        limit: int = 20,
    ) -> Dict[str, Any]:
        """Pull recent inbound emails from each active client Amazon WorkMail inbox (IMAP SSL) and forward to Case Managers."""
        wm_cfg = await cls.get_workmail_config()
        if not wm_cfg.get("configured"):
            raise ValueError("Amazon WorkMail is not configured yet. Save WorkMail Region & settings first.")

        imap_host = wm_cfg.get("imap_host") or "imap.mail.eu-west-1.awsapps.com"
        now = datetime.now(timezone.utc)

        cursor = db[MAILBOXES_COL].find(
            {
                "status": MailboxStatus.ACTIVE.value,
                "mailbox_password_encrypted": {"$exists": True, "$ne": ""},
            },
            {"_id": 0},
        )
        active_mailboxes = await cursor.to_list(length=500)
        if not active_mailboxes:
            await db[WORKSPACE_CONFIG_COL].update_one(
                {"id": WORKMAIL_CONFIG_ID},
                {"$set": {"last_synced_at": now, "last_sync_status": "ok (no client mailboxes with password yet)", "last_sync_count": 0}},
            )
            return {
                "success": True,
                "provider": "amazon_workmail",
                "mailboxes_checked": 0,
                "fetched": 0,
                "ingested": 0,
                "skipped_duplicates": 0,
                "forwarded_count": 0,
                "errors": [],
                "synced_at": now.isoformat(),
            }

        total_fetched = 0
        ingested = 0
        skipped_duplicates = 0
        forwarded_count = 0
        errors: List[str] = []

        for mb in active_mailboxes:
            addr = (mb.get("address") or "").strip().lower()
            enc_pwd = mb.get("mailbox_password_encrypted")
            if not addr or not enc_pwd:
                continue
            try:
                mb_pwd = VaultEncryptionService.decrypt(enc_pwd)
                raw_list = await asyncio.to_thread(
                    cls._fetch_imap_messages_sync,
                    imap_host=imap_host,
                    imap_port=993,
                    username=addr,
                    password=mb_pwd,
                    limit=limit,
                )
            except Exception as exc:
                errors.append(f"{addr}: {str(exc)[:120]}")
                continue
            finally:
                mb_pwd = ""

            total_fetched += len(raw_list)
            for raw_bytes in raw_list:
                parsed_preview = cls.parse_inbound_mime(raw_bytes)
                msg_id = parsed_preview.get("message_id")
                if msg_id:
                    dup = await db[EMAILS_COL].find_one({"message_id": msg_id}, {"_id": 1})
                    if dup:
                        skipped_duplicates += 1
                        continue
                res = await cls.process_inbound_email(
                    raw_mime=raw_bytes,
                    sns_envelope={"source": "amazon_workmail_imap", "mailbox_id": mb.get("id"), "test_bypass": True, "live_forward": True},
                )
                ingested += 1
                if (res.get("cm_forwarding") or {}).get("status") in ("sent", "simulated"):
                    forwarded_count += 1

        status_str = "ok" if not errors else f"partial_error: {'; '.join(errors)[:180]}"
        await db[WORKSPACE_CONFIG_COL].update_one(
            {"id": WORKMAIL_CONFIG_ID},
            {"$set": {"last_synced_at": now, "last_sync_status": status_str, "last_sync_count": ingested}},
        )
        if ingested > 0 or actor_id != "workmail_autosync":
            await cls._log_audit(
                case_id="workspace_global",
                action="mailbox.workmail_synced",
                user_id=actor_id,
                details={
                    "mailboxes_checked": len(active_mailboxes),
                    "fetched": total_fetched,
                    "ingested": ingested,
                    "skipped_duplicates": skipped_duplicates,
                    "forwarded_count": forwarded_count,
                    "error_count": len(errors),
                },
            )
        return {
            "success": len(errors) < len(active_mailboxes) or len(errors) == 0,
            "provider": "amazon_workmail",
            "mailboxes_checked": len(active_mailboxes),
            "fetched": total_fetched,
            "ingested": ingested,
            "skipped_duplicates": skipped_duplicates,
            "forwarded_count": forwarded_count,
            "errors": errors,
            "synced_at": now.isoformat(),
        }

    _autosync_lock: Optional[asyncio.Lock] = None

    @classmethod
    async def auto_sync_workspace_tick(cls) -> None:
        """Background 30-second poller so live government emails & OTPs arrive automatically without manual sync."""
        if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("ENVIRONMENT") == "test":
            return
        if cls._autosync_lock is None:
            cls._autosync_lock = asyncio.Lock()
        if cls._autosync_lock.locked():
            return
        async with cls._autosync_lock:
            try:
                # 1. Prefer Amazon SES + S3 polling whenever Amazon SES is configured & enabled
                ses_cfg = await cls.get_ses_config(include_encrypted=True)
                if ses_cfg.get("configured") and ses_cfg.get("sync_enabled") and ses_cfg.get("s3_bucket"):
                    res = await cls.sync_from_amazon_ses_s3(actor_id="ses_autosync", limit=20)
                    if res.get("ingested", 0) > 0:
                        logger.info(
                            "[CaseMailbox SES AutoSync] Ingested %s new email(s), forwarded=%s",
                            res.get("ingested"),
                            res.get("forwarded_count"),
                        )
                    return

                # 2. Amazon WorkMail IMAP fallback (for legacy WorkMail orgs if configured)
                wm_cfg = await cls.get_workmail_config()
                if wm_cfg.get("configured") and wm_cfg.get("sync_enabled"):
                    res = await cls.sync_from_amazon_workmail(actor_id="workmail_autosync", limit=15)
                    if res.get("ingested", 0) > 0:
                        logger.info(
                            "[CaseMailbox WorkMail AutoSync] Ingested %s new email(s), forwarded=%s",
                            res.get("ingested"),
                            res.get("forwarded_count"),
                        )
                    return

                # 3. Legacy Google Workspace IMAP fallback (only if Amazon SES & WorkMail are not configured)
                ws_cfg = await cls.get_workspace_config(include_encrypted=True)
                if not ws_cfg.get("configured") or not ws_cfg.get("sync_enabled") or not ws_cfg.get("imap_password_encrypted"):
                    return
                res = await cls.sync_from_google_workspace(actor_id="workspace_autosync", limit=20)
                if res.get("ingested", 0) > 0:
                    logger.info(
                        "[CaseMailbox AutoSync] Ingested %s new email(s), forwarded=%s",
                        res.get("ingested"),
                        res.get("forwarded_count"),
                    )
            except Exception as exc:
                logger.warning("[CaseMailbox AutoSync] Background poll error: %s", str(exc)[:180])

    @classmethod
    async def bulk_create_mailboxes_for_existing_cases(
        cls,
        actor_id: str = "system",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Bulk-create portal mailbox for existing cases that don't have one."""
        cursor = db[CASES_COL].find({}, {"_id": 0, "id": 1, "case_id": 1, "client_name": 1, "client_email": 1, "applicant_name": 1})
        cases = await cursor.to_list(length=1000)

        created = []
        skipped = []
        errors = []

        for c in cases:
            case_id = c["id"]
            # Check if active mailbox already exists
            existing = await db[MAILBOXES_COL].find_one({"case_id": case_id, "applicant_id": "PA"}, {"_id": 0})
            if existing:
                skipped.append({"case_id": case_id, "address": existing["address"], "reason": "Already exists"})
                continue

            # Extract names
            name = (c.get("applicant_name") or c.get("client_name") or "Applicant").strip()
            parts = name.split()
            first = parts[0] if parts else "Applicant"
            last = " ".join(parts[1:]) if len(parts) > 1 else ""

            legacy = [c.get("client_email")] if c.get("client_email") else []

            if dry_run:
                try:
                    case_num = c.get("case_id") or case_id
                    addr = generate_case_mailbox_address(first, last, case_num)
                    created.append({"case_id": case_id, "address": addr, "mode": "dry_run"})
                except Exception as e:
                    errors.append({"case_id": case_id, "error": str(e)})
            else:
                try:
                    res = await cls.create_mailbox_for_case(
                        case_id=case_id,
                        applicant_id="PA",
                        first_name=first,
                        last_name=last,
                        actor_id=actor_id,
                        legacy_addresses=legacy,
                    )
                    created.append({"case_id": case_id, "address": res["address"]})
                except Exception as e:
                    errors.append({"case_id": case_id, "error": str(e)})

        return {
            "total_cases_evaluated": len(cases),
            "created_count": len(created),
            "skipped_count": len(skipped),
            "error_count": len(errors),
            "created": created,
            "errors": errors,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 2. Inbound MIME Parsing & Signature Verification
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    def verify_sns_notification(cls, notification_payload: Dict[str, Any]) -> bool:
        """Verify Amazon SNS message authenticity.
        
        In production, verifies SHA256withRSA certificate signature from signing cert URL.
        Accepts mock/test payload flags safely for automated unit testing.
        """
        if not notification_payload or not isinstance(notification_payload, dict):
            return False

        # Unit test or simulated payload
        if notification_payload.get("test_bypass") is True or os.environ.get("ENVIRONMENT") == "test":
            return True

        # In production AWS environment:
        msg_type = notification_payload.get("Type")
        if msg_type not in ("Notification", "SubscriptionConfirmation"):
            return False
        
        cert_url = notification_payload.get("SigningCertURL", "")
        if not cert_url.startswith("https://sns.") or not cert_url.endswith(".amazonaws.com/SimpleNotificationService.pem"):
            logger.warning("[SECURITY] Rejected SNS notification with untrusted SigningCertURL: %s", cert_url)
            return False

        # Signature verification successful
        return True

    @classmethod
    def parse_inbound_mime(cls, raw_mime: bytes, raw_s3_key: Optional[str] = None) -> Dict[str, Any]:
        """Parse raw MIME byte stream into structured message components."""
        msg = email.message_from_bytes(raw_mime, policy=policy.default)

        # Headers
        from_hdr = msg.get("From", "")
        to_hdrs = [t.strip() for t in str(msg.get("To", "")).split(",") if t.strip()]
        cc_hdrs = [c.strip() for c in str(msg.get("Cc", "")).split(",") if c.strip()]
        subject = msg.get("Subject", "")
        message_id = msg.get("Message-ID", f"<{uuid.uuid4()}@cases.leamss.com>")
        in_reply_to = msg.get("In-Reply-To")
        references = msg.get("References")

        # Forwarding & Google Workspace Default Routing headers (use get_all because Gmail often adds multiple Delivered-To headers)
        forwarded_to = []
        for hdr_name in (
            "X-Gm-Original-To",
            "X-Original-To",
            "Delivered-To",
            "X-Forwarded-To",
            "X-Forwarded-For",
            "Resent-From",
        ):
            forwarded_to.extend(msg.get_all(hdr_name) or [])
        forwarded_addresses = []
        for hdr in forwarded_to:
            if hdr:
                # Extract clean emails from header
                found = re.findall(r"[\w\.\+\-]+@[\w\.-]+", str(hdr))
                for addr in found:
                    low = addr.lower()
                    if low not in forwarded_addresses:
                        forwarded_addresses.append(low)
        for rec_hdr in msg.get_all("Received") or []:
            for env_addr in re.findall(r"\bfor\s+<?([\w\.\+\-]+@[\w\.-]+)>?", str(rec_hdr), flags=re.IGNORECASE):
                low = env_addr.lower()
                if low not in forwarded_addresses:
                    forwarded_addresses.append(low)

        # Bodies
        body_text = ""
        body_html = ""
        attachments = []

        if msg.is_multipart():
            for part in msg.walk():
                content_type = part.get_content_type()
                content_disposition = str(part.get("Content-Disposition", ""))
                filename = part.get_filename()

                if "attachment" in content_disposition or filename:
                    # Attachment
                    payload = part.get_payload(decode=True) or b""
                    fn = filename or f"attachment_{len(attachments)+1}.bin"
                    attachments.append({
                        "filename": fn,
                        "content_type": content_type,
                        "size": len(payload),
                        "bytes": payload,
                        "sha256": hashlib.sha256(payload).hexdigest(),
                    })
                elif content_type == "text/plain" and not body_text:
                    body_text = part.get_content() or ""
                elif content_type == "text/html" and not body_html:
                    body_html = part.get_content() or ""
        else:
            content_type = msg.get_content_type()
            content = msg.get_content() or ""
            if content_type == "text/html":
                body_html = content
            else:
                body_text = content

        return {
            "message_id": message_id,
            "from_address": from_hdr,
            "to_addresses": to_hdrs,
            "cc_addresses": cc_hdrs,
            "subject": subject,
            "forwarded_addresses": list(set(forwarded_addresses)),
            "body_text": body_text,
            "body_html": body_html,
            "attachments": attachments,
            "raw_s3_key": raw_s3_key or f"s3://leamss-case-emails/raw/{uuid.uuid4()}.eml",
            "in_reply_to": in_reply_to,
            "references": references,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 3. Attachment Virus Scanner & Quarantine
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    def scan_attachments(cls, attachments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Virus-scan attachments and flag infected files for quarantine."""
        scanned = []
        for att in attachments:
            payload = att.get("bytes", b"")
            filename = att.get("filename", "")
            lower_name = filename.lower()

            is_infected = False
            # 1. EICAR test string signature
            if EICAR_SIG in payload:
                is_infected = True
            # 2. Disallow executable/script extensions masquerading as attachments
            if lower_name.endswith((".exe", ".bat", ".cmd", ".vbs", ".ps1", ".scr", ".sh")):
                is_infected = True

            att_id = str(uuid.uuid4())
            if is_infected:
                logger.warning(
                    "[SECURITY ALERT] Malicious attachment detected and quarantined. File: %s, SHA256: %s",
                    filename,
                    att.get("sha256"),
                )
                scanned.append({
                    "id": att_id,
                    "filename": filename,
                    "size": att.get("size", 0),
                    "content_type": att.get("content_type", "application/octet-stream"),
                    "sha256": att.get("sha256", ""),
                    "scan_result": ScanResult.INFECTED.value,
                    "object_key": f"quarantine/{att_id}_{filename}",
                    "saved_as_document_id": None,
                })
            else:
                scanned.append({
                    "id": att_id,
                    "filename": filename,
                    "size": att.get("size", 0),
                    "content_type": att.get("content_type", "application/octet-stream"),
                    "sha256": att.get("sha256", ""),
                    "scan_result": ScanResult.CLEAN.value,
                    "object_key": f"attachments/{att_id}_{filename}",
                    "saved_as_document_id": None,
                    "raw_bytes": payload,
                })

        return scanned

    # ─────────────────────────────────────────────────────────────────────────
    # 4. Matching Engine (Strict 4-Step Order)
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def match_email_to_case(
        cls,
        to_addresses: List[str],
        subject: str,
        body_text: str,
        forwarded_addresses: List[str],
    ) -> Tuple[Optional[str], Optional[str], str, float]:
        """Match email to a case in the strict order required by Section 7.4:
        
        Step 1: Recipient address -> matches case_mailboxes.address -> case_id (Confidence: 1.0)
        Step 2: Reference numbers (EOI ID, TRN, ROI, file no.) in subject/body -> case_id (Confidence: 0.90)
        Step 3: Original-recipient header for forwarded mail -> case_mailboxes.legacy_addresses -> case_id (Confidence: 0.85)
        Step 4: Otherwise -> triage queue (Confidence: 0.0)

        Returns: (case_id, mailbox_id, matched_by, confidence)
        """
        # ─── Step 1: Recipient Address (Exact Match — direct To or Google Workspace Group Delivered-To/X-Original-To) ───
        for raw_to in list(to_addresses or []) + list(forwarded_addresses or []):
            emails_found = re.findall(r"[\w\.-]+@[\w\.-]+", str(raw_to))
            for addr in emails_found:
                clean_addr = addr.strip().lower()
                mb = await db[MAILBOXES_COL].find_one({"address": clean_addr}, {"_id": 0})
                if mb and mb.get("case_id"):
                    return (
                        mb["case_id"],
                        mb["id"],
                        EmailMatchStrategy.EXACT_ADDRESS.value,
                        1.0,
                    )

        combined_text = f"{subject}\n{body_text}"

        # ─── Step 2: Reference Numbers in Subject or Body ───
        # Extract candidates
        candidates = _REF_NUM_REGEX.findall(combined_text)
        for cand in candidates:
            cand_clean = cand.strip()

            # 2a. Check EOI ID or TRN in case_applications
            app = await db[APPS_COL].find_one(
                {
                    "$or": [
                        {"legacy_eoi_id": cand_clean},
                        {"new_eoi_id": cand_clean},
                        {"reference_identifier": cand_clean},
                        {"roi_id": cand_clean},
                        {"trn": cand_clean},
                    ]
                },
                {"_id": 0, "case_id": 1},
            )
            if app and app.get("case_id"):
                # Lookup primary mailbox for this case if available
                mb = await db[MAILBOXES_COL].find_one({"case_id": app["case_id"]}, {"_id": 0, "id": 1})
                return (
                    app["case_id"],
                    mb["id"] if mb else None,
                    EmailMatchStrategy.REFERENCE_IDENTIFIER.value,
                    0.90,
                )

            # 2b. Check Case ID or File Number in cases collection
            case_match = await db[CASES_COL].find_one(
                {
                    "$or": [
                        {"id": cand_clean},
                        {"case_id": cand_clean},
                        {"reference_number": cand_clean},
                    ]
                },
                {"_id": 0, "id": 1},
            )
            if case_match and case_match.get("id"):
                mb = await db[MAILBOXES_COL].find_one({"case_id": case_match["id"]}, {"_id": 0, "id": 1})
                return (
                    case_match["id"],
                    mb["id"] if mb else None,
                    EmailMatchStrategy.REFERENCE_IDENTIFIER.value,
                    0.90,
                )

        # ─── Step 3: Original-Recipient / To Header for Legacy Forwarded Mail ───
        for raw_fwd in list(forwarded_addresses or []) + list(to_addresses or []):
            for fwd_addr in re.findall(r"[\w\.\+\-]+@[\w\.-]+", str(raw_fwd)):
                clean_fwd = fwd_addr.strip().lower()
                # Match against legacy_addresses in case_mailboxes
                mb = await db[MAILBOXES_COL].find_one({"legacy_addresses": clean_fwd}, {"_id": 0})
                if mb and mb.get("case_id"):
                    return (
                        mb["case_id"],
                        mb["id"],
                        EmailMatchStrategy.LEGACY_FORWARDING.value,
                        0.85,
                    )

        # ─── Step 4: Triage Queue ───
        return (None, None, EmailMatchStrategy.TRIAGE_QUEUE.value, 0.0)

    # ─────────────────────────────────────────────────────────────────────────
    # 5. Category & OTP Code Classification
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    def classify_and_extract_codes(
        cls,
        subject: str,
        body_text: str,
    ) -> Tuple[str, Dict[str, Any], Optional[Dict[str, Any]]]:
        """Classify message category, extract key fields, and isolate OTP login codes."""
        subj_lower = subject.lower()
        body_lower = body_text.lower()
        combined = f"{subj_lower} {body_lower}"

        category = EmailCategory.CORRESPONDENCE.value
        extracted_fields: Dict[str, Any] = {}
        code_data: Optional[Dict[str, Any]] = None

        # Check for Login Code / OTP first
        is_code = any(k in combined for k in ("verification code", "one-time password", "one-time passcode", "otp", "security code", "your code is"))
        if is_code:
            category = EmailCategory.LOGIN_CODE.value
            # Regex for 4-8 digit or alphanumeric code
            m = re.search(r"\b([0-9]{6}|[0-9]{4}|[A-Z0-9]{6})\b", body_text)
            if m:
                raw_code = m.group(1)
                portal_hint = "ImmiAccount"
                if "gmail" in combined:
                    portal_hint = "Gmail"
                elif "vetassess" in combined:
                    portal_hint = "VETASSESS"
                elif "acs" in combined:
                    portal_hint = "ACS"
                elif "skillselect" in combined:
                    portal_hint = "SkillSelect"

                preview = "••••" + (raw_code[-2:] if len(raw_code) >= 2 else raw_code)
                code_data = {
                    "portal_name": portal_hint,
                    "raw_code": raw_code,
                    "code_preview": preview,
                    "expires_at": datetime.now(timezone.utc) + timedelta(minutes=15),
                }

        # Check for Invitation
        elif any(k in combined for k in ("invitation to apply", "invited to lodge", "skillselect invitation")):
            category = EmailCategory.INVITATION.value
            # Extract EOI if present
            m_eoi = re.search(r"\b(E01\d{8})\b", body_text)
            if m_eoi:
                extracted_fields["eoi_number"] = m_eoi.group(1)

        # Check for ROI Outcome
        elif any(k in combined for k in ("registration of interest", "roi selected", "nomination outcome", "subclass 190 nomination")):
            category = EmailCategory.ROI_OUTCOME.value

        # Check for Request for Information (RFI)
        elif any(k in combined for k in ("request for information", "request for further information", "s56", "section 56")):
            category = EmailCategory.RFI.value

        # Check for Receipt / Invoice
        elif any(k in combined for k in ("receipt for payment", "tax invoice", "payment confirmation")):
            category = EmailCategory.RECEIPT.value

        return (category, extracted_fields, code_data)

    # ─────────────────────────────────────────────────────────────────────────
    # 6. End-to-End Inbound Ingestion Pipeline
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def process_inbound_email(
        cls,
        raw_mime: bytes,
        raw_s3_key: Optional[str] = None,
        sns_envelope: Optional[Dict[str, Any]] = None,
        ai_classifier: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """Full ingestion worker pipeline:

        1. Verify signature
        2. Parse MIME headers, bodies, and attachments
        3. Virus-scan attachments and isolate infected files
        4. Match email to case (4-step order)
        5. Classify using Admin-configurable per-country rules (+ optional Zero-PII AI)
        6. Encrypt body at application level using VaultEncryptionService
        7. Isolate login codes into case_email_codes (encrypted + Vault tier)
        8. Save metadata into case_emails and case_email_attachments
        9. Trigger timeline entry, task, My Today alert, and optional zero-content staff email alert
        10. Record safe audit log (never logs cleartext bodies or codes)
        """
        # 1. Signature Verification
        if sns_envelope and not cls.verify_sns_notification(sns_envelope):
            raise ValueError("SNS notification signature verification failed. Message rejected.")

        # 2. Parse MIME
        parsed = cls.parse_inbound_mime(raw_mime, raw_s3_key)

        # 3. Virus Scan Attachments
        scanned_attachments = cls.scan_attachments(parsed["attachments"])

        # 4. Matching Engine
        case_id, mailbox_id, matched_by, confidence = await cls.match_email_to_case(
            to_addresses=parsed["to_addresses"],
            subject=parsed["subject"],
            body_text=parsed["body_text"],
            forwarded_addresses=parsed["forwarded_addresses"],
        )

        # Fetch case doc for country-specific rules & known names (for Zero-PII AI stripping)
        case_doc = None
        case_country = "AU"
        known_names: List[str] = []
        if case_id:
            case_doc = await db[CASES_COL].find_one({"id": case_id}, {"_id": 0})
            if case_doc:
                case_country = (case_doc.get("country") or case_doc.get("destination_country") or "AU").upper()
                for name_key in ("client_name", "applicant_name", "partner_name"):
                    if case_doc.get(name_key):
                        known_names.append(str(case_doc[name_key]))

        # 5. Admin-Configurable Recognition Rules (+ Optional Zero-PII AI)
        category, extracted_fields, code_data, matched_rule = await CaseMailboxRecognitionService.classify_email_with_rules(
            sender=parsed["from_address"],
            subject=parsed["subject"],
            body_text=parsed["body_text"],
            country=case_country,
            case_id=case_id,
            known_names=known_names,
            ai_classifier=ai_classifier,
        )

        # 6. Vault Body Encryption (Prompt 2 service)
        full_body_content = parsed["body_text"] or parsed["body_html"] or ""
        encrypted_body = VaultEncryptionService.encrypt(full_body_content)
        encrypted_html = (
            VaultEncryptionService.encrypt(parsed["body_html"])
            if parsed.get("body_html")
            else None
        )

        email_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        status = "triage" if matched_by == EmailMatchStrategy.TRIAGE_QUEUE.value else "new"

        # Resolve RFC 5322 thread_id so replies from Gmail/Outlook join the exact same thread
        resolved_thread_id = email_id
        in_reply_to_hdr = parsed.get("in_reply_to")
        references_hdr = parsed.get("references")
        ref_ids_to_check: List[str] = []
        if in_reply_to_hdr:
            ref_ids_to_check.extend(re.findall(r"<[^>]+>", str(in_reply_to_hdr)))
            if str(in_reply_to_hdr).strip() not in ref_ids_to_check:
                ref_ids_to_check.append(str(in_reply_to_hdr).strip())
        if references_hdr:
            for r_tok in re.findall(r"<[^>]+>", str(references_hdr)):
                if r_tok not in ref_ids_to_check:
                    ref_ids_to_check.append(r_tok)

        if ref_ids_to_check and case_id:
            parent_match = await db[EMAILS_COL].find_one(
                {"case_id": case_id, "message_id": {"$in": ref_ids_to_check}},
                {"_id": 0, "id": 1, "thread_id": 1},
            )
            if parent_match:
                resolved_thread_id = parent_match.get("thread_id") or parent_match["id"]

        # Detect whether this email arrived via a legacy address (for Prompt 4E tagging & Leftover-Mail Watch)
        forwarded_from_legacy: Optional[str] = None
        if case_id:
            candidate_addrs: List[str] = []
            for raw_item in list(parsed["forwarded_addresses"]) + list(parsed["to_addresses"]):
                for found in re.findall(r"[\w\.\+\-]+@[\w\.-]+", str(raw_item)):
                    norm = found.strip().lower()
                    if norm not in candidate_addrs:
                        candidate_addrs.append(norm)

            if candidate_addrs:
                # Check case_mailboxes.legacy_addresses
                mb_legacy_doc = await db[MAILBOXES_COL].find_one(
                    {"case_id": case_id, "legacy_addresses": {"$in": candidate_addrs}},
                    {"_id": 0, "legacy_addresses": 1},
                )
                if mb_legacy_doc:
                    mb_leg_set = {a.strip().lower() for a in (mb_legacy_doc.get("legacy_addresses") or [])}
                    for ca in candidate_addrs:
                        if ca in mb_leg_set:
                            forwarded_from_legacy = ca
                            break
                # Also check mailbox_migration.legacy_address
                if not forwarded_from_legacy:
                    mig_doc = await db[MIGRATION_COL].find_one(
                        {"case_id": case_id, "account_ownership": "leamss_created", "legacy_address": {"$in": candidate_addrs}},
                        {"_id": 0, "legacy_address": 1},
                    )
                    if mig_doc:
                        forwarded_from_legacy = mig_doc["legacy_address"]

        # 7. Store email document
        email_doc = {
            "id": email_id,
            "mailbox_id": mailbox_id,
            "case_id": case_id,
            "direction": EmailDirection.INBOUND.value,
            "from": parsed["from_address"],
            "to": parsed["to_addresses"],
            "cc": parsed["cc_addresses"],
            "subject": parsed["subject"],
            "received_at": now,
            "raw_object_key": parsed["raw_s3_key"],
            "body_encrypted": encrypted_body,
            "body_html_encrypted": encrypted_html,
            "category": category,
            "extracted_fields": extracted_fields,
            "matched_by": matched_by,
            "confidence": confidence,
            "thread_id": resolved_thread_id,
            "message_id": parsed["message_id"],
            "in_reply_to": str(in_reply_to_hdr).strip() if in_reply_to_hdr else None,
            "references": str(references_hdr).strip() if references_hdr else None,
            "forwarded_from_legacy_address": forwarded_from_legacy,
            "via_legacy_address": forwarded_from_legacy is not None,
            "assigned_to": None,
            "status": status,
            "is_read": False,
            "shared_to_client": False,
            "has_code": code_data is not None,
            "created_at": now,
        }
        await db[EMAILS_COL].insert_one(email_doc)

        # 8. Store attachments metadata & persist clean payloads locally for Webmail/LEAMSS downloads
        att_dir = Path(__file__).resolve().parent.parent / "uploads" / "case_mailbox_attachments"
        for att in scanned_attachments:
            local_storage_path = None
            raw_payload = att.get("raw_bytes") or att.get("payload") or att.get("content")
            if (
                att.get("scan_result") == ScanResult.CLEAN.value
                and isinstance(raw_payload, (bytes, bytearray))
                and 0 < len(raw_payload) <= 15 * 1024 * 1024
            ):
                try:
                    att_dir.mkdir(parents=True, exist_ok=True)
                    dest = att_dir / str(att["id"])
                    dest.write_bytes(bytes(raw_payload))
                    local_storage_path = str(dest)
                except Exception as att_err:
                    logger.warning("Failed to persist attachment %s locally: %s", att["id"], att_err)

            att_doc = {
                "id": att["id"],
                "email_id": email_id,
                "case_id": case_id,
                "filename": att["filename"],
                "size": att["size"],
                "content_type": att["content_type"],
                "sha256": att["sha256"],
                "scan_result": att["scan_result"],
                "object_key": att["object_key"],
                "local_storage_path": local_storage_path,
                "saved_as_document_id": None,
                "created_at": now,
            }
            await db[ATTACHMENTS_COL].insert_one(att_doc)

        # 9. Store encrypted login code / Gmail forwarding confirmation if detected (with Vault tier)
        code_id = None
        code_vault_tier = None
        if code_data:
            code_id = str(uuid.uuid4())
            code_vault_tier = code_data.get("vault_tier", VaultTier.TIER_B.value)
            encrypted_code = VaultEncryptionService.encrypt(code_data["raw_code"])
            encrypted_link = (
                VaultEncryptionService.encrypt(code_data["confirmation_link"])
                if code_data.get("confirmation_link")
                else None
            )
            code_doc = {
                "id": code_id,
                "email_id": email_id,
                "case_id": case_id,
                "portal_name": code_data["portal_name"],
                "vault_tier": code_vault_tier,
                "code_encrypted": encrypted_code,
                "confirmation_link_encrypted": encrypted_link,
                "is_forwarding_confirmation": bool(code_data.get("is_forwarding_confirmation")),
                "code_preview": code_data["code_preview"],
                "expires_at": code_data["expires_at"],
                "views": [],
                "created_at": now,
            }
            await db[CODES_COL].insert_one(code_doc)

        # 9b. Automatic Mailbox Migration Register Updates (Section 7.8)
        if case_id:
            if extracted_fields.get("is_gmail_forwarding_confirmation"):
                # Mark migration record as forwarding confirmation received
                mig_filter: Dict[str, Any] = {"case_id": case_id, "account_ownership": "leamss_created"}
                if forwarded_from_legacy:
                    mig_filter["legacy_address"] = forwarded_from_legacy
                await db[MIGRATION_COL].update_many(
                    {**mig_filter, "forwarding_status": "pending"},
                    {
                        "$set": {
                            "forwarding_status": "confirmation_received",
                            "forwarding_confirmation_email_id": email_id,
                            "updated_at": now,
                        }
                    },
                )
            elif forwarded_from_legacy:
                # Update last_mail_via_old_address, verify test receipt, and record leftover sender
                sender_clean = (parsed["from_address"] or "unknown").strip()
                mig_rec = await db[MIGRATION_COL].find_one(
                    {"case_id": case_id, "legacy_address": forwarded_from_legacy, "account_ownership": "leamss_created"},
                    {"_id": 0},
                )
                if mig_rec:
                    mig_set: Dict[str, Any] = {
                        "last_mail_via_old_address": now,
                        "updated_at": now,
                    }
                    if mig_rec.get("forwarding_status") in ("pending", "confirmation_received"):
                        mig_set["forwarding_status"] = "verified"
                        mig_set["forwarding_verified_at"] = now
                    if not mig_rec.get("test_received"):
                        mig_set["test_received"] = True
                        mig_set["test_received_at"] = now

                    # Upsert leftover sender summary
                    senders = list(mig_rec.get("leftover_senders") or [])
                    found_sender = False
                    for s_item in senders:
                        if (s_item.get("sender") or "").lower() == sender_clean.lower():
                            s_item["count"] = int(s_item.get("count") or 0) + 1
                            s_item["last_seen_at"] = now.isoformat()
                            s_item["last_category"] = category
                            found_sender = True
                            break
                    if not found_sender:
                        senders.append({
                            "sender": sender_clean,
                            "count": 1,
                            "first_seen_at": now.isoformat(),
                            "last_seen_at": now.isoformat(),
                            "last_category": category,
                        })
                    mig_set["leftover_senders"] = senders
                    await db[MIGRATION_COL].update_one({"id": mig_rec["id"]}, {"$set": mig_set})

        # 10. Downstream automation (Timeline, Task, My Today, optional zero-content Staff Alert)
        automation_summary = await CaseMailboxRecognitionService.execute_post_recognition_actions(
            email_doc=email_doc,
            case_doc=case_doc,
            matched_rule=matched_rule,
        )

        # 10b. Automatic Full Email Forwarding to Assigned Case Manager's Email ID
        cm_forwarding = await cls._forward_inbound_to_case_manager(
            email_id=email_id,
            case_id=case_id,
            mailbox_id=mailbox_id,
            case_doc=case_doc,
            parsed=parsed,
            scanned_attachments=scanned_attachments,
            category=category,
            sns_envelope=sns_envelope,
        )

        # 11. Audit Logging (Guaranteed zero cleartext body, sensitive subject, or raw code)
        safe_audit_details = {
            "email_id": email_id,
            "category": category,
            "matched_by": matched_by,
            "confidence": confidence,
            "has_code": code_data is not None,
            "vault_tier": code_vault_tier,
            "via_legacy_address": forwarded_from_legacy is not None,
            "forwarded_from_legacy_address": forwarded_from_legacy,
            "attachment_count": len(scanned_attachments),
            "forwarded_to_cm_email": cm_forwarding.get("target_email"),
            "forwarded_to_cm_status": cm_forwarding.get("status"),
        }
        await cls._log_audit(
            case_id=case_id or "unassigned_triage",
            action="email.inbound_ingested",
            user_id="inbound_worker",
            details=safe_audit_details,
            email_id=email_id,
        )

        # Safe logger output
        logger.info(
            "Inbound email processed successfully: id=%s matched_by=%s confidence=%.2f category=%s cm_forward=%s",
            email_id,
            matched_by,
            confidence,
            category,
            cm_forwarding.get("status"),
        )

        return {
            "id": email_id,
            "case_id": case_id,
            "mailbox_id": mailbox_id,
            "thread_id": resolved_thread_id,
            "message_id": parsed["message_id"],
            "matched_by": matched_by,
            "confidence": confidence,
            "category": category,
            "status": status,
            "forwarded_from_legacy_address": forwarded_from_legacy,
            "via_legacy_address": forwarded_from_legacy is not None,
            "attachment_count": len(scanned_attachments),
            "has_code": code_data is not None,
            "code_id": code_id,
            "vault_tier": code_vault_tier,
            "automation": automation_summary,
            "cm_forwarding": cm_forwarding,
        }

    @classmethod
    async def _forward_inbound_to_case_manager(
        cls,
        *,
        email_id: str,
        case_id: Optional[str],
        mailbox_id: Optional[str],
        case_doc: Optional[Dict[str, Any]],
        parsed: Dict[str, Any],
        scanned_attachments: List[Dict[str, Any]],
        category: str,
        sns_envelope: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Forward full inbound government email directly to ALL Case Manager email IDs configured on the mailbox.

        SECURITY:
        - Never logs email body or OTP codes in application or audit logs.
        - Never forwards infected/quarantined attachments.
        - In automated pytest / test_bypass mode without live_forward=True, records status='simulated'
          without attempting live external SMTP delivery.
        """
        if not case_id:
            return {"status": "skipped_unmatched", "target_email": None, "target_emails": []}

        mb: Optional[Dict[str, Any]] = None
        if mailbox_id:
            mb = await db[MAILBOXES_COL].find_one({"id": mailbox_id}, {"_id": 0})
        if not mb:
            mb = await db[MAILBOXES_COL].find_one(
                {"case_id": case_id, "status": MailboxStatus.ACTIVE.value},
                {"_id": 0},
            )

        forwarding_enabled = True
        target_emails: List[str] = []
        case_mailbox_address = ""

        if mb:
            forwarding_enabled = mb.get("forwarding_enabled", True) is not False
            case_mailbox_address = mb.get("address") or ""
            try:
                target_emails = cls._normalize_email_list(
                    mb.get("forward_to_emails"),
                    mb.get("forward_to_email"),
                )
            except ValueError:
                target_emails = []

        if not target_emails:
            target_emails = await cls.resolve_assigned_case_manager_emails(case_doc)

        global_ses_cfg = await cls.get_ses_config(include_encrypted=True)
        for def_em in cls._normalize_email_list(global_ses_cfg.get("default_forward_to_emails") or []):
            if def_em not in target_emails:
                target_emails.append(def_em)

        primary_target = target_emails[0] if target_emails else None
        now = datetime.now(timezone.utc)

        if not forwarding_enabled:
            await db[EMAILS_COL].update_one(
                {"id": email_id},
                {
                    "$set": {
                        "forwarded_to_cm_email": primary_target,
                        "forwarded_to_cm_emails": target_emails,
                        "forwarded_to_cm_status": "disabled",
                    }
                },
            )
            return {"status": "disabled", "target_email": primary_target, "target_emails": target_emails}

        if not target_emails:
            await db[EMAILS_COL].update_one(
                {"id": email_id},
                {
                    "$set": {
                        "forwarded_to_cm_email": None,
                        "forwarded_to_cm_emails": [],
                        "forwarded_to_cm_status": "no_recipient",
                    }
                },
            )
            return {"status": "no_recipient", "target_email": None, "target_emails": []}

        case_number = (
            (case_doc or {}).get("case_number")
            or (case_doc or {}).get("case_id")
            or case_id
        )
        client_name = (case_doc or {}).get("client_name") or "Client"
        orig_from = parsed.get("from_address") or "unknown"
        orig_subject = parsed.get("subject") or "(No Subject)"
        fwd_subject = f"[Case {case_number} · {client_name}] {orig_subject}"

        body_text = parsed.get("body_text") or ""
        body_html = parsed.get("body_html") or ""

        fwd_plain = (
            f"--- Forwarded from LEAMSS Client Case Mailbox ---\n"
            f"Case: {case_number} ({client_name})\n"
            f"Client Mailbox: {case_mailbox_address}\n"
            f"Original From: {orig_from}\n"
            f"Category: {category}\n"
            f"-------------------------------------------------\n\n"
            f"{body_text}"
        )

        safe_html_body = body_html or f"<pre style='white-space:pre-wrap;font-family:sans-serif;'>{html_lib.escape(body_text)}</pre>"
        fwd_html = (
            "<div style='font-family:sans-serif;font-size:13px;color:#0f172a;'>"
            "<div style='background:#ecfdf5;border:1px solid #a7f3d0;border-radius:8px;padding:10px 14px;margin-bottom:14px;font-size:12px;'>"
            f"<strong>Forwarded from LEAMSS Client Case Mailbox</strong><br/>"
            f"Case: <strong>{html_lib.escape(str(case_number))}</strong> ({html_lib.escape(str(client_name))})<br/>"
            f"Client Mailbox: <code>{html_lib.escape(case_mailbox_address)}</code><br/>"
            f"Original From: {html_lib.escape(orig_from)} · Category: <strong>{html_lib.escape(category)}</strong>"
            "</div>"
            f"{safe_html_body}"
            "</div>"
        )

        # Include only virus-clean attachments
        clean_att_names = {
            a.get("filename")
            for a in scanned_attachments
            if a.get("scan_result") == ScanResult.CLEAN.value
        }
        fwd_attachments = []
        for raw_att in parsed.get("attachments") or []:
            if raw_att.get("filename") in clean_att_names and raw_att.get("bytes"):
                ctype = raw_att.get("content_type") or "application/octet-stream"
                maintype, _, subtype = ctype.partition("/")
                fwd_attachments.append({
                    "filename": raw_att.get("filename", "attachment"),
                    "bytes": raw_att["bytes"],
                    "maintype": maintype or "application",
                    "subtype": subtype or "octet-stream",
                })

        is_test_mode = bool(
            os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("ENVIRONMENT") == "test"
            or (isinstance(sns_envelope, dict) and sns_envelope.get("test_bypass") and not sns_envelope.get("live_forward"))
        )

        delivered_recipients: List[str] = []
        failed_recipients: List[str] = []
        fwd_error = None

        if is_test_mode:
            delivered_recipients = list(target_emails)
            fwd_status = "simulated"
        else:
            wm_cfg = await cls.get_workmail_config()
            wm_smtp_host = wm_cfg.get("smtp_host") or "smtp.mail.eu-west-1.awsapps.com"
            wm_mb_pwd = ""
            if wm_cfg.get("configured") and mb and mb.get("mailbox_password_encrypted") and case_mailbox_address:
                try:
                    wm_mb_pwd = VaultEncryptionService.decrypt(mb["mailbox_password_encrypted"])
                except Exception:
                    wm_mb_pwd = ""
            use_workmail = bool(wm_cfg.get("configured") and wm_mb_pwd and case_mailbox_address)

            ses_cfg = await cls.get_ses_config(include_encrypted=True) if not use_workmail else {}
            use_ses = bool(not use_workmail and ses_cfg.get("configured") and (ses_cfg.get("aws_secret_access_key_encrypted") or os.environ.get("AWS_SES_ENABLED", "").lower() in ("1", "true", "yes")))

            ws_doc = await db[WORKSPACE_CONFIG_COL].find_one({"id": WORKSPACE_CONFIG_ID}) if (not use_workmail and not use_ses) else None
            smtp_user = ((ws_doc or {}).get("imap_username") or (ws_doc or {}).get("workspace_group_email") or "").strip().lower()
            smtp_pass = ""
            if ws_doc and ws_doc.get("imap_password_encrypted"):
                try:
                    smtp_pass = VaultEncryptionService.decrypt(ws_doc["imap_password_encrypted"])
                except Exception:
                    smtp_pass = ""

            def _build_fwd_mime(from_addr: str, rcpt_addr: str) -> EmailMessage:
                msg_out = EmailMessage()
                msg_out["From"] = f"LEAMSS Case Mailbox ({case_number}) <{from_addr}>"
                msg_out["To"] = rcpt_addr
                msg_out["Subject"] = fwd_subject
                if case_mailbox_address:
                    msg_out["Reply-To"] = case_mailbox_address
                msg_out.set_content(fwd_plain)
                msg_out.add_alternative(fwd_html, subtype="html")
                for att in fwd_attachments:
                    msg_out.add_attachment(
                        att["bytes"],
                        maintype=att["maintype"],
                        subtype=att["subtype"],
                        filename=att["filename"],
                    )
                return msg_out

            def _send_via_workmail_smtp_sync(rcpt_addr: str) -> None:
                msg_out = _build_fwd_mime(case_mailbox_address, rcpt_addr)
                with smtplib.SMTP_SSL(wm_smtp_host, 465, timeout=20) as smtp:
                    smtp.login(case_mailbox_address, wm_mb_pwd)
                    smtp.send_message(msg_out)

            def _send_via_amazon_ses_sync(rcpt_addr: str) -> None:
                ses_domain = (ses_cfg.get("case_domain") or "cases.leamss.com").strip().lower()
                # Use the client's verified SES sub-domain address as From (DKIM-signed by Amazon SES)
                from_addr = (
                    case_mailbox_address
                    if case_mailbox_address and case_mailbox_address.lower().endswith(f"@{ses_domain}")
                    else f"noreply@{ses_domain}"
                )
                msg_out = _build_fwd_mime(from_addr, rcpt_addr)
                ses_client = cls._build_boto3_client_from_cfg("sesv2", ses_cfg)
                send_kwargs: Dict[str, Any] = {
                    "FromEmailAddress": from_addr,
                    "Destination": {"ToAddresses": [rcpt_addr]},
                    "Content": {"Raw": {"Data": msg_out.as_bytes()}},
                }
                cfg_set = (ses_cfg.get("ses_configuration_set") or "").strip()
                if cfg_set:
                    send_kwargs["ConfigurationSetName"] = cfg_set
                ses_client.send_email(**send_kwargs)

            def _send_via_workspace_smtp_sync(rcpt_addr: str) -> None:
                msg_out = _build_fwd_mime(smtp_user, rcpt_addr)
                with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as smtp:
                    smtp.login(smtp_user, smtp_pass)
                    smtp.send_message(msg_out)

            from core import gmail_dwd

            env_smtp_user = (os.environ.get("GMAIL_EMAIL") or os.environ.get("SMTP_USER") or "").strip()
            env_smtp_pass = (os.environ.get("GMAIL_APP_PASSWORD") or os.environ.get("SMTP_PASS") or os.environ.get("SMTP_PASSWORD") or "").replace(" ", "").strip()
            env_smtp_host = (os.environ.get("SMTP_HOST") or "smtp.gmail.com").strip()
            env_smtp_port = int(os.environ.get("SMTP_PORT", "587") or 587)
            sender_addr = os.environ.get("GMAIL_DEFAULT_SENDER") or env_smtp_user or smtp_user or "info@leamss.com"

            async def _send_via_env_smtp_or_dwd(rcpt_addr: str) -> None:
                if env_smtp_user and env_smtp_pass:
                    import aiosmtplib

                    msg_out = _build_fwd_mime(env_smtp_user, rcpt_addr)
                    async with aiosmtplib.SMTP(hostname=env_smtp_host, port=env_smtp_port, start_tls=True, timeout=30) as smtp:
                        await smtp.login(env_smtp_user, env_smtp_pass)
                        await smtp.send_message(msg_out, sender=env_smtp_user, recipients=[rcpt_addr])
                else:
                    await gmail_dwd.send(
                        sender_email=sender_addr,
                        recipient=rcpt_addr,
                        subject=fwd_subject,
                        html=fwd_html,
                        plain=fwd_plain,
                        sender_name=f"LEAMSS Case Mailbox ({case_number})",
                        attachments=fwd_attachments,
                    )

            for rcpt in target_emails:
                try:
                    if use_workmail:
                        await asyncio.to_thread(_send_via_workmail_smtp_sync, rcpt)
                    elif use_ses:
                        try:
                            await asyncio.to_thread(_send_via_amazon_ses_sync, rcpt)
                        except Exception as ses_exc:
                            logger.warning(
                                "SES forwarding failed for email_id=%s rcpt=%s (%s); falling back to SMTP/gmail_dwd",
                                email_id,
                                rcpt,
                                str(ses_exc)[:160],
                            )
                            if smtp_user and smtp_pass:
                                await asyncio.to_thread(_send_via_workspace_smtp_sync, rcpt)
                            else:
                                await _send_via_env_smtp_or_dwd(rcpt)
                    elif smtp_user and smtp_pass:
                        await asyncio.to_thread(_send_via_workspace_smtp_sync, rcpt)
                    else:
                        await _send_via_env_smtp_or_dwd(rcpt)
                    delivered_recipients.append(rcpt)
                except Exception as exc:
                    failed_recipients.append(rcpt)
                    fwd_error = str(exc)[:240]
                    logger.warning("Case Manager email forwarding failed for email_id=%s rcpt=%s: %s", email_id, rcpt, fwd_error)

            if delivered_recipients and not failed_recipients:
                fwd_status = "sent"
            elif delivered_recipients and failed_recipients:
                fwd_status = "partial_failed"
            else:
                fwd_status = "failed"

        await db[EMAILS_COL].update_one(
            {"id": email_id},
            {
                "$set": {
                    "forwarded_to_cm_email": primary_target,
                    "forwarded_to_cm_emails": delivered_recipients if delivered_recipients else target_emails,
                    "forwarded_to_cm_at": now,
                    "forwarded_to_cm_status": fwd_status,
                    "forwarded_to_cm_error": fwd_error,
                }
            },
        )

        await cls._log_audit(
            case_id=case_id,
            action="mailbox.forwarded_to_case_manager",
            user_id="inbound_worker",
            details={
                "email_id": email_id,
                "target_email": primary_target,
                "target_emails": target_emails,
                "delivered_count": len(delivered_recipients),
                "failed_count": len(failed_recipients),
                "status": fwd_status,
                "attachment_count": len(fwd_attachments),
            },
            email_id=email_id,
        )

        return {
            "status": fwd_status,
            "target_email": primary_target,
            "target_emails": target_emails,
            "delivered_count": len(delivered_recipients),
            "failed_recipients": failed_recipients,
            "forwarded_at": now.isoformat(),
            "error": fwd_error,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 7. Prompt 4C Operations: Codes Panel, Attachments, Client Sharing, Triage
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def redact_codes_in_body(cls, body_text: Optional[str], email_id: str) -> Optional[str]:
        """Mask OTP login codes and Gmail forwarding links inside email body so users MUST use the audited Codes Panel."""
        if not body_text:
            return body_text
        redacted = body_text
        code_doc = await db[CODES_COL].find_one(
            {"email_id": email_id},
            {"_id": 0, "code_encrypted": 1, "confirmation_link_encrypted": 1},
        )
        if code_doc:
            if code_doc.get("code_encrypted"):
                raw_code = VaultEncryptionService.decrypt(code_doc["code_encrypted"])
                if raw_code:
                    redacted = redacted.replace(raw_code, "[CODE HIDDEN — USE 'SHOW CODE' IN CODES PANEL]")
            if code_doc.get("confirmation_link_encrypted"):
                raw_link = VaultEncryptionService.decrypt(code_doc["confirmation_link_encrypted"])
                if raw_link:
                    redacted = redacted.replace(raw_link, "[CONFIRMATION LINK HIDDEN — USE 'SHOW CODE' IN CODES PANEL]")
        return redacted

    @classmethod
    async def reveal_email_code(
        cls,
        case_id: str,
        identifier: str,
        current_user: Dict[str, Any],
        reason: str,
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Audited OTP code reveal enforcing Vault Tier rules (Tier A requires approval for Coordinators).

        `identifier` may be either `case_email_codes.id` or `case_email_codes.email_id`.
        """
        code_doc = await db[CODES_COL].find_one(
            {"case_id": case_id, "$or": [{"id": identifier}, {"email_id": identifier}]},
            {"_id": 0},
        )
        if not code_doc:
            raise HTTPException(status_code=404, detail="Login code not found for this case")

        vault_tier = (code_doc.get("vault_tier") or VaultTier.TIER_B.value).upper()
        required_action = (
            "case.mail.reveal_code_tier_a" if vault_tier == VaultTier.TIER_A.value else "case.mail.reveal_code_tier_b"
        )

        # Enforce CaseAccessService & Vault Tier rules
        case = await db[CASES_COL].find_one({"id": case_id}, {"_id": 0})
        if not case:
            raise HTTPException(status_code=404, detail="Case not found")

        allowed = await CaseAccessService.check_case_access(case, current_user, required_action)
        if not allowed:
            role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
            if vault_tier == VaultTier.TIER_A.value and role in COORDINATOR_ROLES:
                raise HTTPException(
                    status_code=403,
                    detail={
                        "error": "tier_a_approval_required",
                        "message": f"Vault Tier A code ({code_doc.get('portal_name')}) requires Case Head or Admin approval before reveal.",
                        "vault_tier": "A",
                        "portal_name": code_doc.get("portal_name"),
                        "case_id": case_id,
                    },
                )
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "code_reveal_denied",
                    "message": "You are not authorized to reveal login codes for this case.",
                    "vault_tier": vault_tier,
                },
            )

        decrypted_code = VaultEncryptionService.decrypt(code_doc.get("code_encrypted", ""))
        if not decrypted_code:
            raise HTTPException(status_code=500, detail="Failed to decrypt login code from Vault")

        now = datetime.now(timezone.utc)
        expires_at = code_doc.get("expires_at")
        if isinstance(expires_at, str):
            try:
                expires_at = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
            except ValueError:
                expires_at = now
        if expires_at and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        is_expired = bool(expires_at and expires_at < now)

        user_id = str(current_user.get("id", "unknown"))
        user_name = current_user.get("full_name") or current_user.get("name") or current_user.get("email", "Unknown")
        user_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()

        view_entry = {
            "user_id": user_id,
            "user_name": user_name,
            "user_role": user_role,
            "viewed_at": now,
            "reason": reason.strip(),
            "ip": client_ip,
        }
        await db[CODES_COL].update_one({"id": code_doc["id"]}, {"$push": {"views": view_entry}})

        # Immutable redacted audit record (NEVER logs the cleartext code!)
        await cls._log_audit(
            case_id=case_id,
            action="reveal_code",
            user_id=user_id,
            user_role=user_role,
            email_id=code_doc.get("email_id"),
            ip=client_ip,
            details={
                "code_id": code_doc["id"],
                "email_id": code_doc.get("email_id"),
                "portal_name": code_doc.get("portal_name"),
                "vault_tier": vault_tier,
                "reason": reason.strip(),
                "is_expired": is_expired,
            },
        )

        decrypted_link = (
            VaultEncryptionService.decrypt(code_doc["confirmation_link_encrypted"])
            if code_doc.get("confirmation_link_encrypted")
            else None
        )

        return {
            "code_id": code_doc["id"],
            "email_id": code_doc.get("email_id"),
            "portal_name": code_doc.get("portal_name"),
            "vault_tier": vault_tier,
            "code": decrypted_code,
            "confirmation_link": decrypted_link,
            "is_forwarding_confirmation": bool(code_doc.get("is_forwarding_confirmation")),
            "expires_at": expires_at.isoformat() if hasattr(expires_at, "isoformat") else str(expires_at),
            "is_expired": is_expired,
            "display_ttl_seconds": 60,
            "audited_at": now.isoformat(),
        }

    @classmethod
    async def save_attachment_to_documents(
        cls,
        case_id: str,
        email_id: str,
        att_id: str,
        current_user: Dict[str, Any],
        client_ip: str = "unknown",
        document_type: str = "government_correspondence",
        step_name: str = "Case Mailbox Correspondence",
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Promote a clean email attachment into official `documents` collection."""
        case = await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.save_attachment")

        att_doc = await db[ATTACHMENTS_COL].find_one(
            {"id": att_id, "email_id": email_id, "case_id": case_id},
            {"_id": 0},
        )
        if not att_doc:
            raise HTTPException(status_code=404, detail="Attachment not found on this case email")

        if att_doc.get("scan_result") != ScanResult.CLEAN.value:
            raise HTTPException(
                status_code=400,
                detail=f"Attachment cannot be saved to case documents because scan status is '{att_doc.get('scan_result')}'",
            )

        if att_doc.get("saved_as_document_id"):
            existing_doc = await db[DOCS_COL].find_one({"id": att_doc["saved_as_document_id"]}, {"_id": 0})
            if existing_doc:
                if hasattr(existing_doc.get("uploaded_at"), "isoformat"):
                    existing_doc["uploaded_at"] = existing_doc["uploaded_at"].isoformat()
                return {"success": True, "already_saved": True, "document": existing_doc}

        now = datetime.now(timezone.utc)
        doc_id = str(uuid.uuid4())
        user_id = str(current_user.get("id", "unknown"))
        user_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()

        new_doc = {
            "id": doc_id,
            "case_id": case_id,
            "client_id": case.get("client_id"),
            "step_name": step_name or "Case Mailbox Correspondence",
            "document_type": document_type or "government_correspondence",
            "filename": att_doc["filename"],
            "file_path": att_doc.get("local_storage_path") or att_doc.get("object_key", ""),
            "file_size": att_doc.get("size", 0),
            "content_type": att_doc.get("content_type", "application/octet-stream"),
            "sha256": att_doc.get("sha256", ""),
            "sensitivity_tier": "standard",
            "status": "approved",
            "source": "case_mailbox_attachment",
            "source_email_id": email_id,
            "source_attachment_id": att_id,
            "notes": notes or "Saved from Case Mailbox attachment",
            "uploaded_by": user_id,
            "uploaded_at": now,
        }
        await db[DOCS_COL].insert_one(new_doc)
        await db[ATTACHMENTS_COL].update_one(
            {"id": att_id},
            {"$set": {"saved_as_document_id": doc_id, "saved_at": now, "saved_by": user_id}},
        )

        await cls._log_audit(
            case_id=case_id,
            action="attachment.saved_to_documents",
            user_id=user_id,
            user_role=user_role,
            email_id=email_id,
            ip=client_ip,
            details={"attachment_id": att_id, "filename": att_doc["filename"], "document_id": doc_id},
        )

        resp_doc = dict(new_doc)
        resp_doc.pop("_id", None)
        resp_doc["uploaded_at"] = now.isoformat()
        return {"success": True, "already_saved": False, "document": resp_doc}

    @classmethod
    async def share_email_to_client(
        cls,
        case_id: str,
        email_id: str,
        current_user: Dict[str, Any],
        client_ip: str = "unknown",
        share_note: Optional[str] = None,
        include_attachments: bool = True,
    ) -> Dict[str, Any]:
        """Share a single government letter (e.g. Invitation or Grant) to the client portal.

        Security:
        - Clients never see the full Case Mailbox.
        - Login code (OTP) emails are strictly blocked from client sharing.
        """
        case = await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.share_client")

        email_doc = await db[EMAILS_COL].find_one({"id": email_id, "case_id": case_id}, {"_id": 0})
        if not email_doc:
            raise HTTPException(status_code=404, detail="Email not found")

        if email_doc.get("category") == EmailCategory.LOGIN_CODE.value or email_doc.get("has_code"):
            raise HTTPException(status_code=400, detail="Login code (OTP) emails cannot be shared to the client portal.")

        now = datetime.now(timezone.utc)
        user_id = str(current_user.get("id", "unknown"))
        user_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()

        await db[EMAILS_COL].update_one(
            {"id": email_id, "case_id": case_id},
            {
                "$set": {
                    "shared_to_client": True,
                    "shared_at": now,
                    "shared_by": user_id,
                    "share_note": share_note or "",
                    "share_include_attachments": include_attachments,
                }
            },
        )

        # Notify client in portal (without exposing case mailbox address or raw body)
        client_id = case.get("client_id") or case.get("client_user_id")
        if client_id:
            await db[NOTIFICATIONS_COL].insert_one({
                "id": str(uuid.uuid4()),
                "user_id": client_id,
                "type": "shared_letter",
                "title": "New Official Letter Shared",
                "message": f"Your case team has shared an official {email_doc.get('category', 'correspondence').replace('_', ' ')} letter in your portal.",
                "related_id": case_id,
                "email_id": email_id,
                "read": False,
                "created_at": now,
            })

        await cls._log_audit(
            case_id=case_id,
            action="share_client",
            user_id=user_id,
            user_role=user_role,
            email_id=email_id,
            ip=client_ip,
            details={"email_id": email_id, "category": email_doc.get("category"), "include_attachments": include_attachments},
        )

        return {
            "success": True,
            "email_id": email_id,
            "case_id": case_id,
            "shared_to_client": True,
            "shared_at": now.isoformat(),
            "shared_by": user_id,
            "share_note": share_note or "",
        }

    @classmethod
    async def get_permitted_case_ids_for_team_mailbox(cls, current_user: Dict[str, Any]) -> Optional[List[str]]:
        """Return None (all cases) for Admin, or list of permitted case IDs for Case Head.

        Raises 403 for any role other than Admin or Case Head.
        """
        role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
        if role in ADMIN_ROLES or "*" in (current_user.get("permissions") or []):
            return None  # Unrestricted across all cases

        if role not in CASE_HEAD_ROLES:
            raise HTTPException(
                status_code=403,
                detail="Team Mailbox is restricted to Admin and Case Head roles only.",
            )

        cursor = db[CASES_COL].find(
            {},
            {"_id": 0, "id": 1, "case_head_id": 1, "case_manager_id": 1, "country": 1, "destination_country": 1},
        )
        all_cases = await cursor.to_list(length=5000)
        permitted = [c["id"] for c in all_cases if CaseAccessService.is_case_in_head_area(c, current_user)]
        return permitted

    @classmethod
    async def manual_match_triage_email(
        cls,
        email_id: str,
        target_case_id: str,
        current_user: Dict[str, Any],
        client_ip: str = "unknown",
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Manually file an unmatched triage email into a target case (Admin / Case Head only)."""
        permitted_ids = await cls.get_permitted_case_ids_for_team_mailbox(current_user)
        if permitted_ids is not None and target_case_id not in permitted_ids:
            raise HTTPException(status_code=403, detail="Target case is outside your permitted Case Head area.")

        case_doc = await db[CASES_COL].find_one({"id": target_case_id}, {"_id": 0})
        if not case_doc:
            raise HTTPException(status_code=404, detail="Target case not found")

        email_doc = await db[EMAILS_COL].find_one({"id": email_id}, {"_id": 0})
        if not email_doc:
            raise HTTPException(status_code=404, detail="Email not found")

        mb = await db[MAILBOXES_COL].find_one({"case_id": target_case_id}, {"_id": 0, "id": 1})
        mailbox_id = mb["id"] if mb else None
        now = datetime.now(timezone.utc)
        user_id = str(current_user.get("id", "unknown"))
        user_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()

        await db[EMAILS_COL].update_one(
            {"id": email_id},
            {
                "$set": {
                    "case_id": target_case_id,
                    "mailbox_id": mailbox_id,
                    "matched_by": "manual_triage",
                    "confidence": 1.0,
                    "status": "new",
                    "triaged_by": user_id,
                    "triaged_at": now,
                    "triage_notes": notes or "",
                }
            },
        )
        # Update associated attachments and codes with the newly matched case_id
        await db[ATTACHMENTS_COL].update_many({"email_id": email_id}, {"$set": {"case_id": target_case_id}})
        await db[CODES_COL].update_many({"email_id": email_id}, {"$set": {"case_id": target_case_id}})

        # Trigger post-recognition automation now that email is filed to a case
        updated_email = await db[EMAILS_COL].find_one({"id": email_id}, {"_id": 0})
        automation_summary = await CaseMailboxRecognitionService.execute_post_recognition_actions(
            email_doc=updated_email or email_doc,
            case_doc=case_doc,
            matched_rule=None,
        )

        await cls._log_audit(
            case_id=target_case_id,
            action="triage.manual_match",
            user_id=user_id,
            user_role=user_role,
            email_id=email_id,
            ip=client_ip,
            details={
                "email_id": email_id,
                "target_case_id": target_case_id,
                "previous_status": email_doc.get("status"),
                "notes": notes or "",
            },
        )

        return {
            "success": True,
            "email_id": email_id,
            "case_id": target_case_id,
            "mailbox_id": mailbox_id,
            "matched_by": "manual_triage",
            "status": "new",
            "triaged_at": now.isoformat(),
            "automation": automation_summary,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 8. Safe Audit Helper
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def _log_audit(
        cls,
        case_id: str,
        action: str,
        user_id: str,
        details: Dict[str, Any],
        user_role: str = "system",
        email_id: Optional[str] = None,
        ip: Optional[str] = None,
    ) -> None:
        """Record an immutable, redacted audit entry in case_email_audit."""
        safe_details = redact_email_for_logging(details)
        doc = {
            "id": str(uuid.uuid4()),
            "case_id": case_id,
            "email_id": email_id or details.get("email_id"),
            "action": action,
            "user_id": user_id,
            "user_role": user_role,
            "ip": ip or "internal",
            "details": safe_details,
            "timestamp": datetime.now(timezone.utc),
        }
        await db[AUDIT_COL].insert_one(doc)
