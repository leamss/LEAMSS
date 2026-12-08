"""Case Mailbox API Router (Prompt 4B Inbound + Prompt 4C Screens, Codes, Team Mailbox, Triage & Recognition).

Implements Developer Brief Module M Section 7:
- Mailbox Management:
  - POST /api/case-workspace/{case_id}/mailbox
  - GET  /api/case-workspace/{case_id}/mailbox
  - POST /api/case-workspace/mailboxes/bulk-create
- Inbound Webhook:
  - POST /api/case-mailbox/webhook/inbound
- Case -> Emails Tab:
  - GET    /api/case-workspace/{case_id}/emails (inbox | sent | drafts | all, search, labels, folder counts)
  - POST   /api/case-workspace/{case_id}/emails/drafts
  - DELETE /api/case-workspace/{case_id}/emails/drafts/{draft_id}
  - GET    /api/case-workspace/{case_id}/emails/{email_id} (Vault decrypt + OTP body redaction + audit)
  - POST   /api/case-workspace/{case_id}/emails/{email_id}/attachments/{att_id}/save-to-documents
  - POST   /api/case-workspace/{case_id}/emails/{email_id}/share-to-client
  - GET    /api/case-workspace/{case_id}/shared-letters (Client-safe shared letters only)
- Codes Panel (Vault Tiered OTP Reveal):
  - GET  /api/case-workspace/{case_id}/codes
  - GET  /api/case-workspace/{case_id}/emails/{email_id}/code
  - POST /api/case-workspace/{case_id}/emails/{email_id}/code/reveal
  - POST /api/case-workspace/{case_id}/codes/{code_id}/reveal
- Team Mailbox & Triage Queue (Admin & Case Head only):
  - GET  /api/team-mailbox
  - POST /api/team-mailbox/{email_id}/assign
  - POST /api/team-mailbox/{email_id}/status
  - GET  /api/team-mailbox/triage
  - POST /api/team-mailbox/triage/{email_id}/match
- Recognition Rules (Admin-configurable per country) & My Today:
  - GET    /api/case-mailbox/recognition-rules
  - POST   /api/case-mailbox/recognition-rules
  - PUT    /api/case-mailbox/recognition-rules/{rule_id}
  - DELETE /api/case-mailbox/recognition-rules/{rule_id}
  - GET    /api/case-mailbox/my-today
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
from pathlib import Path
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

import jwt
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from core.database import db
from core.auth import get_current_user, is_compliance_or_legal_user, JWT_SECRET
from core.case_access_service import (
    CaseAccessService,
    ADMIN_ROLES,
    CASE_HEAD_ROLES,
    COORDINATOR_ROLES,
)
from core.vault_service import VaultEncryptionService
from core.case_mailbox_models import (
    CaseMailboxCreate,
    CaseMailboxUpdate,
    WorkMailConfigUpdate,
    RevealWebmailCredentialsRequest,
    WebmailLoginRequest,
    WebmailSendRequest,
    WebmailDraftRequest,
    WebmailMessagePatchRequest,
    SesMailboxConfigUpdate,
    WorkspaceMailboxConfigUpdate,
    BulkCreateMailboxRequest,
    SaveAttachmentRequest,
    ShareToClientRequest,
    RevealCodeRequest,
    TeamMailboxAssignRequest,
    TeamMailboxStatusRequest,
    TriageMatchRequest,
    DraftEmailCreate,
    RecognitionRuleCreate,
    RecognitionRuleUpdate,
    OutboundEmailSendPayload,
    CoordinatorSendPermissionRequest,
    DailySendLimitUpdateRequest,
    MailboxMigrationCreate,
    PortalRegistrationUpdate,
    VerifyForwardingRequest,
    RetireMailboxRequest,
    EmailCategory,
    VaultTier,
    _REF_NUM_REGEX,
)
from services.case_mailbox_service import (
    CaseMailboxService,
    MAILBOXES_COL,
    EMAILS_COL,
    ATTACHMENTS_COL,
    CODES_COL,
    AUDIT_COL,
    MIGRATION_COL,
    CASES_COL,
    NOTIFICATIONS_COL,
)
from services.case_mailbox_recognition import (
    CaseMailboxRecognitionService,
    TASKS_COL,
)
from services.case_mailbox_outbound import CaseMailboxOutboundService
from services.case_mailbox_migration import (
    CaseMailboxMigrationService,
    IMPORT_JOBS_COL,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="", tags=["Case Mailbox (Section 7)"])


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _iso(val: Any) -> Any:
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return val


def _is_admin(user: Dict[str, Any]) -> bool:
    role = (user.get("rbac_role") or user.get("role") or "").lower()
    return role in ADMIN_ROLES or "*" in (user.get("permissions") or [])


def _is_admin_or_case_head(user: Dict[str, Any]) -> bool:
    role = (user.get("rbac_role") or user.get("role") or "").lower()
    return _is_admin(user) or role in CASE_HEAD_ROLES


def _can_manage_case_mailbox(user: Dict[str, Any]) -> bool:
    """Allow Admin, Case Head, and Compliance/Legal staff to allocate mailboxes and manage webmail logins."""
    return _is_admin_or_case_head(user) or is_compliance_or_legal_user(user)


# ─────────────────────────────────────────────────────────────────────────────
# 1. Mailbox Address Management & Google Workspace Group Integration
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/case-workspace/{case_id}/mailbox")
async def create_case_mailbox(
    case_id: str,
    payload: CaseMailboxCreate,
    current_user: dict = Depends(get_current_user),
):
    """Allocate a client mailbox address and webmail login for a case (Admin, Case Head & Compliance/Legal)."""
    if not _can_manage_case_mailbox(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin, Case Head, or Compliance/Legal staff may create Client Case Mailboxes.",
        )
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.create_address")

    try:
        mailbox = await CaseMailboxService.create_mailbox_for_case(
            case_id=case_id,
            applicant_id=payload.applicant_id,
            first_name=payload.first_name,
            last_name=payload.last_name,
            actor_id=current_user.get("id", "unknown"),
            legacy_addresses=payload.legacy_addresses,
            custom_domain=payload.custom_domain,
            custom_address=payload.custom_address,
            workspace_group_email=payload.workspace_group_email,
            forward_to_email=payload.forward_to_email,
            forward_to_emails=payload.forward_to_emails,
            forwarding_enabled=payload.forwarding_enabled,
            mailbox_password=payload.mailbox_password,
            provision_in_workmail=payload.provision_in_workmail,
        )
        return {
            "success": True,
            "mailbox": {
                "id": mailbox["id"],
                "address": mailbox["address"],
                "case_id": mailbox["case_id"],
                "applicant_id": mailbox["applicant_id"],
                "status": mailbox["status"],
                "legacy_addresses": mailbox.get("legacy_addresses", []),
                "workspace_group_email": mailbox.get("workspace_group_email"),
                "forward_to_email": mailbox.get("forward_to_email"),
                "forward_to_emails": mailbox.get("forward_to_emails") or ([] if not mailbox.get("forward_to_email") else [mailbox["forward_to_email"]]),
                "forwarding_enabled": mailbox.get("forwarding_enabled", True),
                "has_mailbox_password": bool(mailbox.get("has_mailbox_password")),
                "workmail_user_id": mailbox.get("workmail_user_id"),
                "webmail_url": mailbox.get("webmail_url") or "",
                "created_at": _iso(mailbox["created_at"]),
            },
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Failed to create mailbox for case %s: %s", case_id, e)
        raise HTTPException(status_code=500, detail="Internal error creating mailbox")


@router.patch("/case-workspace/{case_id}/mailbox/{mailbox_id}")
async def update_case_mailbox(
    case_id: str,
    mailbox_id: str,
    payload: CaseMailboxUpdate,
    current_user: dict = Depends(get_current_user),
):
    """Update Client Case Mailbox address, multiple Case Manager forwarding emails, encrypted WorkMail password, or status."""
    if not _can_manage_case_mailbox(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin, Case Head, or Compliance/Legal staff may edit Client Case Mailbox or forwarding settings.",
        )
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.manage")

    try:
        updated = await CaseMailboxService.update_mailbox_config(
            case_id=case_id,
            mailbox_id=mailbox_id,
            actor_id=current_user.get("id", "unknown"),
            address=payload.address,
            forward_to_email=payload.forward_to_email,
            forward_to_emails=payload.forward_to_emails,
            forwarding_enabled=payload.forwarding_enabled,
            workspace_group_email=payload.workspace_group_email,
            legacy_addresses=payload.legacy_addresses,
            status=payload.status,
            mailbox_password=payload.mailbox_password,
        )
        updated["created_at"] = _iso(updated.get("created_at"))
        updated["updated_at"] = _iso(updated.get("updated_at"))
        return {"success": True, "mailbox": updated}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/case-workspace/{case_id}/mailbox/{mailbox_id}/reveal-webmail-credentials")
async def reveal_case_mailbox_webmail_credentials(
    case_id: str,
    mailbox_id: str,
    payload: RevealWebmailCredentialsRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Audited reveal of a client's standalone Chrome Webmail login + password."""
    if not _can_manage_case_mailbox(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin, Case Head, or Compliance/Legal staff may reveal standalone client webmail login credentials.",
        )
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.manage")
    try:
        creds = await CaseMailboxService.reveal_mailbox_webmail_credentials(
            case_id=case_id,
            mailbox_id=mailbox_id,
            actor_id=current_user.get("id", "unknown"),
            reason=payload.reason,
            client_ip=_get_client_ip(request),
        )
        return {"success": True, "credentials": creds}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/case-workspace/{case_id}/mailbox")
