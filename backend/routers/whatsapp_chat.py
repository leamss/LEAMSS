"""WhatsApp Marketing & Live Chat Inbox Router.

Provides multi-thread WhatsApp conversation management, live chat box messaging,
Admin assignment of conversations to partners/agents, internal notes, canned responses,
and Meta Webhook handling for incoming client messages.
"""
from __future__ import annotations

import os
import re
import uuid
import logging
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from core.auth import get_current_user
from core.database import db
from core.whatsapp_service import (
    normalize_phone_number,
    get_whatsapp_config,
    send_whatsapp_text,
    send_whatsapp_template,
)

logger = logging.getLogger("whatsapp_chat")

router = APIRouter(prefix="/whatsapp-chat", tags=["whatsapp-chat"])

CONVERSATIONS = db["whatsapp_conversations"]
MESSAGES = db["whatsapp_messages"]
USERS = db["users"]
TEMPLATES = db["whatsapp_templates"]
ASSESSMENTS = db["sales_assessments"]
BROADCASTS = db["whatsapp_broadcasts"]

ADMIN_ROLES = {"admin", "admin_owner", "super_admin"}
ALLOWED_ROLES = {
    "admin", "admin_owner", "super_admin", "partner", "sales_executive",
    "sr_sales_executive", "sales_manager", "sales_head", "case_manager",
}


def _clean_doc(doc: Dict[str, Any]) -> Dict[str, Any]:
    doc.pop("_id", None)
    return doc


def _has_access(user: dict) -> bool:
    role = user.get("rbac_role") or user.get("role") or ""
    return role in ALLOWED_ROLES or "*" in (user.get("permissions") or [])


def _is_admin(user: dict) -> bool:
    role = user.get("rbac_role") or user.get("role") or ""
    return role in ADMIN_ROLES or "*" in (user.get("permissions") or [])


def _can_access_conv(conv: dict, user: dict) -> bool:
    if _is_admin(user):
        return True
    role = (user.get("rbac_role") or user.get("role") or "").lower()
    if role == "partner":
        user_id = user.get("id")
        if not user_id:
            return False
        return conv.get("assigned_to") == user_id or conv.get("partner_id") == user_id
    return True


# ── Pydantic Request Models ───────────────────────────────────────────────────

class SendMessageRequest(BaseModel):
    text: str
    template_id: Optional[str] = None
    media_url: Optional[str] = None
    media_filename: Optional[str] = None
    attach_qr: Optional[bool] = None
    attach_report: Optional[bool] = None
    attach_sla: Optional[bool] = None
    attach_resume: Optional[bool] = None


class AssignChatRequest(BaseModel):
    user_id: Optional[str] = None
    user_name: Optional[str] = None


class UpdateStatusRequest(BaseModel):
    status: str  # "open", "in_progress", "qualified", "closed"


class AddNoteRequest(BaseModel):
    text: str


class CreateConversationRequest(BaseModel):
    phone: str
    client_name: Optional[str] = "Client"
    client_email: Optional[str] = None
    assessment_id: Optional[str] = None
    initial_message: Optional[str] = None


class SimulateInboundRequest(BaseModel):
    phone: str
    client_name: Optional[str] = "Applicant"
    text: str


class BroadcastRecipient(BaseModel):
    phone: str
    name: Optional[str] = "Client"
    email: Optional[str] = None


class BroadcastRequest(BaseModel):
    campaign_name: Optional[str] = "WhatsApp Marketing Broadcast"
    recipients: List[BroadcastRecipient]
    message: str
    media_url: Optional[str] = None
    media_filename: Optional[str] = None
    content_sid: Optional[str] = None
    content_variables: Optional[Dict[str, Any]] = None


# ── Helper to record message & upsert conversation ───────────────────────────

async def record_chat_message(
    phone: str,
    text: str,
    direction: str = "outbound",  # "inbound" | "outbound"
    sender_type: str = "staff",   # "client" | "staff" | "system"
    sender_id: Optional[str] = None,
    sender_name: Optional[str] = None,
    client_name: Optional[str] = None,
    client_email: Optional[str] = None,
    assessment_id: Optional[str] = None,
    status: str = "sent",
    media_url: Optional[str] = None,
    media_filename: Optional[str] = None,
) -> Dict[str, Any]:
    """Helper to save a message and update/create the parent conversation thread."""
    clean_phone = normalize_phone_number(phone)
    if not clean_phone:
        raise ValueError("Invalid phone number")

    now = datetime.now(timezone.utc)

    # 1. Find or create conversation
    phone_candidates = [clean_phone, f"+{clean_phone}", phone, phone.lstrip("+")]
    if len(clean_phone) > 10 and clean_phone.startswith("91"):
        phone_candidates.extend([clean_phone[2:], f"+91{clean_phone[2:]}"])
    conv = await CONVERSATIONS.find_one({"phone": {"$in": phone_candidates}})
    if not conv:
        # Check if we can infer client name or assessment from sales_assessments
        ass_doc = None
        if not client_name or not assessment_id:
            ass_doc = await ASSESSMENTS.find_one({
                "$or": [
                    {"client_phone": clean_phone},
                    {"whatsapp_to": clean_phone},
                    {"phone": clean_phone},
                ]
            })
            if ass_doc:
                client_name = client_name or ass_doc.get("client_name") or "Applicant"
                client_email = client_email or ass_doc.get("client_email") or ass_doc.get("email")
                assessment_id = assessment_id or ass_doc.get("id")

        conv_id = str(uuid.uuid4())
        conv = {
            "id": conv_id,
            "phone": clean_phone,
            "client_name": client_name or "Applicant",
            "client_email": client_email,
            "assessment_id": assessment_id,
            "assigned_to": None,
            "assigned_to_name": None,
            "assigned_by": None,
            "assigned_at": None,
            "status": "open",
            "last_message": text,
            "last_message_at": now,
            "last_message_direction": direction,
            "unread_count": 1 if direction == "inbound" else 0,
            "tags": [],
            "notes": [],
            "created_at": now,
            "updated_at": now,
        }
        await CONVERSATIONS.insert_one(conv)
    else:
        conv_id = conv["id"]
        update_set: Dict[str, Any] = {
            "last_message": text,
            "last_message_at": now,
            "last_message_direction": direction,
            "updated_at": now,
        }
        if direction == "inbound":
            update_set["last_inbound_at"] = now
        if client_name and conv.get("client_name") in (None, "", "Applicant", "Client"):
            update_set["client_name"] = client_name
        if client_email and not conv.get("client_email"):
            update_set["client_email"] = client_email
        if assessment_id and not conv.get("assessment_id"):
            update_set["assessment_id"] = assessment_id

        update_ops: Dict[str, Any] = {"$set": update_set}
        if direction == "inbound":
            update_ops["$inc"] = {"unread_count": 1}

        await CONVERSATIONS.update_one({"id": conv_id}, update_ops)

    # 2. Insert into MESSAGES collection
    msg_id = str(uuid.uuid4())
    msg_doc = {
        "id": msg_id,
        "conversation_id": conv_id,
        "phone": clean_phone,
        "direction": direction,
        "sender_type": sender_type,
        "sender_id": sender_id,
        "sender_name": sender_name or (client_name if direction == "inbound" else "LEAMSS Staff"),
        "body": text,
        "media_url": media_url,
        "media_filename": media_filename,
        "status": status,
        "created_at": now,
    }
    await MESSAGES.insert_one(msg_doc)
    return msg_doc

