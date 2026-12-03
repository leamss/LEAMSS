"""RBAC Admin Router — exposes roles, permissions catalog as REST endpoints.

Wraps the Phase 1 seeded data (departments, roles, permissions) for use by
the admin UI (Employee form, role pickers, permission matrix viewer).

Includes simple in-memory TTL cache for hot reads.
"""
import re
import time
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from datetime import datetime, timezone
from core.database import db, users_col, growth_pool_policy_col
from core.auth import get_current_user
from core.rbac.dependencies import require_any_permission
from core.growth_pool_engine import resolve_employee_level, NOT_ELIGIBLE_LEVEL_CODE

router = APIRouter(tags=["RBAC Admin"])

roles_col = db["roles"]
departments_col = db["departments"]
permissions_col = db["permissions"]


# ────────────────────────────────────────────────────────────
# Simple in-memory TTL cache (cleared on any role/dept update)
# ────────────────────────────────────────────────────────────
_CACHE: dict = {}
_TTL = {"roles": 300, "departments": 300, "permissions": 600}  # seconds


def _cache_get(key: str):
    entry = _CACHE.get(key)
    if not entry:
        return None
    if time.time() - entry["t"] > _TTL.get(key.split(":", 1)[0], 300):
        _CACHE.pop(key, None)
        return None
    return entry["v"]


def _cache_set(key: str, value):
    _CACHE[key] = {"t": time.time(), "v": value}


def invalidate_cache(prefix: str = None):
    """Drop all cache entries (or those with a prefix)."""
    if prefix is None:
        _CACHE.clear()
    else:
        for k in list(_CACHE.keys()):
            if k.startswith(prefix):
                _CACHE.pop(k, None)


def _hierarchy_from_level(level_code: str) -> int:
    mapping = {
        "L1": 1,
        "L2": 2,
        "L3": 3,
        NOT_ELIGIBLE_LEVEL_CODE: 6,
    }
    if level_code in mapping:
        return mapping[level_code]
    upper = str(level_code or "").strip().upper()
    if upper.startswith("L") and upper[1:].isdigit():
        return max(1, min(6, int(upper[1:])))
    return 1


def _normalize_level_code(raw: Optional[str]) -> str:
    if not raw:
        return "L1"
    upper = str(raw).strip().upper()
    if upper in ("NOT ELIGIBLE", "NOT_ELIGIBLE", "INELIGIBLE", "NE", "N/A"):
        return NOT_ELIGIBLE_LEVEL_CODE
    if upper.startswith("L") and upper[1:].isdigit():
        return upper
    return str(raw).strip()


class RoleCreatePayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    department: str = Field(..., min_length=1)
    growth_pool_level: str = Field(default="L1")  # "L1" | "L2" | "L3" | "Not Eligible"
    key: Optional[str] = None
    description: Optional[str] = ""
    hierarchy_level: Optional[int] = Field(None, ge=0, le=10)
    copy_permissions_from: Optional[str] = None
    reports_to_roles: Optional[List[str]] = None
    permissions: Optional[List[str]] = None


class RoleUpdatePayload(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=100)
    department: Optional[str] = None
    growth_pool_level: Optional[str] = None
    description: Optional[str] = None
    hierarchy_level: Optional[int] = Field(None, ge=0, le=10)
    reports_to_roles: Optional[List[str]] = None
    permissions: Optional[List[str]] = None
    ui_modules: Optional[List[str]] = None
    is_active: Optional[bool] = None


def _serialize_role(r: dict) -> dict:
    out = {k: v for k, v in r.items() if k != "_id"}
    if not out.get("growth_pool_level"):
        out["growth_pool_level"] = resolve_employee_level(
            designation=out.get("name"),
            rbac_role=out.get("key"),
            role=out.get("key"),
        )
    for f in ("created_at", "updated_at"):
        if isinstance(out.get(f), datetime):
            out[f] = out[f].isoformat()
    return out


