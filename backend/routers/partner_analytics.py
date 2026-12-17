import os
import re
from datetime import datetime, timezone, timedelta
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, Depends, Query
from core.database import db
from routers.auth import get_current_user

router = APIRouter(prefix="/partner-analytics", tags=["Partner Analytics"])

sales_col = db["sales"]
pre_assessments_col = db["pre_assessments"]
leads_col = db["leads"]
cases_col = db["cases"]
users_col = db["users"]
surveys_col = db["surveys"]


@router.get("/performance")
async def get_performance(current_user: dict = Depends(get_current_user)):
    """Get partner performance metrics"""
    partner_id = current_user["id"]
    is_admin = current_user["role"] == "admin"
    query = {} if is_admin else {"partner_id": partner_id}

    # Sales stats
    total_sales = await sales_col.count_documents(query)
    approved_sales = await sales_col.count_documents({**query, "status": "approved"})
    pending_sales = await sales_col.count_documents({**query, "status": "pending"})
    rejected_sales = await sales_col.count_documents({**query, "status": "rejected"})

    # Revenue
    pipeline = [{"$match": {**query, "status": "approved"}},
                {"$group": {"_id": None, "total_fee": {"$sum": "$fee_amount"},
                            "total_received": {"$sum": "$amount_received"},
                            "total_commission": {"$sum": "$commission_amount"}}}]
    rev = await sales_col.aggregate(pipeline).to_list(1)
    rev_data = rev[0] if rev else {"total_fee": 0, "total_received": 0, "total_commission": 0}

    # Pre-assessment stats
    pa_query = {} if is_admin else {"partner_id": partner_id}
    total_leads = await pre_assessments_col.count_documents(pa_query)
    approved_leads = await pre_assessments_col.count_documents({**pa_query, "stage": {"$in": ["approved", "proposal_sent", "case_created"]}})
    rejected_leads = await pre_assessments_col.count_documents({**pa_query, "stage": {"$in": ["rejected", "refund_initiated", "refunded"]}})

    # Conversion rate
    conversion_rate = round((approved_sales / total_leads * 100) if total_leads > 0 else 0, 1)

    # Average deal size
    avg_deal = round(rev_data["total_fee"] / approved_sales) if approved_sales > 0 else 0

    # Monthly trend (last 6 months)
    monthly_trend = []
    for i in range(5, -1, -1):
        month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0) - timedelta(days=30 * i)
        month_end = month_start + timedelta(days=32)
        month_end = month_end.replace(day=1)
        month_sales = await sales_col.count_documents({
            **query, "status": "approved",
            "created_at": {"$gte": month_start, "$lt": month_end}
        })
        month_rev_pipeline = [
            {"$match": {**query, "status": "approved", "created_at": {"$gte": month_start, "$lt": month_end}}},
            {"$group": {"_id": None, "revenue": {"$sum": "$fee_amount"}, "commission": {"$sum": "$commission_amount"}}}
        ]
        month_rev = await sales_col.aggregate(month_rev_pipeline).to_list(1)
        m_data = month_rev[0] if month_rev else {"revenue": 0, "commission": 0}
        monthly_trend.append({
            "month": month_start.strftime("%b %Y"),
            "sales": month_sales,
            "revenue": m_data.get("revenue", 0),
            "commission": m_data.get("commission", 0)
        })

    # Top products
    product_pipeline = [
        {"$match": {**query, "status": "approved"}},
        {"$group": {"_id": "$product_name", "count": {"$sum": 1}, "revenue": {"$sum": "$fee_amount"}}},
        {"$sort": {"count": -1}}, {"$limit": 5}
    ]
    top_products = await sales_col.aggregate(product_pipeline).to_list(5)

    # Top countries (from pre-assessments)
    country_pipeline = [
        {"$match": pa_query},
        {"$group": {"_id": "$country", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}}, {"$limit": 5}
    ]
    top_countries = await pre_assessments_col.aggregate(country_pipeline).to_list(5)

    return {
        "sales": {
            "total": total_sales, "approved": approved_sales,
            "pending": pending_sales, "rejected": rejected_sales,
            "approval_rate": round((approved_sales / total_sales * 100) if total_sales > 0 else 0, 1)
        },
        "revenue": {
            "total_fee": rev_data.get("total_fee", 0),
            "total_received": rev_data.get("total_received", 0),
            "total_commission": rev_data.get("total_commission", 0),
            "avg_deal_size": avg_deal,
            "collection_rate": round((rev_data.get("total_received", 0) / rev_data.get("total_fee", 1)) * 100, 1) if rev_data.get("total_fee", 0) > 0 else 0
        },
        "leads": {
            "total": total_leads, "approved": approved_leads,
            "rejected": rejected_leads,
            "conversion_rate": conversion_rate
        },
        "monthly_trend": monthly_trend,
        "top_products": [{"name": p["_id"] or "Unknown", "count": p["count"], "revenue": p["revenue"]} for p in top_products],
        "top_countries": [{"name": c["_id"] or "Unknown", "count": c["count"]} for c in top_countries],
    }


