"""Step-wise Document Management Router
- Admin: Add/remove default documents per step
- CM: Request documents (step-level or additional)
- Client: View step-wise document requirements + upload
"""
import uuid
import json
import re
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
from core.database import (
    db, cases_col, users_col, products_col, documents_col, notifications_col,
    audit_logs_col, workflow_steps_col, case_steps_col, additional_doc_requests_col, pre_assessments_col, sales_col,
    information_sheets_col
)
from core.auth import get_current_user

router = APIRouter(prefix="/step-documents", tags=["Step Documents"])

doc_requests_col = db["document_requests"]


# ============ CM: REQUEST DOCUMENTS (STEP-LEVEL) ============

class StepDocRequest(BaseModel):
    case_id: str
    step_name: str
    doc_name: str
    is_mandatory: bool = True
    notes: str = ""
    tag: str = "mandatory"  # mandatory, optional, conditional


@router.post("/request-step-doc")
async def request_step_document(data: StepDocRequest, current_user: dict = Depends(get_current_user)):
    """CM requests a document within a specific step (client-specific)"""
    if current_user["role"] not in ["case_manager", "admin"]:
        raise HTTPException(status_code=403, detail="CM or Admin only")

    case = await cases_col.find_one({"$or": [{"id": data.case_id}, {"case_id": data.case_id}]}, {"_id": 0})
    target_case_id = (case and case.get("id")) or data.case_id
    step_clean = re.sub(r'^\d+[\.\s\-]+', '', data.step_name).strip()

    # Add to case_steps required_documents as CM-added
    step = await case_steps_col.find_one(
        {
            "$or": [{"case_id": data.case_id}, {"case_id": target_case_id}],
            "$or": [
                {"step_name": data.step_name},
                {"step_name": {"$regex": f"^{re.escape(data.step_name)}$", "$options": "i"}},
                {"step_name": {"$regex": f"^{re.escape(step_clean)}$", "$options": "i"}}
            ]
        },
        {"_id": 0}
    )
    if not step:
        # Create the step entry in case_steps_col so document can be added
        step = {
            "id": str(uuid.uuid4()),
            "case_id": target_case_id,
            "step_name": data.step_name,
            "step_order": 1,
            "status": "in_progress",
            "required_documents": [],
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        await case_steps_col.insert_one(step)

    existing_docs = step.get("required_documents", [])
    # Check if doc already exists (handle both 'doc_name' and 'name' fields)
    if any(_get_doc_name(d).lower() == data.doc_name.lower() for d in existing_docs):
        return {"message": f"Document '{data.doc_name}' already exists in step '{data.step_name}'"}

    new_doc = {
        "doc_name": data.doc_name,
        "is_mandatory": data.is_mandatory,
        "tag": data.tag,
        "notes": data.notes,
        "added_by": current_user["id"],
        "added_by_name": current_user.get("name", ""),
        "added_by_role": current_user["role"],
        "added_at": datetime.now(timezone.utc).isoformat(),
        "source": "cm_request",  # vs "admin_default"
    }

    await case_steps_col.update_one(
        {
            "$or": [{"case_id": data.case_id}, {"case_id": target_case_id}],
            "$or": [
                {"step_name": step.get("step_name")},
                {"step_name": data.step_name},
                {"id": step.get("id")}
            ]
        },
        {"$push": {"required_documents": new_doc}}
    )

    # Notify client
    if case and case.get("client_id"):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()), "user_id": case["client_id"],
            "title": "Document Requested",
            "message": f"'{data.doc_name}' required for step '{data.step_name}'",
            "type": "document_request", "read": False,
            "created_at": datetime.now(timezone.utc)
        })

    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()), "user_id": current_user["id"],
        "action": "step_doc_requested", "entity_type": "case_step",
        "entity_id": target_case_id,
        "new_value": {"step": data.step_name, "doc": data.doc_name, "client_id": (case and case.get("client_id"))},
        "created_at": datetime.now(timezone.utc)
    })

    return {"message": f"Document '{data.doc_name}' added to step '{data.step_name}'"}


# ============ CM: REQUEST ADDITIONAL DOCUMENTS (SEPARATE SECTION) ============

class AdditionalDocRequest(BaseModel):
    case_id: str
    doc_name: str
    is_mandatory: bool = True
    notes: str = ""
    tag: str = "mandatory"


@router.post("/request-additional")
async def request_additional_document(data: AdditionalDocRequest, current_user: dict = Depends(get_current_user)):
    """CM requests an additional document (not tied to any step)"""
    if current_user["role"] not in ["case_manager", "admin"]:
        raise HTTPException(status_code=403, detail="CM or Admin only")

    case = await cases_col.find_one({"id": data.case_id}, {"_id": 0})
    if not case:
        raise HTTPException(status_code=404, detail="Case not found")

    request_doc = {
        "id": str(uuid.uuid4()),
        "case_id": data.case_id,
        "client_id": case.get("client_id", ""),
        "doc_name": data.doc_name,
        "is_mandatory": data.is_mandatory,
        "tag": data.tag,
        "notes": data.notes,
        "status": "pending",  # pending, uploaded, verified, rejected
        "requested_by": current_user["id"],
        "requested_by_name": current_user.get("name", ""),
        "section": "additional",  # separate from step docs
        "created_at": datetime.now(timezone.utc),
    }
    await doc_requests_col.insert_one(request_doc)
    request_doc.pop("_id", None)

    # Notify client
    if case.get("client_id"):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()), "user_id": case["client_id"],
            "title": "Additional Document Requested",
            "message": f"'{data.doc_name}' has been requested for your case.",
            "type": "additional_doc_request", "read": False,
            "created_at": datetime.now(timezone.utc)
        })

    return {"message": f"Additional document '{data.doc_name}' requested", "id": request_doc["id"]}


# ============ HELPER: normalize doc_name from both "doc_name" and "name" ============

def _get_doc_name(rd: dict) -> str:
    """Get document name from either 'doc_name' or 'name' field"""
    return rd.get("doc_name") or rd.get("name") or ""


def get_assessing_body_documents(occupation_code: str, assessing_authority: str, country: str = "AU") -> list:
    """Generate official dynamic document checklist tailored to the assessing authority and occupation code"""
    auth = (assessing_authority or "").upper().strip()
    occ_str = f" for ANZSCO {occupation_code}" if occupation_code else ""
    
    docs = [
        {
            "doc_name": "International Passport (Bio & Address Pages)",
            "key": "passport_bio",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": "Clear color copy of passport bio page valid for at least 6 months.",
            "description": "Clear color copy of passport bio page valid for at least 6 months.",
            "source": "assessing_body_checklist"
        },
        {
            "doc_name": "Educational Degree / Qualification Certificate",
            "key": "degree_certificate",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": f"Final degree / diploma certificate awarded by recognized university{occ_str}.",
            "description": f"Final degree / diploma certificate awarded by recognized university{occ_str}.",
            "source": "assessing_body_checklist"
        },
        {
            "doc_name": "Academic Transcripts & Marksheets",
            "key": "academic_transcripts",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": "Semester-wise official mark sheets / transcripts showing all subjects and grades.",
            "description": "Semester-wise official mark sheets / transcripts showing all subjects and grades.",
            "source": "assessing_body_checklist"
        },
        {
            "doc_name": f"Employment Reference Letter ({auth or 'Assessing Body'} format)",
            "key": "employment_reference_letters",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": f"Official letterhead service certificate signed by HR/Manager stating exact job title, dates, hours/week, and 5+ core ANZSCO responsibilities.",
            "description": f"Official letterhead service certificate signed by HR/Manager stating exact job title, dates, hours/week, and 5+ core ANZSCO responsibilities.",
            "source": "assessing_body_checklist"
        },
        {
            "doc_name": "Salary Payslips / Payment Evidence",
            "key": "salary_payslips",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": "First and last 3 payslips for each declared employment period.",
            "description": "First and last 3 payslips for each declared employment period.",
            "source": "assessing_body_checklist"
        },
        {
            "doc_name": "Bank Statements (Showing Regular Salary Credits)",
            "key": "bank_statements_salary",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": "Official stamped bank statements verifying consistent salary deposit from employer.",
            "description": "Official stamped bank statements verifying consistent salary deposit from employer.",
            "source": "assessing_body_checklist"
        },
        {
            "doc_name": "Comprehensive CV / Resume",
            "key": "comprehensive_cv",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": "Detailed chronological resume covering full work history and technical competencies.",
            "description": "Detailed chronological resume covering full work history and technical competencies.",
            "source": "assessing_body_checklist"
        },
        {
            "doc_name": "Income Tax Returns / Form 16 / Tax Summary",
            "key": "tax_returns_form16",
            "field_type": "file",
            "is_mandatory": False,
            "mandatory": False,
            "tag": "optional",
            "notes": "Annual income tax returns or official government tax assessment summary.",
            "description": "Annual income tax returns or official government tax assessment summary.",
            "source": "assessing_body_checklist"
        }
    ]

    # Specific Assessing Body Additions
    if "ACS" in auth:
        docs.append({
            "doc_name": "ACS ICT Roles & Technologies Breakdown",
            "key": "acs_ict_roles",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": "Detailed statement of programming languages, architectures, and ICT skills applied in projects.",
            "description": "Detailed statement of programming languages, architectures, and ICT skills applied in projects.",
            "source": "assessing_body_checklist"
        })
    elif "VETASSESS" in auth:
        docs.append({
            "doc_name": "Organizational Hierarchy Chart",
            "key": "vetassess_org_chart",
            "field_type": "file",
            "is_mandatory": False,
            "mandatory": False,
            "tag": "conditional",
            "notes": "Company organization structure chart highlighting applicant's position and reporting hierarchy.",
            "description": "Company organization structure chart highlighting applicant's position and reporting hierarchy.",
            "source": "assessing_body_checklist"
        })
    elif "ENGINEER" in auth or "EA" == auth:
        docs.extend([
            {
                "doc_name": "Career Episode Reports (3 CDR Episodes)",
                "key": "ea_cdr_episodes",
                "field_type": "file",
                "is_mandatory": True,
                "mandatory": True,
                "tag": "mandatory",
                "notes": "Three career episodes demonstrating application of engineering knowledge.",
                "description": "Three career episodes demonstrating application of engineering knowledge.",
                "source": "assessing_body_checklist"
            },
            {
                "doc_name": "Continuous Professional Development (CPD) Statement",
                "key": "ea_cpd_statement",
                "field_type": "file",
                "is_mandatory": True,
                "mandatory": True,
                "tag": "mandatory",
                "notes": "List of post-graduation professional courses, workshops, and technical training.",
                "description": "List of post-graduation professional courses, workshops, and technical training.",
                "source": "assessing_body_checklist"
            }
        ])
    elif "TRA" in auth:
        docs.append({
            "doc_name": "Trade Certificate & Apprenticeship Logbook",
            "key": "tra_logbook",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": "Official trade certificate, apprenticeship deed or practical workplace logbook.",
            "description": "Official trade certificate, apprenticeship deed or practical workplace logbook.",
            "source": "assessing_body_checklist"
        })
    elif "ANMAC" in auth:
        docs.append({
            "doc_name": "Nursing Council Registration License",
            "key": "anmac_license",
            "field_type": "file",
            "is_mandatory": True,
            "mandatory": True,
            "tag": "mandatory",
            "notes": "Current valid nursing registration/license certificate from official nursing council.",
            "description": "Current valid nursing registration/license certificate from official nursing council.",
            "source": "assessing_body_checklist"
        })

    return docs


def extract_auth_code_or_name(val):
    if not val:
        return ""
    if isinstance(val, dict):
        return val.get("code") or val.get("short_name") or val.get("name") or val.get("full_name") or ""
    if isinstance(val, list):
        for item in val:
            extracted = extract_auth_code_or_name(item)
            if extracted:
                return extracted
        return ""
    return str(val).strip()


async def get_assessing_body_documents_db(occupation_code: str = "", assessing_authority_code: str = "", country: str = "AU") -> list:
    """Fetch assessing body checklist dynamically from DB (matching AuthoritiesAdmin / documents_required_common), with fallback."""
    auth_name = extract_auth_code_or_name(assessing_authority_code)
    if not auth_name and occupation_code:
        occ = await db["occupation_master"].find_one({"code": occupation_code, "country_code": country}, {"_id": 0})
        if occ:
            auth_name = extract_auth_code_or_name(occ.get("assessing_authority") or occ.get("assessing_body"))

    auth_doc = None
    if auth_name:
        query = {
            "$or": [
                {"code": {"$regex": f"^{re.escape(auth_name)}$", "$options": "i"}},
                {"short_name": {"$regex": f"^{re.escape(auth_name)}$", "$options": "i"}},
                {"full_name": {"$regex": f"^{re.escape(auth_name)}$", "$options": "i"}},
                {"name": {"$regex": f"^{re.escape(auth_name)}$", "$options": "i"}},
                {"aliases": {"$regex": f"^{re.escape(auth_name)}$", "$options": "i"}}
            ]
        }
        auth_doc = await db["assessing_authorities"].find_one(query, {"_id": 0})
        if not auth_doc and " " in auth_name:
            first_word = auth_name.split()[0]
            auth_doc = await db["assessing_authorities"].find_one({
                "$or": [
                    {"code": {"$regex": f"^{re.escape(first_word)}$", "$options": "i"}},
                    {"aliases": {"$regex": f"{re.escape(first_word)}", "$options": "i"}}
                ]
            }, {"_id": 0})

    if auth_doc:
        raw_docs = auth_doc.get("documents_required_common") or auth_doc.get("documents_required") or auth_doc.get("document_checklist") or []
        if raw_docs:
            formatted_docs = []
            auth_code_display = auth_doc.get("code") or auth_doc.get("short_name") or auth_name
            for doc_item in raw_docs:
                d_name = doc_item.get("name") or doc_item.get("doc_name") if isinstance(doc_item, dict) else str(doc_item).strip()
                if not d_name:
                    continue
                is_mand = doc_item.get("is_mandatory", True) if isinstance(doc_item, dict) else True
                tag = doc_item.get("tag", "mandatory" if is_mand else "optional") if isinstance(doc_item, dict) else "mandatory"
                notes = doc_item.get("notes") or doc_item.get("description") or f"Required by {auth_code_display} for skills assessment." if isinstance(doc_item, dict) else f"Required by {auth_code_display} for skills assessment."
                formatted_docs.append({
                    "doc_name": d_name,
                    "key": re.sub(r'[^a-zA-Z0-9_]', '', d_name.lower().replace(" ", "_")),
                    "label": d_name,
                    "field_type": "file",
                    "is_mandatory": is_mand,
                    "mandatory": is_mand,
                    "tag": tag,
                    "notes": notes,
                    "description": notes,
                    "source": "assessing_body_checklist",
                    "filled_by": "client"
                })
            if formatted_docs:
                return formatted_docs

    return get_assessing_body_documents(occupation_code, assessing_authority_code, country)


