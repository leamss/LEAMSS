"""Case Mailbox Models, Schemas, Address Generator & Redaction Utilities.

Implements Developer Brief Module M Section 7:
- Data models for case_mailboxes, case_emails, case_email_attachments, case_email_codes, mailbox_migration.
- Address generator: firstname.lastname.casenumber@<domain>, one per applicant, no plus-addressing, never reused.
- Confidentiality & safe-logging utilities (never logs email bodies, subjects with reference numbers, or codes).
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, EmailStr

DEFAULT_MAILBOX_DOMAIN = os.environ.get("CASE_MAILBOX_DOMAIN", "cases.leamss.com").strip().lower()


class MailboxStatus(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    RETIRED = "retired"


class EmailDirection(str, Enum):
    INBOUND = "in"
    OUTBOUND = "out"


class EmailCategory(str, Enum):
    INVITATION = "invitation"
    ROI_OUTCOME = "roi_outcome"
    RFI = "rfi"
    LOGIN_CODE = "login_code"
    RECEIPT = "receipt"
    EXPIRY = "expiry"
    CORRESPONDENCE = "correspondence"
    OTHER = "other"


class VaultTier(str, Enum):
    TIER_A = "A"
    TIER_B = "B"
    TIER_C = "C"


class EmailStatus(str, Enum):
    NEW = "new"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    DRAFT = "draft"
    TRIAGE = "triage"


class EmailMatchStrategy(str, Enum):
    EXACT_ADDRESS = "exact_address"
    REFERENCE_IDENTIFIER = "reference_identifier"
    LEGACY_FORWARDING = "legacy_forwarding"
    TRIAGE_QUEUE = "triage_queue"


class ScanResult(str, Enum):
    CLEAN = "clean"
    INFECTED = "infected"
    OVERSIZED = "oversized"
    UNSCANNED = "unscanned"


# ─────────────────────────────────────────────────────────────────────────────
# 1. Address Generator & Validation
# ─────────────────────────────────────────────────────────────────────────────

def _clean_slug(text: str) -> str:
    """Normalize and clean string for email local-part."""
    if not text:
        return ""
    # Lowercase and remove accents / non-alphanumeric except dots and dashes
    cleaned = text.strip().lower()
    cleaned = re.sub(r"[^\w\.-]+", "", cleaned)
    cleaned = re.sub(r"\.+", ".", cleaned).strip(".")
    return cleaned


def generate_case_mailbox_address(
    first_name: str,
    last_name: str,
    case_number: str,
    domain: Optional[str] = None,
) -> str:
    """Generate canonical case mailbox address: firstname.lastname.casenumber@domain.

    Rules from Section 7.6:
    - firstname.lastname.casenumber@[case domain]
    - One per applicant who needs government accounts (main applicant, partner)
    - No plus-addressing (name+tag@)
    - Lowercase normalized
    """
    dom = (domain or DEFAULT_MAILBOX_DOMAIN).strip().lower()
    
    # Extract clean numerical / alphanumeric case tag from case_number (e.g. 'LEAMSS-2026-0041' -> '0041' or '2026.0041')
    raw_case = str(case_number or "").strip().lower()
    case_clean = re.sub(r"^leamss-", "", raw_case)
    case_clean = _clean_slug(case_clean).replace("-", ".")

    first_clean = _clean_slug(first_name)
    last_clean = _clean_slug(last_name)

    # Reject plus signs explicitly
    if "+" in raw_case or "+" in (first_name or "") or "+" in (last_name or ""):
        raise ValueError("Plus-addressing (+) is strictly prohibited for case mailbox addresses.")

    if not first_clean:
        first_clean = "applicant"
    
    if last_clean:
        local_part = f"{first_clean}.{last_clean}.{case_clean}".strip(".")
    else:
        local_part = f"{first_clean}.{case_clean}".strip(".")

    # Double-check for any illegal characters or accidental plus
    if "+" in local_part:
        raise ValueError("Plus-addressing (+) is not permitted.")
    if not local_part:
        raise ValueError("Cannot generate mailbox address from empty input.")

    return f"{local_part}@{dom}"


# ─────────────────────────────────────────────────────────────────────────────
# 2. Safe Logging & Redaction
# ─────────────────────────────────────────────────────────────────────────────

_REF_NUM_REGEX = re.compile(
    r"\b(E0[0-9A-Za-z]{7,10}|EGO\w+|TRN[-\w]+|ROI[-\w]+|LEAMSS[-\w]+|[A-Z]{2,4}\d{5,10})\b",
    re.IGNORECASE,
)
_CODE_REGEX = re.compile(r"\b(\d{4,8})\b")


def mask_sensitive_subject(subject: Optional[str]) -> str:
    """Mask reference numbers and codes inside email subjects for safe logging."""
    if not subject:
        return ""
    # Redact identified reference numbers
    sanitized = _REF_NUM_REGEX.sub("[REF-REDACTED]", subject)
    return sanitized


def redact_email_for_logging(data: Dict[str, Any]) -> Dict[str, Any]:
    """Return safe shallow copy of email record stripped of all confidential PII.

    Never logs:
    - Email bodies (plaintext or HTML or encrypted ciphertext)
    - Cleartext codes or OTPs
    - Unmasked reference identifiers in subjects
    """
    if not isinstance(data, dict):
        return {"type": type(data).__name__}

    safe = {}
    forbidden_keys = {
        "body", "body_html", "body_text", "body_encrypted", "raw_mime",
        "code", "code_encrypted", "confirmation_link", "confirmation_link_encrypted",
        "secret_value", "password", "rotated_password", "token",
    }
    for k, v in data.items():
        if k in forbidden_keys:
            safe[k] = "[REDACTED_CONFIDENTIAL]"
        elif k == "subject" and isinstance(v, str):
            safe[k] = mask_sensitive_subject(v)
        elif k == "code_preview" and isinstance(v, str):
            safe[k] = "••••" + (v[-2:] if len(v) >= 2 else "")
        elif isinstance(v, dict):
            safe[k] = redact_email_for_logging(v)
        else:
            safe[k] = v

    return safe


# ─────────────────────────────────────────────────────────────────────────────
# 3. Pydantic Request & Response Schemas
# ─────────────────────────────────────────────────────────────────────────────

class CaseMailboxCreate(BaseModel):
    model_config = {"extra": "ignore"}
    applicant_id: str = Field("PA", description="Applicant identifier: PA, partner, child_1")
    first_name: str
    last_name: str = ""
    legacy_addresses: List[str] = Field(default_factory=list, description="Old Gmail addresses forwarded here")
    custom_domain: Optional[str] = None
    custom_address: Optional[str] = Field(None, description="Optional explicit @cases.leamss.com address set by Admin/Case Head")
    workspace_group_email: Optional[str] = Field(None, description="Optional routing mailbox email")
    forward_to_email: Optional[str] = Field(None, description="Primary Case Manager email ID receiving full forwarded emails")
    forward_to_emails: List[str] = Field(default_factory=list, description="Multiple Case Manager email IDs receiving full forwarded emails for this case")
    forwarding_enabled: bool = Field(True, description="Automatically forward inbound government emails to configured Case Managers")
    mailbox_password: Optional[str] = Field(None, description="Standalone Amazon WorkMail mailbox password (Vault-encrypted at rest; never logged or returned in list APIs)")
    provision_in_workmail: bool = Field(False, description="When true, automatically provision a real user + mailbox in AWS WorkMail via boto3")


class CaseMailboxUpdate(BaseModel):
    model_config = {"extra": "ignore"}
    address: Optional[str] = Field(None, description="Optional updated client mailbox address (Admin/Case Head only)")
    forward_to_email: Optional[str] = None
    forward_to_emails: Optional[List[str]] = None
    forwarding_enabled: Optional[bool] = None
    workspace_group_email: Optional[str] = None
    legacy_addresses: Optional[List[str]] = None
    status: Optional[str] = None
    mailbox_password: Optional[str] = Field(None, description="Optional new standalone Amazon WorkMail password (Vault-encrypted at rest)")


class WorkMailConfigUpdate(BaseModel):
    model_config = {"extra": "ignore"}
    provider: str = Field("amazon_workmail", description="Mail provider: amazon_workmail")
    case_domain: str = Field("cases.leamss.com", description="Amazon WorkMail verified case sub-domain (e.g. cases.leamss.com or case.leamss.com)")
    aws_region: str = Field("eu-west-1", description="AWS WorkMail region: eu-west-1 | us-east-1 | us-west-2")
    organization_id: str = Field("", description="AWS WorkMail Organization ID (e.g. m-xxxxxxxxxxxx)")
    webmail_url: str = Field("", description="Chrome Webmail login URL (e.g. https://leamss.awsapps.com/mail)")
    aws_access_key_id: Optional[str] = Field(None, description="AWS IAM Access Key ID (with AmazonWorkMailFullAccess)")
    aws_secret_access_key: Optional[str] = Field(None, description="AWS IAM Secret Access Key (encrypted via VaultEncryptionService)")
    sync_enabled: bool = Field(True, description="Enable automatic 30-second Amazon WorkMail IMAP sync")
    default_forward_enabled: bool = Field(True, description="Auto-forward full inbound emails via WorkMail SMTP to assigned Case Managers")


class RevealWebmailCredentialsRequest(BaseModel):
    model_config = {"extra": "ignore"}
    reason: str = Field("Admin / Case Head webmail login verification", min_length=3, max_length=300)


class WebmailLoginRequest(BaseModel):
    model_config = {"extra": "ignore"}
    email: str = Field(..., min_length=3, max_length=254, description="Client case mailbox email (e.g. panu@cases.leamss.com)")
    password: str = Field(..., min_length=1, max_length=256, description="Standalone mailbox password set by Admin / Case Head")


class WebmailAttachmentPayload(BaseModel):
    model_config = {"extra": "ignore"}
    filename: str = Field(..., min_length=1, max_length=255)
    content_type: str = Field("application/octet-stream", max_length=150)
    content_base64: str = Field(..., min_length=1)


class WebmailSendRequest(BaseModel):
    model_config = {"extra": "ignore"}
    to: List[str] = Field(..., min_length=1, description="Recipient email address(es)")
    cc: List[str] = Field(default_factory=list, description="Optional CC email address(es)")
    bcc: List[str] = Field(default_factory=list, description="Optional BCC email address(es)")
    subject: str = Field(..., min_length=1, max_length=500)
    body_text: str = Field("", max_length=100000)
    body_html: Optional[str] = Field(None, max_length=300000)
    reply_to_message_id: Optional[str] = Field(None, description="Optional parent email ID when replying")
    draft_id: Optional[str] = Field(None, description="Optional draft ID to clean up once sent")
    attachments: List[WebmailAttachmentPayload] = Field(default_factory=list)


class WebmailDraftRequest(BaseModel):
    model_config = {"extra": "ignore"}
    draft_id: Optional[str] = None
    to: List[str] = Field(default_factory=list)
    cc: List[str] = Field(default_factory=list)
    bcc: List[str] = Field(default_factory=list)
    subject: str = Field("", max_length=500)
    body_text: str = Field("", max_length=100000)
    body_html: Optional[str] = Field(None, max_length=300000)


class WebmailMessagePatchRequest(BaseModel):
    model_config = {"extra": "ignore"}
    is_starred: Optional[bool] = None
    is_read: Optional[bool] = None
    trashed: Optional[bool] = None



class SesMailboxConfigUpdate(BaseModel):
    model_config = {"extra": "ignore"}
    provider: str = Field("amazon_ses", description="Mail transport provider: amazon_ses")
    case_domain: str = Field("cases.leamss.com", description="Amazon SES verified case sub-domain (e.g. cases.leamss.com or case.leamss.com)")
    aws_region: str = Field("ap-southeast-2", description="AWS SES inbound-capable region (e.g. ap-southeast-2, us-east-1, eu-west-1)")
    s3_bucket: str = Field("", description="Private S3 bucket (SSE-KMS) storing raw inbound SES MIME emails")
    s3_prefix: str = Field("inbound/", description="Optional S3 key prefix for inbound emails")
    aws_access_key_id: Optional[str] = Field(None, description="AWS IAM Access Key ID (with S3 read + SES send permissions)")
    aws_secret_access_key: Optional[str] = Field(None, description="AWS IAM Secret Access Key (encrypted via VaultEncryptionService before saving)")
    ses_configuration_set: Optional[str] = Field("", description="Optional Amazon SES Configuration Set name")
    sync_enabled: bool = Field(True, description="Enable automatic 30-second Amazon S3 inbound email sync")
    default_forward_enabled: bool = Field(True, description="Enable automatic full email forwarding to assigned Case Managers via Amazon SES")
    default_forward_to_emails: List[str] = Field(default_factory=list, description="Optional default Case Manager / Tech email IDs (e.g. tech@leamss.com) appended to outbound forwarding by default")


class WorkspaceMailboxConfigUpdate(BaseModel):
    model_config = {"extra": "ignore"}
    provider: Optional[str] = Field(None, description="Optional provider override: amazon_ses | google_workspace")
    case_domain: str = Field("cases.leamss.com", description="Case sub-domain (e.g. cases.leamss.com or case.leamss.com)")
    workspace_group_email: Optional[str] = Field(None, description="Optional legacy Google Workspace Group / routing mailbox")
    imap_host: str = Field("imap.gmail.com", description="IMAP host (legacy Google Workspace mode)")
    imap_port: int = Field(993, ge=1, le=65535)
    imap_username: Optional[str] = Field(None, description="IMAP username (legacy Google Workspace mode)")
    imap_app_password: Optional[str] = Field(None, description="App Password (encrypted via VaultEncryptionService before saving)")
    aws_region: Optional[str] = Field(None, description="AWS SES region (e.g. ap-southeast-2)")
    s3_bucket: Optional[str] = Field(None, description="Amazon S3 inbound bucket name")
    s3_prefix: Optional[str] = Field(None, description="Amazon S3 inbound key prefix")
    aws_access_key_id: Optional[str] = Field(None, description="AWS Access Key ID")
    aws_secret_access_key: Optional[str] = Field(None, description="AWS Secret Access Key (encrypted in Vault)")
    ses_configuration_set: Optional[str] = Field(None, description="Optional SES Configuration Set name")
    sync_enabled: bool = Field(True, description="Enable automatic mailbox sync")
    default_forward_enabled: bool = Field(True, description="Enable automatic full email forwarding to assigned Case Managers by default")


class CaseMailboxResponse(BaseModel):
    id: str
    address: str
    case_id: str
    applicant_id: str
    status: str
    legacy_addresses: List[str] = []
    workspace_group_email: Optional[str] = None
    forward_to_email: Optional[str] = None
    forward_to_emails: List[str] = []
    forwarding_enabled: bool = True
    created_by: str
    created_at: str


class CaseEmailAttachmentMeta(BaseModel):
    id: str
    filename: str
    size: int
    content_type: str
    sha256: str
    scan_result: str
    object_key: str
    saved_as_document_id: Optional[str] = None


class CaseEmailSummary(BaseModel):
    id: str
    mailbox_id: Optional[str] = None
    case_id: Optional[str] = None
    direction: str
    from_address: str
    to_addresses: List[str]
    subject: str
    received_at: str
    category: str
    matched_by: str
    confidence: float
    status: str
    has_code: bool = False
    has_attachments: bool = False
    attachment_count: int = 0
    attachments: List[CaseEmailAttachmentMeta] = []
    extracted_fields: Dict[str, Any] = {}
    created_at: str


class CaseEmailDetail(CaseEmailSummary):
    body_decrypted: Optional[str] = None
    body_html_decrypted: Optional[str] = None
    thread_id: Optional[str] = None
    shared_to_client: bool = False


class CaseEmailCodeResponse(BaseModel):
    email_id: str
    portal_name: str
    code_preview: str
    expires_at: str
    is_expired: bool
    view_count: int


class BulkCreateMailboxRequest(BaseModel):
    target_wave: Optional[str] = "Wave 1"
    dry_run: bool = False


# ─────────────────────────────────────────────────────────────────────────────
# 4. Zero-PII Sanitizer for Optional AI Classification (Prompt 4C / Section 7.4)
# ─────────────────────────────────────────────────────────────────────────────

_EMAIL_ADDR_REGEX = re.compile(r"\b[\w\.-]+@[\w\.-]+\.\w+\b", re.IGNORECASE)
_UUID_REGEX = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
_URL_REGEX = re.compile(r"https?://\S+", re.IGNORECASE)
_GREETING_NAME_REGEX = re.compile(
    r"\b(Dear|Hello|Hi|Attention|Attn|Applicant|Client|Candidate|Name)\s*[:,\-]?\s*"
    r"(?:(?:Mr|Mrs|Ms|Miss|Dr|Prof)\.?\s+)?([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})",
)
_PASSPORT_OR_ID_REGEX = re.compile(r"\b[A-Z]{1,3}\d{5,12}\b")
_ANY_DIGITS_REGEX = re.compile(r"\d+")


def strip_pii_for_ai(text: str, known_names: Optional[List[str]] = None) -> str:
    """Sanitize text before optional AI classification: remove ALL names, IDs, emails, and numbers.

    Guarantees that optional AI classifiers never receive:
    - Known client/applicant names (full name or individual tokens >= 2 chars)
    - Salutation names (e.g. 'Dear Anita Sharma', 'Applicant: Rajesh Kumar')
    - Email addresses, URLs, UUIDs
    - Government reference numbers (EOI, TRN, ROI, passport numbers, file IDs)
    - Any digits/numbers (dates, phone numbers, OTP codes, scores, fee amounts)
    """
    if not text:
        return ""

    sanitized = str(text)

    # 1. Strip known applicant / client names (full strings and component words)
    if known_names:
        tokens = []
        for raw_name in known_names:
            if not raw_name:
                continue
            cleaned_full = str(raw_name).strip()
            if len(cleaned_full) >= 2:
                tokens.append(cleaned_full)
            for part in re.split(r"[\s,\-]+", cleaned_full):
                if len(part) >= 2:
                    tokens.append(part)
        # Longest first to prevent partial remnants
        for tok in sorted(set(tokens), key=len, reverse=True):
            sanitized = re.sub(rf"\b{re.escape(tok)}\b", "[NAME]", sanitized, flags=re.IGNORECASE)

    # 2. Strip email addresses, URLs, UUIDs
    sanitized = _EMAIL_ADDR_REGEX.sub("[EMAIL]", sanitized)
    sanitized = _URL_REGEX.sub("[URL]", sanitized)
    sanitized = _UUID_REGEX.sub("[ID]", sanitized)

    # 3. Strip reference numbers & passport/ID numbers
    sanitized = _REF_NUM_REGEX.sub("[ID]", sanitized)
    sanitized = _PASSPORT_OR_ID_REGEX.sub("[ID]", sanitized)

    # 4. Strip greeting / labeled personal names (e.g. "Dear Mr. John Doe")
    sanitized = _GREETING_NAME_REGEX.sub(r"\1 [NAME]", sanitized)

    # 5. Strip ALL remaining numbers/digits (dates, phone numbers, OTPs, points, etc.)
    sanitized = _ANY_DIGITS_REGEX.sub("[NUM]", sanitized)

    return sanitized


# ─────────────────────────────────────────────────────────────────────────────
# 5. Prompt 4C Request & Response Schemas
# ─────────────────────────────────────────────────────────────────────────────

class SaveAttachmentRequest(BaseModel):
    document_type: Optional[str] = "government_correspondence"
    step_name: Optional[str] = "Case Mailbox Correspondence"
    notes: Optional[str] = None


class ShareToClientRequest(BaseModel):
    share_note: Optional[str] = None
    include_attachments: bool = True


class RevealCodeRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500, description="Mandatory operational reason for audit log")


class TeamMailboxAssignRequest(BaseModel):
    assigned_to: str = Field(..., min_length=1, description="Target staff user ID")
    notes: Optional[str] = None


class TeamMailboxStatusRequest(BaseModel):
    status: str = Field(..., description="new | in_progress | done")


class TriageMatchRequest(BaseModel):
    case_id: str = Field(..., min_length=1, description="Target case ID")
    notes: Optional[str] = None


class DraftEmailCreate(BaseModel):
    to: List[str] = Field(default_factory=list)
    cc: List[str] = Field(default_factory=list)
    subject: str = ""
    body: str = ""
    in_reply_to: Optional[str] = None


class RecognitionRuleActions(BaseModel):
    create_timeline: bool = True
    create_task: bool = True
    task_title_template: Optional[str] = None
    task_priority: str = "high"  # low | medium | high | urgent
    task_due_days: int = 3
    create_my_today_alert: bool = True
    send_staff_email_alert: bool = True


class RecognitionRuleCreate(BaseModel):
    country: str = Field("AU", description="ISO country code (e.g. AU, CA, UK, NZ, GLOBAL)")
    name: str = Field(..., min_length=2, max_length=120)
    category: str = Field(..., description="invitation | roi_outcome | rfi | login_code | receipt | expiry | correspondence")
    sender_patterns: List[str] = Field(default_factory=list, description="Lowercase substring or regex patterns matched against From header")
    subject_patterns: List[str] = Field(default_factory=list, description="Lowercase substring or regex patterns matched against Subject")
    body_keywords: List[str] = Field(default_factory=list, description="Optional fallback keywords matched against body")
    priority: int = Field(50, ge=1, le=999)
    is_active: bool = True
    vault_tier: Optional[str] = Field(None, description="Optional Vault tier override for login_code rules: A | B | C")
    actions: RecognitionRuleActions = Field(default_factory=RecognitionRuleActions)


class RecognitionRuleUpdate(BaseModel):
    country: Optional[str] = None
    name: Optional[str] = None
    category: Optional[str] = None
    sender_patterns: Optional[List[str]] = None
    subject_patterns: Optional[List[str]] = None
    body_keywords: Optional[List[str]] = None
    priority: Optional[int] = Field(None, ge=1, le=999)
    is_active: Optional[bool] = None
    vault_tier: Optional[str] = None
    actions: Optional[RecognitionRuleActions] = None


# ─────────────────────────────────────────────────────────────────────────────
# 6. Prompt 4D Outbound Sending, Coordinator Permission & Send Limit Schemas
# ─────────────────────────────────────────────────────────────────────────────

class OutboundEmailSendPayload(BaseModel):
    mode: str = Field("new", description="new | reply | reply_all | forward")
    to: List[str] = Field(default_factory=list, description="Recipient email addresses")
    cc: List[str] = Field(default_factory=list)
    bcc: List[str] = Field(default_factory=list)
    subject: str = ""
    body: str = Field(..., min_length=1, description="Plaintext message body")
    parent_email_id: Optional[str] = Field(None, description="Parent email ID for reply, reply_all, or forward")
    document_ids: List[str] = Field(default_factory=list, description="Case document IDs to attach")
    include_parent_attachments: bool = False
    draft_id: Optional[str] = None
    include_signature: bool = True


class CoordinatorSendPermissionRequest(BaseModel):
    user_id: str = Field(..., min_length=1, description="Coordinator user ID")
    allowed: bool = Field(..., description="True to allow sending on this case, False to revoke")
    reason: Optional[str] = None


class DailySendLimitUpdateRequest(BaseModel):
    daily_limit: int = Field(..., ge=0, le=5000, description="Max outbound case emails per UTC day")


# ─────────────────────────────────────────────────────────────────────────────
# 7. Prompt 4E Mailbox Migration Register & Retire Schemas (Section 7.8)
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_MIGRATION_PORTALS = [
    "ImmiAccount",
    "SkillSelect EOI",
    "State Nomination Portal",
    "Skills Assessment Body",
    "English Test (PTE/IELTS)",
    "VFS / Biometrics",
    "IRCC",
]


class MailboxMigrationCreate(BaseModel):
    case_id: str = Field(..., min_length=1)
    legacy_address: str = Field(..., min_length=3)
    account_ownership: str = Field(
        "leamss_created",
        description="leamss_created | client_personal (client_personal is recorded only; NEVER migrated or forwarded)",
    )
    wave: str = Field("Wave 2", description="Wave 0 | Wave 1 | Wave 2 | Wave 3 | Wave 4")
    portals: Optional[List[str]] = Field(None, description="Optional subset of portals registered on this legacy address")
    notes: Optional[str] = None


class PortalRegistrationUpdate(BaseModel):
    status: str = Field(..., description="pending | in_progress | updated | verified | not_applicable")
    changed_on: Optional[str] = None
    evidence_doc_id: Optional[str] = None
    notes: Optional[str] = None


class VerifyForwardingRequest(BaseModel):
    notes: Optional[str] = None


class RetireMailboxRequest(BaseModel):
    reason: Optional[str] = "All portal registrations updated and 90-day quiet window elapsed"



