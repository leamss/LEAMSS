"""Cases Router"""
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
from typing import List
from core.database import (
    cases_col, case_steps_col, users_col, products_col, documents_col,
    additional_doc_requests_col, notifications_col, audit_logs_col,
    information_sheets_col, workflow_steps_col, case_transfers_col, case_notes_col, db
)
pre_assessments_col = db["pre_assessments"]
from routers.case_notes import serialize_case_note
from core.auth import (
    get_current_user,
    has_case_manager_portal_access,
    is_admin_case_viewer,
    is_assignable_case_manager,
    is_compliance_or_legal_user,
)
from core.case_access_service import CaseAccessService
from core.services import create_notification, notify_users, log_activity
from core.email_service import send_case_step_update_email
import uuid
import re
from datetime import datetime, timezone, date, timedelta

router = APIRouter(prefix="/cases", tags=["Cases"])


class StepUpdate(BaseModel):
    case_id: str
    step_name: str
    status: str
    notes: str = ""


class DocRequest(BaseModel):
    case_id: Optional[str] = None
    document_name: str
    description: str = ""
    step_order: Optional[int] = None
    due_date: Optional[str] = None
    expiry_date: Optional[str] = None
    validity_months: Optional[int] = None
    doc_type: str = "general"


async def _log(user_id, action, entity_type, entity_id=None, details=None):
    # X3: delegate to centralised audit_service.log_legacy_event
    from services.audit_service import log_legacy_event
    from core.database import db as _db
    await log_legacy_event(_db, user_id, action, entity_type, entity_id, details)

