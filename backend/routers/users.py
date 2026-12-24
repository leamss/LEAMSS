"""Users Router"""
import re
import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends
from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from core.database import users_col, audit_logs_col
from core.auth import get_current_user, get_password_hash, resolve_effective_ui_modules

router = APIRouter(prefix="/users", tags=["Users"])

_ADMIN_ROLE_SET = {"admin", "admin_owner", "super_admin", "superadmin"}


def _is_admin_actor(current_user: dict) -> bool:
    role = str(current_user.get("role") or "").strip().lower()
    rbac_role = str(current_user.get("rbac_role") or "").strip().lower()
    perms = current_user.get("permissions") or []
    return role in _ADMIN_ROLE_SET or rbac_role in _ADMIN_ROLE_SET or "*" in perms or "user.update.any" in perms


def _build_user_lookup(identifier: str) -> dict:
    clauses = [{"id": identifier}, {"email": identifier.strip().lower()}]
    try:
        if ObjectId.is_valid(identifier):
            clauses.append({"_id": ObjectId(identifier)})
    except Exception:
        pass
    return {"$or": clauses}


@router.get("")
async def get_users(role: str = None, current_user: dict = Depends(get_current_user)):
    query = {}
    if role:
        query["role"] = role
    users = await users_col.find(query, {"password": 0}).to_list(5000)
    for u in users:
        raw_oid = u.pop("_id", None)
        if not u.get("id") and raw_oid is not None:
            u["id"] = str(raw_oid)
        u["ui_modules"] = resolve_effective_ui_modules(u)
        for k, v in list(u.items()):
            if isinstance(v, datetime):
                u[k] = v.isoformat()
    return users


