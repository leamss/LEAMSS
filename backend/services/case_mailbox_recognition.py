"""Case Mailbox Recognition Rules, Zero-PII AI Classifier & Downstream Automation.

Implements Prompt 4C / Developer Brief Module M Section 7.4:
- Admin-configurable recognition rules per country (sender + subject patterns) stored in
  `email_recognition_rules` (zero country/visa logic hard-coded in core engine).
- Labels: invitation, roi_outcome, rfi, login_code, receipt, expiry (and correspondence fallback).
- Downstream actions: creates timeline entries (`case_timeline_events`), tasks (`employee_tasks`),
  and My Today alerts (`notifications`).
- Optional AI classification: receives ONLY text stripped of names, IDs, emails, and numbers.
- Optional staff alert to their normal email:
  "New email in case <case_no> – open the portal" — NEVER includes content, subject, or codes.
"""
from __future__ import annotations

import inspect
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.database import db
from core.case_mailbox_models import (
    EmailCategory,
    VaultTier,
    strip_pii_for_ai,
)
from services.email_service import send_email as send_staff_notification_email

logger = logging.getLogger(__name__)

RULES_COL = "email_recognition_rules"
TIMELINE_EVENTS_COL = "case_timeline_events"
TASKS_COL = "employee_tasks"
NOTIFICATIONS_COL = "notifications"
USERS_COL = "users"
TIER_OVERRIDES_COL = "case_vault_tier_overrides"

# Valid categories for recognition rules
VALID_CATEGORIES = {c.value for c in EmailCategory}

# Default portal -> Vault Tier mapping (Section 6)
# Tier A = Lodgement-critical (Coordinator requires approval)
# Tier B = Working portals (Direct with reason + audit)
# Tier C = Metadata / informational
TIER_A_PORTAL_HINTS = (
    "immiaccount",
    "homeaffairs",
    "skillselect",
    "state nomination",
    "liveinmelbourne",
    "migration.sa",
    "migration.qld",
    "migration.wa",
    "nsw.gov",
    "vfs",
    "ircc",
    "gckey",
    "express entry",
    "password reset",
    "reset your password",
    "change your email",
)
TIER_B_PORTAL_HINTS = (
    "acs",
    "vetassess",
    "engineers australia",
    "tra",
    "pte",
    "ielts",
    "pearson",
    "gmail",
    "google",
    "forwarding confirmation",
)

