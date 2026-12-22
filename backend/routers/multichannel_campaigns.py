"""Multi-Channel Campaign Hub: WhatsApp Broadcast + Facebook/Instagram/WhatsApp Ads & InstaBoost + Ad-wise Tracking"""
from __future__ import annotations

import base64
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import RedirectResponse, Response

from core.database import db
from core.navratri_automation import get_navratri_category
from core.whatsapp_service import (
    get_whatsapp_config,
    normalize_phone_number,
    send_whatsapp_document_by_url,
    send_whatsapp_image_by_url,
    send_whatsapp_template,
    send_whatsapp_text,
)
from routers.campaigns import (
    _CAMP_AUDIT_VIEW,
    _CAMP_CREATE,
    _CAMP_DELETE,
    _CAMP_SEND,
    _CAMP_SENDER_MANAGE,
    _CAMP_VIEW,
    _compute_email_permissions,
    _is_strict_navratri_lead,
    _matches_country,
    _record_audit,
)
from routers.crm_website_leads import ALL_CATEGORIES, CATEGORY_METADATA, lead_matches_category

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/campaigns/multichannel", tags=["multichannel-campaigns"])

wa_campaigns_col = db["whatsapp_campaigns"]
wa_campaign_logs_col = db["whatsapp_campaign_logs"]
wa_templates_col = db["whatsapp_templates"]
social_campaigns_col = db["social_ad_campaigns"]
social_ads_col = db["social_ad_units"]
social_click_logs_col = db["social_click_logs"]
channel_configs_col = db["marketing_channel_configs"]
audit_logs_col = db["email_marketing_audit_logs"]
leads_col = db["leads"]
pre_assessments_col = db["pre_assessments"]
cases_col = db["cases"]
users_col = db["users"]

SUPPORTED_SOCIAL_CHANNELS = {
    "facebook_campaign": {"label": "Facebook Campaign", "group": "facebook", "utm_source": "facebook", "utm_medium": "paid_social"},
    "facebook_marketing": {"label": "Facebook Marketing", "group": "facebook", "utm_source": "facebook", "utm_medium": "organic_social"},
    "whatsapp_ads": {"label": "WhatsApp Ads", "group": "whatsapp_ads", "utm_source": "whatsapp_ads", "utm_medium": "click_to_whatsapp"},
    "instaboost": {"label": "InstaBoost", "group": "instagram", "utm_source": "instagram", "utm_medium": "instaboost"},
}


def _extract_phone(doc: Dict[str, Any]) -> Optional[str]:
    for key in ("whatsapp", "whatsapp_number", "phone", "mobile", "client_phone", "contact_number"):
        raw = doc.get(key)
        if raw:
            norm = normalize_phone_number(str(raw))
            if norm and len(norm) >= 10:
                return norm
    return None


async def _resolve_phone_recipients(
    target_audience: str,
    custom_phones: Optional[List[str]] = None,
    audience_filters: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    filters = audience_filters or {}
    country_filter = filters.get("country")
    raw: List[Dict[str, Any]] = []

    if target_audience == "custom":
        for p in custom_phones or []:
            norm = normalize_phone_number(str(p))
            if norm and len(norm) >= 10:
                raw.append({"phone": norm, "name": norm})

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
            phone = _extract_phone(lead)
            if not phone or not _matches_country(lead, country_filter):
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
            raw.append({"phone": phone, "name": lead.get("name", ""), "lead_id": lead.get("id")})

    elif target_audience == "navratri":
        nav_status = filters.get("navratri_status")
        leads = await leads_col.find({}, {"_id": 0}).to_list(3000)
        for lead in leads:
            phone = _extract_phone(lead)
            if not phone or not _is_strict_navratri_lead(lead) or not _matches_country(lead, country_filter):
                continue
            cat = get_navratri_category(lead)
            if nav_status and nav_status != "all" and cat != nav_status:
                continue
            raw.append({"phone": phone, "name": lead.get("name", ""), "lead_id": lead.get("id"), "segment": cat})

    elif target_audience == "pre_assessments":
        pa_stage = filters.get("pa_stage")
        pas = await pre_assessments_col.find({}, {"_id": 0}).to_list(3000)
        for pa in pas:
            phone = _extract_phone(pa)
            if not phone or not _matches_country(pa, country_filter):
                continue
            if pa_stage and pa_stage != "all":
                if pa_stage in ("paid", "unpaid"):
                    if (pa.get("fee_payment_status") or "").lower() != pa_stage:
                        continue
                elif (pa.get("stage") or "").lower() != pa_stage.lower():
                    continue
            raw.append({"phone": phone, "name": pa.get("client_name", ""), "pa_id": pa.get("id")})

    elif target_audience == "cases":
        cases = await cases_col.find({}, {"_id": 0}).to_list(3000)
        for c in cases:
            phone = _extract_phone(c)
            if phone and _matches_country(c, country_filter):
                raw.append({"phone": phone, "name": c.get("client_name", ""), "case_id": c.get("id")})

    elif target_audience in ("clients", "partners"):
        role_filter = "client" if target_audience == "clients" else "partner"
        users = await users_col.find({"is_active": {"$ne": False}, "role": role_filter}, {"_id": 0}).to_list(3000)
        for u in users:
            phone = _extract_phone(u)
            if phone:
                raw.append({"phone": phone, "name": u.get("name", ""), "user_id": u.get("id")})

    else:
        users = await users_col.find({"is_active": {"$ne": False}}, {"_id": 0}).to_list(3000)
        for u in users:
            phone = _extract_phone(u)
            if phone:
                raw.append({"phone": phone, "name": u.get("name", ""), "user_id": u.get("id")})

    seen: set[str] = set()
    deduped: List[Dict[str, Any]] = []
    for item in raw:
        ph = item["phone"]
        if ph in seen:
            continue
        seen.add(ph)
        deduped.append(item)
    return deduped


def _slugify(value: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (value or "").strip().lower()).strip("_")
    return s or f"camp_{uuid.uuid4().hex[:6]}"


def _build_utm_url(base_url: str, channel: str, utm_slug: str, ad_slug: Optional[str] = None) -> str:
    meta = SUPPORTED_SOCIAL_CHANNELS.get(channel, {"utm_source": channel, "utm_medium": "paid"})
    clean_base = (base_url or "https://app.leamss.com").strip()
    sep = "&" if "?" in clean_base else "?"
    params = {
        "utm_source": meta["utm_source"],
        "utm_medium": meta["utm_medium"],
        "utm_campaign": utm_slug,
    }
    if ad_slug:
        params["utm_content"] = ad_slug
    return f"{clean_base}{sep}{urlencode(params)}"


def _build_click_track_url(request: Request, ad_id: str) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base}/api/campaigns/multichannel/track/click/{ad_id}"


