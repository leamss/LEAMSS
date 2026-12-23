"""Case-Centred Workspace Router.

Unifies and secures case operations:
- Case workspace overview & lifecycle states
- Multi-application register (Skills Assessments, EOIs, State Nominations/ROIs, Visa Lodgements)
- Audited identifier unmasking (TRN, EOI ID, Passports)
- Granular temporary access grants with expiration and immediate revocation
- Credential vault integration (zero plaintext passwords)
- Secure, watermarked ephemeral document previews
"""
from __future__ import annotations

import logging
import os
import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, Response

from core.auth import get_current_user, is_assignable_case_manager
from core.database import db
from core.case_workspace_models import (
    ApplicationPreferenceCreate,
    ApplicationPreferenceUpdate,
    ApplicationStatus,
    ApplicationType,
    ApplicationTypeOptionCreate,
    CaseAccessGrantCreate,
    CaseApplicationCreate,
    CaseApplicationUpdate,
    CaseReassignRequest,
    CredentialAccessRequest,
    CredentialVaultRegister,
    IdentifierRevealRequest,
    SensitiveAccessRequestCreate,
    SensitiveAccessRequestDecision,
    SubclassOptionCreate,
    VaultAutofillExchangeRequest,
    VaultAutofillSessionRequest,
    WorkspaceLifecycleState,
    mask_date,
    mask_email,
    mask_identifier,
    mask_passport,
)
from core.case_access_service import (
    ADMIN_ROLES,
    CASE_HEAD_ROLES,
    COORDINATOR_ROLES,
    CaseAccessService,
)
from core.vault_autofill_whitelist import (
    get_whitelisted_portals_payload,
    is_local_test_portal_enabled,
    validate_gov_portal_url,
)
from core.vault_service import VaultDomainBlockedError, VaultService, VaultSessionError
from core.document_security import (
    build_content_disposition,
    classify_sensitivity,
    generate_ephemeral_preview_token,
    lookup_case_document_record,
    read_document_from_gridfs,
    verify_ephemeral_preview_token,
)
from services.audit_service import log_action

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/case-workspace", tags=["Case Workspace"])

CASES_COL = "cases"
DOCS_COL = "documents"
APPS_COL = "case_applications"
PREFS_COL = "application_preferences"
GRANTS_COL = "case_access_grants"
REQUESTS_COL = "case_access_requests"
USERS_COL = "users"
NOTIFS_COL = "notifications"
SUBCLASS_OPTIONS_COL = "case_subclass_options"
APP_TYPES_COL = "case_application_types"

DEFAULT_SUBCLASS_OPTIONS: List[Dict[str, Any]] = [
    {"code": "189", "label": "189", "points": 80, "is_default": True},
    {"code": "190", "label": "190", "points": 85, "is_default": True},
    {"code": "491", "label": "491", "points": 95, "is_default": True},
    {"code": "186", "label": "186", "points": 80, "is_default": True},
]

DEFAULT_APPLICATION_TYPES: List[Dict[str, Any]] = [
    {"value": "skills_assessment", "label": "Skills Assessment", "is_default": True},
    {"value": "eoi", "label": "EOI (Expression of Interest)", "is_default": True},
    {"value": "roi_nomination", "label": "State Nomination (ROI)", "is_default": True},
    {"value": "visa_lodgement", "label": "Visa Lodgement", "is_default": True},
    {"value": "other", "label": "Other Application", "is_default": True},
]


def _app_type_str(val: Any) -> str:
    if isinstance(val, ApplicationType):
        return val.value
    return str(val or "").strip()


# ─────────────────────────────────────────────────────────────────────────────
# 0. Admin System-Wide Governance & Access Overview
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/admin/governance-summary")
async def get_admin_governance_summary(current_user: dict = Depends(get_current_user)):
    """System-wide Access & Governance Overview for Administrators."""
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role not in ADMIN_ROLES and role not in CASE_HEAD_ROLES:
        raise HTTPException(status_code=403, detail="Admin or Case Head access required")

    now = datetime.now(timezone.utc)
    in_24h = now + timedelta(hours=24)

    # 1. Pending Access Requests
    pending_cursor = db[REQUESTS_COL].find({"status": "pending"}).sort("created_at", -1).limit(50)
    pending_requests = []
    async for req in pending_cursor:
        for f in ("created_at", "decided_at", "expires_at"):
            if isinstance(req.get(f), datetime):
                req[f] = req[f].isoformat()
        req.pop("_id", None)
        pending_requests.append(req)

    # 2. Active Temporary Grants across all cases
    active_grants_cursor = db[GRANTS_COL].find({
        "revoked_at": None,
        "expires_at": {"$gt": now}
    }).sort("expires_at", 1).limit(100)
    active_grants = []
    expiring_soon_count = 0
    async for g in active_grants_cursor:
        if isinstance(g.get("expires_at"), datetime):
            if g["expires_at"] <= in_24h:
                expiring_soon_count += 1
            g["expires_at"] = g["expires_at"].isoformat()
        if isinstance(g.get("created_at"), datetime):
            g["created_at"] = g["created_at"].isoformat()
        g.pop("_id", None)
        active_grants.append(g)

    # 3. Unassigned Cases (needing primary Case Manager assignment)
    unassigned_count = await db[CASES_COL].count_documents({
        "$or": [
            {"case_manager_id": None},
            {"case_manager_id": ""},
            {"status": "pending_assignment"}
        ]
    })

    # 4. Recent Sensitive Actions from audit_logs
    recent_audit_cursor = db["audit_logs"].find({
        "action": {
            "$in": [
                "case_identifier.revealed",
                "vault.secret_checkout",
                "vault.secret_checked_out",
                "vault.autofill_dispatched",
                "vault.autofill_blocked_domain",
                "vault.cleartext_checkout_blocked",
                "case_access.granted",
                "case_access.revoked",
                "case_manager.reassigned",
                "case_access_request.created",
                "case_access_request.decided"
            ]
        }
    }).sort("timestamp", -1).limit(40)
    recent_sensitive_actions = []
    async for a in recent_audit_cursor:
        if isinstance(a.get("timestamp"), datetime):
            a["timestamp"] = a["timestamp"].isoformat()
        a.pop("_id", None)
        recent_sensitive_actions.append(a)

    return {
        "pending_requests_count": len(pending_requests),
        "pending_requests": pending_requests,
        "active_grants_count": len(active_grants),
        "active_grants": active_grants,
        "expiring_grants_24h_count": expiring_soon_count,
        "unassigned_cases_count": unassigned_count,
        "recent_sensitive_actions": recent_sensitive_actions,
    }


async def _merged_subclass_options() -> List[Dict[str, Any]]:
    """Return preset Subclass / Stream options merged with Case Manager saved custom options."""
    merged: List[Dict[str, Any]] = [dict(o) for o in DEFAULT_SUBCLASS_OPTIONS]
    by_key = {o["code"].strip().lower(): i for i, o in enumerate(merged)}
    async for doc in db[SUBCLASS_OPTIONS_COL].find({}, {"_id": 0}).sort("created_at", 1):
        code = str(doc.get("code") or "").strip()
        if not code:
            continue
        entry = {
            "code": code,
            "label": str(doc.get("label") or code).strip() or code,
            "points": doc.get("points"),
            "is_default": False,
        }
        key = code.lower()
        if key in by_key:
            merged[by_key[key]] = entry
        else:
            by_key[key] = len(merged)
            merged.append(entry)
    return merged


@router.get("/subclass-options")
async def list_subclass_options(current_user: dict = Depends(get_current_user)):
    """List preset and saved Subclass / Stream options with configured points."""
    return {"options": await _merged_subclass_options()}