def _serialize_permission(p: dict) -> dict:
    out = {k: v for k, v in p.items() if k != "_id"}
    if isinstance(out.get("created_at"), datetime):
        out["created_at"] = out["created_at"].isoformat()
    return out


# ════════════════════════════════════════════════════════════
# ROLES ENDPOINTS
# ════════════════════════════════════════════════════════════
@router.get("/roles")
async def list_roles(
    department: Optional[str] = None,
    user_type: Optional[str] = None,
    is_system: Optional[bool] = None,
    hide_admin: bool = True,
    current_user: dict = Depends(require_any_permission("user.view.all", "employee.view.all", "system.update.any")),
):
    """List all active roles. Filters: department, user_type, is_system, hide_admin.

    Sorted by hierarchy_level descending (heads first).
    """
    cache_key = f"roles:{department}:{user_type}:{is_system}:{hide_admin}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    query = {"is_active": True}
    if department:
        query["department"] = department
    if user_type:
        query["user_type"] = user_type
    if is_system is not None:
        query["is_system"] = is_system
    if hide_admin:
        query["key"] = {"$ne": "admin_owner"}

    items = []
    async for r in roles_col.find(query, {"_id": 0}).sort([("hierarchy_level", -1), ("name", 1)]):
        items.append(_serialize_role(r))

    _cache_set(cache_key, items)
    return items


@router.get("/roles/by-department/{department_key}")
async def roles_by_department(
    department_key: str,
    current_user: dict = Depends(require_any_permission("user.view.all", "employee.view.all", "system.update.any")),
):
    """Roles filtered by department — used in cascading dropdowns."""
    cache_key = f"roles:dept:{department_key}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    # Verify dept exists
    dept = await departments_col.find_one({"key": department_key}, {"_id": 0, "key": 1})
    if not dept:
        raise HTTPException(status_code=404, detail=f"Department '{department_key}' not found")

    items = []
    async for r in roles_col.find(
        {"department": department_key, "is_active": True, "key": {"$ne": "admin_owner"}},
        {"_id": 0},
    ).sort("hierarchy_level", -1):
        items.append(_serialize_role(r))

    _cache_set(cache_key, items)
    return items


@router.get("/roles/{role_key}")
async def get_role(
    role_key: str,
    current_user: dict = Depends(require_any_permission("user.view.all", "employee.view.all", "system.update.any")),
):
    """Full role detail with user count + permissions grouped by category."""
    role = await roles_col.find_one({"key": role_key}, {"_id": 0})
    if not role:
        raise HTTPException(status_code=404, detail=f"Role '{role_key}' not found")

    # Live user count in this role
    user_count = await users_col.count_documents({"rbac_role": role_key, "status": "active"})

    # Group permissions by category
    perm_keys = role.get("permissions", [])
    grouped: dict = {}
    if perm_keys:
        # Wildcard handling
        if perm_keys == ["*"]:
            grouped["wildcard"] = [{"key": "*", "display_name": "All Permissions (Owner)"}]
        else:
            async for p in permissions_col.find({"key": {"$in": perm_keys}}, {"_id": 0}):
                cat = p.get("category", "other")
                grouped.setdefault(cat, []).append({
                    "key": p["key"],
                    "display_name": p.get("display_name", p["key"]),
                    "risk_level": p.get("risk_level", "low"),
                    "requires_2fa": p.get("requires_2fa", False),
                })
            # Sort each group
            for cat in grouped:
                grouped[cat].sort(key=lambda x: x["key"])

    return {
        **_serialize_role(role),
        "user_count": user_count,
        "permissions_grouped": grouped,
        "total_permissions": len(perm_keys),
        "total_ui_modules": len(role.get("ui_modules", [])),
    }