async def _push_to_meta_api(camp: Dict[str, Any]) -> Dict[str, Any]:
    meta_cfg = await channel_configs_col.find_one({"id": "meta_ads"}, {"_id": 0}) or {}
    ad_account_id = meta_cfg.get("meta_ad_account_id") or ""
    token = meta_cfg.get("meta_access_token") or ""
    if not ad_account_id or not token:
        return {"ok": False, "configured": False, "error": "Meta Marketing API not configured"}

    objective_map = {
        "LEADS": "OUTCOME_LEADS",
        "CLICK_TO_WHATSAPP": "OUTCOME_ENGAGEMENT",
        "BRAND_AWARENESS": "OUTCOME_AWARENESS",
        "CONVERSIONS": "OUTCOME_SALES",
        "TRAFFIC": "OUTCOME_TRAFFIC",
    }
    meta_obj = objective_map.get((camp.get("objective") or "LEADS").upper(), "OUTCOME_LEADS")
    meta_status = "ACTIVE" if camp.get("status") == "active" else "PAUSED"
    url = f"https://graph.facebook.com/v20.0/{ad_account_id}/campaigns"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            url,
            data={
                "name": camp["name"],
                "objective": meta_obj,
                "status": meta_status,
                "special_ad_categories": "[]",
                "access_token": token,
            },
        )
    data = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "error" in data:
        err_msg = (data.get("error") or {}).get("message") or resp.text
        return {"ok": False, "configured": True, "error": err_msg}
    return {"ok": True, "configured": True, "meta_campaign_id": data.get("id")}


# ──────────────────────────────────────────────────────────────
# Channel-Filtered Audit Log
# ──────────────────────────────────────────────────────────────

@router.get("/audit-logs")
async def get_channel_audit_logs(
    channel: Optional[str] = Query("all"),
    limit: int = Query(150, ge=1, le=500),
    current_user: dict = Depends(_CAMP_AUDIT_VIEW),
):
    ch = (channel or "all").strip().lower()
    query: Dict[str, Any] = {}
    if ch == "email":
        query["action"] = {"$regex": "^campaign\\.|^sender_profile\\.|^unsubscribes\\."}
    elif ch == "whatsapp":
        query["action"] = {"$regex": "^whatsapp_campaign\\."}
    elif ch == "facebook":
        query["$and"] = [
            {"action": {"$regex": "^social_"}},
            {"details": {"$regex": "facebook", "$options": "i"}},
        ]
    elif ch == "instagram":
        query["$and"] = [
            {"action": {"$regex": "^social_"}},
            {"details": {"$regex": "instaboost|instagram", "$options": "i"}},
        ]
    elif ch == "whatsapp_ads":
        query["$and"] = [
            {"action": {"$regex": "^social_"}},
            {"details": {"$regex": "whatsapp_ads", "$options": "i"}},
        ]

    logs = await audit_logs_col.find(query, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return {"logs": logs}


# ──────────────────────────────────────────────────────────────
# Public Ad Click Tracking Redirect (No Auth)
# ──────────────────────────────────────────────────────────────

@router.get("/track/click/{ad_id}")
async def track_ad_click_redirect(ad_id: str, request: Request):
    ad = await social_ads_col.find_one({"id": ad_id}, {"_id": 0})
    if not ad:
        return RedirectResponse(url="https://app.leamss.com", status_code=302)

    now = datetime.now(timezone.utc)
    await social_ads_col.update_one({"id": ad_id}, {"$inc": {"clicks": 1}, "$set": {"updated_at": now}})
    if ad.get("campaign_id"):
        await social_campaigns_col.update_one(
            {"id": ad["campaign_id"]},
            {"$inc": {"clicks": 1}, "$set": {"updated_at": now}},
        )
    try:
        await social_click_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "ad_id": ad_id,
            "campaign_id": ad.get("campaign_id"),
            "channel": ad.get("channel"),
            "utm_campaign": ad.get("utm_campaign"),
            "utm_content": ad.get("utm_content"),
            "ip_address": request.headers.get("x-forwarded-for") or (request.client.host if request.client else None),
            "user_agent": request.headers.get("user-agent", ""),
            "clicked_at": now,
        })
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[track_ad_click] log insert failed: {exc!r}")

    target = ad.get("utm_url") or ad.get("destination_url") or "https://app.leamss.com"
    return RedirectResponse(url=target, status_code=302)


# ──────────────────────────────────────────────────────────────
# Channel Config (WhatsApp Status + Meta Ads Credentials)
# ──────────────────────────────────────────────────────────────

@router.get("/config")
async def get_multichannel_config(current_user: dict = Depends(_CAMP_VIEW)):
    wa_cfg = await get_whatsapp_config()
    meta_cfg = await channel_configs_col.find_one({"id": "meta_ads"}, {"_id": 0}) or {}
    raw_token = meta_cfg.get("meta_access_token") or ""
    masked_token = f"{raw_token[:6]}...{raw_token[-4:]}" if len(raw_token) > 12 else ("Configured" if raw_token else "")
    return {
        "whatsapp": {
            "configured": bool(wa_cfg.get("configured")),
            "provider": wa_cfg.get("provider") or "meta_cloud",
            "phone_number_id": wa_cfg.get("phone_number_id") or "",
        },
        "meta_ads": {
            "configured": bool(meta_cfg.get("meta_ad_account_id") and raw_token),
            "meta_ad_account_id": meta_cfg.get("meta_ad_account_id") or "",
            "meta_page_id": meta_cfg.get("meta_page_id") or "",
            "meta_instagram_id": meta_cfg.get("meta_instagram_id") or "",
            "token_masked": masked_token,
            "updated_at": meta_cfg.get("updated_at"),
        },
    }


@router.put("/config")
async def save_multichannel_config(
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_SENDER_MANAGE),
):
    existing = await channel_configs_col.find_one({"id": "meta_ads"}, {"_id": 0}) or {}
    now = datetime.now(timezone.utc)
    ad_account_id = str(payload.get("meta_ad_account_id") or existing.get("meta_ad_account_id") or "").strip()
    if ad_account_id and not ad_account_id.startswith("act_"):
        ad_account_id = f"act_{ad_account_id}"
    token_in = str(payload.get("meta_access_token") or "").strip()
    access_token = token_in if token_in else (existing.get("meta_access_token") or "")

    doc = {
        "id": "meta_ads",
        "meta_ad_account_id": ad_account_id,
        "meta_page_id": str(payload.get("meta_page_id") or existing.get("meta_page_id") or "").strip(),
        "meta_instagram_id": str(payload.get("meta_instagram_id") or existing.get("meta_instagram_id") or "").strip(),
        "meta_access_token": access_token,
        "updated_by": current_user["id"],
        "updated_at": now,
    }
    await channel_configs_col.update_one({"id": "meta_ads"}, {"$set": doc}, upsert=True)
    await _record_audit(
        action="multichannel.meta_config_saved",
        actor=current_user,
        details=f"AdAccount={ad_account_id or 'unset'}, Page={doc['meta_page_id'] or 'unset'}",
        request=request,
    )
    return {"message": "Meta Ads configuration saved", "configured": bool(ad_account_id and access_token)}


# ──────────────────────────────────────────────────────────────
# WhatsApp Broadcast Campaigns
# ──────────────────────────────────────────────────────────────