@router.get("/leaderboard")
async def get_leaderboard(current_user: dict = Depends(get_current_user)):
    """Get partner leaderboard"""
    pipeline = [
        {"$match": {"status": "approved"}},
        {"$group": {
            "_id": "$partner_id",
            "partner_name": {"$first": "$partner_name"},
            "total_sales": {"$sum": 1},
            "total_revenue": {"$sum": "$fee_amount"},
            "total_commission": {"$sum": "$commission_amount"},
        }},
        {"$sort": {"total_revenue": -1}},
        {"$limit": 10}
    ]
    leaders = await sales_col.aggregate(pipeline).to_list(10)

    result = []
    for idx, leader in enumerate(leaders):
        # Get lead count
        leads = await pre_assessments_col.count_documents({"partner_id": leader["_id"]})
        result.append({
            "rank": idx + 1,
            "partner_id": leader["_id"],
            "partner_name": leader.get("partner_name", "Unknown"),
            "total_sales": leader["total_sales"],
            "total_revenue": leader["total_revenue"],
            "total_commission": leader["total_commission"],
            "total_leads": leads,
            "is_you": leader["_id"] == current_user["id"]
        })

    return result


@router.get("/targets")
async def get_targets(current_user: dict = Depends(get_current_user)):
    """Get partner monthly targets and progress"""
    partner_id = current_user["id"]
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    query = {"partner_id": partner_id, "created_at": {"$gte": month_start}}
    month_sales = await sales_col.count_documents({**query})
    month_approved = await sales_col.count_documents({**query, "status": "approved"})

    rev_pipeline = [
        {"$match": {**query, "status": "approved"}},
        {"$group": {"_id": None, "revenue": {"$sum": "$fee_amount"}, "commission": {"$sum": "$commission_amount"}}}
    ]
    rev = await sales_col.aggregate(rev_pipeline).to_list(1)
    rev_data = rev[0] if rev else {"revenue": 0, "commission": 0}

    month_leads = await pre_assessments_col.count_documents({"partner_id": partner_id, "created_at": {"$gte": month_start}})

    # Default targets (can be made configurable later)
    targets = {
        "monthly_sales_target": 10,
        "monthly_revenue_target": 500000,
        "monthly_leads_target": 15,
        "monthly_commission_target": 50000,
    }

    return {
        "current_month": now.strftime("%B %Y"),
        "targets": targets,
        "progress": {
            "sales": month_sales,
            "approved_sales": month_approved,
            "revenue": rev_data.get("revenue", 0),
            "commission": rev_data.get("commission", 0),
            "leads": month_leads,
        },
        "completion": {
            "sales": round((month_sales / targets["monthly_sales_target"]) * 100, 1) if targets["monthly_sales_target"] > 0 else 0,
            "revenue": round((rev_data.get("revenue", 0) / targets["monthly_revenue_target"]) * 100, 1) if targets["monthly_revenue_target"] > 0 else 0,
            "leads": round((month_leads / targets["monthly_leads_target"]) * 100, 1) if targets["monthly_leads_target"] > 0 else 0,
            "commission": round((rev_data.get("commission", 0) / targets["monthly_commission_target"]) * 100, 1) if targets["monthly_commission_target"] > 0 else 0,
        }
    }


