"""Central Case-Centred Authorization & Access Control Service.

Enforces deny-by-default access control across cases, documents,
applications, and credentials. Evaluates:
1. User identity and role
2. Case assignment (primary case_manager_id or secondary_case_managers)
3. Client self-ownership
4. Active, non-expired temporary access grants (case_access_grants)
5. Document sensitivity tier and permitted action
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException

from core.auth import get_current_user, is_compliance_or_legal_user, is_admin_case_viewer
from core.database import db

logger = logging.getLogger(__name__)

CASES_COL = "cases"
DOCS_COL = "documents"
GRANTS_COL = "case_access_grants"

ADMIN_ROLES = {"admin", "admin_owner", "super_admin", "superadmin", "director"}
CASE_HEAD_ROLES = {"case_manager_lead", "operations_head", "case_head"}
COORDINATOR_ROLES = {"coordinator", "case_coordinator", "operations_coordinator"}
SALES_ROLES = {"sales", "sales_executive", "sr_sales_executive", "sales_lead"}


def _is_admin_user(user: Dict[str, Any]) -> bool:
    """Return True if user holds any admin role across role, rbac_role, or wildcard permissions."""
    if not user or not isinstance(user, dict):
        return False
    if is_admin_case_viewer(user):
        return True
    role = str(user.get("role") or "").strip().lower()
    rbac_role = str(user.get("rbac_role") or "").strip().lower()
    return (
        role in ADMIN_ROLES
        or rbac_role in ADMIN_ROLES
        or "*" in (user.get("permissions") or [])
    )

# Actions strictly denied to clients
CLIENT_DENIED_MAIL_ACTIONS = {
    "case.mail.view",
    "case.mail.send",
    "case.mail.reveal_code",
    "case.mail.reveal_code_tier_a",
    "case.mail.reveal_code_tier_b",
    "case.mail.share_client",
    "case.mail.save_attachment",
    "case.mail.create_address",
    "case.mail.manage",
    "case.mail.triage",
}

# Actions permitted for Case Heads on cases in their area
CASE_HEAD_ALLOWED_ACTIONS = {
    "case.view",
    "case.update",
    "document.preview",
    "document.metadata.view",
    "access.grant",
    "access.revoke",
    "identifier.reveal",
    "credential.access.request",
    "case.mail.view",
    "case.mail.send",
    "case.mail.reveal_code",
    "case.mail.reveal_code_tier_a",
    "case.mail.reveal_code_tier_b",
    "case.mail.share_client",
    "case.mail.save_attachment",
    "case.mail.create_address",
    "case.mail.manage",
    "case.mail.triage",
    "case.mail.view_shared",
}

COMPLIANCE_ALLOWED_ACTIONS = CASE_HEAD_ALLOWED_ACTIONS | {
    "document.download",
    "document.verify",
    "document.upload",
}


class CaseAccessService:
    @staticmethod
    def is_case_in_head_area(case: Dict[str, Any], user: Dict[str, Any]) -> bool:
        """Check whether a case falls inside a Case Head's permitted area.

        If the Case Head user document defines explicit scope constraints
        (`permitted_case_ids`, `managed_case_managers`, or `area_countries`),
        enforce them. Otherwise, allow departmental supervision across cases.
        """
        case_id = str(case.get("id") or "")
        user_id = str(user.get("id") or "")

        # Always allow if directly assigned as case_head_id or case_manager_id
        if str(case.get("case_head_id") or "") == user_id or str(case.get("case_manager_id") or "") == user_id:
            return True

        permitted_ids = user.get("permitted_case_ids")
        if permitted_ids is not None:
            return case_id in [str(x) for x in permitted_ids]

        managed_cms = user.get("managed_case_managers")
        if managed_cms is not None:
            case_cm = str(case.get("case_manager_id") or "")
            return case_cm in [str(x) for x in managed_cms] or case_cm == user_id

        area_countries = user.get("area_countries")
        if area_countries is not None:
            case_country = (case.get("country") or case.get("destination_country") or "").upper()
            return case_country in [str(c).upper() for c in area_countries]

        return True

    @staticmethod
    async def get_active_grant(case_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        """Check if user has an active, non-expired, non-revoked grant for this case."""
        now = datetime.now(timezone.utc)
        grant = await db[GRANTS_COL].find_one({
            "case_id": case_id,
            "user_id": user_id,
            "revoked_at": None,
            "expires_at": {"$gt": now},
        })
        return grant

    @staticmethod
    async def has_approved_sensitive_request(
        case_id: str,
        user_id: str,
        actions: List[str],
    ) -> bool:
        """Check whether user has an active, approved, non-expired access request for any of `actions`."""
        now = datetime.now(timezone.utc)
        approved_req = await db["case_access_requests"].find_one({
            "case_id": case_id,
            "requester_id": user_id,
            "action": {"$in": actions},
            "status": "approved",
            "expires_at": {"$gt": now},
        })
        return approved_req is not None

    @staticmethod
    async def check_case_access(
        case: Dict[str, Any],
        user: Dict[str, Any],
        required_action: str = "case.view",
    ) -> bool:
        """Evaluate whether `user` is authorized to perform `required_action` on `case`."""
        if not user or not case:
            return False

        role = (user.get("rbac_role") or user.get("role") or "").lower()
        user_id = str(user.get("id") or "")
        case_id = str(case.get("id") or "")

        # 1. Admin Override (Always Audited)
        if _is_admin_user(user):
            return True

        # 2. Case Head / Lead (Departmental supervision, scoped to permitted area)
        if role in CASE_HEAD_ROLES:
            if required_action in CASE_HEAD_ALLOWED_ACTIONS and CaseAccessService.is_case_in_head_area(case, user):
                return True

        # 2b. Compliance & Legal oversight access via Employee Portal
        if is_compliance_or_legal_user(user):
            if required_action in COMPLIANCE_ALLOWED_ACTIONS:
                return True

        # 3. Client Self-Ownership (including non-client accounts owning their own case)
        user_email = str(user.get("email") or "").strip().lower()
        owner_ids = {
            str(x)
            for x in (case.get("client_id"), case.get("client_user_id"), case.get("spouse_id"))
            if x
        }
        owner_emails = {
            str(x).strip().lower()
            for x in (case.get("client_email"), case.get("spouse_email"), case.get("email"))
            if x and str(x).strip()
        }
        is_case_owner = (bool(user_id) and user_id in owner_ids) or (bool(user_email) and user_email in owner_emails)

        if role == "client" and required_action in CLIENT_DENIED_MAIL_ACTIONS:
            return False

        if is_case_owner:
            # Case owners can view case, view metadata, preview/upload docs, and view explicitly shared letters
            if required_action in (
                "case.view",
                "document.metadata.view",
                "document.preview",
                "document.download",
                "document.upload",
                "case.mail.view_shared",
            ):
                return True
            if role == "client":
                # Clients see masked EOI IDs by default; full reveal works ONLY after approval and before expiry
                if required_action == "identifier.reveal":
                    if await CaseAccessService.has_approved_sensitive_request(
                        case_id, user_id, ["identifier.reveal"]
                    ):
                        return True
                    grant = await CaseAccessService.get_active_grant(case_id, user_id)
                    if grant and "identifier.reveal" in (grant.get("permissions") or []):
                        return True
                    return False
                return False

        if role == "client":
            return False

        # 4. Sales Users: Explicitly DENIED access to identity docs, mailbox, and operational case management
        if role in SALES_ROLES:
            if required_action in ("case.view",) and case.get("created_by") == user_id:
                return True
            return False

        # 5. Coordinator Role (Section 5, 6, 7.6 governance)
        if role in COORDINATOR_ROLES:
            assigned_coordinators = [str(x) for x in (case.get("coordinators") or [])]
            if case.get("coordinator_id"):
                assigned_coordinators.append(str(case.get("coordinator_id")))
            secondaries = [str(x) for x in (case.get("secondary_case_managers") or [])]
            is_assigned = (user_id in assigned_coordinators) or (user_id in secondaries)

            if is_assigned:
                if required_action in (
                    "case.view",
                    "document.metadata.view",
                    "document.preview",
                    "document.upload",
                    "case.mail.view",
                    "case.mail.save_attachment",
                    "case.mail.reveal_code_tier_b",
                    "case.mail.view_shared",
                ):
                    return True
                # Coordinator send/reply ONLY if Case Head has explicitly allowed it on THIS case
                if required_action == "case.mail.send":
                    if user_id in [str(x) for x in (case.get("mail_send_allowed_users") or [])]:
                        return True
                    return False
                # Coordinator Tier A code reveal requires active approved request or grant
                if required_action in ("case.mail.reveal_code_tier_a", "case.mail.reveal_code"):
                    if await CaseAccessService.has_approved_sensitive_request(
                        case_id,
                        user_id,
                        ["case.mail.reveal_code_tier_a", "case.mail.reveal_code", "credential.access", "credential.checkout"],
                    ):
                        return True
                    grant = await CaseAccessService.get_active_grant(case_id, user_id)
                    if grant:
                        perms = grant.get("permissions", [])
                        if any(p in perms for p in ("case.mail.reveal_code_tier_a", "case.mail.reveal_code", "*")):
                            return True
                    return False
                # Coordinators cannot create/suspend mailbox, share letters to client, or triage
                if required_action in ("case.mail.create_address", "case.mail.manage", "case.mail.share_client", "case.mail.triage"):
                    return False
            # Fall through to temporary grant check if not assigned
            grant = await CaseAccessService.get_active_grant(case_id, user_id)
            if grant:
                granted_perms = grant.get("permissions", [])
                if (
                    required_action in granted_perms
                    or "*" in granted_perms
                    or (required_action == "case.view" and len(granted_perms) > 0)
                    or (required_action == "credential.access.request" and "credential.access" in granted_perms)
                    or (
                        required_action == "document.metadata.view"
                        and any(p in granted_perms for p in ("case.view", "document.preview", "document.download", "document.upload"))
                    )
                ):
                    return True
            if required_action == "credential.access.request" and await CaseAccessService.has_approved_sensitive_request(
                case_id, user_id, ["credential.access", "credential.access.request"]
            ):
                return True
            return False

        # 6. Assigned Primary Case Manager
        primary_cm = str(case.get("case_manager_id") or "")
        if primary_cm and primary_cm == user_id:
            # Only Admin and Case Head may create, edit, suspend, or retire Client Case Mailboxes
            if required_action in ("case.mail.create_address", "case.mail.manage", "case.mail.triage"):
                return False
            # Lifecycle restriction: if archived, read-only
            if case.get("status") == "archived" and required_action in ("case.update", "document.upload", "document.delete"):
                return False
            return True

        # 7. Secondary Case Managers
        secondaries = [str(x) for x in (case.get("secondary_case_managers") or [])]
        if user_id in secondaries:
            if required_action in ("case.mail.create_address", "case.mail.manage", "case.mail.triage"):
                return False
            if case.get("status") == "archived" and required_action in ("case.update", "document.upload", "document.delete"):
                return False
            return True

        # 8. Active Temporary Access Grant (e.g., temporary Reviewer)
        grant = await CaseAccessService.get_active_grant(case_id, user_id)
        if grant:
            granted_perms = grant.get("permissions", [])
            if (
                required_action in granted_perms
                or "*" in granted_perms
                or (required_action == "case.view" and len(granted_perms) > 0)
                or (required_action == "credential.access.request" and "credential.access" in granted_perms)
                or (
                    required_action == "document.metadata.view"
                    and any(p in granted_perms for p in ("case.view", "document.preview", "document.download", "document.upload"))
                )
            ):
                return True

        # 9. Active Approved Sensitive Access Request
        match_actions = [required_action]
        if required_action == "credential.access.request":
            match_actions.append("credential.access")
        if await CaseAccessService.has_approved_sensitive_request(case_id, user_id, match_actions):
            return True

        return False

    @staticmethod
    async def verify_case_access(
        case_id: str,
        user: Dict[str, Any],
        required_action: str = "case.view",
    ) -> Dict[str, Any]:
        """Fetch case and enforce access check. Raises HTTPException 403/404."""
        case = await db[CASES_COL].find_one(
            {"$or": [{"id": case_id}, {"case_id": case_id}]},
            {"_id": 0},
        )
        if not case:
            raise HTTPException(status_code=404, detail="Case not found")

        has_access = await CaseAccessService.check_case_access(case, user, required_action)
        if not has_access:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "case_access_denied",
                    "message": f"You are not authorized for action '{required_action}' on case {case.get('case_number', case_id)}",
                    "case_id": case_id,
                    "action": required_action,
                },
            )
        return case

    @staticmethod
    async def verify_document_access(
        doc_record: Dict[str, Any],
        user: Dict[str, Any],
        required_action: str = "document.preview",
    ) -> Dict[str, Any]:
        """Verify access to a specific document based on case ownership and sensitivity tier."""
        role = (user.get("rbac_role") or user.get("role") or "").lower()
        user_id = str(user.get("id") or "")

        # Admin override
        if _is_admin_user(user):
            return doc_record

        # Check sensitivity tier
        sensitivity = doc_record.get("sensitivity_tier", "standard")
        if sensitivity == "highly_restricted" and not _is_admin_user(user) and role not in CASE_HEAD_ROLES and not is_compliance_or_legal_user(user):
            raise HTTPException(status_code=403, detail="Highly restricted document requires Case Head or Admin elevation")

        # Case-linked document check
        case_id = doc_record.get("case_id")
        if case_id:
            await CaseAccessService.verify_case_access(case_id, user, required_action)
            return doc_record

        # Standalone client document check
        client_id = str(doc_record.get("client_id") or doc_record.get("uploaded_by_id") or "")
        if role == "client" and client_id == user_id:
            return doc_record

        # If user uploaded the document
        if doc_record.get("uploaded_by") == user_id or doc_record.get("created_by") == user_id:
            return doc_record

        raise HTTPException(status_code=403, detail="Document access denied")


# ─────────────────────────────────────────────────────────────────────────────
# 3. FastAPI Dependency Builders
# ─────────────────────────────────────────────────────────────────────────────

def require_case_access(required_action: str = "case.view"):
    """FastAPI path dependency to ensure user has access to case_id."""
    async def dependency(case_id: str, current_user: dict = Depends(get_current_user)):
        case = await CaseAccessService.verify_case_access(case_id, current_user, required_action)
        return case
    return dependency