@router.get("/whatsapp/templates")
async def list_whatsapp_campaign_templates(current_user: dict = Depends(_CAMP_VIEW)):
    templates = await wa_templates_col.find({}, {"_id": 0}).sort("name", 1).to_list(200)
    wa_cfg = await get_whatsapp_config()
    return {"templates": templates, "whatsapp_configured": bool(wa_cfg.get("configured"))}


@router.post("/whatsapp/sync-meta-templates")
async def sync_whatsapp_templates_from_meta(
    request: Request,
    current_user: dict = Depends(_CAMP_CREATE),
):
    wa_cfg = await get_whatsapp_config()
    waba_id = wa_cfg.get("waba_id") or ""
    token = wa_cfg.get("access_token") or ""
    if not waba_id or not token:
        raise HTTPException(
            status_code=400,
            detail="WhatsApp WABA ID and Access Token are required in Settings to sync templates from Meta.",
        )

    url = f"https://graph.facebook.com/v20.0/{waba_id}/message_templates"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url, params={"limit": 100, "access_token": token})
    data = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "error" in data:
        err_msg = (data.get("error") or {}).get("message") or resp.text
        raise HTTPException(status_code=400, detail=f"Meta API error: {err_msg}")

    synced = 0
    now = datetime.now(timezone.utc)
    for item in data.get("data") or []:
        t_name = item.get("name")
        if not t_name:
            continue
        body_text = ""
        for comp in item.get("components") or []:
            if comp.get("type") == "BODY" and comp.get("text"):
                body_text = comp["text"]
                break
        await wa_templates_col.update_one(
            {"name": t_name},
            {
                "$set": {
                    "id": item.get("id") or t_name,
                    "name": t_name,
                    "category": (item.get("category") or "marketing").lower(),
                    "language": item.get("language") or "en",
                    "meta_status": item.get("status") or "UNKNOWN",
                    "body": body_text,
                    "synced_from_meta": True,
                    "updated_at": now,
                }
            },
            upsert=True,
        )
        synced += 1

    await _record_audit(
        action="whatsapp_campaign.templates_synced",
        actor=current_user,
        details=f"Channel=whatsapp, Synced={synced}",
        request=request,
    )
    templates = await wa_templates_col.find({}, {"_id": 0}).sort("name", 1).to_list(200)
    return {"message": f"Synced {synced} templates from Meta", "synced_count": synced, "templates": templates}


@router.post("/whatsapp/verify-template")
async def verify_whatsapp_template(
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_VIEW),
):
    template_name = str(payload.get("template_name") or "").strip()
    if not template_name:
        raise HTTPException(status_code=400, detail="Enter or select a template name to verify")

    wa_cfg = await get_whatsapp_config()
    waba_id = wa_cfg.get("waba_id") or ""
    token = wa_cfg.get("access_token") or ""

    if waba_id and token:
        url = f"https://graph.facebook.com/v20.0/{waba_id}/message_templates"
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(url, params={"name": template_name, "access_token": token})
        data = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in data:
            err_msg = (data.get("error") or {}).get("message") or resp.text
            raise HTTPException(status_code=400, detail=f"Meta API error: {err_msg}")

        matches = [m for m in (data.get("data") or []) if m.get("name") == template_name]
        if not matches:
            return {
                "found": False,
                "status": "NOT_FOUND",
                "template_name": template_name,
                "message": f"Template '{template_name}' was not found in Meta WABA ({waba_id}).",
            }
        match = matches[0]
        meta_status = match.get("status") or "UNKNOWN"
        await _record_audit(
            action="whatsapp_campaign.template_verified",
            actor=current_user,
            campaign_name=template_name,
            details=f"Channel=whatsapp, MetaStatus={meta_status}, Lang={match.get('language')}",
            request=request,
        )
        return {
            "found": True,
            "status": meta_status,
            "template_name": template_name,
            "language": match.get("language") or "en",
            "category": match.get("category") or "",
            "message": f"Meta status: {meta_status} ({match.get('language') or 'en'})",
        }

    local_t = await wa_templates_col.find_one({"name": template_name}, {"_id": 0})
    if local_t:
        return {
            "found": True,
            "status": local_t.get("meta_status") or "LOCAL_ONLY",
            "template_name": template_name,
            "language": local_t.get("language") or "en",
            "category": local_t.get("category") or "",
            "message": "Found in local LEAMSS templates (connect Meta WABA ID & Token in Settings to verify live Meta approval).",
        }
    return {
        "found": False,
        "status": "NOT_CONFIGURED",
        "template_name": template_name,
        "message": "WhatsApp WABA ID / Token not configured in Settings and template not found locally.",
    }


@router.post("/whatsapp/send-test")
async def send_whatsapp_test_message(
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_CREATE),
):
    raw_phone = str(payload.get("test_phone") or "").strip()
    phone = normalize_phone_number(raw_phone)
    if not phone or len(phone) < 10:
        raise HTTPException(status_code=400, detail="Enter a valid test phone number with country code (e.g. +919876543210)")

    msg_type = str(payload.get("message_type") or "text")
    template_name = str(payload.get("template_name") or "").strip()
    lang = str(payload.get("language_code") or "en").strip()
    body = str(payload.get("body") or "Test message from LEAMSS WhatsApp Campaigns.").replace("{{name}}", current_user.get("name") or "Test User")

    if msg_type == "template":
        if not template_name:
            raise HTTPException(status_code=400, detail="Select or enter a Meta template name to test")
        res = await send_whatsapp_template(to_phone=phone, template_name=template_name, language_code=lang)
    else:
        res = await send_whatsapp_text(to_phone=phone, text=body)

    await _record_audit(
        action="whatsapp_campaign.test_sent",
        actor=current_user,
        campaign_name=template_name or "Free-form Test",
        details=f"Channel=whatsapp, To={phone}, Success={bool(res.get('success'))}, Err={res.get('error') or ''}",
        request=request,
    )
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error") or "Test WhatsApp send failed")
    return {"message": f"Test WhatsApp sent to {phone}", "message_id": res.get("message_id")}


@router.put("/whatsapp/config")
async def save_whatsapp_inline_config(
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_SENDER_MANAGE),
):
    """Save Meta WhatsApp Cloud API credentials directly into email_settings (global)."""
    existing = await db["email_settings"].find_one({"id": "global"}, {"_id": 0}) or {}
    phone_number_id = str(payload.get("whatsapp_phone_number_id") or existing.get("whatsapp_phone_number_id") or "").strip()
    waba_id = str(payload.get("whatsapp_waba_id") or existing.get("whatsapp_waba_id") or "").strip()
    token_in = str(payload.get("whatsapp_access_token") or "").strip()
    access_token = token_in if token_in else (existing.get("whatsapp_access_token") or "")

    await db["email_settings"].update_one(
        {"id": "global"},
        {
            "$set": {
                "id": "global",
                "whatsapp_provider": "meta_cloud",
                "whatsapp_phone_number_id": phone_number_id,
                "whatsapp_waba_id": waba_id,
                "whatsapp_access_token": access_token,
                "updated_at": datetime.now(timezone.utc),
            }
        },
        upsert=True,
    )
    await _record_audit(
        action="whatsapp_campaign.config_saved",
        actor=current_user,
        details=f"Channel=whatsapp, PhoneNumberID={phone_number_id or 'unset'}, WABA={waba_id or 'unset'}",
        request=request,
    )
    return {
        "message": "WhatsApp Cloud API credentials saved",
        "configured": bool(phone_number_id and access_token),
    }