async def _unlock_and_check_installment_gate(case: dict, current_user: dict, target_step_order: Optional[int] = None):
    """Checks the linked PA installment plan for advancing to the designated trigger step (e.g. Step 3 or 4).
    Auto-unlocks any 'locked' 2nd installment in both pre_assessments_col and sales_col
    so the client can pay it.
    Returns: {"has_installment_plan": bool, "is_paid": bool, "target_unlock_step": int, "pending_part": dict, "sale_id": str}
    """
    pa_id = case.get("pre_assessment_id")
    if not pa_id:
        return {"has_installment_plan": False, "is_paid": True, "target_unlock_step": 4}

    pa = await pre_assessments_col.find_one({"id": pa_id}, {"_id": 0})
    if not pa:
        return {"has_installment_plan": False, "is_paid": True, "target_unlock_step": 4}

    parts = pa.get("proposal_payment_parts") or []
    if not parts:
        return {"has_installment_plan": False, "is_paid": True, "target_unlock_step": 4}

    target_unlock_step = int(pa.get("second_installment_step_order") or next((p.get("trigger_step_order") for p in parts if p.get("trigger_step_order")), 4))

    unpaid = [p for p in parts if p.get("status") != "paid"]
    if not unpaid:
        return {"has_installment_plan": True, "is_paid": True, "target_unlock_step": target_unlock_step, "parts": parts, "sale_id": pa.get("sale_id")}

    # Auto-unlock a locked part if target_step_order reached or when unlocking
    locked = next((p for p in parts if p.get("status") == "locked"), None)
    if locked and (target_step_order is None or target_step_order >= target_unlock_step):
        for p in parts:
            if p["index"] == locked["index"]:
                p["status"] = "pending"
        await pre_assessments_col.update_one({"id": pa_id}, {"$set": {
            "proposal_payment_parts": parts,
            "pending_installment_unlock": False,
            "installment_unlocked_by": current_user.get("id", "system"),
            "installment_unlocked_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }})
        if pa.get("sale_id"):
            await db["sales"].update_one(
                {"id": pa["sale_id"]},
                {"$set": {"payment_parts": parts}}
            )
        if pa.get("client_user_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()), "user_id": pa["client_user_id"],
                "title": "2nd Installment Unlocked",
                "message": f"{locked['label']} (₹{locked['amount']:,.0f}) is now ready for payment — please complete payment to proceed to Step {target_unlock_step}.",
                "type": "installment_unlocked", "read": False,
                "created_at": datetime.now(timezone.utc),
            })
        pending_part = locked
    else:
        pending_part = next((p for p in parts if p.get("status") == "pending"), unpaid[0])
        if pa.get("sale_id"):
            await db["sales"].update_one(
                {"id": pa["sale_id"]},
                {"$set": {"payment_parts": parts}}
            )

    return {
        "has_installment_plan": True,
        "is_paid": False,
        "target_unlock_step": target_unlock_step,
        "pending_part": pending_part,
        "parts": parts,
        "sale_id": pa.get("sale_id")
    }

async def _enforce_installment_gate(case: dict, current_user: dict, target_step_order: Optional[int] = 4):
    """Enforces installment gate check for target_step_order."""
    gate_info = await _unlock_and_check_installment_gate(case, current_user, target_step_order=target_step_order)
    target_unlock = gate_info.get("target_unlock_step", 4)
    if (target_step_order or 4) >= target_unlock and gate_info.get("has_installment_plan") and not gate_info.get("is_paid"):
        pending_part = gate_info.get("pending_part", {})
        raise HTTPException(
            status_code=400,
            detail=f"Cannot advance to Step {target_step_order} — client's '{pending_part.get('label', '2nd Installment')}' (₹{pending_part.get('amount', 0):,.0f}) is still unpaid. Please wait for payment before proceeding."
        )
    return gate_info


def _serialize(case):
    c = {k: v for k, v in case.items() if k != "_id"}
    for f in ["created_at", "updated_at"]:
        if isinstance(c.get(f), datetime):
            c[f] = c[f].isoformat()
    return c


async def _enrich_cases(cases):
    """Batch-enrich cases with user/product/step data to avoid N+1 queries"""
    if not cases:
        return cases
    
    # Collect all unique IDs
    user_ids = set()
    product_ids = set()
    case_ids = []
    for c in cases:
        case_ids.append(c["id"])
        for field in ["client_id", "case_manager_id", "partner_id"]:
            if c.get(field):
                user_ids.add(c[field])
        if c.get("product_id"):
            product_ids.add(c["product_id"])
    
    # Batch fetch
    users_list = await users_col.find({"id": {"$in": list(user_ids)}}, {"_id": 0, "password": 0}).to_list(500) if user_ids else []
    products_list = await products_col.find({"id": {"$in": list(product_ids)}}, {"_id": 0}).to_list(500) if product_ids else []
    all_steps = await case_steps_col.find({"case_id": {"$in": case_ids}}, {"_id": 0}).to_list(5000)
    all_docs = await additional_doc_requests_col.find({"case_id": {"$in": case_ids}}, {"_id": 0}).to_list(5000)
    all_notes = await case_notes_col.find({"case_id": {"$in": case_ids}}, {"_id": 0}).sort("created_at", -1).to_list(5000)

    # Batch fetch linked pre-assessments
    pa_ids = [c["pre_assessment_id"] for c in cases if c.get("pre_assessment_id")]
    client_emails = [c["client_email"].lower() for c in cases if c.get("client_email")]
    pa_or = []
    if pa_ids:
        pa_or.append({"id": {"$in": pa_ids}})
    if client_emails:
        pa_or.append({"client_email": {"$in": client_emails}})
    
    pa_list = []
    if pa_or:
        pa_list = await pre_assessments_col.find({"$or": pa_or}, {"_id": 0}).to_list(1000)
    
    pa_by_id = {p["id"]: p for p in pa_list if p.get("id")}
    pa_by_email = {p["client_email"].lower(): p for p in pa_list if p.get("client_email")}
    
    users_map = {u["id"]: u for u in users_list}
    products_map = {p["id"]: p for p in products_list}
    steps_map = {}
    for s in all_steps:
        steps_map.setdefault(s["case_id"], []).append(s)
    docs_map = {}
    for d in all_docs:
        docs_map.setdefault(d["case_id"], []).append(d)
    latest_remark_map = {}
    remarks_count_map = {}
    for n in all_notes:
        cid = n.get("case_id")
        if not cid:
            continue
        remarks_count_map[cid] = remarks_count_map.get(cid, 0) + 1
        if cid not in latest_remark_map:
            latest_remark_map[cid] = serialize_case_note(n)
    
    for case in cases:
        client = users_map.get(case.get("client_id"))
        product = products_map.get(case.get("product_id"))
        manager = users_map.get(case.get("case_manager_id"))
        partner = users_map.get(case.get("partner_id"))
        
        case["client_name"] = client["name"] if client else "N/A"
        case["client_email"] = client.get("email", "") if client else ""
        case["product_name"] = product["name"] if product else "N/A"
        case["case_manager_name"] = manager["name"] if manager else "Not Assigned"
        case["partner_name"] = partner["name"] if partner else "N/A"
        
        # Check linked PA payment parts for installment gates
        pa = pa_by_id.get(case.get("pre_assessment_id")) if case.get("pre_assessment_id") else None
        pa_unpaid_part = None
        target_unlock_step = 4
        if pa:
            target_unlock_step = int(pa.get("second_installment_step_order") or 4)
            if pa.get("proposal_payment_parts"):
                unpaid_parts = [p for p in pa["proposal_payment_parts"] if p.get("status") != "paid"]
                if unpaid_parts:
                    pa_unpaid_part = unpaid_parts[0]
                if not pa.get("second_installment_step_order"):
                    target_unlock_step = int(next((p.get("trigger_step_order") for p in pa["proposal_payment_parts"] if p.get("trigger_step_order")), 4))

        case_steps = steps_map.get(case["id"], [])
        case_steps.sort(key=lambda x: x.get("step_order", 0))
        current_step_order = case.get("current_step_order") or 1
        for s in case_steps:
            s_order = s.get("step_order", 1)
            if s_order <= 1:
                s["is_locked"] = False
                s["locked_reason"] = None
            else:
                prev_steps = [ps for ps in case_steps if ps.get("step_order", 0) < s_order]
                prev_uncompleted = next((ps for ps in prev_steps if ps.get("status") != "completed"), None)
                is_active = s.get("status") in ("in_progress", "completed") or s_order <= current_step_order
                
                # Check if step is gated by unpaid 2nd installment
                if s_order >= target_unlock_step and pa_unpaid_part:
                    s["is_locked"] = True
                    s["payment_required"] = True
                    s["payment_amount"] = pa_unpaid_part.get("amount", 0)
                    s["sale_id"] = pa.get("sale_id")
                    s["locked_reason"] = f"Step {s_order} ({s.get('step_name')}) is locked pending {pa_unpaid_part.get('label', '2nd Installment')} (₹{pa_unpaid_part.get('amount', 0):,.0f}). Please complete payment to unlock this step."
                elif prev_uncompleted is not None and not is_active:
                    s["is_locked"] = True
                    prev_order = prev_uncompleted.get("step_order", s_order - 1)
                    prev_name = prev_uncompleted.get("step_name", "")
                    s["locked_reason"] = f"Step {s_order} is locked. It will automatically unlock once Case Manager completes Step {prev_order} ({prev_name})."
                else:
                    s["is_locked"] = False
                    s["locked_reason"] = None
        case["steps"] = case_steps
        
        # Sync occupation fields from linked pre-assessment
        pa_obj = pa
        if not pa_obj and case.get("client_email"):
            pa_obj = pa_by_email.get(case["client_email"].lower())

        if pa_obj:
            if pa_obj.get("occupation_code"):
                case["occupation_code"] = pa_obj.get("occupation_code")
            if pa_obj.get("occupation_title"):
                case["occupation_title"] = pa_obj.get("occupation_title")
            if pa_obj.get("assessing_authority_code"):
                case["assessing_authority_code"] = pa_obj.get("assessing_authority_code")
            if pa_obj.get("client_occupation_review_status"):
                case["client_occupation_review_status"] = pa_obj.get("client_occupation_review_status")
            case["client_suggested_occupation_code"] = pa_obj.get("client_suggested_occupation_code")
            case["client_suggested_occupation_title"] = pa_obj.get("client_suggested_occupation_title")
            case["client_suggested_occupation_notes"] = pa_obj.get("client_suggested_occupation_notes")

        additional_docs = docs_map.get(case["id"], [])
        for doc in additional_docs:
            for f in ["created_at", "due_date", "expiry_date"]:
                if isinstance(doc.get(f), datetime):
                    doc[f] = doc[f].isoformat()
        case["additional_doc_requests"] = additional_docs
        case["latest_remark"] = latest_remark_map.get(case["id"])
        case["remarks_count"] = remarks_count_map.get(case["id"], 0)
        
        for f in ["created_at", "updated_at", "client_occupation_accepted_at", "client_occupation_rejected_at"]:
            if isinstance(case.get(f), datetime):
                case[f] = case[f].isoformat()
    
    return cases


async def _get_active_case_grants_map(uid: str) -> dict:
    """Return active non-revoked, non-expired temporary grant permissions keyed by case_id."""
    active_grants_by_case = {}
    if not uid:
        return active_grants_by_case
    now = datetime.now(timezone.utc)
    async for g in db["case_access_grants"].find(
        {"user_id": uid, "revoked_at": None, "expires_at": {"$gt": now}},
        {"_id": 0},
    ).sort("created_at", -1):
        cid = str(g.get("case_id") or "")
        if not cid:
            continue
        existing = active_grants_by_case.get(cid)
        perms = list(g.get("permissions") or [])
        scope = g.get("resource_scope") or "case"
        exp = g.get("expires_at")
        if not existing:
            active_grants_by_case[cid] = {
                "permissions": perms,
                "resource_scope": scope,
                "expires_at": exp,
                "granted_by": g.get("granted_by_email") or g.get("granted_by"),
            }
        else:
            existing["permissions"] = list(dict.fromkeys(existing["permissions"] + perms))
            if existing["resource_scope"] == "documents" and scope != "documents":
                existing["resource_scope"] = scope
            if exp and (not existing["expires_at"] or exp > existing["expires_at"]):
                existing["expires_at"] = exp
    return active_grants_by_case


def _build_assigned_case_query(uid: str, extra_oid: str = "", granted_case_ids: Optional[List[str]] = None) -> dict:
    """Build Mongo filter matching cases directly assigned to a manager/coordinator or granted via temporary grant."""
    id_candidates = [x for x in (uid, extra_oid) if x]
    or_clauses = []
    for candidate in id_candidates:
        or_clauses.extend([
            {"case_manager_id": candidate},
            {"secondary_case_managers": candidate},
            {"coordinators": candidate},
            {"coordinator_id": candidate},
        ])
    if granted_case_ids:
        or_clauses.append({"id": {"$in": granted_case_ids}})
    return {"$or": or_clauses} if or_clauses else {"case_manager_id": uid}


@router.get("")
async def get_cases(current_user: dict = Depends(get_current_user)):
    uid = str(current_user.get("id") or "")
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()

    active_grants_by_case = {}
    if not is_admin_case_viewer(current_user) and role not in ("client", "partner") and uid:
        active_grants_by_case = await _get_active_case_grants_map(uid)

    granted_case_ids = list(active_grants_by_case.keys())

    query = {}
    if is_admin_case_viewer(current_user):
        query = {}
    elif role == "client":
        query["$or"] = [{"client_id": uid}, {"spouse_id": uid}]
    elif role == "partner":
        query["partner_id"] = uid
    else:
        query = _build_assigned_case_query(uid, granted_case_ids=granted_case_ids)

    cases = await cases_col.find(query, {"_id": 0}).sort("created_at", -1).to_list(500)
    enriched = await _enrich_cases(cases)

    # Annotate cases visible via an active temporary grant so UI can display grant badge & expiry
    for c in enriched:
        cid = str(c.get("id") or "")
        is_primary = str(c.get("case_manager_id") or "") == uid
        grant = active_grants_by_case.get(cid)
        if grant and not is_primary:
            c["access_via_temporary_grant"] = True
            c["temporary_grant_permissions"] = grant["permissions"]
            c["temporary_grant_resource_scope"] = grant["resource_scope"]
            exp = grant["expires_at"]
            c["temporary_grant_expires_at"] = exp.isoformat() if isinstance(exp, datetime) else exp
            c["temporary_grant_granted_by"] = grant["granted_by"]

    return enriched


@router.get("/unassigned")
async def get_unassigned_cases(current_user: dict = Depends(get_current_user)):
    """Get cases that are pending case manager assignment (admin only)"""
    if not is_admin_case_viewer(current_user):
        raise HTTPException(status_code=403, detail="Admin only")
    
    query = {
        "$or": [
            {"case_manager_id": None},
            {"case_manager_id": ""},
            {"status": "pending_assignment"}
        ]
    }
    cases = await cases_col.find(query, {"_id": 0}).sort("created_at", -1).to_list(500)
    enriched = await _enrich_cases(cases)

    # Also attach sale discount info for context in batch
    from core.database import db
    sales_col = db["sales"]
    sale_ids = list(set(case["sale_id"] for case in enriched if case.get("sale_id")))
    if sale_ids:
        sales_list = await sales_col.find({"id": {"$in": sale_ids}}, {
            "_id": 0, "id": 1, "fee_amount": 1, "fee_before_discount": 1,
            "total_discount_amount": 1, "promo_code": 1,
            "additional_discount_percentage": 1, "amount_received": 1,
            "payment_status": 1
        }).to_list(500)
        sales_map = {s["id"]: s for s in sales_list}
        for case in enriched:
            if case.get("sale_id") and case["sale_id"] in sales_map:
                sale = sales_map[case["sale_id"]]
                case["sale_fee"] = sale.get("fee_amount", 0)
                case["sale_discount"] = sale.get("total_discount_amount", 0)
                case["sale_promo"] = sale.get("promo_code")
                case["sale_payment_status"] = sale.get("payment_status", "pending")
                case["sale_received"] = sale.get("amount_received", 0)

    return enriched


@router.get("/my-cases")
async def get_my_cases(current_user: dict = Depends(get_current_user)):
    user_id = str(current_user.get("id") or current_user.get("_id") or "")
    oid_str = str(current_user.get("_id") or "")
    user_email = (current_user.get("email") or "").strip().lower()
    role = str(current_user.get("role") or "").strip().lower()
    rbac_role = str(current_user.get("rbac_role") or "").strip().lower()

    cm_scoped_roles = {
        "case_manager", "case_manager_lead", "sr_case_manager", "senior_case_manager",
        "coordinator", "case_coordinator", "operations_coordinator",
    }

    if is_admin_case_viewer(current_user):
        query = {}
    elif is_compliance_or_legal_user(current_user) or role in cm_scoped_roles or rbac_role in cm_scoped_roles:
        active_grants = await _get_active_case_grants_map(user_id)
        query = _build_assigned_case_query(user_id, extra_oid=oid_str, granted_case_ids=list(active_grants.keys()))
    elif role in ("partner", "sales_executive", "sr_sales_executive"):
        query = {"$or": [{"partner_id": user_id}, {"partner_id": oid_str}]}
    else:
        # Client role or admin impersonating client
        email_regex = {"$regex": f"^{re.escape(user_email)}$", "$options": "i"} if user_email else None
        or_clauses = []
        if user_id:
            or_clauses.extend([
                {"client_id": user_id},
                {"spouse_id": user_id},
                {"user_id": user_id},
                {"client_id": str(current_user.get("_id", ""))},
            ])
        if user_email:
            or_clauses.extend([
                {"client_email": email_regex},
                {"spouse_email": email_regex},
                {"email": email_regex},
            ])
        if user_email or user_id:
            linked_pa_ids = []
            if user_email:
                pas = await pre_assessments_col.find({"$or": [{"email": email_regex}, {"client_email": email_regex}]}, {"id": 1}).to_list(20)
                linked_pa_ids.extend([p["id"] for p in pas if p.get("id")])
                sas = await db["sales_assessments"].find({"$or": [{"lead_email": email_regex}, {"email": email_regex}, {"client_email": email_regex}]}, {"id": 1}).to_list(20)
                linked_pa_ids.extend([s["id"] for s in sas if s.get("id")])
            if linked_pa_ids:
                or_clauses.append({"pre_assessment_id": {"$in": linked_pa_ids}})

        query = {"$or": or_clauses} if or_clauses else {"client_id": user_id}

    cases = await cases_col.find(query, {"_id": 0}).sort("created_at", -1).to_list(500)
    enriched = await _enrich_cases(cases)

    # If client has no formal case in cases_col yet, provide an active default case record so workflow steps and documents are visible
    if not enriched and role in ("client", "admin", "partner"):
        pa = None
        sa = None
        if user_email:
            email_regex = {"$regex": f"^{re.escape(user_email)}$", "$options": "i"}
            pa = await pre_assessments_col.find_one({"$or": [{"email": email_regex}, {"client_email": email_regex}]}, {"_id": 0})
            sa = await db["sales_assessments"].find_one({"$or": [{"lead_email": email_regex}, {"email": email_regex}, {"client_email": email_regex}]}, {"_id": 0})

        # Fetch product workflow steps if available
        product_name = (pa and pa.get("product_name")) or (sa and sa.get("product_name")) or "Australia PR"
        country = (pa and pa.get("country")) or (sa and sa.get("country")) or "Australia"
        
        default_case = {
            "id": (pa and pa.get("id")) or str(uuid.uuid4()),
            "case_id": f"LEAMSS-{datetime.now().year}-{str(uuid.uuid4())[:4].upper()}",
            "client_id": user_id,
            "client_name": current_user.get("name", "Client"),
            "client_email": user_email,
            "product_name": product_name,
            "country": country,
            "service_type": "PR",
            "status": "active",
            "current_step": "Profile Creation",
            "current_step_order": 1,
            "case_manager_name": "Case Manager",
            "pre_assessment_id": pa.get("id") if pa else None,
            "occupation_code": (pa and (pa.get("occupation_code") or pa.get("suggested_occupation_code"))) or (sa and (sa.get("occupation", {}).get("code") if isinstance(sa.get("occupation"), dict) else sa.get("occupation_code"))) or "",
            "occupation_title": (pa and (pa.get("occupation_title") or pa.get("suggested_occupation_title"))) or (sa and (sa.get("occupation", {}).get("title") if isinstance(sa.get("occupation"), dict) else sa.get("occupation_title"))) or "",
            "assessing_authority_code": (pa and (pa.get("assessing_authority_code") or pa.get("suggested_assessing_authority_code"))) or "",
            "client_occupation_review_status": "pending_client_review",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return [default_case]

    return enriched


@router.get("/info-sheet-schema")
async def get_info_sheet_schema(current_user: dict = Depends(get_current_user)):
    """Return the complete information sheet field schema"""
    return INFO_SHEET_SCHEMA


# Product-specific intake fields
PRODUCT_INTAKE_FIELDS = {
    "canada_pr": {
        "label": "Canada PR (Express Entry) - Additional Fields",
        "keywords": ["canada", "pr", "express entry", "ircc"],
        "sections": [
            {
                "id": "language_scores",
                "title": "Language Test Scores",
                "fields": [
                    {"key": "primary_language_test", "label": "Primary Language Test", "type": "select", "options": ["IELTS General", "CELPIP General", "PTE Core", "TEF Canada", "TCF Canada"], "required": True},
                    {"key": "language_test_date", "label": "Test Date", "type": "date", "required": True},
                    {"key": "listening_score", "label": "Listening Score", "type": "text", "required": True},
                    {"key": "reading_score", "label": "Reading Score", "type": "text", "required": True},
                    {"key": "writing_score", "label": "Writing Score", "type": "text", "required": True},
                    {"key": "speaking_score", "label": "Speaking Score", "type": "text", "required": True},
                    {"key": "overall_score", "label": "Overall/CLB Score", "type": "text", "required": True},
                    {"key": "second_language_test", "label": "Second Language Test (French)", "type": "select", "options": ["None", "TEF Canada", "TCF Canada"]},
                    {"key": "second_lang_scores", "label": "Second Language Scores (L/R/W/S)", "type": "text"},
                ]
            },
            {
                "id": "eca_details",
                "title": "Education Credential Assessment (ECA)",
                "fields": [
                    {"key": "eca_body", "label": "ECA Assessing Body", "type": "select", "options": ["WES", "IQAS", "CES", "ICAS", "PEBC", "MCC", "NCDEA"], "required": True},
                    {"key": "eca_reference_number", "label": "ECA Reference Number", "type": "text", "required": True},
                    {"key": "eca_result_date", "label": "ECA Result Date", "type": "date"},
                    {"key": "eca_canadian_equivalent", "label": "Canadian Equivalent", "type": "select", "options": ["Doctoral", "Master's", "Two or more degrees (one 3+ years)", "Bachelor's (3+ years)", "Bachelor's (2 years)", "Diploma (3+ years)", "Diploma (1 year)", "Secondary School"]},
                ]
            },
            {
                "id": "express_entry_details",
                "title": "Express Entry Profile Details",
                "fields": [
                    {"key": "noc_code", "label": "Primary NOC Code (TEER 0/1/2/3)", "type": "text", "required": True},
                    {"key": "noc_job_title", "label": "NOC Job Title", "type": "text", "required": True},
                    {"key": "total_work_experience_years", "label": "Total Skilled Work Experience (years)", "type": "text", "required": True},
                    {"key": "canadian_work_experience_years", "label": "Canadian Work Experience (years)", "type": "text"},
                    {"key": "settlement_funds_cad", "label": "Settlement Funds (CAD)", "type": "text", "required": True},
                    {"key": "provincial_nomination", "label": "Provincial Nomination?", "type": "select", "options": ["No", "Ontario", "British Columbia", "Alberta", "Saskatchewan", "Manitoba", "Nova Scotia", "New Brunswick", "PEI", "NLPD"]},
                    {"key": "lmia_job_offer", "label": "Valid Job Offer/LMIA?", "type": "select", "options": ["No", "Yes - LMIA Exempt", "Yes - With LMIA"]},
                ]
            },
        ]
    },
    "australia_pr": {
        "label": "Australia PR (Skilled Migration) - Additional Fields",
        "keywords": ["australia", "pr", "189", "190", "491", "skilled"],
        "sections": [
            {
                "id": "skills_assessment",
                "title": "Skills Assessment Details",
                "fields": [
                    {"key": "assessing_authority", "label": "Skills Assessment Authority", "type": "select", "options": ["ACS", "VETASSESS", "Engineers Australia", "TRA", "ANMAC", "CPAA", "CAANZ", "AIQS", "Other"], "required": True},
                    {"key": "anzsco_code", "label": "ANZSCO Occupation Code", "type": "text", "required": True},
                    {"key": "anzsco_title", "label": "Nominated Occupation Title", "type": "text", "required": True},
                    {"key": "assessment_outcome", "label": "Assessment Outcome", "type": "select", "options": ["Positive", "Negative", "Pending", "Not Yet Applied"], "required": True},
                    {"key": "assessment_reference", "label": "Assessment Reference Number", "type": "text"},
                    {"key": "assessment_date", "label": "Assessment Date", "type": "date"},
                ]
            },
            {
                "id": "english_test_au",
                "title": "English Language Test",
                "fields": [
                    {"key": "english_test_type", "label": "Test Type", "type": "select", "options": ["PTE Academic", "IELTS (Academic/General)", "TOEFL iBT", "OET", "Cambridge C1 Advanced"], "required": True},
                    {"key": "english_test_date_au", "label": "Test Date", "type": "date", "required": True},
                    {"key": "english_listening", "label": "Listening", "type": "text", "required": True},
                    {"key": "english_reading", "label": "Reading", "type": "text", "required": True},
                    {"key": "english_writing", "label": "Writing", "type": "text", "required": True},
                    {"key": "english_speaking", "label": "Speaking", "type": "text", "required": True},
                    {"key": "english_overall", "label": "Overall Score", "type": "text", "required": True},
                ]
            },
            {
                "id": "points_claim",
                "title": "Points Test Claim",
                "fields": [
                    {"key": "age_points", "label": "Age Points (max 30)", "type": "text"},
                    {"key": "english_points", "label": "English Points (max 20)", "type": "text"},
                    {"key": "experience_points_overseas", "label": "Overseas Experience Points (max 15)", "type": "text"},
                    {"key": "experience_points_australia", "label": "Australian Experience Points (max 20)", "type": "text"},
                    {"key": "qualification_points", "label": "Qualification Points (max 20)", "type": "text"},
                    {"key": "specialist_education_points", "label": "Specialist Education Points (max 10)", "type": "text"},
                    {"key": "state_nomination", "label": "State Nomination (190/491)?", "type": "select", "options": ["No", "NSW", "VIC", "QLD", "SA", "WA", "TAS", "NT", "ACT"]},
                    {"key": "total_points_claimed", "label": "Total Points Claimed", "type": "text", "required": True},
                ]
            },
        ]
    },
    "uk_work": {
        "label": "UK Skilled Worker - Additional Fields",
        "keywords": ["uk", "united kingdom", "skilled worker", "tier 2"],
        "sections": [
            {
                "id": "cos_details",
                "title": "Certificate of Sponsorship (CoS)",
                "fields": [
                    {"key": "cos_reference", "label": "CoS Reference Number", "type": "text", "required": True},
                    {"key": "sponsor_name", "label": "Sponsor/Employer Name", "type": "text", "required": True},
                    {"key": "sponsor_license_number", "label": "Sponsor License Number", "type": "text"},
                    {"key": "soc_code", "label": "SOC Occupation Code", "type": "text", "required": True},
                    {"key": "job_title_uk", "label": "Job Title", "type": "text", "required": True},
                    {"key": "annual_salary_gbp", "label": "Annual Salary (GBP)", "type": "text", "required": True},
                    {"key": "job_start_date", "label": "Job Start Date", "type": "date"},
                ]
            },
        ]
    },
    "student_visa": {
        "label": "Student Visa - Additional Fields",
        "keywords": ["student", "study", "university", "college"],
        "sections": [
            {
                "id": "admission_details",
                "title": "Admission Details",
                "fields": [
                    {"key": "university_name", "label": "University/College Name", "type": "text", "required": True},
                    {"key": "course_name", "label": "Course/Program Name", "type": "text", "required": True},
                    {"key": "course_level", "label": "Course Level", "type": "select", "options": ["Diploma", "Bachelor's", "Postgraduate Diploma", "Master's", "PhD/Doctorate", "Certificate", "Other"]},
                    {"key": "course_start_date", "label": "Course Start Date", "type": "date", "required": True},
                    {"key": "course_end_date", "label": "Course End Date", "type": "date"},
                    {"key": "offer_letter_ref", "label": "Offer Letter/CAS/CoE Reference", "type": "text", "required": True},
                    {"key": "tuition_fees", "label": "Annual Tuition Fees", "type": "text"},
                    {"key": "scholarship_details", "label": "Scholarship (if any)", "type": "text"},
                    {"key": "funding_source", "label": "Funding Source", "type": "select", "options": ["Self-funded", "Family Sponsor", "Education Loan", "Scholarship", "Government Sponsor", "Employer Sponsor"]},
                    {"key": "loan_amount", "label": "Loan Amount (if applicable)", "type": "text"},
                ]
            },
        ]
    },
    "usa_h1b": {
        "label": "USA H-1B - Additional Fields",
        "keywords": ["usa", "h1b", "h-1b", "america"],
        "sections": [
            {
                "id": "h1b_employer",
                "title": "H-1B Employer & Petition Details",
                "fields": [
                    {"key": "petitioner_company", "label": "Petitioning Company Name", "type": "text", "required": True},
                    {"key": "petitioner_ein", "label": "Company EIN", "type": "text"},
                    {"key": "lca_case_number", "label": "LCA Case Number", "type": "text"},
                    {"key": "job_title_h1b", "label": "Job Title (as per LCA)", "type": "text", "required": True},
                    {"key": "soc_code_h1b", "label": "SOC Code", "type": "text"},
                    {"key": "annual_wage_usd", "label": "Annual Wage (USD)", "type": "text", "required": True},
                    {"key": "work_location", "label": "Work Location (City, State)", "type": "text", "required": True},
                    {"key": "beneficiary_education", "label": "Highest Degree", "type": "select", "options": ["Bachelor's", "Master's", "PhD", "Professional Degree"]},
                    {"key": "us_degree", "label": "Is degree from US institution?", "type": "select", "options": ["Yes", "No"]},
                    {"key": "previous_h1b", "label": "Previous H-1B approval?", "type": "select", "options": ["No", "Yes - Same Employer", "Yes - Different Employer"]},
                ]
            },
        ]
    },
}


def _match_product_intake(product_name: str) -> list:
    """Find matching product-specific intake sections"""
    product_lower = (product_name or "").lower()
    matched = []
    for key, config in PRODUCT_INTAKE_FIELDS.items():
        score = sum(1 for kw in config["keywords"] if kw in product_lower)
        if score > 0:
            matched.append((score, config))
    matched.sort(key=lambda x: -x[0])
    return [m[1] for m in matched[:1]]  # Return best match only


@router.get("/info-sheet-schema/{product_name}")
async def get_product_info_sheet_schema(product_name: str, current_user: dict = Depends(get_current_user)):
    """Return info sheet schema enhanced with product-specific sections"""
    base_schema = dict(INFO_SHEET_SCHEMA)
    base_sections = list(base_schema["sections"])

    # Find product-specific sections
    matches = _match_product_intake(product_name)
    product_sections = []
    product_label = ""
    for match in matches:
        product_label = match["label"]
        product_sections.extend(match["sections"])

    return {
        "sections": base_sections,
        "product_sections": product_sections,
        "product_label": product_label,
        "total_fields": sum(len(s.get("fields", [])) + len(s.get("entry_fields", [])) for s in base_sections) + sum(len(s.get("fields", [])) for s in product_sections),
    }


@router.get("/overdue-steps")
async def get_overdue_steps(current_user: dict = Depends(get_current_user)):
    """Get steps that are past their SLA deadline"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")
    if is_admin_case_viewer(current_user):
        case_query = {"status": "active"}
    else:
        uid = str(current_user.get("id") or "")
        active_grants = await _get_active_case_grants_map(uid) if uid else {}
        assigned_query = _build_assigned_case_query(uid, granted_case_ids=list(active_grants.keys()))
        case_query = {"$and": [{"status": "active"}, assigned_query]}
    cases = await cases_col.find(case_query, {"_id": 0, "id": 1, "case_id": 1, "client_id": 1}).to_list(500)
    case_ids = [c["id"] for c in cases]
    case_map = {c["id"]: c for c in cases}
    steps = await case_steps_col.find({
        "case_id": {"$in": case_ids},
        "status": {"$in": ["pending", "in_progress"]},
        "deadline": {"$exists": True, "$ne": None}
    }, {"_id": 0}).to_list(1000)
    overdue = []
    approaching = []
    for s in steps:
        dl = s.get("deadline", "")
        if not dl:
            continue
        case_info = case_map.get(s["case_id"], {})
        entry = {
            "step_id": s["id"], "case_id": s["case_id"], "case_number": case_info.get("case_id", ""),
            "step_name": s["step_name"], "step_order": s.get("step_order", 0),
            "deadline": dl, "status": s["status"], "sla_days": s.get("sla_days", 0)
        }
        try:
            dl_dt = datetime.fromisoformat(dl.replace("Z", "+00:00"))
            diff = (dl_dt - datetime.now(timezone.utc)).days
            if diff < 0:
                entry["overdue_by"] = abs(diff)
                overdue.append(entry)
            elif diff <= 3:
                entry["days_remaining"] = diff
                approaching.append(entry)
        except Exception:
            continue
    return {"overdue": overdue, "approaching": approaching, "total_overdue": len(overdue), "total_approaching": len(approaching)}


@router.get("/{case_id}")
async def get_case(case_id: str, current_user: dict = Depends(get_current_user)):
    case = await CaseAccessService.verify_case_access(case_id, current_user, "case.view")
    
    client = await users_col.find_one({"id": case.get("client_id")}, {"_id": 0, "password": 0})
    product = await products_col.find_one({"id": case.get("product_id")}, {"_id": 0})
    manager = await users_col.find_one({"id": case.get("case_manager_id")}, {"_id": 0, "password": 0})
    partner = await users_col.find_one({"id": case.get("partner_id")}, {"_id": 0, "password": 0})
    
    case["client_name"] = client["name"] if client else "N/A"
    case["client_email"] = client.get("email", "") if client else ""
    case["product_name"] = product["name"] if product else "N/A"
    case["case_manager_name"] = manager["name"] if manager else "Not Assigned"
    case["partner_name"] = partner["name"] if partner else "N/A"
    
    steps = await case_steps_col.find({"$or": [{"case_id": case["id"]}, {"case_id": case_id}]}, {"_id": 0}).sort("step_order", 1).to_list(100)
    if not steps and case.get("steps"):
        steps = case["steps"]

    if not steps:
        product_id = case.get("product_id")
        wf_steps = []
        if product_id:
            wf_steps = await workflow_steps_col.find({"product_id": product_id}, {"_id": 0}).sort("step_order", 1).to_list(50)
        if not wf_steps and case.get("pre_assessment_id"):
            pa_obj = await pre_assessments_col.find_one({"id": case["pre_assessment_id"]}, {"_id": 0})
            if pa_obj and pa_obj.get("product_id"):
                wf_steps = await workflow_steps_col.find({"product_id": pa_obj["product_id"]}, {"_id": 0}).sort("step_order", 1).to_list(50)
        if not wf_steps:
            first_step = await workflow_steps_col.find_one({}, {"_id": 0})
            if first_step and first_step.get("product_id"):
                wf_steps = await workflow_steps_col.find({"product_id": first_step["product_id"]}, {"_id": 0}).sort("step_order", 1).to_list(50)
        
        if wf_steps:
            eff_cid = case.get("id") or case_id
            steps = [
                {
                    "id": str(uuid.uuid4()),
                    "case_id": eff_cid,
                    "step_name": ws.get("step_name") or ws.get("name", f"Step {i + 1}"),
                    "name": ws.get("name") or ws.get("step_name", f"Step {i + 1}"),
                    "step_order": ws.get("step_order", i + 1) or ws.get("order", i + 1),
                    "order": ws.get("order", i + 1) or ws.get("step_order", i + 1),
                    "description": ws.get("description", ""),
                    "status": "in_progress" if i == 0 else "pending",
                    "required_documents": ws.get("required_documents", []),
                    "sections": ws.get("sections", []),
                    "is_locked": False if i == 0 else True,
                    "is_locked_for_client": False if i == 0 else True,
                }
                for i, ws in enumerate(wf_steps)
            ]
            for s in steps:
                s_copy = dict(s)
                await case_steps_col.update_one(
                    {"case_id": eff_cid, "step_order": s_copy.get("step_order", 1)},
                    {"$setOnInsert": s_copy},
                    upsert=True
                )

    try:
        current_order = int(case.get("current_step_order") or 1)
    except (TypeError, ValueError):
        current_order = 1

    # Check linked PA payment parts for installment gates
    pa = None
    if case.get("pre_assessment_id"):
        pa = await pre_assessments_col.find_one({"id": case["pre_assessment_id"]}, {"_id": 0, "proposal_payment_parts": 1, "sale_id": 1, "second_installment_step_order": 1})
    pa_unpaid_part = None
    target_unlock_step = 4
    if pa:
        try:
            target_unlock_step = int(pa.get("second_installment_step_order") or 4)
        except (TypeError, ValueError):
            target_unlock_step = 4
        if pa.get("proposal_payment_parts"):
            unpaid_parts = [p for p in pa["proposal_payment_parts"] if isinstance(p, dict) and p.get("status") != "paid"]
            if unpaid_parts:
                pa_unpaid_part = unpaid_parts[0]
            if not pa.get("second_installment_step_order"):
                raw_trig = next((p.get("trigger_step_order") for p in pa["proposal_payment_parts"] if isinstance(p, dict) and p.get("trigger_step_order")), 4)
                try:
                    target_unlock_step = int(raw_trig or 4)
                except (TypeError, ValueError):
                    target_unlock_step = 4

    def _safe_int(val, default=1):
        try:
            return int(val) if val is not None and val != "" else default
        except (TypeError, ValueError):
            return default

    for s in steps:
        s_order = _safe_int(s.get("step_order"), 1)
        if s_order <= 1:
            s["is_locked"] = False
            s["locked_reason"] = None
        else:
            prev_steps = [ps for ps in steps if _safe_int(ps.get("step_order"), 0) < s_order]
            prev_uncompleted = next((ps for ps in prev_steps if ps.get("status") != "completed"), None)
            is_active = s.get("status") in ("in_progress", "completed") or s_order <= current_order

            # Check if step is gated by unpaid 2nd installment
            if s_order >= target_unlock_step and pa_unpaid_part:
                try:
                    pending_amt = float(pa_unpaid_part.get("amount") or 0)
                except (TypeError, ValueError):
                    pending_amt = 0.0
                s["is_locked"] = True
                s["payment_required"] = True
                s["payment_amount"] = pending_amt
                s["sale_id"] = pa.get("sale_id")
                s["locked_reason"] = f"Step {s_order} ({s.get('step_name')}) is locked pending {pa_unpaid_part.get('label', '2nd Installment')} (₹{pending_amt:,.0f}). Please complete payment to unlock this step."
            elif prev_uncompleted is not None and not is_active:
                s["is_locked"] = True
                prev_order = _safe_int(prev_uncompleted.get("step_order"), s_order - 1)
                prev_name = prev_uncompleted.get("step_name", "")
                s["locked_reason"] = f"Step {s_order} is locked. It will automatically unlock once Case Manager completes Step {prev_order} ({prev_name})."
            else:
                s["is_locked"] = False
                s["locked_reason"] = None
    case["steps"] = steps

    additional_docs = await additional_doc_requests_col.find({"case_id": case["id"]}, {"_id": 0}).to_list(100)
    for doc in additional_docs:
        for f in ["created_at", "due_date", "expiry_date"]:
            if isinstance(doc.get(f), datetime):
                doc[f] = doc[f].isoformat()
    case["additional_doc_requests"] = additional_docs
    case_notes_list = await case_notes_col.find({"case_id": case["id"]}, {"_id": 0}).sort("created_at", -1).to_list(100)
    case["latest_remark"] = serialize_case_note(case_notes_list[0]) if case_notes_list else None
    case["remarks_count"] = len(case_notes_list)

    for f in ["created_at", "updated_at", "client_occupation_accepted_at", "client_occupation_rejected_at"]:
        if isinstance(case.get(f), datetime):
            case[f] = case[f].isoformat()

    # Attach temporary grant metadata if caller is accessing via temporary grant (not permanent owner/admin/head)
    uid = str(current_user.get("id") or "")
    role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    secondaries = [str(x) for x in (case.get("secondary_case_managers") or [])]
    is_permanent = (
        is_admin_case_viewer(current_user)
        or role in ("admin", "admin_owner", "super_admin", "superadmin", "director", "case_manager_lead", "operations_head", "case_head")
        or str(case.get("case_manager_id") or "") == uid
        or uid in secondaries
        or str(case.get("client_id") or "") == uid
    )
    if not is_permanent and uid:
        now = datetime.now(timezone.utc)
        merged_perms = []
        effective_scope = None
        latest_exp = None
        granted_by = None
        async for g in db["case_access_grants"].find(
            {"case_id": case["id"], "user_id": uid, "revoked_at": None, "expires_at": {"$gt": now}},
            {"_id": 0},
        ).sort("created_at", -1):
            for p in (g.get("permissions") or []):
                if p not in merged_perms:
                    merged_perms.append(p)
            sc = g.get("resource_scope") or "case"
            if effective_scope is None or (effective_scope == "documents" and sc != "documents"):
                effective_scope = sc
            exp = g.get("expires_at")
            if exp and (latest_exp is None or exp > latest_exp):
                latest_exp = exp
            if not granted_by:
                granted_by = g.get("granted_by_email") or g.get("granted_by")

        if merged_perms:
            case["access_via_temporary_grant"] = True
            case["temporary_grant_permissions"] = merged_perms
            case["temporary_grant_resource_scope"] = effective_scope or "case"
            case["temporary_grant_expires_at"] = latest_exp.isoformat() if isinstance(latest_exp, datetime) else latest_exp
            case["temporary_grant_granted_by"] = granted_by

    def _sanitize_json_safe(val):
        if isinstance(val, dict):
            return {k: _sanitize_json_safe(v) for k, v in val.items() if k != "_id"}
        if isinstance(val, list):
            return [_sanitize_json_safe(v) for v in val]
        if isinstance(val, (datetime, date)):
            return val.isoformat()
        try:
            from bson import ObjectId
            if isinstance(val, ObjectId):
                return str(val)
        except Exception:
            pass
        return val

    return _sanitize_json_safe(case)


@router.post("/update-step")
async def update_step(request: StepUpdate, current_user: dict = Depends(get_current_user)):
    case = await cases_col.find_one({"$or": [{"id": request.case_id}, {"case_id": request.case_id}]}, {"_id": 0})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    await CaseAccessService.verify_case_access(case["id"], current_user, "case.update")

    effective_case_id = case.get("id") or request.case_id
    case_number = case.get("case_id")
    case_id_list = list({c for c in [request.case_id, effective_case_id, case_number] if c})

    # Get all steps for this case
    steps = await case_steps_col.find({"case_id": {"$in": case_id_list}}, {"_id": 0}).sort("step_order", 1).to_list(100)
    if not steps and case.get("steps"):
        steps = list(case["steps"])

    if not steps:
        product_id = case.get("product_id")
        wf_steps = []
        if product_id:
            wf_steps = await workflow_steps_col.find({"product_id": product_id}, {"_id": 0}).sort("step_order", 1).to_list(50)
        if not wf_steps and case.get("pre_assessment_id"):
            pa_obj = await pre_assessments_col.find_one({"id": case["pre_assessment_id"]}, {"_id": 0})
            if pa_obj and pa_obj.get("product_id"):
                wf_steps = await workflow_steps_col.find({"product_id": pa_obj["product_id"]}, {"_id": 0}).sort("step_order", 1).to_list(50)
        if not wf_steps and case.get("sale_id"):
            sa_obj = await db["sales"].find_one({"id": case["sale_id"]}, {"_id": 0})
            if sa_obj and sa_obj.get("product_id"):
                wf_steps = await workflow_steps_col.find({"product_id": sa_obj["product_id"]}, {"_id": 0}).sort("step_order", 1).to_list(50)
        if not wf_steps:
            first_step = await workflow_steps_col.find_one({}, {"_id": 0})
            if first_step and first_step.get("product_id"):
                wf_steps = await workflow_steps_col.find({"product_id": first_step["product_id"]}, {"_id": 0}).sort("step_order", 1).to_list(50)

        if wf_steps:
            steps = [
                {
                    "id": str(uuid.uuid4()),
                    "case_id": effective_case_id,
                    "step_name": ws.get("step_name") or ws.get("name", f"Step {i + 1}"),
                    "name": ws.get("name") or ws.get("step_name", f"Step {i + 1}"),
                    "step_order": ws.get("step_order", i + 1) or ws.get("order", i + 1),
                    "order": ws.get("order", i + 1) or ws.get("step_order", i + 1),
                    "description": ws.get("description", ""),
                    "status": "in_progress" if i == 0 else "pending",
                    "required_documents": ws.get("required_documents", []),
                    "sections": ws.get("sections", []),
                    "is_locked": False if i == 0 else True,
                    "is_locked_for_client": False if i == 0 else True,
                }
                for i, ws in enumerate(wf_steps)
            ]
            for s in steps:
                s_copy = dict(s)
                await case_steps_col.update_one(
                    {"case_id": effective_case_id, "step_order": s_copy.get("step_order", 1)},
                    {"$setOnInsert": s_copy},
                    upsert=True
                )
            steps = await case_steps_col.find({"case_id": {"$in": case_id_list}}, {"_id": 0}).sort("step_order", 1).to_list(100)

    def _norm_step(name: str) -> str:
        if not name:
            return ""
        return re.sub(r'^(?:step\s*)?\d+[\.\:\-\s]+', '', str(name), flags=re.IGNORECASE).strip().lower()

    req_step_raw = (request.step_name or "").strip()
    req_step_norm = _norm_step(req_step_raw)
    req_order_match = re.match(r'^(?:step\s*)?(\d+)', req_step_raw, flags=re.IGNORECASE)
    req_order = int(req_order_match.group(1)) if req_order_match else None

    current_step = None
    for s in steps:
        if s.get("step_name") == req_step_raw or s.get("name") == req_step_raw:
            current_step = s
            break
    if not current_step:
        for s in steps:
            if (s.get("step_name") or "").strip().lower() == req_step_raw.lower() or (s.get("name") or "").strip().lower() == req_step_raw.lower():
                current_step = s
                break
    if not current_step:
        for s in steps:
            if _norm_step(s.get("step_name")) == req_step_norm or _norm_step(s.get("name")) == req_step_norm:
                current_step = s
                break
    if not current_step and req_order is not None:
        for s in steps:
            if s.get("step_order") == req_order or s.get("order") == req_order:
                current_step = s
                break
    if not current_step and req_step_norm:
        for s in steps:
            s_norm = _norm_step(s.get("step_name")) or _norm_step(s.get("name"))
            if s_norm and (req_step_norm in s_norm or s_norm in req_step_norm):
                current_step = s
                break
    if not current_step:
        current_step = next((s for s in steps if s.get("status") in ["in_progress", "pending"]), steps[0] if steps else None)

    if not current_step:
        raise HTTPException(status_code=404, detail="Step not found")

    target_order = current_step.get("step_order", 1)

    # ENFORCEMENT: Cannot update a step if previous steps are not completed
    for s in steps:
        if s.get("step_order", 0) < target_order and s.get("status") != "completed":
            raise HTTPException(
                status_code=400,
                detail=f"Cannot update step '{request.step_name}' — previous step '{s.get('step_name')}' (Step {s.get('step_order')}) is not completed yet."
            )

    # ENFORCEMENT: If attempting to start or update a step at or beyond target_unlock_step, ensure 2nd installment is paid
    gate_info = await _unlock_and_check_installment_gate(case, current_user, target_step_order=target_order)
    target_unlock_step = gate_info.get("target_unlock_step", 4)
    if target_order >= target_unlock_step and request.status in ["in_progress", "completed"]:
        if gate_info["has_installment_plan"] and not gate_info["is_paid"]:
            pending_part = gate_info.get("pending_part", {})
            raise HTTPException(
                status_code=400,
                detail=f"Cannot advance to Step {target_order} — client's '{pending_part.get('label', '2nd Installment')}' (₹{pending_part.get('amount', 0):,.0f}) is still unpaid. Please wait for payment before proceeding."
            )

    # ENFORCEMENT: If marking as completed, check required documents for this step
    if request.status == "completed":
        ws = None
        if case.get("product_id"):
            ws_candidates = await workflow_steps_col.find(
                {"product_id": case.get("product_id")}, {"_id": 0}
            ).to_list(50)
            ws = next((w for w in ws_candidates if w.get("step_order") == target_order or _norm_step(w.get("step_name")) == req_step_norm), None)
        if not ws and case.get("pre_assessment_id"):
            pa_obj = await pre_assessments_col.find_one({"id": case["pre_assessment_id"]}, {"_id": 0})
            if pa_obj and pa_obj.get("product_id"):
                ws_candidates = await workflow_steps_col.find(
                    {"product_id": pa_obj["product_id"]}, {"_id": 0}
                ).to_list(50)
                ws = next((w for w in ws_candidates if w.get("step_order") == target_order or _norm_step(w.get("step_name")) == req_step_norm), None)

        mandatory_docs = []
        if ws:
            intake_file_fields = [
                f for s in ws.get("sections", [])
                for f in s.get("fields", [])
                if (f.get("field_type") == "file" or f.get("type") == "file")
            ]
            if intake_file_fields:
                mandatory_docs = [
                    {"doc_name": f.get("label") or f.get("name") or f.get("key", "")}
                    for f in intake_file_fields
                    if f.get("required", False) or f.get("is_mandatory", False)
                ]
            else:
                required_docs = ws.get("required_documents", [])
                mandatory_docs = [d for d in required_docs if d.get("is_mandatory", True)]

        if not mandatory_docs and current_step.get("required_documents"):
            mandatory_docs = [d for d in current_step.get("required_documents", []) if d.get("is_mandatory", True)]

        if mandatory_docs:
            doc_query_or = [{"case_id": {"$in": case_id_list}}]
            if case.get("client_id"):
                doc_query_or.append({"client_id": case["client_id"]})
                doc_query_or.append({"user_id": case["client_id"]})
            if case.get("client_email"):
                doc_query_or.append({"client_email": {"$regex": f"^{re.escape(case['client_email'])}$", "$options": "i"}})

            case_docs = await documents_col.find({"$or": doc_query_or}, {"_id": 0}).to_list(500)
            uploaded_names = [
                (d.get("document_type") or d.get("filename") or d.get("doc_name") or d.get("name") or "").lower().strip()
                for d in case_docs
            ]

            case_info_sheet = None
            if any("information sheet" in (req.get("doc_name") or "").lower() for req in mandatory_docs):
                info_sheet_query_or = [{"case_id": {"$in": case_id_list}}]
                if case.get("client_id"):
                    info_sheet_query_or.append({"client_id": case["client_id"]})
                case_info_sheet = await information_sheets_col.find_one({"$or": info_sheet_query_or}, {"_id": 0})

            for req in mandatory_docs:
                doc_name = req.get("doc_name", "").lower().strip()
                if not doc_name:
                    continue
                if "information sheet" in doc_name:
                    if case_info_sheet and (case_info_sheet.get("is_submitted") or case_info_sheet.get("status") in ("submitted", "completed")):
                        continue
                    if case_info_sheet:
                        ignored_keys = {"_id", "id", "case_id", "case_number", "client_id", "created_at", "updated_at", "change_history", "updated_by", "updated_by_role", "required_fields", "status", "is_submitted", "auto_filled_at", "auto_filled_by", "auto_filled_data"}
                        filled_count = sum(1 for k, v in case_info_sheet.items() if k not in ignored_keys and v and str(v).strip() and str(v).strip() not in ("null", "None"))
                        if filled_count >= 1:
                            continue
                    raise HTTPException(
                        status_code=400,
                        detail=f"Cannot complete step '{request.step_name}' — Client Information Sheet has not been completed by the client yet."
                    )

                found = any(doc_name in ut or ut in doc_name for ut in uploaded_names)
                if not found:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Cannot complete step '{request.step_name}' — required document '{req.get('doc_name')}' is missing. Please ensure all required documents are uploaded."
                    )

    step_id = current_step.get("id")
    step_filter_list = []
    if step_id:
        step_filter_list.append({"id": step_id})
    step_filter_list.append({"case_id": {"$in": case_id_list}, "step_order": target_order})
    if current_step.get("step_name"):
        step_filter_list.append({"case_id": {"$in": case_id_list}, "step_name": current_step.get("step_name")})

    await case_steps_col.update_many(
        {"$or": step_filter_list},
        {"$set": {
            "status": request.status,
            "notes": request.notes,
            "is_locked": False,
            "is_locked_for_client": False,
            "completed_at": datetime.now(timezone.utc).isoformat() if request.status == "completed" else None,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )

    next_step = None
    if request.status == "completed":
        current_order = target_order
        next_step = next((s for s in steps if s.get("step_order", 0) > current_order), None)

        if next_step:
            next_order = next_step.get("step_order", current_order + 1)
            next_gate = await _unlock_and_check_installment_gate(case, current_user, target_step_order=next_order)
            next_unlock_step = next_gate.get("target_unlock_step", 4)
            is_gated = (next_order >= next_unlock_step and next_gate["has_installment_plan"] and not next_gate["is_paid"])

            next_status = "pending" if is_gated else "in_progress"
            is_next_locked = True if is_gated else False

            next_step_id = next_step.get("id")
            next_filter_list = []
            if next_step_id:
                next_filter_list.append({"id": next_step_id})
            next_filter_list.append({"case_id": {"$in": case_id_list}, "step_order": next_order})
            if next_step.get("step_name"):
                next_filter_list.append({"case_id": {"$in": case_id_list}, "step_name": next_step.get("step_name")})

            await case_steps_col.update_many(
                {"$or": next_filter_list},
                {"$set": {
                    "status": next_status,
                    "is_locked": is_next_locked,
                    "is_locked_for_client": is_next_locked,
                    "started_at": datetime.now(timezone.utc).isoformat(),
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }}
            )

            await cases_col.update_many(
                {"$or": [{"id": {"$in": case_id_list}}, {"case_id": {"$in": case_id_list}}]},
                {"$set": {
                    "current_step": next_step.get("step_name"),
                    "current_step_order": next_order,
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }}
            )
        else:
            all_completed = all(s.get("status") == "completed" for s in steps if s.get("step_name") != current_step.get("step_name"))
            if all_completed:
                await cases_col.update_many(
                    {"$or": [{"id": {"$in": case_id_list}}, {"case_id": {"$in": case_id_list}}]},
                    {"$set": {"status": "completed", "updated_at": datetime.now(timezone.utc).isoformat()}}
                )

        # Update embedded steps list in cases_col if present
        embedded_steps = case.get("steps") or []
        if embedded_steps:
            for es in embedded_steps:
                es_order = es.get("step_order") or es.get("order")
                if es_order == target_order or _norm_step(es.get("step_name")) == req_step_norm:
                    es["status"] = "completed"
                    es["is_locked"] = False
                    es["is_locked_for_client"] = False
                elif next_step and (es_order == next_step.get("step_order") or _norm_step(es.get("step_name")) == _norm_step(next_step.get("step_name"))):
                    es["status"] = next_status
                    es["is_locked"] = is_next_locked
                    es["is_locked_for_client"] = is_next_locked
            await cases_col.update_many(
                {"$or": [{"id": {"$in": case_id_list}}, {"case_id": {"$in": case_id_list}}]},
                {"$set": {"steps": embedded_steps}}
            )

    await _log(current_user["id"], "update_step", "case", request.case_id, {"step_name": request.step_name, "status": request.status})

    # Milestone notification to client about step update & unlock
    if case.get("client_id"):
        client = await users_col.find_one({"id": case["client_id"]}, {"_id": 0})
        if client:
            if request.status == "completed" and next_step:
                milestone_msg = f"🎉 Milestone achieved! Step '{current_step.get('step_name', request.step_name)}' is complete. Step '{next_step.get('step_name')}' is now unlocked for you!"
            elif request.status == "completed":
                milestone_msg = f"🎉 Final milestone achieved! Step '{current_step.get('step_name', request.step_name)}' is complete."
            else:
                milestone_msg = f"Step '{current_step.get('step_name', request.step_name)}' has been updated to {request.status.replace('_', ' ')}."

            await create_notification(
                case["client_id"],
                f"Case Update: {case.get('case_id', '')}",
                milestone_msg,
                "milestone",
                request.case_id
            )
            await send_case_step_update_email(
                client.get("email", ""), client.get("name", ""),
                case.get("case_id", request.case_id), current_step.get("step_name", request.step_name), request.status
            )

    return {
        "message": "Step updated successfully",
        "step_name": current_step.get("step_name"),
        "status": request.status,
        "next_step": next_step.get("step_name") if next_step else None
    }


@router.put("/{case_id}/assign-manager")
async def assign_manager(case_id: str, case_manager_id: str, current_user: dict = Depends(get_current_user)):
    if not is_admin_case_viewer(current_user):
        raise HTTPException(status_code=403, detail="Admin only")
    
    case = await cases_col.find_one({"id": case_id})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    
    manager = await users_col.find_one({"id": case_manager_id})
    if not manager or not is_assignable_case_manager(manager):
        raise HTTPException(status_code=404, detail="Case manager not found")
    
    # Assign manager and activate case if it was pending assignment
    update_fields = {
        "case_manager_id": case_manager_id,
        "case_manager_name": manager.get("name", "Case Manager"),
    }
    if case.get("status") == "pending_assignment":
        update_fields["status"] = "active"
    
    await cases_col.update_one({"id": case_id}, {"$set": update_fields})
    
    await notifications_col.insert_one({
        "id": str(uuid.uuid4()), "user_id": case_manager_id,
        "title": "Case Assigned", "message": f"You have been assigned to case {case.get('case_id', '')}",
        "type": "case_assigned", "related_id": case_id,
        "read": False, "created_at": datetime.now(timezone.utc)
    })
    
    await _log(current_user["id"], "assign_case_manager", "case", case_id, {"case_manager_id": case_manager_id})
    await log_activity(current_user["id"], current_user["name"], "assigned_manager", "case", case_id,
        f"Assigned case manager {manager['name']} to case {case.get('case_number', case_id)}")
    return {"message": "Case manager reassigned successfully"}


@router.post("/request-document")
async def request_document(request: DocRequest, current_user: dict = Depends(get_current_user)):
    doc_req = {
        "id": str(uuid.uuid4()), "case_id": request.case_id,
        "document_name": request.document_name, "description": request.description,
        "step_order": request.step_order, "doc_type": request.doc_type,
        "status": "pending", "requested_by": current_user["id"],
        "created_at": datetime.now(timezone.utc)
    }
    await additional_doc_requests_col.insert_one(doc_req)
    return {"message": "Document requested successfully"}


@router.post("/{case_id}/custom-document-request")
async def custom_document_request(case_id: str, request: DocRequest, current_user: dict = Depends(get_current_user)):
    doc_req = {
        "id": str(uuid.uuid4()), "case_id": case_id,
        "document_name": request.document_name, "description": request.description,
        "step_order": request.step_order, "doc_type": request.doc_type,
        "status": "pending", "requested_by": current_user["id"],
        "created_at": datetime.now(timezone.utc)
    }
    await additional_doc_requests_col.insert_one(doc_req)
    
    case = await cases_col.find_one({"id": case_id}, {"_id": 0})
    if case:
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()), "user_id": case.get("client_id"),
            "title": "Document Requested",
            "message": f"A new document '{request.document_name}' has been requested",
            "type": "document_request", "related_id": case_id,
            "read": False, "created_at": datetime.now(timezone.utc)
        })
    return {"message": "Document requested successfully"}


# ==================== INFORMATION SHEET ====================

@router.get("/{case_id}/information-sheet")
async def get_information_sheet(case_id: str, current_user: dict = Depends(get_current_user)):
    case = await cases_col.find_one({
        "$or": [{"id": case_id}, {"case_id": case_id}, {"client_id": case_id}]
    }, {"_id": 0})
    effective_ids = [case_id]
    if case:
        if case.get("id"): effective_ids.append(case["id"])
        if case.get("case_id"): effective_ids.append(case["case_id"])
        if case.get("client_id"): effective_ids.append(case["client_id"])

    sheet = await information_sheets_col.find_one({
        "$or": [
            {"case_id": {"$in": effective_ids}},
            {"client_id": {"$in": effective_ids}}
        ]
    }, {"_id": 0})
    if not sheet:
        return {"exists": False, "data": {}, "required_fields": [], "completion": {}}

    for f in list(sheet.keys()):
        if isinstance(sheet.get(f), datetime):
            sheet[f] = sheet[f].isoformat()

    # Calculate field completion from all section fields
    required_fields = sheet.get("required_fields", [])
    filled_count = 0
    missing_fields = []
    for field in required_fields:
        val = sheet.get(field)
        if val and str(val).strip() and str(val).strip() != "null":
            filled_count += 1
        else:
            missing_fields.append(field)

    completion_pct = round((filled_count / len(required_fields)) * 100) if required_fields else 100

    return {
        "exists": True,
        "data": sheet,
        "required_fields": required_fields,
        "completion": {
            "total_fields": len(required_fields),
            "filled_count": filled_count,
            "missing_fields": missing_fields,
            "percentage": completion_pct,
            "is_complete": completion_pct == 100
        }
    }


# Complete field schema matching the Required Information Sheet document
INFO_SHEET_SCHEMA = {
    "sections": [
        {
            "id": "personal_details",
            "title": "Personal Details",
            "fields": [
                {"key": "given_names", "label": "Given Name(s)", "type": "text", "required": True},
                {"key": "family_name", "label": "Family Name", "type": "text", "required": True},
                {"key": "other_names", "label": "Other Names (if any)", "type": "text"},
                {"key": "gender", "label": "Gender", "type": "select", "options": ["Male", "Female", "Other"], "required": True},
                {"key": "date_of_birth", "label": "Date of Birth", "type": "date", "required": True},
                {"key": "country_of_birth", "label": "Country of Birth", "type": "text", "required": True},
                {"key": "city_of_birth", "label": "City/Town of Birth", "type": "text"},
                {"key": "address", "label": "Address for Communication", "type": "textarea", "required": True},
                {"key": "email", "label": "Email ID", "type": "text", "required": True},
                {"key": "contact_number", "label": "Contact Number", "type": "text", "required": True},
                {"key": "alternative_number", "label": "Alternative Number", "type": "text"},
                {"key": "aadhaar_number", "label": "Aadhaar Card Number", "type": "text"},
                {"key": "nationality", "label": "Nationality", "type": "text", "required": True},
                {"key": "passport_number", "label": "Passport No.", "type": "text", "required": True},
                {"key": "passport_issue_date", "label": "Passport Issue Date", "type": "date", "required": True},
                {"key": "passport_expiry_date", "label": "Passport Expiry Date", "type": "date", "required": True},
                {"key": "passport_place_of_issue", "label": "Passport Place of Issue", "type": "text"},
                {"key": "marital_status", "label": "Marital Status", "type": "select", "options": ["Single", "Married", "Divorced", "Widowed", "Separated"], "required": True},
                {"key": "spouse_name", "label": "Spouse Name (if married)", "type": "text"},
                {"key": "father_name", "label": "Father's Name", "type": "text", "required": True},
                {"key": "mother_name", "label": "Mother's Name", "type": "text", "required": True},
            ]
        },
        {
            "id": "family_chart",
            "title": "Family Chart",
            "fields": [
                {"key": "father_dob", "label": "Father's Date of Birth", "type": "date"},
                {"key": "father_place_of_birth", "label": "Father's Place of Birth", "type": "text"},
                {"key": "mother_dob", "label": "Mother's Date of Birth", "type": "date"},
                {"key": "mother_place_of_birth", "label": "Mother's Place of Birth", "type": "text"},
                {"key": "siblings_details", "label": "Siblings (Name, DOB, Place of Birth - one per line)", "type": "textarea"},
                {"key": "date_of_marriage", "label": "Date of Marriage", "type": "date"},
                {"key": "spouse_dob", "label": "Spouse Date of Birth", "type": "date"},
                {"key": "spouse_place_of_birth", "label": "Spouse Place of Birth", "type": "text"},
                {"key": "spouse_passport_number", "label": "Spouse Passport Number", "type": "text"},
                {"key": "spouse_passport_issue_date", "label": "Spouse Passport Issue Date", "type": "date"},
                {"key": "spouse_passport_expiry_date", "label": "Spouse Passport Expiry Date", "type": "date"},
                {"key": "spouse_passport_place", "label": "Spouse Passport Place of Issue", "type": "text"},
            ]
        },
        {
            "id": "dependent_children",
            "title": "Dependent Children",
            "repeatable": True, "max_entries": 20, "entry_prefix": "child",
            "entry_fields": [
                {"key": "name", "label": "Child Full Name", "type": "text"},
                {"key": "dob", "label": "Date of Birth", "type": "date"},
                {"key": "gender", "label": "Gender", "type": "select", "options": ["Male", "Female"]},
                {"key": "place_of_birth", "label": "Place of Birth", "type": "text"},
                {"key": "passport_number", "label": "Passport Number", "type": "text"},
                {"key": "passport_issue_date", "label": "Passport Issue Date", "type": "date"},
                {"key": "passport_expiry_date", "label": "Passport Expiry Date", "type": "date"},
                {"key": "migrating", "label": "Migrating with you?", "type": "select", "options": ["Yes", "No"]},
            ]
        },
        {
            "id": "migrating_dependents",
            "title": "Migrating Dependents (Spouse & Children)",
            "repeatable": True, "max_entries": 20, "entry_prefix": "dependent",
            "entry_fields": [
                {"key": "full_name", "label": "Full Name", "type": "text"},
                {"key": "relation", "label": "Relation with Main Applicant", "type": "text"},
                {"key": "gender", "label": "Gender", "type": "select", "options": ["Male", "Female"]},
                {"key": "migrating_with_you", "label": "Migrating with you?", "type": "select", "options": ["Yes", "No"]},
                {"key": "residing_country", "label": "Presently Residing in Country", "type": "text"},
                {"key": "resident_or_citizen", "label": "Permanent Resident or Citizen", "type": "text"},
                {"key": "postal_code", "label": "Postal Code", "type": "text"},
            ]
        },
        {
            "id": "qualifications",
            "title": "Qualifications",
            "repeatable": True, "max_entries": 20, "entry_prefix": "qualification",
            "entry_fields": [
                {"key": "name", "label": "Qualification Name", "type": "text"},
                {"key": "field_of_study", "label": "Major Field of Study", "type": "text"},
                {"key": "awarding_body", "label": "Awarding Body", "type": "text"},
                {"key": "institute_name", "label": "Institute Name", "type": "text"},
                {"key": "institute_address", "label": "Institute Address", "type": "text"},
                {"key": "course_length", "label": "Course Length", "type": "text"},
                {"key": "start_date", "label": "Course Start Date", "type": "date"},
                {"key": "end_date", "label": "Course End Date", "type": "date"},
                {"key": "award_date", "label": "Course Awarded Date", "type": "date"},
                {"key": "study_mode", "label": "Full Time / Part Time", "type": "select", "options": ["Full Time", "Part Time"]},
            ]
        },
        {
            "id": "employment",
            "title": "Employment History",
            "repeatable": True, "max_entries": 20, "entry_prefix": "employment",
            "entry_fields": [
                {"key": "business_name", "label": "Business/Company Name", "type": "text"},
                {"key": "address", "label": "Employment Address", "type": "text"},
                {"key": "website", "label": "Employer Website", "type": "text"},
                {"key": "job_title", "label": "Job Title", "type": "text"},
                {"key": "start_date", "label": "Start Date", "type": "date"},
                {"key": "end_date", "label": "End Date (leave blank if current)", "type": "date"},
                {"key": "working_hours", "label": "Working Hours (per week)", "type": "text"},
            ]
        },
    ]
}


@router.post("/{case_id}/information-sheet")
async def save_information_sheet(case_id: str, data: dict, current_user: dict = Depends(get_current_user)):
    case = await cases_col.find_one({
        "$or": [{"id": case_id}, {"case_id": case_id}, {"client_id": case_id}]
    })
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    
    target_case_id = case.get("id") or case_id
    client_id = case.get("client_id")
    case_number = case.get("case_id")
    
    data["case_id"] = target_case_id
    data["case_number"] = case_number
    data["client_id"] = client_id
    data["status"] = data.get("status") or "submitted"
    data["is_submitted"] = True
    data["updated_at"] = datetime.now(timezone.utc)
    data["updated_by"] = current_user["id"]
    data["updated_by_role"] = current_user["role"]
    
    existing = await information_sheets_col.find_one({
        "$or": [
            {"case_id": target_case_id},
            {"case_id": case_id},
            {"case_id": case_number} if case_number else {"_id": None},
            {"client_id": client_id} if client_id else {"_id": None}
        ]
    })
    if existing:
        # Track change history
        history_entry = {
            "changed_by": current_user["id"],
            "changed_by_name": current_user.get("name", ""),
            "changed_by_role": current_user["role"],
            "changed_at": datetime.now(timezone.utc).isoformat(),
            "changes_summary": data.get("changes_summary", "Updated information sheet")
        }
        await information_sheets_col.update_one({"_id": existing["_id"]}, {
            "$set": data,
            "$push": {"change_history": history_entry}
        })
    else:
        data["id"] = str(uuid.uuid4())
        data["created_at"] = datetime.now(timezone.utc)
        data["change_history"] = []
        await information_sheets_col.insert_one(data)
    
    # Mark information sheet status on case
    await cases_col.update_one(
        {"id": target_case_id},
        {"$set": {
            "has_information_sheet": True,
            "info_sheet_status": "submitted",
            "info_sheet_updated_at": datetime.now(timezone.utc).isoformat()
        }}
    )
    
    return {"message": "Information sheet saved successfully"}


@router.post("/{case_id}/request-info-sheet")
async def request_info_sheet(case_id: str, data: dict, current_user: dict = Depends(get_current_user)):
    """Case manager requests client to fill information sheet with specific required fields"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Admin or Case Manager only")

    case = await cases_col.find_one({"id": case_id}, {"_id": 0})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    message = data.get("message", "Please fill/update your information sheet.")
    required_fields = data.get("required_fields", [
        "full_name", "date_of_birth", "gender", "nationality", "passport_number",
        "passport_expiry", "address", "phone", "email", "education_level",
        "occupation", "employer", "marital_status", "work_experience_years"
    ])

    # Create notification for client
    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": case.get("client_id"),
        "title": "Information Sheet Required",
        "message": message,
        "type": "info_sheet_request",
        "related_id": case_id,
        "metadata": {"required_fields": required_fields},
        "read": False,
        "created_at": datetime.now(timezone.utc)
    })

    # Update case and info sheet with required fields
    await cases_col.update_one({"id": case_id}, {"$set": {
        "info_sheet_requested": True,
        "info_sheet_request_message": message,
        "info_sheet_requested_at": datetime.now(timezone.utc),
        "info_sheet_requested_by": current_user["id"],
        "info_sheet_required_fields": required_fields
    }})

    # Ensure info sheet exists with required_fields metadata
    existing = await information_sheets_col.find_one({"case_id": case_id})
    if not existing:
        await information_sheets_col.insert_one({
            "id": str(uuid.uuid4()),
            "case_id": case_id,
            "client_id": case.get("client_id"),
            "required_fields": required_fields,
            "status": "pending",
            "created_at": datetime.now(timezone.utc)
        })
    else:
        await information_sheets_col.update_one({"case_id": case_id}, {"$set": {
            "required_fields": required_fields,
            "status": "pending"
        }})

    return {"message": "Information sheet request sent to client", "required_fields": required_fields}