@router.get("/{user_id}")
async def get_user(user_id: str, current_user: dict = Depends(get_current_user)):
    user = await users_col.find_one({"id": user_id}, {"_id": 0, "password": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if isinstance(user.get("created_at"), datetime):
        user["created_at"] = user["created_at"].isoformat()
    return user


@router.post("")
async def create_user(data: dict, current_user: dict = Depends(get_current_user)):
    if not _is_admin_actor(current_user):
        raise HTTPException(status_code=403, detail="Admin only")

    normalized_email = str(data.get("email") or "").strip().lower()
    if not normalized_email or "@" not in normalized_email:
        raise HTTPException(status_code=400, detail="Valid email address is required")

    existing = await users_col.find_one({"email": {"$regex": f"^{re.escape(normalized_email)}$", "$options": "i"}})
    if existing:
        raise HTTPException(status_code=400, detail="Email already exists")

    role_val = str(data.get("role") or "client").strip().lower()
    is_admin_role = role_val in _ADMIN_ROLE_SET
    user_type = "internal" if is_admin_role else (role_val if role_val in ("partner", "client") else "internal")

    raw_pwd = str(data.get("password") or "").strip()
    if role_val == "client" and not raw_pwd:
        from services.client_credentials_service import generate_temp_password
        raw_pwd = generate_temp_password()
    elif not raw_pwd:
        raw_pwd = "User@123"

    hashed_pwd = get_password_hash(raw_pwd)
    now = datetime.now(timezone.utc)

    user = {
        "id": str(uuid.uuid4()),
        "email": normalized_email,
        "password": hashed_pwd,
        "password_hash": hashed_pwd,
        "name": str(data.get("name") or "").strip(),
        "role": role_val,
        "rbac_role": role_val,
        "user_type": user_type,
        "mobile": data.get("mobile", ""),
        "status": "active",
        "employment_status": "active" if user_type == "internal" else None,
        "permissions": ["*"] if is_admin_role else [],
        "department": "admin" if is_admin_role else data.get("department"),
        "commission_rate": data.get("commission_rate", 0.0),
        "commission_rate_history": [],
        "created_at": now,
    }
    if user["employment_status"] is None:
        user.pop("employment_status")
    await users_col.insert_one(user)

    resp = {"id": user["id"], "message": "User created"}
    if role_val == "client":
        try:
            from core.database import db
            from services.client_credentials_service import (
                MINI_PORTAL_COLL,
                provision_and_email_client_credentials,
            )
            await db[MINI_PORTAL_COLL].insert_one({
                "id": str(uuid.uuid4()),
                "client_id": user["id"],
                "client_name": user["name"] or "Valued Client",
                "client_email": normalized_email,
                "temp_password": raw_pwd,
                "password_hash": hashed_pwd,
                "status": "active",
                "locked": False,
                "created_at": now,
                "updated_at": now,
            })
            creds = await provision_and_email_client_credentials(
                client_name=user["name"] or "Valued Client",
                client_email=normalized_email,
                client_phone=user.get("mobile", ""),
                triggered_by_user=current_user,
                send_welcome_email=True,
            )
            resp["email_sent"] = creds.get("email_status") == "sent"
            resp["email_status"] = creds.get("email_status")
        except Exception:
            pass

    return resp


@router.put("/{user_id}")
async def update_user(user_id: str, data: dict, current_user: dict = Depends(get_current_user)):
    if not _is_admin_actor(current_user):
        raise HTTPException(status_code=403, detail="Admin only")

    user = await users_col.find_one({"id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    update = {}
    for field in ["name", "mobile", "role", "status"]:
        if field in data:
            val = data[field]
            update[field] = val.strip() if isinstance(val, str) else val

    if "role" in update and isinstance(update["role"], str):
        role_lower = update["role"].lower()
        update["role"] = role_lower
        update["rbac_role"] = role_lower
        if role_lower in _ADMIN_ROLE_SET:
            if user.get("user_type") != "system":
                update["user_type"] = "internal"
            update["permissions"] = ["*"]
            update["employment_status"] = update.get("status") or user.get("status") or "active"
            if not user.get("department") or user.get("user_type") in ("partner", "client", "external"):
                update["department"] = "admin"
        elif role_lower in ("partner", "client"):
            update["user_type"] = role_lower

    if "status" in update and update["status"] in ("active", "inactive", "suspended"):
        if update.get("user_type") == "internal" or user.get("user_type") == "internal":
            update["employment_status"] = update["status"]

    if "email" in data and data["email"] is not None:
        normalized_email = str(data["email"]).strip().lower()
        if not normalized_email or "@" not in normalized_email:
            raise HTTPException(status_code=400, detail="Valid email address is required")
        current_email = str(user.get("email") or "").strip().lower()
        if normalized_email != current_email:
            conflict = await users_col.find_one(
                {
                    "email": {"$regex": f"^{re.escape(normalized_email)}$", "$options": "i"},
                    "id": {"$ne": user_id},
                },
                {"_id": 0, "id": 1, "name": 1, "role": 1, "rbac_role": 1, "status": 1, "employment_status": 1},
            )
            if conflict:
                conflict_role = conflict.get("rbac_role") or conflict.get("role") or "user"
                conflict_status = conflict.get("employment_status") or conflict.get("status") or "active"
                raise HTTPException(
                    status_code=400,
                    detail=f"Email '{normalized_email}' is already used by {conflict.get('name', 'another account')} ({conflict_role}, {conflict_status})",
                )
        update["email"] = normalized_email

    # Track commission rate changes with effective date
    if "commission_rate" in data and data["commission_rate"] != user.get("commission_rate"):
        old_rate = user.get("commission_rate", 0)
        new_rate = data["commission_rate"]
        effective_date = data.get("commission_effective_date", datetime.now(timezone.utc).isoformat())

        history_entry = {
            "old_rate": old_rate,
            "new_rate": new_rate,
            "effective_from": effective_date,
            "changed_at": datetime.now(timezone.utc).isoformat(),
            "changed_by": current_user["id"]
        }

        update["commission_rate"] = new_rate

        try:
            await users_col.update_one({"id": user_id}, {
                "$set": update,
                "$push": {"commission_rate_history": history_entry}
            })
        except DuplicateKeyError:
            raise HTTPException(status_code=400, detail="Email already exists on another account")

        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()), "user_id": current_user["id"],
            "action": "commission_rate_changed", "entity_type": "user",
            "entity_id": user_id, "new_value": {
                "old_rate": old_rate, "new_rate": new_rate,
                "effective_from": effective_date, "user_name": user.get("name")
            }, "created_at": datetime.now(timezone.utc)
        })

        return {"message": f"User updated. Commission rate changed from {old_rate}% to {new_rate}% (effective {effective_date})"}

    if update:
        try:
            await users_col.update_one({"id": user_id}, {"$set": update})
        except DuplicateKeyError:
            raise HTTPException(status_code=400, detail="Email already exists on another account")
    return {"message": "User updated"}


@router.delete("/{user_id}")
async def delete_user(user_id: str, current_user: dict = Depends(get_current_user)):
    if not _is_admin_actor(current_user):
        raise HTTPException(status_code=403, detail="Admin only")
    if user_id == current_user.get("id"):
        raise HTTPException(status_code=400, detail="You cannot delete your own account")

    lookup = _build_user_lookup(user_id)
    target = await users_col.find_one(lookup, {"id": 1, "name": 1, "email": 1, "role": 1, "rbac_role": 1})
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    if target.get("id") and target["id"] == current_user.get("id"):
        raise HTTPException(status_code=400, detail="You cannot delete your own account")

    target_email = str(target.get("email") or "").strip().lower()
    target_role = str(target.get("rbac_role") or target.get("role") or "").strip().lower()
    if target_email == "admin@leamss.com" or target_role in _ADMIN_ROLE_SET:
        raise HTTPException(status_code=403, detail="Primary Admin accounts cannot be deleted")

    del_clauses = [{"_id": target["_id"]}]
    if target.get("id"):
        del_clauses.append({"id": target["id"]})
    await users_col.delete_many({"$or": del_clauses})
    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "action": "user_deleted",
        "entity_type": "user",
        "entity_id": target.get("id") or user_id,
        "new_value": {"user_name": target.get("name"), "user_email": target.get("email"), "user_role": target_role},
        "created_at": datetime.now(timezone.utc),
    })
    return {"message": f"User {target.get('name') or target.get('email') or user_id} deleted permanently"}


