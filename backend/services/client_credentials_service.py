"""Client Credentials Provisioning & Email Notification Service.

Whenever a Partner, Salesperson, or Admin creates a new client profile, this service
automatically provisions their client portal login account and sends their login
credentials (login ID and password / portal access link) to their registered email address.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import string
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from core.auth import get_password_hash, verify_password
from core.database import db, users_col
from core.email_service import send_email
from core.mail_dispatch import dispatch_email

logger = logging.getLogger(__name__)

MINI_PORTAL_COLL = "client_mini_portals"
DEFAULT_FRONTEND_URL = (
    os.environ.get("FRONTEND_URL")
    or os.environ.get("REACT_APP_FRONTEND_URL")
    or ("https://app.leamss.com" if "leamss.com" in (os.environ.get("REACT_APP_BACKEND_URL") or "") else "http://localhost:3000")
).rstrip("/")


def _resolve_frontend_url(frontend_base_url: Optional[str] = None) -> str:
    """Resolve the public web frontend base URL without falling back to api.* or localhost in prod."""
    candidate = (frontend_base_url or "").strip().rstrip("/")
    if candidate.startswith(("http://", "https://")):
        if "api.leamss.com" in candidate:
            return "https://app.leamss.com"
        return candidate
    env_url = (os.environ.get("FRONTEND_URL") or os.environ.get("REACT_APP_FRONTEND_URL") or "").strip().rstrip("/")
    if env_url.startswith(("http://", "https://")) and "api.leamss.com" not in env_url:
        return env_url
    return DEFAULT_FRONTEND_URL


async def _dispatch_email_reliable(
    *,
    to_email: str,
    subject: str,
    body_html: str,
    user_id: Optional[str],
    sender_name: str,
    sender_email: str,
) -> Dict[str, Any]:
    """Dispatch email via mail_dispatch (personal/company SMTP or Resend) with gmail_dwd fallback."""
    import re
    email_status = "failed"
    email_provider = "smtp"
    email_error = None
    email_info = None

    try:
        dispatch_res = await dispatch_email(
            to_email=to_email,
            subject=subject,
            body_html=body_html,
            user_id=user_id,
            sender_name=sender_name,
            sender_email=sender_email,
        )
        is_ok = dispatch_res.get("status") in ("delivered", "sent")
        email_status = "sent" if is_ok else dispatch_res.get("status", "failed")
        email_provider = dispatch_res.get("provider", "smtp")
        email_error = dispatch_res.get("error")
        email_info = dispatch_res.get("info")
    except Exception as e:
        logger.error(f"Error in dispatch_email to {to_email}: {e}")
        email_error = str(e)

    is_test_domain = to_email.lower().endswith((".local", ".example", ".invalid", ".test"))
    disable_outbound = os.environ.get("DISABLE_OUTBOUND_EMAIL") == "1"

    if email_status != "sent" and not is_test_domain and not disable_outbound:
        try:
            from core.gmail_dwd import send as gmail_send, default_sender as gmail_default_sender
            plain_text = re.sub(r"<[^>]+>", " ", body_html)
            plain_text = re.sub(r"\s+", " ", plain_text).strip()
            fallback_sender = sender_email if (sender_email and sender_email.endswith("@leamss.com")) else (gmail_default_sender() or "info@leamss.com")
            await gmail_send(
                sender_email=fallback_sender,
                recipient=to_email,
                subject=subject,
                html=body_html,
                plain=plain_text,
                sender_name=sender_name or "LEAMSS Immigration",
            )
            email_status = "sent"
            email_provider = "gmail_dwd"
            email_error = None
            email_info = f"Delivered via workspace mailer ({fallback_sender})"
        except Exception as dwd_err:
            logger.warning(f"gmail_dwd fallback failed for {to_email}: {dwd_err}")
            if not email_error:
                email_error = str(dwd_err)

    return {
        "email_status": email_status,
        "email_provider": email_provider,
        "email_error": email_error,
        "email_info": email_info,
    }


def generate_temp_password(length: int = 6) -> str:
    """Generate a readable, secure initial password like Leamss@7xK92b"""
    chars = string.ascii_letters + string.digits
    suffix = "".join(secrets.choice(chars) for _ in range(length))
    return f"Leamss@{suffix}"


_PROTECTED_NON_CLIENT_ROLES = {
    "admin",
    "admin_owner",
    "super_admin",
    "director",
    "partner",
    "staff",
    "case_manager",
    "case_manager_lead",
    "sales_executive",
    "sr_sales_executive",
    "sales_head",
    "operations_head",
    "hr_manager",
    "hr_head",
    "accountant",
    "vendor",
}


def _is_protected_non_client_account(user_doc: Dict[str, Any]) -> bool:
    """Return True only for genuine staff, partner, admin, or vendor accounts whose login passwords should not be overwritten."""
    role = (user_doc.get("role") or "").strip().lower()
    rbac_role = (user_doc.get("rbac_role") or "").strip().lower()
    if user_doc.get("user_type") == "internal" or bool(user_doc.get("employee_id")):
        return True
    if role in _PROTECTED_NON_CLIENT_ROLES or rbac_role in _PROTECTED_NON_CLIENT_ROLES:
        return True
    return False


async def provision_and_email_client_credentials(
    client_name: str,
    client_email: str,
    client_phone: Optional[str] = None,
    pa_id: Optional[str] = None,
    service_type: Optional[str] = None,
    country: Optional[str] = None,
    triggered_by_user: Optional[Dict[str, Any]] = None,
    send_welcome_email: bool = True,
    frontend_base_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Ensure client user exists in `users_col` & `client_mini_portals`, and optionally email login credentials.

    Idempotent: If user already exists, reuses/syncs mini-portal credentials and optionally emails portal access.
    If a new user is created, a secure initial password is generated and saved.
    """
    if not client_email or not client_email.strip():
        logger.warning("provision_and_email_client_credentials called with empty email")
        return {"ok": False, "error": "Email is required"}

    email_clean = client_email.strip().lower()
    name_clean = client_name.strip() if client_name else "Valued Client"
    now = datetime.now(timezone.utc)
    email_regex = {"$regex": f"^{re.escape(email_clean)}$", "$options": "i"}

    # 1. Check if user already exists in users_col (escape regex special chars in email)
    existing_user = await users_col.find_one({"email": email_regex})
    mini_portal = None
    try:
        mini_portal = await db[MINI_PORTAL_COLL].find_one({"client_email": email_regex})
    except Exception:
        mini_portal = None

    pa_doc = None
    if pa_id:
        try:
            pa_doc = await db["pre_assessments"].find_one({"id": pa_id}, {"_id": 0, "client_temp_password": 1})
        except Exception:
            pa_doc = None

    stored_temp_candidates = [
        (mini_portal or {}).get("temp_password"),
        (pa_doc or {}).get("client_temp_password"),
    ]
    reusable_temp_password = next(
        (
            str(pw).strip()
            for pw in stored_temp_candidates
            if pw and str(pw).strip() not in ("", "Use your existing password", "None")
        ),
        None,
    )

    is_new_user = False
    raw_password = None

    if not existing_user:
        is_new_user = True
        user_id = str(uuid.uuid4())
        raw_password = generate_temp_password()
        hashed_password = get_password_hash(raw_password)

        new_user = {
            "id": user_id,
            "name": name_clean,
            "email": email_clean,
            "phone": client_phone or "",
            "password": hashed_password,
            "password_hash": hashed_password,
            "role": "client",
            "rbac_role": "client",
            "user_type": "client",
            "status": "active",
            "source": "partner_sales_admin_creation",
            "created_at": now,
            "updated_at": now,
            "must_change_password_on_next_login": False,
        }
        await users_col.insert_one(new_user)
        user_record = new_user
        logger.info(f"Created new client account {email_clean} (id: {user_id})")
    else:
        user_record = dict(existing_user)
        user_id = existing_user.get("id") or str(existing_user.get("_id"))
        stored_hash = (
            existing_user.get("password")
            or existing_user.get("password_hash")
            or existing_user.get("hashed_password")
        )
        is_protected = _is_protected_non_client_account(existing_user)

        if reusable_temp_password and stored_hash and verify_password(reusable_temp_password, stored_hash):
            raw_password = reusable_temp_password
        elif not stored_hash or not is_protected:
            raw_password = generate_temp_password()
            hashed_password = get_password_hash(raw_password)
            user_filter = (
                {"_id": existing_user["_id"]}
                if existing_user.get("_id") is not None
                else {"id": user_id}
            )
            await users_col.update_one(
                user_filter,
                {"$set": {"password": hashed_password, "password_hash": hashed_password, "updated_at": now}},
            )
            user_record["password"] = hashed_password
            user_record["password_hash"] = hashed_password
            logger.info(f"Synced portal password for client {email_clean}")
        elif reusable_temp_password:
            raw_password = reusable_temp_password

    # 2. Synchronize with client_mini_portals so /client-portal/login also works
    try:
        synced_hash = user_record.get("password_hash") or user_record.get("password")
        if not mini_portal:
            portal_id = str(uuid.uuid4())
            mini_doc = {
                "id": portal_id,
                "client_id": user_id,
                "client_name": name_clean,
                "client_email": email_clean,
                "pa_id": pa_id,
                "country": country,
                "service_type": service_type,
                "temp_password": raw_password or "Use your existing password",
                "password_hash": synced_hash,
                "status": "active",
                "locked": False,
                "created_at": now,
                "updated_at": now,
            }
            await db[MINI_PORTAL_COLL].insert_one(mini_doc)
        elif raw_password and (
            mini_portal.get("temp_password") != raw_password
            or mini_portal.get("password_hash") != synced_hash
        ):
            mini_filter = (
                {"_id": mini_portal["_id"]}
                if mini_portal.get("_id") is not None
                else {"client_email": email_regex}
            )
            await db[MINI_PORTAL_COLL].update_one(
                mini_filter,
                {"$set": {
                    "temp_password": raw_password,
                    "password_hash": synced_hash,
                    "updated_at": now,
                }}
            )
    except Exception as e:
        logger.warning(f"Error syncing client_mini_portals for {email_clean}: {e}")

    if not send_welcome_email:
        return {
            "ok": True,
            "user_id": user_id,
            "email": email_clean,
            "is_new_user": is_new_user,
            "raw_password": raw_password,
            "email_status": "skipped",
            "email_provider": None,
            "email_error": None,
        }

    # 3. Format email body
    resolved_frontend = _resolve_frontend_url(frontend_base_url)
    login_url = f"{resolved_frontend}/login"
    client_portal_url = f"{resolved_frontend}/client-portal/login"

    password_row = (
        f"""
        <div style="margin-bottom: 12px;">
            <span style="font-size: 12px; color: #6b7280; text-transform: uppercase; font-weight: 600; display: block;">Temporary Password:</span>
            <span style="font-size: 16px; font-weight: 700; color: #111827; font-family: monospace; background: #f3f4f6; padding: 4px 10px; border-radius: 4px; display: inline-block;">{raw_password}</span>
        </div>
        """
        if raw_password
        else """
        <div style="margin-bottom: 12px;">
            <span style="font-size: 12px; color: #6b7280; text-transform: uppercase; font-weight: 600; display: block;">Password:</span>
            <span style="font-size: 14px; color: #111827;">Use your existing LEAMSS client account password, or use Forgot Password on the login page to reset.</span>
        </div>
        """
    )

    service_line = (
        f"<p style='color: #4b5563; font-size: 14px; margin: 4px 0 0 0;'>Application: <strong>{service_type}</strong> ({country})</p>"
        if service_type and country
        else (f"<p style='color: #4b5563; font-size: 14px; margin: 4px 0 0 0;'>Destination: <strong>{country}</strong></p>" if country else "")
    )

    body_html = f"""
    <p style="color: #374151; font-size: 15px; line-height: 1.6; margin-top: 0;">Dear {name_clean},</p>
    <p style="color: #374151; font-size: 14px; line-height: 1.6;">
        Welcome to <strong>LEAMSS</strong>! Your client portal account has been created. 
        You can now log in to track your migration workflow, follow your application steps, 
        review proposals, and upload required documents securely.
    </p>
    {service_line}

    <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-left: 4px solid #2a777a; border-radius: 8px; padding: 18px 24px; margin: 24px 0;">
        <h3 style="margin: 0 0 14px 0; font-size: 15px; color: #2a777a; font-weight: 700;">Your Client Portal Login Details</h3>
        
        <div style="margin-bottom: 12px;">
            <span style="font-size: 12px; color: #6b7280; text-transform: uppercase; font-weight: 600; display: block;">Login ID / Registered Email:</span>
            <span style="font-size: 15px; font-weight: 600; color: #111827;">{email_clean}</span>
        </div>

        {password_row}

        <div style="margin-top: 18px;">
            <a href="{login_url}" style="background-color: #2a777a; color: #ffffff; padding: 12px 24px; text-decoration: none; border-radius: 6px; font-weight: 600; font-size: 14px; display: inline-block;">
                Log In to Your Client Portal &rarr;
            </a>
        </div>
    </div>

    <div style="background: #fffbeb; border: 1px solid #fef3c7; border-radius: 6px; padding: 12px 16px; margin: 20px 0;">
        <p style="color: #92400e; font-size: 13px; line-height: 1.5; margin: 0;">
            <strong>Next Steps:</strong> Log in to check your application progress and follow each step of your process. For security, please update your password after logging in.
        </p>
    </div>

    <p style="color: #6b7280; font-size: 13px; line-height: 1.5;">
        You can access your portal anytime at <a href="{login_url}" style="color: #2a777a;">{login_url}</a> or <a href="{client_portal_url}" style="color: #2a777a;">{client_portal_url}</a>.
    </p>
    """

    subject = "Your LEAMSS Client Portal Login Details"
    sender_uid = triggered_by_user.get("id") if triggered_by_user else None
    sender_name = triggered_by_user.get("name") if triggered_by_user else "LEAMSS Immigration"
    sender_email = triggered_by_user.get("email") if triggered_by_user else "info@leamss.com"

    dispatch_out = await _dispatch_email_reliable(
        to_email=email_clean,
        subject=subject,
        body_html=body_html,
        user_id=sender_uid,
        sender_name=sender_name,
        sender_email=sender_email,
    )
    email_status = dispatch_out["email_status"]
    email_provider = dispatch_out["email_provider"]
    email_error = dispatch_out["email_error"]
    email_info = dispatch_out["email_info"]

    # Record in db["email_logs"]
    log_doc = {
        "id": str(uuid.uuid4()),
        "to": email_clean,
        "subject": subject,
        "body": body_html,
        "body_html": body_html,
        "status": email_status,
        "provider": email_provider,
        "error": email_error,
        "info": email_info,
        "sent_at": datetime.now(timezone.utc),
        "pa_id": pa_id,
        "triggered_by": sender_uid,
    }
    await db["email_logs"].insert_one(log_doc)

    return {
        "ok": True,
        "user_id": user_id,
        "email": email_clean,
        "is_new_user": is_new_user,
        "raw_password": raw_password,
        "email_status": email_status,
        "email_provider": email_provider,
        "email_error": email_error,
    }