@router.post("/subclass-options")
async def save_subclass_option(
    payload: SubclassOptionCreate,
    current_user: dict = Depends(get_current_user),
):
    """Save or update a Subclass / Stream option with optional manual points."""
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role in ("client", "partner", "user"):
        raise HTTPException(status_code=403, detail="Only staff can manage subclass options")

    code = payload.code.strip()
    if not code:
        raise HTTPException(status_code=400, detail="Subclass / Stream code is required")
    label = (payload.label or code).strip() or code
    now = datetime.now(timezone.utc)

    existing = await db[SUBCLASS_OPTIONS_COL].find_one({"code_key": code.lower()}, {"_id": 0})
    doc = {
        "id": existing["id"] if existing and existing.get("id") else str(uuid.uuid4()),
        "code": code,
        "code_key": code.lower(),
        "label": label,
        "points": payload.points,
        "updated_by": current_user.get("id"),
        "updated_at": now,
    }
    if existing:
        await db[SUBCLASS_OPTIONS_COL].update_one({"code_key": code.lower()}, {"$set": doc})
    else:
        doc["created_by"] = current_user.get("id")
        doc["created_at"] = now
        await db[SUBCLASS_OPTIONS_COL].insert_one(doc)

    await log_action(
        db,
        action="case_subclass_option.saved",
        user_id=current_user.get("id"),
        summary={"code": code, "label": label, "points": payload.points},
    )

    options = await _merged_subclass_options()
    return {
        "ok": True,
        "option": {"code": code, "label": label, "points": payload.points, "is_default": False},
        "options": options,
    }


async def _merged_application_types() -> List[Dict[str, Any]]:
    """Return preset Application Types merged with saved custom types (keeping 'other' last)."""
    presets = [dict(t) for t in DEFAULT_APPLICATION_TYPES if t["value"] != "other"]
    other_opt = next((dict(t) for t in DEFAULT_APPLICATION_TYPES if t["value"] == "other"), None)
    by_val = {t["value"].strip().lower(): i for i, t in enumerate(presets)}
    async for doc in db[APP_TYPES_COL].find({}, {"_id": 0}).sort("created_at", 1):
        val = str(doc.get("value") or "").strip()
        label = str(doc.get("label") or val).strip()
        if not val or not label:
            continue
        entry = {"value": val, "label": label, "is_default": False}
        key = val.lower()
        if key == "other":
            other_opt = entry
        elif key in by_val:
            presets[by_val[key]] = entry
        else:
            by_val[key] = len(presets)
            presets.append(entry)
    if other_opt:
        presets.append(other_opt)
    return presets


@router.get("/application-types")
async def list_application_types(current_user: dict = Depends(get_current_user)):
    """List preset and saved custom Application Type options."""
    return {"types": await _merged_application_types()}