@router.get("/stats/my-stats")
async def get_my_stats(current_user: dict = Depends(get_current_user)):
    query = {}
    if current_user["role"] == "case_manager":
        query["case_manager_id"] = current_user["id"]
    elif current_user["role"] == "client":
        query["client_id"] = current_user["id"]
    
    total = await cases_col.count_documents(query)
    active = await cases_col.count_documents({**query, "status": "active"})
    completed = await cases_col.count_documents({**query, "status": "completed"})
    
    return {"total_cases": total, "active_cases": active, "completed_cases": completed}


@router.get("/workload/summary")
async def get_workload_summary(current_user: dict = Depends(get_current_user)):
    """Smart Workload Dashboard data for Case Manager"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Case Manager or Admin only")
    
    if is_admin_case_viewer(current_user):
        scoped_all_query = {}
        case_query = {"status": "active"}
    else:
        uid = str(current_user.get("id") or "")
        active_grants = await _get_active_case_grants_map(uid) if uid else {}
        scoped_all_query = _build_assigned_case_query(uid, granted_case_ids=list(active_grants.keys()))
        case_query = {"$and": [{"status": "active"}, scoped_all_query]}
    
    cases = await cases_col.find(case_query, {"_id": 0}).to_list(500)
    case_ids = [c["id"] for c in cases]
    
    # Pending document reviews
    pending_docs = await documents_col.find({
        "case_id": {"$in": case_ids},
        "status": "pending"
    }, {"_id": 0}).to_list(500)
    
    # Expiring documents
    from datetime import timedelta
    now = datetime.now(timezone.utc)
    soon = now + timedelta(days=30)
    expiring_docs = await documents_col.find({
        "case_id": {"$in": case_ids},
        "expiry_date": {"$exists": True, "$ne": None, "$lte": soon.isoformat() if isinstance(soon, datetime) else soon}
    }, {"_id": 0}).to_list(200)
    
    # Additional doc requests pending
    pending_requests = await additional_doc_requests_col.find({
        "case_id": {"$in": case_ids},
        "status": "pending"
    }, {"_id": 0}).to_list(200)
    
    # Steps nearing completion (in_progress)
    in_progress_steps = await case_steps_col.find({
        "case_id": {"$in": case_ids},
        "status": "in_progress"
    }, {"_id": 0}).to_list(500)
    
    # Build urgent tasks list
    urgent_tasks = []
    
    for doc in pending_docs:
        case = next((c for c in cases if c["id"] == doc.get("case_id")), {})
        urgent_tasks.append({
            "type": "doc_review",
            "priority": "high",
            "title": f"Review: {doc.get('document_type', 'Document')}",
            "subtitle": f"{case.get('client_name', '')} - {case.get('case_id', '')}",
            "case_id": doc.get("case_id"),
            "entity_id": doc.get("id"),
            "created_at": doc.get("uploaded_at", "")
        })
    
    for req in pending_requests:
        case = next((c for c in cases if c["id"] == req.get("case_id")), {})
        urgent_tasks.append({
            "type": "additional_doc",
            "priority": "medium",
            "title": f"Awaiting: {req.get('document_name', 'Document')}",
            "subtitle": f"{case.get('client_name', '')} - {case.get('case_id', '')}",
            "case_id": req.get("case_id"),
            "entity_id": req.get("id"),
            "created_at": req.get("requested_at", "")
        })
    
    for doc in expiring_docs:
        case = next((c for c in cases if c["id"] == doc.get("case_id")), {})
        urgent_tasks.append({
            "type": "expiry_alert",
            "priority": "critical" if doc.get("expiry_date", "") < now.isoformat() else "medium",
            "title": f"Expiry: {doc.get('document_type', 'Document')}",
            "subtitle": f"{case.get('client_name', '')} - Expires {doc.get('expiry_date', '')[:10]}",
            "case_id": doc.get("case_id"),
            "entity_id": doc.get("id"),
            "created_at": doc.get("expiry_date", "")
        })
    
    # Sort by priority
    priority_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    urgent_tasks.sort(key=lambda t: priority_order.get(t["priority"], 3))
    
    # Case distribution by status
    status_counts = {}
    all_cases = await cases_col.find(scoped_all_query, {"_id": 0, "status": 1}).to_list(1000)
    for c in all_cases:
        s = c.get("status", "unknown")
        status_counts[s] = status_counts.get(s, 0) + 1
    
    return {
        "active_cases": len(cases),
        "pending_reviews": len(pending_docs),
        "expiring_documents": len(expiring_docs),
        "pending_additional_docs": len(pending_requests),
        "in_progress_steps": len(in_progress_steps),
        "urgent_tasks": urgent_tasks[:20],
        "total_urgent": len(urgent_tasks),
        "case_distribution": status_counts
    }



# ============ PHASE 6A: BULK OPERATIONS ============

class BulkAdvanceRequest(BaseModel):
    case_ids: List[str]
    notes: str = ""


@router.post("/bulk-advance")
async def bulk_advance_cases(request: BulkAdvanceRequest, current_user: dict = Depends(get_current_user)):
    """Advance multiple cases to next step"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")
    results = []
    for cid in request.case_ids:
        try:
            case = await cases_col.find_one({"id": cid}, {"_id": 0})
            if not case:
                results.append({"case_id": cid, "status": "error", "message": "Not found"})
                continue
            steps = await case_steps_col.find({"case_id": cid}, {"_id": 0}).sort("step_order", 1).to_list(100)
            current = next((s for s in steps if s["status"] in ["pending", "in_progress"]), None)
            if not current:
                results.append({"case_id": cid, "status": "skipped", "message": "No pending step"})
                continue
            await case_steps_col.update_one({"id": current["id"]}, {"$set": {"status": "completed", "completed_at": datetime.now(timezone.utc), "notes": request.notes}})
            next_step = next((s for s in steps if s["step_order"] > current["step_order"]), None)
            if next_step:
                await case_steps_col.update_one({"id": next_step["id"]}, {"$set": {"status": "in_progress", "started_at": datetime.now(timezone.utc)}})
                await cases_col.update_one({"id": cid}, {"$set": {"current_step": next_step["step_name"], "current_step_order": next_step["step_order"]}})
            else:
                await cases_col.update_one({"id": cid}, {"$set": {"status": "completed", "completed_at": datetime.now(timezone.utc)}})
            await log_activity(current_user["id"], current_user["name"], "bulk_advance_step", "case", cid, {"step": current["step_name"]})
            results.append({"case_id": cid, "status": "advanced", "step": current["step_name"]})
        except Exception as e:
            results.append({"case_id": cid, "status": "error", "message": str(e)})
    return {"results": results, "advanced": sum(1 for r in results if r["status"] == "advanced")}