@router.post("/roles")
async def create_role(
    payload: RoleCreatePayload,
    current_user: dict = Depends(require_any_permission("system.update.any", "employee.update.all", "user.update.any")),
):
    """Creates a new department role with an assigned Growth Pool level (L1, L2, L3, Not Eligible)."""
    dept = await departments_col.find_one({"key": payload.department}, {"_id": 0})
    if not dept:
        raise HTTPException(status_code=404, detail=f"Department '{payload.department}' not found")

    raw_level = payload.growth_pool_level
    if "growth_pool_level" not in getattr(payload, "model_fields_set", set()) and payload.hierarchy_level is not None:
        h_to_lvl = {1: "L1", 2: "L2", 3: "L3", 4: "L3", 5: NOT_ELIGIBLE_LEVEL_CODE, 6: NOT_ELIGIBLE_LEVEL_CODE}
        raw_level = h_to_lvl.get(payload.hierarchy_level, "L1")

    level_code = _normalize_level_code(raw_level)
    policy_doc = await growth_pool_policy_col.find_one({"is_active": True}, {"_id": 0, "level_factors": 1}) or {}
    valid_levels = {lf.get("level_code") for lf in policy_doc.get("level_factors", []) if lf.get("level_code")}
    if valid_levels and level_code not in valid_levels:
        raise HTTPException(status_code=400, detail=f"Invalid growth_pool_level '{level_code}'. Valid levels: {sorted(valid_levels)}")

    raw_slug = payload.key or payload.name
    role_key = re.sub(r"[^a-z0-9]+", "_", raw_slug.strip().lower()).strip("_")
    if not role_key:
        raise HTTPException(status_code=400, detail="Role key could not be generated from name")

    existing = await roles_col.find_one({"key": role_key}, {"_id": 0, "key": 1, "is_active": 1})
    if existing and existing.get("is_active") is not False:
        # Try department-prefixed key if caller didn't supply explicit key
        if payload.key:
            raise HTTPException(status_code=400, detail=f"Role key '{role_key}' already exists")
        role_key = f"{payload.department}_{role_key}"
        prefixed_existing = await roles_col.find_one({"key": role_key}, {"_id": 0, "key": 1, "is_active": 1})
        if prefixed_existing and prefixed_existing.get("is_active") is not False:
            raise HTTPException(status_code=400, detail=f"Role '{payload.name}' already exists in this department")
    if existing and existing.get("is_active") is False:
        await roles_col.delete_one({"key": role_key})
    elif existing and prefixed_existing and prefixed_existing.get("is_active") is False:
        await roles_col.delete_one({"key": role_key})

    h_level = payload.hierarchy_level if payload.hierarchy_level is not None else _hierarchy_from_level(level_code)

    dept_roles = []
    async for dr in roles_col.find({"department": payload.department, "is_active": True}, {"_id": 0}):
        dept_roles.append(dr)

    # Inherit base permissions & ui_modules from a template role in the same department
    template_role = None
    if payload.copy_permissions_from:
        template_role = await roles_col.find_one({"key": payload.copy_permissions_from}, {"_id": 0})
    if not template_role and dept_roles:
        template_role = min(dept_roles, key=lambda r: abs(int(r.get("hierarchy_level", 1)) - h_level))

    if payload.permissions is not None:
        permissions = list(dict.fromkeys([p.strip() for p in payload.permissions if p and p.strip()]))
    else:
        permissions = list(template_role.get("permissions", [])) if template_role else []
    ui_modules = list(template_role.get("ui_modules", [])) if template_role else [
        "my_profile", "my_tasks", "my_attendance", "my_leaves", "my_payslips",
        "my_documents", "my_assets", "my_onboarding", "my_reimbursements", "announcements", "policies",
    ]
    if payload.reports_to_roles is not None:
        reports_to_roles = payload.reports_to_roles
    else:
        higher_roles = sorted(
            [r for r in dept_roles if int(r.get("hierarchy_level", 1)) > h_level],
            key=lambda r: int(r.get("hierarchy_level", 1)),
        )
        higher_keys = [r["key"] for r in higher_roles if r.get("key")]
        reports_to_roles = list(dict.fromkeys([*higher_keys, "admin_owner"]))

    now = datetime.now(timezone.utc)
    doc = {
        "key": role_key,
        "name": payload.name.strip(),
        "department": payload.department,
        "user_type": "internal",
        "hierarchy_level": h_level,
        "growth_pool_level": level_code,
        "description": (payload.description or f"{payload.name.strip()} ({level_code})").strip(),
        "permissions": permissions,
        "ui_modules": ui_modules,
        "reports_to_roles": reports_to_roles,
        "can_manage_roles": [],
        "is_system": False,
        "is_active": True,
        "created_by": current_user.get("id"),
        "created_at": now,
        "updated_at": now,
    }
    await roles_col.insert_one(doc)
    invalidate_cache()
    return {"status": "success", "message": f"Role '{doc['name']}' created with level {level_code}", "role": _serialize_role(doc)}