CRM_TO_PIPELINE_STAGE = {
    "closed_won": "converted",
    "won": "converted",
    "converted": "converted",
    "connected": "contacted",
    "interested": "prospect",
    "qualified": "under_review",
    "assessment": "under_review",
    "proposal": "proposal_sent",
    "negotiation": "proposal_sent",
    "payment_pending": "payment_pending",
    "payment_received": "payment_received",
    "lost": "rejected",
    "not_interested": "not_interested",
    "rejected": "rejected",
    "refunded": "refunded",
    "case_created": "case_created",
    "new": "new",
    "contacted": "contacted",
    "not_connected": "not_connected",
    "under_review": "under_review",
    "approved": "approved",
    "proposal_sent": "proposal_sent",
    "proposal_paid": "proposal_paid",
    "awaiting_final_approval": "awaiting_final_approval",
    "prospect": "prospect",
}


@router.get("/pipeline-summary")
async def get_pipeline_summary(
    partner_id: Optional[str] = Query(None),
    current_user: dict = Depends(get_current_user)
):
    """Get lead and pre-assessment pipeline summary grouped by stage for partner"""
    user_role = str(current_user.get("role") or "").strip().lower()
    user_rbac = str(current_user.get("rbac_role") or "").strip().lower()
    is_admin = user_role in ["admin", "admin_owner", "super_admin"] or user_rbac in ["admin", "admin_owner", "super_admin"]

    # Target partner identifier
    target_id = partner_id if (partner_id and partner_id != "all") else current_user.get("id")
    target_user = current_user
    if partner_id and partner_id != "all" and partner_id != current_user.get("id"):
        fetched_user = await users_col.find_one({"$or": [{"id": partner_id}, {"_id": partner_id}]})
        if fetched_user:
            target_user = fetched_user

    target_name = (target_user.get("name") or "").strip()
    target_email = (target_user.get("email") or "").lower().strip()
    target_first = target_name.split()[0] if target_name else ""

    show_all = is_admin and (partner_id == "all")

    # Build query for leads_col & pre_assessments_col
    lead_filter = {}
    pa_filter = {}

    if not show_all:
        lead_or = []
        if target_id:
            lead_or.extend([
                {"assigned_to": target_id},
                {"partner_id": target_id},
                {"assigned_sales_rep_id": target_id},
                {"assigned_sales_person_id": target_id},
                {"sales_person_id": target_id},
            ])
        if target_email:
            lead_or.extend([
                {"assigned_to": target_email},
                {"assigned_to_email": target_email},
                {"assigned_to": {"$regex": f"^{re.escape(target_email)}$", "$options": "i"}},
            ])
        if target_name:
            lead_or.extend([
                {"assigned_to": {"$regex": f"^{re.escape(target_name)}$", "$options": "i"}},
                {"assigned_to_name": {"$regex": f"^{re.escape(target_name)}$", "$options": "i"}},
                {"partner_name": {"$regex": f"^{re.escape(target_name)}$", "$options": "i"}},
                {"assigned_sales_person_name": {"$regex": f"^{re.escape(target_name)}$", "$options": "i"}},
            ])
        if target_first and len(target_first) >= 3:
            lead_or.extend([
                {"assigned_to": {"$regex": f"^{re.escape(target_first)}$", "$options": "i"}},
                {"assigned_to_name": {"$regex": f"^{re.escape(target_first)}$", "$options": "i"}},
            ])
        lead_filter = {"$or": lead_or} if lead_or else {"assigned_to": "__none__"}

        pa_or = []
        if target_id:
            pa_or.extend([
                {"partner_id": target_id},
                {"assigned_to": target_id},
                {"assigned_sales_person_id": target_id},
                {"created_by_user_id": target_id},
            ])
        if target_name:
            pa_or.extend([
                {"partner_name": {"$regex": f"^{re.escape(target_name)}$", "$options": "i"}},
                {"assigned_to_name": {"$regex": f"^{re.escape(target_name)}$", "$options": "i"}},
            ])
        pa_filter = {"$or": pa_or} if pa_or else {"partner_id": "__none__"}

    # Fetch leads
    leads_cursor = leads_col.find(lead_filter)
    leads_docs = await leads_cursor.to_list(2000)

    # Fetch pre_assessments
    pa_cursor = pre_assessments_col.find(pa_filter)
    pa_docs = await pa_cursor.to_list(2000)

    # Unified items map keyed by canonical identifier (lead_number / pa_number / id / email)
    unified_items = {}

    # Process pre_assessments first
    for pa in pa_docs:
        key = (pa.get("pa_number") or pa.get("lead_number") or pa.get("id") or "").strip().lower()
        if not key:
            key = (pa.get("client_email") or "").strip().lower()
        if not key:
            key = str(pa.get("_id") or "")

        raw_st = (pa.get("stage") or "new").lower().strip()
        norm_st = CRM_TO_PIPELINE_STAGE.get(raw_st, raw_st)

        c_at = pa.get("created_at")
        if c_at and hasattr(c_at, "isoformat"):
            c_at = c_at.isoformat()
        elif c_at:
            c_at = str(c_at)

        unified_items[key] = {
            "id": pa.get("id") or str(pa.get("_id")),
            "pa_number": pa.get("pa_number") or pa.get("lead_number") or "N/A",
            "client_name": pa.get("client_name") or "Client",
            "client_email": pa.get("client_email") or "",
            "client_mobile": pa.get("client_mobile") or pa.get("client_phone") or pa.get("phone") or "",
            "country": pa.get("country") or pa.get("country_of_interest") or "Global",
            "service_type": pa.get("service_type") or pa.get("service_interested") or "PR",
            "created_at": c_at,
            "resume_file_id": pa.get("resume_file_id"),
            "resume_url": pa.get("resume_url"),
            "resume_filename": pa.get("resume_filename"),
            "stage": norm_st,
            "raw_stage": raw_st,
            "status": pa.get("status") or raw_st,
            "source": pa.get("source") or "pre_assessment",
            "updated_at": str(pa.get("updated_at") or c_at or ""),
        }

    # Process leads (CRM leads reflect real-time CRM stage and assignment updates)
    for lead in leads_docs:
        key = (lead.get("lead_number") or lead.get("pa_number") or lead.get("id") or "").strip().lower()
        if not key:
            key = (lead.get("email") or "").strip().lower()
        if not key:
            key = str(lead.get("_id") or "")

        raw_st = (lead.get("stage") or lead.get("status") or "new").lower().strip()
        norm_st = CRM_TO_PIPELINE_STAGE.get(raw_st, raw_st)

        c_at = lead.get("created_at")
        if c_at and hasattr(c_at, "isoformat"):
            c_at = c_at.isoformat()
        elif c_at:
            c_at = str(c_at)

        lead_item = {
            "id": lead.get("id") or str(lead.get("_id")),
            "pa_number": lead.get("lead_number") or lead.get("pa_number") or "N/A",
            "client_name": lead.get("name") or lead.get("client_name") or "Client",
            "client_email": lead.get("email") or lead.get("client_email") or "",
            "client_mobile": lead.get("phone") or lead.get("whatsapp_number") or lead.get("client_mobile") or "",
            "country": lead.get("country_of_interest") or lead.get("interested_country") or lead.get("country") or "Global",
            "service_type": lead.get("service_interested") or lead.get("service_type") or "PR",
            "created_at": c_at,
            "resume_file_id": lead.get("resume_file_id"),
            "resume_url": lead.get("resume_url"),
            "resume_filename": lead.get("resume_filename"),
            "stage": norm_st,
            "raw_stage": raw_st,
            "status": lead.get("status") or raw_st,
            "source": lead.get("source") or "crm_lead",
            "updated_at": str(lead.get("updated_at") or c_at or ""),
        }

        if key in unified_items:
            existing = unified_items[key]
            existing["stage"] = norm_st
            existing["raw_stage"] = raw_st
            existing["status"] = lead.get("status") or raw_st
            if not existing["client_email"] and lead_item["client_email"]:
                existing["client_email"] = lead_item["client_email"]
            if not existing["client_mobile"] and lead_item["client_mobile"]:
                existing["client_mobile"] = lead_item["client_mobile"]
            if not existing["resume_file_id"] and lead_item["resume_file_id"]:
                existing["resume_file_id"] = lead_item["resume_file_id"]
            if not existing["resume_url"] and lead_item["resume_url"]:
                existing["resume_url"] = lead_item["resume_url"]
            if lead_item["pa_number"] != "N/A":
                existing["pa_number"] = lead_item["pa_number"]
        else:
            unified_items[key] = lead_item

    # Group by stage
    result = {}
    for item in unified_items.values():
        st = item.get("stage") or "new"
        if st not in result:
            result[st] = {"count": 0, "items": []}
        result[st]["count"] += 1
        result[st]["items"].append(item)

    # Sort items inside each stage by created_at descending
    for st in result:
        result[st]["items"].sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)

    return result