@router.post("/whatsapp/templates/create-and-submit")
async def create_and_submit_whatsapp_template(
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_CREATE),
):
    raw_name = str(payload.get("name") or "").strip()
    t_name = _slugify(raw_name)
    if not raw_name:
        raise HTTPException(status_code=400, detail="Template name is required")
    body_text = str(payload.get("body") or "").strip()
    if not body_text:
        raise HTTPException(status_code=400, detail="Template body text is required")

    category = str(payload.get("category") or "MARKETING").strip().upper()
    if category not in ("MARKETING", "UTILITY", "AUTHENTICATION"):
        category = "MARKETING"
    language = str(payload.get("language") or "en").strip() or "en"
    submit_to_meta = bool(payload.get("submit_to_meta", True))
    header_type = str(payload.get("header_type") or "NONE").strip().upper()
    header_text = str(payload.get("header_text") or "").strip()
    footer_text = str(payload.get("footer") or "").strip()
    buttons_in = payload.get("buttons") or []

    components: List[Dict[str, Any]] = []
    if header_type == "TEXT" and header_text:
        components.append({"type": "HEADER", "format": "TEXT", "text": header_text})
    elif header_type in ("IMAGE", "DOCUMENT"):
        components.append({"type": "HEADER", "format": header_type})

    body_comp: Dict[str, Any] = {"type": "BODY", "text": body_text}
    if "{{1}}" in body_text:
        body_comp["example"] = {"body_text": [["Rahul"]]}
    components.append(body_comp)

    if footer_text:
        components.append({"type": "FOOTER", "text": footer_text[:60]})

    clean_buttons: List[Dict[str, Any]] = []
    for btn in buttons_in[:3]:
        b_type = str(btn.get("type") or "QUICK_REPLY").strip().upper()
        b_text = str(btn.get("text") or "").strip()[:25]
        if not b_text:
            continue
        if b_type == "URL" and btn.get("url"):
            clean_buttons.append({"type": "URL", "text": b_text, "url": str(btn["url"]).strip()})
        elif b_type == "PHONE_NUMBER" and btn.get("phone_number"):
            clean_buttons.append({"type": "PHONE_NUMBER", "text": b_text, "phone_number": str(btn["phone_number"]).strip()})
        else:
            clean_buttons.append({"type": "QUICK_REPLY", "text": b_text})
    if clean_buttons:
        components.append({"type": "BUTTONS", "buttons": clean_buttons})

    wa_cfg = await get_whatsapp_config()
    waba_id = wa_cfg.get("waba_id") or ""
    token = wa_cfg.get("access_token") or ""

    meta_status = "LOCAL_ONLY"
    meta_id = None
    msg = "Template saved locally in LEAMSS (configure Meta WABA ID & Token to submit directly to Meta for approval)."

    if submit_to_meta and waba_id and token:
        url = f"https://graph.facebook.com/v20.0/{waba_id}/message_templates"
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                url,
                json={
                    "name": t_name,
                    "category": category,
                    "language": language,
                    "components": components,
                },
                params={"access_token": token},
            )
        data = resp.json() if resp.content else {}
        if resp.status_code >= 400 or "error" in data:
            err_msg = (data.get("error") or {}).get("message") or resp.text
            raise HTTPException(status_code=400, detail=f"Meta template submission failed: {err_msg}")
        meta_id = data.get("id")
        meta_status = data.get("status") or "PENDING"
        msg = f"Template '{t_name}' submitted to Meta! Status: {meta_status}"

    now = datetime.now(timezone.utc)
    doc = {
        "id": meta_id or str(uuid.uuid4()),
        "name": t_name,
        "category": category.lower(),
        "language": language,
        "meta_status": meta_status,
        "header_type": header_type,
        "header_text": header_text,
        "header_media_url": str(payload.get("header_media_url") or "").strip(),
        "body": body_text,
        "footer": footer_text,
        "buttons": clean_buttons,
        "button_flows": [
            {
                "text": str(b.get("text") or "").strip(),
                "type": str(b.get("type") or "QUICK_REPLY").strip().upper(),
                "auto_reply": str(b.get("auto_reply") or "").strip(),
            }
            for b in buttons_in[:3]
            if str(b.get("text") or "").strip()
        ],
        "created_by": current_user["id"],
        "updated_at": now,
    }
    await wa_templates_col.update_one({"name": t_name}, {"$set": doc}, upsert=True)
    for bf in doc["button_flows"]:
        if bf.get("auto_reply"):
            btn_key = re.sub(r"[^\w\s]", "", bf["text"].lower()).strip()
            if btn_key:
                await db["whatsapp_button_flows"].update_one(
                    {"button_key": btn_key},
                    {
                        "$set": {
                            "button_key": btn_key,
                            "button_text": bf["text"],
                            "template_name": t_name,
                            "auto_reply": bf["auto_reply"],
                            "updated_at": now,
                        }
                    },
                    upsert=True,
                )
    await _record_audit(
        action="whatsapp_campaign.template_created",
        actor=current_user,
        campaign_name=t_name,
        details=f"Channel=whatsapp, Category={category}, Status={meta_status}, Buttons={len(clean_buttons)}",
        request=request,
    )
    templates = await wa_templates_col.find({}, {"_id": 0}).sort("name", 1).to_list(200)
    return {"message": msg, "template": doc, "templates": templates}


@router.post("/whatsapp/upload-media")
async def upload_whatsapp_campaign_media(
    request: Request,
    file: UploadFile = File(...),
    current_user: dict = Depends(_CAMP_CREATE),
):
    """Upload an image or PDF from device and return a persistent public URL for WhatsApp campaigns/templates."""
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty file uploaded")
    if len(raw_bytes) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 15 MB)")

    media_id = str(uuid.uuid4())
    content_type = file.content_type or "application/octet-stream"
    await db["whatsapp_campaign_media"].insert_one({
        "id": media_id,
        "filename": file.filename or "attachment",
        "content_type": content_type,
        "data_b64": base64.b64encode(raw_bytes).decode("ascii"),
        "size_bytes": len(raw_bytes),
        "uploaded_by": current_user["id"],
        "created_at": datetime.now(timezone.utc),
    })
    base = str(request.base_url).rstrip("/")
    media_url = f"{base}/api/campaigns/multichannel/whatsapp/media/{media_id}"
    media_type = "document" if "pdf" in content_type.lower() else "image"
    await _record_audit(
        action="whatsapp_campaign.media_uploaded",
        actor=current_user,
        campaign_name=file.filename,
        details=f"Channel=whatsapp, Type={media_type}, Size={len(raw_bytes)}B",
        request=request,
    )
    return {"media_id": media_id, "media_url": media_url, "media_type": media_type, "filename": file.filename}