async def send_payment_link_and_login_details_email(
    pa_id: str,
    payment_url: str,
    amount_label: str,
    amount: Optional[float] = None,
    gst_included: bool = False,
    triggered_by_user: Optional[Dict[str, Any]] = None,
    frontend_base_url: Optional[str] = None,
    is_portal_access_only: bool = False,
) -> Dict[str, Any]:
    """Sends an email containing both the Pre-Assessment payment link AND the client portal login
    details directly to the client's registered email address (entered during creation).

    Crucial: Recipient is ALWAYS pa["client_email"], never the partner or admin.
    """
    pre_assessments_col = db["pre_assessments"]
    pa = await pre_assessments_col.find_one({"id": pa_id}, {"_id": 0})
    if not pa:
        logger.error(f"Cannot send payment email: Pre-assessment {pa_id} not found")
        return {"ok": False, "error": "Pre-assessment not found"}

    client_email = (pa.get("client_email") or "").strip().lower()
    if not client_email:
        logger.warning(f"Pre-assessment {pa_id} has no registered client email")
        return {"ok": False, "error": "Client email is missing on pre-assessment"}

    client_name = (pa.get("client_name") or "Valued Client").strip()
    country = pa.get("country") or "Destination Country"
    service_type = pa.get("service_type") or "Immigration Service"
    program_name = pa.get("product_name") or f"{service_type} ({country})"

    resolved_frontend = _resolve_frontend_url(frontend_base_url)
    raw_url = str(payment_url or "").strip()
    if raw_url and not raw_url.startswith(("http://", "https://")):
        payment_url = f"{resolved_frontend}/{raw_url.lstrip('/')}"
    else:
        payment_url = raw_url

    # Ensure client account is provisioned and obtain their login credentials without sending duplicate welcome email
    creds_res = await provision_and_email_client_credentials(
        client_name=client_name,
        client_email=client_email,
        client_phone=pa.get("client_mobile"),
        pa_id=pa_id,
        service_type=service_type,
        country=country,
        triggered_by_user=triggered_by_user,
        send_welcome_email=False,
        frontend_base_url=resolved_frontend,
    )

    # Get temporary password if available
    raw_password = creds_res.get("raw_password")
    if not raw_password or raw_password == "Use your existing password":
        mini = await db[MINI_PORTAL_COLL].find_one(
            {"client_email": {"$regex": f"^{re.escape(client_email)}$", "$options": "i"}}
        )
        candidate = (mini or {}).get("temp_password") or pa.get("client_temp_password")
        raw_password = candidate if (candidate and candidate != "Use your existing password") else None

    login_url = f"{resolved_frontend}/login"

    password_row = (
        f"""
        <div style="margin-bottom: 12px;">
            <span style="font-size: 12px; color: #6b7280; text-transform: uppercase; font-weight: 600; display: block;">Temporary Password:</span>
            <span style="font-size: 16px; font-weight: 700; color: #111827; font-family: monospace; background: #f3f4f6; padding: 4px 10px; border-radius: 4px; display: inline-block;">{raw_password}</span>
        </div>
        """
        if raw_password and raw_password != "Use your existing password"
        else """
        <div style="margin-bottom: 12px;">
            <span style="font-size: 12px; color: #6b7280; text-transform: uppercase; font-weight: 600; display: block;">Password:</span>
            <span style="font-size: 14px; color: #111827;">Use your existing client portal password (or click Forgot Password on the login page if needed).</span>
        </div>
        """
    )

    fee_details = f"<strong>{amount_label}</strong>"
    if gst_included:
        fee_details += " (Includes 18% GST)"

    is_direct_package_flow = bool(pa.get("direct_package_flow")) and not (
        pa.get("stage") == "proposal_sent" and pa.get("proposal_status") in (None, "sent", "accepted")
    )

    if is_direct_package_flow:
        intro_text = (
            f"Your consultant has registered your application for <strong>{program_name}</strong> "
            f"and opened direct package selection along with your Client Portal login details — "
            f"no pre-assessment payment is required."
        )
        action_section_title = "Select Your Package & Client Portal"
        action_button_label = "Choose Your Package &rarr;"
        amount_line = ""
        subject = f"Select Your Package & Portal Login Details — {program_name}"
        first_instruction = "Click the orange button above to view available packages and select the one that fits you best."
    else:
        intro_text = (
            f"Your consultant has registered your application for <strong>{program_name}</strong> "
            f"and generated your secure Pre-Assessment link along with your Client Portal login details."
        )
        action_section_title = "Client Portal & Payment Link" if is_portal_access_only else "Pre-Assessment Payment"
        action_button_label = "Open Your Client Portal &rarr;" if is_portal_access_only else f"Pay {amount_label} Securely Online &rarr;"
        amount_line = "" if is_portal_access_only and amount_label in ("—", "", None) else f"""
        <p style="color: #374151; font-size: 14px; margin: 0 0 16px 0;">
            Total Amount Due: {fee_details}
        </p>
    """
        subject = f"Pre-Assessment Payment Link & Portal Login Details — {program_name}"
        first_instruction = "Click the orange button above to access your secure payment / portal link."

    body_html = f"""
    <p style="color: #374151; font-size: 15px; line-height: 1.6; margin-top: 0;">Dear {client_name},</p>
    <p style="color: #374151; font-size: 14px; line-height: 1.6;">
        {intro_text}
    </p>

    <!-- SECTION 1: ACTION LINK -->
    <div style="background: #f0fdf4; border: 1px solid #bbf7d0; border-left: 4px solid #16a34a; border-radius: 8px; padding: 20px 24px; margin: 20px 0;">
        <h3 style="margin: 0 0 10px 0; font-size: 16px; color: #15803d; font-weight: 700;">{action_section_title}</h3>
        <p style="color: #374151; font-size: 14px; margin: 0 0 8px 0;">
            Program: <strong>{program_name}</strong>
        </p>
        {amount_line}
        <div>
            <a href="{payment_url}" style="background-color: #f7620b; color: #ffffff; padding: 12px 28px; text-decoration: none; border-radius: 6px; font-weight: 700; font-size: 14px; display: inline-block;">
                {action_button_label}
            </a>
        </div>
        <p style="color: #6b7280; font-size: 12px; margin: 12px 0 0 0;">
            Or copy and paste this link in your browser: <br/>
            <a href="{payment_url}" style="color: #2a777a; word-break: break-all;">{payment_url}</a>
        </p>
    </div>

    <!-- SECTION 2: CLIENT PORTAL ACCESS & LOGIN DETAILS -->
    <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-left: 4px solid #2a777a; border-radius: 8px; padding: 20px 24px; margin: 20px 0;">
        <h3 style="margin: 0 0 12px 0; font-size: 16px; color: #2a777a; font-weight: 700;">Your Client Portal Login Details</h3>
        <p style="color: #4b5563; font-size: 13px; margin: 0 0 14px 0;">
            Log in to your portal anytime to check your workflow progress, review upcoming steps, and upload your documents:
        </p>
        
        <div style="margin-bottom: 12px;">
            <span style="font-size: 12px; color: #6b7280; text-transform: uppercase; font-weight: 600; display: block;">Login ID / Registered Email:</span>
            <span style="font-size: 15px; font-weight: 600; color: #111827;">{client_email}</span>
        </div>

        {password_row}

        <div style="margin-top: 16px;">
            <a href="{login_url}" style="background-color: #2a777a; color: #ffffff; padding: 10px 22px; text-decoration: none; border-radius: 6px; font-weight: 600; font-size: 13px; display: inline-block;">
                Log In to Client Portal &rarr;
            </a>
        </div>
    </div>

    <!-- SECTION 3: INSTRUCTIONS -->
    <div style="background: #fffbeb; border: 1px solid #fef3c7; border-radius: 6px; padding: 14px 18px; margin: 20px 0;">
        <h4 style="margin: 0 0 6px 0; font-size: 13px; color: #92400e; font-weight: 700;">Instructions for Your Journey:</h4>
        <ol style="margin: 0; padding-left: 18px; color: #78350f; font-size: 13px; line-height: 1.6;">
            <li>{first_instruction}</li>
            <li>Log in to your Client Portal using your email and password above to track your customized workflow and upload required documents.</li>
        </ol>
    </div>

    <p style="color: #6b7280; font-size: 12px; line-height: 1.5;">
        Need help? Reply to this email or contact your assigned LEAMSS migration consultant.
    </p>
    """

    sender_uid = triggered_by_user.get("id") if triggered_by_user else (pa.get("created_by_user_id") or pa.get("created_by"))
    sender_name = triggered_by_user.get("name") if triggered_by_user else (pa.get("partner_name") or "LEAMSS Immigration")
    sender_email = triggered_by_user.get("email") if triggered_by_user else "info@leamss.com"

    dispatch_out = await _dispatch_email_reliable(
        to_email=client_email,
        subject=subject,
        body_html=body_html,
        user_id=sender_uid,
        sender_name=sender_name,
        sender_email=sender_email,
    )
    email_status = dispatch_out["email_status"]
    email_provider = dispatch_out["email_provider"]
    email_error = dispatch_out["email_error"]
    email_info = dispatch_out["email_info"]

    # Record in db["email_logs"]
    log_doc = {
        "id": str(uuid.uuid4()),
        "to": client_email,
        "subject": subject,
        "body": body_html,
        "body_html": body_html,
        "status": email_status,
        "provider": email_provider,
        "error": email_error,
        "info": email_info,
        "sent_at": datetime.now(timezone.utc),
        "pa_id": pa_id,
        "triggered_by": sender_uid,
    }
    await db["email_logs"].insert_one(log_doc)

    # Record in db["crm_emails"] for CRM email history
    crm_email_doc = {
        "id": str(uuid.uuid4()),
        "client_email": client_email,
        "to_email": client_email,
        "from_email": sender_email,
        "sender_name": sender_name,
        "sales_person_id": sender_uid,
        "sales_person_name": sender_name,
        "subject": subject,
        "body_html": body_html,
        "status": email_status,
        "delivery_provider": email_provider,
        "delivery_error": email_error,
        "delivery_info": email_info,
        "sent_at": datetime.now(timezone.utc),
        "direction": "outbound",
        "channel": "email",
        "pa_id": pa_id,
    }
    await db["crm_emails"].insert_one(crm_email_doc)

    # Record in pre_assessments audit_log
    audit_entry = {
        "action": "payment_link_and_credentials_emailed",
        "actor_id": triggered_by_user.get("id") if triggered_by_user else "system",
        "actor_name": triggered_by_user.get("name") if triggered_by_user else "System",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "channel": "email",
        "to": client_email,
        "amount_label": amount_label,
        "payment_url": payment_url,
        "status": email_status,
    }
    pa_set_fields = {
        "payment_link_emailed_to": client_email,
        "payment_link_emailed_at": datetime.now(timezone.utc),
        "client_login_email": client_email,
        "updated_at": datetime.now(timezone.utc),
    }
    if raw_password and raw_password != "Use your existing password":
        pa_set_fields["client_temp_password"] = raw_password

    await pre_assessments_col.update_one(
        {"id": pa_id},
        {
            "$push": {"audit_log": audit_entry},
            "$set": pa_set_fields,
        }
    )

    logger.info(f"Payment link & login details emailed ({email_status}) to client {client_email} for PA {pa_id}")
    return {
        "ok": email_status == "sent",
        "user_id": creds_res.get("user_id"),
        "client_email": client_email,
        "email_status": email_status,
        "email_provider": email_provider,
        "email_info": email_info or email_error,
        "email_error": email_error,
        "payment_url": payment_url,
        "login_email": client_email,
        "temp_password": raw_password,
        "login_url": login_url,
    }


async def issue_client_portal_magic_link(
    *,
    user_id: str,
    pa_id: str,
    issued_by_id: Optional[str] = None,
    frontend_base_url: Optional[str] = None,
    expires_in_days: int = 30,
) -> Dict[str, Any]:
    """Create a magic portal login token for a provisioned client and return its URL."""
    resolved_base = _resolve_frontend_url(frontend_base_url)
    minutes = 60 * 24 * expires_in_days if expires_in_days > 0 else 60 * 24 * 365 * 5
    magic_token = secrets.token_urlsafe(22)
    now = datetime.now(timezone.utc)
    await db["magic_links"].insert_one({
        "id": str(uuid.uuid4()),
        "token": magic_token,
        "user_id": user_id,
        "expires_at": now + timedelta(minutes=minutes),
        "used": False,
        "is_preview": False,
        "issued_by": issued_by_id,
        "issued_for_pa": pa_id,
        "created_at": now,
    })
    portal_url = f"{resolved_base}/magic/{magic_token}"
    return {"token": magic_token, "portal_url": portal_url, "frontend_base_url": resolved_base}

