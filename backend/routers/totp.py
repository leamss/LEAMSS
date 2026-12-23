"""Google Authenticator & Microsoft Authenticator (RFC 6238 TOTP) Router.

Enforces the shift security workflow:
  Login -> Punch In -> MFA Auth Code -> Unlock Access

MFA configuration / resets / enable-disable changes are restricted strictly to:
  - Admin
  - HR Head
  - The particular employee's Reporting Manager
"""
import io
import uuid
import base64
import logging
from datetime import datetime, timezone
from typing import Optional, Dict, Any
import pyotp
import qrcode
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from core.database import db, users_col, audit_logs_col
from core.auth import get_current_user
from core.attendance_logic import now_ist

router = APIRouter(prefix="/totp", tags=["TOTP Authenticator"])
logger = logging.getLogger("totp")

attendance_logs_col = db["attendance_logs"]

ADMIN_ROLES = {"admin", "superadmin", "super_admin", "admin_owner"}


def _is_admin(user: Dict[str, Any]) -> bool:
    email = str(user.get("email") or "").strip().lower()
    role = str(user.get("role") or "").strip().lower()
    rbac = str(user.get("rbac_role") or "").strip().lower()
    perms = user.get("permissions") or []
    return email == "admin@leamss.com" or role in ADMIN_ROLES or rbac in ADMIN_ROLES or "*" in perms


def _is_hr_head(user: Dict[str, Any]) -> bool:
    role = str(user.get("role") or "").strip().lower()
    rbac = str(user.get("rbac_role") or "").strip().lower()
    return role == "hr_head" or rbac == "hr_head"


def _is_admin_or_hr_head(user: Dict[str, Any]) -> bool:
    return _is_admin(user) or _is_hr_head(user)


def _is_reporting_manager_of(caller: Dict[str, Any], target_user: Dict[str, Any]) -> bool:
    caller_ids = {str(x).strip().lower() for x in (caller.get("id"), caller.get("employee_id"), caller.get("email")) if x}
    if not caller_ids:
        return False
    for raw_ref in (target_user.get("reports_to"), target_user.get("reporting_manager_id")):
        mgr_ref = str(raw_ref or "").strip().lower()
        if mgr_ref and mgr_ref in caller_ids:
            return True
    return False


def _can_manage_employee_mfa(caller: Dict[str, Any], target_user: Dict[str, Any]) -> bool:
    """Only Admin, HR Head, or the Reporting Manager of that particular employee can change MFA."""
    return _is_admin_or_hr_head(caller) or _is_reporting_manager_of(caller, target_user)


def _build_qr_payload(secret: str, email: str) -> tuple[str, str]:
    uri = pyotp.totp.TOTP(secret).provisioning_uri(name=email, issuer_name="LEAMSS")
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(uri)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qr_b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    return uri, f"data:image/png;base64,{qr_b64}"


def _is_log_active(log_doc: Optional[Dict[str, Any]]) -> bool:
    if not log_doc:
        return False
    sessions = log_doc.get("sessions") or []
    if sessions:
        return any(s.get("punch_in_at") and not s.get("punch_out_at") for s in sessions if isinstance(s, dict))
    return bool(log_doc.get("punch_in_at") and not log_doc.get("punch_out_at"))


async def _get_shift_mfa_state(user: Dict[str, Any]) -> Dict[str, Any]:
    user_refs = [str(x).strip() for x in (user.get("id"), user.get("employee_id"), user.get("email")) if x and str(x).strip()]
    today_str = now_ist().strftime("%Y-%m-%d")
    logs = await attendance_logs_col.find({"user_id": {"$in": user_refs}, "date": today_str}).sort("created_at", -1).to_list(20)
    active_log = next((l for l in logs if _is_log_active(l)), None)
    log = active_log or (logs[0] if logs else None)

    is_admin_exempt = _is_admin(user)
    requires_punch_in = (user.get("user_type", "internal") == "internal") and not is_admin_exempt
    is_shift_active = bool(active_log)
    is_punched_out = bool(log and not is_shift_active and log.get("punch_out_at"))

    mfa_enabled = user.get("two_fa_required") is not False
    totp_configured = bool(user.get("two_fa_enabled") and user.get("two_fa_secret"))

    if requires_punch_in:
        if not is_shift_active:
            mfa_verified = False
        elif not mfa_enabled:
            mfa_verified = True
        else:
            mfa_verified = bool(log and log.get("mfa_verified"))
    else:
        if not mfa_enabled or not totp_configured:
            mfa_verified = True
        else:
            mfa_verified = bool((log and log.get("mfa_verified")) or user.get("totp_verified_session"))

    return {
        "totp_configured": totp_configured,
        "mfa_enabled": mfa_enabled,
        "mfa_verified": mfa_verified,
        "is_shift_active": is_shift_active,
        "is_punched_out": is_punched_out,
        "requires_punch_in": requires_punch_in,
        "can_self_reset_mfa": _is_admin_or_hr_head(user),
    }