async def is_in_24h_window(phone: str) -> bool:
    """Check if recipient has sent an inbound message within the last 24 hours."""
    clean_phone = normalize_phone_number(phone)
    if not clean_phone:
        return False
    digits = re.sub(r"\D", "", str(phone or ""))
    phone_suffix = digits[-10:] if len(digits) >= 10 else digits
    if not phone_suffix:
        return False

    now_dt = datetime.now(timezone.utc)
    phone_variants = list({clean_phone, f"+{clean_phone}", phone_suffix, f"91{phone_suffix}", f"+91{phone_suffix}"})
    
    # 1. Search conversations
    conv = await CONVERSATIONS.find_one({"phone": {"$in": phone_variants}}, {"last_inbound_at": 1})
    if conv and conv.get("last_inbound_at"):
        last_inb = conv["last_inbound_at"]
        if isinstance(last_inb, str):
            try:
                last_inb = datetime.fromisoformat(last_inb.replace("Z", "+00:00"))
            except Exception:
                pass
        if isinstance(last_inb, (int, float)):
            try:
                last_inb = datetime.fromtimestamp(last_inb, timezone.utc)
            except Exception:
                pass
        if isinstance(last_inb, datetime):
            if last_inb.tzinfo is None:
                last_inb = last_inb.replace(tzinfo=timezone.utc)
            if (now_dt - last_inb).total_seconds() <= 24 * 3600:
                return True

    # 2. Fast search messages collection
    cutoff = now_dt - timedelta(hours=24)
    recent_msg = await MESSAGES.find_one({
        "direction": "inbound",
        "phone": {"$in": phone_variants},
        "created_at": {"$gte": cutoff}
    })
    return bool(recent_msg)


async def set_pending_flow(
    phone: str,
    flow: str,  # "resume_request" | "send_report"
    client_name: Optional[str] = None,
    extra_data: Optional[Dict[str, Any]] = None,
):
    """Set pending interactive conversation flow for a cold outreach message."""
    clean_phone = normalize_phone_number(phone)
    if not clean_phone:
        return
    now = datetime.now(timezone.utc)
    set_ops: Dict[str, Any] = {
        "pending_flow": flow,
        "pending_flow_set_at": now,
    }
    if client_name:
        set_ops["client_name"] = client_name
    if extra_data:
        for k, v in extra_data.items():
            set_ops[f"pending_{k}"] = v

    await CONVERSATIONS.update_one(
        {"phone": clean_phone},
        {"$set": set_ops, "$setOnInsert": {"id": str(uuid.uuid4()), "phone": clean_phone, "status": "open", "created_at": now}},
        upsert=True,
    )


