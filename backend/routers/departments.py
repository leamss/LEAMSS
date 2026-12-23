"""Departments Router — Phase 2 Employee Portal"""
import re
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime, timezone

from core.database import db, users_col
from core.auth import get_current_user
from core.rbac.dependencies import require_any_permission
from core.growth_pool_engine import resolve_employee_level

router = APIRouter(prefix="/departments", tags=["Departments"])

departments_col = db["departments"]
roles_col = db["roles"]


class DepartmentCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    key: Optional[str] = None
    description: Optional[str] = ""
    head_user_id: Optional[str] = None
    color: Optional[str] = "#0f766e"
    icon: Optional[str] = "Building2"


class DepartmentUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    head_user_id: Optional[str] = None
    color: Optional[str] = None
    icon: Optional[str] = None


def _invalidate_rbac_cache():
    try:
        from routers.rbac_admin import invalidate_cache
        invalidate_cache()
    except Exception:
        pass


@router.get("")
async def list_departments(current_user: dict = Depends(get_current_user)):
    """List all departments with employee counts."""
    departments = []
    async for d in departments_col.find({}, {"_id": 0}).sort("name", 1):
        # Count employees in this department
        count = await users_col.count_documents({
            "user_type": "internal",
            "department": d["key"],
            "employment_status": "active",
        })
        # Get head info
        head = None
        if d.get("head_user_id"):
            h = await users_col.find_one(
                {"id": d["head_user_id"]},
                {"_id": 0, "id": 1, "name": 1, "designation": 1, "email": 1, "avatar_url": 1}
            )
            if h:
                head = h

        if isinstance(d.get("created_at"), datetime):
            d["created_at"] = d["created_at"].isoformat()

        role_count = await roles_col.count_documents({
            "department": d["key"],
            "is_active": True,
            "key": {"$ne": "admin_owner"},
        })
        departments.append({**d, "employee_count": count, "role_count": role_count, "head": head})

    return departments