@router.get("/whatsapp/media/{media_id}")
async def serve_whatsapp_campaign_media(media_id: str):
    doc = await db["whatsapp_campaign_media"].find_one({"id": media_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Media not found")
    raw = base64.b64decode(doc["data_b64"])
    return Response(content=raw, media_type=doc.get("content_type") or "application/octet-stream")


@router.get("/whatsapp/bulk-template.xlsx")
async def download_whatsapp_bulk_excel_template():
    """Download a sample Excel (.xlsx) template for WhatsApp bulk phone upload."""
    import io
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "WhatsApp Contacts"
    ws.append(["Name", "Phone (with Country Code)"])
    ws.append(["Rahul Sharma", "+919876543210"])
    ws.append(["Priya Patel", "+919811122233"])
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 28

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="whatsapp_bulk_contacts_template.xlsx"'},
    )


@router.post("/whatsapp/upload-bulk-contacts")
async def upload_whatsapp_bulk_contacts(
    request: Request,
    file: UploadFile = File(...),
    current_user: dict = Depends(_CAMP_CREATE),
):
    """Parse .xlsx, .csv, or .txt file and return deduplicated normalized phone numbers."""
    import io

    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    fname = (file.filename or "").lower()
    candidates: List[str] = []

    if fname.endswith((".xlsx", ".xlsm")):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                for cell in row:
                    if cell is None:
                        continue
                    s = str(cell).strip()
                    if s.endswith(".0") and s[:-2].isdigit():
                        s = s[:-2]
                    if len(re.sub(r"\D", "", s)) >= 10:
                        candidates.append(s)
    else:
        text = raw.decode("utf-8", errors="ignore")
        candidates.extend(re.findall(r"\+?\d[\d\s\-]{8,16}\d", text))

    seen: set[str] = set()
    phones: List[str] = []
    for c in candidates:
        norm = normalize_phone_number(c)
        if norm and len(norm) >= 10 and norm not in seen:
            seen.add(norm)
            phones.append(norm)

    if not phones:
        raise HTTPException(status_code=400, detail="No valid phone numbers found in the uploaded file")

    await _record_audit(
        action="whatsapp_campaign.bulk_contacts_uploaded",
        actor=current_user,
        campaign_name=file.filename,
        recipient_count=len(phones),
        details=f"Channel=whatsapp, ImportedPhones={len(phones)}",
        request=request,
    )
    return {"count": len(phones), "phones": phones}


@router.get("/whatsapp/audience/segments")
async def get_whatsapp_audience_segments(current_user: dict = Depends(_CAMP_VIEW)):
    """Return deduplicated CRM WhatsApp phone counts matching Email CRM Audiences."""
    all_leads = await leads_col.find({}, {"_id": 0}).to_list(3000)
    leads_res = await _resolve_phone_recipients("leads")
    nav_all_res = await _resolve_phone_recipients("navratri")
    nav_paid_res = await _resolve_phone_recipients("navratri", audience_filters={"navratri_status": "paid_resume_received"})
    nav_pend_res = await _resolve_phone_recipients("navratri", audience_filters={"navratri_status": "paid_resume_pending"})
    nav_unpaid_res = await _resolve_phone_recipients("navratri", audience_filters={"navratri_status": "unpaid"})
    pas_res = await _resolve_phone_recipients("pre_assessments")
    cases_res = await _resolve_phone_recipients("cases")
    clients_res = await _resolve_phone_recipients("clients")
    partners_res = await _resolve_phone_recipients("partners")

    categories = []
    known_lower = {c.lower() for c in ALL_CATEGORIES}
    for cat_key in ALL_CATEGORIES:
        seen_cat: set[str] = set()
        for ld in all_leads:
            ph = _extract_phone(ld)
            if not ph or ph in seen_cat:
                continue
            if lead_matches_category(ld, cat_key):
                seen_cat.add(ph)
        meta = CATEGORY_METADATA.get(cat_key, {})
        categories.append({
            "key": cat_key,
            "label": meta.get("label") or cat_key.replace("_", " ").title(),
            "count": len(seen_cat),
        })

    custom_cat_phones: Dict[str, set[str]] = {}
    custom_cat_labels: Dict[str, str] = {}
    for ld in all_leads:
        ph = _extract_phone(ld)
        if not ph:
            continue
        raw_cat = str(ld.get("category") or ld.get("lead_category") or ld.get("enquiry_category") or "").strip()
        if not raw_cat or raw_cat.lower() in known_lower:
            continue
        nk = raw_cat.lower()
        custom_cat_labels.setdefault(nk, raw_cat)
        custom_cat_phones.setdefault(nk, set()).add(ph)

    for nk, ph_set in sorted(custom_cat_phones.items()):
        lbl = custom_cat_labels[nk]
        categories.append({"key": lbl, "label": lbl, "count": len(ph_set)})

    return {
        "navratri_all": len(nav_all_res),
        "navratri_paid_resume": len(nav_paid_res),
        "navratri_paid_no_resume": len(nav_pend_res),
        "navratri_unpaid": len(nav_unpaid_res),
        "leads": len(leads_res),
        "pre_assessments": len(pas_res),
        "cases": len(cases_res),
        "clients": len(clients_res),
        "partners": len(partners_res),
        "categories": categories,
    }


@router.delete("/whatsapp/templates/{template_name}")
async def delete_whatsapp_template(
    template_name: str,
    request: Request,
    current_user: dict = Depends(_CAMP_DELETE),
):
    res = await wa_templates_col.delete_one({"name": template_name})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Template not found")
    await _record_audit(
        action="whatsapp_campaign.template_deleted",
        actor=current_user,
        campaign_name=template_name,
        details="Channel=whatsapp",
        request=request,
    )
    return {"message": f"Template '{template_name}' deleted"}


@router.get("/whatsapp/audience-preview")
async def preview_whatsapp_audience(
    target_audience: str = Query("leads"),
    country: Optional[str] = Query(None),
    lead_status: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    navratri_status: Optional[str] = Query(None),
    pa_stage: Optional[str] = Query(None),
    current_user: dict = Depends(_CAMP_VIEW),
):
    recipients = await _resolve_phone_recipients(
        target_audience=target_audience,
        audience_filters={
            "country": country,
            "lead_status": lead_status,
            "source": source,
            "category": category,
            "navratri_status": navratri_status,
            "pa_stage": pa_stage,
        },
    )
    return {"count": len(recipients), "sample": recipients[:8]}


@router.get("/whatsapp")
async def list_whatsapp_campaigns(current_user: dict = Depends(_CAMP_VIEW)):
    perms = _compute_email_permissions(current_user)
    q = {} if perms["can_view_all"] else {"created_by": current_user["id"]}
    return await wa_campaigns_col.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)