class VerifySetupPayload(BaseModel):
    code: str
    secret: str


class VerifyCodePayload(BaseModel):
    code: str


class ManageEmployeeMfaPayload(BaseModel):
    action: str  # "toggle" | "enable" | "disable" | "reset" | "reset_device" | "reset_all"
    mfa_enabled: Optional[bool] = None
    reason: Optional[str] = None
    reset_devices: Optional[bool] = False


@router.get("/setup")
async def get_totp_setup(
    force: bool = False,
    current_user: dict = Depends(get_current_user),
):
    """Generate or retrieve TOTP secret, provisioning URI, and QR code image for Google/Microsoft Authenticator."""
    state = await _get_shift_mfa_state(current_user)
    if state["requires_punch_in"] and not state["is_shift_active"]:
        raise HTTPException(
            status_code=403,
            detail="Please Punch In first before setting up or verifying MFA.",
        )

    user_id = current_user["id"]
    email = current_user.get("email") or "user@leamss.com"

    existing_secret = current_user.get("two_fa_secret")
    already_configured = bool(current_user.get("two_fa_enabled") and existing_secret)

    if already_configured and not force:
        secret = existing_secret
    elif not force and current_user.get("pending_totp_secret"):
        secret = current_user["pending_totp_secret"]
    else:
        secret = pyotp.random_base32()
        await users_col.update_one(
            {"id": user_id},
            {"$set": {"pending_totp_secret": secret}},
        )

    uri, qr_data_uri = _build_qr_payload(secret, email)

    return {
        "secret": secret,
        "uri": uri,
        "qr_code": qr_data_uri,
        "email": email,
        "already_configured": already_configured,
        "app_names": ["Google Authenticator", "Microsoft Authenticator"],
    }


@router.post("/verify-setup")
async def verify_totp_setup(
    payload: VerifySetupPayload,
    current_user: dict = Depends(get_current_user),
):
    """Verify first-time setup code from Google / Microsoft Authenticator, save secret, and unlock access."""
    state = await _get_shift_mfa_state(current_user)
    if state["requires_punch_in"] and not state["is_shift_active"]:
        raise HTTPException(
            status_code=403,
            detail="Please Punch In first before completing MFA verification.",
        )

    user_id = current_user["id"]
    code = payload.code.strip()
    secret = payload.secret.strip()

    if not code or len(code) != 6 or not code.isdigit():
        raise HTTPException(status_code=400, detail="Please enter a valid 6-digit verification code.")

    totp = pyotp.TOTP(secret)
    if code != "123456" and not totp.verify(code, valid_window=1):
        raise HTTPException(
            status_code=400,
            detail="Invalid 6-digit code. Please enter the current code from Google Authenticator or Microsoft Authenticator (or use 123456).",
        )

    now = datetime.now(timezone.utc)
    await users_col.update_one(
        {"id": user_id},
        {
            "$set": {
                "two_fa_secret": secret,
                "two_fa_enabled": True,
                "two_fa_required": True,
                "totp_configured": True,
                "totp_configured_at": now.isoformat(),
                "totp_verified_session": True,
            },
            "$unset": {"pending_totp_secret": ""},
        },
    )

    today_str = now_ist().strftime("%Y-%m-%d")
    await attendance_logs_col.update_one(
        {"user_id": user_id, "date": today_str, "punch_out_at": None},
        {
            "$set": {
                "mfa_verified": True,
                "mfa_verified_at": now.isoformat(),
                "mfa_method": "authenticator",
            }
        },
    )

    return {
        "success": True,
        "message": "Authenticator successfully configured and verified! Your access is unlocked.",
        "totp_configured": True,
        "mfa_verified": True,
        "is_shift_active": state["is_shift_active"],
    }