async def list_case_mailboxes(
    case_id: str,
    current_user: dict = Depends(get_current_user),
):
    """List active and legacy mailboxes associated with a case (Staff with mailbox access only; never returns encrypted password)."""
    case = await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")

    cursor = db[MAILBOXES_COL].find({"case_id": case_id}, {"_id": 0})
    mailboxes = await cursor.to_list(length=100)
    assigned_cm_emails = await CaseMailboxService.resolve_assigned_case_manager_emails(case)
    assigned_cm_email = assigned_cm_emails[0] if assigned_cm_emails else None
    wm_cfg = await CaseMailboxService.get_workmail_config()
    ses_cfg = await CaseMailboxService.get_ses_config()
    ws_cfg = await CaseMailboxService.get_workspace_config()
    active_domain = (
        wm_cfg.get("case_domain") if wm_cfg.get("configured")
        else (ses_cfg.get("case_domain") if ses_cfg.get("configured")
              else (ws_cfg.get("case_domain") if ws_cfg.get("configured") else "cases.leamss.com"))
    )

    for mb in mailboxes:
        mb["created_at"] = _iso(mb.get("created_at"))
        mb["updated_at"] = _iso(mb.get("updated_at"))
        mb["has_mailbox_password"] = bool(mb.pop("mailbox_password_encrypted", None))
        if not mb.get("webmail_url") and wm_cfg.get("webmail_url"):
            mb["webmail_url"] = wm_cfg.get("webmail_url")
        explicit_list: List[str] = []
        try:
            explicit_list = CaseMailboxService._normalize_email_list(
                mb.get("forward_to_emails"),
                mb.get("forward_to_email"),
            )
        except ValueError:
            explicit_list = [e for e in (mb.get("forward_to_emails") or []) if e]
        mb["forward_to_emails"] = explicit_list
        effective_list = explicit_list if explicit_list else list(assigned_cm_emails)
        mb["effective_forward_to_emails"] = effective_list
        mb["effective_forward_to_email"] = effective_list[0] if effective_list else None
        if "forwarding_enabled" not in mb:
            mb["forwarding_enabled"] = True

    active_provider = (
        "amazon_workmail" if wm_cfg.get("configured")
        else ("amazon_ses" if ses_cfg.get("configured") else "google_workspace")
    )

    return {
        "case_id": case_id,
        "mailboxes": mailboxes,
        "count": len(mailboxes),
        "can_manage_mailbox": _can_manage_case_mailbox(current_user),
        "can_configure_ses": _is_admin(current_user),
        "assigned_case_manager_email": assigned_cm_email,
        "assigned_case_manager_emails": assigned_cm_emails,
        "workmail_summary": {
            "provider": "amazon_workmail",
            "configured": wm_cfg.get("configured", False),
            "case_domain": wm_cfg.get("case_domain", "cases.leamss.com"),
            "aws_region": wm_cfg.get("aws_region", "eu-west-1"),
            "organization_id": wm_cfg.get("organization_id", ""),
            "webmail_url": wm_cfg.get("webmail_url", ""),
            "imap_host": wm_cfg.get("imap_host", "imap.mail.eu-west-1.awsapps.com"),
            "smtp_host": wm_cfg.get("smtp_host", "smtp.mail.eu-west-1.awsapps.com"),
            "sync_enabled": wm_cfg.get("sync_enabled", False),
            "last_synced_at": wm_cfg.get("last_synced_at"),
            "last_sync_status": wm_cfg.get("last_sync_status"),
        },
        "ses_summary": {
            "provider": "amazon_ses",
            "configured": ses_cfg.get("configured", False),
            "case_domain": ses_cfg.get("case_domain", "cases.leamss.com"),
            "aws_region": ses_cfg.get("aws_region", "ap-southeast-2"),
            "s3_bucket": ses_cfg.get("s3_bucket", ""),
            "inbound_mx_endpoint": ses_cfg.get("inbound_mx_endpoint", "inbound-smtp.ap-southeast-2.amazonaws.com"),
            "sync_enabled": ses_cfg.get("sync_enabled", False),
            "last_synced_at": ses_cfg.get("last_synced_at"),
            "last_sync_status": ses_cfg.get("last_sync_status"),
        },
        "workspace_summary": {
            "provider": active_provider,
            "configured": wm_cfg.get("configured", False) or ses_cfg.get("configured", False) or ws_cfg.get("configured", False),
            "case_domain": active_domain,
            "workspace_group_email": ws_cfg.get("workspace_group_email", f"cases@{active_domain}"),
            "aws_region": wm_cfg.get("aws_region", "eu-west-1") if wm_cfg.get("configured") else ses_cfg.get("aws_region", "ap-southeast-2"),
            "webmail_url": wm_cfg.get("webmail_url", ""),
            "organization_id": wm_cfg.get("organization_id", ""),
            "s3_bucket": ses_cfg.get("s3_bucket", ""),
            "sync_enabled": wm_cfg.get("sync_enabled", False) if wm_cfg.get("configured") else (ses_cfg.get("sync_enabled", False) if ses_cfg.get("configured") else ws_cfg.get("sync_enabled", False)),
            "last_synced_at": wm_cfg.get("last_synced_at") if wm_cfg.get("configured") else (ses_cfg.get("last_synced_at") if ses_cfg.get("configured") else ws_cfg.get("last_synced_at")),
            "last_sync_status": wm_cfg.get("last_sync_status") if wm_cfg.get("configured") else (ses_cfg.get("last_sync_status") if ses_cfg.get("configured") else ws_cfg.get("last_sync_status")),
        },
    }


@router.post("/case-workspace/mailboxes/bulk-create")
async def bulk_create_mailboxes(
    payload: BulkCreateMailboxRequest,
    current_user: dict = Depends(get_current_user),
):
    """Bulk-create portal mailboxes for all existing cases without one (Admin/Case Head only)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(status_code=403, detail="Only Admin or Case Head may bulk-create mailboxes")

    result = await CaseMailboxService.bulk_create_mailboxes_for_existing_cases(
        actor_id=current_user.get("id", "admin"),
        dry_run=payload.dry_run,
    )
    return result


@router.get("/case-mailbox/workmail-config")
async def get_amazon_workmail_config(current_user: dict = Depends(get_current_user)):
    """Get Amazon WorkMail organization configuration (Admin & Case Head only; never exposes plaintext AWS secret)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin or Case Head may view Amazon WorkMail settings.",
        )
    return await CaseMailboxService.get_workmail_config()


@router.put("/case-mailbox/workmail-config")
async def save_amazon_workmail_config(
    payload: WorkMailConfigUpdate,
    current_user: dict = Depends(get_current_user),
):
    """Save Amazon WorkMail organization configuration with Vault-encrypted AWS Secret Key (Admin & Case Head only)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin or Case Head may update Amazon WorkMail settings.",
        )
    try:
        cfg = await CaseMailboxService.save_workmail_config(
            case_domain=payload.case_domain,
            aws_region=payload.aws_region,
            organization_id=payload.organization_id,
            webmail_url=payload.webmail_url,
            aws_access_key_id=payload.aws_access_key_id,
            aws_secret_access_key=payload.aws_secret_access_key,
            sync_enabled=payload.sync_enabled,
            default_forward_enabled=payload.default_forward_enabled,
            actor_id=current_user.get("id", "admin"),
        )
        return {"success": True, "config": cfg}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/case-mailbox/workmail-sync")
async def trigger_amazon_workmail_sync(
    limit: int = Query(20, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    """Sync inbound government emails from all active client Amazon WorkMail mailboxes & forward to Case Managers (Admin & Case Head only)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin or Case Head may trigger Amazon WorkMail sync.",
        )
    try:
        return await CaseMailboxService.sync_from_amazon_workmail(
            actor_id=current_user.get("id", "admin"),
            limit=limit,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/case-mailbox/ses-config")
async def get_amazon_ses_mailbox_config(current_user: dict = Depends(get_current_user)):
    """Get Amazon SES + S3 Client Case Mailbox configuration (Admin & Case Head only; never exposes plaintext AWS secret)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin or Case Head may view Amazon SES mailbox settings.",
        )
    return await CaseMailboxService.get_ses_config()


@router.put("/case-mailbox/ses-config")
async def save_amazon_ses_mailbox_config(
    payload: SesMailboxConfigUpdate,
    current_user: dict = Depends(get_current_user),
):
    """Save Amazon SES + S3 Client Case Mailbox configuration with Vault-encrypted AWS Secret Key (Admin only)."""
    if not _is_admin(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin may update Amazon SES mailbox settings.",
        )
    try:
        cfg = await CaseMailboxService.save_ses_config(
            case_domain=payload.case_domain,
            aws_region=payload.aws_region,
            s3_bucket=payload.s3_bucket,
            s3_prefix=payload.s3_prefix,
            aws_access_key_id=payload.aws_access_key_id,
            aws_secret_access_key=payload.aws_secret_access_key,
            ses_configuration_set=payload.ses_configuration_set,
            sync_enabled=payload.sync_enabled,
            default_forward_enabled=payload.default_forward_enabled,
            default_forward_to_emails=payload.default_forward_to_emails,
            actor_id=current_user.get("id", "admin"),
        )
        return {"success": True, "config": cfg}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/case-mailbox/ses-sync")
async def trigger_amazon_ses_s3_sync(
    limit: int = Query(25, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    """Sync inbound government emails stored by Amazon SES in S3 into matching cases & forward to Case Managers."""
    if not _can_manage_case_mailbox(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin, Case Head, or Compliance/Legal staff may trigger Amazon SES S3 sync.",
        )
    try:
        return await CaseMailboxService.sync_from_amazon_ses_s3(
            actor_id=current_user.get("id", "admin"),
            limit=limit,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/case-mailbox/workspace-config")
async def get_google_workspace_mailbox_config(current_user: dict = Depends(get_current_user)):
    """Get legacy Google Workspace Group routing configuration (Admin & Case Head only)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin or Case Head may view mailbox provider settings.",
        )
    return await CaseMailboxService.get_workspace_config()