async def handle_inbound_flow_response(clean_phone: str, body_text: str, profile_name: str) -> bool:
    """Handles automated Yes/No responses for Resume Request and Pre-Assessment Report flows."""
    phone_suffix = clean_phone[-10:] if len(clean_phone) >= 10 else clean_phone
    conv = await CONVERSATIONS.find_one({
        "$or": [
            {"phone": clean_phone},
            {"phone": f"+{clean_phone}"},
            {"phone": {"$regex": f"{phone_suffix}$"}},
        ]
    })
    flow = conv.get("pending_flow") if conv else None
    client_name = (conv.get("client_name") if conv else None) or (profile_name if profile_name != "WhatsApp User" else "") or "there"
    norm_text = re.sub(r"[^\w\s]", "", body_text.strip().lower())

    yes_words = {
        "yes", "y", "ok", "okay", "sure", "yeah", "yep", "send", "upload", "ha", "haa", "haan",
        "pls", "please", "1", "interested", "proceed", "send report", "upload resume", "send pdf",
        "yes please", "yes send", "yes book a consultation", "book a consultation", "book consultation",
        "yes book", "consultation", "book", "yes send report", "send my report", "report", "yes report",
        "send assessment", "yes assessment", "send assessment report", "yes send assessment",
        "yes send payment link", "send payment link", "yes send link", "send link", "payment link",
        "pay now", "pay", "payment", "yes payment", "btn_send_payment_link", "yes, send link",
        "yes, send payment link", "yes send payment", "send payment", "give link", "send pay link",
    }
    is_yes = (
        norm_text in yes_words
        or any(norm_text.startswith(f"{w} ") or norm_text.endswith(f" {w}") or f" {w} " in norm_text or norm_text == w for w in ["yes", "ok", "sure", "send", "upload", "haan", "please", "book", "consultation", "report", "interested", "proceed", "pay", "payment", "link"])
    )

    no_words = {"no", "n", "nope", "nah", "cancel", "stop", "dont", "not now", "not interested", "na", "2", "dont send", "dont upload", "no thanks", "no need", "btn_not_now"}
    is_no = (
        norm_text in no_words
        or any(norm_text.startswith(f"{w} ") or norm_text.endswith(f" {w}") or f" {w} " in norm_text for w in ["no", "nope", "cancel", "stop", "not interested", "dont send", "dont upload"])
    )

    # Auto-reply for custom Quick Reply template buttons configured in My Campaigns -> WhatsApp
    if norm_text:
        from core.database import db as _wa_db
        btn_flow = await _wa_db["whatsapp_button_flows"].find_one({"button_key": norm_text})
        if btn_flow and btn_flow.get("auto_reply"):
            reply_msg = str(btn_flow["auto_reply"]).replace("{{name}}", client_name)
            await send_whatsapp_text(to_phone=clean_phone, text=reply_msg)
            return True

    # Auto-infer flow if pending_flow is empty but user tapped/sent YES or keywords
    if not flow:
        if not is_yes and not is_no:
            return False
        if is_yes:
            from core.database import db
            is_payment_keyword = any(kw in norm_text for kw in ["payment", "pay", "link", "fee", "cost", "bill", "invoice"])
            lead_doc = None
            if is_payment_keyword:
                lead_doc = await db["leads"].find_one({
                    "$or": [
                        {"phone": {"$regex": phone_suffix}},
                        {"unique_id": {"$regex": phone_suffix}},
                    ]
                }, sort=[("created_at", -1)])

            if lead_doc and (lead_doc.get("payment_status") != "success" or is_payment_keyword):
                flow = "payment_link"
                if not client_name or client_name in ("WhatsApp User", "there"):
                    client_name = lead_doc.get("name") or client_name
            else:
                ass_doc = await db["assessments"].find_one({
                    "$or": [
                        {"client_phone": {"$regex": phone_suffix}},
                        {"recipient_phone": {"$regex": phone_suffix}},
                        {"phone": {"$regex": phone_suffix}},
                    ]
                }, sort=[("created_at", -1)])
                if not ass_doc:
                    ass_doc = await db["pre_assessments"].find_one({
                        "$or": [
                            {"client_phone": {"$regex": phone_suffix}},
                            {"recipient_phone": {"$regex": phone_suffix}},
                            {"phone": {"$regex": phone_suffix}},
                        ]
                    }, sort=[("created_at", -1)])

                if ass_doc:
                    if ass_doc.get("status") in ("needs_resume", "needs_ai") or ("upload" in norm_text and "resume" in norm_text):
                        flow = "resume_request"
                    elif (ass_doc.get("best_total") or 0) < 65 or not ass_doc.get("is_eligible", True):
                        flow = "send_not_eligible_report"
                    else:
                        flow = "send_report"
                    if not client_name or client_name in ("WhatsApp User", "there"):
                        client_name = ass_doc.get("client_name") or client_name
                else:
                    # Check leads for unpaid status
                    lead_doc = await db["leads"].find_one({
                        "$or": [
                            {"phone": {"$regex": phone_suffix}},
                            {"unique_id": {"$regex": phone_suffix}},
                        ]
                    }, sort=[("created_at", -1)])
                    if lead_doc and lead_doc.get("payment_status") != "success":
                        flow = "payment_link"
                        if not client_name or client_name in ("WhatsApp User", "there"):
                            client_name = lead_doc.get("name") or client_name
                    else:
                        row_doc = await db["bulk_assessment_rows"].find_one({
                            "$or": [
                                {"parsed.phone": {"$regex": phone_suffix}},
                                {"phone": {"$regex": phone_suffix}},
                            ]
                        }, sort=[("created_at", -1)])
                        if row_doc:
                            if row_doc.get("status") in ("needs_resume", "needs_ai") or ("upload" in norm_text and "resume" in norm_text):
                                flow = "resume_request"
                            elif (row_doc.get("points") or 0) < 65:
                                flow = "send_not_eligible_report"
                            else:
                                flow = "send_report"
                            if not client_name or client_name in ("WhatsApp User", "there"):
                                client_name = (row_doc.get("parsed") or {}).get("name") or client_name
                        else:
                            flow = "resume_request" if "resume" in norm_text else ("payment_link" if is_payment_keyword else "send_report")

    from core.whatsapp_service import send_whatsapp_text, send_whatsapp_document_by_url, send_whatsapp_image_by_url

    if flow == "payment_link":
        if is_yes:
            payment_url = conv.get("pending_payment_url")
            if not payment_url:
                lead_id = conv.get("pending_lead_id") or conv.get("lead_id")
                from core.database import db
                from core.navratri_automation import get_payment_url
                lead_doc = await db["leads"].find_one({
                    "$or": [
                        {"phone": {"$regex": phone_suffix}},
                        {"id": lead_id or ""},
                        {"unique_id": {"$regex": phone_suffix}},
                    ]
                }, sort=[("created_at", -1)])
                if lead_doc:
                    payment_url = get_payment_url(lead_doc)
                    if not client_name or client_name in ("WhatsApp User", "there"):
                        client_name = lead_doc.get("name") or client_name
            if not payment_url:
                payment_url = "https://pages.razorpay.com/pl_TZSVimtLKxHnHx/view"

            reply_msg = (
                f"Hello {client_name},\n\n"
                f"Thank you for consulting *LEAMSS Immigration Services*. 🇦🇺\n\n"
                f"Your *Australia PR Pre-Assessment* registration is currently pending.\n\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📋 *AUSTRALIA PR PRE-ASSESSMENT*\n"
                f"Complete your registration for *₹5,100*.\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"💳 *Payment Link:*\n"
                f"{payment_url}\n\n"
                f"✨ *What happens next:*\n"
                f"• Your profile will be reviewed by senior migration specialists.\n"
                f"• Comprehensive Points Assessment (189 / 190 / 491) will be prepared.\n"
                f"• Complete strategic pathway report delivered to your WhatsApp & Email.\n\n"
                f"Please complete your payment and reply to this message if you need any assistance.\n\n"
                f"🌐 *Website:* https://leamss.com\n\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"Warm Regards,\n"
                f"*LEAMSS Immigration Expert*"
            )
            try:
                await send_whatsapp_text(to_phone=clean_phone, text=reply_msg, client_name=client_name)
                await record_chat_message(
                    phone=clean_phone, text=reply_msg, direction="outbound",
                    sender_type="system", sender_name="LEAMSS Immigration Expert", status="sent"
                )
            except Exception as e_send:
                logger.warning("Could not dispatch payment link reply to +%s: %s", clean_phone, e_send)
            await CONVERSATIONS.update_one({"id": conv["id"]}, {"$unset": {"pending_flow": "", "pending_payment_url": "", "pending_lead_id": ""}})
            return True
        elif is_no:
            reply_msg = (
                f"Thank you for letting us know, {client_name}! 🙏\n\n"
                f"If you would like to complete your registration in the future or explore Australia PR pathways, feel free to reach out to us anytime. Have a wonderful day! — LEAMSS Team"
            )
            try:
                await send_whatsapp_text(to_phone=clean_phone, text=reply_msg, client_name=client_name)
                await record_chat_message(
                    phone=clean_phone, text=reply_msg, direction="outbound",
                    sender_type="system", sender_name="LEAMSS Assistant", status="sent"
                )
            except Exception as e_send:
                logger.warning("Could not dispatch polite thank you to +%s: %s", clean_phone, e_send)
            await CONVERSATIONS.update_one({"id": conv["id"]}, {"$unset": {"pending_flow": "", "pending_payment_url": "", "pending_lead_id": ""}})
            return True

    elif flow == "resume_request":
        if is_yes:
            resume_url = conv.get("pending_resume_url") or "https://app.leamss.com/upload-resume"
            custom_msg = conv.get("pending_selected_msg")
            reply_msg = custom_msg if (custom_msg and not any(kw in custom_msg for kw in ["Button:", "Please reply YES", "reply YES"])) else (
                f"Thank you, {client_name}! 🎉\n\n"
                f"Please click the secure link below to upload your resume (PDF or Word):\n"
                f"👉 {resume_url}\n\n"
                f"Or you can simply attach and send your resume file directly here in this WhatsApp chat."
            )
            try:
                await send_whatsapp_text(to_phone=clean_phone, text=reply_msg, client_name=client_name)
                await record_chat_message(
                    phone=clean_phone, text=reply_msg, direction="outbound",
                    sender_type="system", sender_name="LEAMSS Assistant", status="sent"
                )
            except Exception as e_send:
                logger.warning("Could not dispatch resume upload link to +%s: %s", clean_phone, e_send)
            await CONVERSATIONS.update_one({"id": conv["id"]}, {"$unset": {"pending_flow": "", "pending_resume_url": "", "pending_selected_msg": ""}})
            return True
        elif is_no:
            reply_msg = (
                f"Thank you for letting us know, {client_name}! 🙏\n\n"
                f"If you would like to evaluate your Australia PR eligibility in the future, feel free to message us anytime. Have a wonderful day! — LEAMSS Team"
            )
            try:
                await send_whatsapp_text(to_phone=clean_phone, text=reply_msg, client_name=client_name)
                await record_chat_message(
                    phone=clean_phone, text=reply_msg, direction="outbound",
                    sender_type="system", sender_name="LEAMSS Assistant", status="sent"
                )
            except Exception as e_send:
                logger.warning("Could not dispatch polite thank you to +%s: %s", clean_phone, e_send)
            await CONVERSATIONS.update_one({"id": conv["id"]}, {"$unset": {"pending_flow": "", "pending_resume_url": "", "pending_selected_msg": ""}})
            return True

    elif flow in ("send_report", "send_not_eligible_report"):
        if is_yes:
            is_not_eligible = flow == "send_not_eligible_report" or conv.get("pending_is_not_eligible")
            custom_msg = conv.get("pending_selected_msg")
            report_url = conv.get("pending_report_url") or "https://leamss.com"
            points = conv.get("pending_points") or ("0" if is_not_eligible else "65+")
            occ = conv.get("pending_occ") or "Australia PR"

            from core.database import db
            api_base_origin = (
                os.environ.get("BACKEND_PUBLIC_URL")
                or os.environ.get("PUBLIC_API_URL")
                or os.environ.get("PUBLIC_BASE_URL")
                or os.environ.get("BACKEND_URL")
                or "https://api.leamss.com"
            ).strip().rstrip("/")
            if "localhost" in api_base_origin or "127.0.0.1" in api_base_origin:
                api_base_origin = "https://api.leamss.com"

            pdf_url = conv.get("pending_pdf_url")
            resume_url = conv.get("pending_resume_url")

            # Auto-resolve missing PDF / Resume from database records if not populated in pending
            if not pdf_url or not resume_url:
                phone_suffix = clean_phone[-10:] if len(clean_phone) >= 10 else clean_phone
                ass_doc = await db["assessments"].find_one({
                    "$or": [
                        {"client_phone": {"$regex": phone_suffix}},
                        {"recipient_phone": {"$regex": phone_suffix}},
                        {"phone": {"$regex": phone_suffix}},
                        {"id": conv.get("pending_assessment_id") or conv.get("assessment_id") or ""},
                    ]
                }, sort=[("created_at", -1)])
                if not ass_doc:
                    ass_doc = await db["pre_assessments"].find_one({
                        "$or": [
                            {"client_phone": {"$regex": phone_suffix}},
                            {"recipient_phone": {"$regex": phone_suffix}},
                            {"phone": {"$regex": phone_suffix}},
                            {"id": conv.get("pending_assessment_id") or conv.get("assessment_id") or ""},
                        ]
                    }, sort=[("created_at", -1)])

                if ass_doc:
                    stoken = ass_doc.get("share_token") or ass_doc.get("id")
                    if not pdf_url:
                        pdf_url = f"{api_base_origin}/api/sales/assessments/public/{stoken}/report.pdf"
                    if not resume_url:
                        resume_url = f"{api_base_origin}/api/sales/assessments/public/{stoken}/resume"
                    if not conv.get("pending_report_url") or conv.get("pending_report_url") == "https://leamss.com":
                        report_url = f"https://app.leamss.com/sales/report/{stoken}"
                    if not conv.get("pending_occ") and (ass_doc.get("occupation") or {}).get("title"):
                        occ = ass_doc["occupation"]["title"]
                    if not conv.get("pending_points") and ass_doc.get("best_total"):
                        points = str(ass_doc["best_total"])
                else:
                    row_doc = await db["bulk_assessment_rows"].find_one({
                        "$or": [
                            {"parsed.phone": {"$regex": phone_suffix}},
                            {"phone": {"$regex": phone_suffix}},
                            {"id": conv.get("pending_row_id") or conv.get("row_id") or ""},
                        ]
                    }, sort=[("created_at", -1)])
                    if row_doc:
                        rid = row_doc.get("id")
                        if not pdf_url:
                            pdf_url = f"{api_base_origin}/api/bulk-assessments/public/row/{rid}/report.pdf"
                        if not resume_url:
                            resume_url = f"{api_base_origin}/api/bulk-assessments/public/row/{rid}/resume"
                        if not conv.get("pending_report_url") or conv.get("pending_report_url") == "https://leamss.com":
                            report_url = f"https://app.leamss.com/sales/report/{rid}"

                if not is_not_eligible:
                    if not sla_url:
                        sla_url = f"{api_base_origin}/api/email-settings/asset/sla"
                    if not qr_url:
                        qr_url = f"{api_base_origin}/api/email-settings/asset/qr"

            if custom_msg and not any(kw in custom_msg for kw in ["Button:", "NAVRATRI", "Lucky Draw", "Book a consultation with", "Please reply YES", "reply YES"]):
                reply_msg = custom_msg
            elif is_not_eligible:
                reply_msg = (
                    f"📋 *Australia PR Pre-Assessment Outcome — NON-ELIGIBLE* ⚠️\n\n"
                    f"Hello *{client_name}*,\n\n"
                    f"Here is your official Pre-Assessment Evaluation Report and points breakdown:\n\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"📊 *ASSESSMENT SUMMARY*\n"
                    f"• 🎯 *Occupation:* {occ}\n"
                    f"• 📈 *Your Indicative Score:* *{points} Points*\n"
                    f"• 🏁 *Pass Mark:* 65 Points\n"
                    f"• 📑 *Current Status:* *NON-ELIGIBLE* (Points Below 65 Threshold)\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n\n"
                    f"📄 *ATTACHED DOCUMENTS*\n"
                    f"📎 *Official Pre-Assessment Report:* Detailed 23-page points evaluation attached.\n"
                    f"📎 *Candidate Resume:* Your assessed Resume / CV attached.\n\n"
                    f"💬 *Reply directly to this chat* if you have any questions."
                )
            else:
                reply_msg = (
                    f"Here is your Australia PR Pre-Assessment Report & Documents! 📄🎉\n\n"
                    f"📋 *Client:* {client_name}\n"
                    f"🏆 *Score:* {points}/65 Points (Eligible)\n"
                    f"💼 *Occupation:* {occ}\n\n"
                    f"📑 *Attached Documents:*\n"
                    f"1. 📄 Australia PR Pre-Assessment Report (23 Pages)\n"
                    f"2. 📑 Official Service Level Agreement (SLA)\n"
                    f"3. 💳 Official Payment QR & Banking Details\n"
                    f"4. 📄 Your Assessed Resume / CV\n\n"
                    f"🔗 *View your assessment online:*\n"
                    f"{report_url}\n\n"
                    f"Our Senior Migration Advisor is reviewing your file and will guide you on visa filing and state nominations. Feel free to reply here if you have any questions!"
                )
            try:
                await send_whatsapp_text(to_phone=clean_phone, text=reply_msg, client_name=client_name)
                await record_chat_message(
                    phone=clean_phone, text=reply_msg, direction="outbound",
                    sender_type="system", sender_name="LEAMSS Assistant", status="sent"
                )
            except Exception as e_send:
                logger.warning("Could not dispatch report breakdown to +%s: %s", clean_phone, e_send)

            import asyncio
            # 1. Report PDF
            if pdf_url:
                try:
                    await asyncio.sleep(0.5)
                    pdf_res = await send_whatsapp_document_by_url(
                        to_phone=clean_phone,
                        document_url=pdf_url,
                        filename=f"Assessment_Report_{re.sub(r'[^A-Za-z0-9_-]', '_', client_name)}.pdf",
                        caption=f"📄 Official Pre-Assessment Report — {client_name}"
                    )
                    logger.info("Report PDF dispatched to +%s: %s", clean_phone, pdf_res)
                    await record_chat_message(
                        phone=clean_phone,
                        text=f"📄 Official Pre-Assessment Report PDF sent ({pdf_url})",
                        direction="outbound",
                        sender_type="system",
                        sender_name="LEAMSS Assistant",
                        status="sent",
                        media_url=pdf_url,
                    )
                except Exception as e_pdf:
                    logger.error("Could not dispatch report PDF attachment to +%s: %s", clean_phone, e_pdf)

            # 2. SLA PDF
            sla_url = conv.get("pending_sla_url")
            if sla_url:
                try:
                    await asyncio.sleep(0.5)
                    await send_whatsapp_document_by_url(
                        to_phone=clean_phone,
                        document_url=sla_url,
                        filename="LEAMSS-Service-Level-Agreement.pdf",
                        caption="📑 Official Service Level Agreement (SLA) — LEAMSS"
                    )
                    await record_chat_message(
                        phone=clean_phone,
                        text=f"📑 Service Level Agreement (SLA) sent ({sla_url})",
                        direction="outbound",
                        sender_type="system",
                        sender_name="LEAMSS Assistant",
                        status="sent",
                        media_url=sla_url,
                    )
                except Exception as e_sla:
                    logger.error("Could not dispatch SLA document attachment to +%s: %s", clean_phone, e_sla)

            # 3. Payment QR Image
            qr_url = conv.get("pending_qr_url")
            if qr_url:
                try:
                    await asyncio.sleep(0.5)
                    await send_whatsapp_image_by_url(
                        to_phone=clean_phone,
                        image_url=qr_url,
                        caption="💳 LEAMSS Official Payment QR & Banking Details"
                    )
                    await record_chat_message(
                        phone=clean_phone,
                        text=f"💳 Official Payment QR sent ({qr_url})",
                        direction="outbound",
                        sender_type="system",
                        sender_name="LEAMSS Assistant",
                        status="sent",
                        media_url=qr_url,
                    )
                except Exception as e_qr:
                    logger.error("Could not dispatch QR image attachment to +%s: %s", clean_phone, e_qr)

            # 4. Candidate Resume Document
            if resume_url:
                try:
                    await asyncio.sleep(0.5)
                    res_res = await send_whatsapp_document_by_url(
                        to_phone=clean_phone,
                        document_url=resume_url,
                        filename=f"Resume_{re.sub(r'[^A-Za-z0-9_-]', '_', client_name)}.pdf",
                        caption=f"📄 Candidate Resume — {client_name}"
                    )
                    logger.info("Resume document dispatched to +%s: %s", clean_phone, res_res)
                    await record_chat_message(
                        phone=clean_phone,
                        text=f"📄 Candidate Resume sent ({resume_url})",
                        direction="outbound",
                        sender_type="system",
                        sender_name="LEAMSS Assistant",
                        status="sent",
                        media_url=resume_url,
                    )
                except Exception as e_res:
                    logger.error("Could not dispatch resume attachment to +%s: %s", clean_phone, e_res)

            await CONVERSATIONS.update_one({"id": conv["id"]}, {"$unset": {
                "pending_flow": "", "pending_report_url": "", "pending_pdf_url": "",
                "pending_sla_url": "", "pending_qr_url": "", "pending_resume_url": "",
                "pending_selected_msg": "", "pending_points": "", "pending_occ": "",
                "pending_assessment_id": "", "pending_share_token": "", "pending_row_id": ""
            }})
            return True
        elif is_no:
            reply_msg = (
                f"Thank you for your response, {client_name}! 🙏\n\n"
                f"If you need any guidance regarding Australian immigration, points assessment, or visa pathways later, our team is always here to assist. Wishing you all the best! — LEAMSS Team"
            )
            try:
                await send_whatsapp_text(to_phone=clean_phone, text=reply_msg, client_name=client_name)
                await record_chat_message(
                    phone=clean_phone, text=reply_msg, direction="outbound",
                    sender_type="system", sender_name="LEAMSS Assistant", status="sent"
                )
            except Exception as e_send:
                logger.warning("Could not dispatch thank you to +%s: %s", clean_phone, e_send)
            await CONVERSATIONS.update_one({"id": conv["id"]}, {"$unset": {
                "pending_flow": "", "pending_report_url": "", "pending_pdf_url": "",
                "pending_sla_url": "", "pending_qr_url": "", "pending_resume_url": "",
                "pending_selected_msg": "", "pending_points": "", "pending_occ": ""
            }})
            return True

    return False