@router.put("/{user_id}/reset-password")
async def reset_password(user_id: str, data: dict, current_user: dict = Depends(get_current_user)):
    """Admin reset user password"""
    if not _is_admin_actor(current_user):
        raise HTTPException(status_code=403, detail="Admin only")

    user = await users_col.find_one({"id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    new_password = data.get("new_password")
    if not new_password or len(new_password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")

    hashed = get_password_hash(new_password)
    await users_col.update_one({"id": user_id}, {"$set": {"password": hashed}})

    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()), "user_id": current_user["id"],
        "action": "password_reset", "entity_type": "user",
        "entity_id": user_id, "new_value": {"user_name": user.get("name"), "user_email": user.get("email")},
        "created_at": datetime.now(timezone.utc)
    })

    return {"message": f"Password reset for {user.get('name', user_id)} ({user.get('email', '')})"}


@router.post("/{user_id}/reset-mfa")
async def reset_user_mfa(user_id: str, current_user: dict = Depends(get_current_user)):
    """Admin reset/remove MFA/2FA verification for an employee or user."""
    if current_user.get("role") not in ["admin", "admin_owner", "super_admin"]:
        raise HTTPException(status_code=403, detail="Admin only")
    
    user = await users_col.find_one({"id": user_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    await users_col.update_one(
        {"id": user_id},
        {"$set": {
            "two_fa_enabled": False,
            "two_fa_required": False,
            "two_fa_secret": None,
            "totp_verified_session": False,
            "mfa_verified": False,
        }}
    )
    
    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "action": "mfa_reset",
        "entity_type": "user",
        "entity_id": user_id,
        "new_value": {"user_name": user.get("name"), "user_email": user.get("email")},
        "created_at": datetime.now(timezone.utc)
    })
    
    return {"message": f"MFA / 2FA verification removed for {user.get('name')}"}