async def _execute_whatsapp_send(campaign_id: str, current_user: dict, request: Request) -> Dict[str, Any]:
    camp = await wa_campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not camp:
        raise HTTPException(status_code=404, detail="WhatsApp campaign not found")

    recipients = await _resolve_phone_recipients(
        target_audience=camp.get("target_audience", "leads"),
        custom_phones=camp.get("custom_phones") or [],
        audience_filters=camp.get("audience_filters") or {},
    )
    if not recipients:
        raise HTTPException(status_code=400, detail="No recipients with valid phone numbers matched this segment")

    sent_count = 0
    failed_count = 0
    now = datetime.now(timezone.utc)
    msg_type = camp.get("message_type", "text")

    media_url = str(camp.get("media_url") or "").strip()
    media_type = str(camp.get("media_type") or "image").strip().lower()

    for r in recipients:
        name_val = r.get("name") or "there"
        if msg_type == "template" and camp.get("template_name"):
            res = await send_whatsapp_template(
                to_phone=r["phone"],
                template_name=camp["template_name"],
                language_code=camp.get("language_code") or "en",
            )
        elif media_url:
            rendered = (camp.get("body") or "").replace("{{name}}", name_val)
            if media_type == "document":
                res = await send_whatsapp_document_by_url(to_phone=r["phone"], doc_url=media_url, caption=rendered)
            else:
                res = await send_whatsapp_image_by_url(to_phone=r["phone"], image_url=media_url, caption=rendered)
        else:
            rendered = (camp.get("body") or "").replace("{{name}}", name_val)
            res = await send_whatsapp_text(to_phone=r["phone"], text=rendered)

        ok = bool(res.get("success"))
        if ok:
            sent_count += 1
        else:
            failed_count += 1

        await wa_campaign_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "campaign_id": campaign_id,
            "phone": r["phone"],
            "name": name_val,
            "status": "sent" if ok else "failed",
            "message_id": res.get("message_id"),
            "error": res.get("error"),
            "sent_at": now,
        })

    await wa_campaigns_col.update_one(
        {"id": campaign_id},
        {
            "$set": {
                "status": "sent",
                "sent_count": sent_count,
                "failed_count": failed_count,
                "sent_at": now,
                "updated_at": now,
            }
        },
    )
    await _record_audit(
        action="whatsapp_campaign.sent",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=camp.get("name"),
        target_audience=camp.get("target_audience"),
        recipient_count=sent_count + failed_count,
        details=f"Channel=whatsapp, Sent={sent_count}, Failed={failed_count}",
        request=request,
    )
    return {
        "message": f"WhatsApp campaign processed: {sent_count} sent, {failed_count} failed",
        "sent_count": sent_count,
        "failed_count": failed_count,
    }


@router.post("/whatsapp")
async def create_whatsapp_campaign(
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_CREATE),
):
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Campaign name is required")
    now = datetime.now(timezone.utc)
    cid = str(uuid.uuid4())
    doc = {
        "id": cid,
        "name": name,
        "channel": "whatsapp",
        "message_type": str(payload.get("message_type") or "text"),
        "template_name": str(payload.get("template_name") or "").strip(),
        "language_code": str(payload.get("language_code") or "en").strip(),
        "body": str(payload.get("body") or "").strip(),
        "media_url": str(payload.get("media_url") or "").strip(),
        "media_type": str(payload.get("media_type") or "image").strip().lower(),
        "target_audience": str(payload.get("target_audience") or "leads"),
        "audience_filters": payload.get("audience_filters") or {},
        "custom_phones": payload.get("custom_phones") or [],
        "status": "draft",
        "sent_count": 0,
        "failed_count": 0,
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name") or current_user.get("email") or "",
        "created_at": now,
        "updated_at": now,
    }
    await wa_campaigns_col.insert_one(doc)
    doc.pop("_id", None)
    await _record_audit(
        action="whatsapp_campaign.created",
        actor=current_user,
        campaign_id=cid,
        campaign_name=name,
        target_audience=doc["target_audience"],
        details=f"Channel=whatsapp, Type={doc['message_type']}",
        request=request,
    )

    if payload.get("save_and_run"):
        send_res = await _execute_whatsapp_send(cid, current_user, request)
        doc["status"] = "sent"
        doc["sent_count"] = send_res["sent_count"]
        doc["failed_count"] = send_res["failed_count"]
        doc["run_message"] = send_res["message"]
    return doc


@router.post("/whatsapp/{campaign_id}/send")
async def send_whatsapp_campaign(
    campaign_id: str,
    request: Request,
    current_user: dict = Depends(_CAMP_SEND),
):
    return await _execute_whatsapp_send(campaign_id, current_user, request)


@router.delete("/whatsapp/{campaign_id}")
async def delete_whatsapp_campaign(
    campaign_id: str,
    request: Request,
    current_user: dict = Depends(_CAMP_DELETE),
):
    existing = await wa_campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    res = await wa_campaigns_col.delete_one({"id": campaign_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="WhatsApp campaign not found")
    await wa_campaign_logs_col.delete_many({"campaign_id": campaign_id})
    await _record_audit(
        action="whatsapp_campaign.deleted",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=existing.get("name") if existing else None,
        details="Channel=whatsapp",
        request=request,
    )
    return {"message": "WhatsApp campaign deleted"}


# ──────────────────────────────────────────────────────────────
# Social & Paid Ads (Facebook, WhatsApp Ads, InstaBoost) + Ad-wise Tracking
# ──────────────────────────────────────────────────────────────

@router.get("/social")
async def list_social_campaigns(
    channel: Optional[str] = Query(None),
    current_user: dict = Depends(_CAMP_VIEW),
):
    perms = _compute_email_permissions(current_user)
    q: Dict[str, Any] = {} if perms["can_view_all"] else {"created_by": current_user["id"]}
    if channel and channel != "all":
        if channel == "facebook":
            q["channel"] = {"$in": ["facebook_campaign", "facebook_marketing"]}
        elif channel == "instagram":
            q["channel"] = "instaboost"
        else:
            q["channel"] = channel

    rows = await social_campaigns_col.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)
    for row in rows:
        slug = row.get("utm_slug")
        crm_leads = 0
        if slug:
            crm_leads = await leads_col.count_documents({
                "$or": [{"utm_campaign": slug}, {"campaign": slug}, {"campaign_id": row["id"]}]
            })

        ads = await social_ads_col.find({"campaign_id": row["id"]}, {"_id": 0}).sort("created_at", 1).to_list(100)
        ad_clicks_sum = 0
        ad_impr_sum = 0
        ad_spend_sum = 0.0
        for ad in ads:
            ad_slug = ad.get("utm_content")
            ad_crm_leads = 0
            if ad_slug:
                ad_crm_leads = await leads_col.count_documents({
                    "$or": [{"utm_content": ad_slug}, {"ad_id": ad["id"]}]
                })
            ad["crm_leads_attributed"] = ad_crm_leads
            ad_eff_leads = max(int(ad.get("leads_count") or 0), ad_crm_leads)
            ad["effective_leads"] = ad_eff_leads
            ad_spend = float(ad.get("spend_inr") or 0.0)
            ad_clicks = int(ad.get("clicks") or 0)
            ad_impr = int(ad.get("impressions") or 0)
            ad["cpl_inr"] = round(ad_spend / ad_eff_leads, 2) if ad_eff_leads > 0 else 0.0
            ad["ctr_pct"] = round((ad_clicks / ad_impr) * 100.0, 2) if ad_impr > 0 else 0.0
            ad_clicks_sum += ad_clicks
            ad_impr_sum += ad_impr
            ad_spend_sum += ad_spend

        row["ads"] = ads
        row["crm_leads_attributed"] = crm_leads
        row["effective_leads"] = max(int(row.get("leads_count") or 0), crm_leads, sum(a["effective_leads"] for a in ads))
        row["clicks"] = max(int(row.get("clicks") or 0), ad_clicks_sum)
        row["impressions"] = max(int(row.get("impressions") or 0), ad_impr_sum)
        spend = max(float(row.get("spend_inr") or 0.0), ad_spend_sum)
        row["spend_inr"] = spend
        row["cpl_inr"] = round(spend / row["effective_leads"], 2) if row["effective_leads"] > 0 else 0.0
        row["ctr_pct"] = round((row["clicks"] / row["impressions"]) * 100.0, 2) if row["impressions"] > 0 else 0.0
    return rows