# ── Conversation Management Endpoints ────────────────────────────────────────

@router.get("/conversations")
async def list_conversations(
    search: Optional[str] = None,
    assigned_to: Optional[str] = None,
    status: Optional[str] = None,
    tab: Optional[str] = "all",  # "all", "mine", "unassigned"
    skip: int = 0,
    limit: int = 100,
    current_user: dict = Depends(get_current_user),
):
    """List WhatsApp conversations with flexible search, tab, and assignment filters."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized to access WhatsApp Inbox")

    user_id = current_user.get("id")
    user_role = (current_user.get("rbac_role") or current_user.get("role") or "").lower()
    is_admin = _is_admin(current_user)

    query: Dict[str, Any] = {}

    is_partner = not is_admin and user_role == "partner"

    if is_partner:
        # Partner must ONLY see conversations assigned to them
        if tab == "unassigned":
            query["id"] = "__none__"
        else:
            query["$or"] = [{"assigned_to": user_id}, {"partner_id": user_id}]
    else:
        # Tab logic for Admin / Staff
        if tab == "mine":
            query["assigned_to"] = user_id
        elif tab == "unassigned":
            query["$or"] = [{"assigned_to": None}, {"assigned_to": ""}, {"assigned_to": {"$exists": False}}]
        else:
            if assigned_to == "unassigned":
                query["$or"] = [{"assigned_to": None}, {"assigned_to": ""}, {"assigned_to": {"$exists": False}}]
            elif assigned_to and assigned_to != "all":
                query["assigned_to"] = assigned_to

    # Status filter
    if status and status != "all":
        query["status"] = status

    # Text Search filter
    if search and search.strip():
        term = re.escape(search.strip())
        rgx = {"$regex": term, "$options": "i"}
        search_filter = {"$or": [{"client_name": rgx}, {"phone": rgx}, {"last_message": rgx}, {"client_email": rgx}]}
        if "$or" in query:
            query = {"$and": [query, search_filter]}
        else:
            query.update(search_filter)

    cursor = CONVERSATIONS.find(query).sort("last_message_at", -1).skip(skip).limit(limit)
    items = []
    seen_phones = set()
    async for doc in cursor:
        p_raw = doc.get("phone")
        p_norm = normalize_phone_number(p_raw) or p_raw
        if p_norm and p_norm in seen_phones:
            continue
        if p_norm:
            seen_phones.add(p_norm)
        items.append(_clean_doc(doc))

    # Calculate global counters
    if is_partner:
        partner_filter = {"$or": [{"assigned_to": user_id}, {"partner_id": user_id}]} if user_id else {"id": "__none__"}
        total_mine = await CONVERSATIONS.count_documents(partner_filter)
        total_all = total_mine
        total_open = await CONVERSATIONS.count_documents({"status": "open", **partner_filter})
        total_unassigned = 0
    else:
        total_all = len(items) if search else await CONVERSATIONS.count_documents({})
        total_open = await CONVERSATIONS.count_documents({"status": "open"})
        total_unassigned = await CONVERSATIONS.count_documents({
            "$or": [{"assigned_to": None}, {"assigned_to": ""}, {"assigned_to": {"$exists": False}}]
        })
        total_mine = await CONVERSATIONS.count_documents({"assigned_to": user_id}) if user_id else 0

    return {
        "conversations": items,
        "count": len(items),
        "stats": {
            "total_all": total_all,
            "total_open": total_open,
            "total_unassigned": total_unassigned,
            "total_mine": total_mine,
        },
    }


@router.get("/conversations/{conv_id}")
async def get_conversation(
    conv_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Retrieve full details for a single WhatsApp conversation."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    conv = await CONVERSATIONS.find_one({"id": conv_id})
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if not _can_access_conv(conv, current_user):
        raise HTTPException(status_code=403, detail="Not authorized to access this conversation")

    conv_clean = _clean_doc(conv)

    # Attach linked assessment details if available
    assessment_data = None
    if conv.get("assessment_id"):
        ass = await ASSESSMENTS.find_one({"id": conv["assessment_id"]})
        if ass:
            assessment_data = {
                "id": ass.get("id"),
                "client_name": ass.get("client_name"),
                "best_country_code": ass.get("best_country_code"),
                "best_total": ass.get("best_total"),
                "occupation": ass.get("occupation"),
                "status": ass.get("status"),
                "share_token": ass.get("share_token"),
            }
    elif conv.get("phone"):
        ass = await ASSESSMENTS.find_one({
            "$or": [{"client_phone": conv["phone"]}, {"whatsapp_to": conv["phone"]}, {"phone": conv["phone"]}]
        })
        if ass:
            assessment_data = {
                "id": ass.get("id"),
                "client_name": ass.get("client_name"),
                "best_country_code": ass.get("best_country_code"),
                "best_total": ass.get("best_total"),
                "occupation": ass.get("occupation"),
                "status": ass.get("status"),
                "share_token": ass.get("share_token"),
            }

    conv_clean["linked_assessment"] = assessment_data
    return conv_clean


@router.get("/conversations/{conv_id}/messages")
async def get_conversation_messages(
    conv_id: str,
    limit: int = 150,
    current_user: dict = Depends(get_current_user),
):
    """Fetch message history for a conversation and clear unread count."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    conv = await CONVERSATIONS.find_one({"id": conv_id})
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if not _can_access_conv(conv, current_user):
        raise HTTPException(status_code=403, detail="Not authorized to access this conversation")

    phone = conv.get("phone")
    clean_p = normalize_phone_number(phone) if phone else None
    raw_p = phone.replace("+", "").strip() if phone else None

    query_or: List[Dict[str, Any]] = [{"conversation_id": conv_id}]
    phone_filter: List[Dict[str, Any]] = []
    if phone:
        phone_filter.append({"phone": phone})
        phone_filter.append({"phone": f"+{phone.lstrip('+')}"})
        phone_filter.append({"phone": phone.lstrip("+")})
    if clean_p and clean_p != phone:
        phone_filter.append({"phone": clean_p})
        phone_filter.append({"phone": f"+{clean_p}"})
        if len(clean_p) > 10 and clean_p.startswith("91"):
            phone_filter.append({"phone": clean_p[2:]})
            phone_filter.append({"phone": f"+91{clean_p[2:]}"})

    if phone_filter:
        query_or.extend(phone_filter)
        matching_convs = await CONVERSATIONS.find({"$or": phone_filter}, {"id": 1}).to_list(100)
        for mc in matching_convs:
            if mc.get("id"):
                query_or.append({"conversation_id": mc["id"]})

    cursor = MESSAGES.find({"$or": query_or}).sort("created_at", 1).limit(limit)
    messages = []
    seen_ids = set()
    async for m in cursor:
        doc = _clean_doc(m)
        m_id = doc.get("id") or str(doc.get("_id", ""))
        if m_id and m_id not in seen_ids:
            seen_ids.add(m_id)
            messages.append(doc)

    # If no messages in MESSAGES collection yet, but conv has last_message, synthesize/backfill it
    if not messages and conv.get("last_message"):
        dir_val = conv.get("last_message_direction", "inbound")
        synth_msg = {
            "id": str(uuid.uuid4()),
            "conversation_id": conv_id,
            "phone": clean_p or phone,
            "direction": dir_val,
            "sender_type": "client" if dir_val == "inbound" else "staff",
            "sender_name": conv.get("client_name") if dir_val == "inbound" else "Staff",
            "body": conv.get("last_message"),
            "status": "received" if dir_val == "inbound" else "sent",
            "created_at": conv.get("last_message_at") or conv.get("created_at") or datetime.now(timezone.utc),
        }
        await MESSAGES.insert_one(synth_msg)
        messages.append(_clean_doc(synth_msg))

    # Clear unread count when messages are viewed
    if conv.get("unread_count", 0) > 0:
        await CONVERSATIONS.update_one({"id": conv_id}, {"$set": {"unread_count": 0}})

    return {
        "conversation_id": conv_id,
        "messages": messages,
    }