@router.get("/{dept_key}")
async def get_department(dept_key: str, current_user: dict = Depends(get_current_user)):
    d = await departments_col.find_one({"key": dept_key}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Department not found")
    if isinstance(d.get("created_at"), datetime):
        d["created_at"] = d["created_at"].isoformat()

    count = await users_col.count_documents({
        "user_type": "internal",
        "department": dept_key,
        "employment_status": "active",
    })
    head = None
    if d.get("head_user_id"):
        h = await users_col.find_one(
            {"id": d["head_user_id"]},
            {"_id": 0, "id": 1, "name": 1, "designation": 1, "email": 1, "avatar_url": 1}
        )
        if h:
            head = h
    return {**d, "employee_count": count, "head": head}


@router.get("/{dept_key}/employees")
async def list_dept_employees(
    dept_key: str,
    current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all", "employee.view.dept")),
):
    items = []
    async for u in users_col.find(
        {"user_type": "internal", "department": dept_key},
        {"_id": 0, "password": 0},
    ).sort("name", 1):
        for f in ("created_at", "date_of_joining"):
            if isinstance(u.get(f), datetime):
                u[f] = u[f].isoformat()
        items.append(u)
    return items


@router.get("/{dept_key}/roles")
async def list_dept_roles(dept_key: str, current_user: dict = Depends(get_current_user)):
    """All roles available for this department (used in Add Employee form)."""
    items = []
    async for r in roles_col.find(
        {"department": dept_key, "is_active": True},
        {"_id": 0}
    ).sort("hierarchy_level", -1):
        if not r.get("growth_pool_level"):
            r["growth_pool_level"] = resolve_employee_level(
                designation=r.get("name"),
                rbac_role=r.get("key"),
                role=r.get("key"),
            )
        for f in ("created_at", "updated_at"):
            if isinstance(r.get(f), datetime):
                r[f] = r[f].isoformat()
        items.append(r)
    return items


@router.post("")
async def create_department(
    payload: DepartmentCreate,
    current_user: dict = Depends(require_any_permission("system.update.any", "employee.update.all", "user.update.any")),
):
    """Create a new department."""
    name = payload.name.strip()
    if len(name) < 2:
        raise HTTPException(status_code=400, detail="Department name must be at least 2 characters")

    raw_slug = payload.key or name
    dept_key = re.sub(r"[^a-z0-9]+", "_", raw_slug.strip().lower()).strip("_")
    if not dept_key or dept_key.startswith("_"):
        raise HTTPException(status_code=400, detail="Department key could not be generated from name")

    existing_key = await departments_col.find_one({"key": dept_key}, {"_id": 0, "key": 1})
    if existing_key:
        raise HTTPException(status_code=409, detail=f"Department key '{dept_key}' already exists")

    existing_name = await departments_col.find_one(
        {"name": {"$regex": f"^{re.escape(name)}$", "$options": "i"}},
        {"_id": 0, "name": 1},
    )
    if existing_name:
        raise HTTPException(status_code=409, detail=f"Department '{name}' already exists")

    head_id = payload.head_user_id.strip() if payload.head_user_id else None
    if head_id:
        head = await users_col.find_one({"id": head_id}, {"_id": 0, "id": 1})
        if not head:
            raise HTTPException(status_code=400, detail="Head user not found")

    now = datetime.now(timezone.utc)
    doc = {
        "key": dept_key,
        "name": name,
        "description": (payload.description or "").strip(),
        "head_user_id": head_id,
        "color": (payload.color or "#0f766e").strip() or "#0f766e",
        "icon": (payload.icon or "Building2").strip() or "Building2",
        "is_system": False,
        "created_by": current_user.get("id"),
        "created_at": now,
        "updated_at": now,
    }
    await departments_col.insert_one(dict(doc))
    _invalidate_rbac_cache()
    doc["created_at"] = now.isoformat()
    doc["updated_at"] = now.isoformat()
    return {
        "message": f"Department '{name}' created",
        "department": {**doc, "employee_count": 0, "role_count": 0, "head": None},
    }


@router.patch("/{dept_key}")
async def update_department(
    dept_key: str,
    payload: DepartmentUpdate,
    current_user: dict = Depends(require_any_permission("employee.update.all", "user.update.any", "system.update.any")),
):
    d = await departments_col.find_one({"key": dept_key}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Department not found")

    raw_updates = payload.model_dump(exclude_unset=True)
    updates = {}
    for k, v in raw_updates.items():
        if k == "head_user_id":
            updates[k] = v or None
        elif k == "name":
            if not v or len(str(v).strip()) < 2:
                raise HTTPException(status_code=400, detail="Department name must be at least 2 characters")
            updates[k] = str(v).strip()
        elif v is not None:
            updates[k] = v.strip() if isinstance(v, str) else v

    if not updates:
        return {"message": "No changes"}

    # Validate head_user_id exists
    if updates.get("head_user_id"):
        head = await users_col.find_one({"id": updates["head_user_id"]}, {"_id": 0, "id": 1})
        if not head:
            raise HTTPException(status_code=400, detail="Head user not found")

    updates["updated_at"] = datetime.now(timezone.utc)
    await departments_col.update_one({"key": dept_key}, {"$set": updates})
    _invalidate_rbac_cache()

    return {"message": "Department updated", "updated_fields": list(updates.keys())}


@router.delete("/{dept_key}")
async def delete_department(
    dept_key: str,
    force: bool = Query(False, description="Deactivate empty roles in this department when deleting"),
    current_user: dict = Depends(require_any_permission("system.update.any", "employee.update.all", "user.update.any")),
):
    """Delete a department if no active employees belong to it."""
    if dept_key == "admin":
        raise HTTPException(status_code=400, detail="Core Administration department cannot be deleted")
    d = await departments_col.find_one({"key": dept_key}, {"_id": 0})
    if not d:
        raise HTTPException(status_code=404, detail="Department not found")

    active_emp_count = await users_col.count_documents({
        "user_type": "internal",
        "department": dept_key,
        "employment_status": {"$nin": ["inactive", "terminated", "resigned"]},
        "status": {"$ne": "inactive"},
    })
    if active_emp_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot delete department: {active_emp_count} active employee(s) are assigned. Reassign them first.",
        )

    active_role_count = await roles_col.count_documents({"department": dept_key, "is_active": True})
    if active_role_count > 0 and not force:
        raise HTTPException(
            status_code=400,
            detail=f"Department has {active_role_count} active role(s). Confirm force delete to remove them or reassign roles first.",
        )

    if active_role_count > 0 and force:
        await roles_col.delete_many({"department": dept_key})

    await departments_col.delete_one({"key": dept_key})
    _invalidate_rbac_cache()
    return {"status": "success", "message": f"Department '{d.get('name', dept_key)}' deleted"}


@router.get("/_meta/roles")
async def list_all_internal_roles(current_user: dict = Depends(get_current_user)):
    """Cross-department lookup of all internal roles (used in form when no dept selected)."""
    items = []
    async for r in roles_col.find(
        {"user_type": "internal", "is_active": True},
        {"_id": 0, "key": 1, "name": 1, "department": 1, "hierarchy_level": 1, "growth_pool_level": 1, "description": 1}
    ).sort([("department", 1), ("hierarchy_level", -1)]):
        if not r.get("growth_pool_level"):
            r["growth_pool_level"] = resolve_employee_level(
                designation=r.get("name"),
                rbac_role=r.get("key"),
                role=r.get("key"),
            )
        items.append(r)
    return items