@router.post("/social")
async def create_social_campaign(
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_CREATE),
):
    channel = str(payload.get("channel") or "facebook_campaign").strip().lower()
    if channel not in SUPPORTED_SOCIAL_CHANNELS:
        raise HTTPException(status_code=400, detail=f"Unsupported channel '{channel}'")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Campaign name is required")

    now = datetime.now(timezone.utc)
    cid = str(uuid.uuid4())
    utm_slug = _slugify(payload.get("utm_slug") or name)
    dest_url = str(payload.get("destination_url") or "https://app.leamss.com").strip()
    tracking_url = _build_utm_url(dest_url, channel, utm_slug)
    save_and_run = bool(payload.get("save_and_run", True))

    doc = {
        "id": cid,
        "name": name,
        "channel": channel,
        "channel_label": SUPPORTED_SOCIAL_CHANNELS[channel]["label"],
        "objective": str(payload.get("objective") or "LEADS").strip(),
        "budget_inr": float(payload.get("budget_inr") or 0.0),
        "spend_inr": float(payload.get("spend_inr") or 0.0),
        "impressions": int(payload.get("impressions") or 0),
        "clicks": int(payload.get("clicks") or 0),
        "leads_count": int(payload.get("leads_count") or 0),
        "target_audience": str(payload.get("target_audience") or "").strip(),
        "headline": str(payload.get("headline") or "").strip(),
        "ad_copy": str(payload.get("ad_copy") or "").strip(),
        "cta": str(payload.get("cta") or "Learn More").strip(),
        "destination_url": dest_url,
        "utm_slug": utm_slug,
        "tracking_url": tracking_url,
        "status": "active" if save_and_run else str(payload.get("status") or "draft"),
        "meta_campaign_id": None,
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name") or current_user.get("email") or "",
        "created_at": now,
        "updated_at": now,
    }
    await social_campaigns_col.insert_one(doc)
    doc.pop("_id", None)

    # Auto-create first Ad unit so Campaign-wise AND Ad-wise tracking work from second 1
    ad_id = str(uuid.uuid4())
    ad_name = str(payload.get("ad_name") or f"{name} — Ad 1").strip()
    ad_slug = _slugify(f"{utm_slug}_ad1")
    ad_doc = {
        "id": ad_id,
        "campaign_id": cid,
        "channel": channel,
        "name": ad_name,
        "headline": doc["headline"] or name,
        "ad_copy": doc["ad_copy"],
        "cta": doc["cta"],
        "destination_url": dest_url,
        "utm_campaign": utm_slug,
        "utm_content": ad_slug,
        "utm_url": _build_utm_url(dest_url, channel, utm_slug, ad_slug),
        "tracking_click_url": _build_click_track_url(request, ad_id),
        "spend_inr": doc["spend_inr"],
        "impressions": doc["impressions"],
        "clicks": doc["clicks"],
        "leads_count": doc["leads_count"],
        "status": doc["status"],
        "created_by": current_user["id"],
        "created_at": now,
        "updated_at": now,
    }
    await social_ads_col.insert_one(ad_doc)
    ad_doc.pop("_id", None)
    doc["ads"] = [ad_doc]

    meta_sync_msg = ""
    if save_and_run:
        meta_res = await _push_to_meta_api(doc)
        if meta_res.get("ok"):
            doc["meta_campaign_id"] = meta_res["meta_campaign_id"]
            await social_campaigns_col.update_one(
                {"id": cid},
                {"$set": {"meta_campaign_id": meta_res["meta_campaign_id"]}},
            )
            meta_sync_msg = f", MetaID={meta_res['meta_campaign_id']}"
        elif not meta_res.get("configured"):
            meta_sync_msg = ", Mode=Local UTM+Click Tracking (Meta API token not set)"
        else:
            meta_sync_msg = f", MetaSyncWarning={meta_res.get('error')}"

    await _record_audit(
        action="social_campaign.launched" if save_and_run else "social_campaign.created",
        actor=current_user,
        campaign_id=cid,
        campaign_name=name,
        details=f"Channel={channel}, Budget=₹{doc['budget_inr']}, UTM={utm_slug}, Ad={ad_name}{meta_sync_msg}",
        request=request,
    )
    doc["run_message"] = (
        f"Campaign launched on Meta Ads (ID: {doc['meta_campaign_id']})"
        if doc.get("meta_campaign_id")
        else "Campaign active with live UTM & Ad-wise click tracking (add Meta Token in Channel Config to also push to Meta Ads Manager)"
    )
    return doc


@router.post("/social/{campaign_id}/ads")
async def create_ad_unit(
    campaign_id: str,
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_CREATE),
):
    camp = await social_campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found")

    existing_count = await social_ads_col.count_documents({"campaign_id": campaign_id})
    now = datetime.now(timezone.utc)
    ad_id = str(uuid.uuid4())
    ad_name = str(payload.get("name") or f"{camp['name']} — Ad {existing_count + 1}").strip()
    ad_slug = _slugify(f"{camp['utm_slug']}_ad{existing_count + 1}_{uuid.uuid4().hex[:4]}")
    dest_url = str(payload.get("destination_url") or camp.get("destination_url") or "https://app.leamss.com").strip()

    ad_doc = {
        "id": ad_id,
        "campaign_id": campaign_id,
        "channel": camp.get("channel"),
        "name": ad_name,
        "headline": str(payload.get("headline") or ad_name).strip(),
        "ad_copy": str(payload.get("ad_copy") or "").strip(),
        "cta": str(payload.get("cta") or camp.get("cta") or "Learn More").strip(),
        "destination_url": dest_url,
        "utm_campaign": camp.get("utm_slug"),
        "utm_content": ad_slug,
        "utm_url": _build_utm_url(dest_url, camp.get("channel", "facebook_campaign"), camp.get("utm_slug", ""), ad_slug),
        "tracking_click_url": _build_click_track_url(request, ad_id),
        "spend_inr": float(payload.get("spend_inr") or 0.0),
        "impressions": int(payload.get("impressions") or 0),
        "clicks": int(payload.get("clicks") or 0),
        "leads_count": int(payload.get("leads_count") or 0),
        "status": str(payload.get("status") or "active"),
        "created_by": current_user["id"],
        "created_at": now,
        "updated_at": now,
    }
    await social_ads_col.insert_one(ad_doc)
    ad_doc.pop("_id", None)
    await _record_audit(
        action="social_ad.created",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=camp.get("name"),
        details=f"Channel={camp.get('channel')}, Ad={ad_name}, UTMContent={ad_slug}",
        request=request,
    )
    return ad_doc