@router.post("/conversations/{conv_id}/send")
async def send_chat_message(
    conv_id: str,
    req: SendMessageRequest,
    current_user: dict = Depends(get_current_user),
):
    """Send an outbound WhatsApp message in this conversation and log to thread."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    conv = await CONVERSATIONS.find_one({"id": conv_id})
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if not _can_access_conv(conv, current_user):
        raise HTTPException(status_code=403, detail="Not authorized to send messages to this conversation")

    phone = conv.get("phone")
    if not phone:
        raise HTTPException(status_code=400, detail="Conversation has no valid phone number")

    text_to_send = req.text.strip()
    if not text_to_send:
        raise HTTPException(status_code=400, detail="Message text cannot be empty")

    sender_name = current_user.get("name") or current_user.get("email") or "Staff"
    sender_id = current_user.get("id")

    api_base_origin = (
        os.environ.get("BACKEND_PUBLIC_URL")
        or os.environ.get("PUBLIC_API_URL")
        or "https://api.leamss.com"
    ).strip().rstrip("/")
    if "localhost" in api_base_origin or "127.0.0.1" in api_base_origin:
        api_base_origin = "https://api.leamss.com"

    media_url_to_send = req.media_url
    media_fname = req.media_filename

    # If QR attachment is requested
    if req.attach_qr and not media_url_to_send:
        media_url_to_send = f"{api_base_origin}/api/email-settings/asset/qr.png"
        media_fname = "LEAMSS-Payment-QR.png"

    # Check WhatsApp API configuration
    cfg = await get_whatsapp_config()
    send_status = "sent"
    api_error = None

    if cfg.get("is_configured"):
        try:
            await send_whatsapp_text(
                to_phone=phone,
                text=text_to_send,
                media_url=media_url_to_send,
                client_name=conv.get("client_name"),
            )
            # For Meta Cloud API fallback, if media_url was provided, also ensure image dispatch
            if req.attach_qr and not (cfg.get("provider") == "twilio" or cfg.get("is_twilio")):
                try:
                    from core.whatsapp_service import send_whatsapp_image_by_url
                    await send_whatsapp_image_by_url(
                        to_phone=phone,
                        image_url=media_url_to_send,
                        caption="💳 LEAMSS Official Payment QR & Banking Details",
                    )
                except Exception as qr_err:
                    logger.warning("Secondary Meta QR send: %s", qr_err)

            send_status = "sent"
        except Exception as exc:
            logger.warning("Live WhatsApp send encountered error: %s (recording message to chat thread)", exc)
            api_error = str(exc)
            send_status = "failed"
    else:
        send_status = "simulated"

    # Save to database
    msg = await record_chat_message(
        phone=phone,
        text=text_to_send,
        direction="outbound",
        sender_type="staff",
        sender_id=sender_id,
        sender_name=sender_name,
        client_name=conv.get("client_name"),
        client_email=conv.get("client_email"),
        assessment_id=conv.get("assessment_id"),
        status=send_status,
        media_url=media_url_to_send,
        media_filename=media_fname,
    )

    return {
        "success": send_status in ("sent", "simulated"),
        "message": _clean_doc(msg),
        "api_error": api_error,
        "is_simulated": send_status == "simulated",
    }


@router.post("/conversations/{conv_id}/assign")
async def assign_conversation(
    conv_id: str,
    req: AssignChatRequest,
    current_user: dict = Depends(get_current_user),
):
    """Admin or Team Lead assigns a conversation to a specific partner/agent."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    conv = await CONVERSATIONS.find_one({"id": conv_id})
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    assigned_by_name = current_user.get("name") or current_user.get("email") or "Admin"
    now = datetime.now(timezone.utc)

    assigned_to = req.user_id
    assigned_to_name = req.user_name

    # If user_id provided without name, lookup in DB
    if assigned_to and not assigned_to_name:
        target_user = await USERS.find_one({"id": assigned_to})
        if target_user:
            assigned_to_name = target_user.get("name") or target_user.get("email")

    await CONVERSATIONS.update_one(
        {"id": conv_id},
        {
            "$set": {
                "assigned_to": assigned_to,
                "assigned_to_name": assigned_to_name if assigned_to else None,
                "assigned_by": assigned_by_name if assigned_to else None,
                "assigned_at": now if assigned_to else None,
                "updated_at": now,
            }
        },
    )

    # Add audit note
    action_text = f"Assigned to {assigned_to_name} by {assigned_by_name}" if assigned_to else f"Unassigned by {assigned_by_name}"
    note_id = str(uuid.uuid4())
    note_doc = {
        "id": note_id,
        "author_name": assigned_by_name,
        "text": f"📋 [System Note] {action_text}",
        "created_at": now.isoformat(),
    }
    await CONVERSATIONS.update_one({"id": conv_id}, {"$push": {"notes": note_doc}})

    return {
        "success": True,
        "assigned_to": assigned_to,
        "assigned_to_name": assigned_to_name,
        "note": note_doc,
    }