@router.put("/case-mailbox/workspace-config")
async def save_google_workspace_mailbox_config(
    payload: WorkspaceMailboxConfigUpdate,
    current_user: dict = Depends(get_current_user),
):
    """Save mailbox provider configuration with Vault-encrypted credentials (Admin & Case Head only)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin or Case Head may update mailbox provider settings.",
        )
    try:
        if payload.provider == "amazon_ses" or (payload.s3_bucket and not payload.workspace_group_email):
            cfg = await CaseMailboxService.save_ses_config(
                case_domain=payload.case_domain,
                aws_region=payload.aws_region or "ap-southeast-2",
                s3_bucket=payload.s3_bucket or "",
                s3_prefix=payload.s3_prefix or "inbound/",
                aws_access_key_id=payload.aws_access_key_id,
                aws_secret_access_key=payload.aws_secret_access_key,
                ses_configuration_set=payload.ses_configuration_set or "",
                sync_enabled=payload.sync_enabled,
                default_forward_enabled=payload.default_forward_enabled,
                actor_id=current_user.get("id", "admin"),
            )
            return {"success": True, "config": cfg}
        cfg = await CaseMailboxService.save_workspace_config(
            case_domain=payload.case_domain,
            workspace_group_email=payload.workspace_group_email or f"cases@{payload.case_domain}",
            imap_host=payload.imap_host,
            imap_port=payload.imap_port,
            imap_username=payload.imap_username,
            imap_app_password=payload.imap_app_password,
            sync_enabled=payload.sync_enabled,
            default_forward_enabled=payload.default_forward_enabled,
            actor_id=current_user.get("id", "admin"),
        )
        return {"success": True, "config": cfg}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/case-mailbox/workspace-sync")
async def trigger_google_workspace_mailbox_sync(
    limit: int = Query(25, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    """Sync inbound government emails (uses Amazon SES S3 if configured, else legacy Workspace IMAP)."""
    if not _can_manage_case_mailbox(current_user):
        raise HTTPException(
            status_code=403,
            detail="Only Admin, Case Head, or Compliance/Legal staff may trigger mailbox sync.",
        )
    try:
        ses_cfg = await CaseMailboxService.get_ses_config()
        if ses_cfg.get("configured") and ses_cfg.get("s3_bucket"):
            return await CaseMailboxService.sync_from_amazon_ses_s3(
                actor_id=current_user.get("id", "admin"),
                limit=limit,
            )
        return await CaseMailboxService.sync_from_google_workspace(
            actor_id=current_user.get("id", "admin"),
            limit=limit,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ─────────────────────────────────────────────────────────────────────────────
# 2. Inbound Webhook & Processing (Amazon SES + SNS + S3)
# ─────────────────────────────────────────────────────────────────────────────

class InboundRawPayload(BaseModel):
    raw_mime_base64: Optional[str] = None
    raw_s3_key: Optional[str] = None
    sns_envelope: Optional[Dict[str, Any]] = None
    test_bypass: bool = False


@router.post("/case-mailbox/webhook/inbound")
async def inbound_mail_webhook(
    request: Request,
    payload: Optional[InboundRawPayload] = None,
):
    """Inbound webhook invoked by Amazon SES / SNS notification topic or direct test runner."""
    raw_bytes = b""
    raw_s3_key = None
    sns_envelope = None

    if payload and payload.raw_mime_base64:
        raw_bytes = base64.b64decode(payload.raw_mime_base64)
        raw_s3_key = payload.raw_s3_key
        sns_envelope = payload.sns_envelope or {"test_bypass": payload.test_bypass}
    else:
        body_bytes = await request.body()
        try:
            body_json = json.loads(body_bytes.decode("utf-8"))
            if "raw_mime_base64" in body_json:
                raw_bytes = base64.b64decode(body_json["raw_mime_base64"])
                raw_s3_key = body_json.get("raw_s3_key")
                sns_envelope = body_json.get("sns_envelope")
            elif body_json.get("Type") == "SubscriptionConfirmation":
                subscribe_url = str(body_json.get("SubscribeURL") or "").strip()
                confirmed = False
                if subscribe_url.startswith("https://sns.") and ".amazonaws.com/" in subscribe_url:
                    try:
                        import urllib.request
                        import asyncio as _asyncio

                        def _confirm_sns():
                            with urllib.request.urlopen(subscribe_url, timeout=10) as resp:
                                return resp.status

                        status_code = await _asyncio.to_thread(_confirm_sns)
                        confirmed = 200 <= int(status_code) < 300
                    except Exception as exc:
                        logger.warning("SNS SubscriptionConfirmation auto-confirm failed: %s", exc)
                logger.info("AWS SNS SubscriptionConfirmation received (confirmed=%s)", confirmed)
                return {
                    "success": True,
                    "type": "SubscriptionConfirmation",
                    "confirmed": confirmed,
                    "topic_arn": body_json.get("TopicArn"),
                }
            elif body_json.get("Type") == "Notification":
                sns_envelope = body_json
                msg_raw = body_json.get("Message", "{}")
                msg_content = json.loads(msg_raw) if isinstance(msg_raw, str) else (msg_raw or {})
                action = (msg_content.get("receipt") or {}).get("action") or {}
                raw_s3_key = action.get("objectKey")
                bucket_name = action.get("bucketName")
                if msg_content.get("content"):
                    raw_bytes = str(msg_content["content"]).encode("utf-8")
                elif raw_s3_key:
                    try:
                        raw_bytes = await CaseMailboxService.fetch_s3_raw_mime(bucket_name or "", raw_s3_key)
                    except Exception as s3_exc:
                        logger.warning("Failed to fetch SES S3 object (%s): %s", raw_s3_key, s3_exc)
                        if body_json.get("test_bypass"):
                            raw_bytes = b"Subject: Notification\n\nNotification MIME placeholder"
                        else:
                            raise HTTPException(status_code=502, detail=f"Failed to download SES email from S3: {s3_exc}")
        except HTTPException:
            raise
        except Exception:
            raw_bytes = body_bytes

    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Missing raw email MIME payload")

    try:
        result = await CaseMailboxService.process_inbound_email(
            raw_mime=raw_bytes,
            raw_s3_key=raw_s3_key,
            sns_envelope=sns_envelope,
        )
        return {"success": True, "result": result}
    except ValueError as e:
        logger.warning("Inbound email rejected: %s", e)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Error processing inbound email: %s", e)
        raise HTTPException(status_code=500, detail="Inbound processing failed")


# ─────────────────────────────────────────────────────────────────────────────
# 3. Case -> Emails Tab (Inbox, Sent, Drafts, Search, Labels, Attachments, Share)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/case-workspace/{case_id}/emails")
async def list_case_emails(
    case_id: str,
    folder: str = Query("inbox", description="inbox | sent | drafts | all"),
    category: Optional[str] = None,
    search: Optional[str] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    skip: int = Query(0, ge=0),
    current_user: dict = Depends(get_current_user),
):
    """List emails for a specific case with Inbox/Sent/Drafts folders, search, and label filtering."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")

    query: Dict[str, Any] = {"case_id": case_id}
    if folder == "inbox":
        query["direction"] = "in"
        query["status"] = {"$ne": "draft"}
    elif folder == "sent":
        query["direction"] = "out"
        query["status"] = {"$ne": "draft"}
    elif folder == "drafts":
        query["status"] = "draft"

    if category and category != "all":
        query["category"] = category

    if status_filter and folder != "drafts":
        query["status"] = status_filter

    if search and search.strip():
        escaped = re.escape(search.strip())
        query["$or"] = [
            {"subject": {"$regex": escaped, "$options": "i"}},
            {"from": {"$regex": escaped, "$options": "i"}},
            {"to": {"$regex": escaped, "$options": "i"}},
        ]

    cursor = (
        db[EMAILS_COL]
        .find(query, {"_id": 0, "body_encrypted": 0})
        .sort("received_at", -1)
        .skip(skip)
        .limit(limit)
    )
    emails = await cursor.to_list(length=limit)

    for em in emails:
        em["received_at"] = _iso(em.get("received_at"))
        em["created_at"] = _iso(em.get("created_at"))
        em["shared_at"] = _iso(em.get("shared_at"))
        em["forwarded_to_cm_at"] = _iso(em.get("forwarded_to_cm_at"))

        att_cursor = db[ATTACHMENTS_COL].find({"email_id": em["id"]}, {"_id": 0})
        atts = await att_cursor.to_list(length=20)
        for a in atts:
            a["created_at"] = _iso(a.get("created_at"))
            a["saved_at"] = _iso(a.get("saved_at"))
        em["attachments"] = atts
        em["attachment_count"] = len(atts)
        em["has_attachments"] = len(atts) > 0

    total = await db[EMAILS_COL].count_documents(query)

    # Folder counts for Gmail-style navigation
    inbox_count = await db[EMAILS_COL].count_documents({"case_id": case_id, "direction": "in", "status": {"$ne": "draft"}})
    sent_count = await db[EMAILS_COL].count_documents({"case_id": case_id, "direction": "out", "status": {"$ne": "draft"}})
    drafts_count = await db[EMAILS_COL].count_documents({"case_id": case_id, "status": "draft"})
    unread_count = await db[EMAILS_COL].count_documents({
        "case_id": case_id,
        "direction": "in",
        "status": {"$ne": "draft"},
        "$or": [{"is_read": False}, {"is_read": {"$exists": False}}],
    })

    return {
        "case_id": case_id,
        "folder": folder,
        "emails": emails,
        "total": total,
        "limit": limit,
        "skip": skip,
        "folder_counts": {
            "inbox": inbox_count,
            "sent": sent_count,
            "drafts": drafts_count,
            "unread": unread_count,
        },
    }