@router.put("/social/ads/{ad_id}")
async def update_ad_unit(
    ad_id: str,
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_CREATE),
):
    existing = await social_ads_col.find_one({"id": ad_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Ad unit not found")
    updates: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc)}
    for f in ("name", "headline", "ad_copy", "cta", "status"):
        if f in payload and payload[f] is not None:
            updates[f] = str(payload[f]).strip()
    for nf in ("spend_inr",):
        if nf in payload and payload[nf] is not None:
            updates[nf] = float(payload[nf])
    for inf in ("impressions", "clicks", "leads_count"):
        if inf in payload and payload[inf] is not None:
            updates[inf] = int(payload[inf])
    await social_ads_col.update_one({"id": ad_id}, {"$set": updates})
    await _record_audit(
        action="social_ad.updated",
        actor=current_user,
        campaign_id=existing.get("campaign_id"),
        campaign_name=existing.get("name"),
        details=f"Channel={existing.get('channel')}, Ad={existing.get('name')}, Spend=₹{updates.get('spend_inr', existing.get('spend_inr'))}",
        request=request,
    )
    return await social_ads_col.find_one({"id": ad_id}, {"_id": 0})


@router.delete("/social/ads/{ad_id}")
async def delete_ad_unit(
    ad_id: str,
    request: Request,
    current_user: dict = Depends(_CAMP_DELETE),
):
    existing = await social_ads_col.find_one({"id": ad_id}, {"_id": 0})
    res = await social_ads_col.delete_one({"id": ad_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Ad unit not found")
    await _record_audit(
        action="social_ad.deleted",
        actor=current_user,
        campaign_id=existing.get("campaign_id") if existing else None,
        campaign_name=existing.get("name") if existing else None,
        details=f"Channel={existing.get('channel') if existing else ''}",
        request=request,
    )
    return {"message": "Ad deleted"}


@router.put("/social/{campaign_id}")
async def update_social_campaign(
    campaign_id: str,
    payload: Dict[str, Any],
    request: Request,
    current_user: dict = Depends(_CAMP_CREATE),
):
    existing = await social_campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Social campaign not found")

    updates: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc)}
    for field in ("name", "objective", "target_audience", "headline", "ad_copy", "cta", "destination_url", "status"):
        if field in payload and payload[field] is not None:
            updates[field] = str(payload[field]).strip()
    for num_field in ("budget_inr", "spend_inr"):
        if num_field in payload and payload[num_field] is not None:
            updates[num_field] = float(payload[num_field])
    for int_field in ("impressions", "clicks", "leads_count"):
        if int_field in payload and payload[int_field] is not None:
            updates[int_field] = int(payload[int_field])

    if "destination_url" in updates:
        updates["tracking_url"] = _build_utm_url(
            updates["destination_url"],
            existing.get("channel", "facebook_campaign"),
            existing.get("utm_slug", ""),
        )

    await social_campaigns_col.update_one({"id": campaign_id}, {"$set": updates})
    await _record_audit(
        action="social_campaign.updated",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=updates.get("name") or existing.get("name"),
        details=f"Channel={existing.get('channel')}, Status={updates.get('status', existing.get('status'))}, Spend=₹{updates.get('spend_inr', existing.get('spend_inr'))}",
        request=request,
    )
    return await social_campaigns_col.find_one({"id": campaign_id}, {"_id": 0})


@router.post("/social/{campaign_id}/sync-meta")
async def sync_campaign_to_meta(
    campaign_id: str,
    request: Request,
    current_user: dict = Depends(_CAMP_SEND),
):
    camp = await social_campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not camp:
        raise HTTPException(status_code=404, detail="Social campaign not found")

    meta_res = await _push_to_meta_api(camp)
    if not meta_res.get("configured"):
        raise HTTPException(
            status_code=400,
            detail="Meta Marketing API is not configured yet. Add your Meta Ad Account ID & Access Token in the Channel Config tab.",
        )
    if not meta_res.get("ok"):
        raise HTTPException(status_code=400, detail=f"Meta API error: {meta_res.get('error')}")

    meta_id = meta_res.get("meta_campaign_id")
    await social_campaigns_col.update_one(
        {"id": campaign_id},
        {"$set": {"meta_campaign_id": meta_id, "updated_at": datetime.now(timezone.utc)}},
    )
    await _record_audit(
        action="social_campaign.meta_synced",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=camp["name"],
        details=f"Channel={camp.get('channel')}, Meta Campaign ID={meta_id}",
        request=request,
    )
    return {"message": f"Synced to Meta Ads (ID: {meta_id})", "meta_campaign_id": meta_id}


@router.post("/social/{campaign_id}/pull-meta-insights")
async def pull_meta_insights(
    campaign_id: str,
    request: Request,
    current_user: dict = Depends(_CAMP_VIEW),
):
    camp = await social_campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    if not camp:
        raise HTTPException(status_code=404, detail="Campaign not found")
    if not camp.get("meta_campaign_id"):
        raise HTTPException(status_code=400, detail="Sync this campaign to Meta Ads first to pull Meta Insights")

    meta_cfg = await channel_configs_col.find_one({"id": "meta_ads"}, {"_id": 0}) or {}
    token = meta_cfg.get("meta_access_token") or ""
    if not token:
        raise HTTPException(status_code=400, detail="Meta Access Token not configured")

    url = f"https://graph.facebook.com/v20.0/{camp['meta_campaign_id']}/insights"
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url, params={"fields": "impressions,clicks,spend", "access_token": token})
    data = resp.json() if resp.content else {}
    if resp.status_code >= 400 or "error" in data:
        raise HTTPException(status_code=400, detail=(data.get("error") or {}).get("message") or "Meta Insights error")

    rows = data.get("data") or []
    if rows:
        row = rows[0]
        await social_campaigns_col.update_one(
            {"id": campaign_id},
            {
                "$set": {
                    "impressions": int(row.get("impressions") or 0),
                    "clicks": int(row.get("clicks") or 0),
                    "spend_inr": float(row.get("spend") or 0.0),
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
    await _record_audit(
        action="social_campaign.insights_pulled",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=camp["name"],
        details=f"Channel={camp.get('channel')}, Rows={len(rows)}",
        request=request,
    )
    return {"message": "Meta Insights refreshed", "insights": rows[0] if rows else {}}


@router.delete("/social/{campaign_id}")
async def delete_social_campaign(
    campaign_id: str,
    request: Request,
    current_user: dict = Depends(_CAMP_DELETE),
):
    existing = await social_campaigns_col.find_one({"id": campaign_id}, {"_id": 0})
    res = await social_campaigns_col.delete_one({"id": campaign_id})
    if res.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Social campaign not found")
    await social_ads_col.delete_many({"campaign_id": campaign_id})
    await _record_audit(
        action="social_campaign.deleted",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=existing.get("name") if existing else None,
        details=f"Channel={existing.get('channel') if existing else ''}",
        request=request,
    )
    return {"message": "Social campaign and its ads deleted"}
