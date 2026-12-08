"""Mailbox Migration Register, MBOX History Importer, Leftover-Mail Watch & Retire Service.

Implements Prompt 4E / Developer Brief Module M Section 7.8 (tasks M063–M066):
- Mailbox Migration Register (one row per legacy address + CSV import/export matching tracker).
- Strict protection for client's own personal email: can be recorded, NEVER migrated or forwarded.
- "Import old emails": Google Takeout MBOX upload per case with streaming temp file,
  Message-ID deduplication, in-memory recognition on past government emails, progress & error
  report, and guaranteed deletion of temporary file in `finally:`.
- Leftover-mail watch: lists senders still writing to old addresses so registrations can be updated.
- Retire workflow: strictly blocked while any registration is pending OR < 90 days since last mail
  via old address. On retire: rotates password in Vault (encrypted), keeps forwarding ON, creates
  recurring 12-month keepalive sign-in task (Google 2-year inactivity rule), and NEVER deletes account.
"""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import io
import logging
import mailbox
import os
import secrets
import string
import tempfile
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from core.database import db
from core.vault_service import VaultEncryptionService, VAULT_COLLECTION
from core.case_access_service import CaseAccessService, ADMIN_ROLES, CASE_HEAD_ROLES
from core.case_mailbox_models import (
    DEFAULT_MIGRATION_PORTALS,
    EmailCategory,
    EmailDirection,
    VaultTier,
)
from services.case_mailbox_service import (
    CaseMailboxService,
    MAILBOXES_COL,
    EMAILS_COL,
    MIGRATION_COL,
    CASES_COL,
    DOCS_COL,
)
from services.case_mailbox_recognition import (
    CaseMailboxRecognitionService,
    RULES_COL,
    TIMELINE_EVENTS_COL,
    TASKS_COL,
)

logger = logging.getLogger(__name__)

IMPORT_JOBS_COL = "mailbox_import_jobs"
RETIRE_QUIET_DAYS = 90
KEEPALIVE_INTERVAL_DAYS = 365

TRACKER_CSV_HEADERS = [
    "Case ID",
    "Client Name",
    "Legacy Address",
    "Account Ownership",
    "New Portal Address",
    "Wave",
    "Forwarding Status",
    "Test Received",
    "History Import Status",
    "Imported Emails Count",
    "Portals Pending",
    "Portals Updated",
    "Last Mail Via Old Address",
    "Retire Status",
    "Annual Keepalive Due",
]


def _iso(val: Any) -> Optional[str]:
    if val is None:
        return None
    if hasattr(val, "isoformat"):
        return val.isoformat()
    return str(val)


def _to_utc_dt(val: Any) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, str) and val.strip():
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _generate_strong_password(length: int = 24) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*-_=+"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _extract_body_from_email_message(msg: Any) -> str:
    """Safely extract plaintext body from a mailbox.mboxMessage without failing on odd encodings."""
    try:
        if msg.is_multipart():
            parts_text = []
            for part in msg.walk():
                ctype = part.get_content_type()
                cdisp = str(part.get("Content-Disposition", "")).lower()
                if "attachment" in cdisp:
                    continue
                if ctype == "text/plain":
                    payload = part.get_payload(decode=True)
                    if payload is not None:
                        charset = part.get_content_charset() or "utf-8"
                        parts_text.append(payload.decode(charset, errors="replace"))
                        break
            if parts_text:
                return "\n".join(parts_text)
            # Fallback to text/html if no text/plain
            for part in msg.walk():
                if part.get_content_type() == "text/html":
                    payload = part.get_payload(decode=True)
                    if payload is not None:
                        charset = part.get_content_charset() or "utf-8"
                        return payload.decode(charset, errors="replace")
            return ""
        else:
            payload = msg.get_payload(decode=True)
            if payload is not None:
                charset = msg.get_content_charset() or "utf-8"
                return payload.decode(charset, errors="replace")
            raw = msg.get_payload()
            return str(raw or "")
    except Exception:
        return ""