@router.post("/conversations/{conv_id}/status")
async def update_conversation_status(
    conv_id: str,
    req: UpdateStatusRequest,
    current_user: dict = Depends(get_current_user),
):
    """Update conversation status: open, in_progress, qualified, closed."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    conv = await CONVERSATIONS.find_one({"id": conv_id})
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if not _can_access_conv(conv, current_user):
        raise HTTPException(status_code=403, detail="Not authorized to modify this conversation")

    valid_statuses = {"open", "in_progress", "qualified", "closed"}
    if req.status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of: {valid_statuses}")

    now = datetime.now(timezone.utc)
    res = await CONVERSATIONS.update_one(
        {"id": conv_id},
        {"$set": {"status": req.status, "updated_at": now}}
    )

    return {"success": True, "status": req.status}


@router.post("/conversations/{conv_id}/notes")
async def add_internal_note(
    conv_id: str,
    req: AddNoteRequest,
    current_user: dict = Depends(get_current_user),
):
    """Add a private staff/partner internal note to a WhatsApp conversation."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    conv = await CONVERSATIONS.find_one({"id": conv_id})
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if not _can_access_conv(conv, current_user):
        raise HTTPException(status_code=403, detail="Not authorized to add notes to this conversation")

    if not req.text.strip():
        raise HTTPException(status_code=400, detail="Note text cannot be empty")

    author = current_user.get("name") or current_user.get("email") or "Staff"
    now = datetime.now(timezone.utc)
    note_id = str(uuid.uuid4())

    note_doc = {
        "id": note_id,
        "author_name": author,
        "author_id": current_user.get("id"),
        "text": req.text.strip(),
        "created_at": now.isoformat(),
    }

    res = await CONVERSATIONS.update_one(
        {"id": conv_id},
        {"$push": {"notes": note_doc}, "$set": {"updated_at": now}}
    )
    if res.matched_count == 0:
        raise HTTPException(status_code=404, detail="Conversation not found")

    return {"success": True, "note": note_doc}