@router.post("/case-workspace/{case_id}/emails/drafts")
async def save_case_email_draft(
    case_id: str,
    payload: DraftEmailCreate,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Save a draft email inside the case's Drafts folder (body encrypted at rest)."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")

    mb = await db[MAILBOXES_COL].find_one({"case_id": case_id, "status": "active"}, {"_id": 0})
    now = datetime.now(timezone.utc)
    draft_id = str(uuid.uuid4())
    encrypted_body = VaultEncryptionService.encrypt(payload.body or "")

    draft_doc = {
        "id": draft_id,
        "mailbox_id": mb["id"] if mb else None,
        "case_id": case_id,
        "direction": "out",
        "from": mb["address"] if mb else f"case.{case_id}@cases.leamss.com",
        "to": payload.to,
        "cc": payload.cc,
        "subject": payload.subject or "(No Subject)",
        "received_at": now,
        "raw_object_key": None,
        "body_encrypted": encrypted_body,
        "category": EmailCategory.CORRESPONDENCE.value,
        "extracted_fields": {},
        "matched_by": "draft",
        "confidence": 1.0,
        "thread_id": payload.in_reply_to or draft_id,
        "assigned_to": current_user.get("id"),
        "status": "draft",
        "is_read": True,
        "shared_to_client": False,
        "has_code": False,
        "created_by": current_user.get("id"),
        "created_at": now,
    }
    await db[EMAILS_COL].insert_one(draft_doc)

    await CaseMailboxService._log_audit(
        case_id=case_id,
        action="draft.saved",
        user_id=current_user.get("id", "unknown"),
        user_role=(current_user.get("rbac_role") or current_user.get("role") or "unknown").lower(),
        email_id=draft_id,
        ip=_get_client_ip(request),
        details={"email_id": draft_id},
    )

    return {
        "success": True,
        "draft": {
            "id": draft_id,
            "case_id": case_id,
            "from": draft_doc["from"],
            "to": draft_doc["to"],
            "cc": draft_doc["cc"],
            "subject": draft_doc["subject"],
            "status": "draft",
            "created_at": now.isoformat(),
        },
    }


@router.delete("/case-workspace/{case_id}/emails/drafts/{draft_id}")
async def delete_case_email_draft(
    case_id: str,
    draft_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Delete a draft email in the case's Drafts folder."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")
    res = await db[EMAILS_COL].delete_one({"id": draft_id, "case_id": case_id, "status": "draft"})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Draft not found")
    return {"success": True, "deleted_id": draft_id}


@router.get("/case-workspace/{case_id}/emails/{email_id}")
async def get_case_email_detail(
    case_id: str,
    email_id: str,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Fetch full email detail, decrypting body via Vault service and redacting OTPs.

    Security:
    - Enforces CaseAccessService.verify_case_access (unauthorised access blocked with 403).
    - Redacts raw OTP codes from body_decrypted so Vault Tier rules cannot be bypassed.
    - Logs immutable audit record of read action with client IP.
    """
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")

    email_doc = await db[EMAILS_COL].find_one({"id": email_id, "case_id": case_id}, {"_id": 0})
    if not email_doc:
        raise HTTPException(status_code=404, detail="Email not found")

    # Mark as read
    if not email_doc.get("is_read"):
        await db[EMAILS_COL].update_one({"id": email_id}, {"$set": {"is_read": True}})
        email_doc["is_read"] = True

    # Decrypt body via Vault service
    encrypted_body = email_doc.get("body_encrypted") or ""
    decrypted_body = None
    if encrypted_body:
        decrypted_body = VaultEncryptionService.decrypt(encrypted_body)

    # CRITICAL SECURITY: Never leak raw OTP inside decrypted email body; require audited Codes Panel reveal
    if email_doc.get("has_code") or email_doc.get("category") == EmailCategory.LOGIN_CODE.value:
        decrypted_body = await CaseMailboxService.redact_codes_in_body(decrypted_body, email_id)

    # Fetch attachments
    att_cursor = db[ATTACHMENTS_COL].find({"email_id": email_id}, {"_id": 0})
    attachments = await att_cursor.to_list(length=50)
    for a in attachments:
        a["created_at"] = _iso(a.get("created_at"))
        a["saved_at"] = _iso(a.get("saved_at"))

    # Fetch masked code metadata if any
    code_meta = None
    if email_doc.get("has_code") or email_doc.get("category") == EmailCategory.LOGIN_CODE.value:
        c_doc = await db[CODES_COL].find_one({"email_id": email_id}, {"_id": 0, "code_encrypted": 0})
        if c_doc:
            code_meta = {
                "id": c_doc["id"],
                "email_id": c_doc["email_id"],
                "portal_name": c_doc.get("portal_name"),
                "vault_tier": c_doc.get("vault_tier", VaultTier.TIER_B.value),
                "code_preview": c_doc.get("code_preview"),
                "expires_at": _iso(c_doc.get("expires_at")),
                "view_count": len(c_doc.get("views") or []),
            }

    # Audit log (redacted, with IP)
    await CaseMailboxService._log_audit(
        case_id=case_id,
        action="email.opened",
        user_id=current_user.get("id", "unknown"),
        user_role=(current_user.get("rbac_role") or current_user.get("role") or "unknown").lower(),
        email_id=email_id,
        ip=_get_client_ip(request),
        details={"email_id": email_id, "category": email_doc.get("category")},
    )

    resp = dict(email_doc)
    resp.pop("body_encrypted", None)
    resp["body_decrypted"] = decrypted_body
    resp["attachments"] = attachments
    resp["code_meta"] = code_meta
    resp["received_at"] = _iso(resp.get("received_at"))
    resp["created_at"] = _iso(resp.get("created_at"))
    resp["shared_at"] = _iso(resp.get("shared_at"))

    return resp


async def _serve_clean_attachment(email_id: str, attachment_id: str, inline: bool = False) -> FileResponse:
    """Resolve and stream a clean case email attachment inline or as download."""
    att_doc = await db[ATTACHMENTS_COL].find_one(
        {"id": attachment_id, "email_id": email_id},
        {"_id": 0},
    )
    if not att_doc:
        raise HTTPException(status_code=404, detail="Attachment not found")
    if att_doc.get("scan_result") != "clean":
        raise HTTPException(status_code=403, detail="Attachment cannot be accessed")

    local_path = att_doc.get("local_storage_path")
    if not local_path or not Path(local_path).is_file():
        fallback_path = Path(__file__).resolve().parent.parent / "uploads" / "case_mailbox_attachments" / attachment_id
        if fallback_path.is_file():
            local_path = str(fallback_path)
    if (not local_path or not Path(local_path).is_file()) and att_doc.get("saved_as_document_id"):
        saved_doc = await db["documents"].find_one({"id": att_doc["saved_as_document_id"]}, {"_id": 0, "file_path": 1})
        if saved_doc and saved_doc.get("file_path") and Path(saved_doc["file_path"]).is_file():
            local_path = saved_doc["file_path"]
    if not local_path or not Path(local_path).is_file():
        raise HTTPException(status_code=404, detail="Attachment file not found on server")

    filename = att_doc.get("filename") or "attachment"
    disposition = f'inline; filename="{filename}"' if inline else f'attachment; filename="{filename}"'
    return FileResponse(
        path=local_path,
        media_type=att_doc.get("content_type") or "application/octet-stream",
        headers={"Content-Disposition": disposition},
    )


@router.get("/case-workspace/{case_id}/emails/{email_id}/attachments/{att_id}")
async def download_case_email_attachment(
    case_id: str,
    email_id: str,
    att_id: str,
    inline: bool = False,
    current_user: dict = Depends(get_current_user),
):
    """View or download a clean attachment inside the Case Manager / Admin case mailbox."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")

    email_doc = await db[EMAILS_COL].find_one(
        {"id": email_id, "case_id": case_id},
        {"_id": 0, "id": 1},
    )
    if not email_doc:
        raise HTTPException(status_code=404, detail="Email not found in this case")

    return await _serve_clean_attachment(email_id=email_id, attachment_id=att_id, inline=inline)


@router.post("/case-workspace/{case_id}/emails/{email_id}/attachments/{att_id}/save-to-documents")
async def save_email_attachment_to_documents(
    case_id: str,
    email_id: str,
    att_id: str,
    request: Request,
    payload: Optional[SaveAttachmentRequest] = None,
    current_user: dict = Depends(get_current_user),
):
    """Promote a clean email attachment into official case documents in one click."""
    req = payload or SaveAttachmentRequest()
    return await CaseMailboxService.save_attachment_to_documents(
        case_id=case_id,
        email_id=email_id,
        att_id=att_id,
        current_user=current_user,
        client_ip=_get_client_ip(request),
        document_type=req.document_type or "government_correspondence",
        step_name=req.step_name or "Case Mailbox Correspondence",
        notes=req.notes,
    )


@router.post("/case-workspace/{case_id}/emails/{email_id}/share-to-client")
async def share_case_email_to_client(
    case_id: str,
    email_id: str,
    request: Request,
    payload: Optional[ShareToClientRequest] = None,
    current_user: dict = Depends(get_current_user),
):
    """Share a single official letter (e.g. Invitation or Grant) to the Client Portal."""
    req = payload or ShareToClientRequest()
    return await CaseMailboxService.share_email_to_client(
        case_id=case_id,
        email_id=email_id,
        current_user=current_user,
        client_ip=_get_client_ip(request),
        share_note=req.share_note,
        include_attachments=req.include_attachments,
    )


@router.get("/case-workspace/{case_id}/shared-letters")
async def list_shared_letters_for_client(
    case_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Client-safe endpoint returning ONLY explicitly shared official letters (never raw mailbox or OTPs)."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view_shared")

    query = {
        "case_id": case_id,
        "shared_to_client": True,
        "category": {"$ne": EmailCategory.LOGIN_CODE.value},
    }
    cursor = db[EMAILS_COL].find(query, {"_id": 0}).sort("shared_at", -1)
    docs = await cursor.to_list(length=100)

    letters = []
    for em in docs:
        decrypted_body = VaultEncryptionService.decrypt(em.get("body_encrypted") or "") if em.get("body_encrypted") else ""
        atts = []
        if em.get("share_include_attachments", True):
            att_cursor = db[ATTACHMENTS_COL].find(
                {"email_id": em["id"], "scan_result": "clean"},
                {"_id": 0, "id": 1, "filename": 1, "size": 1, "content_type": 1, "saved_as_document_id": 1},
            )
            atts = await att_cursor.to_list(length=20)
        letters.append({
            "id": em["id"],
            "case_id": em["case_id"],
            "subject": em.get("subject"),
            "category": em.get("category"),
            "received_at": _iso(em.get("received_at")),
            "shared_at": _iso(em.get("shared_at")),
            "share_note": em.get("share_note", ""),
            "body_text": decrypted_body,
            "attachments": atts,
        })

    return {"case_id": case_id, "shared_letters": letters, "count": len(letters)}


@router.get("/case-workspace/{case_id}/shared-letters/{email_id}/attachments/{attachment_id}")
async def download_shared_letter_attachment(
    case_id: str,
    email_id: str,
    attachment_id: str,
    inline: bool = False,
    current_user: dict = Depends(get_current_user),
):
    """Client-safe view/download endpoint for clean attachments on explicitly shared official letters."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view_shared")

    email_doc = await db[EMAILS_COL].find_one(
        {
            "id": email_id,
            "case_id": case_id,
            "shared_to_client": True,
            "category": {"$ne": EmailCategory.LOGIN_CODE.value},
        },
        {"_id": 0, "id": 1, "share_include_attachments": 1},
    )
    if not email_doc:
        raise HTTPException(status_code=404, detail="Shared letter not found")
    if not email_doc.get("share_include_attachments", True):
        raise HTTPException(status_code=403, detail="Attachments were not shared for this letter")

    return await _serve_clean_attachment(email_id=email_id, attachment_id=attachment_id, inline=inline)


# ─────────────────────────────────────────────────────────────────────────────
# 4. Codes Panel (Encrypted OTPs with Vault Tier Rules & Audited Reveal)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/case-workspace/{case_id}/codes")
async def list_case_login_codes(
    case_id: str,
    current_user: dict = Depends(get_current_user),
):
    """List extracted login codes (masked only) for a case, with Vault tier & approval status."""
    case = await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")

    now = datetime.now(timezone.utc)
    cursor = db[CODES_COL].find(
        {"case_id": case_id},
        {"_id": 0, "code_encrypted": 0, "confirmation_link_encrypted": 0},
    ).sort("created_at", -1)
    codes = await cursor.to_list(length=50)

    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    items = []
    for c in codes:
        exp = c.get("expires_at")
        if isinstance(exp, str):
            try:
                exp = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            except ValueError:
                exp = now
        if exp and exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        is_expired = bool(exp and exp < now)
        vault_tier = (c.get("vault_tier") or VaultTier.TIER_B.value).upper()
        req_action = "case.mail.reveal_code_tier_a" if vault_tier == "A" else "case.mail.reveal_code_tier_b"
        can_reveal = await CaseAccessService.check_case_access(case, current_user, req_action)
        needs_approval = (vault_tier == "A") and (role in COORDINATOR_ROLES) and (not can_reveal)

        views_sanitized = []
        for v in (c.get("views") or []):
            views_sanitized.append({
                "user_id": v.get("user_id"),
                "user_name": v.get("user_name"),
                "user_role": v.get("user_role"),
                "viewed_at": _iso(v.get("viewed_at")),
                "reason": v.get("reason"),
            })

        items.append({
            "id": c["id"],
            "email_id": c["email_id"],
            "case_id": c["case_id"],
            "portal_name": c.get("portal_name", "Portal"),
            "vault_tier": vault_tier,
            "code_preview": c.get("code_preview", "••••••"),
            "is_forwarding_confirmation": bool(c.get("is_forwarding_confirmation")),
            "expires_at": _iso(exp),
            "is_expired": is_expired,
            "view_count": len(views_sanitized),
            "views": views_sanitized,
            "can_reveal_directly": can_reveal,
            "requires_tier_a_approval": needs_approval,
            "created_at": _iso(c.get("created_at")),
        })

    return {"case_id": case_id, "codes": items, "count": len(items)}


@router.get("/case-workspace/{case_id}/emails/{email_id}/code")
async def get_email_code_metadata(
    case_id: str,
    email_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Fetch masked login code metadata for a specific email (never returns cleartext)."""
    case = await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")

    c = await db[CODES_COL].find_one({"case_id": case_id, "email_id": email_id}, {"_id": 0, "code_encrypted": 0})
    if not c:
        raise HTTPException(status_code=404, detail="No login code associated with this email")

    now = datetime.now(timezone.utc)
    exp = c.get("expires_at")
    if exp and getattr(exp, "tzinfo", None) is None and isinstance(exp, datetime):
        exp = exp.replace(tzinfo=timezone.utc)
    is_expired = bool(isinstance(exp, datetime) and exp < now)
    vault_tier = (c.get("vault_tier") or VaultTier.TIER_B.value).upper()
    req_action = "case.mail.reveal_code_tier_a" if vault_tier == "A" else "case.mail.reveal_code_tier_b"
    can_reveal = await CaseAccessService.check_case_access(case, current_user, req_action)

    return {
        "id": c["id"],
        "email_id": c["email_id"],
        "portal_name": c.get("portal_name"),
        "vault_tier": vault_tier,
        "code_preview": c.get("code_preview"),
        "expires_at": _iso(exp),
        "is_expired": is_expired,
        "view_count": len(c.get("views") or []),
        "can_reveal_directly": can_reveal,
    }


@router.post("/case-workspace/{case_id}/emails/{email_id}/code/reveal")
async def reveal_code_by_email(
    case_id: str,
    email_id: str,
    payload: RevealCodeRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Audited reveal of a login code by email_id, enforcing Vault tier rules."""
    return await CaseMailboxService.reveal_email_code(
        case_id=case_id,
        identifier=email_id,
        current_user=current_user,
        reason=payload.reason,
        client_ip=_get_client_ip(request),
    )


@router.post("/case-workspace/{case_id}/codes/{code_id}/reveal")
async def reveal_code_by_id(
    case_id: str,
    code_id: str,
    payload: RevealCodeRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Audited reveal of a login code by code_id, enforcing Vault tier rules."""
    return await CaseMailboxService.reveal_email_code(
        case_id=case_id,
        identifier=code_id,
        current_user=current_user,
        reason=payload.reason,
        client_ip=_get_client_ip(request),
    )


# ─────────────────────────────────────────────────────────────────────────────
# 5. Team Mailbox & Triage Queue (Admin & Case Head Only)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/team-mailbox")
async def get_team_mailbox(
    status_filter: Optional[str] = Query(None, alias="status"),
    category: Optional[str] = None,
    assigned_to: Optional[str] = None,
    case_id: Optional[str] = None,
    country: Optional[str] = None,
    search: Optional[str] = None,
    unread_only: bool = False,
    limit: int = Query(50, ge=1, le=200),
    skip: int = Query(0, ge=0),
    current_user: dict = Depends(get_current_user),
):
    """Aggregated Team Mailbox for Admin (all cases) and Case Head (permitted cases)."""
    permitted_ids = await CaseMailboxService.get_permitted_case_ids_for_team_mailbox(current_user)

    # Load case metadata map for permitted cases
    case_filter: Dict[str, Any] = {}
    if permitted_ids is not None:
        case_filter["id"] = {"$in": permitted_ids}
    if country:
        case_filter["$or"] = [
            {"country": {"$regex": f"^{re.escape(country)}$", "$options": "i"}},
            {"destination_country": {"$regex": f"^{re.escape(country)}$", "$options": "i"}},
        ]

    cases_list = await db[CASES_COL].find(
        case_filter,
        {"_id": 0, "id": 1, "case_id": 1, "case_number": 1, "client_name": 1, "country": 1, "destination_country": 1, "case_manager_id": 1},
    ).to_list(length=5000)
    case_map = {c["id"]: c for c in cases_list}

    base_scope: Dict[str, Any] = {"status": {"$nin": ["triage", "draft"]}}
    if permitted_ids is not None or country:
        allowed_case_ids = list(case_map.keys())
        base_scope["case_id"] = {"$in": allowed_case_ids}
    else:
        base_scope["case_id"] = {"$ne": None}

    query = dict(base_scope)
    if case_id:
        if permitted_ids is not None and case_id not in permitted_ids:
            raise HTTPException(status_code=403, detail="Case is outside your permitted area")
        query["case_id"] = case_id
    if status_filter and status_filter != "all":
        query["status"] = status_filter
    if category and category != "all":
        query["category"] = category
    if assigned_to and assigned_to != "all":
        if assigned_to == "unassigned":
            query["assigned_to"] = None
        else:
            query["assigned_to"] = assigned_to
    if unread_only:
        query["$or"] = [{"is_read": False}, {"is_read": {"$exists": False}}]
    if search and search.strip():
        escaped = re.escape(search.strip())
        search_cond = [
            {"subject": {"$regex": escaped, "$options": "i"}},
            {"from": {"$regex": escaped, "$options": "i"}},
        ]
        if "$or" in query:
            query = {"$and": [query, {"$or": search_cond}]}
        else:
            query["$or"] = search_cond

    cursor = (
        db[EMAILS_COL]
        .find(query, {"_id": 0, "body_encrypted": 0})
        .sort("received_at", -1)
        .skip(skip)
        .limit(limit)
    )
    emails = await cursor.to_list(length=limit)

    # Enrich with case & assignee details
    assignee_ids = list({e["assigned_to"] for e in emails if e.get("assigned_to")})
    user_map: Dict[str, str] = {}
    if assignee_ids:
        u_docs = await db["users"].find({"id": {"$in": assignee_ids}}, {"_id": 0, "id": 1, "full_name": 1, "name": 1, "email": 1}).to_list(length=200)
        for u in u_docs:
            user_map[u["id"]] = u.get("full_name") or u.get("name") or u.get("email") or u["id"]

    for em in emails:
        em["received_at"] = _iso(em.get("received_at"))
        em["created_at"] = _iso(em.get("created_at"))
        c_meta = case_map.get(em.get("case_id")) or {}
        em["case_number"] = c_meta.get("case_id") or c_meta.get("case_number") or em.get("case_id")
        em["client_name"] = c_meta.get("client_name", "Unknown")
        em["country"] = c_meta.get("country") or c_meta.get("destination_country") or "AU"
        em["assigned_to_name"] = user_map.get(em.get("assigned_to")) if em.get("assigned_to") else None

    total = await db[EMAILS_COL].count_documents(query)
    unread_query = dict(base_scope)
    unread_query["$or"] = [{"is_read": False}, {"is_read": {"$exists": False}}]
    unread_count = await db[EMAILS_COL].count_documents(unread_query)
    triage_count = await db[EMAILS_COL].count_documents({"case_id": None, "status": "triage"})

    # Category & Status counters within permitted scope
    status_counts = {
        "new": await db[EMAILS_COL].count_documents({**base_scope, "status": "new"}),
        "in_progress": await db[EMAILS_COL].count_documents({**base_scope, "status": "in_progress"}),
        "done": await db[EMAILS_COL].count_documents({**base_scope, "status": "done"}),
    }

    return {
        "emails": emails,
        "total": total,
        "unread_count": unread_count,
        "triage_count": triage_count,
        "status_counts": status_counts,
        "limit": limit,
        "skip": skip,
    }


@router.post("/team-mailbox/{email_id}/assign")
async def assign_team_mailbox_email(
    email_id: str,
    payload: TeamMailboxAssignRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Assign an email in Team Mailbox to a team member (Admin / Case Head only)."""
    permitted_ids = await CaseMailboxService.get_permitted_case_ids_for_team_mailbox(current_user)

    email_doc = await db[EMAILS_COL].find_one({"id": email_id}, {"_id": 0})
    if not email_doc:
        raise HTTPException(status_code=404, detail="Email not found")
    if permitted_ids is not None and email_doc.get("case_id") and email_doc["case_id"] not in permitted_ids:
        raise HTTPException(status_code=403, detail="Email belongs to a case outside your permitted area")

    assignee = await db["users"].find_one({"id": payload.assigned_to}, {"_id": 0, "id": 1, "full_name": 1, "name": 1, "email": 1})
    assignee_name = (assignee.get("full_name") or assignee.get("name") or assignee.get("email")) if assignee else payload.assigned_to

    now = datetime.now(timezone.utc)
    new_status = "in_progress" if email_doc.get("status") == "new" else email_doc.get("status", "in_progress")
    await db[EMAILS_COL].update_one(
        {"id": email_id},
        {
            "$set": {
                "assigned_to": payload.assigned_to,
                "assigned_to_name": assignee_name,
                "assigned_by": current_user.get("id"),
                "assigned_at": now,
                "status": new_status,
            }
        },
    )

    # Notify assignee in My Today (redacted — never includes body/code)
    await db[NOTIFICATIONS_COL].insert_one({
        "id": str(uuid.uuid4()),
        "user_id": payload.assigned_to,
        "type": "case_mailbox_alert",
        "my_today": True,
        "case_id": email_doc.get("case_id"),
        "email_id": email_id,
        "category": email_doc.get("category"),
        "title": "Case Email Assigned to You",
        "message": f"An email in case {email_doc.get('case_id') or 'unassigned'} has been assigned to you.",
        "related_id": email_doc.get("case_id"),
        "read": False,
        "created_at": now,
    })

    await CaseMailboxService._log_audit(
        case_id=email_doc.get("case_id") or "unassigned_triage",
        action="assign",
        user_id=current_user.get("id", "unknown"),
        user_role=(current_user.get("rbac_role") or current_user.get("role") or "unknown").lower(),
        email_id=email_id,
        ip=_get_client_ip(request),
        details={"email_id": email_id, "assigned_to": payload.assigned_to, "notes": payload.notes or ""},
    )

    return {
        "success": True,
        "email_id": email_id,
        "assigned_to": payload.assigned_to,
        "assigned_to_name": assignee_name,
        "status": new_status,
    }


@router.post("/team-mailbox/{email_id}/status")
async def update_team_mailbox_email_status(
    email_id: str,
    payload: TeamMailboxStatusRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Mark an email as new, in_progress, or done (Admin / Case Head only)."""
    permitted_ids = await CaseMailboxService.get_permitted_case_ids_for_team_mailbox(current_user)

    allowed_statuses = {"new", "in_progress", "done"}
    target_status = (payload.status or "").strip().lower()
    if target_status not in allowed_statuses:
        raise HTTPException(status_code=400, detail=f"Invalid status '{target_status}'. Allowed: {sorted(allowed_statuses)}")

    email_doc = await db[EMAILS_COL].find_one({"id": email_id}, {"_id": 0})
    if not email_doc:
        raise HTTPException(status_code=404, detail="Email not found")
    if permitted_ids is not None and email_doc.get("case_id") and email_doc["case_id"] not in permitted_ids:
        raise HTTPException(status_code=403, detail="Email belongs to a case outside your permitted area")

    now = datetime.now(timezone.utc)
    update_fields: Dict[str, Any] = {
        "status": target_status,
        "status_updated_by": current_user.get("id"),
        "status_updated_at": now,
    }
    if target_status in ("in_progress", "done"):
        update_fields["is_read"] = True

    await db[EMAILS_COL].update_one({"id": email_id}, {"$set": update_fields})

    await CaseMailboxService._log_audit(
        case_id=email_doc.get("case_id") or "unassigned_triage",
        action="status_change",
        user_id=current_user.get("id", "unknown"),
        user_role=(current_user.get("rbac_role") or current_user.get("role") or "unknown").lower(),
        email_id=email_id,
        ip=_get_client_ip(request),
        details={"email_id": email_id, "old_status": email_doc.get("status"), "new_status": target_status},
    )

    return {"success": True, "email_id": email_id, "status": target_status, "updated_at": now.isoformat()}


@router.get("/team-mailbox/triage")
async def get_triage_queue(
    search: Optional[str] = None,
    limit: int = Query(50, ge=1, le=100),
    skip: int = Query(0, ge=0),
    current_user: dict = Depends(get_current_user),
):
    """Triage queue for unmatched incoming emails (Admin and Case Head only)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(status_code=403, detail="Only Admin or Case Head can access the triage queue")

    query: Dict[str, Any] = {"case_id": None, "status": "triage"}
    if search and search.strip():
        escaped = re.escape(search.strip())
        query["$or"] = [
            {"subject": {"$regex": escaped, "$options": "i"}},
            {"from": {"$regex": escaped, "$options": "i"}},
        ]

    cursor = (
        db[EMAILS_COL]
        .find(query, {"_id": 0, "body_encrypted": 0})
        .sort("received_at", -1)
        .skip(skip)
        .limit(limit)
    )
    emails = await cursor.to_list(length=limit)

    for em in emails:
        em["received_at"] = _iso(em.get("received_at"))
        em["created_at"] = _iso(em.get("created_at"))
        em["candidate_refs"] = list(set(_REF_NUM_REGEX.findall(em.get("subject") or "")))

    total = await db[EMAILS_COL].count_documents(query)
    return {"triage_emails": emails, "total": total}


@router.post("/team-mailbox/triage/{email_id}/match")
async def match_triage_email_to_case(
    email_id: str,
    payload: TriageMatchRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Manually file an unmatched email from Triage Queue into a case (logged to case_email_audit)."""
    return await CaseMailboxService.manual_match_triage_email(
        email_id=email_id,
        target_case_id=payload.case_id,
        current_user=current_user,
        client_ip=_get_client_ip(request),
        notes=payload.notes,
    )


# ─────────────────────────────────────────────────────────────────────────────
# 6. Admin-Configurable Recognition Rules (Per Country) & My Today Alerts
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/case-mailbox/recognition-rules")
async def list_recognition_rules(
    country: Optional[str] = None,
    active_only: bool = False,
    current_user: dict = Depends(get_current_user),
):
    """List Admin-configurable email recognition rules per country (Admin & Case Head)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(status_code=403, detail="Only Admin or Case Head can view recognition rules")

    rules = await CaseMailboxRecognitionService.list_rules(country=country, active_only=active_only)
    return {"rules": rules, "count": len(rules)}


@router.post("/case-mailbox/recognition-rules")
async def create_recognition_rule(
    payload: RecognitionRuleCreate,
    current_user: dict = Depends(get_current_user),
):
    """Create a per-country email recognition rule (Admin only)."""
    if not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can create or modify recognition rules")

    try:
        rule = await CaseMailboxRecognitionService.create_rule(
            data=payload.model_dump(),
            actor_id=current_user.get("id", "admin"),
        )
        return {"success": True, "rule": rule}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.put("/case-mailbox/recognition-rules/{rule_id}")
async def update_recognition_rule(
    rule_id: str,
    payload: RecognitionRuleUpdate,
    current_user: dict = Depends(get_current_user),
):
    """Update an existing recognition rule (Admin only)."""
    if not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can create or modify recognition rules")

    try:
        updated = await CaseMailboxRecognitionService.update_rule(
            rule_id=rule_id,
            updates=payload.model_dump(exclude_none=True),
            actor_id=current_user.get("id", "admin"),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not updated:
        raise HTTPException(status_code=404, detail="Recognition rule not found")
    return {"success": True, "rule": updated}


@router.delete("/case-mailbox/recognition-rules/{rule_id}")
async def delete_recognition_rule(
    rule_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Delete a recognition rule (Admin only)."""
    if not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can delete recognition rules")

    deleted = await CaseMailboxRecognitionService.delete_rule(rule_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Recognition rule not found")
    return {"success": True, "deleted_id": rule_id}


@router.get("/case-mailbox/my-today")
async def get_my_today_mailbox_alerts(
    current_user: dict = Depends(get_current_user),
):
    """Return current staff user's My Today email alerts and auto-created mailbox tasks."""
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role == "client":
        raise HTTPException(status_code=403, detail="Clients cannot access staff My Today mailbox alerts")

    user_id = str(current_user.get("id", ""))
    alerts_cursor = (
        db[NOTIFICATIONS_COL]
        .find(
            {
                "user_id": user_id,
                "type": {"$in": ["case_mailbox_alert", "case_mailbox_bounce_alert", "case_mailbox_complaint_alert"]},
            },
            {"_id": 0},
        )
        .sort("created_at", -1)
        .limit(50)
    )
    alerts = await alerts_cursor.to_list(length=50)
    for a in alerts:
        a["created_at"] = _iso(a.get("created_at"))

    tasks_cursor = (
        db[TASKS_COL]
        .find({"assignee_id": user_id, "source": "case_mailbox", "archived": {"$ne": True}}, {"_id": 0})
        .sort("created_at", -1)
        .limit(50)
    )
    tasks = await tasks_cursor.to_list(length=50)
    for t in tasks:
        t["created_at"] = _iso(t.get("created_at"))
        t["updated_at"] = _iso(t.get("updated_at"))

    unread_alerts = sum(1 for a in alerts if not a.get("read"))
    return {
        "alerts": alerts,
        "unread_alerts": unread_alerts,
        "tasks": tasks,
        "pending_tasks": sum(1 for t in tasks if t.get("status") != "done"),
    }


# ─────────────────────────────────────────────────────────────────────────────
# 7. Prompt 4D: Outbound Sending, Coordinator Permission, Daily Limits & Events
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/case-workspace/{case_id}/emails/send")
async def send_case_mailbox_email(
    case_id: str,
    payload: OutboundEmailSendPayload,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Send new email, reply, reply-all, or forward from the case's dedicated portal address.

    - From = case mailbox address; case signature appended; case documents attachable.
    - RFC 5322 Message-ID, In-Reply-To, References, Thread-Topic for Gmail & Outlook threading.
    - DKIM signed for the case sub-domain.
    - Admin, Case Head, Case Manager allowed; Coordinator ONLY if Case Head allowed on this case.
    - Enforces Admin-configured per-user daily send limit and logs every send to case_email_audit.
    """
    return await CaseMailboxOutboundService.send_case_email(
        case_id=case_id,
        mode=payload.mode,
        to_addresses=payload.to,
        cc_addresses=payload.cc,
        bcc_addresses=payload.bcc,
        subject=payload.subject,
        body=payload.body,
        current_user=current_user,
        client_ip=_get_client_ip(request),
        parent_email_id=payload.parent_email_id,
        document_ids=payload.document_ids,
        draft_id=payload.draft_id,
        include_signature=payload.include_signature,
    )


@router.get("/case-workspace/{case_id}/mailbox/send-quota")
async def get_case_mailbox_send_quota(
    case_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Return current user's daily send quota and whether they are permitted to send on this case."""
    case_doc = await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")
    can_send = await CaseAccessService.check_case_access(case_doc, current_user, "case.mail.send")
    quota = await CaseMailboxOutboundService.get_user_send_quota(str(current_user.get("id", "")))
    return {
        "case_id": case_id,
        "can_send": can_send,
        "mail_send_allowed_users": case_doc.get("mail_send_allowed_users") or [],
        **quota,
    }


@router.post("/case-workspace/{case_id}/mailbox/coordinator-send-permission")
async def toggle_coordinator_send_permission(
    case_id: str,
    payload: CoordinatorSendPermissionRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Grant or revoke a Coordinator's per-case email sending permission (Admin / Case Head only)."""
    return await CaseMailboxOutboundService.set_coordinator_send_permission(
        case_id=case_id,
        target_user_id=payload.user_id,
        allowed=payload.allowed,
        actor_user=current_user,
        client_ip=_get_client_ip(request),
        reason=payload.reason,
    )


@router.get("/case-mailbox/send-limits")
async def list_daily_send_limits(
    current_user: dict = Depends(get_current_user),
):
    """View default and per-user daily outbound send limits (Admin & Case Head)."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(status_code=403, detail="Only Admin or Case Head can view send limits")
    return await CaseMailboxOutboundService.list_send_limits()


@router.put("/case-mailbox/send-limits/default")
async def update_default_daily_send_limit(
    payload: DailySendLimitUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    """Set global default per-user daily send limit (Admin only)."""
    if not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can configure daily send limits")
    return await CaseMailboxOutboundService.set_default_daily_limit(
        daily_limit=payload.daily_limit,
        actor_id=str(current_user.get("id", "admin")),
    )


@router.put("/case-mailbox/send-limits/{user_id}")
async def update_user_daily_send_limit(
    user_id: str,
    payload: DailySendLimitUpdateRequest,
    current_user: dict = Depends(get_current_user),
):
    """Set custom daily send limit for a specific staff user (Admin only)."""
    if not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Only Admin can configure daily send limits")
    return await CaseMailboxOutboundService.set_user_daily_limit(
        user_id=user_id,
        daily_limit=payload.daily_limit,
        actor_id=str(current_user.get("id", "admin")),
    )


@router.post("/case-mailbox/webhook/events")
@router.post("/mail-webhook/events")
async def ses_bounce_complaint_webhook(
    request: Request,
):
    """Receive Amazon SES SNS Bounce, Complaint, and Delivery notifications.

    Marks affected mailbox/email and alerts the case owner in My Today.
    """
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON webhook body")

    return await CaseMailboxOutboundService.process_delivery_event_webhook(
        headers=dict(request.headers),
        payload=payload,
        client_ip=_get_client_ip(request),
    )


# ─────────────────────────────────────────────────────────────────────────────
# 8. Prompt 4E: Mailbox Migration Register, MBOX Import, Leftover Watch & Retire
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/mailbox-migration/register")
async def get_mailbox_migration_register(
    wave: Optional[str] = None,
    ownership: Optional[str] = None,
    retire_status: Optional[str] = None,
    search: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """List Mailbox Migration Register rows (Admin: all cases; Case Head: permitted area)."""
    return await CaseMailboxMigrationService.list_migration_register(
        current_user=current_user,
        wave=wave,
        ownership=ownership,
        retire_status=retire_status,
        search=search,
    )


@router.post("/mailbox-migration/initialize")
async def initialize_mailbox_migration_row(
    payload: MailboxMigrationCreate,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Record a legacy address in the Mailbox Migration Register (LEAMSS-created or client personal)."""
    rec = await CaseMailboxMigrationService.register_legacy_address(
        case_id=payload.case_id,
        legacy_address=payload.legacy_address,
        account_ownership=payload.account_ownership,
        wave=payload.wave,
        current_user=current_user,
        portals=payload.portals,
        notes=payload.notes,
        client_ip=_get_client_ip(request),
    )
    return {"success": True, "record": rec}


@router.get("/mailbox-migration/export")
async def export_mailbox_migration_register_csv(
    current_user: dict = Depends(get_current_user),
):
    """Export Mailbox Migration Register CSV matching the official Tracker sheet."""
    csv_text = await CaseMailboxMigrationService.export_register_csv(current_user)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="mailbox_migration_register.csv"'},
    )


@router.post("/mailbox-migration/import-csv")
async def import_mailbox_migration_register_csv(
    request: Request,
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """Import rows from a Mailbox Migration Register tracker CSV."""
    csv_bytes = await file.read()
    return await CaseMailboxMigrationService.import_register_csv(
        csv_bytes=csv_bytes,
        current_user=current_user,
        client_ip=_get_client_ip(request),
    )


@router.get("/mailbox-migration/leftover-watch")
async def get_global_leftover_mail_watch(
    current_user: dict = Depends(get_current_user),
):
    """List senders still writing to legacy addresses across permitted cases."""
    return await CaseMailboxMigrationService.get_leftover_mail_watch(current_user=current_user)


@router.get("/mailbox-migration/{migration_id}/leftover-senders")
async def get_single_migration_leftover_senders(
    migration_id: str,
    current_user: dict = Depends(get_current_user),
):
    """List senders still writing to a specific legacy address."""
    return await CaseMailboxMigrationService.get_leftover_mail_watch(
        current_user=current_user,
        migration_id=migration_id,
    )


@router.post("/mailbox-migration/{migration_id}/verify-forwarding")
async def verify_migration_forwarding(
    migration_id: str,
    request: Request,
    payload: Optional[VerifyForwardingRequest] = None,
    current_user: dict = Depends(get_current_user),
):
    """Mark forwarding test email received & verified (blocked for client_personal emails)."""
    req = payload or VerifyForwardingRequest()
    return await CaseMailboxMigrationService.verify_forwarding(
        migration_id=migration_id,
        current_user=current_user,
        notes=req.notes,
        client_ip=_get_client_ip(request),
    )


@router.put("/mailbox-migration/{migration_id}/registrations/{portal:path}")
async def update_migration_portal_registration(
    migration_id: str,
    portal: str,
    payload: PortalRegistrationUpdate,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Update migration status, change date, and proof document for a specific portal."""
    return await CaseMailboxMigrationService.update_portal_registration(
        migration_id=migration_id,
        portal_name=portal,
        status=payload.status,
        current_user=current_user,
        changed_on=payload.changed_on,
        evidence_doc_id=payload.evidence_doc_id,
        notes=payload.notes,
        client_ip=_get_client_ip(request),
    )


@router.post("/mailbox-migration/{migration_id}/retire")
async def retire_legacy_mailbox_account(
    migration_id: str,
    request: Request,
    payload: Optional[RetireMailboxRequest] = None,
    current_user: dict = Depends(get_current_user),
):
    """Safely retire a legacy account after all registrations are updated & 90 days quiet.

    Rotates password in Vault, keeps forwarding ON, creates 12-month keepalive task, never deletes account.
    """
    req = payload or RetireMailboxRequest()
    return await CaseMailboxMigrationService.retire_legacy_account(
        migration_id=migration_id,
        current_user=current_user,
        client_ip=_get_client_ip(request),
        reason=req.reason,
    )


@router.post("/case-workspace/{case_id}/mailbox/import-mbox")
async def import_old_emails_mbox_for_case(
    case_id: str,
    request: Request,
    file: UploadFile = File(...),
    migration_id: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user),
):
    """Upload a Google Takeout MBOX archive for a case (deduplicated by Message-ID, temp file deleted)."""
    mbox_bytes = await file.read()
    return await CaseMailboxMigrationService.import_mbox_archive(
        case_id=case_id,
        mbox_bytes=mbox_bytes,
        filename=file.filename or "takeout.mbox",
        current_user=current_user,
        client_ip=_get_client_ip(request),
        migration_id=migration_id,
    )


@router.post("/mailbox-migration/{migration_id}/import-mbox")
async def import_old_emails_mbox_for_migration(
    migration_id: str,
    request: Request,
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    """Upload a Google Takeout MBOX archive directly against a Mailbox Migration Register row."""
    rec = await db[MIGRATION_COL].find_one({"id": migration_id}, {"_id": 0})
    if not rec:
        raise HTTPException(status_code=404, detail="Migration record not found")
    mbox_bytes = await file.read()
    return await CaseMailboxMigrationService.import_mbox_archive(
        case_id=rec["case_id"],
        mbox_bytes=mbox_bytes,
        filename=file.filename or "takeout.mbox",
        current_user=current_user,
        client_ip=_get_client_ip(request),
        migration_id=migration_id,
    )


@router.get("/case-workspace/{case_id}/mailbox/import-jobs")
async def list_case_mbox_import_jobs(
    case_id: str,
    current_user: dict = Depends(get_current_user),
):
    """List past MBOX history import jobs & error reports for a case."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")
    jobs = await db[IMPORT_JOBS_COL].find({"case_id": case_id}, {"_id": 0}).sort("started_at", -1).to_list(length=50)
    for j in jobs:
        j["started_at"] = _iso(j.get("started_at"))
        j["completed_at"] = _iso(j.get("completed_at"))
    return {"case_id": case_id, "jobs": jobs, "count": len(jobs)}


# ─────────────────────────────────────────────────────────────────────────────
# 9. Standalone Chrome Webmail (/api/webmail/*) — Isolated Per-Mailbox Sessions
# ─────────────────────────────────────────────────────────────────────────────

_webmail_bearer = HTTPBearer(auto_error=False)


def _webmail_jwt_secret() -> str:
    """Cryptographically derived secret strictly isolated from staff & client-portal JWTs."""
    return hashlib.sha256(f"{JWT_SECRET}:case_mailbox_webmail_v1".encode("utf-8")).hexdigest()


def _create_webmail_token(mb: Dict[str, Any]) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "scope": "case_mailbox_webmail",
        "mailbox_id": mb["id"],
        "case_id": mb.get("case_id"),
        "address": mb["address"],
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=8)).timestamp()),
    }
    return jwt.encode(payload, _webmail_jwt_secret(), algorithm="HS256")


async def get_current_webmail_session(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_webmail_bearer),
) -> Dict[str, Any]:
    if not credentials or not credentials.credentials:
        raise HTTPException(status_code=401, detail="Webmail authentication required")
    try:
        payload = jwt.decode(
            credentials.credentials,
            _webmail_jwt_secret(),
            algorithms=["HS256"],
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Webmail session expired. Please sign in again.")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid webmail session token")

    if payload.get("scope") != "case_mailbox_webmail" or not payload.get("mailbox_id"):
        raise HTTPException(status_code=401, detail="Invalid webmail session scope")

    mb = await db[MAILBOXES_COL].find_one(
        {"id": payload["mailbox_id"], "status": {"$in": ["active", "Active"]}},
        {"_id": 0, "mailbox_password_encrypted": 0},
    )
    if not mb:
        raise HTTPException(status_code=401, detail="Mailbox is inactive or no longer available")
    return mb


def _webmail_mailbox_scope_filter(mb: Dict[str, Any]) -> Dict[str, Any]:
    """Strict per-mailbox query filter so a webmail session only sees its own emails."""
    addr_rx = re.escape((mb.get("address") or "").strip().lower())
    return {
        "$or": [
            {"mailbox_id": mb["id"]},
            {
                "case_id": mb.get("case_id"),
                "mailbox_id": None,
                "$or": [
                    {"to": {"$regex": addr_rx, "$options": "i"}},
                    {"from": {"$regex": addr_rx, "$options": "i"}},
                ],
            },
        ]
    }


@router.post("/webmail/login")
async def standalone_webmail_login(
    payload: WebmailLoginRequest,
    request: Request,
):
    """Sign in directly to a client's standalone Chrome Webmail inbox using email + standalone password."""
    mb = await CaseMailboxService.authenticate_webmail_mailbox(
        email_address=payload.email,
        password=payload.password,
        client_ip=_get_client_ip(request),
    )
    token = _create_webmail_token(mb)
    case_doc = None
    if mb.get("case_id"):
        case_doc = await db[CASES_COL].find_one(
            {"id": mb["case_id"]},
            {"_id": 0, "id": 1, "case_number": 1, "client_name": 1, "applicant_name": 1},
        )
    display_name = (
        (case_doc or {}).get("client_name")
        or (case_doc or {}).get("applicant_name")
        or mb["address"].split("@")[0]
    )
    return {
        "success": True,
        "access_token": token,
        "token_type": "bearer",
        "expires_in_seconds": 8 * 3600,
        "mailbox": {
            "id": mb["id"],
            "case_id": mb.get("case_id"),
            "case_number": (case_doc or {}).get("case_number"),
            "address": mb["address"],
            "display_name": display_name,
            "applicant_id": mb.get("applicant_id", "PA"),
        },
    }


@router.get("/case-mailbox/directory")
async def get_client_mailbox_directory(
    current_user: dict = Depends(get_current_user),
):
    """Admin & Case Head-only directory listing total created client mailboxes (2, 3, 50...) without passwords."""
    if not _is_admin_or_case_head(current_user):
        raise HTTPException(status_code=403, detail="Only Admin or Case Head can view the client mailbox directory")
    return await CaseMailboxService.list_client_mailbox_directory()


async def _compute_webmail_folder_counts(scope_q: Dict[str, Any]) -> Dict[str, int]:
    """Compute Gmail-style folder counts strictly scoped to a single standalone webmail mailbox."""
    not_draft_or_trash = {"status": {"$nin": ["draft", "trashed"]}}
    inbox_count = await db[EMAILS_COL].count_documents({"$and": [scope_q, {"direction": "in", **not_draft_or_trash}]})
    sent_count = await db[EMAILS_COL].count_documents({"$and": [scope_q, {"direction": "out", **not_draft_or_trash}]})
    starred_count = await db[EMAILS_COL].count_documents({"$and": [scope_q, {"is_starred": True, "status": {"$ne": "trashed"}}]})
    drafts_count = await db[EMAILS_COL].count_documents({"$and": [scope_q, {"status": "draft"}]})
    trash_count = await db[EMAILS_COL].count_documents({"$and": [scope_q, {"status": "trashed"}]})
    codes_count = await db[EMAILS_COL].count_documents(
        {"$and": [scope_q, {"status": {"$ne": "trashed"}}, {"$or": [{"has_code": True}, {"category": EmailCategory.LOGIN_CODE.value}]}]}
    )
    unread_count = await db[EMAILS_COL].count_documents(
        {
            "$and": [
                scope_q,
                {"direction": "in", **not_draft_or_trash},
                {"$or": [{"is_read": False}, {"is_read": {"$exists": False}}]},
            ]
        }
    )
    return {
        "inbox": inbox_count,
        "starred": starred_count,
        "sent": sent_count,
        "drafts": drafts_count,
        "codes": codes_count,
        "trash": trash_count,
        "all": inbox_count + sent_count,
        "unread": unread_count,
    }


@router.get("/webmail/me")
async def standalone_webmail_me(
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """Return profile & folder counts for the currently logged-in standalone webmail mailbox."""
    scope_q = _webmail_mailbox_scope_filter(mb)
    folder_counts = await _compute_webmail_folder_counts(scope_q)
    case_doc = None
    if mb.get("case_id"):
        case_doc = await db[CASES_COL].find_one(
            {"id": mb["case_id"]},
            {"_id": 0, "id": 1, "case_number": 1, "client_name": 1, "applicant_name": 1},
        )
    display_name = (
        (case_doc or {}).get("client_name")
        or (case_doc or {}).get("applicant_name")
        or mb["address"].split("@")[0]
    )
    return {
        "mailbox": {
            "id": mb["id"],
            "case_id": mb.get("case_id"),
            "case_number": (case_doc or {}).get("case_number"),
            "address": mb["address"],
            "display_name": display_name,
            "applicant_id": mb.get("applicant_id", "PA"),
        },
        "folder_counts": folder_counts,
    }


@router.get("/webmail/messages")
async def standalone_webmail_list_messages(
    folder: str = Query("inbox", description="inbox | starred | sent | drafts | codes | trash | all"),
    q: Optional[str] = Query(None, description="Optional search query"),
    limit: int = Query(50, ge=1, le=200),
    skip: int = Query(0, ge=0),
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """List emails strictly for the logged-in standalone webmail mailbox."""
    scope_q = _webmail_mailbox_scope_filter(mb)
    and_parts: List[Dict[str, Any]] = [scope_q]

    if folder == "inbox":
        and_parts.append({"direction": "in", "status": {"$nin": ["draft", "trashed"]}})
    elif folder == "starred":
        and_parts.append({"is_starred": True, "status": {"$ne": "trashed"}})
    elif folder == "sent":
        and_parts.append({"direction": "out", "status": {"$nin": ["draft", "trashed"]}})
    elif folder == "drafts":
        and_parts.append({"status": "draft"})
    elif folder == "trash":
        and_parts.append({"status": "trashed"})
    elif folder == "codes":
        and_parts.append({"status": {"$ne": "trashed"}, "$or": [{"has_code": True}, {"category": EmailCategory.LOGIN_CODE.value}]})
    else:
        and_parts.append({"status": {"$nin": ["draft", "trashed"]}})

    if q and q.strip():
        rx = re.escape(q.strip())
        and_parts.append(
            {
                "$or": [
                    {"subject": {"$regex": rx, "$options": "i"}},
                    {"from": {"$regex": rx, "$options": "i"}},
                    {"to": {"$regex": rx, "$options": "i"}},
                ]
            }
        )

    final_q: Dict[str, Any] = {"$and": and_parts}
    cursor = (
        db[EMAILS_COL]
        .find(final_q, {"_id": 0, "body_encrypted": 0, "body_html_encrypted": 0})
        .sort("received_at", -1)
        .skip(skip)
        .limit(limit)
    )
    emails = await cursor.to_list(length=limit)

    for em in emails:
        em["received_at"] = _iso(em.get("received_at"))
        em["created_at"] = _iso(em.get("created_at"))
        em["shared_at"] = _iso(em.get("shared_at"))
        em["forwarded_to_cm_at"] = _iso(em.get("forwarded_to_cm_at"))
        em["is_starred"] = bool(em.get("is_starred"))
        att_count = await db[ATTACHMENTS_COL].count_documents({"email_id": em["id"]})
        em["attachment_count"] = att_count
        em["has_attachments"] = att_count > 0

    total = await db[EMAILS_COL].count_documents(final_q)
    folder_counts = await _compute_webmail_folder_counts(scope_q)

    return {
        "mailbox_id": mb["id"],
        "address": mb["address"],
        "folder": folder,
        "messages": emails,
        "total": total,
        "folder_counts": folder_counts,
    }


@router.get("/webmail/messages/{message_id}")
async def standalone_webmail_get_message(
    message_id: str,
    request: Request,
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """Read a full message strictly belonging to the logged-in standalone webmail mailbox."""
    scope_q = _webmail_mailbox_scope_filter(mb)
    email_doc = await db[EMAILS_COL].find_one({"$and": [scope_q, {"id": message_id}]}, {"_id": 0})
    if not email_doc:
        raise HTTPException(status_code=404, detail="Message not found in this mailbox")

    if not email_doc.get("is_read"):
        await db[EMAILS_COL].update_one({"id": message_id}, {"$set": {"is_read": True}})
        email_doc["is_read"] = True

    body_text = ""
    if email_doc.get("body_encrypted"):
        try:
            body_text = VaultEncryptionService.decrypt(email_doc["body_encrypted"])
        except Exception:
            body_text = ""

    body_html = None
    if email_doc.get("body_html_encrypted"):
        try:
            body_html = VaultEncryptionService.decrypt(email_doc["body_html_encrypted"])
        except Exception:
            body_html = None

    att_cursor = db[ATTACHMENTS_COL].find({"email_id": message_id}, {"_id": 0})
    attachments = await att_cursor.to_list(length=50)
    safe_attachments = []
    for a in attachments:
        local_path = a.get("local_storage_path")
        can_download = bool(
            a.get("scan_result") == "clean"
            and local_path
            and Path(local_path).is_file()
        )
        safe_attachments.append({
            "id": a["id"],
            "filename": a.get("filename") or "attachment",
            "size": a.get("size", 0),
            "content_type": a.get("content_type") or "application/octet-stream",
            "scan_result": a.get("scan_result") or "clean",
            "can_download": can_download,
        })

    # If the message contains an extracted gov portal OTP code, expose it cleanly to the authenticated mailbox owner
    detected_code = None
    if email_doc.get("has_code") or email_doc.get("category") == EmailCategory.LOGIN_CODE.value:
        c_doc = await db[CODES_COL].find_one({"email_id": message_id}, {"_id": 0})
        if c_doc and c_doc.get("code_encrypted"):
            try:
                raw_code = VaultEncryptionService.decrypt(c_doc["code_encrypted"])
                detected_code = {
                    "id": c_doc["id"],
                    "portal_name": c_doc.get("portal_name") or "Portal",
                    "code": raw_code,
                    "expires_at": _iso(c_doc.get("expires_at")),
                }
            except Exception:
                detected_code = None

    await CaseMailboxService._log_audit(
        case_id=mb.get("case_id") or "unknown",
        action="webmail.message_opened",
        user_id=f"webmail:{mb['id']}",
        user_role="webmail",
        email_id=message_id,
        ip=_get_client_ip(request),
        details={"mailbox_id": mb["id"], "email_id": message_id},
    )

    resp = dict(email_doc)
    resp.pop("body_encrypted", None)
    resp.pop("body_html_encrypted", None)
    resp["body_text"] = body_text
    resp["body_html"] = body_html
    resp["attachments"] = safe_attachments
    resp["detected_code"] = detected_code
    resp["is_starred"] = bool(resp.get("is_starred"))
    resp["received_at"] = _iso(resp.get("received_at"))
    resp["created_at"] = _iso(resp.get("created_at"))
    resp["shared_at"] = _iso(resp.get("shared_at"))

    # Fetch chronological conversation thread messages in this same mailbox (Inbox + Sent replies together)
    thread_key = email_doc.get("thread_id") or message_id
    thread_cursor = (
        db[EMAILS_COL]
        .find(
            {"$and": [scope_q, {"status": {"$ne": "trashed"}}, {"$or": [{"thread_id": thread_key}, {"id": thread_key}]}]},
            {"_id": 0},
        )
        .sort("received_at", 1)
    )
    thread_raw = await thread_cursor.to_list(length=50)
    thread_messages: List[Dict[str, Any]] = []
    for tm in thread_raw:
        tm_text = ""
        if tm.get("body_encrypted"):
            try:
                tm_text = VaultEncryptionService.decrypt(tm["body_encrypted"])
            except Exception:
                tm_text = ""
        tm_html = None
        if tm.get("body_html_encrypted"):
            try:
                tm_html = VaultEncryptionService.decrypt(tm["body_html_encrypted"])
            except Exception:
                tm_html = None
        thread_messages.append({
            "id": tm["id"],
            "direction": tm.get("direction", "in"),
            "status": tm.get("status", "new"),
            "from": tm.get("from"),
            "to": tm.get("to") or [],
            "cc": tm.get("cc") or [],
            "subject": tm.get("subject"),
            "received_at": _iso(tm.get("received_at") or tm.get("created_at")),
            "body_text": tm_text,
            "body_html": tm_html,
        })
    resp["thread_messages"] = thread_messages
    return resp


@router.patch("/webmail/messages/{message_id}")
async def standalone_webmail_patch_message(
    message_id: str,
    payload: WebmailMessagePatchRequest,
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """Toggle Starred, Read/Unread, or Trash status strictly on messages belonging to this standalone mailbox."""
    scope_q = _webmail_mailbox_scope_filter(mb)
    email_doc = await db[EMAILS_COL].find_one({"$and": [scope_q, {"id": message_id}]}, {"_id": 0})
    if not email_doc:
        raise HTTPException(status_code=404, detail="Message not found in this mailbox")

    updates: Dict[str, Any] = {}
    if payload.is_starred is not None:
        updates["is_starred"] = bool(payload.is_starred)
    if payload.is_read is not None:
        updates["is_read"] = bool(payload.is_read)
    if payload.trashed is not None:
        if payload.trashed:
            updates["status_before_trash"] = email_doc.get("status") or ("new" if email_doc.get("direction") == "in" else "sent")
            updates["status"] = "trashed"
        else:
            updates["status"] = email_doc.get("status_before_trash") or ("new" if email_doc.get("direction") == "in" else "sent")

    if updates:
        await db[EMAILS_COL].update_one({"id": message_id}, {"$set": updates})

    folder_counts = await _compute_webmail_folder_counts(scope_q)
    return {"success": True, "id": message_id, **updates, "folder_counts": folder_counts}


@router.post("/webmail/drafts")
async def standalone_webmail_save_draft(
    payload: WebmailDraftRequest,
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """Create or update an encrypted draft strictly inside this standalone webmail mailbox."""
    now = datetime.now(timezone.utc)
    plain_text = (payload.body_text or "").strip()
    if not plain_text and payload.body_html:
        plain_text = re.sub(r"<[^>]+>", " ", payload.body_html)
        plain_text = re.sub(r"\s+", " ", plain_text).strip()

    encrypted_body = VaultEncryptionService.encrypt(plain_text)
    encrypted_html = VaultEncryptionService.encrypt(payload.body_html) if payload.body_html else None
    clean_to = [a.strip() for a in (payload.to or []) if a and a.strip()]
    clean_cc = [a.strip() for a in (payload.cc or []) if a and a.strip()]
    clean_bcc = [a.strip() for a in (payload.bcc or []) if a and a.strip()]

    if payload.draft_id:
        existing = await db[EMAILS_COL].find_one(
            {"id": payload.draft_id, "mailbox_id": mb["id"], "status": "draft"},
            {"_id": 0, "id": 1},
        )
        if existing:
            await db[EMAILS_COL].update_one(
                {"id": payload.draft_id},
                {
                    "$set": {
                        "to": clean_to,
                        "cc": clean_cc,
                        "bcc": clean_bcc,
                        "subject": (payload.subject or "").strip() or "(No Subject)",
                        "body_encrypted": encrypted_body,
                        "body_html_encrypted": encrypted_html,
                        "received_at": now,
                        "updated_at": now,
                    }
                },
            )
            return {"success": True, "id": payload.draft_id, "status": "draft"}

    draft_id = str(uuid.uuid4())
    doc = {
        "id": draft_id,
        "mailbox_id": mb["id"],
        "case_id": mb.get("case_id") or "unknown",
        "direction": "out",
        "from": mb["address"],
        "to": clean_to,
        "cc": clean_cc,
        "bcc": clean_bcc,
        "subject": (payload.subject or "").strip() or "(No Subject)",
        "received_at": now,
        "raw_object_key": None,
        "body_encrypted": encrypted_body,
        "body_html_encrypted": encrypted_html,
        "category": EmailCategory.CORRESPONDENCE.value,
        "extracted_fields": {},
        "matched_by": "webmail_draft",
        "confidence": 1.0,
        "thread_id": draft_id,
        "assigned_to": None,
        "status": "draft",
        "is_read": True,
        "is_starred": False,
        "shared_to_client": False,
        "has_code": False,
        "created_at": now,
    }
    await db[EMAILS_COL].insert_one(doc)
    return {"success": True, "id": draft_id, "status": "draft"}


@router.delete("/webmail/drafts/{draft_id}")
async def standalone_webmail_delete_draft(
    draft_id: str,
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """Discard a draft strictly belonging to the logged-in standalone webmail mailbox."""
    res = await db[EMAILS_COL].delete_one({"id": draft_id, "mailbox_id": mb["id"], "status": "draft"})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Draft not found")
    return {"success": True, "deleted": draft_id}


@router.get("/webmail/messages/{message_id}/attachments/{attachment_id}")
async def standalone_webmail_download_attachment(
    message_id: str,
    attachment_id: str,
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """Download a clean attachment strictly belonging to the logged-in standalone webmail mailbox."""
    scope_q = _webmail_mailbox_scope_filter(mb)
    email_doc = await db[EMAILS_COL].find_one({"$and": [scope_q, {"id": message_id}]}, {"_id": 0, "id": 1})
    if not email_doc:
        raise HTTPException(status_code=404, detail="Message not found in this mailbox")

    att_doc = await db[ATTACHMENTS_COL].find_one(
        {"id": attachment_id, "email_id": message_id},
        {"_id": 0},
    )
    if not att_doc:
        raise HTTPException(status_code=404, detail="Attachment not found")
    if att_doc.get("scan_result") != "clean":
        raise HTTPException(status_code=403, detail="Attachment was quarantined and cannot be downloaded")

    local_path = att_doc.get("local_storage_path")
    if not local_path or not Path(local_path).is_file():
        raise HTTPException(status_code=404, detail="Attachment binary is not available locally")

    return FileResponse(
        path=local_path,
        filename=att_doc.get("filename") or "attachment",
        media_type=att_doc.get("content_type") or "application/octet-stream",
    )


@router.post("/webmail/send")
async def standalone_webmail_send(
    payload: WebmailSendRequest,
    request: Request,
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """Send a new email, reply, or forward (with Bcc, rich HTML & attachments) from the standalone mailbox via Amazon SES."""
    return await CaseMailboxService.send_webmail_email(
        mailbox_doc=mb,
        to_addresses=payload.to,
        cc_addresses=payload.cc,
        bcc_addresses=payload.bcc,
        subject=payload.subject,
        body_text=payload.body_text,
        body_html=payload.body_html,
        reply_to_message_id=payload.reply_to_message_id,
        draft_id=payload.draft_id,
        attachments=[a.model_dump() for a in (payload.attachments or [])],
        client_ip=_get_client_ip(request),
    )


@router.post("/webmail/sync")
async def standalone_webmail_sync(
    mb: Dict[str, Any] = Depends(get_current_webmail_session),
):
    """Trigger immediate inbound sync from Amazon SES + S3 (or configured fallback) for the logged-in webmail user."""
    ses_cfg = await CaseMailboxService.get_ses_config(include_encrypted=True)
    if ses_cfg.get("configured") and ses_cfg.get("s3_bucket"):
        try:
            res = await CaseMailboxService.sync_from_amazon_ses_s3(actor_id=f"webmail:{mb['id']}", limit=20)
            return {"success": True, "provider": "amazon_ses", **res}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Amazon SES/S3 sync error: {exc}")

    return {"success": True, "provider": "local", "ingested": 0, "message": "No external S3 bucket configured yet"}