class CaseMailboxMigrationService:
    """Section 7.8 Mailbox Migration Register, MBOX Import, Leftover Watch & Safe Retire."""

    # ─────────────────────────────────────────────────────────────────────────
    # 1. Retire Eligibility Calculator
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    def compute_retire_eligibility(cls, mig_doc: Dict[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
        """Evaluate Section 7.8 Step 8 retire guards:
        1. Must be leamss_created (never client_personal).
        2. Every portal registration must be updated / verified / not_applicable.
        3. At least 90 days must have elapsed since last_mail_via_old_address.
        """
        now_dt = now or datetime.now(timezone.utc)
        ownership = mig_doc.get("account_ownership", "leamss_created")
        if ownership == "client_personal":
            return {
                "eligible": False,
                "reason": "personal_email_cannot_be_migrated",
                "pending_portals": [],
                "days_since_last_mail": None,
                "days_remaining_90d": None,
            }

        regs = mig_doc.get("registrations") or []
        pending_portals = [
            r.get("portal", "Unknown")
            for r in regs
            if (r.get("status") or "pending").lower() not in ("updated", "verified", "not_applicable")
        ]

        ref_dt = (
            _to_utc_dt(mig_doc.get("last_mail_via_old_address"))
            or _to_utc_dt(mig_doc.get("forwarding_verified_at"))
            or _to_utc_dt(mig_doc.get("created_at"))
            or now_dt
        )
        elapsed_days = max(0, int((now_dt - ref_dt).total_seconds() // 86400))
        days_remaining = max(0, RETIRE_QUIET_DAYS - elapsed_days)

        if pending_portals:
            return {
                "eligible": False,
                "reason": "registrations_still_pending",
                "pending_portals": pending_portals,
                "days_since_last_mail": elapsed_days,
                "days_remaining_90d": days_remaining,
            }

        if days_remaining > 0:
            return {
                "eligible": False,
                "reason": "retire_90_day_wait_not_met",
                "pending_portals": [],
                "days_since_last_mail": elapsed_days,
                "days_remaining_90d": days_remaining,
            }

        return {
            "eligible": True,
            "reason": "ready",
            "pending_portals": [],
            "days_since_last_mail": elapsed_days,
            "days_remaining_90d": 0,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 2. Register Legacy Account (LEAMSS-Created vs Client Personal)
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def register_legacy_address(
        cls,
        case_id: str,
        legacy_address: str,
        account_ownership: str,
        wave: str,
        current_user: Dict[str, Any],
        portals: Optional[List[str]] = None,
        notes: Optional[str] = None,
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Record a legacy email in the Mailbox Migration Register.

        Safety rule:
        - `client_personal` emails CAN be recorded for audit/inventory visibility,
          but are NEVER linked for forwarding, NEVER migrated, and NEVER retired.
        """
        permitted_ids = await CaseMailboxService.get_permitted_case_ids_for_team_mailbox(current_user)
        if permitted_ids is not None and case_id not in permitted_ids:
            raise HTTPException(status_code=403, detail="Case is outside your permitted area")

        case_doc = await db[CASES_COL].find_one({"id": case_id}, {"_id": 0})
        if not case_doc:
            raise HTTPException(status_code=404, detail="Case not found")

        clean_legacy = legacy_address.strip().lower()
        if "@" not in clean_legacy:
            raise HTTPException(status_code=400, detail="Invalid legacy email address")

        ownership = (account_ownership or "leamss_created").strip().lower()
        if ownership not in ("leamss_created", "client_personal"):
            raise HTTPException(status_code=400, detail="account_ownership must be 'leamss_created' or 'client_personal'")

        existing = await db[MIGRATION_COL].find_one({"legacy_address": clean_legacy}, {"_id": 0})
        if existing:
            raise HTTPException(status_code=400, detail=f"Legacy address '{clean_legacy}' is already in the Migration Register")

        now = datetime.now(timezone.utc)
        actor_id = str(current_user.get("id", "unknown"))
        actor_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()

        new_address: Optional[str] = None
        if ownership == "leamss_created":
            # Ensure case has a portal mailbox and link legacy_address for forwarding detection
            mb = await db[MAILBOXES_COL].find_one({"case_id": case_id, "applicant_id": "PA"}, {"_id": 0})
            if not mb:
                mb = await db[MAILBOXES_COL].find_one({"case_id": case_id}, {"_id": 0})
            if not mb:
                name = (case_doc.get("applicant_name") or case_doc.get("client_name") or "Applicant").strip()
                parts = name.split()
                first = parts[0] if parts else "Applicant"
                last = " ".join(parts[1:]) if len(parts) > 1 else ""
                mb = await CaseMailboxService.create_mailbox_for_case(
                    case_id=case_id,
                    applicant_id="PA",
                    first_name=first,
                    last_name=last,
                    actor_id=actor_id,
                    legacy_addresses=[clean_legacy],
                )
            else:
                await db[MAILBOXES_COL].update_one(
                    {"id": mb["id"]},
                    {"$addToSet": {"legacy_addresses": clean_legacy}, "$set": {"updated_at": now}},
                )
            new_address = mb["address"]

            portal_list = portals if portals else list(DEFAULT_MIGRATION_PORTALS)
            registrations = [
                {
                    "portal": p.strip(),
                    "status": "pending",
                    "changed_on": None,
                    "changed_by": None,
                    "evidence_doc_id": None,
                    "notes": "",
                }
                for p in portal_list
                if p and p.strip()
            ]
            forwarding_status = "pending"
            history_import_status = "pending"
            retire_status = "active_forwarding"
        else:
            # Client's own personal email: recorded ONLY — never linked, never migrated, never forwarded
            registrations = []
            forwarding_status = "not_applicable"
            history_import_status = "not_applicable"
            retire_status = "personal_excluded"

        rec_id = str(uuid.uuid4())
        doc = {
            "id": rec_id,
            "case_id": case_id,
            "case_number": case_doc.get("case_id") or case_doc.get("case_number") or case_id,
            "client_name": case_doc.get("client_name") or case_doc.get("applicant_name") or "Unknown",
            "legacy_address": clean_legacy,
            "account_ownership": ownership,
            "new_address": new_address,
            "wave": wave or "Wave 2",
            "forwarding_status": forwarding_status,
            "forwarding_verified_at": None,
            "test_received": False,
            "test_received_at": None,
            "history_import_status": history_import_status,
            "imported_emails_count": 0,
            "import_duplicate_count": 0,
            "import_error_count": 0,
            "import_errors": [],
            "history_imported_at": None,
            "registrations": registrations,
            "last_mail_via_old_address": None,
            "leftover_senders": [],
            "retire_status": retire_status,
            "forwarding_kept_on": ownership == "leamss_created",
            "account_deleted": False,
            "retired_at": None,
            "retired_by": None,
            "vault_password_rotated_at": None,
            "annual_keepalive_task_id": None,
            "annual_keepalive_task_due": None,
            "notes": notes or "",
            "created_by": actor_id,
            "created_at": now,
            "updated_at": now,
        }
        await db[MIGRATION_COL].insert_one(doc)

        await CaseMailboxService._log_audit(
            case_id=case_id,
            action="migration.registered",
            user_id=actor_id,
            user_role=actor_role,
            ip=client_ip,
            details={
                "migration_id": rec_id,
                "legacy_address": clean_legacy,
                "account_ownership": ownership,
                "new_address": new_address,
                "wave": doc["wave"],
            },
        )

        return cls._format_migration_doc(doc)

    @classmethod
    def _format_migration_doc(cls, doc: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(doc)
        out.pop("_id", None)
        for k in (
            "created_at",
            "updated_at",
            "forwarding_verified_at",
            "test_received_at",
            "history_imported_at",
            "last_mail_via_old_address",
            "retired_at",
            "vault_password_rotated_at",
            "annual_keepalive_task_due",
        ):
            out[k] = _iso(out.get(k))
        elig = cls.compute_retire_eligibility(doc)
        out["retire_eligibility"] = elig
        if out.get("retire_status") == "active_forwarding" and elig["eligible"]:
            out["retire_status"] = "retire_ready_90d"
        return out

    @classmethod
    async def list_migration_register(
        cls,
        current_user: Dict[str, Any],
        wave: Optional[str] = None,
        ownership: Optional[str] = None,
        retire_status: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List Mailbox Migration Register rows (Admin: all cases; Case Head: permitted area)."""
        permitted_ids = await CaseMailboxService.get_permitted_case_ids_for_team_mailbox(current_user)
        query: Dict[str, Any] = {}
        if permitted_ids is not None:
            query["case_id"] = {"$in": permitted_ids}
        if wave and wave != "all":
            query["wave"] = wave
        if ownership and ownership != "all":
            query["account_ownership"] = ownership
        if retire_status and retire_status != "all":
            query["retire_status"] = retire_status
        if search and search.strip():
            import re
            esc = re.escape(search.strip())
            query["$or"] = [
                {"legacy_address": {"$regex": esc, "$options": "i"}},
                {"new_address": {"$regex": esc, "$options": "i"}},
                {"client_name": {"$regex": esc, "$options": "i"}},
                {"case_number": {"$regex": esc, "$options": "i"}},
            ]

        docs = await db[MIGRATION_COL].find(query, {"_id": 0}).sort("created_at", -1).to_list(length=1000)
        items = [cls._format_migration_doc(d) for d in docs]

        summary = {
            "total": len(items),
            "leamss_created": sum(1 for x in items if x["account_ownership"] == "leamss_created"),
            "client_personal_excluded": sum(1 for x in items if x["account_ownership"] == "client_personal"),
            "forwarding_verified": sum(1 for x in items if x["forwarding_status"] == "verified"),
            "history_imported": sum(1 for x in items if x["history_import_status"] in ("completed", "completed_with_errors")),
            "retire_ready": sum(1 for x in items if x["retire_status"] == "retire_ready_90d"),
            "retired": sum(1 for x in items if x["retire_status"] == "retired"),
        }
        return {"records": items, "summary": summary}

    # ─────────────────────────────────────────────────────────────────────────
    # 3. Tracker CSV Export & Import
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def export_register_csv(cls, current_user: Dict[str, Any]) -> str:
        """Export Mailbox Migration Register matching the official Tracker Sheet columns."""
        listing = await cls.list_migration_register(current_user)
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(TRACKER_CSV_HEADERS)
        for rec in listing["records"]:
            regs = rec.get("registrations") or []
            pending = [r["portal"] for r in regs if r.get("status") in ("pending", "in_progress")]
            updated = [r["portal"] for r in regs if r.get("status") in ("updated", "verified")]
            writer.writerow([
                rec.get("case_number") or rec.get("case_id") or "",
                rec.get("client_name") or "",
                rec.get("legacy_address") or "",
                rec.get("account_ownership") or "leamss_created",
                rec.get("new_address") or "",
                rec.get("wave") or "",
                rec.get("forwarding_status") or "",
                "Yes" if rec.get("test_received") else "No",
                rec.get("history_import_status") or "",
                rec.get("imported_emails_count") or 0,
                "; ".join(pending),
                "; ".join(updated),
                rec.get("last_mail_via_old_address") or "",
                rec.get("retire_status") or "",
                rec.get("annual_keepalive_task_due") or "",
            ])
        return buf.getvalue()

    @classmethod
    async def import_register_csv(
        cls,
        csv_bytes: bytes,
        current_user: Dict[str, Any],
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Import rows from a Mailbox Migration Register tracker CSV file."""
        text = csv_bytes.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))

        created = 0
        skipped = 0
        errors: List[Dict[str, Any]] = []

        for idx, row in enumerate(reader, start=2):
            raw_case = (row.get("Case ID") or row.get("case_id") or "").strip()
            legacy_addr = (row.get("Legacy Address") or row.get("legacy_address") or "").strip().lower()
            ownership_raw = (row.get("Account Ownership") or row.get("account_ownership") or "leamss_created").strip().lower()
            wave = (row.get("Wave") or row.get("wave") or "Wave 2").strip() or "Wave 2"

            if not raw_case or not legacy_addr:
                errors.append({"row": idx, "error": "Missing Case ID or Legacy Address"})
                continue

            ownership = "client_personal" if "personal" in ownership_raw else "leamss_created"

            # Lookup case by id or case_id
            case_doc = await db[CASES_COL].find_one(
                {"$or": [{"id": raw_case}, {"case_id": raw_case}]},
                {"_id": 0, "id": 1},
            )
            if not case_doc:
                errors.append({"row": idx, "legacy_address": legacy_addr, "error": f"Case '{raw_case}' not found"})
                continue

            existing = await db[MIGRATION_COL].find_one({"legacy_address": legacy_addr}, {"_id": 0, "id": 1})
            if existing:
                skipped += 1
                continue

            try:
                await cls.register_legacy_address(
                    case_id=case_doc["id"],
                    legacy_address=legacy_addr,
                    account_ownership=ownership,
                    wave=wave,
                    current_user=current_user,
                    client_ip=client_ip,
                )
                created += 1
            except HTTPException as exc:
                errors.append({"row": idx, "legacy_address": legacy_addr, "error": str(exc.detail)})

        return {
            "success": True,
            "created_count": created,
            "skipped_count": skipped,
            "error_count": len(errors),
            "errors": errors[:50],
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 4. Update Portal Registration & Verify Forwarding
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def _require_migratable_record(cls, migration_id: str, current_user: Dict[str, Any]) -> Dict[str, Any]:
        permitted_ids = await CaseMailboxService.get_permitted_case_ids_for_team_mailbox(current_user)
        rec = await db[MIGRATION_COL].find_one({"id": migration_id}, {"_id": 0})
        if not rec:
            raise HTTPException(status_code=404, detail="Migration register record not found")
        if permitted_ids is not None and rec["case_id"] not in permitted_ids:
            raise HTTPException(status_code=403, detail="Migration record belongs to a case outside your permitted area")
        if rec.get("account_ownership") == "client_personal":
            raise HTTPException(
                status_code=400,
                detail={
                    "error": "personal_email_cannot_be_migrated",
                    "message": "A client's own personal email can be recorded for reference only and can never be migrated, forwarded, or retired.",
                },
            )
        return rec

    @classmethod
    async def update_portal_registration(
        cls,
        migration_id: str,
        portal_name: str,
        status: str,
        current_user: Dict[str, Any],
        changed_on: Optional[str] = None,
        evidence_doc_id: Optional[str] = None,
        notes: Optional[str] = None,
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Update registration migration status & proof upload for a specific portal."""
        rec = await cls._require_migratable_record(migration_id, current_user)

        valid_statuses = {"pending", "in_progress", "updated", "verified", "not_applicable"}
        st = (status or "").strip().lower()
        if st not in valid_statuses:
            raise HTTPException(status_code=400, detail=f"Invalid portal status '{st}'. Allowed: {sorted(valid_statuses)}")

        if evidence_doc_id:
            doc = await db[DOCS_COL].find_one({"id": evidence_doc_id, "case_id": rec["case_id"]}, {"_id": 0, "id": 1})
            if not doc:
                raise HTTPException(status_code=404, detail="Evidence proof document not found on this case")

        now = datetime.now(timezone.utc)
        actor_id = str(current_user.get("id", "unknown"))
        actor_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()

        regs = list(rec.get("registrations") or [])
        matched = False
        for r in regs:
            if (r.get("portal") or "").strip().lower() == portal_name.strip().lower():
                r["status"] = st
                r["changed_on"] = changed_on or (now.isoformat() if st in ("updated", "verified") else r.get("changed_on"))
                r["changed_by"] = actor_id
                if evidence_doc_id is not None:
                    r["evidence_doc_id"] = evidence_doc_id
                if notes is not None:
                    r["notes"] = notes
                matched = True
                break

        if not matched:
            regs.append({
                "portal": portal_name.strip(),
                "status": st,
                "changed_on": changed_on or (now.isoformat() if st in ("updated", "verified") else None),
                "changed_by": actor_id,
                "evidence_doc_id": evidence_doc_id,
                "notes": notes or "",
            })

        await db[MIGRATION_COL].update_one(
            {"id": migration_id},
            {"$set": {"registrations": regs, "updated_at": now}},
        )

        await CaseMailboxService._log_audit(
            case_id=rec["case_id"],
            action="migration.registration_updated",
            user_id=actor_id,
            user_role=actor_role,
            ip=client_ip,
            details={
                "migration_id": migration_id,
                "portal": portal_name,
                "status": st,
                "evidence_doc_id": evidence_doc_id,
            },
        )

        updated = await db[MIGRATION_COL].find_one({"id": migration_id}, {"_id": 0})
        return {"success": True, "record": cls._format_migration_doc(updated)}

    @classmethod
    async def verify_forwarding(
        cls,
        migration_id: str,
        current_user: Dict[str, Any],
        notes: Optional[str] = None,
        client_ip: str = "unknown",
    ) -> Dict[str, Any]:
        """Confirm forwarding test email received on the new case mailbox."""
        rec = await cls._require_migratable_record(migration_id, current_user)
        now = datetime.now(timezone.utc)
        actor_id = str(current_user.get("id", "unknown"))
        actor_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()

        await db[MIGRATION_COL].update_one(
            {"id": migration_id},
            {
                "$set": {
                    "forwarding_status": "verified",
                    "forwarding_verified_at": now,
                    "test_received": True,
                    "test_received_at": now,
                    "updated_at": now,
                }
            },
        )

        await CaseMailboxService._log_audit(
            case_id=rec["case_id"],
            action="migration.forwarding_verified",
            user_id=actor_id,
            user_role=actor_role,
            ip=client_ip,
            details={"migration_id": migration_id, "legacy_address": rec["legacy_address"], "notes": notes or ""},
        )
        updated = await db[MIGRATION_COL].find_one({"id": migration_id}, {"_id": 0})
        return {"success": True, "record": cls._format_migration_doc(updated)}

    # ─────────────────────────────────────────────────────────────────────────
    # 5. "Import Old Emails": Google Takeout MBOX Upload (Deduplicated, Temp-Cleaned)
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def import_mbox_archive(
        cls,
        case_id: str,
        mbox_bytes: bytes,
        filename: str,
        current_user: Dict[str, Any],
        client_ip: str = "unknown",
        migration_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Import a Google Takeout MBOX file into a case:

        - Writes to a temporary file, parses via `mailbox.mbox`, and ALWAYS deletes the
          temporary file in `finally:`.
        - Deduplicates by `Message-ID` against existing case emails AND within the MBOX.
        - Runs Admin-configurable per-country recognition on past government emails and
          adds timeline entries for recognized government milestones.
        - Encrypts every imported email body at rest with VaultEncryptionService.
        - Returns full progress summary & error report.
        """
        case_doc = await CaseAccessService.verify_case_access(case_id, current_user, "case.mail.view")

        mig_doc = None
        if migration_id:
            mig_doc = await db[MIGRATION_COL].find_one({"id": migration_id}, {"_id": 0})
            if not mig_doc:
                raise HTTPException(status_code=404, detail="Migration record not found")
            if mig_doc.get("account_ownership") == "client_personal":
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error": "personal_email_cannot_be_migrated",
                        "message": "Cannot import history for a client's own personal email.",
                    },
                )
            if mig_doc.get("case_id") != case_id:
                raise HTTPException(status_code=400, detail="Migration record does not belong to this case")
        else:
            mig_doc = await db[MIGRATION_COL].find_one(
                {"case_id": case_id, "account_ownership": "leamss_created"},
                {"_id": 0},
            )

        mb = await db[MAILBOXES_COL].find_one({"case_id": case_id, "applicant_id": "PA"}, {"_id": 0})
        if not mb:
            mb = await db[MAILBOXES_COL].find_one({"case_id": case_id}, {"_id": 0})
        mailbox_id = mb["id"] if mb else None
        legacy_addr = mig_doc.get("legacy_address") if mig_doc else None

        now = datetime.now(timezone.utc)
        job_id = str(uuid.uuid4())
        actor_id = str(current_user.get("id", "unknown"))
        actor_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()

        if mig_doc:
            await db[MIGRATION_COL].update_one(
                {"id": mig_doc["id"]},
                {"$set": {"history_import_status": "in_progress", "updated_at": now}},
            )

        # Preload existing Message-IDs for O(1) deduplication
        existing_cursor = db[EMAILS_COL].find({"case_id": case_id}, {"_id": 0, "message_id": 1})
        existing_docs = await existing_cursor.to_list(length=50000)
        seen_message_ids = {
            str(d["message_id"]).strip().lower()
            for d in existing_docs
            if d.get("message_id")
        }

        # Preload recognition rules ONCE for high-speed in-memory classification
        await CaseMailboxRecognitionService.ensure_default_rules()
        case_country = (case_doc.get("country") or case_doc.get("destination_country") or "AU").upper()
        country_rules = await db[RULES_COL].find(
            {"is_active": True, "country": case_country}, {"_id": 0}
        ).sort("priority", 1).to_list(length=200)
        global_rules = await db[RULES_COL].find(
            {"is_active": True, "country": "GLOBAL"}, {"_id": 0}
        ).sort("priority", 1).to_list(length=200)
        ordered_rules = country_rules + global_rules

        total_messages = 0
        imported_count = 0
        duplicate_count = 0
        recognized_gov_count = 0
        error_count = 0
        errors: List[Dict[str, Any]] = []

        email_batch: List[Dict[str, Any]] = []
        timeline_batch: List[Dict[str, Any]] = []
        gov_categories = {
            EmailCategory.INVITATION.value,
            EmailCategory.ROI_OUTCOME.value,
            EmailCategory.RFI.value,
            EmailCategory.RECEIPT.value,
            EmailCategory.EXPIRY.value,
        }

        temp_path: Optional[str] = None
        temp_file_deleted = False

        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".mbox") as tf:
                tf.write(mbox_bytes)
                temp_path = tf.name

            mbox_reader = mailbox.mbox(temp_path)
            try:
                for idx, msg in enumerate(mbox_reader, start=1):
                    total_messages += 1
                    try:
                        raw_msg_id = str(msg.get("Message-ID") or "").strip()
                        from_hdr = str(msg.get("From") or "").strip()
                        to_raw = str(msg.get("To") or "").strip()
                        to_list = [t.strip() for t in to_raw.split(",") if t.strip()]
                        cc_raw = str(msg.get("Cc") or "").strip()
                        cc_list = [c.strip() for c in cc_raw.split(",") if c.strip()]
                        subject = str(msg.get("Subject") or "(No Subject)").strip()
                        date_hdr = msg.get("Date")

                        # Validate basic structure — detect corrupted entries
                        if not from_hdr and not subject and not raw_msg_id:
                            raise ValueError("Malformed or empty MBOX message entry")

                        # Parse Date safely
                        received_dt = now
                        if date_hdr:
                            try:
                                parsed_dt = parsedate_to_datetime(str(date_hdr))
                                received_dt = parsed_dt if parsed_dt.tzinfo else parsed_dt.replace(tzinfo=timezone.utc)
                            except Exception:
                                received_dt = now

                        body_text = _extract_body_from_email_message(msg)

                        # Deterministic fallback Message-ID if header is absent (ensures idempotent re-imports)
                        if raw_msg_id:
                            canonical_msg_id = raw_msg_id
                        else:
                            fp = hashlib.sha256(f"{from_hdr}|{subject}|{date_hdr}|{body_text[:200]}".encode("utf-8")).hexdigest()[:24]
                            canonical_msg_id = f"<mbox-{fp}@import.local>"

                        msg_id_key = canonical_msg_id.lower()
                        if msg_id_key in seen_message_ids:
                            duplicate_count += 1
                            continue
                        seen_message_ids.add(msg_id_key)

                        # Run in-memory recognition on past government emails
                        category, extracted_fields, code_data = CaseMailboxRecognitionService.classify_email_in_memory(
                            sender=from_hdr,
                            subject=subject,
                            body_text=body_text,
                            ordered_rules=ordered_rules,
                        )
                        if category in gov_categories:
                            recognized_gov_count += 1

                        encrypted_body = VaultEncryptionService.encrypt(body_text or "")
                        email_id = str(uuid.uuid4())
                        in_reply_to = str(msg.get("In-Reply-To") or "").strip() or None
                        references = str(msg.get("References") or "").strip() or None

                        email_batch.append({
                            "id": email_id,
                            "mailbox_id": mailbox_id,
                            "case_id": case_id,
                            "direction": EmailDirection.INBOUND.value,
                            "from": from_hdr,
                            "to": to_list,
                            "cc": cc_list,
                            "subject": subject,
                            "received_at": received_dt,
                            "raw_object_key": None,
                            "body_encrypted": encrypted_body,
                            "category": category,
                            "extracted_fields": extracted_fields,
                            "matched_by": "mbox_history_import",
                            "confidence": 1.0,
                            "thread_id": email_id,
                            "message_id": canonical_msg_id,
                            "in_reply_to": in_reply_to,
                            "references": references,
                            "forwarded_from_legacy_address": legacy_addr,
                            "via_legacy_address": False,
                            "imported_from_mbox": True,
                            "import_job_id": job_id,
                            "assigned_to": None,
                            "status": "done",
                            "is_read": True,
                            "shared_to_client": False,
                            "has_code": code_data is not None,
                            "created_at": now,
                        })

                        if category in gov_categories:
                            cat_label = category.replace("_", " ").title()
                            timeline_batch.append({
                                "id": str(uuid.uuid4()),
                                "case_id": case_id,
                                "email_id": email_id,
                                "type": "case_email_recognized",
                                "category": category,
                                "title": f"Historical Email ({cat_label})",
                                "description": f"Imported from legacy MBOX archive and recognized as '{cat_label}'",
                                "timestamp": received_dt,
                                "created_at": now,
                            })

                        imported_count += 1

                        # Flush in batches of 500 for smooth memory & MongoDB speed
                        if len(email_batch) >= 500:
                            await db[EMAILS_COL].insert_many(email_batch)
                            email_batch.clear()
                        if len(timeline_batch) >= 500:
                            await db[TIMELINE_EVENTS_COL].insert_many(timeline_batch)
                            timeline_batch.clear()

                    except Exception as item_exc:
                        error_count += 1
                        if len(errors) < 100:
                            errors.append({"index": idx, "error": str(item_exc)[:200]})
            finally:
                mbox_reader.close()

            # Flush remaining batches
            if email_batch:
                await db[EMAILS_COL].insert_many(email_batch)
            if timeline_batch:
                await db[TIMELINE_EVENTS_COL].insert_many(timeline_batch)

        finally:
            # GUARANTEED cleanup of temporary MBOX file after import
            if temp_path and os.path.exists(temp_path):
                try:
                    os.unlink(temp_path)
                    temp_file_deleted = True
                except OSError as del_err:
                    logger.error("Failed to delete temporary MBOX file %s: %s", temp_path, del_err)
            elif temp_path:
                temp_file_deleted = True

        finished_at = datetime.now(timezone.utc)
        import_status = "completed" if error_count == 0 else ("completed_with_errors" if imported_count > 0 else "failed")

        job_doc = {
            "id": job_id,
            "case_id": case_id,
            "migration_id": mig_doc["id"] if mig_doc else None,
            "filename": filename or "takeout.mbox",
            "status": import_status,
            "progress_percent": 100,
            "total_messages": total_messages,
            "imported_count": imported_count,
            "duplicate_count": duplicate_count,
            "recognized_gov_count": recognized_gov_count,
            "error_count": error_count,
            "errors": errors,
            "temp_file_deleted": temp_file_deleted,
            "imported_by": actor_id,
            "started_at": now,
            "completed_at": finished_at,
        }
        await db[IMPORT_JOBS_COL].insert_one(job_doc)

        if mig_doc:
            await db[MIGRATION_COL].update_one(
                {"id": mig_doc["id"]},
                {
                    "$set": {
                        "history_import_status": import_status,
                        "history_imported_at": finished_at,
                        "import_error_count": error_count,
                        "import_errors": errors[:25],
                        "updated_at": finished_at,
                    },
                    "$inc": {
                        "imported_emails_count": imported_count,
                        "import_duplicate_count": duplicate_count,
                    },
                },
            )

        await CaseMailboxService._log_audit(
            case_id=case_id,
            action="mailbox.mbox_imported",
            user_id=actor_id,
            user_role=actor_role,
            ip=client_ip,
            details={
                "job_id": job_id,
                "filename": filename or "takeout.mbox",
                "total_messages": total_messages,
                "imported_count": imported_count,
                "duplicate_count": duplicate_count,
                "recognized_gov_count": recognized_gov_count,
                "error_count": error_count,
                "temp_file_deleted": temp_file_deleted,
            },
        )

        resp = dict(job_doc)
        resp.pop("_id", None)
        resp["started_at"] = now.isoformat()
        resp["completed_at"] = finished_at.isoformat()
        return {"success": True, "job": resp}

    # ─────────────────────────────────────────────────────────────────────────
    # 6. Leftover-Mail Watch
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def get_leftover_mail_watch(
        cls,
        current_user: Dict[str, Any],
        migration_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List senders still writing to legacy email addresses so the team can update portal registrations."""
        permitted_ids = await CaseMailboxService.get_permitted_case_ids_for_team_mailbox(current_user)
        mig_query: Dict[str, Any] = {"account_ownership": "leamss_created"}
        if permitted_ids is not None:
            mig_query["case_id"] = {"$in": permitted_ids}
        if migration_id:
            mig_query["id"] = migration_id

        migs = await db[MIGRATION_COL].find(mig_query, {"_id": 0}).to_list(length=1000)
        mig_by_legacy = {m["legacy_address"]: m for m in migs}

        # Aggregate directly from live forwarded emails in case_emails (tagged with forwarded_from_legacy_address)
        email_query: Dict[str, Any] = {
            "via_legacy_address": True,
            "forwarded_from_legacy_address": {"$in": list(mig_by_legacy.keys())} if mig_by_legacy else {"$ne": None},
        }
        if permitted_ids is not None:
            email_query["case_id"] = {"$in": permitted_ids}

        forwarded_emails = await db[EMAILS_COL].find(
            email_query,
            {"_id": 0, "from": 1, "forwarded_from_legacy_address": 1, "case_id": 1, "category": 1, "received_at": 1},
        ).sort("received_at", -1).to_list(length=5000)

        grouped: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for em in forwarded_emails:
            leg = (em.get("forwarded_from_legacy_address") or "").lower()
            sender = (em.get("from") or "unknown").strip()
            key = (leg, sender.lower())
            m = mig_by_legacy.get(leg) or {}
            ts_iso = _iso(em.get("received_at"))
            if key not in grouped:
                pending_portals = [
                    r["portal"]
                    for r in (m.get("registrations") or [])
                    if r.get("status") in ("pending", "in_progress")
                ]
                grouped[key] = {
                    "migration_id": m.get("id"),
                    "case_id": em.get("case_id") or m.get("case_id"),
                    "case_number": m.get("case_number") or em.get("case_id"),
                    "client_name": m.get("client_name") or "Unknown",
                    "legacy_address": leg,
                    "new_address": m.get("new_address"),
                    "sender": sender,
                    "email_count": 1,
                    "last_received_at": ts_iso,
                    "categories": [em.get("category")] if em.get("category") else [],
                    "pending_portals": pending_portals,
                }
            else:
                grouped[key]["email_count"] += 1
                cat = em.get("category")
                if cat and cat not in grouped[key]["categories"]:
                    grouped[key]["categories"].append(cat)

        items = sorted(grouped.values(), key=lambda x: x.get("last_received_at") or "", reverse=True)
        return {"leftover_senders": items, "count": len(items)}

    # ─────────────────────────────────────────────────────────────────────────
    # 7. Safe Retire Workflow (Guards + Vault Rotation + 12-Month Keepalive Task)
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def retire_legacy_account(
        cls,
        migration_id: str,
        current_user: Dict[str, Any],
        client_ip: str = "unknown",
        reason: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Safely retire a migrated LEAMSS-created legacy email account (Section 7.8 Step 8).

        Enforces ALL safety guards:
        1. Client's own personal email can NEVER be retired/migrated (400).
        2. Every portal registration MUST be changed (`updated` / `verified` / `not_applicable`) (400).
        3. At least 90 days MUST have passed with no mail via the old address (400).

        Retire actions:
        - Rotates password in the Credential Vault (encrypted, never logged/returned in cleartext).
        - Keeps forwarding ON (`forwarding_kept_on: True`, `account_deleted: False`).
        - Creates a recurring 12-month sign-in keepalive task in `employee_tasks`.
        - Never deletes the old Gmail account.
        """
        rec = await cls._require_migratable_record(migration_id, current_user)

        if rec.get("retire_status") == "retired":
            return {"success": True, "already_retired": True, "record": cls._format_migration_doc(rec)}

        now = datetime.now(timezone.utc)
        elig = cls.compute_retire_eligibility(rec, now=now)
        if not elig["eligible"]:
            if elig["reason"] == "registrations_still_pending":
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error": "registrations_still_pending",
                        "message": f"Cannot retire legacy account while portal registrations are still pending: {', '.join(elig['pending_portals'])}",
                        "pending_portals": elig["pending_portals"],
                    },
                )
            if elig["reason"] == "retire_90_day_wait_not_met":
                raise HTTPException(
                    status_code=400,
                    detail={
                        "error": "retire_90_day_wait_not_met",
                        "message": f"Cannot retire legacy account yet: only {elig['days_since_last_mail']} days since last mail via old address ({elig['days_remaining_90d']} days remaining until 90-day requirement).",
                        "days_since_last_mail": elig["days_since_last_mail"],
                        "days_remaining_90d": elig["days_remaining_90d"],
                    },
                )
            raise HTTPException(status_code=400, detail=elig["reason"])

        actor_id = str(current_user.get("id", "unknown"))
        actor_role = (current_user.get("rbac_role") or current_user.get("role") or "unknown").lower()
        case_id = rec["case_id"]
        legacy_addr = rec["legacy_address"]

        # 1. Rotate password in the Credential Vault (encrypted — NEVER returned or logged!)
        new_strong_password = _generate_strong_password(24)
        encrypted_new_pw = VaultEncryptionService.encrypt(new_strong_password)
        existing_cred = await db[VAULT_COLLECTION].find_one(
            {"case_id": case_id, "username_or_id": legacy_addr},
            {"_id": 0},
        )
        if existing_cred:
            vault_cred_id = existing_cred["id"]
            await db[VAULT_COLLECTION].update_one(
                {"id": vault_cred_id},
                {
                    "$set": {
                        "secret_reference": encrypted_new_pw,
                        "password_rotated_at": now,
                        "rotated_by": actor_id,
                        "notes": f"Retired legacy Gmail — password rotated on {now.date().isoformat()}; forwarding kept ON.",
                        "updated_at": now,
                    }
                },
            )
        else:
            vault_cred_id = str(uuid.uuid4())
            await db[VAULT_COLLECTION].insert_one({
                "id": vault_cred_id,
                "case_id": case_id,
                "portal_name": f"Legacy Gmail ({legacy_addr})",
                "portal_url": "https://mail.google.com",
                "username_or_id": legacy_addr,
                "secret_reference": encrypted_new_pw,
                "vault_tier": VaultTier.TIER_B.value,
                "status": "active",
                "password_rotated_at": now,
                "rotated_by": actor_id,
                "notes": "Retired legacy Gmail — password rotated; forwarding kept ON; annual keepalive sign-in active.",
                "created_by": actor_id,
                "created_at": now,
                "updated_at": now,
            })

        # 2. Create recurring 12-month sign-in keepalive task (prevents Google 2-year inactivity deletion)
        case_doc = await db[CASES_COL].find_one({"id": case_id}, {"_id": 0, "coordinator_id": 1, "case_manager_id": 1, "case_id": 1})
        keepalive_assignee = (
            (case_doc or {}).get("coordinator_id")
            or (case_doc or {}).get("case_manager_id")
            or actor_id
        )
        keepalive_due = now + timedelta(days=KEEPALIVE_INTERVAL_DAYS)
        keepalive_task_id = str(uuid.uuid4())
        await db[TASKS_COL].insert_one({
            "id": keepalive_task_id,
            "title": f"Annual Keepalive Sign-In: {legacy_addr}",
            "description": (
                f"Sign in once every 12 months to retired legacy Gmail ({legacy_addr}) using the Vault credential "
                f"so Google does not treat the account as inactive (2-year deletion policy). Keep forwarding ON; NEVER delete the account."
            ),
            "case_id": case_id,
            "case_number": rec.get("case_number") or case_id,
            "migration_id": migration_id,
            "assignee_id": keepalive_assignee,
            "assigned_by": actor_id,
            "priority": "medium",
            "status": "todo",
            "source": "mailbox_migration_keepalive",
            "recurrence": "annual_12_months",
            "recurrence_interval_months": 12,
            "due_date": keepalive_due.isoformat(),
            "archived": False,
            "created_at": now,
            "updated_at": now,
        })

        # 3. Update migration record: retired, forwarding KEPT ON, account NEVER deleted
        await db[MIGRATION_COL].update_one(
            {"id": migration_id},
            {
                "$set": {
                    "retire_status": "retired",
                    "forwarding_kept_on": True,
                    "account_deleted": False,
                    "retired_at": now,
                    "retired_by": actor_id,
                    "retire_reason": reason or "",
                    "vault_credential_id": vault_cred_id,
                    "vault_password_rotated_at": now,
                    "annual_keepalive_task_id": keepalive_task_id,
                    "annual_keepalive_task_due": keepalive_due,
                    "updated_at": now,
                }
            },
        )

        # 4. Immutable Audit Log (NEVER logs password!)
        await CaseMailboxService._log_audit(
            case_id=case_id,
            action="mailbox.retired",
            user_id=actor_id,
            user_role=actor_role,
            ip=client_ip,
            details={
                "migration_id": migration_id,
                "legacy_address": legacy_addr,
                "vault_credential_id": vault_cred_id,
                "vault_password_rotated": True,
                "forwarding_kept_on": True,
                "account_deleted": False,
                "annual_keepalive_task_id": keepalive_task_id,
                "annual_keepalive_task_due": keepalive_due.isoformat(),
                "reason": reason or "",
            },
        )

        updated = await db[MIGRATION_COL].find_one({"id": migration_id}, {"_id": 0})
        return {
            "success": True,
            "already_retired": False,
            "vault_credential_id": vault_cred_id,
            "vault_password_rotated": True,
            "forwarding_kept_on": True,
            "account_deleted": False,
            "annual_keepalive_task_id": keepalive_task_id,
            "annual_keepalive_task_due": keepalive_due.isoformat(),
            "record": cls._format_migration_doc(updated),
        }