# ============ SLA/DEADLINE TRACKING ============

class SetStepDeadline(BaseModel):
    case_id: str
    step_name: str
    deadline: str
    sla_days: Optional[int] = None


@router.post("/set-step-deadline")
async def set_step_deadline(request: SetStepDeadline, current_user: dict = Depends(get_current_user)):
    """Set SLA deadline for a case step"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")
    step = await case_steps_col.find_one({"case_id": request.case_id, "step_name": request.step_name}, {"_id": 0})
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")
    await case_steps_col.update_one({"id": step["id"]}, {"$set": {"deadline": request.deadline, "sla_days": request.sla_days or 0}})
    await log_activity(current_user["id"], current_user["name"], "set_step_deadline", "case_step", step["id"], {"deadline": request.deadline})
    return {"message": "Deadline set", "step": request.step_name, "deadline": request.deadline}


# ============ AUTO CASE ASSIGNMENT ============

class AutoAssignRequest(BaseModel):
    case_id: str
    preferred_language: Optional[str] = None


@router.post("/auto-assign")
async def auto_assign_case(request: AutoAssignRequest, current_user: dict = Depends(get_current_user)):
    """Auto-assign case to least-loaded case manager, optionally matching language"""
    if not is_admin_case_viewer(current_user):
        raise HTTPException(status_code=403, detail="Admin only")
    case = await cases_col.find_one({"id": request.case_id}, {"_id": 0})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    candidate_users = await users_col.find(
        {"role": {"$nin": ["client", "partner"]}, "user_type": {"$nin": ["client", "external"]}},
        {"_id": 0},
    ).to_list(200)
    cms = [u for u in candidate_users if is_assignable_case_manager(u) and u.get("id")]
    if not cms:
        raise HTTPException(status_code=400, detail="No active case managers")
    # Count active cases per CM
    workloads = {}
    for cm in cms:
        count = await cases_col.count_documents({"case_manager_id": cm["id"], "status": "active"})
        workloads[cm["id"]] = {"count": count, "cm": cm}
    # Prefer language match if specified
    lang = request.preferred_language
    if lang:
        lang_cms = [cid for cid, w in workloads.items() if lang.lower() in [l.lower() for l in w["cm"].get("languages", [])]]
        if lang_cms:
            best = min(lang_cms, key=lambda cid: workloads[cid]["count"])
        else:
            best = min(workloads, key=lambda cid: workloads[cid]["count"])
    else:
        best = min(workloads, key=lambda cid: workloads[cid]["count"])
    chosen = workloads[best]["cm"]
    await cases_col.update_one(
        {"id": request.case_id},
        {"$set": {"case_manager_id": chosen["id"], "case_manager_name": chosen.get("name", "Case Manager"), "status": "active"}},
    )
    await create_notification(chosen["id"], "New Case Assigned", f"Case {case.get('case_id','')} auto-assigned to you", "case_assigned", request.case_id)
    await log_activity(current_user["id"], current_user["name"], "auto_assign_case", "case", request.case_id, {"assigned_to": chosen["name"], "workload": workloads[best]["count"]})
    return {"message": f"Case assigned to {chosen['name']}", "case_manager_id": chosen["id"], "case_manager_name": chosen["name"], "active_cases": workloads[best]["count"]}


# ============ CASE TRANSFER ============

class CaseTransferRequest(BaseModel):
    case_id: str
    to_case_manager_id: str
    reason: str = ""


@router.post("/transfer")
async def transfer_case(request: CaseTransferRequest, current_user: dict = Depends(get_current_user)):
    """Transfer case from one CM to another with history tracking"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")
    case = await cases_col.find_one({"id": request.case_id}, {"_id": 0})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")
    to_cm = await users_col.find_one({"id": request.to_case_manager_id}, {"_id": 0})
    if not to_cm or not is_assignable_case_manager(to_cm):
        raise HTTPException(status_code=404, detail="Target case manager not found")
    from_cm_id = case.get("case_manager_id", "")
    from_cm = await users_col.find_one({"id": from_cm_id}, {"_id": 0, "name": 1}) if from_cm_id else None
    transfer = {
        "id": str(uuid.uuid4()), "case_id": request.case_id,
        "from_cm_id": from_cm_id, "from_cm_name": from_cm["name"] if from_cm else "Unassigned",
        "to_cm_id": request.to_case_manager_id, "to_cm_name": to_cm["name"],
        "reason": request.reason, "transferred_by": current_user["id"],
        "transferred_by_name": current_user["name"], "created_at": datetime.now(timezone.utc)
    }
    await case_transfers_col.insert_one(transfer)
    transfer.pop("_id", None)
    await cases_col.update_one(
        {"id": request.case_id},
        {"$set": {"case_manager_id": request.to_case_manager_id, "case_manager_name": to_cm.get("name", "Case Manager")}},
    )
    await create_notification(request.to_case_manager_id, "Case Transferred", f"Case {case.get('case_id','')} transferred to you. Reason: {request.reason}", "case_transfer", request.case_id)
    if from_cm_id:
        await create_notification(from_cm_id, "Case Transferred", f"Case {case.get('case_id','')} transferred to {to_cm['name']}", "case_transfer", request.case_id)
    await log_activity(current_user["id"], current_user["name"], "transfer_case", "case", request.case_id, {"from": from_cm["name"] if from_cm else "None", "to": to_cm["name"]})
    return {"message": f"Case transferred to {to_cm['name']}", "transfer_id": transfer["id"]}


