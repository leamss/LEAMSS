"""Multi-Channel Campaign Hub: WhatsApp Broadcast + Facebook/Instagram/WhatsApp Ads & InstaBoost"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from core.auth import get_current_user
from core.database import db
from core.navratri_automation import get_navratri_category
from core.whatsapp_service import (
    get_whatsapp_config,
    normalize_phone_number,
    send_whatsapp_template,
    send_whatsapp_text,
)
from routers.campaigns import (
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
from routers.crm_website_leads import ALL_CATEGORIES, lead_matches_category

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/campaigns/multichannel", tags=["multichannel-campaigns"])

wa_campaigns_col = db["whatsapp_campaigns"]
wa_campaign_logs_col = db["whatsapp_campaign_logs"]
wa_templates_col = db["whatsapp_templates"]
social_campaigns_col = db["social_ad_campaigns"]
channel_configs_col = db["marketing_channel_configs"]
leads_col = db["leads"]
pre_assessments_col = db["pre_assessments"]
cases_col = db["cases"]
users_col = db["users"]

SUPPORTED_SOCIAL_CHANNELS = {
    "facebook_campaign": {"label": "Facebook Campaign", "utm_source": "facebook", "utm_medium": "paid_social"},
    "facebook_marketing": {"label": "Facebook Marketing", "utm_source": "facebook", "utm_medium": "organic_social"},
    "whatsapp_ads": {"label": "WhatsApp Ads", "utm_source": "whatsapp_ads", "utm_medium": "click_to_whatsapp"},
    "instaboost": {"label": "InstaBoost", "utm_source": "instagram", "utm_medium": "instaboost"},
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


def _build_utm_url(base_url: str, channel: str, utm_slug: str) -> str:
    meta = SUPPORTED_SOCIAL_CHANNELS.get(channel, {"utm_source": channel, "utm_medium": "paid"})
    clean_base = (base_url or "https://app.leamss.com").strip()
    sep = "&" if "?" in clean_base else "?"
    qs = urlencode({
        "utm_source": meta["utm_source"],
        "utm_medium": meta["utm_medium"],
        "utm_campaign": utm_slug,
    })
    return f"{clean_base}{sep}{qs}"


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
        details=f"Type={doc['message_type']}",
        request=request,
    )
    return doc


@router.post("/whatsapp/{campaign_id}/send")
async def send_whatsapp_campaign(
    campaign_id: str,
    request: Request,
    current_user: dict = Depends(_CAMP_SEND),
):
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

    for r in recipients:
        name_val = r.get("name") or "there"
        if msg_type == "template" and camp.get("template_name"):
            res = await send_whatsapp_template(
                to_phone=r["phone"],
                template_name=camp["template_name"],
                language_code=camp.get("language_code") or "en",
            )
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
        details=f"Sent={sent_count}, Failed={failed_count}",
        request=request,
    )
    return {"message": f"WhatsApp campaign processed: {sent_count} sent, {failed_count} failed", "sent_count": sent_count, "failed_count": failed_count}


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
        request=request,
    )
    return {"message": "WhatsApp campaign deleted"}


# ──────────────────────────────────────────────────────────────
# Social & Paid Ads (Facebook, WhatsApp Ads, InstaBoost)
# ──────────────────────────────────────────────────────────────

@router.get("/social")
async def list_social_campaigns(current_user: dict = Depends(_CAMP_VIEW)):
    perms = _compute_email_permissions(current_user)
    q = {} if perms["can_view_all"] else {"created_by": current_user["id"]}
    rows = await social_campaigns_col.find(q, {"_id": 0}).sort("created_at", -1).to_list(200)
    for row in rows:
        slug = row.get("utm_slug")
        crm_leads = 0
        if slug:
            crm_leads = await leads_col.count_documents({
                "$or": [{"utm_campaign": slug}, {"campaign": slug}, {"campaign_id": row["id"]}]
            })
        row["crm_leads_attributed"] = crm_leads
        total_leads = max(int(row.get("leads_count") or 0), crm_leads)
        row["effective_leads"] = total_leads
        spend = float(row.get("spend_inr") or 0.0)
        row["cpl_inr"] = round(spend / total_leads, 2) if total_leads > 0 else 0.0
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
        "status": str(payload.get("status") or "active"),
        "meta_campaign_id": None,
        "created_by": current_user["id"],
        "created_by_name": current_user.get("name") or current_user.get("email") or "",
        "created_at": now,
        "updated_at": now,
    }
    await social_campaigns_col.insert_one(doc)
    doc.pop("_id", None)
    await _record_audit(
        action="social_campaign.created",
        actor=current_user,
        campaign_id=cid,
        campaign_name=name,
        details=f"Channel={channel}, Budget=₹{doc['budget_inr']}, UTM={utm_slug}",
        request=request,
    )
    return doc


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
        details=f"Status={updates.get('status', existing.get('status'))}, Spend=₹{updates.get('spend_inr', existing.get('spend_inr'))}",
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

    meta_cfg = await channel_configs_col.find_one({"id": "meta_ads"}, {"_id": 0}) or {}
    ad_account_id = meta_cfg.get("meta_ad_account_id") or ""
    token = meta_cfg.get("meta_access_token") or ""
    if not ad_account_id or not token:
        raise HTTPException(
            status_code=400,
            detail="Meta Marketing API is not configured yet. Add your Meta Ad Account ID & Access Token in the Channel Config tab.",
        )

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
        raise HTTPException(status_code=400, detail=f"Meta API error: {err_msg}")

    meta_id = data.get("id")
    await social_campaigns_col.update_one(
        {"id": campaign_id},
        {"$set": {"meta_campaign_id": meta_id, "updated_at": datetime.now(timezone.utc)}},
    )
    await _record_audit(
        action="social_campaign.meta_synced",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=camp["name"],
        details=f"Meta Campaign ID={meta_id}",
        request=request,
    )
    return {"message": f"Synced to Meta Ads (ID: {meta_id})", "meta_campaign_id": meta_id}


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
    await _record_audit(
        action="social_campaign.deleted",
        actor=current_user,
        campaign_id=campaign_id,
        campaign_name=existing.get("name") if existing else None,
        request=request,
    )
    return {"message": "Social campaign deleted"}