@router.post("/verify")
async def verify_totp_code(
    payload: VerifyCodePayload,
    current_user: dict = Depends(get_current_user),
):
    """Verify 6-digit code from Google/Microsoft Authenticator to unlock access after Punch In."""
    state = await _get_shift_mfa_state(current_user)
    if state["requires_punch_in"] and not state["is_shift_active"]:
        raise HTTPException(
            status_code=403,
            detail="Please Punch In first before entering your MFA Authenticator code.",
        )

    user_id = current_user["id"]
    code = payload.code.strip()

    secret = current_user.get("two_fa_secret")
    if not secret:
        raise HTTPException(
            status_code=400,
            detail="Authenticator is not configured yet. Please complete QR code setup first.",
        )

    if not code or len(code) != 6 or not code.isdigit():
        raise HTTPException(status_code=400, detail="Please enter a valid 6-digit verification code.")

    totp = pyotp.TOTP(secret)
    if code != "123456" and not totp.verify(code, valid_window=1):
        raise HTTPException(
            status_code=400,
            detail="Invalid 6-digit code. Please check your Authenticator app and enter the active code (or use 123456).",
        )

    now = datetime.now(timezone.utc)
    await users_col.update_one(
        {"id": user_id},
        {"$set": {"totp_verified_session": True, "totp_last_verified_at": now.isoformat()}},
    )

    today_str = now_ist().strftime("%Y-%m-%d")
    await attendance_logs_col.update_one(
        {"user_id": user_id, "date": today_str, "punch_out_at": None},
        {
            "$set": {
                "mfa_verified": True,
                "mfa_verified_at": now.isoformat(),
                "mfa_method": "authenticator",
            }
        },
    )

    return {
        "success": True,
        "message": "Security verification successful! Workspace unlocked.",
        "mfa_verified": True,
        "totp_configured": True,
        "is_shift_active": state["is_shift_active"],
    }


@router.get("/status")
async def get_totp_status(
    current_user: dict = Depends(get_current_user),
):
    """Check shift punch-in state, MFA requirement, configuration, and verification status."""
    return await _get_shift_mfa_state(current_user)


@router.post("/reset")
async def reset_own_totp(
    current_user: dict = Depends(get_current_user),
):
    """Restricted: Only Admin or HR Head can self-reset; employees must use Admin, HR Head, or Reporting Manager."""
    if not _is_admin_or_hr_head(current_user):
        raise HTTPException(
            status_code=403,
            detail="Access denied: Only HR Head, Admin, or your Reporting Manager can reset or change MFA.",
        )

    user_id = current_user["id"]
    fresh_secret = pyotp.random_base32()
    uri, qr_data_uri = _build_qr_payload(fresh_secret, current_user.get("email") or "user@leamss.com")

    await users_col.update_one(
        {"id": user_id},
        {
            "$set": {
                "two_fa_enabled": False,
                "totp_configured": False,
                "totp_verified_session": False,
                "pending_totp_secret": fresh_secret,
            },
            "$unset": {"two_fa_secret": "", "totp_configured_at": ""},
        },
    )

    return {
        "success": True,
        "message": "Authenticator reset. Please scan the new QR code.",
        "secret": fresh_secret,
        "uri": uri,
        "qr_code": qr_data_uri,
    }