# ============ CLIENT OCCUPATION DECISION & PARTNER UPDATE ============

class ClientOccupationDecisionRequest(BaseModel):
    decision: str  # "accepted" | "rejected"
    suggested_code: Optional[str] = None
    suggested_title: Optional[str] = None
    suggested_assessing_body: Optional[str] = None
    notes: Optional[str] = None


@router.post("/{case_id}/client-occupation-decision")
async def handle_client_occupation_decision(
    case_id: str,
    payload: ClientOccupationDecisionRequest,
    current_user: dict = Depends(get_current_user)
):
    """Client accepts or rejects/suggests alternate occupation code for skills assessment"""
    case = await cases_col.find_one(
        {"$or": [
            {"id": case_id},
            {"case_id": case_id},
            {"pre_assessment_id": case_id}
        ]},
        {"_id": 0}
    )
    if not case:
        # If not in cases_col, check if this ID belongs to a pre-assessment
        pa = await pre_assessments_col.find_one(
            {"$or": [
                {"id": case_id},
                {"pa_number": case_id},
                {"pre_assessment_number": case_id},
                {"custom_id": case_id},
                {"case_id": case_id},
            ]},
            {"_id": 0}
        )
        if pa:
            from routers.pre_assessment import pa_client_occupation_decision, ClientOccupationDecisionPayload
            pa_payload = ClientOccupationDecisionPayload(
                decision=payload.decision,
                suggested_code=payload.suggested_code or "",
                suggested_title=payload.suggested_title or "",
                suggested_assessing_body=payload.suggested_assessing_body or "",
                notes=payload.notes or "",
            )
            return await pa_client_occupation_decision(
                pa_id=pa.get("id") or case_id,
                payload=pa_payload,
                current_user=current_user,
            )
        raise HTTPException(status_code=404, detail="Case not found")

    real_case_id = case.get("id") or case_id

    # Client role verification (match by ID, spouse_id, or email)
    if current_user["role"] == "client":
        user_id = current_user.get("id")
        user_email = (current_user.get("email") or "").lower()
        client_email = (case.get("client_email") or "").lower()
        spouse_email = (case.get("spouse_email") or "").lower()
        matches_id = user_id in (case.get("client_id"), case.get("spouse_id"))
        matches_email = user_email and (user_email == client_email or user_email == spouse_email)
        if not (matches_id or matches_email):
            raise HTTPException(status_code=403, detail="Access denied")

    now = datetime.now(timezone.utc)
    if payload.decision == "accepted":
        update_doc = {
            "client_occupation_review_status": "accepted",
            "client_occupation_accepted_at": now,
            "updated_at": now,
        }
        await cases_col.update_one({"id": real_case_id}, {"$set": update_doc})

        if case.get("pre_assessment_id"):
            await pre_assessments_col.update_one(
                {"id": case["pre_assessment_id"]},
                {"$set": {"client_occupation_review_status": "accepted", "updated_at": now}}
            )

        occ_desc = f"{case.get('occupation_code')} - {case.get('occupation_title')} ({case.get('assessing_authority_code')})"
        if case.get("partner_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": case["partner_id"],
                "title": "Client Accepted Occupation Code",
                "message": f"{case.get('client_name')} accepted occupation: {occ_desc}. Step 2 document checklist is now active.",
                "type": "client_accepted_occupation",
                "read": False,
                "created_at": now,
            })
        if case.get("case_manager_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": case["case_manager_id"],
                "title": "Client Accepted Occupation Code",
                "message": f"{case.get('client_name')} accepted occupation: {occ_desc}. Step 2 document collection started.",
                "type": "client_accepted_occupation",
                "read": False,
                "created_at": now,
            })

        return {"message": "Occupation code accepted successfully", "status": "accepted"}

    elif payload.decision == "rejected":
        update_doc = {
            "client_occupation_review_status": "rejected_by_client",
            "client_suggested_occupation_code": payload.suggested_code or "",
            "client_suggested_occupation_title": payload.suggested_title or "",
            "client_suggested_occupation_notes": payload.notes or "",
            "client_occupation_rejected_at": now,
            "updated_at": now,
        }
        await cases_col.update_one({"id": real_case_id}, {"$set": update_doc})

        if case.get("pre_assessment_id"):
            await pre_assessments_col.update_one(
                {"id": case["pre_assessment_id"]},
                {"$set": {
                    "client_occupation_review_status": "rejected_by_client",
                    "client_suggested_occupation_code": payload.suggested_code or "",
                    "client_suggested_occupation_title": payload.suggested_title or "",
                    "client_suggested_occupation_notes": payload.notes or "",
                    "updated_at": now
                }}
            )

        suggested_info = f" Suggested: {payload.suggested_code} - {payload.suggested_title}." if payload.suggested_code else ""
        notes_info = f" Client notes: {payload.notes}" if payload.notes else ""
        if case.get("partner_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": case["partner_id"],
                "title": "Client Requested Occupation Code Change",
                "message": f"{case.get('client_name')} requested to change occupation code.{suggested_info}{notes_info}",
                "type": "client_rejected_occupation",
                "read": False,
                "created_at": now,
            })
        if case.get("case_manager_id"):
            await notifications_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": case["case_manager_id"],
                "title": "Client Requested Occupation Code Change",
                "message": f"{case.get('client_name')} requested to change occupation code.{suggested_info}{notes_info}",
                "type": "client_rejected_occupation",
                "read": False,
                "created_at": now,
            })

        return {"message": "Occupation suggestion submitted to partner", "status": "rejected_by_client"}