# Default Admin-configurable seed rules (persisted in MongoDB so Admin can edit/disable/add per country)
DEFAULT_RECOGNITION_RULES: List[Dict[str, Any]] = [
    # ─── Australia (AU) ───
    {
        "country": "AU",
        "name": "AU – Login Code / MFA Verification",
        "category": EmailCategory.LOGIN_CODE.value,
        "sender_patterns": ["homeaffairs.gov.au", "immi.gov.au", "acs.org.au", "vetassess.com.au", "google.com", "gmail.com"],
        "subject_patterns": ["verification code", "one-time", "security code", "mfa", "login code", "passcode", "forwarding confirmation"],
        "body_keywords": ["verification code", "one-time password", "one-time passcode", "security code", "your code is", "otp"],
        "priority": 10,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": False,
            "create_task": False,
            "task_title_template": None,
            "task_priority": "medium",
            "task_due_days": 1,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "AU",
        "name": "AU – SkillSelect Invitation to Apply",
        "category": EmailCategory.INVITATION.value,
        "sender_patterns": ["homeaffairs.gov.au", "skillselect", "immi.gov.au"],
        "subject_patterns": ["invitation to apply", "skillselect invitation", "invited to lodge", "invitation letter"],
        "body_keywords": ["invited to apply", "60 days", "skillselect invitation"],
        "priority": 20,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Action SkillSelect Invitation (60-day lodgement window)",
            "task_priority": "urgent",
            "task_due_days": 2,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "AU",
        "name": "AU – State Nomination / ROI Outcome",
        "category": EmailCategory.ROI_OUTCOME.value,
        "sender_patterns": ["vic.gov.au", "liveinmelbourne", "nsw.gov.au", "migration.sa.gov.au", "migration.qld.gov.au", "migration.wa.gov.au", "act.gov.au", "tas.gov.au"],
        "subject_patterns": ["registration of interest", "roi", "state nomination", "nomination outcome", "canberra matrix", "pre-invitation"],
        "body_keywords": ["registration of interest", "roi selected", "nomination outcome", "state nomination"],
        "priority": 25,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Review State Nomination / ROI Outcome",
            "task_priority": "urgent",
            "task_due_days": 2,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "AU",
        "name": "AU – Request for Information (s56 / RFI)",
        "category": EmailCategory.RFI.value,
        "sender_patterns": ["homeaffairs.gov.au", "immi.gov.au", "acs.org.au", "vetassess.com.au"],
        "subject_patterns": ["request for information", "request for further information", "s56", "section 56", "additional documents"],
        "body_keywords": ["request for information", "request for further information", "section 56", "28 days"],
        "priority": 30,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Respond to Request for Information (RFI / s56)",
            "task_priority": "urgent",
            "task_due_days": 3,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "AU",
        "name": "AU – Payment Receipt / Fee Confirmation",
        "category": EmailCategory.RECEIPT.value,
        "sender_patterns": ["homeaffairs.gov.au", "immi.gov.au", "gov.au", "acs.org.au", "vetassess.com.au", "pearsonvue"],
        "subject_patterns": ["receipt for payment", "payment receipt", "tax invoice", "payment confirmation", "fee paid"],
        "body_keywords": ["receipt for payment", "tax invoice", "payment confirmation"],
        "priority": 40,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": False,
            "task_title_template": "Record government payment receipt in Fee Ledger",
            "task_priority": "medium",
            "task_due_days": 3,
            "create_my_today_alert": True,
            "send_staff_email_alert": False,
        },
    },
    {
        "country": "AU",
        "name": "AU – Expiry / Reminder Notice",
        "category": EmailCategory.EXPIRY.value,
        "sender_patterns": ["homeaffairs.gov.au", "immi.gov.au", "skillselect", "acs.org.au", "vetassess.com.au"],
        "subject_patterns": ["expiring soon", "about to expire", "expiry notice", "has expired", "will expire", "expiration notice"],
        "body_keywords": ["will expire", "expiring soon", "expiry notice", "has expired", "renew before"],
        "priority": 35,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Check Expiring EOI / Assessment / Document",
            "task_priority": "high",
            "task_due_days": 3,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    # ─── Canada (CA) ───
    {
        "country": "CA",
        "name": "CA – IRCC / GCKey Login Code",
        "category": EmailCategory.LOGIN_CODE.value,
        "sender_patterns": ["cic.gc.ca", "canada.ca", "ircc"],
        "subject_patterns": ["verification code", "one-time", "security code", "gckey"],
        "body_keywords": ["verification code", "one-time passcode", "gckey"],
        "priority": 10,
        "is_active": True,
        "vault_tier": VaultTier.TIER_A.value,
        "actions": {
            "create_timeline": False,
            "create_task": False,
            "task_title_template": None,
            "task_priority": "medium",
            "task_due_days": 1,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "CA",
        "name": "CA – Express Entry Invitation to Apply (ITA)",
        "category": EmailCategory.INVITATION.value,
        "sender_patterns": ["cic.gc.ca", "canada.ca", "ircc"],
        "subject_patterns": ["invitation to apply", "express entry invitation", "ita"],
        "body_keywords": ["invitation to apply", "express entry"],
        "priority": 20,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Action Express Entry Invitation to Apply (ITA)",
            "task_priority": "urgent",
            "task_due_days": 2,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "CA",
        "name": "CA – PNP Nomination Outcome",
        "category": EmailCategory.ROI_OUTCOME.value,
        "sender_patterns": ["ontario.ca", "gov.bc.ca", "alberta.ca", "saskatchewan.ca", "canada.ca"],
        "subject_patterns": ["provincial nominee", "nomination certificate", "notification of interest", "pnp outcome"],
        "body_keywords": ["provincial nominee", "nomination certificate", "notification of interest"],
        "priority": 25,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Review Canadian PNP Nomination Outcome",
            "task_priority": "urgent",
            "task_due_days": 2,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "CA",
        "name": "CA – IRCC Additional Document Request (ADR)",
        "category": EmailCategory.RFI.value,
        "sender_patterns": ["cic.gc.ca", "canada.ca", "ircc"],
        "subject_patterns": ["additional document", "procedural fairness", "request for information"],
        "body_keywords": ["additional documents", "procedural fairness", "request for further information"],
        "priority": 30,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Respond to IRCC Document Request (ADR)",
            "task_priority": "urgent",
            "task_due_days": 3,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    # ─── GLOBAL Fallback Rules (country-agnostic) ───
    {
        "country": "GLOBAL",
        "name": "Global – Generic Verification / OTP Code",
        "category": EmailCategory.LOGIN_CODE.value,
        "sender_patterns": [],
        "subject_patterns": ["verification code", "one-time password", "one-time passcode", "security code", "otp", "login code"],
        "body_keywords": ["verification code", "one-time password", "one-time passcode", "security code", "your code is", "otp"],
        "priority": 100,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": False,
            "create_task": False,
            "task_title_template": None,
            "task_priority": "medium",
            "task_due_days": 1,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "GLOBAL",
        "name": "Global – Generic Invitation",
        "category": EmailCategory.INVITATION.value,
        "sender_patterns": [],
        "subject_patterns": ["invitation to apply", "invited to lodge", "skillselect invitation"],
        "body_keywords": ["invitation to apply", "invited to lodge"],
        "priority": 110,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Action Official Invitation Email",
            "task_priority": "urgent",
            "task_due_days": 2,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "GLOBAL",
        "name": "Global – Generic ROI / Nomination Outcome",
        "category": EmailCategory.ROI_OUTCOME.value,
        "sender_patterns": [],
        "subject_patterns": ["registration of interest", "roi selected", "nomination outcome", "subclass 190 nomination"],
        "body_keywords": ["registration of interest", "roi selected", "nomination outcome"],
        "priority": 120,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Review ROI / Nomination Outcome",
            "task_priority": "urgent",
            "task_due_days": 2,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "GLOBAL",
        "name": "Global – Generic Request for Information (RFI)",
        "category": EmailCategory.RFI.value,
        "sender_patterns": [],
        "subject_patterns": ["request for information", "request for further information", "s56", "section 56"],
        "body_keywords": ["request for information", "request for further information", "section 56"],
        "priority": 130,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Action Request for Information (RFI)",
            "task_priority": "urgent",
            "task_due_days": 3,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
    {
        "country": "GLOBAL",
        "name": "Global – Generic Payment Receipt",
        "category": EmailCategory.RECEIPT.value,
        "sender_patterns": [],
        "subject_patterns": ["receipt for payment", "tax invoice", "payment confirmation", "payment receipt"],
        "body_keywords": ["receipt for payment", "tax invoice", "payment confirmation"],
        "priority": 140,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": False,
            "task_title_template": "Log Payment Receipt",
            "task_priority": "medium",
            "task_due_days": 3,
            "create_my_today_alert": True,
            "send_staff_email_alert": False,
        },
    },
    {
        "country": "GLOBAL",
        "name": "Global – Generic Expiry Notice",
        "category": EmailCategory.EXPIRY.value,
        "sender_patterns": [],
        "subject_patterns": ["expiring soon", "about to expire", "expiry notice", "has expired", "will expire"],
        "body_keywords": ["will expire", "expiring soon", "expiry notice", "has expired"],
        "priority": 150,
        "is_active": True,
        "vault_tier": None,
        "actions": {
            "create_timeline": True,
            "create_task": True,
            "task_title_template": "Action Expiry Warning Notice",
            "task_priority": "high",
            "task_due_days": 3,
            "create_my_today_alert": True,
            "send_staff_email_alert": True,
        },
    },
]


def _pattern_matches(patterns: List[str], target_text: str) -> bool:
    """Match list of case-insensitive substring or regex patterns against target_text."""
    if not patterns:
        return False
    lower_target = (target_text or "").lower()
    for pat in patterns:
        if not pat:
            continue
        p = str(pat).strip()
        if p.startswith("regex:"):
            try:
                if re.search(p[6:], target_text or "", re.IGNORECASE):
                    return True
            except re.error:
                continue
        else:
            if p.lower() in lower_target:
                return True
    return False


class CaseMailboxRecognitionService:
    """Admin-configurable recognition engine, Zero-PII AI bridge, and downstream automation."""

    # ─────────────────────────────────────────────────────────────────────────
    # 1. Admin-Configurable Rule CRUD
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def ensure_default_rules(cls) -> None:
        """Seed default country recognition rules idempotently if collection is empty."""
        count = await db[RULES_COL].count_documents({})
        if count > 0:
            return
        now = datetime.now(timezone.utc)
        docs = []
        for rule in DEFAULT_RECOGNITION_RULES:
            doc = dict(rule)
            doc["id"] = str(uuid.uuid4())
            doc["created_by"] = "system"
            doc["created_at"] = now
            doc["updated_at"] = now
            docs.append(doc)
        if docs:
            await db[RULES_COL].insert_many(docs)

    @classmethod
    async def list_rules(cls, country: Optional[str] = None, active_only: bool = False) -> List[Dict[str, Any]]:
        await cls.ensure_default_rules()
        query: Dict[str, Any] = {}
        if country:
            query["country"] = country.strip().upper()
        if active_only:
            query["is_active"] = True
        cursor = db[RULES_COL].find(query, {"_id": 0}).sort([("priority", 1), ("created_at", 1)])
        rules = await cursor.to_list(length=500)
        for r in rules:
            for k in ("created_at", "updated_at"):
                if hasattr(r.get(k), "isoformat"):
                    r[k] = r[k].isoformat()
        return rules

    @classmethod
    async def create_rule(cls, data: Dict[str, Any], actor_id: str) -> Dict[str, Any]:
        await cls.ensure_default_rules()
        category = (data.get("category") or "").strip().lower()
        if category not in VALID_CATEGORIES:
            raise ValueError(f"Invalid category '{category}'. Allowed: {sorted(VALID_CATEGORIES)}")
        now = datetime.now(timezone.utc)
        doc = {
            "id": str(uuid.uuid4()),
            "country": (data.get("country") or "GLOBAL").strip().upper(),
            "name": data["name"].strip(),
            "category": category,
            "sender_patterns": [p.strip() for p in (data.get("sender_patterns") or []) if str(p).strip()],
            "subject_patterns": [p.strip() for p in (data.get("subject_patterns") or []) if str(p).strip()],
            "body_keywords": [p.strip() for p in (data.get("body_keywords") or []) if str(p).strip()],
            "priority": int(data.get("priority", 50)),
            "is_active": bool(data.get("is_active", True)),
            "vault_tier": data.get("vault_tier"),
            "actions": data.get("actions") or {
                "create_timeline": True,
                "create_task": True,
                "task_title_template": None,
                "task_priority": "high",
                "task_due_days": 3,
                "create_my_today_alert": True,
                "send_staff_email_alert": True,
            },
            "created_by": actor_id,
            "created_at": now,
            "updated_at": now,
        }
        await db[RULES_COL].insert_one(doc)
        doc.pop("_id", None)
        doc["created_at"] = now.isoformat()
        doc["updated_at"] = now.isoformat()
        return doc

    @classmethod
    async def update_rule(cls, rule_id: str, updates: Dict[str, Any], actor_id: str) -> Optional[Dict[str, Any]]:
        existing = await db[RULES_COL].find_one({"id": rule_id}, {"_id": 0})
        if not existing:
            return None
        patch: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc), "updated_by": actor_id}
        for field in ("country", "name", "category", "sender_patterns", "subject_patterns", "body_keywords", "priority", "is_active", "vault_tier", "actions"):
            if field in updates and updates[field] is not None:
                val = updates[field]
                if field == "country":
                    val = str(val).strip().upper()
                elif field == "category":
                    val = str(val).strip().lower()
                    if val not in VALID_CATEGORIES:
                        raise ValueError(f"Invalid category '{val}'")
                patch[field] = val
        await db[RULES_COL].update_one({"id": rule_id}, {"$set": patch})
        updated = await db[RULES_COL].find_one({"id": rule_id}, {"_id": 0})
        if updated:
            for k in ("created_at", "updated_at"):
                if hasattr(updated.get(k), "isoformat"):
                    updated[k] = updated[k].isoformat()
        return updated

    @classmethod
    async def delete_rule(cls, rule_id: str) -> bool:
        res = await db[RULES_COL].delete_one({"id": rule_id})
        return res.deleted_count > 0

    # ─────────────────────────────────────────────────────────────────────────
    # 2. Vault Tier Determination for Extracted Codes
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def determine_code_vault_tier(
        cls,
        portal_name: str,
        subject: str,
        body_text: str,
        case_id: Optional[str] = None,
        rule_tier_override: Optional[str] = None,
    ) -> str:
        """Determine Vault Tier (A, B, or C) for an extracted OTP login code.

        Checks per-case Case Head overrides first (`case_vault_tier_overrides`),
        then rule-level tier override, then lodgement-critical vs working portal rules.
        """
        if case_id and portal_name:
            override = await db[TIER_OVERRIDES_COL].find_one(
                {"case_id": case_id, "portal_name": {"$regex": f"^{re.escape(portal_name)}$", "$options": "i"}},
                {"_id": 0},
            )
            if override and override.get("vault_tier") in ("A", "B", "C"):
                return override["vault_tier"]

        if rule_tier_override in ("A", "B", "C"):
            return rule_tier_override

        combined = f"{portal_name} {subject} {body_text}".lower()
        if any(h in combined for h in TIER_A_PORTAL_HINTS):
            return VaultTier.TIER_A.value
        if any(h in combined for h in TIER_B_PORTAL_HINTS):
            return VaultTier.TIER_B.value
        # Default unknown government/portal login codes to Tier B unless flagged high-risk
        return VaultTier.TIER_B.value

    # ─────────────────────────────────────────────────────────────────────────
    # 3. Rule-Based Classification + Zero-PII Optional AI Fallback
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    def _extract_code_and_fields(
        cls,
        category: str,
        sender: str,
        subject: str,
        body_text: str,
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        """Extract non-sensitive structured fields and isolate OTP codes / Gmail forwarding confirmations."""
        extracted_fields: Dict[str, Any] = {}
        code_data: Optional[Dict[str, Any]] = None
        combined = f"{sender} {subject} {body_text}".lower()

        # Extract common reference numbers if present
        m_eoi = re.search(r"\b(E0[0-9A-Za-z]{7,10})\b", f"{subject} {body_text}")
        if m_eoi:
            extracted_fields["eoi_number"] = m_eoi.group(1)

        m_days = re.search(r"\b(\d{1,3})\s*(?:calendar\s+)?days?\b", body_text, re.IGNORECASE)
        if m_days:
            extracted_fields["deadline_days"] = int(m_days.group(1))

        # Check for Gmail Forwarding Confirmation (Section 7.8 Step 3)
        is_gmail_fwd_confirm = (
            "forwarding-noreply@google.com" in combined
            or "gmail forwarding confirmation" in combined
            or ("forwarding confirmation" in combined and ("google" in combined or "gmail" in combined))
        )
        if is_gmail_fwd_confirm:
            extracted_fields["is_gmail_forwarding_confirmation"] = True
            # Extract Gmail confirmation link and/or confirmation code (usually 8-10 digits)
            m_link = re.search(
                r"(https://(?:mail-settings|isolated\.mail|mail)\.google\.com/mail/vf-[^\s<>\"']+)",
                body_text,
                re.IGNORECASE,
            )
            m_fwd_code = re.search(
                r"(?:confirmation\s+code|code)\s*(?:is|:|-)?\s*([0-9]{4,12})\b",
                f"{subject} {body_text}",
                re.IGNORECASE,
            )
            if not m_fwd_code:
                m_fwd_code = re.search(r"\b([0-9]{6,10})\b", body_text)

            confirm_link = m_link.group(1).rstrip(".,;)") if m_link else None
            raw_code = m_fwd_code.group(1) if m_fwd_code else (confirm_link or "")
            if raw_code or confirm_link:
                preview = (
                    "••••" + raw_code[-2:]
                    if m_fwd_code and len(raw_code) >= 2
                    else "Gmail Confirm Link"
                )
                code_data = {
                    "portal_name": "Gmail Forwarding",
                    "raw_code": raw_code,
                    "confirmation_link": confirm_link,
                    "is_forwarding_confirmation": True,
                    "code_preview": preview,
                    "expires_at": datetime.now(timezone.utc) + timedelta(hours=24),
                }
            return extracted_fields, code_data

        if category == EmailCategory.LOGIN_CODE.value:
            # Prefer digits explicitly near code/otp/passcode phrase, else any 4-8 digit numeric code
            m_code = re.search(
                r"(?:code|otp|passcode|pin)\s*(?:is|:|-)?\s*([0-9]{4,8}|[A-Z0-9]{6})\b",
                f"{subject} {body_text}",
                re.IGNORECASE,
            )
            if not m_code:
                m_code = re.search(r"\b([0-9]{6}|[0-9]{4}|[0-9]{8})\b", body_text)
            if m_code:
                raw_code = m_code.group(1)
                portal_hint = "ImmiAccount"
                if "gmail" in combined or "google" in combined:
                    portal_hint = "Gmail"
                elif "vetassess" in combined:
                    portal_hint = "VETASSESS"
                elif "acs" in combined:
                    portal_hint = "ACS"
                elif "skillselect" in combined:
                    portal_hint = "SkillSelect"
                elif "ircc" in combined or "gckey" in combined:
                    portal_hint = "IRCC"
                elif "pte" in combined or "pearson" in combined:
                    portal_hint = "PTE"

                preview = "••••" + (raw_code[-2:] if len(raw_code) >= 2 else raw_code)
                code_data = {
                    "portal_name": portal_hint,
                    "raw_code": raw_code,
                    "confirmation_link": None,
                    "is_forwarding_confirmation": False,
                    "code_preview": preview,
                    "expires_at": datetime.now(timezone.utc) + timedelta(minutes=15),
                }

        return extracted_fields, code_data

    @classmethod
    def classify_email_in_memory(
        cls,
        sender: str,
        subject: str,
        body_text: str,
        ordered_rules: List[Dict[str, Any]],
    ) -> Tuple[str, Dict[str, Any], Optional[Dict[str, Any]]]:
        """Fast synchronous in-memory classification for bulk MBOX imports (avoids per-email DB queries)."""
        matched_rule: Optional[Dict[str, Any]] = None
        for rule in ordered_rules:
            sender_pats = rule.get("sender_patterns") or []
            subject_pats = rule.get("subject_patterns") or []
            body_kws = rule.get("body_keywords") or []

            sender_ok = (not sender_pats) or _pattern_matches(sender_pats, sender)
            subject_ok = _pattern_matches(subject_pats, subject) if subject_pats else False
            body_ok = _pattern_matches(body_kws, body_text) if body_kws else False
            if sender_ok and (subject_ok or body_ok):
                matched_rule = rule
                break

        category = matched_rule["category"] if matched_rule else EmailCategory.CORRESPONDENCE.value
        extracted_fields, code_data = cls._extract_code_and_fields(category, sender, subject, body_text)
        if extracted_fields.get("is_gmail_forwarding_confirmation"):
            category = EmailCategory.LOGIN_CODE.value
        if matched_rule:
            extracted_fields["matched_rule_name"] = matched_rule.get("name")
            extracted_fields["matched_rule_country"] = matched_rule.get("country")
        return category, extracted_fields, code_data

    @classmethod
    async def classify_email_with_rules(
        cls,
        sender: str,
        subject: str,
        body_text: str,
        country: Optional[str] = None,
        case_id: Optional[str] = None,
        known_names: Optional[List[str]] = None,
        ai_classifier: Optional[Callable[[str], Any]] = None,
    ) -> Tuple[str, Dict[str, Any], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Classify email using Admin-configurable DB rules first, then optional Zero-PII AI.

        Returns: (category, extracted_fields, code_data, matched_rule_doc)
        """
        await cls.ensure_default_rules()

        target_country = (country or "AU").strip().upper()
        # Fetch country-specific rules first, then GLOBAL fallback rules
        country_rules = await db[RULES_COL].find(
            {"is_active": True, "country": target_country}, {"_id": 0}
        ).sort("priority", 1).to_list(length=200)
        global_rules = await db[RULES_COL].find(
            {"is_active": True, "country": "GLOBAL"}, {"_id": 0}
        ).sort("priority", 1).to_list(length=200)

        ordered_rules = country_rules + global_rules

        matched_rule: Optional[Dict[str, Any]] = None
        for rule in ordered_rules:
            sender_pats = rule.get("sender_patterns") or []
            subject_pats = rule.get("subject_patterns") or []
            body_kws = rule.get("body_keywords") or []

            # Rule match logic:
            # - If sender_patterns are defined, sender must match at least one (unless subject matches strongly on GLOBAL rule)
            sender_ok = (not sender_pats) or _pattern_matches(sender_pats, sender)
            subject_ok = _pattern_matches(subject_pats, subject) if subject_pats else False
            body_ok = _pattern_matches(body_kws, body_text) if body_kws else False

            if sender_ok and (subject_ok or body_ok):
                matched_rule = rule
                break

        category = EmailCategory.CORRESPONDENCE.value
        classified_by = "default"

        if matched_rule:
            category = matched_rule["category"]
            classified_by = f"rule:{matched_rule['id']}"
        elif ai_classifier is not None:
            # Zero-PII Optional AI Classification:
            # Strip ALL names, IDs, emails, and numbers before sending to AI!
            raw_for_ai = f"Subject: {subject}\n\n{body_text}"
            sanitized_text = strip_pii_for_ai(raw_for_ai, known_names=known_names)
            try:
                ai_res = ai_classifier(sanitized_text)
                if inspect.isawaitable(ai_res):
                    ai_res = await ai_res
                ai_cat = str(ai_res or "").strip().lower()
                if ai_cat in VALID_CATEGORIES:
                    category = ai_cat
                    classified_by = "zero_pii_ai"
            except Exception as exc:
                logger.warning("Optional Zero-PII AI classifier failed gracefully: %s", type(exc).__name__)

        extracted_fields, code_data = cls._extract_code_and_fields(category, sender, subject, body_text)
        if extracted_fields.get("is_gmail_forwarding_confirmation"):
            category = EmailCategory.LOGIN_CODE.value
        extracted_fields["classified_by"] = classified_by
        if matched_rule:
            extracted_fields["matched_rule_name"] = matched_rule.get("name")
            extracted_fields["matched_rule_country"] = matched_rule.get("country")

        if code_data:
            code_data["vault_tier"] = await cls.determine_code_vault_tier(
                portal_name=code_data["portal_name"],
                subject=subject,
                body_text=body_text,
                case_id=case_id,
                rule_tier_override=matched_rule.get("vault_tier") if matched_rule else None,
            )

        return category, extracted_fields, code_data, matched_rule

    # ─────────────────────────────────────────────────────────────────────────
    # 4. Post-Recognition Automation: Timeline, Task, My Today & Staff Alert
    # ─────────────────────────────────────────────────────────────────────────

    @classmethod
    async def execute_post_recognition_actions(
        cls,
        email_doc: Dict[str, Any],
        case_doc: Optional[Dict[str, Any]],
        matched_rule: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Trigger timeline entry, task, My Today alert, and optional safe staff email alert.

        Security invariant:
        - Staff email alerts ONLY contain: "New email in case <case_no> – open the portal".
        - NEVER include email body, subject, sender, reference numbers, or OTP codes.
        """
        summary: Dict[str, Any] = {
            "timeline_event_id": None,
            "task_id": None,
            "notification_id": None,
            "staff_email_alert": None,
        }
        if not case_doc:
            return summary

        case_id = case_doc.get("id")
        case_number = case_doc.get("case_id") or case_doc.get("case_number") or case_id
        category = email_doc.get("category") or EmailCategory.CORRESPONDENCE.value
        email_id = email_doc.get("id")
        now = datetime.now(timezone.utc)

        actions = (matched_rule or {}).get("actions") or {}
        actionable_categories = {
            EmailCategory.INVITATION.value,
            EmailCategory.ROI_OUTCOME.value,
            EmailCategory.RFI.value,
            EmailCategory.EXPIRY.value,
            EmailCategory.RECEIPT.value,
        }

        create_timeline = actions.get("create_timeline", category in actionable_categories)
        create_task = actions.get("create_task", category in {
            EmailCategory.INVITATION.value,
            EmailCategory.ROI_OUTCOME.value,
            EmailCategory.RFI.value,
            EmailCategory.EXPIRY.value,
        })
        create_my_today = actions.get("create_my_today_alert", True)
        send_email_alert = actions.get("send_staff_email_alert", True)

        cat_label = category.replace("_", " ").title()
        assignee_id = case_doc.get("case_manager_id") or case_doc.get("case_head_id")

        # 1. Timeline entry (zero cleartext body or OTP stored)
        if create_timeline:
            timeline_id = str(uuid.uuid4())
            timeline_doc = {
                "id": timeline_id,
                "case_id": case_id,
                "email_id": email_id,
                "type": "case_email_recognized",
                "category": category,
                "title": f"Case Mailbox: {cat_label} received",
                "description": f"Recognized as '{cat_label}' via {(matched_rule or {}).get('name', 'Mailbox Recognition')}",
                "timestamp": now,
                "created_at": now,
            }
            await db[TIMELINE_EVENTS_COL].insert_one(timeline_doc)
            summary["timeline_event_id"] = timeline_id

        # 2. Task creation in employee_tasks
        if create_task:
            task_id = str(uuid.uuid4())
            due_days = int(actions.get("task_due_days") or 3)
            task_title = actions.get("task_title_template") or f"Action {cat_label} email for case {case_number}"
            task_doc = {
                "id": task_id,
                "title": task_title,
                "description": f"Automatically created from Case Mailbox ({cat_label}). Open Case {case_number} -> Emails tab to review.",
                "case_id": case_id,
                "case_number": case_number,
                "email_id": email_id,
                "category": category,
                "assignee_id": assignee_id,
                "assigned_by": "case_mailbox_engine",
                "priority": actions.get("task_priority") or "high",
                "status": "todo",
                "source": "case_mailbox",
                "due_date": (now + timedelta(days=due_days)).isoformat(),
                "archived": False,
                "created_at": now,
                "updated_at": now,
            }
            await db[TASKS_COL].insert_one(task_doc)
            summary["task_id"] = task_id

        # 3. My Today Alert in notifications
        if create_my_today and assignee_id:
            notif_id = str(uuid.uuid4())
            notif_doc = {
                "id": notif_id,
                "user_id": assignee_id,
                "type": "case_mailbox_alert",
                "my_today": True,
                "case_id": case_id,
                "case_number": case_number,
                "email_id": email_id,
                "category": category,
                "title": f"New {cat_label} in case {case_number}",
                "message": f"New email in case {case_number} – open the portal",
                "related_id": case_id,
                "read": False,
                "created_at": now,
            }
            await db[NOTIFICATIONS_COL].insert_one(notif_doc)
            summary["notification_id"] = notif_id

        # 4. Optional Staff Alert to Normal Email — NEVER includes content!
        alerts_enabled = os.environ.get("CASE_MAILBOX_STAFF_EMAIL_ALERTS", "true").lower() not in ("0", "false", "no")
        if alerts_enabled and send_email_alert and assignee_id:
            staff_user = await db[USERS_COL].find_one({"id": assignee_id}, {"_id": 0, "email": 1, "mailbox_email_alerts": 1})
            if staff_user and staff_user.get("email") and staff_user.get("mailbox_email_alerts", True) is not False:
                alert_text = f"New email in case {case_number} – open the portal"
                try:
                    res = await send_staff_notification_email(
                        to=staff_user["email"],
                        subject=alert_text,
                        html_body=f"<p>{alert_text}</p>",
                        text_body=alert_text,
                        from_name="LEAMSS Portal",
                    )
                    summary["staff_email_alert"] = {
                        "to": staff_user["email"],
                        "subject": alert_text,
                        "status": res.get("status"),
                    }
                except Exception as exc:
                    logger.warning("Staff email alert failed gracefully: %s", type(exc).__name__)

        return summary