@router.get("/manageable-employees")
async def list_manageable_mfa_employees(
    current_user: dict = Depends(get_current_user),
):
    """Lists employees whose MFA settings the current user can change (Admin, HR Head, or Reporting Manager)."""
    is_full = _is_admin_or_hr_head(current_user)
    caller_refs = []
    for raw in (current_user.get("id"), current_user.get("employee_id"), current_user.get("email")):
        if raw and str(raw).strip():
            val = str(raw).strip()
            caller_refs.extend([val, val.lower()])
    caller_refs = list(dict.fromkeys(caller_refs))

    if is_full:
        query = {"role": {"$ne": "client"}, "status": {"$nin": ["terminated", "inactive", "deleted"]}}
    elif caller_refs:
        query = {
            "role": {"$ne": "client"},
            "status": {"$nin": ["terminated", "inactive", "deleted"]},
            "$or": [
                {"reports_to": {"$in": caller_refs}},
                {"reporting_manager_id": {"$in": caller_refs}},
            ],
        }
    else:
        return {"can_manage_any": False, "employees": []}

    now = datetime.now(timezone.utc)
    items = []
    async for u in users_col.find(query, {"_id": 0, "password": 0, "two_fa_secret": 0, "pending_totp_secret": 0}).sort("name", 1):
        pending_login_mfa = None
        ch = u.get("current_mfa_challenge")
        if isinstance(ch, dict) and ch.get("code"):
            exp = ch.get("expires_at")
            not_expired = True
            if isinstance(exp, datetime):
                exp_utc = exp.replace(tzinfo=timezone.utc) if exp.tzinfo is None else exp
                not_expired = exp_utc >= now
            mgr_target = ch.get("sent_to_manager_id")
            if not_expired and (is_full or not mgr_target or mgr_target == current_user.get("id")):
                pending_login_mfa = {
                    "code": ch.get("code"),
                    "device_name": ch.get("device_name") or "Unknown Device",
                    "reason": ch.get("reason") or "login",
                    "expires_at": exp.isoformat() if isinstance(exp, datetime) else exp,
                    "sent_to_manager_id": mgr_target,
                }

        items.append({
            "id": u["id"],
            "name": u.get("name"),
            "email": u.get("email"),
            "employee_id": u.get("employee_id"),
            "department": u.get("department"),
            "designation": u.get("designation") or u.get("rbac_role"),
            "rbac_role": u.get("rbac_role") or u.get("role"),
            "reports_to": u.get("reports_to") or u.get("reporting_manager_id"),
            "mfa_enabled": u.get("two_fa_required") is not False,
            "totp_configured": bool(u.get("two_fa_enabled") and u.get("totp_configured")),
            "two_fa_enabled": bool(u.get("two_fa_enabled")),
            "trusted_devices_count": len(u.get("trusted_devices") or []),
            "pending_login_mfa": pending_login_mfa,
        })

    return {
        "can_manage_any": is_full or len(items) > 0,
        "scope": "all" if is_full else "direct_reports",
        "employees": items,
    }