# ============ GET STEP-WISE DOCUMENT VIEW (CLIENT + CM) ============

@router.get("/case/{case_id}")
async def get_stepwise_documents(case_id: str, current_user: dict = Depends(get_current_user)):
    """Get complete step-wise document structure for a case.
    Merges admin-default docs from workflow_steps with case-specific docs from case_steps.
    """
    case = None
    if case_id and str(case_id).strip() not in ("default", "none", "null", "undefined"):
        case = await cases_col.find_one({"id": case_id}, {"_id": 0})
        if not case:
            case = await cases_col.find_one({
                "$or": [
                    {"client_id": case_id},
                    {"client_email": {"$regex": f"^{re.escape(str(case_id))}$", "$options": "i"}},
                    {"email": {"$regex": f"^{re.escape(str(case_id))}$", "$options": "i"}},
                    {"pre_assessment_id": case_id},
                    {"sale_id": case_id},
                ]
            }, {"_id": 0})

    if not case and current_user:
        u_id = str(current_user.get("id") or current_user.get("_id") or "")
        u_email = (current_user.get("email") or "").strip().lower()
        email_regex = {"$regex": f"^{re.escape(u_email)}$", "$options": "i"} if u_email else None
        or_list = []
        if u_id:
            or_list.extend([{"client_id": u_id}, {"spouse_id": u_id}, {"user_id": u_id}])
        if email_regex:
            or_list.extend([{"client_email": email_regex}, {"spouse_email": email_regex}, {"email": email_regex}])
        if or_list:
            case = await cases_col.find_one({"$or": or_list}, {"_id": 0})

    if not case:
        u_id = str(current_user.get("id") or current_user.get("_id") or "") if current_user else ""
        u_email = (current_user.get("email") or "").strip().lower() if current_user else ""
        email_regex = {"$regex": f"^{re.escape(u_email)}$", "$options": "i"} if u_email else None
        pa = None
        sa = None
        if email_regex:
            pa = await pre_assessments_col.find_one({"$or": [{"email": email_regex}, {"client_email": email_regex}]}, {"_id": 0})
            sa = await db["sales_assessments"].find_one({"$or": [{"lead_email": email_regex}, {"email": email_regex}, {"client_email": email_regex}]}, {"_id": 0})
        
        case = {
            "id": case_id if case_id and str(case_id).strip() not in ("default", "none", "null", "undefined") else ((pa and pa.get("id")) or str(uuid.uuid4())),
            "client_id": u_id,
            "client_name": current_user.get("name", "Client") if current_user else "Client",
            "client_email": u_email,
            "product_name": (pa and pa.get("product_name")) or (sa and sa.get("product_name")) or "Australia PR",
            "country": (pa and pa.get("country")) or (sa and sa.get("country")) or "Australia",
            "service_type": "PR",
            "status": "active",
            "current_step": "Profile Creation",
            "current_step_order": 1,
            "occupation_code": (pa and (pa.get("occupation_code") or pa.get("suggested_occupation_code"))) or (sa and (sa.get("occupation", {}).get("code") if isinstance(sa.get("occupation"), dict) else sa.get("occupation_code"))) or "",
            "occupation_title": (pa and (pa.get("occupation_title") or pa.get("suggested_occupation_title"))) or (sa and (sa.get("occupation", {}).get("title") if isinstance(sa.get("occupation"), dict) else sa.get("occupation_title"))) or "",
            "assessing_authority_code": (pa and (pa.get("assessing_authority_code") or pa.get("suggested_assessing_authority_code"))) or "",
            "client_occupation_review_status": "pending_client_review",
            "is_virtual": True
        }

    # Fallback to linked pre-assessment if case lacks occupation details
    if not case.get("occupation_code") and case.get("pre_assessment_id"):
        pa_obj = await db["pre_assessments"].find_one({"id": case["pre_assessment_id"]}, {"_id": 0})
        if pa_obj:
            case["occupation_code"] = pa_obj.get("occupation_code") or pa_obj.get("suggested_occupation_code") or ""
            case["occupation_title"] = pa_obj.get("occupation_title") or pa_obj.get("suggested_occupation_title") or ""
            case["assessing_authority_code"] = pa_obj.get("assessing_authority_code") or pa_obj.get("suggested_assessing_authority_code") or ""
            if not case.get("client_occupation_review_status"):
                case["client_occupation_review_status"] = pa_obj.get("client_occupation_review_status") or "pending_client_review"

    # Access check
    if current_user and current_user.get("role") == "client" and not case.get("is_virtual"):
        c_id = str(current_user.get("id") or current_user.get("_id") or "")
        c_email = (current_user.get("email") or "").strip().lower()
        allowed = (
            (c_id and (c_id == case.get("client_id") or c_id == case.get("spouse_id")))
            or (c_email and (c_email == (case.get("client_email") or "").strip().lower() or c_email == (case.get("spouse_email") or "").strip().lower() or c_email == (case.get("email") or "").strip().lower()))
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Access denied")

    effective_case_id = case.get("id") or case_id

    # Get case steps
    case_steps = await case_steps_col.find(
        {"$or": [{"case_id": case_id}, {"case_id": effective_case_id}]}, {"_id": 0}
    ).sort("step_order", 1).to_list(50)

    # Get latest admin-defined workflow steps for this product
    product_id = case.get("product_id", "")
    admin_wf_steps = []
    if product_id:
        admin_wf_steps = await workflow_steps_col.find(
            {"product_id": product_id}, {"_id": 0}
        ).sort("step_order", 1).to_list(50)

    # Fallback product resolution if no workflow steps found directly
    if not admin_wf_steps:
        # Check linked pre-assessment
        if case.get("pre_assessment_id"):
            pa_doc = await pre_assessments_col.find_one({"id": case["pre_assessment_id"]}, {"_id": 0})
            if pa_doc and pa_doc.get("product_id"):
                product_id = pa_doc["product_id"]
                admin_wf_steps = await workflow_steps_col.find(
                    {"product_id": product_id}, {"_id": 0}
                ).sort("step_order", 1).to_list(50)

        # Check linked sale
        if not admin_wf_steps and case.get("sale_id"):
            sale_doc = await sales_col.find_one({"id": case["sale_id"]}, {"_id": 0})
            if sale_doc and sale_doc.get("product_id"):
                product_id = sale_doc["product_id"]
                admin_wf_steps = await workflow_steps_col.find(
                    {"product_id": product_id}, {"_id": 0}
                ).sort("step_order", 1).to_list(50)

        # Match product by name or country
        if not admin_wf_steps:
            prod_name = case.get("product_name") or case.get("service_type") or ""
            prod_country = case.get("country") or "Australia"
            prod_match = None
            if prod_name:
                prod_match = await products_col.find_one({
                    "name": {"$regex": f"^{re.escape(prod_name)}$", "$options": "i"}
                }, {"_id": 0})
            if not prod_match and prod_country:
                prod_match = await products_col.find_one({
                    "name": {"$regex": f"{re.escape(prod_country)}", "$options": "i"}
                }, {"_id": 0})
                if not prod_match:
                    prod_match = await products_col.find_one({
                        "country": {"$regex": f"^{re.escape(prod_country)}$", "$options": "i"}
                    }, {"_id": 0})
            if prod_match:
                product_id = prod_match.get("id")
                admin_wf_steps = await workflow_steps_col.find(
                    {"product_id": product_id}, {"_id": 0}
                ).sort("step_order", 1).to_list(50)

        # Fallback to any workflow steps in DB if still empty
        if not admin_wf_steps:
            first_step = await workflow_steps_col.find_one({}, {"_id": 0})
            if first_step and first_step.get("product_id"):
                admin_wf_steps = await workflow_steps_col.find(
                    {"product_id": first_step["product_id"]}, {"_id": 0}
                ).sort("step_order", 1).to_list(50)

    if not case_steps:
        if case.get("steps"):
            case_steps = case["steps"]
        elif admin_wf_steps:
            case_steps = [
                {
                    "id": str(uuid.uuid4()),
                    "case_id": effective_case_id,
                    "step_name": aws.get("step_name") or aws.get("name", f"Step {i + 1}"),
                    "name": aws.get("name") or aws.get("step_name", f"Step {i + 1}"),
                    "step_order": aws.get("step_order", i + 1) or aws.get("order", i + 1),
                    "order": aws.get("order", i + 1) or aws.get("step_order", i + 1),
                    "description": aws.get("description", ""),
                    "status": "in_progress" if i == 0 else "pending",
                    "required_documents": aws.get("required_documents", []),
                    "sections": aws.get("sections", []),
                    "is_locked": False if i == 0 else True,
                    "is_locked_for_client": False if i == 0 else True,
                }
                for i, aws in enumerate(admin_wf_steps)
            ]
            for s in case_steps:
                s_copy = dict(s)
                await case_steps_col.update_one(
                    {"case_id": effective_case_id, "step_order": s_copy.get("step_order", 1)},
                    {"$setOnInsert": s_copy},
                    upsert=True
                )

    # Build lookup: step_name -> admin default required_documents
    admin_docs_by_step = {}

    for aws in admin_wf_steps:
        step_name = aws.get("step_name", "")
        intake_documents = []

        # 1. Include default required_documents on workflow step (e.g. Passport, Education Certs, etc.)
        for rd in aws.get("required_documents", []):
            d_name = _get_doc_name(rd)
            if not d_name:
                continue
            is_mand = rd.get("is_mandatory", rd.get("mandatory", True)) if isinstance(rd, dict) else True
            tag = rd.get("tag", "mandatory" if is_mand else "optional") if isinstance(rd, dict) else "mandatory"
            notes = rd.get("notes", rd.get("description", "")) if isinstance(rd, dict) else ""
            intake_documents.append({
                "key": d_name.lower().replace(" ", "_"),
                "doc_name": d_name,
                "label": d_name,
                "field_type": "file",
                "is_mandatory": is_mand,
                "mandatory": is_mand,
                "tag": tag,
                "notes": notes,
                "description": notes,
                "source": "admin_default",
                "filled_by": "client",
            })

        # 2. Include intake form sections & fields from Workflow Builder
        for section in aws.get("sections", []):
            for field in section.get("fields", []):
                filled_by = field.get("filled_by", "client")

                # Non-file CM-only text fields stay hidden from client
                if (
                    current_user["role"] == "client"
                    and filled_by not in ("client", "both")
                    and field.get("field_type") != "file"
                    and not field.get("is_locked_until_paid")
                ):
                    continue

                f_label = field.get("label") or field.get("doc_name") or field.get("key", "")
                if not f_label:
                    continue

                # Avoid duplicate if already added
                if any(d["doc_name"].lower() == f_label.lower() for d in intake_documents):
                    continue

                intake_documents.append({
                    "key": field.get("key", ""),
                    "doc_name": f_label,
                    "label": f_label,
                    "field_type": field.get("field_type", "text"),
                    "options": field.get("options", []),
                    "is_mandatory": field.get("required", False),
                    "mandatory": field.get("required", False),
                    "tag": (
                        "mandatory"
                        if field.get("required", False)
                        else "optional"
                    ),
                    "notes": field.get("help_text", ""),
                    "description": field.get("help_text", ""),
                    "source": "intake_form",
                    "filled_by": filled_by,
                    "is_locked_until_paid": bool(field.get("is_locked_until_paid") or field.get("payment_locked")),
                })

        # Also merge from required_documents if not already in intake_documents
        existing_doc_names = {d["doc_name"].lower().strip() for d in intake_documents if d.get("doc_name")}
        for req_doc in aws.get("required_documents", []):
            req_name = _get_doc_name(req_doc)
            if req_name and req_name.lower().strip() not in existing_doc_names:
                intake_documents.append({
                    "key": f"doc_{req_name.lower().replace(' ', '_')}",
                    "doc_name": req_name,
                    "label": req_name,
                    "field_type": "file",
                    "options": [],
                    "is_mandatory": req_doc.get("mandatory", req_doc.get("is_mandatory", True)),
                    "mandatory": req_doc.get("mandatory", req_doc.get("is_mandatory", True)),
                    "tag": "mandatory" if req_doc.get("mandatory", req_doc.get("is_mandatory", True)) else "optional",
                    "notes": req_doc.get("description", req_doc.get("notes", "")),
                    "description": req_doc.get("description", req_doc.get("notes", "")),
                    "source": "workflow_req_doc",
                    "filled_by": "client",
                    "is_locked_until_paid": bool(req_doc.get("is_locked_until_paid") or req_doc.get("payment_locked")),
                })

        admin_docs_by_step[step_name] = intake_documents
    doc_query_ids = [case_id, effective_case_id]
    if case.get("id"):
        doc_query_ids.append(case["id"])
    doc_query_or = [{"case_id": {"$in": doc_query_ids}}]
    if case.get("client_id"):
        doc_query_or.append({"client_id": case["client_id"]})
        doc_query_or.append({"user_id": case["client_id"]})
    if case.get("client_email"):
        doc_query_or.append({"client_email": {"$regex": f"^{re.escape(case['client_email'])}$", "$options": "i"}})

    uploaded_docs = await documents_col.find(
        {"$or": doc_query_or}, {"_id": 0, "file_path": 0}
    ).sort("uploaded_at", -1).to_list(500)

    for d in uploaded_docs:
        for f in ["uploaded_at", "reviewed_at", "expiry_date"]:
            if isinstance(d.get(f), datetime):
                d[f] = d[f].isoformat()

    # Get additional doc requests
    additional_requests = await doc_requests_col.find(
        {"$or": [{"case_id": {"$in": doc_query_ids}}]}, {"_id": 0}
    ).sort("created_at", 1).to_list(100)

    # Also fetch from the legacy additional_doc_requests collection
    legacy_requests = await additional_doc_requests_col.find(
        {"$or": [{"case_id": {"$in": doc_query_ids}}]}, {"_id": 0}
    ).sort("created_at", 1).to_list(100)

    # Merge legacy requests (avoid duplicates by id)
    existing_ids = {r.get("id") for r in additional_requests}
    for lr in legacy_requests:
        if lr.get("id") not in existing_ids:
            # Normalize field names
            lr["doc_name"] = lr.get("doc_name") or lr.get("document_name") or ""
            lr["notes"] = lr.get("notes") or lr.get("description") or ""
            lr["requested_by_name"] = lr.get("requested_by_name") or lr.get("requested_by") or ""
            lr["is_mandatory"] = lr.get("is_mandatory", True)
            lr["tag"] = lr.get("tag", "mandatory")
            lr["section"] = "additional"
            additional_requests.append(lr)

    for r in additional_requests:
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
        matching_additional_docs = [
            d for d in uploaded_docs
            if d.get("additional_request_id") == r.get("id")
            or (d.get("document_type") or "").strip().lower() == (r.get("doc_name") or "").strip().lower()
        ]
        r["uploaded_docs"] = matching_additional_docs
        r["uploaded_doc"] = matching_additional_docs[0] if matching_additional_docs else None

    # Build step-wise structure by merging admin defaults + case-specific docs
    sorted_case_steps = sorted(case_steps, key=lambda x: x.get("step_order", 0))
    current_step_order = case.get("current_step_order") or 1

    # Check linked PA payment parts for installment gates and full payment status
    pa = None
    if case.get("pre_assessment_id"):
        pa = await pre_assessments_col.find_one({"id": case["pre_assessment_id"]}, {"_id": 0})
    sale = None
    if case.get("sale_id"):
        sale = await sales_col.find_one({"id": case["sale_id"]}, {"_id": 0})
    elif case.get("client_id"):
        sale = await sales_col.find_one({"client_id": case["client_id"]}, {"_id": 0})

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

    # Overall full payment check for locked documents
    is_case_fully_paid = True
    pending_payment_amount = 0.0
    sale_id_for_pay = (sale and sale.get("id")) or case.get("sale_id") or (pa and pa.get("sale_id"))

    if sale:
        sale_status = sale.get("payment_status")
        pending_amt = float(sale.get("pending_amount", 0))
        unpaid_parts = [p for p in sale.get("payment_parts", []) if p.get("status") != "paid"]
        if sale_status != "paid" or pending_amt > 0 or len(unpaid_parts) > 0:
            is_case_fully_paid = False
            unpaid_sum = sum(float(p.get("amount", 0)) for p in unpaid_parts) if unpaid_parts else pending_amt
            pending_payment_amount = max(pending_amt, unpaid_sum)
        else:
            is_case_fully_paid = True
            pending_payment_amount = 0.0
    elif pa:
        unpaid_parts = [p for p in pa.get("proposal_payment_parts", []) if p.get("status") != "paid"]
        pending_amt = float(pa.get("proposal_amount_pending", 0))
        if pa.get("stage") not in ("proposal_paid", "paid") and (pending_amt > 0 or len(unpaid_parts) > 0):
            is_case_fully_paid = False
            unpaid_sum = sum(float(p.get("amount", 0)) for p in unpaid_parts) if unpaid_parts else pending_amt
            pending_payment_amount = max(pending_amt, unpaid_sum)
        else:
            is_case_fully_paid = True
            pending_payment_amount = 0.0

    # Query client information sheet status for this case
    info_sheet_query_ids = [case_id, effective_case_id]
    if case.get("id"):
        info_sheet_query_ids.append(case["id"])
    if case.get("case_id"):
        info_sheet_query_ids.append(case["case_id"])

    info_sheet_or = [{"case_id": {"$in": info_sheet_query_ids}}]
    if case.get("client_id"):
        info_sheet_or.append({"client_id": case["client_id"]})

    case_info_sheet = await information_sheets_col.find_one({"$or": info_sheet_or}, {"_id": 0})

    is_info_sheet_submitted = False
    info_sheet_completion = {"percentage": 0, "filled_count": 0, "total_fields": 0}
    if case_info_sheet:
        ignored_keys = {
            "_id", "id", "case_id", "case_number", "client_id", "created_at",
            "updated_at", "change_history", "updated_by", "updated_by_role",
            "required_fields", "status", "is_submitted", "auto_filled_at", "auto_filled_by", "auto_filled_data"
        }
        filled_count = sum(1 for k, v in case_info_sheet.items() if k not in ignored_keys and v and str(v).strip() and str(v).strip() not in ("null", "None"))
        is_submitted_flag = bool(case_info_sheet.get("is_submitted") or case_info_sheet.get("status") in ("submitted", "completed"))
        is_info_sheet_submitted = is_submitted_flag or filled_count >= 1
        info_sheet_completion = {
            "percentage": 100 if (is_submitted_flag and filled_count > 0) else min(100, round((filled_count / 15) * 100)),
            "filled_count": filled_count,
            "total_fields": 15,
            "is_complete": is_info_sheet_submitted
        }

    step_docs = []
    for cs in sorted_case_steps:
        step_name = cs.get("step_name", "")
        step_order = cs.get("step_order", 0)
        case_req_docs = cs.get("required_documents", [])
        step_name_clean = (step_name or "").strip().lower()
        step_uploaded = [
            d for d in uploaded_docs
            if (d.get("step_name") or "").strip().lower() == step_name_clean
            or (d.get("step_order") is not None and int(d.get("step_order")) == step_order)
            or (d.get("step_id") and d.get("step_id") == cs.get("id"))
        ]

        # Calculate lock status:
        # Step 1 is always unlocked.
        # Step N (N > 1) is unlocked if all previous steps (order < N) are completed,
        # OR if step N itself has status in ("in_progress", "completed"),
        # OR if step_order <= current_step_order.
        payment_required = False
        payment_amount = 0.0
        sale_id_val = None

        if step_order <= 1:
            is_locked = False
            locked_reason = None
        else:
            prev_steps = [s for s in sorted_case_steps if s.get("step_order", 0) < step_order]
            prev_uncompleted = next((s for s in prev_steps if s.get("status") != "completed"), None)
            is_active = cs.get("status") in ("in_progress", "completed") or step_order <= current_step_order

            # Check if step is gated by unpaid 2nd installment
            if step_order >= target_unlock_step and pa_unpaid_part:
                is_locked = True
                payment_required = True
                payment_amount = float(pa_unpaid_part.get("amount", 0))
                sale_id_val = pa.get("sale_id")
                locked_reason = f"Step {step_order} ({step_name}) is locked pending {pa_unpaid_part.get('label', '2nd Installment')} (₹{payment_amount:,.0f}). Please complete payment to unlock this step."
            elif prev_uncompleted is not None and not is_active:
                is_locked = True
                prev_order = prev_uncompleted.get("step_order", step_order - 1)
                prev_name = prev_uncompleted.get("step_name", "")
                locked_reason = f"Step {step_order} is locked. It will automatically unlock once your Case Manager completes Step {prev_order} ({prev_name})."
            else:
                is_locked = False
                locked_reason = None

        # Get latest admin default docs for this step
        admin_defaults = admin_docs_by_step.get(step_name, [])

        # CLIENT:
        # Merge admin_defaults + any CM-added custom requests
        cm_custom_docs = [rd for rd in case_req_docs if rd.get("source") == "cm_request"]
        merged_docs = list(admin_defaults) + cm_custom_docs
        if not merged_docs:
            merged_docs = list(case_req_docs)
#         # Build a set of doc names already in case_steps (CM-added or previously synced)
#         existing_names = set()
#         for rd in case_req_docs:
#             existing_names.add(_get_doc_name(rd).lower())

#         # Merge: start with case_step docs, then add any NEW admin defaults not yet in case_steps
#         # Merge client-visible case documents only
#         merged_docs = []

#         for rd in case_req_docs:
#             filled_by = rd.get("filled_by")

#             # Hide CM-only intake fields from client
#             if (
#                 current_user["role"] == "client"
#                 and filled_by == "cm"
#             ):
#                 continue

#             merged_docs.append(rd)

#         new_admin_docs = []
#         for ad in admin_defaults:
#             ad_name = _get_doc_name(ad)
#             if ad_name and ad_name.lower() not in existing_names:
#                 merged_docs.append({
#     "doc_name": ad_name,
#     "description": ad.get("description", ""),
#     "is_mandatory": ad.get(
#         "is_mandatory",
#         ad.get("mandatory", True)
#     ),
#     "tag": ad.get("tag", "mandatory"),
#     "notes": ad.get("notes", ""),
#     "source": "intake_form",
#     "added_by_name": "Admin",
#     "filled_by": ad.get("filled_by", "client"),
# })
#                 new_admin_docs.append(ad_name)

        # Sync new admin docs to case_steps in DB (so they persist)
        # if new_admin_docs:
        #     await case_steps_col.update_one(
        #         {"case_id": case_id, "step_name": step_name},
        #         {"$set": {"required_documents": merged_docs}}
        #     )

        # Build doc items for response
        admin_lookup = {
            _get_doc_name(ad).strip().lower(): ad
            for ad in admin_defaults
            if _get_doc_name(ad)
        }

        merged_docs = []

        # 1. Merge case_req_docs (case step specific documents or CM requests)
        for rd in case_req_docs:
            doc_name = _get_doc_name(rd)
            if not doc_name:
                continue
            doc_key = doc_name.strip().lower()
            filled_by = rd.get("filled_by", "client") if isinstance(rd, dict) else "client"

            if current_user["role"] == "client" and filled_by == "cm":
                continue

            workflow_doc = admin_lookup.get(doc_key)
            if workflow_doc:
                merged_doc = {
                    **(rd if isinstance(rd, dict) else {"doc_name": doc_name}),
                    **workflow_doc,
                    "doc_name": doc_name,
                }
                merged_docs.append(merged_doc)
                admin_lookup.pop(doc_key, None)
            else:
                merged_docs.append(rd if isinstance(rd, dict) else {
                    "doc_name": doc_name,
                    "label": doc_name,
                    "field_type": "file",
                    "is_mandatory": True,
                    "tag": "mandatory",
                    "source": "case_step",
                    "filled_by": filled_by,
                })

        # 2. Add remaining workflow default docs
        for ad in admin_lookup.values():
            if current_user["role"] == "client" and ad.get("filled_by") == "cm":
                continue
            merged_docs.append(ad)

        # Dynamic assessing authority document checklist for Step 2 or Document Collection step
        is_step_2 = (step_name.lower().strip() in ["document collection", "documents collection", "document gathering", "documents"] or cs.get("step_order") == 2)
        occ_review_status = case.get("client_occupation_review_status") or "pending_client_review"

        # Only lock Step 2 if occupation review was explicitly rejected by client and partner review is in progress
        if is_step_2 and occ_review_status == "rejected_by_client":
            is_locked = True
            locked_reason = "You requested an occupation code change. Partner/Admin review is in progress."

        if is_step_2 or "document" in step_name.lower():
            if case.get("occupation_code") or case.get("assessing_authority_code"):
                assessing_checklist = await get_assessing_body_documents_db(
                    case.get("occupation_code", ""),
                    case.get("assessing_authority_code", ""),
                    case.get("country", "AU")
                )
                if assessing_checklist:
                    # In Step 2 (Document Collection), use the assessing authority checklist as the canonical required list
                    # Keep any custom CM-requested documents, but replace generic workflow placeholders
                    custom_cm_docs = [
                        d for d in merged_docs 
                        if (isinstance(d, dict) and d.get("source") in ("cm_request", "additional_request", "custom"))
                    ]
                    merged_docs = list(assessing_checklist) + custom_cm_docs

        doc_items = []
        matched_uploaded_ids = set()

        for rd in merged_docs:
            doc_name = _get_doc_name(rd)
            if not doc_name:
                continue
            doc_n_clean = doc_name.strip().lower()
            matching_list = [
                d for d in step_uploaded
                if (d.get("document_type") or "").strip().lower() == doc_n_clean
                or (d.get("filename") or "").strip().lower().startswith(doc_n_clean[:4])
                or doc_n_clean in (d.get("document_type") or "").strip().lower()
                or (d.get("document_type") or "").strip().lower() in doc_n_clean
            ]
            for m in matching_list:
                if m.get("id"):
                    matched_uploaded_ids.add(m["id"])

            matching = matching_list[0] if matching_list else None

            # Calculate overall status for the requirement
            if not matching_list:
                computed_status = "not_uploaded"
            elif any(d.get("status") == "rejected" for d in matching_list):
                computed_status = "rejected"
            elif any(d.get("status") == "revision_required" for d in matching_list):
                computed_status = "revision_required"
            elif any(d.get("status") in ("pending", "pending_review") for d in matching_list):
                computed_status = "pending"
            elif all(d.get("status") in ("approved", "verified") for d in matching_list):
                computed_status = "approved"
            else:
                computed_status = matching.get("status", "pending")

            is_doc_locked_until_paid = bool(rd.get("is_locked_until_paid") or rd.get("payment_locked"))
            is_payment_locked = False
            doc_payment_locked_reason = None
            if current_user["role"] == "client" and is_doc_locked_until_paid and not is_case_fully_paid and pending_payment_amount > 0:
                is_payment_locked = True
                doc_payment_locked_reason = f"This document is locked until full payment is completed (₹{pending_payment_amount:,.0f} pending). Please complete payment to view or download."

            doc_items.append({
                "key": rd.get("key", ""),
                "doc_name": doc_name,
                "label": rd.get("label", doc_name),
                "field_type": rd.get("field_type", "file"),
                "options": rd.get("options", []),
                "placeholder": rd.get("placeholder", ""),
                "help_text": rd.get("help_text", ""),
                "filled_by": rd.get(
                    "filled_by",
                    "cm" if rd.get("source") == "cm_request" else "client"
                ),
                "is_mandatory": rd.get(
                    "is_mandatory",
                    rd.get("mandatory", False)
                ),
                "required": rd.get(
                    "required",
                    rd.get("mandatory", False)
                ),
                "tag": rd.get("tag", "optional"),
                "notes": rd.get(
                    "notes",
                    rd.get("description", "")
                ),
                "source": rd.get("source", "intake_form"),
                "added_by_name": rd.get("added_by_name", "Admin"),
                "is_locked_until_paid": is_doc_locked_until_paid,
                "is_payment_locked": is_payment_locked,
                "payment_pending_amount": pending_payment_amount if is_payment_locked else 0,
                "sale_id": sale_id_for_pay,

                "uploaded": len(matching_list) > 0,
                "uploaded_count": len(matching_list),
                "uploaded_doc": matching,
                "uploaded_docs": matching_list,
                "status": computed_status,
                "is_locked": is_locked or is_payment_locked,
                "locked_reason": doc_payment_locked_reason or locked_reason,
            })
        # Also add any documents uploaded for this step that were not in merged_docs
        for up_doc in step_uploaded:
            if up_doc.get("id") and up_doc["id"] not in matched_uploaded_ids:
                matched_uploaded_ids.add(up_doc["id"])
                doc_name = up_doc.get("document_type") or up_doc.get("filename") or "Document"
                is_doc_locked = bool(up_doc.get("is_locked_until_paid") or up_doc.get("payment_locked"))

                # Check if matches any locked rule in workflow step
                if not is_doc_locked:
                    for rd in admin_defaults:
                        rd_n = _get_doc_name(rd).lower()
                        if rd_n == doc_name.lower() or doc_name.lower().startswith(rd_n[:5]):
                            if rd.get("is_locked_until_paid") or rd.get("payment_locked"):
                                is_doc_locked = True
                                break

                is_payment_locked = False
                doc_payment_locked_reason = None
                if current_user["role"] == "client" and is_doc_locked and not is_case_fully_paid and pending_payment_amount > 0:
                    is_payment_locked = True
                    doc_payment_locked_reason = f"This document is locked until full payment is completed (₹{pending_payment_amount:,.0f} pending). Please complete payment to view or download."

                doc_items.append({
                    "key": f"uploaded_{up_doc.get('id')}",
                    "doc_name": doc_name,
                    "label": doc_name,
                    "field_type": "file",
                    "options": [],
                    "placeholder": "",
                    "help_text": "",
                    "filled_by": "cm",
                    "is_mandatory": False,
                    "required": False,
                    "tag": "uploaded",
                    "notes": up_doc.get("notes", "Uploaded by Case Manager"),
                    "source": "cm_upload",
                    "added_by_name": up_doc.get("uploaded_by_name", "Case Manager"),
                    "is_locked_until_paid": is_doc_locked,
                    "is_payment_locked": is_payment_locked,
                    "payment_pending_amount": pending_payment_amount if is_payment_locked else 0,
                    "sale_id": sale_id_for_pay,
                    "uploaded": True,
                    "uploaded_count": 1,
                    "uploaded_doc": up_doc,
                    "uploaded_docs": [up_doc],
                    "status": up_doc.get("status", "approved"),
                    "is_locked": is_locked or is_payment_locked,
                    "locked_reason": doc_payment_locked_reason or locked_reason,
                })

        is_step_1 = (step_order == 1) or (sorted_case_steps.index(cs) == 0)
        if is_step_1:
            # Ensure any duplicate placeholder for information sheet is removed
            doc_items = [d for d in doc_items if "information sheet" not in (d.get("doc_name") or "").lower()]
            info_sheet_id = (case_info_sheet and (case_info_sheet.get("id") or str(case_info_sheet.get("_id", "info_sheet")))) or "client_info_sheet"
            info_sheet_doc = {
                "key": "client_information_sheet",
                "doc_name": "Client Information Sheet",
                "label": "Client Information Sheet",
                "field_type": "info_sheet",
                "options": [],
                "placeholder": "",
                "help_text": "Mandatory Client Information Sheet covering personal details, family chart, qualifications, and employment history.",
                "filled_by": "client",
                "is_mandatory": True,
                "mandatory": True,
                "required": True,
                "tag": "mandatory",
                "notes": "Mandatory Client Information Sheet required for Step 1. Please complete and submit.",
                "source": "system_mandatory",
                "added_by_name": "System",
                "is_locked_until_paid": False,
                "is_payment_locked": False,
                "payment_pending_amount": 0,
                "sale_id": sale_id_for_pay,
                "uploaded": is_info_sheet_submitted,
                "uploaded_count": 1 if is_info_sheet_submitted else 0,
                "uploaded_doc": {
                    "id": info_sheet_id,
                    "filename": "Client_Information_Sheet",
                    "document_type": "Client Information Sheet",
                    "status": "approved" if is_info_sheet_submitted else "pending",
                    "uploaded_at": (case_info_sheet and (case_info_sheet.get("updated_at") or case_info_sheet.get("created_at"))) or None,
                    "uploader_name": (case_info_sheet and case_info_sheet.get("updated_by_name")) or "Client"
                } if is_info_sheet_submitted else None,
                "uploaded_docs": [{
                    "id": info_sheet_id,
                    "filename": "Client_Information_Sheet",
                    "document_type": "Client Information Sheet",
                    "status": "approved" if is_info_sheet_submitted else "pending",
                    "uploaded_at": (case_info_sheet and (case_info_sheet.get("updated_at") or case_info_sheet.get("created_at"))) or None,
                    "uploader_name": (case_info_sheet and case_info_sheet.get("updated_by_name")) or "Client"
                }] if is_info_sheet_submitted else [],
                "status": "approved" if is_info_sheet_submitted else "not_uploaded",
                "is_locked": False,
                "locked_reason": None,
                "info_sheet_completion": info_sheet_completion,
            }
            doc_items.insert(0, info_sheet_doc)

        # Sort doc_items: in Step 1, Client Information Sheet stays at index 0
        if is_step_1:
            doc_items.sort(key=lambda d: (
                -1 if (d.get("field_type") == "info_sheet" or d.get("doc_name") == "Client Information Sheet") else
                0 if (d.get("is_locked_until_paid") and d.get("uploaded")) else
                1 if d.get("is_locked_until_paid") else
                2 if (d.get("source") == "cm_upload" and d.get("uploaded")) else
                3 if d.get("uploaded") else 4
            ))
        else:
            doc_items.sort(key=lambda d: (
                0 if (d.get("is_locked_until_paid") and d.get("uploaded")) else
                1 if d.get("is_locked_until_paid") else
                2 if (d.get("source") == "cm_upload" and d.get("uploaded")) else
                3 if d.get("uploaded") else 4
            ))

        step_docs.append({
            "step_name": step_name,
            "step_order": step_order,
            "description": cs.get("description", ""),
            "status": cs.get("status", "pending"),
            "is_locked": is_locked,
            "locked_reason": locked_reason,
            "lock_reason": locked_reason,
            "payment_required": payment_required,
            "payment_amount": payment_amount,
            "sale_id": sale_id_val,
            "required_count": len(doc_items),
            "uploaded_count": sum(1 for d in doc_items if d["uploaded"]),
            "verified_count": sum(1 for d in doc_items if d["status"] == "approved"),
            "documents": doc_items,
        })

    # Count unmatched uploads
    matched_doc_ids = set()
    for sd in step_docs:
        for d in sd["documents"]:
            if d.get("uploaded_docs"):
                for ud in d["uploaded_docs"]:
                    if ud.get("id"):
                        matched_doc_ids.add(ud["id"])
            elif d.get("uploaded_doc"):
                matched_doc_ids.add(d["uploaded_doc"]["id"])
    for r in additional_requests:
        if r.get("uploaded_docs"):
            for ud in r["uploaded_docs"]:
                if ud.get("id"):
                    matched_doc_ids.add(ud["id"])
        elif r.get("uploaded_doc"):
            matched_doc_ids.add(r["uploaded_doc"]["id"])

    other_uploads = [d for d in uploaded_docs if d.get("id") not in matched_doc_ids and not d.get("additional_request_id")]

    total_required = sum(s["required_count"] for s in step_docs) + len(additional_requests)
    total_uploaded = sum(s["uploaded_count"] for s in step_docs) + sum(1 for r in additional_requests if r.get("uploaded_doc"))
    overall_pct = round(total_uploaded / total_required * 100) if total_required > 0 else 0

    # Attached pre-assessment reports
    pa_id = case.get("pre_assessment_id")
    if not pa_id and case.get("sale_id"):
        s = await sales_col.find_one({"id": case["sale_id"]}, {"_id": 0, "pre_assessment_id": 1})
        if s: pa_id = s.get("pre_assessment_id")
    if not pa_id and case.get("client_id"):
        u = await users_col.find_one({"id": case["client_id"]}, {"_id": 0, "email": 1})
        if u and u.get("email"):
            pa_u = await pre_assessments_col.find_one({"client_email": u["email"].lower()}, {"_id": 0, "id": 1})
            if pa_u: pa_id = pa_u.get("id")

    pre_assessment_reports = []
    if pa_id:
        pa_reports = await db["pre_assessment_documents"].find(
            {"pre_assessment_id": pa_id, "$or": [{"document_type": "pre_assessment_report"}, {"document_type": "assessment_report"}, {"uploaded_by_role": "admin"}]},
            {"_id": 0}
        ).sort("created_at", -1).to_list(10)
        for r in pa_reports:
            for f in ["created_at", "uploaded_at"]:
                if isinstance(r.get(f), datetime):
                    r[f] = r[f].isoformat()
            r["download_url"] = f"/api/pre-assessment/{r.get('pre_assessment_id')}/document/{r.get('id')}/download"
            r["view_url"] = f"/api/pre-assessment/{r.get('pre_assessment_id')}/document/{r.get('id')}/download?inline=true"
            pre_assessment_reports.append(r)

    return {
        "steps": step_docs,
        "additional_requests": additional_requests,
        "other_uploads": other_uploads,
        "pre_assessment_reports": pre_assessment_reports,
        "pre_assessment_id": pa_id,
        "summary": {
            "total_required": total_required,
            "total_uploaded": total_uploaded,
            "completion_pct": overall_pct,
        }
    }


# ============ CM: REMOVE DOCUMENT FROM STEP ============

class RemoveDocRequest(BaseModel):
    case_id: str
    step_name: str
    doc_name: str


@router.post("/remove-step-doc")
async def remove_step_document(data: RemoveDocRequest, current_user: dict = Depends(get_current_user)):
    """Remove a document requirement from a step"""
    if current_user["role"] not in ["case_manager", "admin"]:
        raise HTTPException(status_code=403, detail="CM or Admin only")

    step = await case_steps_col.find_one(
        {"case_id": data.case_id, "step_name": data.step_name}, {"_id": 0}
    )
    if not step:
        raise HTTPException(status_code=404, detail="Step not found")

    docs = step.get("required_documents", [])
    target = next((d for d in docs if _get_doc_name(d).lower() == data.doc_name.lower()), None)

    if not target:
        raise HTTPException(status_code=404, detail="Document not found in step")

    # CM can only remove CM-added docs, Admin can remove any
    if current_user["role"] == "case_manager" and target.get("source") == "admin_default":
        raise HTTPException(status_code=403, detail="Cannot remove admin-defined documents. Request admin approval.")

    updated = [d for d in docs if _get_doc_name(d).lower() != data.doc_name.lower()]
    await case_steps_col.update_one(
        {"case_id": data.case_id, "step_name": data.step_name},
        {"$set": {"required_documents": updated}}
    )

    return {"message": f"Document '{data.doc_name}' removed from step '{data.step_name}'"}



# ============ AI DOCUMENT SUGGESTIONS (Smart Template + Web Search) ============

import os
import httpx
EMERGENT_LLM_KEY = os.environ.get("EMERGENT_LLM_KEY", "")

# --- COMPREHENSIVE IMMIGRATION TEMPLATES ---
# Real government requirements per country/visa type with assessment bodies, fees, and official sources

IMMIGRATION_TEMPLATES = {
    "canada_pr": {
        "label": "Canada Permanent Residency (Express Entry)",
        "keywords": ["canada", "pr", "permanent resid", "express entry", "ircc"],
        "government_url": "https://www.canada.ca/en/immigration-refugees-citizenship/services/immigrate-canada/express-entry.html",
        "assessment_bodies": ["WES (World Education Services)", "IQAS", "CES", "ICAS", "PEBC"],
        "language_tests": ["IELTS General", "CELPIP General", "TEF Canada", "TCF Canada"],
        "steps": {
            "Profile Creation": [
                {"doc_name": "Valid Passport", "description": "All pages of current valid passport", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "Digital Photograph", "description": "IRCC specification photos (35x45mm)", "is_mandatory": True, "doc_type": "photo"},
                {"doc_name": "National Identity Card", "description": "Government-issued national ID (both sides)", "is_mandatory": False, "doc_type": "id_card"},
            ],
            "Education Credential Assessment": [
                {"doc_name": "ECA Report", "description": "Education Credential Assessment from designated body (WES/IQAS/CES/ICAS)", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Degree Certificate", "description": "Original degree/diploma certificate", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Academic Transcripts", "description": "Official sealed transcripts from university/college", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Course Completion Letter", "description": "Letter confirming course completion from institution", "is_mandatory": False, "doc_type": "certificate"},
            ],
            "Language Testing": [
                {"doc_name": "IELTS/CELPIP Score Report", "description": "Official language test results (IELTS General or CELPIP General)", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "French Language Results", "description": "TEF Canada or TCF Canada results (if claiming French points)", "is_mandatory": False, "doc_type": "certificate"},
            ],
            "Express Entry Profile": [
                {"doc_name": "Work Experience Letters", "description": "Reference letters from employers on company letterhead with duties, hours, salary", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "NOC Code Documentation", "description": "Evidence that work experience matches claimed NOC code", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Proof of Funds", "description": "Bank statements/investment proof showing minimum settlement funds (CAD $13,757 single, $25,564 family of 4)", "is_mandatory": True, "doc_type": "financial"},
            ],
            "ITA & PR Application": [
                {"doc_name": "Police Clearance Certificate", "description": "PCC from each country lived in 6+ months since age 18", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Medical Examination Report", "description": "IME from IRCC panel physician (valid 12 months)", "is_mandatory": True, "doc_type": "medical"},
                {"doc_name": "Biometrics Confirmation", "description": "Biometrics collection receipt from VAC", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Marriage Certificate", "description": "Official marriage certificate (if applicable)", "is_mandatory": False, "doc_type": "legal"},
                {"doc_name": "Birth Certificates", "description": "Birth certificates for dependent children", "is_mandatory": False, "doc_type": "legal"},
                {"doc_name": "Proof of Relationship", "description": "Photos, communications, joint accounts for spouse/partner", "is_mandatory": False, "doc_type": "other"},
            ],
            "Final Review": [
                {"doc_name": "Confirmation of PR (COPR)", "description": "Signed COPR document", "is_mandatory": True, "doc_type": "visa"},
                {"doc_name": "PR Card Photo", "description": "Photos meeting PR card specifications", "is_mandatory": True, "doc_type": "photo"},
            ],
        },
        "fees_info": "Application fee: CAD $1,365 per adult (processing $850 + RPRF $515). Biometrics: CAD $85/person. ECA (WES): CAD $220. IELTS: approx CAD $320."
    },
    "australia_pr": {
        "label": "Australia Permanent Residency (Skilled Migration 189/190/491)",
        "keywords": ["australia", "pr", "permanent resid", "skilled", "189", "190", "491", "dha", "home affairs"],
        "government_url": "https://immi.homeaffairs.gov.au/visas/getting-a-visa/visa-listing/skilled-independent-189",
        "assessment_bodies": ["VETASSESS", "ACS (Australian Computer Society)", "Engineers Australia", "TRA (Trades Recognition Australia)", "ANMAC", "CPAA", "CAANZ"],
        "language_tests": ["IELTS Academic", "PTE Academic", "TOEFL iBT", "OET", "Cambridge C1 Advanced"],
        "steps": {
            "Profile Creation": [
                {"doc_name": "Valid Passport (Bio & Address Pages)", "description": "Color scan of valid passport bio and observation pages", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "Digital Passport Photograph", "description": "Recent passport-sized color photograph with white background", "is_mandatory": True, "doc_type": "photo"},
                {"doc_name": "National Identity Card (Aadhaar / National ID)", "description": "Official government identity card (both sides)", "is_mandatory": True, "doc_type": "id_card"},
                {"doc_name": "Comprehensive CV / Resume", "description": "Detailed chronological work history and qualification summary", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Birth Certificate / Proof of Age", "description": "Official birth certificate or 10th standard certificate", "is_mandatory": False, "doc_type": "legal"},
            ],
            "Document Collection": [
                {"doc_name": "Educational Degree / Diploma Certificate", "description": "Final degree certificate awarded by recognized university", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Academic Transcripts & Marksheets", "description": "All semester / annual marksheets and official transcripts", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Work Experience / Reference Letters", "description": "Service reference letters on employer letterhead with ANZSCO duties", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Salary Payslips & Tax Returns", "description": "First and last 3 payslips per employer plus Form 16 / ITR", "is_mandatory": True, "doc_type": "financial"},
                {"doc_name": "Bank Statements (Salary Credits)", "description": "Bank account statements showing official salary credits", "is_mandatory": True, "doc_type": "financial"},
            ],
            "Skills Assessment": [
                {"doc_name": "Skills Assessment Outcome Letter", "description": "Positive skills assessment from relevant assessing authority (ACS/VETASSESS/EA)", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Qualification Certificates", "description": "All degree/diploma certificates relevant to nominated occupation", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Academic Transcripts", "description": "Official transcripts for all qualifications", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Employment Reference Letters", "description": "Detailed reference letters on company letterhead with duties, dates, hours, salary", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Payslips/Tax Returns", "description": "Payslips, tax returns, or bank statements as evidence of employment", "is_mandatory": True, "doc_type": "financial"},
                {"doc_name": "CV/Resume", "description": "Detailed resume matching employment claims", "is_mandatory": True, "doc_type": "other"},
            ],
            "Language Testing": [
                {"doc_name": "English Test Score Report", "description": "PTE Academic/IELTS/TOEFL/OET score report (valid 3 years)", "is_mandatory": True, "doc_type": "certificate"},
            ],
            "EOI Submission": [
                {"doc_name": "Passport", "description": "Valid passport (all bio pages + any travel stamps)", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "Points Calculation Evidence", "description": "Evidence for each points claim (age, English, qualifications, experience)", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "State Nomination Letter", "description": "State/territory nomination approval (for Subclass 190/491)", "is_mandatory": False, "doc_type": "legal"},
            ],
            "Visa Application": [
                {"doc_name": "Police Clearance Certificate", "description": "National PCC from each country lived 12+ months since age 16", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Health Examination Report", "description": "Medical examination by Bupa Medical Visa Services panel doctor", "is_mandatory": True, "doc_type": "medical"},
                {"doc_name": "Chest X-Ray Report", "description": "Chest X-ray if required based on country of origin", "is_mandatory": False, "doc_type": "medical"},
                {"doc_name": "Health Insurance (OVHC)", "description": "Overseas Visitor Health Cover evidence", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Birth Certificate", "description": "Full birth certificate for applicant and dependents", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Marriage Certificate", "description": "Official marriage certificate (if applicable)", "is_mandatory": False, "doc_type": "legal"},
                {"doc_name": "Relationship Evidence", "description": "Statutory declarations, photos, financial evidence for partner", "is_mandatory": False, "doc_type": "other"},
                {"doc_name": "Form 80 - Personal Particulars", "description": "Completed Form 80 with full travel and address history", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Form 1221 - Additional Info", "description": "Completed Form 1221 additional personal particulars", "is_mandatory": False, "doc_type": "other"},
            ],
            "Decision & Grant": [
                {"doc_name": "Visa Grant Letter", "description": "Official visa grant notification from DHA", "is_mandatory": True, "doc_type": "visa"},
                {"doc_name": "Travel Document", "description": "Valid passport for initial entry before first entry deadline", "is_mandatory": True, "doc_type": "passport"},
            ],
        },
        "fees_info": "Visa application (Subclass 189): AUD $4,640 primary applicant. Skills assessment: AUD $500-$1,200 depending on body. PTE Academic: AUD $410. Health exam: AUD $350-$500. Police clearance varies by country."
    },
    "uk_skilled_worker": {
        "label": "UK Skilled Worker Visa",
        "keywords": ["uk", "united kingdom", "britain", "skilled worker", "work visa", "tier 2"],
        "government_url": "https://www.gov.uk/skilled-worker-visa",
        "steps": {
            "Certificate of Sponsorship": [
                {"doc_name": "Certificate of Sponsorship (CoS)", "description": "Valid CoS reference number from licensed UK employer", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Job Description", "description": "Detailed job description matching SOC code requirements", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Salary Confirmation", "description": "Evidence of salary meeting minimum threshold for occupation", "is_mandatory": True, "doc_type": "financial"},
            ],
            "English Language": [
                {"doc_name": "IELTS for UKVI Score", "description": "IELTS for UKVI or approved SELT provider results", "is_mandatory": True, "doc_type": "certificate"},
            ],
            "Visa Application": [
                {"doc_name": "Valid Passport", "description": "Current passport with at least 1 blank page", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "TB Test Certificate", "description": "TB test results from approved clinic (if from listed country)", "is_mandatory": False, "doc_type": "medical"},
                {"doc_name": "Criminal Record Certificate", "description": "Police certificate from countries lived 12+ months", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Bank Statements", "description": "Evidence of £1,270 maintenance funds held for 28 consecutive days", "is_mandatory": True, "doc_type": "financial"},
                {"doc_name": "Qualification Certificates", "description": "Degree/diploma certificates relevant to job", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "ATAS Certificate", "description": "Academic Technology Approval Scheme certificate (if applicable)", "is_mandatory": False, "doc_type": "certificate"},
            ],
        },
        "fees_info": "Visa fee: GBP £719 (up to 3 years) or £1,420 (more than 3 years). IHS surcharge: GBP £1,035/year. Priority: GBP £500. Super priority: GBP £1,000."
    },
    "student_visa_generic": {
        "label": "Student Visa (Generic)",
        "keywords": ["student", "study", "university", "college", "education visa"],
        "steps": {
            "Admission": [
                {"doc_name": "University Offer Letter", "description": "Unconditional offer letter from recognized institution", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Academic Transcripts", "description": "Official transcripts from previous education", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Statement of Purpose (SOP)", "description": "Personal statement explaining study plans and career goals", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Letters of Recommendation", "description": "Academic/professional recommendation letters", "is_mandatory": False, "doc_type": "other"},
            ],
            "Financial Documentation": [
                {"doc_name": "Bank Statements", "description": "6-12 months bank statements showing sufficient funds", "is_mandatory": True, "doc_type": "financial"},
                {"doc_name": "Scholarship Letter", "description": "Scholarship award letter if applicable", "is_mandatory": False, "doc_type": "financial"},
                {"doc_name": "Financial Sponsor Letter", "description": "Sponsorship letter with sponsor's financial proof", "is_mandatory": False, "doc_type": "financial"},
                {"doc_name": "Education Loan Approval", "description": "Loan sanction letter from bank if applicable", "is_mandatory": False, "doc_type": "financial"},
            ],
            "Visa Filing": [
                {"doc_name": "Valid Passport", "description": "Passport valid for duration of study plus 6 months", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "Visa Application Form", "description": "Completed visa application form", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Passport Photos", "description": "Photos meeting destination country specifications", "is_mandatory": True, "doc_type": "photo"},
                {"doc_name": "Medical Certificate", "description": "Medical fitness certificate from approved doctor", "is_mandatory": True, "doc_type": "medical"},
                {"doc_name": "Police Clearance", "description": "Police clearance certificate from home country", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "English Proficiency", "description": "IELTS/TOEFL/PTE score report", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Health Insurance", "description": "Health insurance coverage for study period", "is_mandatory": True, "doc_type": "other"},
            ],
        },
        "fees_info": "Varies by country. Typical: Application fee $100-$500, health exam $200-$500, biometrics $80-$100."
    },
    "nz_skilled_migrant": {
        "label": "New Zealand Skilled Migrant Category Resident Visa",
        "keywords": ["new zealand", "nz", "skilled migrant", "permanent resid", "smcr"],
        "government_url": "https://www.immigration.govt.nz/new-zealand-visas/visas/visa/skilled-migrant-category-resident-visa",
        "assessment_bodies": ["NZQA (NZ Qualifications Authority)", "Registration bodies for regulated professions"],
        "language_tests": ["IELTS General/Academic", "TOEFL iBT", "PTE Academic", "OET", "Cambridge English"],
        "steps": {
            "Eligibility & Preparation": [
                {"doc_name": "Valid Passport", "description": "Current valid passport with 6+ months validity", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "NZQA Qualification Assessment", "description": "NZ Qualifications Authority assessment of overseas qualifications", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "English Language Test Results", "description": "IELTS 6.5+ overall or equivalent (PTE 58+)", "is_mandatory": True, "doc_type": "certificate"},
            ],
            "Skills Assessment": [
                {"doc_name": "Qualification Certificates", "description": "All degree/diploma certificates", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Employment References", "description": "Reference letters with detailed duties, dates, hours from employers", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Professional Registration", "description": "NZ registration for regulated occupations (if applicable)", "is_mandatory": False, "doc_type": "certificate"},
            ],
            "EOI Submission": [
                {"doc_name": "Points Calculation Evidence", "description": "Evidence for all claimed points (age, qualification, experience, job offer)", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Job Offer/Employment Agreement", "description": "Offer from accredited NZ employer (if claiming points)", "is_mandatory": False, "doc_type": "legal"},
            ],
            "ITA & Residence Application": [
                {"doc_name": "Police Certificates", "description": "Police clearance from every country lived 5+ years since age 17", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Medical Certificate (INZ 1007)", "description": "Medical examination by Immigration NZ panel physician", "is_mandatory": True, "doc_type": "medical"},
                {"doc_name": "Chest X-Ray (INZ 1096)", "description": "Chest X-ray certificate", "is_mandatory": True, "doc_type": "medical"},
                {"doc_name": "Birth Certificate", "description": "Full birth certificate for applicant and dependents", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Marriage/Partnership Certificate", "description": "Evidence of relationship (if applicable)", "is_mandatory": False, "doc_type": "legal"},
                {"doc_name": "Settlement Funds Evidence", "description": "Proof of NZD $4,000+ settlement funds", "is_mandatory": True, "doc_type": "financial"},
            ],
        },
        "fees_info": "EOI fee: NZD $680. Residence application: NZD $3,310 principal applicant. Medical exam: NZD $400-$600. IELTS: NZD $385."
    },
    "usa_h1b": {
        "label": "USA H-1B Specialty Occupation Visa",
        "keywords": ["usa", "us", "america", "h1b", "h-1b", "work visa", "specialty"],
        "government_url": "https://www.uscis.gov/working-in-the-united-states/h-1b-specialty-occupations",
        "assessment_bodies": ["USCIS", "Department of Labor (DOL)", "SEVP"],
        "language_tests": [],
        "steps": {
            "Employer Petition & LCA": [
                {"doc_name": "Labor Condition Application (LCA)", "description": "Certified LCA from DOL (Form ETA-9035/9035E)", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Job Offer Letter", "description": "Detailed offer letter with job title, duties, salary, work location", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Form I-129 Petition", "description": "Petition for Nonimmigrant Worker filed by employer", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Company Support Letter", "description": "Employer support letter explaining specialty occupation need", "is_mandatory": True, "doc_type": "legal"},
            ],
            "Beneficiary Documentation": [
                {"doc_name": "Valid Passport", "description": "Current passport valid for travel", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "Bachelor's Degree or Higher", "description": "US bachelor's degree or foreign equivalent in specialty field", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Academic Transcripts", "description": "Official transcripts from all universities attended", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Credential Evaluation", "description": "Foreign degree evaluation by NACES/AICE member (if foreign degree)", "is_mandatory": False, "doc_type": "certificate"},
                {"doc_name": "Resume/CV", "description": "Detailed resume showing relevant work experience", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Previous H-1B Approvals", "description": "Prior I-797 approval notices (if transfer/extension)", "is_mandatory": False, "doc_type": "visa"},
            ],
            "Visa Stamping (Consular Processing)": [
                {"doc_name": "DS-160 Confirmation Page", "description": "Online Nonimmigrant Visa Application confirmation", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "I-797 Approval Notice", "description": "USCIS approval notice for H-1B petition", "is_mandatory": True, "doc_type": "visa"},
                {"doc_name": "Passport Photos", "description": "2x2 inch photos per US visa specifications", "is_mandatory": True, "doc_type": "photo"},
                {"doc_name": "Interview Appointment Letter", "description": "US Embassy/Consulate interview confirmation", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Pay Stubs/Tax Returns", "description": "Recent pay stubs or W-2 forms (if extension/transfer)", "is_mandatory": False, "doc_type": "financial"},
            ],
        },
        "fees_info": "H-1B filing fee: USD $460. ACWIA fee: $750/$1,500 (based on company size). Fraud prevention: $500. Lottery registration: $215. Premium processing (optional): $2,805. Visa stamping MRV fee: $205."
    },
    "uae_golden_visa": {
        "label": "UAE Golden Visa (10-Year Long-Term Residence)",
        "keywords": ["uae", "dubai", "golden visa", "emirates", "abu dhabi", "10 year"],
        "government_url": "https://u.ae/en/information-and-services/visa-and-emirates-id/residence-visas/golden-visa",
        "assessment_bodies": ["ICP (Federal Authority for Identity, Citizenship, Customs and Port Security)", "GDRFA"],
        "steps": {
            "Eligibility & Category Selection": [
                {"doc_name": "Valid Passport", "description": "Passport with minimum 6 months validity", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "Passport-size Photographs", "description": "Recent photos with white background", "is_mandatory": True, "doc_type": "photo"},
                {"doc_name": "Category Evidence", "description": "Proof for selected category: property deed (AED 2M+), business license, investor certificates, or talent recognition", "is_mandatory": True, "doc_type": "other"},
            ],
            "Document Preparation": [
                {"doc_name": "Emirates ID Application", "description": "Emirates ID application or existing EID copy", "is_mandatory": True, "doc_type": "id_card"},
                {"doc_name": "Medical Fitness Certificate", "description": "Medical fitness test from DHA-approved center", "is_mandatory": True, "doc_type": "medical"},
                {"doc_name": "Health Insurance Policy", "description": "UAE health insurance coverage", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Qualification Certificates (Attested)", "description": "UAE-attested educational certificates", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Salary Certificate/Income Proof", "description": "Monthly income proof (AED 30,000+ for specialized talent)", "is_mandatory": False, "doc_type": "financial"},
                {"doc_name": "Property Title Deed", "description": "DLD title deed for property worth AED 2M+ (investor route)", "is_mandatory": False, "doc_type": "legal"},
            ],
            "Application & Visa Issuance": [
                {"doc_name": "Golden Visa Application Form", "description": "Completed online application via ICP smart services", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Sponsor Approval/NOC", "description": "No Objection Certificate from current sponsor (if changing)", "is_mandatory": False, "doc_type": "legal"},
                {"doc_name": "Entry Permit/Change Status", "description": "Entry permit or status change approval", "is_mandatory": True, "doc_type": "visa"},
            ],
        },
        "fees_info": "Golden Visa application: AED 2,800. Emirates ID: AED 370 (10 years). Medical fitness: AED 320. Health insurance: varies. Entry permit: AED 1,150. Visa stamping: AED 650."
    },
    "singapore_ep": {
        "label": "Singapore Employment Pass (EP)",
        "keywords": ["singapore", "ep", "employment pass", "mom", "work"],
        "government_url": "https://www.mom.gov.sg/passes-and-permits/employment-pass",
        "assessment_bodies": ["Ministry of Manpower (MOM)", "COMPASS Framework"],
        "steps": {
            "COMPASS Assessment": [
                {"doc_name": "Educational Certificates", "description": "Degree certificates from recognized universities", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Academic Transcripts", "description": "Official transcripts showing subjects and grades", "is_mandatory": True, "doc_type": "certificate"},
                {"doc_name": "Resume/CV", "description": "Detailed CV showing career history and skills", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "COMPASS Self-Assessment", "description": "COMPASS framework self-assessment score calculation", "is_mandatory": True, "doc_type": "other"},
            ],
            "EP Application": [
                {"doc_name": "Valid Passport", "description": "Passport with minimum 6 months validity", "is_mandatory": True, "doc_type": "passport"},
                {"doc_name": "Passport-size Photo", "description": "Recent photo meeting MOM specifications", "is_mandatory": True, "doc_type": "photo"},
                {"doc_name": "Employment Contract", "description": "Signed employment contract with Singapore company", "is_mandatory": True, "doc_type": "legal"},
                {"doc_name": "Company ACRA Profile", "description": "Employer's ACRA business profile", "is_mandatory": True, "doc_type": "other"},
                {"doc_name": "Salary Details", "description": "Fixed monthly salary meeting minimum threshold (SGD $5,600+)", "is_mandatory": True, "doc_type": "financial"},
                {"doc_name": "Professional Certifications", "description": "Relevant professional licenses or certifications", "is_mandatory": False, "doc_type": "certificate"},
            ],
            "Pass Issuance": [
                {"doc_name": "In-Principle Approval (IPA) Letter", "description": "MOM IPA letter for entry into Singapore", "is_mandatory": True, "doc_type": "visa"},
                {"doc_name": "Medical Examination Report", "description": "Medical checkup at registered Singapore clinic (if required)", "is_mandatory": False, "doc_type": "medical"},
                {"doc_name": "EP Card Collection", "description": "Visit MOM for photo and fingerprint for EP card", "is_mandatory": True, "doc_type": "other"},
            ],
        },
        "fees_info": "EP application: SGD $105. EP issuance: SGD $225. Multiple journey visa: SGD $30. COMPASS does not have a separate fee."
    },
}


def _find_best_template(product_name: str) -> dict:
    """Find the best matching template for a product name using keyword matching."""
    if not product_name:
        return IMMIGRATION_TEMPLATES.get("australia_pr", {})
    product_lower = product_name.lower()
    best_match = None
    best_score = 0
    for key, tmpl in IMMIGRATION_TEMPLATES.items():
        score = sum(1 for kw in tmpl["keywords"] if kw in product_lower)
        if score > best_score:
            best_score = score
            best_match = tmpl
    return best_match or IMMIGRATION_TEMPLATES.get("australia_pr", {})


def _find_step_docs_from_template(template: dict, step_name: str) -> list:
    """Find matching step documents from template using fuzzy matching and synonym routing."""
    if not template:
        template = IMMIGRATION_TEMPLATES.get("australia_pr", {})
    step_lower = (step_name or "").lower().strip()
    step_clean = re.sub(r'^\d+[\.\s\-]+', '', step_lower).strip()

    # 1. Direct matching
    for tmpl_step_name, docs in template.get("steps", {}).items():
        tmpl_lower = tmpl_step_name.lower()
        if (tmpl_lower == step_lower or tmpl_lower == step_clean or
            tmpl_lower in step_lower or step_lower in tmpl_lower or
            tmpl_lower in step_clean or step_clean in tmpl_lower or
            any(w in step_clean for w in tmpl_lower.split() if len(w) > 3)):
            return docs

    # 2. Semantic synonym matching
    if any(k in step_lower for k in ["profile", "creation", "onboard", "intake", "personal", "identity", "initial"]):
        if "Profile Creation" in template.get("steps", {}):
            return template["steps"]["Profile Creation"]
        return [
            {"doc_name": "Valid Passport (Bio & Address Pages)", "description": "Color scan of valid passport bio and observation pages", "is_mandatory": True, "doc_type": "passport"},
            {"doc_name": "Digital Passport Photograph", "description": "Recent passport-sized color photograph with white background", "is_mandatory": True, "doc_type": "photo"},
            {"doc_name": "National Identity Card (Aadhaar / National ID)", "description": "Official government identity card (both sides)", "is_mandatory": True, "doc_type": "id_card"},
            {"doc_name": "Comprehensive CV / Resume", "description": "Detailed chronological work history and qualification summary", "is_mandatory": True, "doc_type": "other"},
            {"doc_name": "Birth Certificate / Proof of Age", "description": "Official birth certificate or 10th standard certificate", "is_mandatory": False, "doc_type": "legal"},
        ]

    if any(k in step_lower for k in ["document", "collection", "qualification", "education", "skill", "assessment", "work", "employment", "experience", "degree"]):
        if "Document Collection" in template.get("steps", {}):
            return template["steps"]["Document Collection"]
        if "Skills Assessment" in template.get("steps", {}):
            return template["steps"]["Skills Assessment"]
        return [
            {"doc_name": "Educational Degree / Qualification Certificate", "description": "Final degree certificate awarded by recognized university", "is_mandatory": True, "doc_type": "certificate"},
            {"doc_name": "Academic Transcripts & Marksheets", "description": "All semester / annual marksheets and official transcripts", "is_mandatory": True, "doc_type": "certificate"},
            {"doc_name": "Employment Reference Letters", "description": "Service reference letters on employer letterhead with duties and salary", "is_mandatory": True, "doc_type": "legal"},
            {"doc_name": "Salary Payslips & Tax Returns", "description": "First and last 3 payslips per employer plus Form 16 / ITR", "is_mandatory": True, "doc_type": "financial"},
            {"doc_name": "Bank Statements (Salary Credits)", "description": "Bank account statements showing official salary credits", "is_mandatory": True, "doc_type": "financial"},
        ]

    if any(k in step_lower for k in ["language", "english", "ielts", "pte", "toefl", "test"]):
        if "Language Testing" in template.get("steps", {}):
            return template["steps"]["Language Testing"]
        return [
            {"doc_name": "English Test Score Report (PTE/IELTS)", "description": "Official language test score report (valid 2-3 years)", "is_mandatory": True, "doc_type": "certificate"}
        ]

    if any(k in step_lower for k in ["eoi", "expression", "nomination", "state", "invitation", "ita"]):
        if "EOI Submission" in template.get("steps", {}):
            return template["steps"]["EOI Submission"]
        return [
            {"doc_name": "Points Calculation Evidence", "description": "Evidence for each points claim (age, English, qualifications, experience)", "is_mandatory": True, "doc_type": "other"},
            {"doc_name": "State Nomination Letter", "description": "State / territory nomination approval letter", "is_mandatory": False, "doc_type": "legal"}
        ]

    if any(k in step_lower for k in ["visa", "filing", "application", "lodgement", "lodge", "pcc", "medical"]):
        if "Visa Application" in template.get("steps", {}):
            return template["steps"]["Visa Application"]
        return [
            {"doc_name": "Police Clearance Certificate (PCC)", "description": "National PCC from each country lived 6+ months", "is_mandatory": True, "doc_type": "legal"},
            {"doc_name": "Health Examination Report", "description": "Medical examination report from approved panel clinic", "is_mandatory": True, "doc_type": "medical"},
            {"doc_name": "Personal Particulars Form 80", "description": "Completed Form 80 with full travel and address history", "is_mandatory": True, "doc_type": "other"}
        ]

    return [
        {"doc_name": "Supporting Document / Certificate", "description": f"Official documentation required for step {step_name}", "is_mandatory": True, "doc_type": "certificate"},
        {"doc_name": "Identification / Reference Proof", "description": "Relevant identity or reference verification document", "is_mandatory": False, "doc_type": "other"}
    ]


async def _web_search_context(product_name: str, step_name: str) -> str:
    """Fetch current immigration info via web search for AI context enrichment."""
    search_query = f"{product_name} {step_name} required documents official government"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                "https://www.google.com/search",
                params={"q": search_query, "num": 3},
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
                follow_redirects=True
            )
            if resp.status_code == 200:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(resp.text, "html.parser")
                snippets = []
                for g in soup.select(".BNeawe, .VwiC3b, .IsZvec"):
                    text = g.get_text(strip=True)
                    if len(text) > 30:
                        snippets.append(text)
                if snippets:
                    return "Current web search results:\n" + "\n".join(snippets[:5])
    except Exception:
        pass
    return ""


async def _call_ai(prompt: str, system_msg: str) -> str:
    from emergentintegrations.llm.chat import LlmChat, UserMessage
    from core.ai_models import model_for
    try:
        if not EMERGENT_LLM_KEY:
            return ""
        chat = LlmChat(
            api_key=EMERGENT_LLM_KEY,
            session_id=f"doc-suggest-{uuid.uuid4().hex[:8]}",
            system_message=system_msg
        ).with_model("anthropic", model_for("step_document_helper"))  # Phase 9.7 — Haiku 4.5
        return await chat.send_message(UserMessage(text=prompt))
    except Exception as e:
        logger.warning(f"AI service error: {e}")
        return ""


class AISuggestRequest(BaseModel):
    product_name: str
    step_name: str
    step_description: str = ""
    existing_docs: List[str] = []


class AIBulkSuggestRequest(BaseModel):
    product_name: str
    product_description: str = ""
    steps: List[dict] = []  # [{"step_name": "...", "description": "..."}]


@router.post("/ai-suggest-step-docs")
async def ai_suggest_step_documents(data: AISuggestRequest, current_user: dict = Depends(get_current_user)):
    """AI suggests documents for a specific workflow step using templates + web search + GPT."""
    if current_user["role"] not in ["admin", "case_manager"]:
        raise HTTPException(status_code=403, detail="Admin or CM only")

    # 1. Check templates first
    template = _find_best_template(data.product_name)
    template_docs = _find_step_docs_from_template(template, data.step_name) if template else []

    # If we have strong template match, return template docs directly (filtered)
    if template_docs:
        existing_lower = {d.lower() for d in data.existing_docs}
        filtered = [d for d in template_docs if d["doc_name"].lower() not in existing_lower]
        if filtered:
            await audit_logs_col.insert_one({
                "id": str(uuid.uuid4()), "user_id": current_user["id"],
                "action": "ai_doc_suggestion_template", "entity_type": "workflow_step",
                "entity_id": f"{data.product_name}/{data.step_name}",
                "new_value": {"source": "template", "count": len(filtered), "template": template.get("label", "")},
                "created_at": datetime.now(timezone.utc)
            })
            return {
                "suggestions": filtered,
                "source": "template",
                "template_name": template.get("label", ""),
                "fees_info": template.get("fees_info", ""),
                "government_url": template.get("government_url", ""),
            }

    # 2. No template match - use web search + AI
    web_context = await _web_search_context(data.product_name, data.step_name)

    existing_str = ""
    if data.existing_docs:
        existing_str = "\nAlready added documents (do NOT repeat these): " + ", ".join(data.existing_docs)

    template_context = ""
    if template:
        template_context = (
            f"\nReference info: {template.get('label', '')}. "
            f"Assessment bodies: {', '.join(template.get('assessment_bodies', []))}. "
            f"Language tests: {', '.join(template.get('language_tests', []))}. "
            f"Fees: {template.get('fees_info', 'N/A')}. "
            f"Official source: {template.get('government_url', '')}."
        )

    example = '[{"doc_name":"Passport Copy","description":"Clear copy of all passport pages","is_mandatory":true,"doc_type":"passport"}]'

    prompt = (
        f'For the immigration product "{data.product_name}", suggest ACCURATE required documents for step "{data.step_name}".\n'
        f'{("Step description: " + data.step_description) if data.step_description else ""}\n'
        f'{template_context}\n{web_context}\n{existing_str}\n\n'
        'IMPORTANT: Only suggest documents that are ACTUALLY required by the relevant government authority. '
        'Do NOT suggest generic/random documents. Base suggestions on real immigration requirements.\n\n'
        'Return a JSON array of document objects with:\n'
        '- "doc_name": exact professional document name as used by the government\n'
        '- "description": specific description including issuing authority where applicable\n'
        '- "is_mandatory": true if legally required, false if supporting\n'
        '- "doc_type": one of passport, visa, certificate, id_card, photo, financial, medical, legal, other\n\n'
        f'Suggest 3-6 documents. Return ONLY the JSON array.\nExample: {example}'
    )

    system_msg = (
        "You are an immigration documentation expert with up-to-date knowledge of global visa requirements. "
        "Only suggest documents that are genuinely required by government authorities. "
        "Include specific details like issuing bodies, validity periods, and official form numbers where applicable. "
        "Return ONLY valid JSON arrays."
    )

    suggestions = []
    result = await _call_ai(prompt, system_msg)
    if result:
        try:
            cleaned = result.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
                cleaned = cleaned.rsplit("```", 1)[0]
            parsed = json.loads(cleaned)
            if isinstance(parsed, list):
                suggestions = parsed
        except (json.JSONDecodeError, Exception):
            suggestions = []

    # If AI returned nothing or key is not set, fallback to smart template generator
    if not suggestions:
        fallback_docs = _find_step_docs_from_template(template, data.step_name)
        existing_lower = {d.lower() for d in data.existing_docs}
        suggestions = [d for d in fallback_docs if d["doc_name"].lower() not in existing_lower]

    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()), "user_id": current_user["id"],
        "action": "ai_doc_suggestion_ai", "entity_type": "workflow_step",
        "entity_id": f"{data.product_name}/{data.step_name}",
        "new_value": {"source": "ai+web", "count": len(suggestions)},
        "created_at": datetime.now(timezone.utc)
    })

    return {
        "suggestions": suggestions,
        "source": "ai",
        "fees_info": template.get("fees_info", "") if template else "",
        "government_url": template.get("government_url", "") if template else "",
    }


@router.post("/ai-suggest-bulk")
async def ai_suggest_bulk_documents(data: AIBulkSuggestRequest, current_user: dict = Depends(get_current_user)):
    """AI suggests documents for ALL steps of a product at once using templates + AI."""
    if current_user["role"] not in ["admin", "case_manager"]:
        raise HTTPException(status_code=403, detail="Admin or CM only")

    template = _find_best_template(data.product_name)
    suggestions = {}
    source = "ai"

    # Try template-first approach
    if template:
        for step in data.steps:
            step_name = step.get("step_name", "")
            tmpl_docs = _find_step_docs_from_template(template, step_name)
            if tmpl_docs:
                suggestions[step_name] = tmpl_docs
                source = "template"

    # If template covered all steps, return immediately
    if len(suggestions) == len(data.steps) and all(suggestions.values()):
        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()), "user_id": current_user["id"],
            "action": "ai_bulk_doc_suggestion_template", "entity_type": "product",
            "entity_id": data.product_name,
            "new_value": {"source": "template", "steps": len(data.steps), "template": template.get("label", "")},
            "created_at": datetime.now(timezone.utc)
        })
        return {
            "suggestions": suggestions,
            "source": "template",
            "template_name": template.get("label", ""),
            "fees_info": template.get("fees_info", ""),
            "government_url": template.get("government_url", ""),
        }

    # Steps not covered by template - use AI for those
    uncovered_steps = [s for s in data.steps if s.get("step_name", "") not in suggestions]
    if uncovered_steps:
        steps_str = ""
        for i, step in enumerate(uncovered_steps, 1):
            steps_str += f"\n{i}. {step.get('step_name', 'Step ' + str(i))}"
            if step.get("description"):
                steps_str += f" - {step['description']}"

        template_context = ""
        if template:
            template_context = (
                f"\nReference: {template.get('label', '')}. "
                f"Assessment bodies: {', '.join(template.get('assessment_bodies', []))}. "
                f"Fees: {template.get('fees_info', 'N/A')}."
            )

        desc_part = f" ({data.product_description})" if data.product_description else ""
        example_bulk = '{"Step Name": [{"doc_name":"Passport","description":"Valid passport","is_mandatory":true,"doc_type":"passport"}]}'

        prompt = (
            f'For "{data.product_name}"{desc_part}, suggest ACCURATE required documents for these steps:\n'
            f'{steps_str}\n{template_context}\n\n'
            'IMPORTANT: Only suggest documents ACTUALLY required by the government authority. No generic documents.\n\n'
            'Return a JSON object where keys are EXACT step names. Each doc must have:\n'
            '- "doc_name": official document name\n- "description": specific description with issuing authority\n'
            '- "is_mandatory": true/false\n- "doc_type": passport/visa/certificate/id_card/photo/financial/medical/legal/other\n\n'
            f'Return ONLY JSON.\nExample: {example_bulk}'
        )

        system_msg = (
            "You are an immigration documentation expert. Only suggest documents genuinely required by government authorities. "
            "Include specific details like form numbers, issuing bodies, and validity periods. Return ONLY valid JSON."
        )

        result = await _call_ai(prompt, system_msg)
        try:
            cleaned = result.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned[3:]
                cleaned = cleaned.rsplit("```", 1)[0]
            ai_suggestions = json.loads(cleaned)
            if isinstance(ai_suggestions, dict):
                # Match step names flexibly
                for step in uncovered_steps:
                    sn = step.get("step_name", "")
                    matched = ai_suggestions.get(sn) or next(
                        (v for k, v in ai_suggestions.items() if k.startswith(sn) or sn.startswith(k)), []
                    )
                    if matched:
                        suggestions[sn] = matched
                source = "template+ai" if any(s.get("step_name", "") in suggestions for s in data.steps) else "ai"
        except (json.JSONDecodeError, Exception):
            pass

    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()), "user_id": current_user["id"],
        "action": "ai_bulk_doc_suggestion", "entity_type": "product",
        "entity_id": data.product_name,
        "new_value": {"source": source, "steps": {k: len(v) for k, v in suggestions.items()}},
        "created_at": datetime.now(timezone.utc)
    })

    return {
        "suggestions": suggestions,
        "source": source,
        "fees_info": template.get("fees_info", "") if template else "",
        "government_url": template.get("government_url", "") if template else "",
    }


@router.get("/templates")
async def get_available_templates(current_user: dict = Depends(get_current_user)):
    """Get list of available immigration document templates."""
    if current_user["role"] not in ["admin", "case_manager"]:
        raise HTTPException(status_code=403, detail="Admin or CM only")
    templates = []
    for key, tmpl in IMMIGRATION_TEMPLATES.items():
        step_names = list(tmpl.get("steps", {}).keys())
        total_docs = sum(len(docs) for docs in tmpl.get("steps", {}).values())
        templates.append({
            "id": key,
            "label": tmpl["label"],
            "steps": step_names,
            "total_documents": total_docs,
            "government_url": tmpl.get("government_url", ""),
            "fees_info": tmpl.get("fees_info", ""),
            "assessment_bodies": tmpl.get("assessment_bodies", []),
        })
    return {"templates": templates}


# ============ OFFICIAL GOVERNMENT FORMS DATABASE ============

GOVERNMENT_FORMS = {
    "australia": {
        "country": "Australia",
        "authority": "Department of Home Affairs",
        "base_url": "https://immi.homeaffairs.gov.au",
        "forms": [
            {"form_id": "form_80", "name": "Form 80 - Personal Particulars for Assessment", "description": "Detailed personal history including travel, employment, education, and military service", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/80.pdf", "applies_to": ["189", "190", "491", "482", "500"], "category": "application", "mandatory": True},
            {"form_id": "form_1221", "name": "Form 1221 - Additional Personal Particulars", "description": "Supplementary personal details form required for some visa applications", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/1221.pdf", "applies_to": ["189", "190", "491"], "category": "application", "mandatory": False},
            {"form_id": "form_1393", "name": "Form 1393 - Application for Migration to Australia by a Skilled Worker", "description": "Main application form for skilled migration visa subclasses", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/1393.pdf", "applies_to": ["189", "190", "491"], "category": "application", "mandatory": True},
            {"form_id": "form_1276", "name": "Form 1276 - Application for a Student Visa", "description": "Application form for Student Visa Subclass 500", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/1276.pdf", "applies_to": ["500"], "category": "application", "mandatory": True},
            {"form_id": "form_1419", "name": "Form 1419 - Application for a Visitor Visa", "description": "Application form for Visitor Visa Subclass 600", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/1419.pdf", "applies_to": ["600"], "category": "application", "mandatory": True},
            {"form_id": "form_26", "name": "Form 26 - Medical Examination for Visa Applicant", "description": "Health examination form to be completed by a Bupa Medical Visa Services panel doctor", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/26.pdf", "applies_to": ["189", "190", "491", "482", "500", "600", "820"], "category": "medical", "mandatory": True},
            {"form_id": "form_160", "name": "Form 160 - Chest X-Ray Referral", "description": "Chest X-ray referral form for health assessment", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/160.pdf", "applies_to": ["189", "190", "491", "500"], "category": "medical", "mandatory": False},
            {"form_id": "form_956", "name": "Form 956 - Appointment of a Migration Agent", "description": "Authorise a registered migration agent to act on your behalf", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/956.pdf", "applies_to": ["189", "190", "491", "482", "500", "600", "820"], "category": "agent", "mandatory": False},
            {"form_id": "form_1023", "name": "Form 1023 - Notification of Changes in Circumstances", "description": "Notify DHA of changes to your application details", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/1023.pdf", "applies_to": ["189", "190", "491", "482", "500"], "category": "update", "mandatory": False},
            {"form_id": "form_40sp", "name": "Form 40SP - Sponsorship for Partner Visa", "description": "Sponsorship application form for partner visa", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/40sp.pdf", "applies_to": ["820", "801"], "category": "application", "mandatory": True},
            {"form_id": "form_47sp", "name": "Form 47SP - Application for Partner Visa", "description": "Main application form for Partner visa", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/47sp.pdf", "applies_to": ["820", "801"], "category": "application", "mandatory": True},
            {"form_id": "form_1424", "name": "Form 1424 - Application for Employer Nomination", "description": "Employer nomination form for TSS visa", "url": "https://immi.homeaffairs.gov.au/form-listing/forms/1424.pdf", "applies_to": ["482"], "category": "employer", "mandatory": True},
        ]
    },
    "canada": {
        "country": "Canada",
        "authority": "Immigration, Refugees and Citizenship Canada (IRCC)",
        "base_url": "https://www.canada.ca/en/immigration-refugees-citizenship",
        "forms": [
            {"form_id": "imm_0008", "name": "IMM 0008 - Generic Application Form for Canada", "description": "Main application form for permanent residence applications", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm0008enu_2d.pdf", "applies_to": ["express_entry", "pr", "family"], "category": "application", "mandatory": True},
            {"form_id": "imm_5645", "name": "IMM 5645 - Family Information", "description": "Detailed family member information for all immigration applications", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm5645e.pdf", "applies_to": ["express_entry", "pr", "family", "student", "work"], "category": "application", "mandatory": True},
            {"form_id": "imm_5669", "name": "IMM 5669 - Schedule A - Background/Declaration", "description": "Personal history including addresses, education, employment, and military service", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm5669e.pdf", "applies_to": ["express_entry", "pr"], "category": "application", "mandatory": True},
            {"form_id": "imm_5562", "name": "IMM 5562 - Supplementary Information Form", "description": "Additional personal information and travel history", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm5562e.pdf", "applies_to": ["express_entry", "pr"], "category": "application", "mandatory": True},
            {"form_id": "imm_5406", "name": "IMM 5406 - Additional Family Information", "description": "Additional details about family members for PR applications", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm5406e.pdf", "applies_to": ["express_entry", "pr", "family"], "category": "application", "mandatory": True},
            {"form_id": "imm_5707", "name": "IMM 5707 - Use of a Representative", "description": "Authorise a representative (lawyer, consultant, or other) to act on your behalf", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm5707e.pdf", "applies_to": ["express_entry", "pr", "student", "work", "visitor"], "category": "agent", "mandatory": False},
            {"form_id": "imm_1294", "name": "IMM 1294 - Application for Study Permit", "description": "Main application form for study permits", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm1294e.pdf", "applies_to": ["student"], "category": "application", "mandatory": True},
            {"form_id": "imm_1295", "name": "IMM 1295 - Application for Work Permit", "description": "Main application form for work permits (LMIA-based and open)", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm1295e.pdf", "applies_to": ["work"], "category": "application", "mandatory": True},
            {"form_id": "imm_5257", "name": "IMM 5257 - Application for Temporary Resident Visa", "description": "Visitor visa application form", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm5257e.pdf", "applies_to": ["visitor"], "category": "application", "mandatory": True},
            {"form_id": "imm_5476", "name": "IMM 5476 - Authority to Release Personal Information", "description": "Consent form for IRCC to release your info to a designated person", "url": "https://www.canada.ca/content/dam/ircc/migration/ircc/english/pdf/kits/forms/imm5476e.pdf", "applies_to": ["express_entry", "pr", "student", "work", "visitor"], "category": "consent", "mandatory": False},
        ]
    },
    "uk": {
        "country": "United Kingdom",
        "authority": "UK Visas and Immigration (UKVI)",
        "base_url": "https://www.gov.uk/government/organisations/uk-visas-and-immigration",
        "forms": [
            {"form_id": "vaf1a", "name": "VAF1A - Skilled Worker Application", "description": "Main application form for Skilled Worker visa (online via gov.uk)", "url": "https://www.gov.uk/skilled-worker-visa/apply", "applies_to": ["skilled_worker", "work"], "category": "application", "mandatory": True},
            {"form_id": "appendix_2", "name": "Appendix 2 - Household Income", "description": "Financial requirement evidence form for family route applications", "url": "https://www.gov.uk/government/publications/form-appendix-2-household-income", "applies_to": ["family", "spouse"], "category": "financial", "mandatory": True},
            {"form_id": "cas_form", "name": "CAS - Confirmation of Acceptance for Studies", "description": "Electronic document issued by licensed sponsor (university/college)", "url": "https://www.gov.uk/student-visa/your-course", "applies_to": ["student"], "category": "application", "mandatory": True},
            {"form_id": "tb_test", "name": "TB Test Certificate", "description": "Tuberculosis test from approved clinic (required for certain nationalities)", "url": "https://www.gov.uk/tb-test-visa/countries-where-you-need-a-tb-test", "applies_to": ["skilled_worker", "student", "family", "work"], "category": "medical", "mandatory": False},
            {"form_id": "atas", "name": "ATAS Certificate", "description": "Academic Technology Approval Scheme certificate for sensitive research subjects", "url": "https://www.gov.uk/guidance/academic-technology-approval-scheme", "applies_to": ["student"], "category": "academic", "mandatory": False},
        ]
    },
    "usa": {
        "country": "United States",
        "authority": "U.S. Citizenship and Immigration Services (USCIS)",
        "base_url": "https://www.uscis.gov",
        "forms": [
            {"form_id": "ds_160", "name": "DS-160 - Online Nonimmigrant Visa Application", "description": "Electronic visa application form for all nonimmigrant visa categories", "url": "https://ceac.state.gov/genniv/", "applies_to": ["h1b", "visitor", "student", "work", "b1b2", "f1", "j1"], "category": "application", "mandatory": True},
            {"form_id": "i_129", "name": "Form I-129 - Petition for Nonimmigrant Worker", "description": "Employer petition form for H-1B and other work visa categories", "url": "https://www.uscis.gov/i-129", "applies_to": ["h1b", "work", "l1"], "category": "employer", "mandatory": True},
            {"form_id": "i_20", "name": "Form I-20 - Certificate of Eligibility", "description": "Issued by SEVP-certified school for F-1 student visa applicants", "url": "https://studyinthestates.dhs.gov/students/prepare/students-and-the-form-i-20", "applies_to": ["f1", "student"], "category": "academic", "mandatory": True},
            {"form_id": "i_140", "name": "Form I-140 - Immigrant Petition for Alien Workers", "description": "Employer-filed petition for employment-based green card (EB-1/EB-2/EB-3)", "url": "https://www.uscis.gov/i-140", "applies_to": ["eb1", "eb2", "eb3", "green_card", "immigrant"], "category": "application", "mandatory": True},
            {"form_id": "i_485", "name": "Form I-485 - Application to Register Permanent Residence", "description": "Adjustment of status application for green card (filed within the US)", "url": "https://www.uscis.gov/i-485", "applies_to": ["green_card", "immigrant", "eb1", "eb2", "eb3"], "category": "application", "mandatory": True},
            {"form_id": "i_130", "name": "Form I-130 - Petition for Alien Relative", "description": "Family-based immigration petition filed by US citizen or permanent resident", "url": "https://www.uscis.gov/i-130", "applies_to": ["family", "spouse", "parent"], "category": "application", "mandatory": True},
            {"form_id": "i_864", "name": "Form I-864 - Affidavit of Support", "description": "Financial sponsorship form showing ability to support immigrant at 125% of poverty line", "url": "https://www.uscis.gov/i-864", "applies_to": ["family", "spouse", "green_card"], "category": "financial", "mandatory": True},
            {"form_id": "eta_9035", "name": "Form ETA-9035 - Labor Condition Application (LCA)", "description": "Department of Labor form certifying wage and working conditions for H-1B", "url": "https://flag.dol.gov/", "applies_to": ["h1b"], "category": "employer", "mandatory": True},
            {"form_id": "i_765", "name": "Form I-765 - Application for Employment Authorization", "description": "EAD (work permit) application for eligible immigrants", "url": "https://www.uscis.gov/i-765", "applies_to": ["green_card", "student", "asylum"], "category": "application", "mandatory": False},
            {"form_id": "i_131", "name": "Form I-131 - Application for Travel Document", "description": "Advance Parole for travel while adjustment of status is pending", "url": "https://www.uscis.gov/i-131", "applies_to": ["green_card", "asylum"], "category": "application", "mandatory": False},
        ]
    },
    "new_zealand": {
        "country": "New Zealand",
        "authority": "Immigration New Zealand (INZ)",
        "base_url": "https://www.immigration.govt.nz",
        "forms": [
            {"form_id": "inz_1015", "name": "INZ 1015 - Skilled Migrant Category Expression of Interest", "description": "EOI form for Skilled Migrant Category", "url": "https://www.immigration.govt.nz/documents/forms-and-guides/inz1015.pdf", "applies_to": ["skilled_migrant", "pr"], "category": "application", "mandatory": True},
            {"form_id": "inz_1007", "name": "INZ 1007 - Medical Certificate", "description": "Medical examination form completed by panel physician", "url": "https://www.immigration.govt.nz/documents/forms-and-guides/inz1007.pdf", "applies_to": ["skilled_migrant", "pr", "work", "student"], "category": "medical", "mandatory": True},
            {"form_id": "inz_1096", "name": "INZ 1096 - Chest X-Ray Certificate", "description": "Chest X-ray certificate for health screening", "url": "https://www.immigration.govt.nz/documents/forms-and-guides/inz1096.pdf", "applies_to": ["skilled_migrant", "pr", "work", "student"], "category": "medical", "mandatory": True},
            {"form_id": "inz_1025", "name": "INZ 1025 - Application for Work Visa", "description": "Main application form for work visa", "url": "https://www.immigration.govt.nz/documents/forms-and-guides/inz1025.pdf", "applies_to": ["work"], "category": "application", "mandatory": True},
            {"form_id": "inz_1012", "name": "INZ 1012 - Application for Student Visa", "description": "Application form for student visa", "url": "https://www.immigration.govt.nz/documents/forms-and-guides/inz1012.pdf", "applies_to": ["student"], "category": "application", "mandatory": True},
        ]
    },
    "uae": {
        "country": "United Arab Emirates",
        "authority": "Federal Authority for Identity, Citizenship, Customs and Port Security (ICP)",
        "base_url": "https://u.ae",
        "forms": [
            {"form_id": "uae_entry_permit", "name": "Entry Permit Application", "description": "Online entry permit application via ICP Smart Services or GDRFA", "url": "https://smartservices.icp.gov.ae/echannels/web/client/default.html", "applies_to": ["work", "golden", "visit", "student"], "category": "application", "mandatory": True},
            {"form_id": "uae_medical", "name": "Medical Fitness Test", "description": "Medical fitness certificate from DHA-approved center", "url": "https://www.dha.gov.ae/en/ServiceCatalogue/Service.aspx?ServiceId=186", "applies_to": ["work", "golden", "student"], "category": "medical", "mandatory": True},
            {"form_id": "uae_eid", "name": "Emirates ID Application", "description": "Emirates ID registration/renewal application", "url": "https://smartservices.icp.gov.ae/echannels/web/client/default.html", "applies_to": ["work", "golden", "student"], "category": "identity", "mandatory": True},
        ]
    },
    "singapore": {
        "country": "Singapore",
        "authority": "Ministry of Manpower (MOM) / Immigration & Checkpoints Authority (ICA)",
        "base_url": "https://www.mom.gov.sg",
        "forms": [
            {"form_id": "sg_ep_online", "name": "EP Online Application", "description": "Employment Pass online application via MOM EP Online portal", "url": "https://www.mom.gov.sg/passes-and-permits/employment-pass/apply-for-a-pass", "applies_to": ["ep", "work"], "category": "application", "mandatory": True},
            {"form_id": "sg_form_8", "name": "Form 8 - Application for Entry Permit / PR", "description": "Application for Singapore Permanent Residence", "url": "https://www.ica.gov.sg/reside/PR/apply", "applies_to": ["pr"], "category": "application", "mandatory": True},
            {"form_id": "sg_stpass", "name": "Student Pass Application (SOLAR)", "description": "Student Pass application via Student's Pass Online Application & Registration (SOLAR)", "url": "https://www.ica.gov.sg/enter/stpass/apply", "applies_to": ["student"], "category": "application", "mandatory": True},
        ]
    },
}


@router.get("/government-forms/{country}")
async def get_government_forms(country: str, current_user: dict = Depends(get_current_user)):
    """Get all official government forms for a country from regulatory authorities directory or fallback database."""
    try:
        from services.country_regulatory_authorities import get_country_authority_info
        auth_data = get_country_authority_info(country)
        if auth_data and auth_data.get("official_forms"):
            return {
                "country": auth_data["country_name"],
                "country_code": auth_data.get("country_code", ""),
                "authority": auth_data["authority_name"],
                "base_url": auth_data["official_portal_url"],
                "vfs_url": auth_data.get("vfs_url", ""),
                "forms": auth_data["official_forms"],
            }
    except Exception as e:
        logger.warning(f"Error checking country_regulatory_authorities for {country}: {e}")

    country_key = country.lower().replace(" ", "_")
    
    # Try direct match
    forms_data = GOVERNMENT_FORMS.get(country_key)
    
    # Try partial match
    if not forms_data:
        for key, data in GOVERNMENT_FORMS.items():
            if key in country_key or country_key in key or data["country"].lower() == country_key:
                forms_data = data
                break
    
    if not forms_data:
        return {"country": country, "authority": "", "forms": [], "message": f"No forms available for {country} yet"}
    
    return {
        "country": forms_data["country"],
        "authority": forms_data["authority"],
        "base_url": forms_data["base_url"],
        "vfs_url": "",
        "forms": forms_data["forms"],
    }


@router.get("/government-forms/{country}/{visa_type}")
async def get_government_forms_by_visa(country: str, visa_type: str, current_user: dict = Depends(get_current_user)):
    """Get official government forms filtered by visa type"""
    try:
        from services.country_regulatory_authorities import get_country_authority_info, get_country_official_forms
        auth_data = get_country_authority_info(country)
        if auth_data and auth_data.get("official_forms"):
            filtered_forms = get_country_official_forms(country, visa_type)
            return {
                "country": auth_data["country_name"],
                "country_code": auth_data.get("country_code", ""),
                "authority": auth_data["authority_name"],
                "base_url": auth_data["official_portal_url"],
                "vfs_url": auth_data.get("vfs_url", ""),
                "visa_type": visa_type,
                "forms": filtered_forms,
            }
    except Exception as e:
        logger.warning(f"Error checking country_regulatory_authorities for {country}/{visa_type}: {e}")

    country_key = country.lower().replace(" ", "_")
    visa_lower = visa_type.lower().replace(" ", "_").replace("-", "_")
    
    forms_data = GOVERNMENT_FORMS.get(country_key)
    if not forms_data:
        for key, data in GOVERNMENT_FORMS.items():
            if key in country_key or country_key in key or data["country"].lower() == country_key:
                forms_data = data
                break
    
    if not forms_data:
        return {"country": country, "visa_type": visa_type, "forms": []}
    
    # Filter forms that apply to this visa type
    filtered = [f for f in forms_data["forms"] if any(visa_lower in a or a in visa_lower for a in f["applies_to"])]
    
    # If no specific match, return all mandatory forms
    if not filtered:
        filtered = [f for f in forms_data["forms"] if f.get("mandatory")]
    
    return {
        "country": forms_data["country"],
        "authority": forms_data["authority"],
        "visa_type": visa_type,
        "forms": filtered,
    }


@router.get("/government-forms")
async def get_all_government_forms_countries(current_user: dict = Depends(get_current_user)):
    """Get list of countries that have government forms available"""
    seen_countries = set()
    countries = []

    # 1. First add from country_regulatory_authorities
    try:
        from services.country_regulatory_authorities import get_all_country_authorities_list
        for c in get_all_country_authorities_list():
            seen_countries.add(c["id"])
            seen_countries.add(c["country"].lower())
            countries.append({
                "id": c["id"],
                "country": c["country"],
                "country_code": c.get("country_code", ""),
                "authority": c["authority"],
                "total_forms": c["total_forms"],
                "base_url": c["official_portal_url"],
                "vfs_url": c.get("vfs_url", ""),
            })
    except Exception as e:
        logger.warning(f"Error loading country_regulatory_authorities list: {e}")

    # 2. Add any remaining from legacy GOVERNMENT_FORMS
    for key, data in GOVERNMENT_FORMS.items():
        if key not in seen_countries and data["country"].lower() not in seen_countries:
            countries.append({
                "id": key,
                "country": data["country"],
                "authority": data["authority"],
                "total_forms": len(data["forms"]),
                "base_url": data["base_url"],
                "vfs_url": "",
            })
            seen_countries.add(key)

    countries.sort(key=lambda x: x["country"])
    return {"countries": countries}