@router.post("/conversations/create-or-get")
async def create_or_get_conversation(
    req: CreateConversationRequest,
    current_user: dict = Depends(get_current_user),
):
    """Find existing or start a new WhatsApp conversation thread for a phone number."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    clean_phone = normalize_phone_number(req.phone)
    if not clean_phone:
        raise HTTPException(status_code=400, detail="Invalid phone number format")

    conv = await CONVERSATIONS.find_one({"phone": clean_phone})
    if conv:
        return {"conversation": _clean_doc(conv), "is_new": False}

    now = datetime.now(timezone.utc)
    conv_id = str(uuid.uuid4())
    conv = {
        "id": conv_id,
        "phone": clean_phone,
        "client_name": req.client_name or "Applicant",
        "client_email": req.client_email,
        "assessment_id": req.assessment_id,
        "assigned_to": current_user.get("id") if not _is_admin(current_user) else None,
        "assigned_to_name": current_user.get("name") if not _is_admin(current_user) else None,
        "assigned_by": current_user.get("name") if not _is_admin(current_user) else None,
        "assigned_at": now if not _is_admin(current_user) else None,
        "status": "open",
        "last_message": req.initial_message or "Conversation started",
        "last_message_at": now,
        "last_message_direction": "outbound",
        "unread_count": 0,
        "tags": [],
        "notes": [],
        "created_at": now,
        "updated_at": now,
    }
    await CONVERSATIONS.insert_one(conv)

    if req.initial_message:
        await record_chat_message(
            phone=clean_phone,
            text=req.initial_message,
            direction="outbound",
            sender_type="staff",
            sender_id=current_user.get("id"),
            sender_name=current_user.get("name"),
            client_name=req.client_name,
            client_email=req.client_email,
            assessment_id=req.assessment_id,
            status="sent",
        )

    return {"conversation": _clean_doc(conv), "is_new": True}


# ── Bulk WhatsApp Marketing Broadcast Endpoints ───────────────────────────────

@router.post("/broadcast")
async def broadcast_whatsapp_campaign(
    req: BroadcastRequest,
    current_user: dict = Depends(get_current_user),
):
    """Send bulk WhatsApp marketing broadcast to a list of numbers."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized to send broadcasts")

    if not req.recipients:
        raise HTTPException(status_code=400, detail="Recipients list cannot be empty")

    base_message = req.message.strip()
    if not base_message and not req.content_sid:
        raise HTTPException(status_code=400, detail="Broadcast message text cannot be empty")

    broadcast_id = str(uuid.uuid4())
    sender_name = current_user.get("name") or current_user.get("email") or "LEAMSS Marketing"
    sender_id = current_user.get("id")
    now = datetime.now(timezone.utc)

    results = []
    sent_count = 0
    failed_count = 0

    cfg = await get_whatsapp_config()

    for item in req.recipients:
        raw_phone = item.phone
        clean_phone = normalize_phone_number(raw_phone)
        client_name = item.name or "Client"

        if not clean_phone:
            results.append({
                "phone": raw_phone,
                "name": client_name,
                "status": "failed",
                "error": "Invalid phone number format",
            })
            failed_count += 1
            continue

        # Personalize text template variables if present
        personalized_text = base_message.replace("{{client_name}}", client_name).replace("{{name}}", client_name)

        send_status = "sent"
        err_msg = None

        if cfg.get("is_configured"):
            try:
                await send_whatsapp_text(
                    to_phone=clean_phone,
                    text=personalized_text,
                    media_url=req.media_url,
                    content_sid=req.content_sid,
                    content_variables=req.content_variables,
                    client_name=client_name,
                )
                sent_count += 1
            except Exception as exc:
                logger.warning("Broadcast send failed for +%s: %s", clean_phone, exc)
                send_status = "failed"
                err_msg = str(exc)
                failed_count += 1
        else:
            send_status = "simulated"
            sent_count += 1

        # Record to conversation and messages history
        try:
            await record_chat_message(
                phone=clean_phone,
                text=personalized_text,
                direction="outbound",
                sender_type="staff",
                sender_id=sender_id,
                sender_name=sender_name,
                client_name=client_name,
                client_email=item.email,
                status=send_status,
                media_url=req.media_url,
                media_filename=req.media_filename,
            )
        except Exception as e_rec:
            logger.error("Error logging broadcast chat message: %s", e_rec)

        results.append({
            "phone": clean_phone,
            "name": client_name,
            "status": send_status,
            "error": err_msg,
        })

        # Non-blocking pacing between broadcasts
        await asyncio.sleep(0.1)

    # Save campaign log in DB
    campaign_doc = {
        "id": broadcast_id,
        "campaign_name": req.campaign_name or "WhatsApp Marketing Broadcast",
        "message": base_message,
        "media_url": req.media_url,
        "total_recipients": len(req.recipients),
        "sent_count": sent_count,
        "failed_count": failed_count,
        "created_by": sender_id,
        "created_by_name": sender_name,
        "created_at": now.isoformat(),
        "results": results,
    }
    await BROADCASTS.insert_one(campaign_doc)

    return {
        "success": True,
        "broadcast_id": broadcast_id,
        "total": len(req.recipients),
        "sent": sent_count,
        "failed": failed_count,
        "results": results,
    }


@router.get("/broadcasts")
async def list_broadcast_campaigns(
    skip: int = 0,
    limit: int = 50,
    current_user: dict = Depends(get_current_user),
):
    """List historical WhatsApp marketing broadcasts."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    cursor = BROADCASTS.find({}).sort("created_at", -1).skip(skip).limit(limit)
    items = []
    async for doc in cursor:
        items.append(_clean_doc(doc))
    return {"campaigns": items, "count": len(items)}


# ── Metadata & Directory Endpoints ───────────────────────────────────────────

@router.get("/assignable-users")
async def list_assignable_users(current_user: dict = Depends(get_current_user)):
    """List staff and partners eligible to be assigned WhatsApp conversations."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    cursor = USERS.find(
        {
            "$or": [
                {"role": {"$in": ["admin", "admin_owner", "partner", "sales_executive", "case_manager"]}},
                {"rbac_role": {"$in": ["admin", "admin_owner", "partner", "sales_executive", "sr_sales_executive", "sales_manager", "sales_head", "case_manager"]}},
            ]
        },
        {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "rbac_role": 1, "status": 1}
    )
    users = []
    async for u in cursor:
        users.append(u)

    return {"users": users}


DEFAULT_CANNED_TEMPLATES = [
    {
        "id": "tpl-welcome-intro",
        "name": "👋 Welcome & Initial Consultation",
        "category": "greeting",
        "body": "Hello {{client_name}}, thank you for connecting with LEAMSS Overseas Careers & Immigration Consultancy. We have received your inquiry and our senior consultant is ready to assist you with global migration opportunities. How can we help you today?",
    },
    {
        "id": "tpl-eligibility-report",
        "name": "📊 Share Eligibility Assessment Link",
        "category": "assessment",
        "body": "Hello {{client_name}}, we evaluated your migration profile. You can check your eligibility score, CRS calculator breakdown, and recommended visa streams here: {{assessment_link}}",
    },
    {
        "id": "tpl-document-request",
        "name": "📑 Document & Resume Request",
        "category": "follow_up",
        "body": "Hi {{client_name}}, to proceed with your eligibility verification and file preparation, please share your updated CV/Resume and educational documents with us here on WhatsApp.",
    },
    {
        "id": "tpl-slot-booking",
        "name": "📅 Consultation Slot Booking",
        "category": "scheduling",
        "body": "Hello {{client_name}}, we would like to schedule a dedicated 1-on-1 migration consultation for you with our senior advisor. Please let us know your preferred date and time slot.",
    },
    {
        "id": "tpl-thank-you",
        "name": "🙏 Thank You & Next Steps",
        "category": "closing",
        "body": "Thank you {{client_name}} for speaking with the LEAMSS team today! We are following up on your application and will share the next milestone details shortly.",
    },
]