@router.patch("/roles/{role_key}")
async def update_role(
    role_key: str,
    payload: RoleUpdatePayload,
    current_user: dict = Depends(require_any_permission("system.update.any", "employee.update.all", "user.update.any")),
):
    """Updates an existing role (including its Growth Pool level) and syncs non-overridden employees."""
    role = await roles_col.find_one({"key": role_key}, {"_id": 0})
    if not role:
        raise HTTPException(status_code=404, detail=f"Role '{role_key}' not found")

    updates = {}
    if payload.name is not None:
        updates["name"] = payload.name.strip()
    if payload.description is not None:
        updates["description"] = payload.description.strip()
    if payload.department is not None:
        dept = await departments_col.find_one({"key": payload.department}, {"_id": 0, "key": 1})
        if not dept:
            raise HTTPException(status_code=404, detail=f"Department '{payload.department}' not found")
        updates["department"] = payload.department
    if payload.growth_pool_level is not None:
        lvl = _normalize_level_code(payload.growth_pool_level)
        policy_doc = await growth_pool_policy_col.find_one({"is_active": True}, {"_id": 0, "level_factors": 1}) or {}
        valid_levels = {lf.get("level_code") for lf in policy_doc.get("level_factors", []) if lf.get("level_code")}
        if valid_levels and lvl not in valid_levels:
            raise HTTPException(status_code=400, detail=f"Invalid growth_pool_level '{lvl}'. Valid levels: {sorted(valid_levels)}")
        updates["growth_pool_level"] = lvl
        if payload.hierarchy_level is None and role.get("key") != "admin_owner":
            updates["hierarchy_level"] = _hierarchy_from_level(lvl)
    if payload.hierarchy_level is not None:
        updates["hierarchy_level"] = payload.hierarchy_level
    if payload.reports_to_roles is not None:
        updates["reports_to_roles"] = list(dict.fromkeys([r.strip() for r in payload.reports_to_roles if r and r.strip()]))
    if payload.permissions is not None:
        if role.get("key") == "admin_owner":
            updates["permissions"] = ["*"]
        else:
            updates["permissions"] = list(dict.fromkeys([p.strip() for p in payload.permissions if p and p.strip()]))
    if payload.ui_modules is not None:
        updates["ui_modules"] = list(dict.fromkeys([m.strip() for m in payload.ui_modules if m and m.strip()]))
    if payload.is_active is not None:
        if role.get("key") == "admin_owner" and payload.is_active is False:
            raise HTTPException(status_code=400, detail="Cannot deactivate admin_owner role")
        updates["is_active"] = payload.is_active

    if not updates:
        return {"status": "success", "message": "No changes", "role": _serialize_role(role)}

    updates["updated_at"] = datetime.now(timezone.utc)
    await roles_col.update_one({"key": role_key}, {"$set": updates})

    # Sync Growth Pool level to active employees on this role (unless manually overridden)
    if "growth_pool_level" in updates:
        await users_col.update_many(
            {"rbac_role": role_key, "level_grade_manual_override": {"$ne": True}},
            {"$set": {"level_grade": updates["growth_pool_level"]}},
        )

    # Sync updated base permissions to employees on this role (preserving custom grants/revocations)
    if "permissions" in updates:
        base_perms = updates["permissions"]
        if base_perms == ["*"]:
            await users_col.update_many({"rbac_role": role_key}, {"$set": {"permissions": ["*"]}})
        else:
            async for u in users_col.find(
                {"rbac_role": role_key},
                {"_id": 0, "id": 1, "custom_permissions_granted": 1, "custom_permissions_revoked": 1},
            ):
                granted = u.get("custom_permissions_granted") or []
                revoked = set(u.get("custom_permissions_revoked") or [])
                effective = [p for p in dict.fromkeys([*base_perms, *granted]) if p not in revoked]
                await users_col.update_one({"id": u["id"]}, {"$set": {"permissions": effective}})

    invalidate_cache()
    updated = await roles_col.find_one({"key": role_key}, {"_id": 0})
    if "growth_pool_level" in updates or "department" in updates:
        from routers.growth_pool import auto_recalculate_open_pools
        await auto_recalculate_open_pools(
            current_user=current_user,
            reason=f"Role '{updated['name']}' updated ({updated.get('growth_pool_level')})",
        )
    return {"status": "success", "message": f"Role '{updated['name']}' updated", "role": _serialize_role(updated)}


