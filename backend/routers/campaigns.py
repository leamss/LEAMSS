"""Email Campaign Manager & Marketing Router"""
from __future__ import annotations

import html
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from core.auth import get_current_user
from core.database import db
from core.navratri_automation import get_navratri_category
from core.rbac.dependencies import require_any_permission
from routers.crm_website_leads import ALL_CATEGORIES, CATEGORY_METADATA, lead_matches_category
from services.email_service import RESEND_KEY_ENV, send_email

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/campaigns", tags=["campaigns"])
campaigns_col = db["campaigns"]
campaign_recipients_col = db["campaign_recipients"]
email_unsubscribes_col = db["email_unsubscribes"]
sender_profiles_col = db["email_sender_profiles"]
audit_logs_col = db["email_marketing_audit_logs"]
users_col = db["users"]
leads_col = db["leads"]
pre_assessments_col = db["pre_assessments"]
cases_col = db["cases"]

# Phase 21.N — Granular RBAC for Email Marketing Hierarchy
_CAMP_VIEW = require_any_permission(
    "email_campaign.view.all", "email_campaign.view.own", "email_campaign.create.any",
    "campaign.view.all", "campaign.view.own", "marketing.view.all", "content.view.all",
    _legacy_role="admin",
)
_CAMP_CREATE = require_any_permission(
    "email_campaign.create.any", "email_campaign.send.any",
    "campaign.create.any", "campaign.update.all", "campaign.update.own",
    "marketing.update.all", "content.create.any",
    _legacy_role="admin",
)
_CAMP_SEND = require_any_permission(
    "email_campaign.send.any", "campaign.send.any", "marketing.update.all",
    _legacy_role="admin",
)
_CAMP_DELETE = require_any_permission(
    "email_campaign.delete.any", "campaign.delete.any", "marketing.update.all",
    _legacy_role="admin",
)
_CAMP_SENDER_MANAGE = require_any_permission(
    "email_campaign.sender.manage", "marketing.update.all",
    _legacy_role="admin",
)
_CAMP_AUDIT_VIEW = require_any_permission(
    "email_campaign.audit.view", "email_campaign.view.all", "campaign.view.all", "marketing.view.all",
    _legacy_role="admin",
)
_CAMP_SUPPRESSION_MANAGE = require_any_permission(
    "email_campaign.suppression.manage", "email_campaign.send.any", "marketing.update.all",
    _legacy_role="admin",
)


def _compute_email_permissions(user: Dict[str, Any]) -> Dict[str, bool]:
    role = user.get("rbac_role") or user.get("role")
    perms = set(user.get("permissions") or [])
    is_admin = role in ("admin", "admin_owner") or "*" in perms
    return {
        "can_view_all": is_admin or bool(perms & {"email_campaign.view.all", "campaign.view.all", "marketing.view.all"}),
        "can_create": is_admin or bool(perms & {"email_campaign.create.any", "email_campaign.send.any", "campaign.create.any", "campaign.update.all", "campaign.update.own", "marketing.update.all", "content.create.any"}),
        "can_send": is_admin or bool(perms & {"email_campaign.send.any", "campaign.send.any", "marketing.update.all"}),
        "can_delete": is_admin or bool(perms & {"email_campaign.delete.any", "campaign.delete.any", "marketing.update.all"}),
        "can_manage_senders": is_admin or bool(perms & {"email_campaign.sender.manage", "marketing.update.all"}),
        "can_view_audit": is_admin or bool(perms & {"email_campaign.audit.view", "email_campaign.view.all", "campaign.view.all", "marketing.view.all"}),
        "can_manage_suppression": is_admin or bool(perms & {"email_campaign.suppression.manage", "email_campaign.send.any", "marketing.update.all"}),
    }


async def _record_audit(
    action: str,
    actor: Optional[Dict[str, Any]] = None,
    campaign_id: Optional[str] = None,
    campaign_name: Optional[str] = None,
    from_address: Optional[str] = None,
    target_audience: Optional[str] = None,
    recipient_count: Optional[int] = None,
    details: Optional[str] = None,
    request: Optional[Request] = None,
) -> None:
    """Persist an immutable audit log entry for HOD & Admin tracking."""
    actor = actor or {}
    ip = None
    if request is not None:
        ip = request.headers.get("x-forwarded-for") or (request.client.host if request.client else None)
    doc = {
        "id": str(uuid.uuid4()),
        "action": action,
        "actor_id": actor.get("id"),
        "actor_name": actor.get("name") or actor.get("email") or "System",
        "actor_email": actor.get("email") or "",
        "actor_role": actor.get("rbac_role") or actor.get("role") or "",
        "campaign_id": campaign_id,
        "campaign_name": campaign_name,
        "from_address": from_address,
        "target_audience": target_audience,
        "recipient_count": recipient_count,
        "details": details or "",
        "ip_address": ip,
        "created_at": datetime.now(timezone.utc),
    }
    try:
        await audit_logs_col.insert_one(doc)
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[campaigns] Failed to write audit log: {exc!r}")

# 1x1 transparent GIF for email open tracking
_TRACKING_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
    b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
    b"\x00\x02\x02D\x01\x00;"
)


def _serialize_dates(doc: Dict[str, Any], fields: List[str]) -> Dict[str, Any]:
    for field in fields:
        if isinstance(doc.get(field), datetime):
            doc[field] = doc[field].isoformat()
    return doc