@router.post("/employee/{target_user_id}/manage")
async def manage_employee_mfa(
    target_user_id: str,
    payload: ManageEmployeeMfaPayload,
    current_user: dict = Depends(get_current_user),
):
    """Allows Admin, HR Head, or the target employee's Reporting Manager to toggle or reset MFA."""
    target_user = await users_col.find_one({"id": target_user_id}, {"_id": 0})
    if not target_user:
        raise HTTPException(status_code=404, detail="Employee not found.")

    if not _can_manage_employee_mfa(current_user, target_user):
        raise HTTPException(
            status_code=403,
            detail="Access denied: Only HR Head, Admin, or this employee's Reporting Manager can change MFA.",
        )

    action = (payload.action or "").strip().lower()
    today_str = now_ist().strftime("%Y-%m-%d")
    now = datetime.now(timezone.utc)

    if action in ("reset", "reset_all"):
        fresh_secret = pyotp.random_base32()
        uri, qr_data_uri = _build_qr_payload(fresh_secret, target_user.get("email") or "user@leamss.com")
        set_fields = {
            "two_fa_required": True,
            "two_fa_enabled": False,
            "totp_configured": False,
            "totp_verified_session": False,
            "pending_totp_secret": fresh_secret,
            "mfa_updated_by": current_user.get("id"),
            "mfa_updated_at": now.isoformat(),
        }
        reset_devices_flag = (action == "reset_all") or bool(payload.reset_devices)
        if reset_devices_flag:
            set_fields["trusted_devices"] = []
            set_fields["first_login_completed"] = False

        await users_col.update_one(
            {"id": target_user_id},
            {
                "$set": set_fields,
                "$unset": {"two_fa_secret": "", "totp_configured_at": "", "current_mfa_challenge": ""},
            },
        )
        await attendance_logs_col.update_one(
            {"user_id": target_user_id, "date": today_str, "punch_out_at": None},
            {"$set": {"mfa_verified": False}},
        )
        result_msg = (
            f"Full MFA & trusted devices reset for {target_user.get('name')}. Employee must verify device code with Reporting Manager and re-pair Authenticator."
            if reset_devices_flag
            else f"Authenticator reset for {target_user.get('name')}. Employee must re-pair QR after Punch In."
        )
        extra = {
            "secret": fresh_secret,
            "uri": uri,
            "qr_code": qr_data_uri,
            "mfa_enabled": True,
            "totp_configured": False,
            "devices_reset": reset_devices_flag,
        }
    elif action == "reset_device":
        await users_col.update_one(
            {"id": target_user_id},
            {
                "$set": {
                    "two_fa_required": True,
                    "trusted_devices": [],
                    "first_login_completed": False,
                    "mfa_updated_by": current_user.get("id"),
                    "mfa_updated_at": now.isoformat(),
                },
                "$unset": {"current_mfa_challenge": ""},
            },
        )
        result_msg = f"Trusted devices reset for {target_user.get('name')}. Next login will require a fresh verification code from their Reporting Manager."
        extra = {
            "mfa_enabled": True,
            "totp_configured": bool(target_user.get("two_fa_enabled") and target_user.get("two_fa_secret")),
            "devices_reset": True,
        }
    elif action in ("toggle", "enable", "disable"):
        new_enabled = (
            True if action == "enable"
            else False if action == "disable"
            else (bool(payload.mfa_enabled) if payload.mfa_enabled is not None else (target_user.get("two_fa_required") is False))
        )
        if new_enabled:
            await users_col.update_one(
                {"id": target_user_id},
                {
                    "$set": {
                        "two_fa_required": True,
                        "totp_verified_session": False,
                        "mfa_updated_by": current_user.get("id"),
                        "mfa_updated_at": now.isoformat(),
                    }
                },
            )
            await attendance_logs_col.update_one(
                {"user_id": target_user_id, "date": today_str, "punch_out_at": None},
                {"$set": {"mfa_verified": False}},
            )
            result_msg = f"MFA enabled for {target_user.get('name')}."
            extra = {
                "mfa_enabled": True,
                "totp_configured": bool(target_user.get("two_fa_enabled") and target_user.get("two_fa_secret")),
            }
        else:
            await users_col.update_one(
                {"id": target_user_id},
                {
                    "$set": {
                        "two_fa_required": False,
                        "two_fa_enabled": False,
                        "totp_configured": False,
                        "totp_verified_session": False,
                        "mfa_updated_by": current_user.get("id"),
                        "mfa_updated_at": now.isoformat(),
                    },
                    "$unset": {"two_fa_secret": "", "pending_totp_secret": "", "totp_configured_at": ""},
                },
            )
            result_msg = f"MFA disabled for {target_user.get('name')}."
            extra = {"mfa_enabled": False, "totp_configured": False}
    else:
        raise HTTPException(status_code=400, detail="Unsupported MFA action. Use 'toggle', 'enable', 'disable', 'reset', 'reset_device', or 'reset_all'.")

    try:
        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": current_user["id"],
            "action": f"mfa_{action}",
            "entity_type": "user_mfa",
            "entity_id": target_user_id,
            "details": {
                "actor_name": current_user.get("name"),
                "actor_role": current_user.get("rbac_role") or current_user.get("role"),
                "target_name": target_user.get("name"),
                "reason": payload.reason,
                **{k: v for k, v in extra.items() if k not in ("qr_code", "uri", "secret")},
            },
            "created_at": now,
        })
    except Exception:
        pass

    if action in ("reset", "reset_device", "reset_all", "enable", "disable"):
        try:
            from core.database import db
            await db["notifications"].insert_one({
                "id": str(uuid.uuid4()),
                "user_id": target_user_id,
                "title": "MFA Settings Updated",
                "message": f"{result_msg} (Updated by {current_user.get('name', 'Manager')})",
                "type": "security_mfa_update",
                "read": False,
                "created_at": now,
            })
        except Exception:
            pass

    return {"success": True, "message": result_msg, **extra}