@router.delete("/roles/{role_key}")
async def deactivate_role(
    role_key: str,
    current_user: dict = Depends(require_any_permission("system.update.any", "employee.update.all", "user.update.any")),
):
    """Deletes or deactivates a custom role if no active employees are assigned to it."""
    role = await roles_col.find_one({"key": role_key}, {"_id": 0})
    if not role:
        raise HTTPException(status_code=404, detail=f"Role '{role_key}' not found")
    if role.get("key") == "admin_owner" or role.get("is_system"):
        raise HTTPException(status_code=400, detail="System-protected roles cannot be deleted")

    active_count = await users_col.count_documents({
        "$or": [{"rbac_role": role_key}, {"role": role_key}],
        "status": {"$ne": "inactive"},
        "employment_status": {"$nin": ["inactive", "terminated", "resigned"]},
    })
    if active_count > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete role: {active_count} active employee(s) currently assigned")

    total_refs = await users_col.count_documents({"$or": [{"rbac_role": role_key}, {"role": role_key}]})
    if total_refs == 0:
        await roles_col.delete_one({"key": role_key})
        msg = f"Role '{role.get('name')}' deleted"
    else:
        await roles_col.update_one({"key": role_key}, {"$set": {"is_active": False, "updated_at": datetime.now(timezone.utc)}})
        msg = f"Role '{role.get('name')}' deactivated"
    invalidate_cache()
    return {"status": "success", "message": msg}


# ════════════════════════════════════════════════════════════
# PERMISSIONS ENDPOINTS
# ════════════════════════════════════════════════════════════
@router.get("/permissions")
async def list_permissions(
    resource: Optional[str] = None,
    risk_level: Optional[str] = None,
    grouped: bool = Query(True, description="Return permissions grouped by category"),
    current_user: dict = Depends(require_any_permission("system.update.any", "user.view.all", "employee.update.all", "employee.view.all")),
):
    """List all permissions in the catalog. Admin-only by default."""
    cache_key = f"permissions:{resource}:{risk_level}:{grouped}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    query = {}
    if resource:
        query["resource"] = resource
    if risk_level:
        query["risk_level"] = risk_level

    items = []
    async for p in permissions_col.find(query, {"_id": 0}).sort([("category", 1), ("key", 1)]):
        items.append(_serialize_permission(p))

    if grouped:
        groups: dict = {}
        for p in items:
            cat = p.get("category", "other")
            groups.setdefault(cat, []).append(p)
        result = {"grouped": groups, "total": len(items)}
    else:
        result = {"items": items, "total": len(items)}

    _cache_set(cache_key, result)
    return result