def _render_placeholders(text: str, recipient: Dict[str, Any], unsubscribe_url: str = "") -> str:
    if not text:
        return ""
    name = (recipient.get("name") or "").strip() or "Valued Client"
    first_name = name.split()[0] if name else "there"
    email = recipient.get("email") or ""
    replacements = {
        "{{name}}": name,
        "{name}": name,
        "{{first_name}}": first_name,
        "{first_name}": first_name,
        "{{email}}": email,
        "{email}": email,
        "{{unsubscribe_url}}": unsubscribe_url,
        "{unsubscribe_url}": unsubscribe_url,
    }
    rendered = text
    for token, val in replacements.items():
        rendered = rendered.replace(token, val)
    return rendered


def _looks_like_html(body: str) -> bool:
    return bool(re.search(r"<(html|body|div|p|table|h[1-6]|br|a)\b", body or "", re.IGNORECASE))


def _wrap_branded_html(
    subject: str,
    body: str,
    unsubscribe_url: str = "",
    tracking_pixel_url: str = "",
    preheader: str = "",
) -> str:
    """Wrap plain text or partial HTML in a clean LEAMSS-branded responsive email shell."""
    if _looks_like_html(body):
        inner_html = body
    else:
        paragraphs = [
            f"<p style='margin:0 0 14px 0;line-height:1.6;color:#334155;font-size:15px;'>{html.escape(line).replace(chr(10), '<br/>')}</p>"
            for line in (body or "").split("\n\n")
            if line.strip()
        ]
        inner_html = "\n".join(paragraphs) or "<p></p>"

    preheader_html = (
        f"<div style='display:none;max-height:0;overflow:hidden;opacity:0;color:transparent;'>{html.escape(preheader)}</div>"
        if preheader
        else ""
    )
    unsub_html = (
        f"<p style='margin:8px 0 0 0;font-size:12px;color:#94a3b8;'>"
        f"Prefer not to receive marketing emails? <a href='{html.escape(unsubscribe_url)}' style='color:#2a777a;text-decoration:underline;'>Unsubscribe here</a>."
        f"</p>"
        if unsubscribe_url
        else ""
    )
    pixel_html = (
        f"<img src='{html.escape(tracking_pixel_url)}' width='1' height='1' alt='' style='display:none;border:0;' />"
        if tracking_pixel_url
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /><meta name="viewport" content="width=device-width, initial-scale=1.0" /><title>{html.escape(subject)}</title></head>
<body style="margin:0;padding:0;background-color:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;">
  {preheader_html}
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background-color:#f8fafc;padding:28px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="600" cellspacing="0" cellpadding="0" style="max-width:600px;width:100%;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 2px 8px rgba(15,23,42,0.04);">
          <tr>
            <td style="background:linear-gradient(135deg,#1d5658 0%,#2a777a 100%);padding:24px 32px;text-align:left;">
              <span style="font-size:20px;font-weight:700;letter-spacing:0.5px;color:#ffffff;">LEAMSS</span>
              <span style="display:block;font-size:12px;color:#cbd5e1;margin-top:4px;">Migration &amp; Global Mobility Advisory</span>
            </td>
          </tr>
          <tr>
            <td style="padding:32px;">
              {inner_html}
            </td>
          </tr>
          <tr>
            <td style="background:#f1f5f9;padding:20px 32px;text-align:center;border-top:1px solid #e2e8f0;">
              <p style="margin:0;font-size:12px;color:#64748b;">LEAMSS Advisory &middot; <a href="https://app.leamss.com" style="color:#2a777a;text-decoration:none;">app.leamss.com</a></p>
              {unsub_html}
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
  {pixel_html}
</body>
</html>"""


async def _get_unsubscribed_set() -> set[str]:
    docs = await email_unsubscribes_col.find({}, {"_id": 0, "email": 1}).to_list(5000)
    return {d["email"].strip().lower() for d in docs if d.get("email")}


def _matches_country(doc: Dict[str, Any], country_filter: Optional[str]) -> bool:
    if not country_filter or country_filter == "all":
        return True
    cf = country_filter.strip().lower()
    aliases = {
        "au": {"au", "aus", "australia"},
        "ca": {"ca", "can", "canada"},
        "uk": {"uk", "gb", "united kingdom", "england"},
        "de": {"de", "deu", "germany"},
        "us": {"us", "usa", "united states"},
        "nz": {"nz", "nzl", "new zealand"},
    }
    accepted = aliases.get(cf, {cf})
    for key in ("country", "country_of_interest", "target_country", "country_code"):
        val = str(doc.get(key) or "").strip().lower()
        if val in accepted or any(a in val for a in accepted if len(a) > 2):
            return True
    return False


def _is_strict_navratri_lead(lead: Dict[str, Any]) -> bool:
    """Return True only for genuine Navratri offer enquiries (not all general CRM leads)."""
    if lead.get("is_navratri") is True:
        return True
    if str(lead.get("unique_id") or "").strip().upper().startswith("NN"):
        return True
    for field in ("source", "subsource", "marketing_source", "utm_campaign", "service_interested", "offer_name", "campaign"):
        if "navratri" in str(lead.get(field) or "").lower():
            return True
    for tag in lead.get("tags") or []:
        if "navratri" in str(tag or "").lower():
            return True
    return False


async def _resolve_recipients(
    target_audience: str,
    target_roles: Optional[List[str]] = None,
    custom_emails: Optional[List[Any]] = None,
    audience_filters: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Resolve deduplicated CRM recipients across Users, Leads, Navratri, Pre-Assessments, Cases, or Custom lists."""
    filters = audience_filters or {}
    country_filter = filters.get("country")
    raw: List[Dict[str, Any]] = []

    if target_audience == "custom":
        for item in custom_emails or []:
            if isinstance(item, str):
                email = item.strip()
                if "@" in email:
                    raw.append({"email": email, "name": email.split("@")[0]})
            elif isinstance(item, dict) and item.get("email") and "@" in item["email"]:
                raw.append({"email": item["email"].strip(), "name": (item.get("name") or "").strip()})

    elif target_audience == "leads":
        query: Dict[str, Any] = {}
        lead_status = filters.get("lead_status")
        source = filters.get("source")
        category = filters.get("category")
        if lead_status and lead_status != "all":
            query["$or"] = [{"status": lead_status}, {"stage": lead_status}]
        if source and source != "all":
            query["source"] = {"$regex": re.escape(source.strip()), "$options": "i"}
        leads = await leads_col.find(query, {"_id": 0}).to_list(3000)
        for lead in leads:
            if not (lead.get("email") and "@" in lead["email"]):
                continue
            if not _matches_country(lead, country_filter):
                continue
            if category and category != "all":
                known_cats = {c.lower() for c in ALL_CATEGORIES}
                if category.strip().lower() in known_cats:
                    if not lead_matches_category(lead, category):
                        continue
                else:
                    lead_cat = str(
                        lead.get("category") or lead.get("lead_category") or lead.get("enquiry_category") or ""
                    ).strip().lower()
                    if lead_cat != category.strip().lower():
                        continue
            raw.append({"email": lead["email"].strip(), "name": lead.get("name", ""), "lead_id": lead.get("id")})

    elif target_audience == "navratri":
        nav_status = filters.get("navratri_status")
        leads = await leads_col.find({}, {"_id": 0}).to_list(3000)
        for lead in leads:
            if not (lead.get("email") and "@" in lead["email"]):
                continue
            if not _is_strict_navratri_lead(lead):
                continue
            if not _matches_country(lead, country_filter):
                continue
            cat = get_navratri_category(lead)
            if nav_status and nav_status != "all" and cat != nav_status:
                continue
            raw.append({
                "email": lead["email"].strip(),
                "name": lead.get("name", ""),
                "lead_id": lead.get("id"),
                "segment": cat,
            })

    elif target_audience == "pre_assessments":
        pa_stage = filters.get("pa_stage")
        pas = await pre_assessments_col.find(
            {},
            {"_id": 0, "id": 1, "client_email": 1, "client_name": 1, "stage": 1, "fee_payment_status": 1, "country": 1, "target_country": 1},
        ).to_list(3000)
        for pa in pas:
            email = (pa.get("client_email") or "").strip()
            if not email or "@" not in email:
                continue
            if not _matches_country(pa, country_filter):
                continue
            if pa_stage and pa_stage != "all":
                if pa_stage in ("paid", "unpaid"):
                    if (pa.get("fee_payment_status") or "").lower() != pa_stage:
                        continue
                elif (pa.get("stage") or "").lower() != pa_stage.lower():
                    continue
            raw.append({"email": email, "name": pa.get("client_name", ""), "pa_id": pa.get("id")})

    elif target_audience == "cases":
        case_status = filters.get("case_status")
        case_query: Dict[str, Any] = {}
        if case_status and case_status != "all":
            case_query["status"] = case_status
        cases = await cases_col.find(
            case_query,
            {"_id": 0, "id": 1, "client_email": 1, "client_name": 1, "status": 1, "country": 1, "target_country": 1},
        ).to_list(3000)
        for c in cases:
            email = (c.get("client_email") or "").strip()
            if not email or "@" not in email:
                continue
            if not _matches_country(c, country_filter):
                continue
            raw.append({"email": email, "name": c.get("client_name", ""), "case_id": c.get("id")})

    else:
        query = {"status": "active"}
        if target_audience == "clients":
            query["role"] = "client"
        elif target_audience == "partners":
            query["role"] = "partner"
        if target_roles:
            query["role"] = {"$in": target_roles}
        users = await users_col.find(query, {"_id": 0, "email": 1, "name": 1, "id": 1, "role": 1}).to_list(3000)
        for u in users:
            if u.get("email") and "@" in u["email"]:
                raw.append({"email": u["email"].strip(), "name": u.get("name", ""), "user_id": u.get("id")})

    unsubscribed = await _get_unsubscribed_set()
    seen: set[str] = set()
    recipients: List[Dict[str, Any]] = []
    excluded_unsub = 0

    for r in raw:
        norm = r["email"].lower()
        if norm in seen:
            continue
        seen.add(norm)
        if norm in unsubscribed:
            excluded_unsub += 1
            continue
        recipients.append(r)

    return {"recipients": recipients, "unsubscribed_excluded": excluded_unsub}


@router.get("/my-permissions")
async def get_my_email_permissions(current_user: dict = Depends(_CAMP_VIEW)):
    """Return granular Email Marketing UI permissions for the current user."""
    return _compute_email_permissions(current_user)


@router.post("/")
async def create_campaign(data: dict, request: Request, current_user: dict = Depends(_CAMP_CREATE)):
    """Create a new email campaign"""
    now = datetime.now(timezone.utc)
    campaign = {
        "id": str(uuid.uuid4()),
        "name": data.get("name", ""),
        "subject": data.get("subject", ""),
        "preheader": data.get("preheader", ""),
        "body": data.get("body", ""),
        "sender_profile_id": data.get("sender_profile_id") or None,
        "from_name": data.get("from_name", "LEAMSS"),
        "from_address": data.get("from_address") or None,
        "reply_to": data.get("reply_to") or None,
        "target_audience": data.get("target_audience", "all"),
        "target_roles": data.get("target_roles", []),
        "target_tags": data.get("target_tags", []),
        "audience_filters": data.get("audience_filters", {}),
        "custom_emails": data.get("custom_emails", []),
        "template_key": data.get("template_key"),
        "status": "scheduled" if data.get("scheduled_at") else "draft",
        "sent_count": 0,
        "preview_count": 0,
        "failed_count": 0,
        "opened_count": 0,
        "clicked_count": 0,
        "unsubscribed_count": 0,
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name") or current_user.get("email") or "",
        "created_by_email": current_user.get("email") or "",
        "created_by_role": current_user.get("rbac_role") or current_user.get("role") or "",
        "created_at": now,
        "updated_at": now,
        "sent_at": None,
        "scheduled_at": data.get("scheduled_at"),
    }
    await campaigns_col.insert_one(campaign)
    await _record_audit(
        action="campaign.created",
        actor=current_user,
        campaign_id=campaign["id"],
        campaign_name=campaign["name"],
        from_address=campaign["from_address"] or "hello@leamss.com",
        target_audience=campaign["target_audience"],
        details=f"Subject: {campaign['subject']}",
        request=request,
    )
    return {"message": "Campaign created", "id": campaign["id"]}


@router.get("/")
async def get_campaigns(
    status: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    current_user: dict = Depends(_CAMP_VIEW),
):
    """Get campaigns (all for managers/HOD/admin, own for view.own roles)"""
    query: Dict[str, Any] = {}
    if not _compute_email_permissions(current_user)["can_view_all"]:
        query["created_by"] = current_user["id"]
    if status and status != "all":
        query["status"] = status
    if q:
        regex = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [{"name": regex}, {"subject": regex}]

    campaigns = await campaigns_col.find(query, {"_id": 0}).sort("created_at", -1).to_list(200)
    for c in campaigns:
        _serialize_dates(c, ["created_at", "updated_at", "sent_at", "scheduled_at"])
    return campaigns


@router.get("/stats/overview")
async def campaign_stats(current_user: dict = Depends(_CAMP_VIEW)):
    """Get overall email marketing campaign statistics"""
    total = await campaigns_col.count_documents({})
    sent = await campaigns_col.count_documents({"status": "sent"})
    scheduled = await campaigns_col.count_documents({"status": "scheduled"})
    total_recipients = await campaign_recipients_col.count_documents({})
    total_opened = await campaign_recipients_col.count_documents({"opened_at": {"$ne": None}})
    total_clicked = await campaign_recipients_col.count_documents({"clicked_at": {"$ne": None}})
    total_unsubscribed = await email_unsubscribes_col.count_documents({})

    open_rate = round((total_opened / total_recipients) * 100, 1) if total_recipients else 0.0
    click_rate = round((total_clicked / total_recipients) * 100, 1) if total_recipients else 0.0

    return {
        "total_campaigns": total,
        "sent_campaigns": sent,
        "draft_campaigns": max(0, total - sent - scheduled),
        "scheduled_campaigns": scheduled,
        "total_recipients": total_recipients,
        "total_opened": total_opened,
        "total_clicked": total_clicked,
        "total_unsubscribed": total_unsubscribed,
        "open_rate": open_rate,
        "click_rate": click_rate,
        "email_provider_configured": bool(os.environ.get(RESEND_KEY_ENV)),
    }


@router.get("/audience/preview")
async def preview_audience(
    target_audience: str = Query("all"),
    target_roles: Optional[str] = Query(None),
    lead_status: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    country: Optional[str] = Query(None),
    navratri_status: Optional[str] = Query(None),
    pa_stage: Optional[str] = Query(None),
    case_status: Optional[str] = Query(None),
    current_user: dict = Depends(_CAMP_VIEW),
):
    """Preview recipient count and sample for a target CRM audience segment."""
    roles_list = [r.strip() for r in target_roles.split(",") if r.strip()] if target_roles else []
    filters = {
        "lead_status": lead_status,
        "source": source,
        "category": category,
        "country": country,
        "navratri_status": navratri_status,
        "pa_stage": pa_stage,
        "case_status": case_status,
    }
    resolved = await _resolve_recipients(target_audience, roles_list, audience_filters=filters)
    recipients = resolved["recipients"]
    return {
        "count": len(recipients),
        "unsubscribed_excluded": resolved["unsubscribed_excluded"],
        "sample": [{"email": r["email"], "name": r.get("name", "")} for r in recipients[:8]],
    }


@router.get("/audience/segments")
async def get_audience_segments(current_user: dict = Depends(_CAMP_VIEW)):
    """Return segregated CRM audience counts for quick targeting."""
    all_users = await _resolve_recipients("all")
    clients = await _resolve_recipients("clients")
    partners = await _resolve_recipients("partners")
    leads = await _resolve_recipients("leads")
    nav_all = await _resolve_recipients("navratri")
    nav_paid_resume = await _resolve_recipients("navratri", audience_filters={"navratri_status": "paid_resume_received"})
    nav_paid_pending = await _resolve_recipients("navratri", audience_filters={"navratri_status": "paid_resume_pending"})
    nav_unpaid = await _resolve_recipients("navratri", audience_filters={"navratri_status": "unpaid"})
    pas = await _resolve_recipients("pre_assessments")
    cases = await _resolve_recipients("cases")

    # Category-wise breakdown (dynamic from ALL_CATEGORIES + any custom category on leads)
    unsubscribed = await _get_unsubscribed_set()
    all_leads_docs = await leads_col.find({}, {"_id": 0}).to_list(3000)
    lead_categories: Dict[str, int] = {}
    lead_category_list: List[Dict[str, Any]] = []
    known_lower = {c.lower() for c in ALL_CATEGORIES}

    for cat in ALL_CATEGORIES:
        seen_cat: set[str] = set()
        for ld in all_leads_docs:
            em = (ld.get("email") or "").strip().lower()
            if not em or "@" not in em or em in unsubscribed or em in seen_cat:
                continue
            if lead_matches_category(ld, cat):
                seen_cat.add(em)
        count = len(seen_cat)
        lead_categories[cat] = count
        meta = CATEGORY_METADATA.get(cat, {})
        lead_category_list.append({
            "key": cat,
            "label": meta.get("label") or cat,
            "description": meta.get("description") or f"{cat} enquiries",
            "badge_color": meta.get("badge_color") or "teal",
            "count": count,
        })

    # Discover any additional custom categories stored on leads
    custom_cat_emails: Dict[str, set[str]] = {}
    custom_cat_labels: Dict[str, str] = {}
    for ld in all_leads_docs:
        em = (ld.get("email") or "").strip().lower()
        if not em or "@" not in em or em in unsubscribed:
            continue
        raw_cat = str(ld.get("category") or ld.get("lead_category") or ld.get("enquiry_category") or "").strip()
        if not raw_cat or raw_cat.lower() in known_lower:
            continue
        norm_key = raw_cat.lower()
        custom_cat_labels.setdefault(norm_key, raw_cat)
        custom_cat_emails.setdefault(norm_key, set()).add(em)

    for norm_key, emails_set in sorted(custom_cat_emails.items()):
        label = custom_cat_labels[norm_key]
        lead_categories[label] = len(emails_set)
        lead_category_list.append({
            "key": label,
            "label": label,
            "description": "Custom CRM enquiry category",
            "badge_color": "slate",
            "count": len(emails_set),
        })

    return {
        "all": len(all_users["recipients"]),
        "clients": len(clients["recipients"]),
        "partners": len(partners["recipients"]),
        "leads": len(leads["recipients"]),
        "lead_categories": lead_categories,
        "lead_category_list": lead_category_list,
        "navratri": {
            "all": len(nav_all["recipients"]),
            "paid_resume_received": len(nav_paid_resume["recipients"]),
            "paid_resume_pending": len(nav_paid_pending["recipients"]),
            "unpaid": len(nav_unpaid["recipients"]),
        },
        "pre_assessments": len(pas["recipients"]),
        "cases": len(cases["recipients"]),
    }


@router.get("/unsubscribes")
async def list_unsubscribes(current_user: dict = Depends(_CAMP_VIEW)):
    """List all unsubscribed/suppressed email addresses."""
    docs = await email_unsubscribes_col.find({}, {"_id": 0}).sort("unsubscribed_at", -1).to_list(1000)
    for d in docs:
        _serialize_dates(d, ["unsubscribed_at"])
    return docs


@router.post("/unsubscribes")
async def add_unsubscribe(data: dict, request: Request, current_user: dict = Depends(_CAMP_SUPPRESSION_MANAGE)):
    """Manually add an email to the suppression list."""
    email = (data.get("email") or "").strip().lower()
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Valid email is required")
    existing = await email_unsubscribes_col.find_one({"email": email}, {"_id": 0})
    if existing:
        return {"message": "Email already unsubscribed", "email": email}
    doc = {
        "id": str(uuid.uuid4()),
        "email": email,
        "reason": data.get("reason") or "Admin suppression",
        "campaign_id": data.get("campaign_id"),
        "unsubscribed_at": datetime.now(timezone.utc),
    }
    await email_unsubscribes_col.insert_one(doc)
    await _record_audit(
        action="unsubscribe.added",
        actor=current_user,
        details=f"Suppressed {email} ({doc['reason']})",
        request=request,
    )
    return {"message": "Email added to suppression list", "email": email}


@router.delete("/unsubscribes/{email}")
async def remove_unsubscribe(email: str, request: Request, current_user: dict = Depends(_CAMP_SUPPRESSION_MANAGE)):
    """Remove an email from the suppression list."""
    res = await email_unsubscribes_col.delete_one({"email": email.strip().lower()})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Email not found in suppression list")
    await _record_audit(
        action="unsubscribe.removed",
        actor=current_user,
        details=f"Re-subscribed {email.strip().lower()}",
        request=request,
    )
    return {"message": "Email re-subscribed"}


# ── Sender Email ID Configuration (Sales & Marketing) ────────────────────────

@router.get("/sender-profiles")
async def list_sender_profiles(current_user: dict = Depends(_CAMP_VIEW)):
    """List configured sender email identities for Sales & Marketing."""
    docs = await sender_profiles_col.find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    for d in docs:
        _serialize_dates(d, ["created_at", "updated_at"])
    return docs


@router.post("/sender-profiles")
async def create_sender_profile(data: dict, request: Request, current_user: dict = Depends(_CAMP_SENDER_MANAGE)):
    """Create a configured sender email profile (e.g. sales@leamss.com, marketing@leamss.com, rep@leamss.com)."""
    from_name = (data.get("from_name") or "").strip()
    from_address = (data.get("from_address") or "").strip().lower()
    if not from_name or not from_address or "@" not in from_address:
        raise HTTPException(status_code=400, detail="Valid Sender Name and From Email Address are required")

    if data.get("is_default"):
        await sender_profiles_col.update_many({}, {"$set": {"is_default": False}})

    now = datetime.now(timezone.utc)
    doc = {
        "id": str(uuid.uuid4()),
        "label": (data.get("label") or f"{from_name} ({from_address})").strip(),
        "from_name": from_name,
        "from_address": from_address,
        "reply_to": (data.get("reply_to") or from_address).strip().lower(),
        "department": (data.get("department") or "sales").strip().lower(),
        "assigned_to_email": (data.get("assigned_to_email") or "").strip().lower() or None,
        "is_default": bool(data.get("is_default", False)),
        "active": bool(data.get("active", True)),
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name") or current_user.get("email") or "",
        "created_at": now,
        "updated_at": now,
    }
    await sender_profiles_col.insert_one(doc)
    await _record_audit(
        action="sender_profile.created",
        actor=current_user,
        from_address=from_address,
        details=f"Added sender {from_name} <{from_address}> ({doc['department']})",
        request=request,
    )
    _serialize_dates(doc, ["created_at", "updated_at"])
    return {"message": "Sender email profile added", "profile": doc}


@router.put("/sender-profiles/{profile_id}")
async def update_sender_profile(profile_id: str, data: dict, request: Request, current_user: dict = Depends(_CAMP_SENDER_MANAGE)):
    """Update a sender email profile."""
    existing = await sender_profiles_col.find_one({"id": profile_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Sender profile not found")
    if data.get("is_default"):
        await sender_profiles_col.update_many({}, {"$set": {"is_default": False}})
    updates = {k: v for k, v in data.items() if k not in ("id", "_id", "created_at", "created_by")}
    updates["updated_at"] = datetime.now(timezone.utc)
    await sender_profiles_col.update_one({"id": profile_id}, {"$set": updates})
    await _record_audit(
        action="sender_profile.updated",
        actor=current_user,
        from_address=updates.get("from_address") or existing.get("from_address"),
        details=f"Updated sender profile {existing.get('label')}",
        request=request,
    )
    return {"message": "Sender profile updated"}


@router.delete("/sender-profiles/{profile_id}")
async def delete_sender_profile(profile_id: str, request: Request, current_user: dict = Depends(_CAMP_SENDER_MANAGE)):
    """Delete a sender email profile."""
    existing = await sender_profiles_col.find_one({"id": profile_id}, {"_id": 0})
    res = await sender_profiles_col.delete_one({"id": profile_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Sender profile not found")
    await _record_audit(
        action="sender_profile.deleted",
        actor=current_user,
        from_address=existing.get("from_address") if existing else None,
        details=f"Deleted sender profile {existing.get('label') if existing else profile_id}",
        request=request,
    )
    return {"message": "Sender profile deleted"}


# ── HOD & Admin Activity Audit Log ───────────────────────────────────────────

@router.get("/audit-logs")
async def list_audit_logs(
    action: Optional[str] = Query(None),
    actor_email: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=1000),
    current_user: dict = Depends(_CAMP_AUDIT_VIEW),
):
    """Return full email marketing audit log & per-user activity summary for HOD/Admin."""
    query: Dict[str, Any] = {}
    if action and action != "all":
        query["action"] = action
    if actor_email and actor_email != "all":
        query["actor_email"] = actor_email.strip().lower()
    if q:
        regex = {"$regex": re.escape(q.strip()), "$options": "i"}
        query["$or"] = [
            {"actor_name": regex},
            {"actor_email": regex},
            {"campaign_name": regex},
            {"from_address": regex},
            {"details": regex},
        ]

    logs = await audit_logs_col.find(query, {"_id": 0}).sort("created_at", -1).to_list(limit)
    actor_summary: Dict[str, Dict[str, Any]] = {}
    for entry in logs:
        _serialize_dates(entry, ["created_at"])
        em = entry.get("actor_email") or entry.get("actor_name") or "unknown"
        bucket = actor_summary.setdefault(em, {
            "actor_email": entry.get("actor_email") or "",
            "actor_name": entry.get("actor_name") or em,
            "actor_role": entry.get("actor_role") or "",
            "actions_count": 0,
            "campaigns_sent": 0,
            "emails_dispatched": 0,
        })
        bucket["actions_count"] += 1
        if entry.get("action") == "campaign.sent":
            bucket["campaigns_sent"] += 1
            bucket["emails_dispatched"] += int(entry.get("recipient_count") or 0)

    return {
        "logs": logs,
        "by_actor": sorted(actor_summary.values(), key=lambda x: x["actions_count"], reverse=True),
    }


# ── Public tracking & unsubscribe endpoints (must be before /{campaign_id}) ──

@router.get("/track/open/{recipient_id}")
async def track_open(recipient_id: str):
    """Record email open via 1x1 tracking pixel."""
    rec = await campaign_recipients_col.find_one({"id": recipient_id}, {"_id": 0})
    if rec and not rec.get("opened_at"):
        now = datetime.now(timezone.utc)
        await campaign_recipients_col.update_one(
            {"id": recipient_id, "opened_at": None},
            {"$set": {"opened_at": now}},
        )
        await campaigns_col.update_one({"id": rec["campaign_id"]}, {"$inc": {"opened_count": 1}})
    return Response(content=_TRACKING_GIF, media_type="image/gif", headers={"Cache-Control": "no-store"})


@router.get("/track/click/{recipient_id}")
async def track_click(recipient_id: str, url: str = Query(...)):
    """Record link click and redirect to destination URL."""
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="Invalid redirect URL")
    rec = await campaign_recipients_col.find_one({"id": recipient_id}, {"_id": 0})
    if rec and not rec.get("clicked_at"):
        now = datetime.now(timezone.utc)
        updates: Dict[str, Any] = {"clicked_at": now}
        inc: Dict[str, int] = {"clicked_count": 1}
        if not rec.get("opened_at"):
            updates["opened_at"] = now
            inc["opened_count"] = 1
        await campaign_recipients_col.update_one({"id": recipient_id}, {"$set": updates})
        await campaigns_col.update_one({"id": rec["campaign_id"]}, {"$inc": inc})
    return RedirectResponse(url=url, status_code=302)


@router.get("/unsubscribe/{recipient_id}", response_class=HTMLResponse)
async def public_unsubscribe(recipient_id: str):
    """One-click email unsubscribe confirmation page."""
    rec = await campaign_recipients_col.find_one({"id": recipient_id}, {"_id": 0})
    if not rec:
        return HTMLResponse(
            "<html><body style='font-family:sans-serif;text-align:center;padding:60px;'>"
            "<h2>Link expired or invalid</h2><p>This unsubscribe link is no longer active.</p>"
            "</body></html>",
            status_code=404,
        )
    email = rec["email"].strip().lower()
    now = datetime.now(timezone.utc)
    if not rec.get("unsubscribed_at"):
        await campaign_recipients_col.update_one({"id": recipient_id}, {"$set": {"unsubscribed_at": now}})
        await campaigns_col.update_one({"id": rec["campaign_id"]}, {"$inc": {"unsubscribed_count": 1}})
    existing = await email_unsubscribes_col.find_one({"email": email}, {"_id": 0})
    if not existing:
        await email_unsubscribes_col.insert_one({
            "id": str(uuid.uuid4()),
            "email": email,
            "reason": "One-click unsubscribe",
            "campaign_id": rec.get("campaign_id"),
            "unsubscribed_at": now,
        })
    return HTMLResponse(
        "<html><body style='font-family:sans-serif;text-align:center;padding:60px;background:#f8fafc;'>"
        "<div style='max-width:460px;margin:0 auto;background:#fff;padding:32px;border-radius:12px;border:1px solid #e2e8f0;'>"
        "<h2 style='color:#1d5658;margin-top:0;'>You have been unsubscribed</h2>"
        f"<p style='color:#475569;'><strong>{html.escape(email)}</strong> has been removed from LEAMSS marketing emails.</p>"
        "</div></body></html>"
    )


@router.get("/{campaign_id}")
async def get_campaign(campaign_id: str, current_user: dict = Depends(_CAMP_VIEW)):
    """Get campaign details including recipient delivery logs"""
    campaign = await campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    _serialize_dates(campaign, ["created_at", "updated_at", "sent_at", "scheduled_at"])
    recipients = await campaign_recipients_col.find({"campaign_id": campaign_id}, {"_id": 0}).to_list(1000)
    for r in recipients:
        _serialize_dates(r, ["sent_at", "opened_at", "clicked_at", "unsubscribed_at"])
    campaign["recipients"] = recipients
    return campaign


@router.put("/{campaign_id}")
async def update_campaign(campaign_id: str, data: dict, request: Request, current_user: dict = Depends(_CAMP_CREATE)):
    """Update campaign"""
    existing = await campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Campaign not found")
    data.pop("id", None)
    data.pop("_id", None)
    data["updated_at"] = datetime.now(timezone.utc)
    if data.get("scheduled_at") and existing.get("status") == "draft":
        data["status"] = "scheduled"
    await campaigns_col.update_one({"id": campaign_id}, {"$set": data})
    await _record_audit(
        action="campaign.updated",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=data.get("name") or existing.get("name"),
        from_address=data.get("from_address") or existing.get("from_address") or "hello@leamss.com",
        target_audience=data.get("target_audience") or existing.get("target_audience"),
        details=f"Updated campaign ({data.get('subject') or existing.get('subject')})",
        request=request,
    )
    return {"message": "Campaign updated"}


@router.post("/{campaign_id}/duplicate")
async def duplicate_campaign(campaign_id: str, request: Request, current_user: dict = Depends(_CAMP_CREATE)):
    """Clone an existing campaign into a new draft"""
    source = await campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not source:
        raise HTTPException(status_code=404, detail="Campaign not found")
    now = datetime.now(timezone.utc)
    clone = {
        **source,
        "id": str(uuid.uuid4()),
        "name": f"{source.get('name', 'Campaign')} (Copy)",
        "status": "draft",
        "sent_count": 0,
        "preview_count": 0,
        "failed_count": 0,
        "opened_count": 0,
        "clicked_count": 0,
        "unsubscribed_count": 0,
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name") or current_user.get("email") or "",
        "created_by_email": current_user.get("email") or "",
        "created_by_role": current_user.get("rbac_role") or current_user.get("role") or "",
        "created_at": now,
        "updated_at": now,
        "sent_at": None,
        "scheduled_at": None,
    }
    await campaigns_col.insert_one(clone)
    await _record_audit(
        action="campaign.duplicated",
        actor=current_user,
        campaign_id=clone["id"],
        campaign_name=clone["name"],
        from_address=clone.get("from_address") or "hello@leamss.com",
        target_audience=clone.get("target_audience"),
        details=f"Cloned from {source.get('name')} ({campaign_id})",
        request=request,
    )
    return {"message": "Campaign duplicated", "id": clone["id"]}


@router.post("/{campaign_id}/send-test")
async def send_test_campaign(campaign_id: str, data: dict, request: Request, current_user: dict = Depends(_CAMP_CREATE)):
    """Send a test email for this campaign to a specified email address"""
    campaign = await campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")
    test_email = (data.get("email") or current_user.get("email") or "").strip()
    if not test_email or "@" not in test_email:
        raise HTTPException(status_code=400, detail="Valid test email address is required")

    sample_recipient = {"email": test_email, "name": data.get("name") or current_user.get("name") or "Test User"}
    subject = f"[TEST] {_render_placeholders(campaign.get('subject', ''), sample_recipient)}"
    body_rendered = _render_placeholders(campaign.get("body", ""), sample_recipient)
    html_body = _wrap_branded_html(
        subject=subject,
        body=body_rendered,
        preheader=campaign.get("preheader", ""),
    )
    result = await send_email(
        to=test_email,
        subject=subject,
        html_body=html_body,
        from_name=campaign.get("from_name") or "LEAMSS",
        from_address=campaign.get("from_address") or None,
        reply_to=campaign.get("reply_to") or None,
    )
    await _record_audit(
        action="campaign.test_sent",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=campaign.get("name"),
        from_address=campaign.get("from_address") or "hello@leamss.com",
        recipient_count=1,
        details=f"Test email to {test_email} ({result.get('status')})",
        request=request,
    )
    return {"message": f"Test email processed ({result.get('status')})", "result": result}


@router.post("/{campaign_id}/send")
async def send_campaign(campaign_id: str, request: Request, current_user: dict = Depends(_CAMP_SEND)):
    """Send campaign to target audience via centralized email_service (Resend or preview_only fallback)"""
    campaign = await campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    resolved = await _resolve_recipients(
        target_audience=campaign.get("target_audience", "all"),
        target_roles=campaign.get("target_roles") or [],
        custom_emails=campaign.get("custom_emails") or [],
        audience_filters=campaign.get("audience_filters") or {},
    )
    recipients = resolved["recipients"]
    base_url = str(request.base_url).rstrip("/")

    sent_count = 0
    preview_count = 0
    failed_count = 0
    now = datetime.now(timezone.utc)

    for recipient in recipients:
        recipient_id = str(uuid.uuid4())
        unsubscribe_url = f"{base_url}/api/campaigns/unsubscribe/{recipient_id}"
        tracking_pixel_url = f"{base_url}/api/campaigns/track/open/{recipient_id}"

        subject = _render_placeholders(campaign.get("subject", ""), recipient, unsubscribe_url)
        body_rendered = _render_placeholders(campaign.get("body", ""), recipient, unsubscribe_url)
        html_body = _wrap_branded_html(
            subject=subject,
            body=body_rendered,
            unsubscribe_url=unsubscribe_url,
            tracking_pixel_url=tracking_pixel_url,
            preheader=campaign.get("preheader", ""),
        )

        res = await send_email(
            to=recipient["email"],
            subject=subject,
            html_body=html_body,
            from_name=campaign.get("from_name") or "LEAMSS",
            from_address=campaign.get("from_address") or None,
            reply_to=campaign.get("reply_to") or None,
        )
        delivery_status = res.get("status", "preview_only")
        if delivery_status == "sent":
            sent_count += 1
        elif delivery_status == "error":
            failed_count += 1
        else:
            preview_count += 1

        await campaign_recipients_col.insert_one({
            "id": recipient_id,
            "campaign_id": campaign_id,
            "user_id": recipient.get("user_id"),
            "lead_id": recipient.get("lead_id"),
            "email": recipient["email"],
            "name": recipient.get("name", ""),
            "status": delivery_status,
            "delivery": res.get("delivery", "logged"),
            "message_id": res.get("message_id"),
            "error": res.get("error"),
            "sent_at": now,
            "opened_at": None,
            "clicked_at": None,
            "unsubscribed_at": None,
        })

    total_processed = sent_count + preview_count
    await campaigns_col.update_one(
        {"id": campaign_id},
        {
            "$set": {
                "status": "sent",
                "sent_count": total_processed,
                "preview_count": preview_count,
                "failed_count": failed_count,
                "last_sent_by": current_user["id"],
                "last_sent_by_name": current_user.get("name") or current_user.get("email") or "",
                "last_sent_by_email": current_user.get("email") or "",
                "sent_at": now,
                "updated_at": now,
            }
        },
    )
    await _record_audit(
        action="campaign.sent",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=campaign.get("name"),
        from_address=campaign.get("from_address") or "hello@leamss.com",
        target_audience=campaign.get("target_audience"),
        recipient_count=total_processed,
        details=f"Sent={sent_count}, Preview={preview_count}, Failed={failed_count}, ExcludedUnsub={resolved['unsubscribed_excluded']}",
        request=request,
    )

    return {
        "message": f"Campaign processed for {total_processed} recipients"
        + (f" ({preview_count} preview-logged)" if preview_count else ""),
        "sent_count": total_processed,
        "live_sent": sent_count,
        "preview_count": preview_count,
        "failed_count": failed_count,
        "unsubscribed_excluded": resolved["unsubscribed_excluded"],
    }


@router.delete("/{campaign_id}")
async def delete_campaign(campaign_id: str, request: Request, current_user: dict = Depends(_CAMP_DELETE)):
    """Delete a campaign and its recipient logs"""
    existing = await campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    res = await campaigns_col.delete_one({"id": campaign_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Campaign not found")
    await campaign_recipients_col.delete_many({"campaign_id": campaign_id})
    await _record_audit(
        action="campaign.deleted",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=existing.get("name") if existing else None,
        from_address=existing.get("from_address") if existing else None,
        details="Deleted campaign and recipient logs",
        request=request,
    )
    return {"message": "Campaign deleted"}