class PartnerUpdateCaseOccupationRequest(BaseModel):
    occupation_code: str
    occupation_title: Optional[str] = None
    assessing_authority_code: Optional[str] = None
    notes: Optional[str] = None


@router.post("/{case_id}/partner-update-occupation")
async def partner_update_case_occupation(
    case_id: str,
    payload: PartnerUpdateCaseOccupationRequest,
    current_user: dict = Depends(get_current_user)
):
    """Partner updates case occupation (e.g. following client suggestion) and resets review status for client"""
    case = await cases_col.find_one({"id": case_id}, {"_id": 0})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    now = datetime.now(timezone.utc)
    update_data = {
        "occupation_code": payload.occupation_code,
        "occupation_title": payload.occupation_title or "",
        "assessing_authority_code": payload.assessing_authority_code or "",
        "client_occupation_review_status": "pending_client_review",
        "client_suggested_occupation_code": None,
        "client_suggested_occupation_title": None,
        "client_suggested_occupation_notes": None,
        "updated_at": now,
    }
    await cases_col.update_one({"id": case_id}, {"$set": update_data})

    if case.get("pre_assessment_id"):
        await pre_assessments_col.update_one(
            {"id": case["pre_assessment_id"]},
            {"$set": update_data}
        )

    if case.get("client_id"):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": case["client_id"],
            "title": "Occupation Code Updated",
            "message": f"Your occupation code has been updated to {payload.occupation_code} - {payload.occupation_title} ({payload.assessing_authority_code}). Please review and accept in your portal.",
            "type": "occupation_updated",
            "read": False,
            "created_at": now,
        })

    return {"message": "Occupation code updated successfully"}



@router.get("/transfer-history/{case_id}")
async def get_transfer_history(case_id: str, current_user: dict = Depends(get_current_user)):
    """Get transfer history for a case"""
    transfers = await case_transfers_col.find({"case_id": case_id}, {"_id": 0}).sort("created_at", -1).to_list(50)
    for t in transfers:
        if isinstance(t.get("created_at"), datetime):
            t["created_at"] = t["created_at"].isoformat()
    return transfers