@router.get("/canned-templates")
async def list_canned_templates(current_user: dict = Depends(get_current_user)):
    """Fetch saved templates from whatsapp_templates collection for one-click chat insertion."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    cursor = TEMPLATES.find({}).sort("name", 1)
    templates = []
    async for doc in cursor:
        templates.append(_clean_doc(doc))

    if not templates:
        templates = DEFAULT_CANNED_TEMPLATES

    return {"templates": templates}


# ── Webhook Handling (Twilio & Meta) ─────────────────────────────────────────

@router.get("/webhook")
async def webhook_verify(
    request: Request,
):
    """Webhook verification for Meta / health check."""
    params = dict(request.query_params)
    mode = params.get("hub.mode")
    token = params.get("hub.verify_token")
    challenge = params.get("hub.challenge")

    expected_token = os.environ.get("WHATSAPP_WEBHOOK_VERIFY_TOKEN") or "leamss_whatsapp_verify_token_2026"

    if mode == "subscribe" and token == expected_token:
        logger.info("WhatsApp Webhook challenge successfully verified!")
        return Response(content=challenge, media_type="text/plain")

    return {"status": "ok", "service": "LEAMSS WhatsApp Webhook Receiver"}


@router.post("/webhook")
@router.post("/twilio-webhook")
async def unified_whatsapp_webhook(request: Request):
    """Unified WhatsApp Webhook Receiver for incoming Twilio & Meta messages."""
    content_type = request.headers.get("content-type", "").lower()

    # ── 1. Twilio Webhook (application/x-www-form-urlencoded or multipart) ───
    if "form" in content_type or "urlencoded" in content_type:
        try:
            form_data = await request.form()
            from_phone_raw = form_data.get("From") or ""
            body_text = (form_data.get("Body") or "").strip()
            profile_name = form_data.get("ProfileName") or "WhatsApp User"
            msg_sid = form_data.get("MessageSid") or form_data.get("SmsSid")
            msg_status = form_data.get("MessageStatus") or form_data.get("SmsStatus") or "received"
            num_media = int(form_data.get("NumMedia") or 0)
            media_url = form_data.get("MediaUrl0") if num_media > 0 else None

            logger.info("Twilio WhatsApp Webhook received from %s (SID: %s): %s", from_phone_raw, msg_sid, body_text)

            clean_phone = normalize_phone_number(from_phone_raw)
            if clean_phone and (body_text or media_url):
                # Check if first contact or new session (>24h since last inbound)
                conv = await CONVERSATIONS.find_one({"phone": clean_phone})
                is_first_contact = False
                now_dt = datetime.now(timezone.utc)
                if not conv or not conv.get("last_inbound_at"):
                    is_first_contact = True
                else:
                    last_inb = conv.get("last_inbound_at")
                    if isinstance(last_inb, str):
                        try:
                            last_inb = datetime.fromisoformat(last_inb)
                        except Exception:
                            pass
                    if isinstance(last_inb, datetime):
                        if last_inb.tzinfo is None:
                            last_inb = last_inb.replace(tzinfo=timezone.utc)
                        if (now_dt - last_inb).total_seconds() > 24 * 3600:
                            is_first_contact = True

                await record_chat_message(
                    phone=clean_phone,
                    text=body_text or "[Media Attachment]",
                    direction="inbound",
                    sender_type="client",
                    sender_name=profile_name,
                    client_name=profile_name,
                    status="received",
                    media_url=str(media_url) if media_url else None,
                )

                # 1. Handle interactive flow reply (Resume request or Pre-assessment report)
                flow_handled = await handle_inbound_flow_response(clean_phone, body_text, profile_name)

                # 2. Send automated Thank You / Welcome greeting on first inbound contact if not flow_handled
                if not flow_handled and is_first_contact:
                    greeting_name = profile_name if profile_name and profile_name != "WhatsApp User" else "there"
                    welcome_reply = (
                        f"Hello {greeting_name}! 👋\n\n"
                        "Thank you for contacting *LEAMSS Overseas Careers & Immigration*! 🌍\n\n"
                        "We have received your message. Our expert migration consultant is reviewing your query and will connect with you shortly.\n\n"
                        "In the meantime, feel free to reply with your target country and qualification."
                    )
                    try:
                        await send_whatsapp_text(
                            to_phone=clean_phone,
                            text=welcome_reply,
                        )
                        await record_chat_message(
                            phone=clean_phone,
                            text=welcome_reply,
                            direction="outbound",
                            sender_type="system",
                            sender_name="LEAMSS Assistant",
                            status="sent",
                        )
                    except Exception as e_send:
                        logger.warning("Could not dispatch automated welcome to +%s: %s", clean_phone, e_send)

            # Return standard empty TwiML response
            twiml_resp = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
            return Response(content=twiml_resp, media_type="application/xml")
        except Exception as exc:
            logger.error("Error processing Twilio WhatsApp webhook: %s", exc)
            return Response(content='<?xml version="1.0" encoding="UTF-8"?><Response></Response>', media_type="application/xml")

    # ── 2. Meta JSON Webhook (Fallback) ──────────────────────────────────────
    try:
        body = await request.json()
    except Exception:
        return {"status": "ignored_non_json"}

    logger.info("WhatsApp JSON Webhook payload received: %s", body)

    entries = body.get("entry") or []
    for entry in entries:
        changes = entry.get("changes") or []
        for change in changes:
            value = change.get("value") or {}
            messages = value.get("messages") or []
            contacts = value.get("contacts") or []

            name_map = {}
            for c in contacts:
                wa_id = c.get("wa_id")
                profile_name = (c.get("profile") or {}).get("name")
                if wa_id and profile_name:
                    name_map[wa_id] = profile_name

            for msg in messages:
                from_phone = msg.get("from")
                msg_type = msg.get("type")
                msg_text = ""
                media_url = None
                media_filename = None

                if msg_type == "text":
                    msg_text = (msg.get("text") or {}).get("body", "")
                elif msg_type == "button":
                    msg_text = (msg.get("button") or {}).get("text", "")
                elif msg_type == "interactive":
                    interactive = msg.get("interactive") or {}
                    btn_reply = interactive.get("button_reply") or {}
                    list_reply = interactive.get("list_reply") or {}
                    msg_text = btn_reply.get("title") or list_reply.get("title") or "Interactive Response"
                elif msg_type in ("image", "document", "audio", "video"):
                    doc_obj = msg.get(msg_type) or {}
                    msg_text = doc_obj.get("caption") or f"[{msg_type.capitalize()} Attachment]"
                    media_filename = doc_obj.get("filename")

                if from_phone and msg_text:
                    client_name = name_map.get(from_phone) or "WhatsApp User"
                    try:
                        await record_chat_message(
                            phone=from_phone,
                            text=msg_text,
                            direction="inbound",
                            sender_type="client",
                            sender_name=client_name,
                            client_name=client_name,
                            status="received",
                            media_url=media_url,
                            media_filename=media_filename,
                        )
                        clean_wa_phone = normalize_phone_number(from_phone)
                        if clean_wa_phone:
                            await handle_inbound_flow_response(clean_wa_phone, msg_text, client_name)
                    except Exception as e:
                        logger.error("Error recording inbound WhatsApp message: %s", e)

            # Handle status delivery receipts
            statuses = value.get("statuses") or []
            for st in statuses:
                st_id = st.get("id")
                st_status = st.get("status")
                if st_id and st_status:
                    await MESSAGES.update_many(
                        {"meta_message_id": st_id},
                        {"$set": {"status": st_status}}
                    )

    return {"status": "processed"}


# ── Inbound Testing Simulator ────────────────────────────────────────────────

@router.post("/simulate-inbound")
async def simulate_inbound_message(
    req: SimulateInboundRequest,
    current_user: dict = Depends(get_current_user),
):
    """Test Tool: Simulate an incoming WhatsApp reply from a client for testing."""
    if not _has_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    clean_phone = normalize_phone_number(req.phone)
    if not clean_phone:
        raise HTTPException(status_code=400, detail="Invalid phone number")

    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    msg = await record_chat_message(
        phone=clean_phone,
        text=text,
        direction="inbound",
        sender_type="client",
        sender_name=req.client_name or "Applicant",
        client_name=req.client_name,
        status="received",
    )

    flow_handled = await handle_inbound_flow_response(
        clean_phone,
        text,
        req.client_name or "Applicant"
    )

    return {
        "success": True,
        "simulated": True,
        "flow_handled": flow_handled,
        "message": _clean_doc(msg),
    }