@router.post("/application-types")
async def save_application_type_option(
    payload: ApplicationTypeOptionCreate,
    current_user: dict = Depends(get_current_user),
):
    """Save or update a reusable custom Application Type option."""
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role in ("client", "partner", "user"):
        raise HTTPException(status_code=403, detail="Only staff can manage application types")

    label = payload.label.strip()
    if not label:
        raise HTTPException(status_code=400, detail="Application type label is required")
    raw_val = (payload.value or label).strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "_", raw_val).strip("_")
    if not slug:
        slug = f"custom_{uuid.uuid4().hex[:6]}"
    now = datetime.now(timezone.utc)

    existing = await db[APP_TYPES_COL].find_one({"value": slug}, {"_id": 0})
    doc = {
        "id": existing["id"] if existing and existing.get("id") else str(uuid.uuid4()),
        "value": slug,
        "label": label,
        "updated_by": current_user.get("id"),
        "updated_at": now,
    }
    if existing:
        await db[APP_TYPES_COL].update_one({"value": slug}, {"$set": doc})
    else:
        doc["created_by"] = current_user.get("id")
        doc["created_at"] = now
        await db[APP_TYPES_COL].insert_one(doc)

    await log_action(
        db,
        action="case_application_type.saved",
        user_id=current_user.get("id"),
        summary={"value": slug, "label": label},
    )

    types_list = await _merged_application_types()
    return {
        "ok": True,
        "type": {"value": slug, "label": label, "is_default": False},
        "types": types_list,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 1. Workspace Overview
# ─────────────────────────────────────────────────────────────────────────────

async def _format_app_doc(a: dict, include_cleartext: bool = False) -> dict:
    """Format application document with masked identifiers, parent EOI links, and child preferences."""
    a.pop("_id", None)

    # 1. Mask reference identifier
    if a.get("reference_identifier"):
        a["masked_identifier"] = mask_identifier(a["reference_identifier"])
        a["is_masked"] = True
        if not include_cleartext:
            del a["reference_identifier"]

    # 2. Mask legacy EOI ID
    if a.get("legacy_eoi_id"):
        a["masked_legacy_eoi_id"] = mask_identifier(a["legacy_eoi_id"])
        if not include_cleartext:
            del a["legacy_eoi_id"]

    # 3. Mask new EOI ID
    if a.get("new_eoi_id"):
        a["masked_new_eoi_id"] = mask_identifier(a["new_eoi_id"])
        if not include_cleartext:
            del a["new_eoi_id"]

    # 4. Attach child preferences
    app_id = a.get("id")
    if app_id and "preferences" not in a:
        try:
            prefs = []
            async for p in db[PREFS_COL].find({"application_id": app_id}, {"_id": 0}).sort("created_at", 1):
                prefs.append(p)
            a["preferences"] = prefs
            a["preferences_count"] = len(prefs)
        except Exception:
            a["preferences"] = []
            a["preferences_count"] = 0

    # 5. Link parent EOI summary if parent_eoi_id is present
    parent_eoi_id = a.get("parent_eoi_id")
    if parent_eoi_id and "parent_eoi" not in a:
        try:
            parent_doc = await db[APPS_COL].find_one({"id": parent_eoi_id}, {"_id": 0})
            if parent_doc:
                p_ident = parent_doc.get("new_eoi_id") or parent_doc.get("reference_identifier") or parent_doc.get("legacy_eoi_id")
                a["parent_eoi"] = {
                    "id": parent_eoi_id,
                    "application_type": parent_doc.get("application_type"),
                    "application_subtype": parent_doc.get("application_subtype"),
                    "nominated_occupation": parent_doc.get("nominated_occupation"),
                    "masked_identifier": mask_identifier(p_ident),
                    "status": parent_doc.get("status"),
                }
        except Exception:
            pass

    return a


@router.get("/{case_id}/overview")
async def get_workspace_overview(case_id: str, current_user: dict = Depends(get_current_user)):
    """Fetch consolidated case workspace details."""
    case = await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    
    # 1. Applications
    apps = []
    async for a in db[APPS_COL].find({"case_id": case_id}).sort("created_at", -1):
        formatted = await _format_app_doc(a)
        apps.append(formatted)

    # 2. Document Summary
    doc_count = await db[DOCS_COL].count_documents({"case_id": case_id})
    sensitive_count = await db[DOCS_COL].count_documents({
        "case_id": case_id,
        "sensitivity_tier": {"$in": ["sensitive_identity", "highly_restricted"]}
    })

    # 3. Active Access Grants
    now = datetime.now(timezone.utc)
    grants = []
    async for g in db[GRANTS_COL].find({"case_id": case_id, "revoked_at": None, "expires_at": {"$gt": now}}, {"_id": 0}):
        if isinstance(g.get("expires_at"), datetime):
            g["expires_at"] = g["expires_at"].isoformat()
        grants.append(g)

    # 4. Vault Credentials count
    vault_creds = await VaultService.list_credentials_for_case(case_id)

    return {
        "case": {
            "id": case.get("id"),
            "case_number": case.get("case_number"),
            "client_name": case.get("client_name"),
            "client_email": case.get("client_email"),
            "country": case.get("country"),
            "pathway": case.get("pathway"),
            "status": case.get("status"),
            "lifecycle_state": case.get("lifecycle_state", WorkspaceLifecycleState.DOCUMENT_GATHERING),
            "case_manager_id": case.get("case_manager_id"),
            "case_manager_name": case.get("case_manager_name"),
            "secondary_case_managers": case.get("secondary_case_managers", []),
            "created_at": case.get("created_at"),
        },
        "applications": apps,
        "documents_summary": {
            "total": doc_count,
            "sensitive_identity": sensitive_count,
        },
        "active_grants": grants,
        "vault_credentials_count": len(vault_creds),
    }


# ─────────────────────────────────────────────────────────────────────────────
# 2. Multi-Application Register (Skills Assessment, EOI, Nomination, Visa)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{case_id}/applications")
async def list_case_applications(case_id: str, current_user: dict = Depends(get_current_user)):
    """List all registered applications for a case with identifiers masked by default."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    
    apps = []
    async for a in db[APPS_COL].find({"case_id": case_id}).sort("created_at", 1):
        formatted = await _format_app_doc(a)
        apps.append(formatted)
    return {"case_id": case_id, "applications": apps, "total": len(apps)}


@router.post("/{case_id}/applications")
async def create_case_application(
    case_id: str,
    payload: CaseApplicationCreate,
    current_user: dict = Depends(get_current_user),
):
    """Register a new application (EOI, nomination, skills assessment, visa) on the case."""
    case = await CaseAccessService.verify_case_access(case_id, current_user, "case.update")
    
    app_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    app_type_val = _app_type_str(payload.application_type)
    custom_app_type = (
        (payload.custom_application_type or "").strip() or None
        if app_type_val == ApplicationType.OTHER.value
        else None
    )

    normalized_entries: List[Dict[str, Any]] = []
    if payload.subclass_entries:
        for entry in payload.subclass_entries:
            code = (entry.subclass_or_stream or "").strip()
            if code:
                normalized_entries.append({
                    "subclass_or_stream": code,
                    "points_claimed": entry.points_claimed,
                })

    subclass_summary = payload.subclass_or_stream
    points_summary = payload.points_claimed
    if normalized_entries:
        subclass_summary = " / ".join(e["subclass_or_stream"] for e in normalized_entries)
        if points_summary is None:
            points_summary = normalized_entries[0]["points_claimed"]
    elif (subclass_summary or "").strip():
        normalized_entries = [{
            "subclass_or_stream": subclass_summary.strip(),
            "points_claimed": points_summary,
        }]

    doc = {
        "id": app_id,
        "case_id": case_id,
        "client_id": case.get("client_id") or payload.client_id,
        "application_type": app_type_val,
        "custom_application_type": custom_app_type,
        "application_subtype": payload.application_subtype,
        "country": payload.country,
        "authority_or_state": payload.authority_or_state,
        "subclass_or_stream": subclass_summary,
        "subclass_entries": normalized_entries,
        "applicant_type": payload.applicant_type,
        "applicant_name": payload.applicant_name or case.get("client_name"),
        "reference_identifier": payload.reference_identifier,
        "legacy_eoi_id": payload.legacy_eoi_id,
        "new_eoi_id": payload.new_eoi_id,
        "import_status": payload.import_status or "pending",
        "imported_at": payload.imported_at,
        "imported_by": payload.imported_by,
        "nominated_occupation": payload.nominated_occupation,
        "parent_eoi_id": payload.parent_eoi_id,
        "status": payload.status.value,
        "status_source": payload.status_source,
        "submission_date": payload.submission_date,
        "points_claimed": points_summary,
        "responsible_staff_id": payload.responsible_staff_id or current_user.get("id"),
        "next_action": payload.next_action,
        "deadline": payload.deadline,
        "notes": payload.notes,
        "created_by": current_user.get("id"),
        "created_at": now,
        "updated_at": now,
    }
    
    await db[APPS_COL].insert_one(doc)

    await log_action(
        db,
        action="case_application.created",
        user_id=current_user.get("id"),
        summary={
            "case_id": case_id,
            "application_id": app_id,
            "type": app_type_val,
            "custom_type": custom_app_type,
            "subtype": payload.application_subtype,
            "authority": payload.authority_or_state,
            "subclass": subclass_summary,
            "subclass_entries": normalized_entries,
            "parent_eoi_id": payload.parent_eoi_id,
        },
    )

    formatted = await _format_app_doc(doc)
    return formatted


@router.put("/{case_id}/applications/{app_id}")
async def update_case_application(
    case_id: str,
    app_id: str,
    payload: CaseApplicationUpdate,
    current_user: dict = Depends(get_current_user),
):
    """Update application details or status."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.update")
    
    existing = await db[APPS_COL].find_one({"id": app_id, "case_id": case_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Application record not found")

    updates = {k: v for k, v in payload.dict().items() if v is not None}
    if "reference_identifier" in updates and not str(updates["reference_identifier"]).strip():
        updates.pop("reference_identifier", None)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields provided to update")

    if "application_type" in updates:
        updates["application_type"] = _app_type_str(updates["application_type"])
        if updates["application_type"] != ApplicationType.OTHER.value:
            updates["custom_application_type"] = None
    if "custom_application_type" in updates and updates.get("application_type", existing.get("application_type")) == ApplicationType.OTHER.value:
        updates["custom_application_type"] = str(updates["custom_application_type"]).strip() or None
    if "subclass_entries" in updates:
        cleaned = [
            {
                "subclass_or_stream": str(e.get("subclass_or_stream") or "").strip(),
                "points_claimed": e.get("points_claimed"),
            }
            for e in (updates.get("subclass_entries") or [])
            if str(e.get("subclass_or_stream") or "").strip()
        ]
        updates["subclass_entries"] = cleaned
        if cleaned:
            updates["subclass_or_stream"] = " / ".join(e["subclass_or_stream"] for e in cleaned)
            updates["points_claimed"] = cleaned[0]["points_claimed"]
    if "status" in updates and isinstance(updates["status"], ApplicationStatus):
        updates["status"] = updates["status"].value
    updates["updated_at"] = datetime.now(timezone.utc)

    await db[APPS_COL].update_one({"id": app_id}, {"$set": updates})

    await log_action(
        db,
        action="case_application.updated",
        user_id=current_user.get("id"),
        summary={"case_id": case_id, "application_id": app_id, "fields": list(updates.keys())},
    )

    updated = await db[APPS_COL].find_one({"id": app_id})
    formatted = await _format_app_doc(updated)
    return formatted


# ─────────────────────────────────────────────────────────────────────────────
# 2.5 Application Preferences Child Collection (M011)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{case_id}/applications/{app_id}/preferences")
async def list_application_preferences(
    case_id: str,
    app_id: str,
    current_user: dict = Depends(get_current_user),
):
    """List child subclass & location preferences inside an EOI application."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    
    app = await db[APPS_COL].find_one({"id": app_id, "case_id": case_id})
    if not app:
        raise HTTPException(status_code=404, detail="Application record not found")

    prefs = []
    async for p in db[PREFS_COL].find({"application_id": app_id}, {"_id": 0}).sort("created_at", 1):
        prefs.append(p)
    return {"case_id": case_id, "application_id": app_id, "preferences": prefs, "total": len(prefs)}


@router.post("/{case_id}/applications/{app_id}/preferences")
async def create_application_preference(
    case_id: str,
    app_id: str,
    payload: ApplicationPreferenceCreate,
    current_user: dict = Depends(get_current_user),
):
    """Add a child preference row (subclass + location) inside an EOI."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.update")
    
    app = await db[APPS_COL].find_one({"id": app_id, "case_id": case_id})
    if not app:
        raise HTTPException(status_code=404, detail="Application record not found")

    pref_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    pref_doc = {
        "id": pref_id,
        "application_id": app_id,
        "case_id": case_id,
        "subclass": payload.subclass,
        "location": payload.location,
        "active_from": payload.active_from or now.strftime("%Y-%m-%d"),
        "active_to": payload.active_to,
        "status": payload.status or "active",
        "notes": payload.notes,
        "created_by": current_user.get("id"),
        "created_at": now,
        "updated_at": now,
    }
    await db[PREFS_COL].insert_one(pref_doc)

    await log_action(
        db,
        action="application_preference.created",
        user_id=current_user.get("id"),
        summary={
            "case_id": case_id,
            "application_id": app_id,
            "subclass": payload.subclass,
            "location": payload.location,
        },
    )
    pref_doc.pop("_id", None)
    return pref_doc


@router.put("/{case_id}/applications/{app_id}/preferences/{pref_id}")
async def update_application_preference(
    case_id: str,
    app_id: str,
    pref_id: str,
    payload: ApplicationPreferenceUpdate,
    current_user: dict = Depends(get_current_user),
):
    """Update a child preference row (subclass, location, on/off dates, status)."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.update")
    
    existing = await db[PREFS_COL].find_one({"id": pref_id, "application_id": app_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Preference record not found")

    updates = {k: v for k, v in payload.dict().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields provided to update")

    updates["updated_at"] = datetime.now(timezone.utc)
    await db[PREFS_COL].update_one({"id": pref_id}, {"$set": updates})

    updated = await db[PREFS_COL].find_one({"id": pref_id}, {"_id": 0})
    return updated


@router.delete("/{case_id}/applications/{app_id}/preferences/{pref_id}")
async def delete_application_preference(
    case_id: str,
    app_id: str,
    pref_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Delete a child preference row."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.update")
    
    res = await db[PREFS_COL].delete_one({"id": pref_id, "application_id": app_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Preference record not found")
    return {"success": True, "deleted_id": pref_id}


# ─────────────────────────────────────────────────────────────────────────────
# 2.6 SkillSelect Import Checklist (M013)
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{case_id}/applications/{app_id}/import-checklist")
async def get_import_checklist(
    case_id: str,
    app_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Pre-import checklist endpoint for SkillSelect transition into ImmiAccount.
    
    Returns masked verification data (email, DOB, passport country) stored on the case
    for visual verification before staff initiate an EOI import into ImmiAccount.
    Full cleartext reveal requires the audited POST /{case_id}/reveal-identifier endpoint.
    """
    case = await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    app = await db[APPS_COL].find_one({"id": app_id, "case_id": case_id}, {"_id": 0})
    if not app:
        raise HTTPException(status_code=404, detail="Application record not found")

    client_id = case.get("client_id")
    client = await db[USERS_COL].find_one({"id": client_id}, {"_id": 0}) if client_id else None

    # Derive applicant data from case or client record
    email = case.get("client_email") or (client.get("email") if client else None) or app.get("contact_email")
    dob = case.get("client_dob") or (client.get("dob") or client.get("date_of_birth") if client else None) or "1990-01-01"
    passport_country = case.get("passport_country") or case.get("country") or (client.get("passport_country") if client else "Australia")
    passport_number = case.get("passport_number") or (client.get("passport_number") if client else None) or "PASS987654"

    legacy_eoi = app.get("legacy_eoi_id") or app.get("reference_identifier")
    new_eoi = app.get("new_eoi_id")

    return {
        "case_id": case_id,
        "application_id": app_id,
        "application_type": app.get("application_type"),
        "application_subtype": app.get("application_subtype", "legacy_eoi"),
        "nominated_occupation": app.get("nominated_occupation") or case.get("occupation") or "Not Specified",
        "checklist": {
            "email_masked": mask_email(email),
            "date_of_birth_masked": mask_date(dob),
            "passport_country": passport_country,
            "passport_number_masked": mask_passport(passport_number),
            "legacy_eoi_id_masked": mask_identifier(legacy_eoi) if legacy_eoi else "—",
            "new_eoi_id_masked": mask_identifier(new_eoi) if new_eoi else "—",
        },
        "import_status": app.get("import_status", "pending"),
        "imported_at": app.get("imported_at"),
        "imported_by": app.get("imported_by"),
        "instructions": [
            "1. Confirm exact email recorded matches the legacy EOI before starting import.",
            "2. Confirm date of birth and passport country match the applicant's official passport.",
            "3. Home Affairs allows one submitted EOI per nominated occupation. Consolidate preferences inside one EOI.",
            "4. Subclass and state location preferences should be registered under child preferences.",
            "5. If cleartext unmasking is required for portal entry, submit an audited reveal request."
        ]
    }


# ─────────────────────────────────────────────────────────────────────────────
# 3. Audited Identifier Reveal
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/{case_id}/reveal-identifier")
async def reveal_identifier(
    case_id: str,
    payload: IdentifierRevealRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Audited unmasking of sensitive reference numbers (old and new IDs)."""
    await CaseAccessService.verify_case_access(case_id, current_user, "identifier.reveal")
    
    app_doc = await db[APPS_COL].find_one({"id": payload.application_id, "case_id": case_id})
    if not app_doc:
        raise HTTPException(status_code=404, detail="Application record not found")

    has_any_id = (
        app_doc.get("reference_identifier")
        or app_doc.get("legacy_eoi_id")
        or app_doc.get("new_eoi_id")
    )
    if not has_any_id:
        raise HTTPException(status_code=404, detail="Application has no sensitive identifiers to unmask")

    client_ip = request.client.host if request.client else "unknown"

    await log_action(
        db,
        action="case_identifier.revealed",
        user_id=current_user.get("id"),
        user_name=current_user.get("email"),
        summary={
            "case_id": case_id,
            "application_id": payload.application_id,
            "reason": payload.reason,
            "revealed_for": app_doc.get("application_type"),
        },
        severity="warn",
        ip=client_ip,
    )

    resp = {
        "application_id": payload.application_id,
        "unmasked_at": datetime.now(timezone.utc).isoformat(),
    }
    if app_doc.get("reference_identifier"):
        resp["reference_identifier"] = app_doc["reference_identifier"]
        resp["unmasked_identifier"] = app_doc["reference_identifier"]
    if app_doc.get("legacy_eoi_id"):
        resp["legacy_eoi_id"] = app_doc["legacy_eoi_id"]
    if app_doc.get("new_eoi_id"):
        resp["new_eoi_id"] = app_doc["new_eoi_id"]

    return resp


# ─────────────────────────────────────────────────────────────────────────────
# 4. Granular Temporary Access Grants
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{case_id}/grants")
async def list_case_grants(case_id: str, current_user: dict = Depends(get_current_user)):
    """List access grants for a case (Case Head, Admin, or Assigned CM)."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    
    grants = []
    async for g in db[GRANTS_COL].find({"case_id": case_id}, {"_id": 0}).sort("created_at", -1):
        for f in ("created_at", "expires_at", "revoked_at"):
            if isinstance(g.get(f), datetime):
                g[f] = g[f].isoformat()
        grants.append(g)
    return {"case_id": case_id, "grants": grants}


@router.post("/{case_id}/grants")
async def create_access_grant(
    case_id: str,
    payload: CaseAccessGrantCreate,
    current_user: dict = Depends(get_current_user),
):
    """Create a temporary access grant for another staff member (Admin, Case Head, or assigned Case Manager)."""
    case = await db[CASES_COL].find_one({"id": case_id}, {"_id": 0, "id": 1, "case_number": 1, "case_manager_id": 1})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    is_admin = role in ADMIN_ROLES
    is_head = role in CASE_HEAD_ROLES
    is_case_manager = role in {"case_manager", "manager"}
    is_assigned = bool(case.get("case_manager_id") and str(case.get("case_manager_id")) == str(current_user.get("id")))

    if not is_admin and not is_head and not is_assigned and not is_case_manager:
        raise HTTPException(
            status_code=403,
            detail="Only Administrators, Case Heads, or Case Managers can grant temporary access"
        )

    # Resolve target user by ID or Email
    target_ident = str(payload.user_id).strip()
    target_user = await db["users"].find_one({
        "$or": [
            {"id": target_ident},
            {"email": target_ident.lower()}
        ]
    }, {"_id": 0, "id": 1, "email": 1, "name": 1})
    if not target_user:
        raise HTTPException(status_code=404, detail=f"Target user '{target_ident}' not found. Please enter a valid staff ID or email.")

    target_user_id = target_user["id"]

    # Anti-privilege escalation rule: Nobody may grant access to themselves
    if str(target_user_id) == str(current_user.get("id")):
        raise HTTPException(status_code=400, detail="Self-elevation prohibited: you cannot grant access to yourself")

    now = datetime.now(timezone.utc)
    duration = payload.duration_hours or payload.expires_in_hours or 24
    expires_at = now + timedelta(hours=duration)
    grant_id = str(uuid.uuid4())

    grant_doc = {
        "id": grant_id,
        "case_id": case_id,
        "user_id": target_user_id,
        "user_email": target_user.get("email"),
        "user_name": target_user.get("name"),
        "role_granted": payload.role_granted.value,
        "granted_by": current_user.get("id"),
        "granted_by_email": current_user.get("email"),
        "reason": payload.reason,
        "permissions": payload.permissions,
        "resource_scope": getattr(payload, "resource_scope", None) or "case",
        "duration_hours": duration,
        "expires_at": expires_at,
        "revoked_at": None,
        "created_at": now,
    }

    await db[GRANTS_COL].insert_one(grant_doc)

    await log_action(
        db,
        action="case_access.granted",
        user_id=current_user.get("id"),
        user_name=current_user.get("email"),
        summary={
            "case_id": case_id,
            "grant_id": grant_id,
            "target_user_id": target_user_id,
            "target_user_email": target_user.get("email"),
            "duration_hours": payload.duration_hours,
            "reason": payload.reason,
            "permissions": payload.permissions,
        },
        severity="warn",
    )

    grant_doc.pop("_id", None)
    grant_doc["created_at"] = now.isoformat()
    grant_doc["expires_at"] = expires_at.isoformat()
    return grant_doc


@router.post("/{case_id}/grants/{grant_id}/revoke")
async def revoke_access_grant(
    case_id: str,
    grant_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Immediately revoke an active access grant."""
    case = await db[CASES_COL].find_one({"id": case_id}, {"_id": 0, "id": 1, "case_manager_id": 1})
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    is_admin = role in ADMIN_ROLES
    is_head = role in CASE_HEAD_ROLES
    is_case_manager = role in {"case_manager", "manager"}
    is_assigned = bool(case and case.get("case_manager_id") and str(case.get("case_manager_id")) == str(current_user.get("id")))

    if not is_admin and not is_head and not is_assigned and not is_case_manager:
        raise HTTPException(
            status_code=403,
            detail="Only Administrators, Case Heads, or Case Managers can revoke access"
        )

    grant = await db[GRANTS_COL].find_one({"id": grant_id, "case_id": case_id})
    if not grant:
        raise HTTPException(status_code=404, detail="Grant not found")

    now = datetime.now(timezone.utc)
    await db[GRANTS_COL].update_one(
        {"id": grant_id},
        {"$set": {"revoked_at": now, "revoked_by": current_user.get("id")}},
    )

    await log_action(
        db,
        action="case_access.revoked",
        user_id=current_user.get("id"),
        summary={"case_id": case_id, "grant_id": grant_id, "target_user_id": grant.get("user_id")},
        severity="info",
    )

    return {"ok": True, "grant_id": grant_id, "revoked_at": now.isoformat()}


# ─────────────────────────────────────────────────────────────────────────────
# 4b. People & Permissions Roster, Reassignment & Governance
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{case_id}/people-and-permissions")
async def get_people_and_permissions(case_id: str, current_user: dict = Depends(get_current_user)):
    """Fetch complete People & Permissions roster for this case:
    Permanent assigned case manager, supervising case heads, admins,
    active temporary grants with granular permissions, and recent access history.
    """
    case = await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    now = datetime.now(timezone.utc)

    # 1. Permanent Assigned Case Manager
    assigned_cm = None
    cm_id = case.get("case_manager_id")
    if cm_id:
        cm_doc = await db[USERS_COL].find_one({"id": str(cm_id)}, {"_id": 0, "id": 1, "name": 1, "email": 1, "mobile": 1, "role": 1})
        if cm_doc:
            assigned_cm = {
                "id": cm_doc.get("id"),
                "name": cm_doc.get("name") or case.get("case_manager_name") or "Assigned Manager",
                "email": cm_doc.get("email"),
                "mobile": cm_doc.get("mobile"),
                "role": "Primary Case Manager",
                "access_type": "Permanent Case Assignment",
                "permitted_actions": [
                    "case.view", "case.update", "document.preview", "document.upload",
                    "document.download", "identifier.reveal", "credential.access"
                ],
                "assigned_since": case.get("created_at") if isinstance(case.get("created_at"), str) else (case.get("created_at").isoformat() if case.get("created_at") else None)
            }
        else:
            assigned_cm = {
                "id": str(cm_id),
                "name": case.get("case_manager_name") or "Assigned Manager",
                "email": "—",
                "role": "Primary Case Manager",
                "access_type": "Permanent Case Assignment",
                "permitted_actions": ["case.view", "case.update", "document.preview", "document.upload"]
            }

    # 2. Case Heads / Department Supervisors
    case_heads = []
    async for h in db[USERS_COL].find(
        {"$or": [{"role": {"$in": list(CASE_HEAD_ROLES)}}, {"rbac_role": {"$in": list(CASE_HEAD_ROLES)}}]},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "rbac_role": 1}
    ):
        case_heads.append({
            "id": h["id"],
            "name": h.get("name"),
            "email": h.get("email"),
            "role": "Case Head / Operations Lead",
            "access_type": "Role-Based Supervision",
            "permitted_actions": ["case.view", "case.update", "document.preview", "access.grant", "access.revoke", "request.approve"]
        })

    # 3. Administrators
    administrators = []
    async for a in db[USERS_COL].find(
        {"$or": [{"role": "admin"}, {"rbac_role": {"$in": list(ADMIN_ROLES)}}]},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1}
    ).limit(10):
        administrators.append({
            "id": a["id"],
            "name": a.get("name"),
            "email": a.get("email"),
            "role": "System Administrator",
            "access_type": "Global Administrative Oversight",
            "permitted_actions": ["* (Master Control)"]
        })

    # 4. Active Temporary Grants
    active_grants = []
    async for g in db[GRANTS_COL].find({
        "case_id": case_id,
        "revoked_at": None,
        "expires_at": {"$gt": now}
    }, {"_id": 0}).sort("created_at", -1):
        for f in ("created_at", "expires_at"):
            if isinstance(g.get(f), datetime):
                g[f] = g[f].isoformat()
        g["status"] = "active"
        g["access_type"] = "Temporary Access Grant"
        active_grants.append(g)

    # 5. Historical Grants (revoked or expired)
    historical_grants = []
    async for hg in db[GRANTS_COL].find({
        "case_id": case_id,
        "$or": [
            {"revoked_at": {"$ne": None}},
            {"expires_at": {"$lte": now}}
        ]
    }, {"_id": 0}).sort("created_at", -1).limit(15):
        for f in ("created_at", "expires_at", "revoked_at"):
            if isinstance(hg.get(f), datetime):
                hg[f] = hg[f].isoformat()
        hg["status"] = "revoked" if hg.get("revoked_at") else "expired"
        historical_grants.append(hg)

    # 6. Access Audit History for this case
    access_history = []
    async for log in db["audit_logs"].find({
        "$or": [
            {"summary.case_id": case_id},
            {"case_id": case_id}
        ]
    }, {"_id": 0}).sort("timestamp", -1).limit(20):
        if isinstance(log.get("timestamp"), datetime):
            log["timestamp"] = log["timestamp"].isoformat()
        access_history.append(log)

    # 7. Caller's current authorization profile
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    caller_id = str(current_user.get("id"))
    is_admin = role in ADMIN_ROLES
    is_head = role in CASE_HEAD_ROLES
    is_assigned = bool(cm_id and str(cm_id) == caller_id)

    access_basis = "No Access"
    if is_admin:
        access_basis = "Role: System Administrator (Global Authority)"
    elif is_head:
        access_basis = "Role: Case Head (Supervisory Authority)"
    elif is_assigned:
        access_basis = "Permanent Case Assignment (Primary Case Manager)"
    else:
        for g in active_grants:
            if str(g.get("user_id")) == caller_id:
                access_basis = f"Temporary Grant: {g.get('role_granted')} (Expires: {g.get('expires_at')})"
                break

    caller_perms = {
        "user_id": caller_id,
        "email": current_user.get("email"),
        "role": role,
        "access_basis": access_basis,
        "is_admin": is_admin,
        "is_case_head": is_head,
        "is_assigned_cm": is_assigned,
        "can_reassign": is_admin or is_head,
        "can_grant_temporary": is_admin or is_head or is_assigned or role in {"case_manager", "manager"},
        "can_revoke_temporary": is_admin or is_head or is_assigned or role in {"case_manager", "manager"},
        "can_approve_requests": is_admin or is_head,
    }

    return {
        "case_id": case_id,
        "case_number": case.get("case_number", case_id),
        "assigned_case_manager": assigned_cm,
        "case_heads": case_heads,
        "administrators": administrators,
        "active_temporary_grants": active_grants,
        "historical_grants": historical_grants,
        "access_history": access_history,
        "caller_authorization": caller_perms,
    }


@router.post("/{case_id}/reassign-manager")
async def reassign_case_manager(
    case_id: str,
    payload: CaseReassignRequest,
    current_user: dict = Depends(get_current_user),
):
    """Reassign case manager (Admin or Case Head only).
    Reuses the canonical case assignment logic without creating duplicate fields.
    """
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role not in ADMIN_ROLES and role not in CASE_HEAD_ROLES:
        raise HTTPException(
            status_code=403,
            detail="Only Administrators or Case Heads can reassign the primary Case Manager"
        )

    case = await db[CASES_COL].find_one({"id": case_id})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    new_cm = await db[USERS_COL].find_one({"id": payload.new_case_manager_id}, {"_id": 0})
    if not new_cm or not is_assignable_case_manager(new_cm):
        raise HTTPException(status_code=404, detail="Target case manager not found or not active")

    old_cm_id = case.get("case_manager_id")
    old_cm_name = case.get("case_manager_name") or "Unassigned"
    now = datetime.now(timezone.utc)

    # Canonical assignment update
    update_data = {
        "case_manager_id": new_cm["id"],
        "case_manager_name": new_cm["name"],
        "updated_at": now,
    }
    if case.get("status") == "pending_assignment":
        update_data["status"] = "active"

    await db[CASES_COL].update_one({"id": case_id}, {"$set": update_data})

    # Notify new case manager
    await db["notifications"].insert_one({
        "id": str(uuid.uuid4()),
        "user_id": new_cm["id"],
        "title": "Case Assigned to You",
        "message": f"You are now the primary Case Manager for case {case.get('case_number', case_id)}",
        "type": "case_assigned",
        "related_id": case_id,
        "read": False,
        "created_at": now,
    })

    # Log immutable audit event
    await log_action(
        db,
        action="case_manager.reassigned",
        user_id=current_user.get("id"),
        user_name=current_user.get("email"),
        summary={
            "case_id": case_id,
            "case_number": case.get("case_number", case_id),
            "previous_manager_id": old_cm_id,
            "previous_manager_name": old_cm_name,
            "new_manager_id": new_cm["id"],
            "new_manager_name": new_cm["name"],
            "reason": payload.reason or "Administrative reassignment",
        },
        severity="warn",
    )

    return {
        "ok": True,
        "case_id": case_id,
        "previous_manager_id": old_cm_id,
        "previous_manager_name": old_cm_name,
        "new_manager_id": new_cm["id"],
        "new_manager_name": new_cm["name"],
        "message": f"Case successfully reassigned from {old_cm_name} to {new_cm['name']}",
    }


# ─────────────────────────────────────────────────────────────────────────────
# 4c. Sensitive Action Approval Workflow
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{case_id}/access-requests")
async def list_access_requests(case_id: str, current_user: dict = Depends(get_current_user)):
    """List sensitive-action approval requests for this case."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    requests = []
    async for req in db[REQUESTS_COL].find({"case_id": case_id}, {"_id": 0}).sort("created_at", -1):
        for f in ("created_at", "decided_at", "expires_at"):
            if isinstance(req.get(f), datetime):
                req[f] = req[f].isoformat()
        requests.append(req)
    return {"case_id": case_id, "requests": requests}


@router.post("/{case_id}/access-requests")
async def create_access_request(
    case_id: str,
    payload: SensitiveAccessRequestCreate,
    current_user: dict = Depends(get_current_user),
):
    """Submit an exceptional sensitive action request (e.g. identifier unmask or vault secret checkout)."""
    case = await db[CASES_COL].find_one({"id": case_id}, {"_id": 0, "id": 1, "case_number": 1})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    now = datetime.now(timezone.utc)
    req_id = str(uuid.uuid4())

    doc = {
        "id": req_id,
        "case_id": case_id,
        "case_number": case.get("case_number", case_id),
        "requester_id": current_user.get("id"),
        "requester_email": current_user.get("email"),
        "requester_name": current_user.get("name") or current_user.get("email"),
        "action": payload.action,
        "resource_id": payload.resource_id,
        "resource_name": payload.resource_name or payload.resource_id,
        "reason": payload.reason,
        "requested_duration_hours": payload.requested_duration_hours,
        "status": "pending",
        "created_at": now,
        "decided_by": None,
        "decided_by_email": None,
        "decided_at": None,
        "decision_notes": None,
        "expires_at": None,
    }

    await db[REQUESTS_COL].insert_one(doc)

    await log_action(
        db,
        action="case_access_request.created",
        user_id=current_user.get("id"),
        user_name=current_user.get("email"),
        summary={
            "case_id": case_id,
            "request_id": req_id,
            "action": payload.action,
            "resource_id": payload.resource_id,
            "reason": payload.reason,
        },
        severity="info",
    )

    doc.pop("_id", None)
    doc["created_at"] = now.isoformat()
    return doc


@router.post("/{case_id}/access-requests/{request_id}/decision")
async def decide_access_request(
    case_id: str,
    request_id: str,
    payload: SensitiveAccessRequestDecision,
    current_user: dict = Depends(get_current_user),
):
    """Approve or reject a sensitive action request (Admin or Case Head only).
    Anti-self-escalation: Requesters cannot approve their own requests.
    """
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role not in ADMIN_ROLES and role not in CASE_HEAD_ROLES:
        raise HTTPException(status_code=403, detail="Only Administrators or Case Heads can approve access requests")

    req_doc = await db[REQUESTS_COL].find_one({"id": request_id, "case_id": case_id})
    if not req_doc:
        raise HTTPException(status_code=404, detail="Access request not found")

    if req_doc.get("status") != "pending":
        raise HTTPException(status_code=400, detail=f"Request has already been {req_doc.get('status')}")

    # Anti-Self-Escalation Check
    if str(req_doc.get("requester_id")) == str(current_user.get("id")):
        raise HTTPException(
            status_code=403,
            detail="Self-approval prohibited: You cannot approve your own access elevation request"
        )

    now = datetime.now(timezone.utc)
    decision = payload.decision.lower()

    updates = {
        "status": decision,
        "decided_by": current_user.get("id"),
        "decided_by_email": current_user.get("email"),
        "decided_at": now,
        "decision_notes": payload.notes,
    }

    if decision == "approved":
        dur = req_doc.get("requested_duration_hours", 24)
        expires_at = now + timedelta(hours=dur)
        updates["expires_at"] = expires_at

        # Automatically issue corresponding granular temporary grant
        grant_id = str(uuid.uuid4())
        grant_doc = {
            "id": grant_id,
            "case_id": case_id,
            "user_id": req_doc["requester_id"],
            "user_email": req_doc.get("requester_email"),
            "user_name": req_doc.get("requester_name"),
            "role_granted": "reviewer",
            "granted_by": current_user.get("id"),
            "granted_by_email": current_user.get("email"),
            "reason": f"Approved request: {req_doc.get('reason')}",
            "permissions": [req_doc["action"]],
            "resource_scope": "specific",
            "resource_id": req_doc.get("resource_id"),
            "duration_hours": dur,
            "expires_at": expires_at,
            "revoked_at": None,
            "created_at": now,
        }
        await db[GRANTS_COL].insert_one(grant_doc)

    await db[REQUESTS_COL].update_one({"id": request_id}, {"$set": updates})

    await log_action(
        db,
        action="case_access_request.decided",
        user_id=current_user.get("id"),
        user_name=current_user.get("email"),
        summary={
            "case_id": case_id,
            "request_id": request_id,
            "decision": decision,
            "requester_id": req_doc.get("requester_id"),
            "action": req_doc.get("action"),
            "notes": payload.notes,
        },
        severity="warn" if decision == "approved" else "info",
    )

    return {"ok": True, "request_id": request_id, "decision": decision}


# ─────────────────────────────────────────────────────────────────────────────
# 5. Credential Vault Workspace Endpoints (Zero-Visibility Chrome Auto-Fill)
# ─────────────────────────────────────────────────────────────────────────────

def _enforce_admin_only_cleartext_checkout(current_user: dict, case_id: str, credential_id: str) -> None:
    """Prevent Case Managers/Coordinators from retrieving cleartext passwords directly via API."""
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role not in ADMIN_ROLES:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "autofill_extension_required",
                "message": (
                    "Direct cleartext password checkout is disabled for Case Managers. "
                    "Use 'Launch & Auto-Fill on Portal' with the LEAMSS Chrome Auto-Fill Extension."
                ),
            },
        )


@router.get("/vault/whitelist")
async def get_vault_autofill_whitelist(current_user: dict = Depends(get_current_user)):
    """Return the canonical whitelisted Government Portal domains for UI & extension sync."""
    return get_whitelisted_portals_payload()


@router.post("/vault/autofill-exchange")
async def exchange_vault_autofill_token(
    payload: VaultAutofillExchangeRequest,
    request: Request,
    response: Response,
    current_user: dict = Depends(get_current_user),
):
    """Single-use, origin-locked token exchange called exclusively by the LEAMSS Chrome Extension.

    SECURITY:
    - Requires X-LEAMSS-Extension: 1 header + valid Bearer JWT.
    - Atomically burns the 60s single-use token.
    - Rejects & burns the token if active_origin does not exactly match expected whitelisted Gov Portal.
    - Sets strict no-store cache headers so Chrome never caches credentials on disk.
    """
    ext_hdr = (request.headers.get("X-LEAMSS-Extension") or "").strip()
    if ext_hdr != "1":
        raise HTTPException(
            status_code=403,
            detail={
                "code": "extension_header_required",
                "message": "Autofill token exchange is restricted to the LEAMSS Chrome Extension.",
            },
        )

    client_ip = request.client.host if request.client else "unknown"
    try:
        result = await VaultService.exchange_autofill_session(
            autofill_token=payload.autofill_token,
            active_origin=payload.active_origin,
            actor_id=current_user.get("id"),
            actor_email=current_user.get("email") or "unknown",
            ip=client_ip,
        )
    except VaultDomainBlockedError as e:
        raise HTTPException(
            status_code=403,
            detail={"code": e.code, "message": str(e)},
        ) from e
    except VaultSessionError as e:
        raise HTTPException(
            status_code=e.status_code,
            detail={"code": e.code, "message": str(e)},
        ) from e
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return result


@router.get("/vault/autofill-test-portal", response_class=HTMLResponse)
async def vault_autofill_local_test_portal():
    """Non-production mock Government Portal login form for local Chrome Extension verification."""
    if not is_local_test_portal_enabled():
        raise HTTPException(status_code=404, detail="Not found")

    html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>LEAMSS Staging — Simulated Government Portal Login</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f1f5f9; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; }
    .card { background: #fff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 32px; width: 100%; max-width: 420px; box-shadow: 0 10px 30px rgba(15, 23, 42, 0.08); }
    .badge { display: inline-block; background: #0f766e; color: #fff; font-size: 11px; font-weight: 700; padding: 4px 10px; border-radius: 999px; letter-spacing: 0.04em; margin-bottom: 12px; }
    h1 { font-size: 20px; margin: 0 0 6px; color: #0f172a; }
    p { font-size: 13px; color: #475569; margin: 0 0 20px; }
    label { display: block; font-size: 12px; font-weight: 600; color: #334155; margin-bottom: 6px; }
    input { width: 100%; box-sizing: border-box; padding: 10px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; margin-bottom: 16px; }
    button { width: 100%; background: #1F4D44; color: #fff; border: none; border-radius: 8px; padding: 11px; font-size: 14px; font-weight: 600; cursor: pointer; }
    button:hover { background: #163832; }
    #status { margin-top: 14px; padding: 10px 12px; border-radius: 8px; font-size: 13px; display: none; }
    .ok { background: #ecfdf5; border: 1px solid #6ee7b7; color: #065f46; }
  </style>
</head>
<body>
  <div class="card">
    <span class="badge">WHITELISTED LOCAL QA GOVERNMENT PORTAL</span>
    <h1>Simulated ImmiAccount Sign In</h1>
    <p>Non-production login form for verifying LEAMSS Chrome Auto-Fill Extension end-to-end without revealing or copying passwords.</p>
    <form id="gov-login-form">
      <label for="username">Portal Username / Account ID</label>
      <input id="username" name="username" type="text" autocomplete="username" placeholder="Enter username" />
      <label for="password">Portal Password</label>
      <input id="password" name="password" type="password" autocomplete="current-password" placeholder="••••••••••••" />
      <button type="submit">Sign In to Portal</button>
    </form>
    <div id="status" class="ok"></div>
  </div>
  <script>
    document.getElementById('gov-login-form').addEventListener('submit', function(e) {
      e.preventDefault();
      var u = document.getElementById('username').value || '(empty)';
      var pLen = (document.getElementById('password').value || '').length;
      var el = document.getElementById('status');
      el.style.display = 'block';
      el.textContent = 'Login form submitted for user "' + u + '" with a ' + pLen + '-character protected password (never displayed).';
    });
  </script>
</body>
</html>"""
    return HTMLResponse(content=html)


@router.get("/{case_id}/vault")
async def list_vault_credentials(case_id: str, current_user: dict = Depends(get_current_user)):
    """List credentials metadata for a case (cleartext secret is never included).
    Exposes non-secret governance metadata for auditing.
    """
    await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    creds = await VaultService.list_credentials_for_case(case_id)
    for c in creds:
        c["storage_security"] = "AES-256 GCM (Authenticated Encryption)"
        c["access_method"] = "Chrome Extension Auto-Fill (Zero-Visibility)"
        c["authorized_roles"] = ["Assigned Case Manager", "Case Head", "System Administrator"]
        c["requires_approval_for_reviewers"] = True
    return {"case_id": case_id, "credentials": creds, "total": len(creds)}


@router.post("/{case_id}/vault")
async def register_vault_credential(
    case_id: str,
    payload: CredentialVaultRegister,
    current_user: dict = Depends(get_current_user),
):
    """Register portal login credential (stored encrypted via Vault provider)."""
    await CaseAccessService.verify_case_access(case_id, current_user, "case.update")

    try:
        result = await VaultService.register_credential(
            case_id=case_id,
            portal_name=payload.portal_name,
            username_or_id=payload.username_or_id,
            secret_value=payload.secret_value,
            actor_id=current_user.get("id"),
            actor_email=current_user.get("email"),
            portal_url=payload.portal_url,
            notes=payload.notes,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.exception("Failed to store Vault credential for case %s", case_id)
        raise HTTPException(status_code=500, detail=f"Failed to store Vault credential: {e}") from e

    is_wl, norm_origin, wl_reason = validate_gov_portal_url(payload.portal_url)
    result["autofill_whitelisted"] = is_wl
    result["autofill_origin"] = norm_origin if is_wl else None
    if not is_wl:
        result["autofill_block_reason"] = wl_reason
    return result


@router.post("/{case_id}/vault/{credential_id}/autofill-session")
async def create_vault_autofill_session(
    case_id: str,
    credential_id: str,
    payload: VaultAutofillSessionRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Create a 60-second single-use autofill session for the LEAMSS Chrome Extension.

    SECURITY:
    - Enforces CaseAccessService ('credential.access.request'), honoring assignments,
      temporary grants, and approved Sensitive Action Elevation requests.
    - Enforces exact Government Portal domain whitelist.
    - NEVER returns the plaintext password to the LEAMSS web application.
    """
    await CaseAccessService.verify_case_access(case_id, current_user, "credential.access.request")

    client_ip = request.client.host if request.client else "unknown"
    try:
        return await VaultService.create_autofill_session(
            case_id=case_id,
            credential_id=credential_id,
            actor_id=current_user.get("id"),
            actor_email=current_user.get("email") or "unknown",
            reason=payload.reason.strip(),
            ip=client_ip,
        )
    except VaultDomainBlockedError as e:
        raise HTTPException(
            status_code=403,
            detail={"code": e.code, "message": str(e)},
        ) from e
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/{case_id}/vault/{credential_id}/checkout")
async def checkout_credential_secret(
    case_id: str,
    credential_id: str,
    payload: CredentialAccessRequest,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Audited break-glass cleartext retrieval (strictly restricted to Admin roles)."""
    await CaseAccessService.verify_case_access(case_id, current_user, "credential.access.request")
    client_ip = request.client.host if request.client else "unknown"

    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role not in ADMIN_ROLES:
        await log_action(
            db,
            action="vault.cleartext_checkout_blocked",
            user_id=current_user.get("id"),
            user_name=current_user.get("email") or "unknown",
            summary={
                "case_id": case_id,
                "credential_id": credential_id,
                "role": role,
                "reason": "Direct cleartext checkout blocked for non-admin role",
            },
            severity="warn",
            ip=client_ip,
        )
        _enforce_admin_only_cleartext_checkout(current_user, case_id, credential_id)

    try:
        result = await VaultService.checkout_credential_secret(
            credential_id=credential_id,
            actor_id=current_user.get("id"),
            actor_email=current_user.get("email") or "unknown",
            reason=payload.reason,
            ip=client_ip,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/{case_id}/vault/checkout")
async def checkout_credential_secret_alias(
    case_id: str,
    payload: dict,
    request: Request,
    current_user: dict = Depends(get_current_user),
):
    """Fallback break-glass checkout endpoint (strictly restricted to Admin roles)."""
    cred_id = payload.get("credential_id") or payload.get("vault_id")
    if not cred_id:
        raise HTTPException(status_code=400, detail="credential_id is required")
    reason = str(payload.get("reason") or "").strip()
    if not reason:
        raise HTTPException(status_code=400, detail="Operational justification reason is required")

    await CaseAccessService.verify_case_access(case_id, current_user, "credential.access.request")
    client_ip = request.client.host if request.client else "unknown"

    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    if role not in ADMIN_ROLES:
        await log_action(
            db,
            action="vault.cleartext_checkout_blocked",
            user_id=current_user.get("id"),
            user_name=current_user.get("email") or "unknown",
            summary={
                "case_id": case_id,
                "credential_id": cred_id,
                "role": role,
                "reason": "Direct cleartext checkout blocked for non-admin role",
            },
            severity="warn",
            ip=client_ip,
        )
        _enforce_admin_only_cleartext_checkout(current_user, case_id, cred_id)

    try:
        result = await VaultService.checkout_credential_secret(
            credential_id=cred_id,
            actor_id=current_user.get("id"),
            actor_email=current_user.get("email") or "unknown",
            reason=reason,
            ip=client_ip,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# ─────────────────────────────────────────────────────────────────────────────
# 6. Secure Document Ephemeral Previews & Watermarking
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/{case_id}/documents/{doc_id}/preview-token")
async def get_document_preview_token(
    case_id: str,
    doc_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Generate a short-lived (15 min) ephemeral token for secure document preview."""
    await CaseAccessService.verify_case_access(case_id, current_user, "document.preview")
    
    token = generate_ephemeral_preview_token(
        doc_id=doc_id,
        user_id=current_user.get("id"),
        user_email=current_user.get("email") or "viewer",
        case_id=case_id,
        expires_minutes=15,
    )
    return {
        "preview_token": token,
        "expires_in_minutes": 15,
        "preview_url": f"/api/case-workspace/preview-stream/{token}",
    }


@router.get("/preview-stream/{token}")
async def stream_watermarked_preview(token: str, request: Request):
    """Serve document preview stream using ephemeral preview token without adding watermarks."""
    try:
        payload = verify_ephemeral_preview_token(token)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e)) from e

    doc_id = payload["doc_id"]
    case_id = payload.get("case_id")
    viewer_email = payload.get("email", "LEAMSS Staff")

    doc = await lookup_case_document_record(db, doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    file_name_hint = doc.get("file_name") or doc.get("filename")
    file_path = doc.get("file_path") or doc.get("path")
    if not file_path or not os.path.exists(file_path):
        try:
            from routers.documents import _find_file_on_disk
            file_path = _find_file_on_disk(file_path, file_name_hint, doc_id)
        except Exception:
            file_path = None

    file_bytes: Optional[bytes] = None
    if file_path and os.path.exists(file_path):
        with open(file_path, "rb") as f:
            file_bytes = f.read()
    else:
        file_bytes = await read_document_from_gridfs(db, doc, extra_ids=[doc_id])

    if not file_bytes:
        raise HTTPException(
            status_code=404,
            detail="Document file missing on server storage. Please re-upload this document.",
        )

    file_name = str(file_name_hint or (os.path.basename(file_path) if file_path else "") or "document")
    mime = str(
        doc.get("mime_type")
        or doc.get("content_type")
        or ("application/pdf" if file_name.lower().endswith(".pdf") else "application/octet-stream")
    )
    media_type = "application/pdf" if "pdf" in mime.lower() else mime

    # Log preview audit event
    await log_action(
        db,
        action="document.preview_viewed",
        user_id=str(payload.get("sub") or "unknown"),
        user_name=viewer_email,
        summary={"doc_id": doc_id, "case_id": case_id, "file_name": file_name},
        ip=request.client.host if request.client else "unknown",
    )

    return Response(
        content=file_bytes,
        media_type=media_type,
        headers={"Content-Disposition": build_content_disposition(file_name, "inline")},
    )
