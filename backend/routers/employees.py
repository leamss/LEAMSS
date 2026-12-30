"""Employees Router — Phase 2 Employee Portal

Provides CRUD + role mgmt + org chart for internal employees.
Permissions are gated via the RBAC Phase 1 catalog.
"""
import uuid
import secrets
import string
from datetime import datetime, timezone, timedelta
from typing import Optional, List
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field

from core.database import db, users_col
from core.auth import get_current_user, get_password_hash, resolve_effective_ui_modules
from core.rbac.dependencies import require_any_permission
from core.rbac.permission_service import PermissionService
from core.growth_pool_engine import resolve_employee_level

router = APIRouter(prefix="/employees", tags=["Employees"])

departments_col = db["departments"]
roles_col = db["roles"]
teams_col = db["teams"]
user_role_history_col = db["user_role_history"]
activity_log_col = db["activity_log"]
notifications_col = db["notifications"]


# ────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────
async def _next_employee_id() -> str:
    year = datetime.now(timezone.utc).year
    prefix = f"LMS-{year}-"
    nums = []
    async for u in users_col.find({"employee_id": {"$regex": f"^{prefix}"}}, {"_id": 0, "employee_id": 1}):
        try:
            nums.append(int(u["employee_id"].split("-")[-1]))
        except (ValueError, IndexError):
            continue
    return f"{prefix}{(max(nums) + 1 if nums else 1):04d}"


def _gen_password(length: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%&*"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def _serialize_user(u: dict) -> dict:
    """Strip password + serialize datetimes."""
    out = {k: v for k, v in u.items() if k not in ("password", "_id")}
    out["ui_modules"] = resolve_effective_ui_modules(u)
    for f in ("created_at", "date_of_joining", "date_of_leaving", "last_password_change", "account_locked_until"):
        if isinstance(out.get(f), datetime):
            out[f] = out[f].isoformat()
    return out


async def _log_role_change(user_id: str, changed_from: Optional[str], changed_to: str, changed_by: str, reason: Optional[str] = None):
    await user_role_history_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "changed_from": changed_from,
        "changed_to": changed_to,
        "changed_by": changed_by,
        "reason": reason,
        "effective_date": datetime.now(timezone.utc),
        "created_at": datetime.now(timezone.utc),
    })


# ────────────────────────────────────────────────────────────
# Models
# ────────────────────────────────────────────────────────────
class EmployeeCreate(BaseModel):
    # Basic
    name: str = Field(min_length=2)
    email: EmailStr
    mobile: Optional[str] = ""
    date_of_birth: Optional[str] = None
    # Employment
    department: Optional[str] = None
    role: str  # rbac_role key
    designation: Optional[str] = None
    level_grade: Optional[str] = None
    reports_to: Optional[str] = None
    team_id: Optional[str] = None
    date_of_joining: Optional[str] = None
    employment_type: str = "full_time"
    work_mode: str = "onsite"
    work_location: Optional[str] = None
    # Access
    password: Optional[str] = None  # auto-gen if absent
    send_welcome_email: bool = True
    require_2fa: Optional[bool] = None
    # Initial Salary Structure (decided at employee creation; Govt statutory rules predefined)
    salary_structure: Optional[dict] = None


class EmployeeUpdate(BaseModel):
    name: Optional[str] = None
    mobile: Optional[str] = None
    designation: Optional[str] = None
    reports_to: Optional[str] = None
    reporting_manager_id: Optional[str] = None
    team_id: Optional[str] = None
    department: Optional[str] = None
    role: Optional[str] = None
    rbac_role: Optional[str] = None
    level_grade: Optional[str] = None
    date_of_joining: Optional[str] = None
    date_of_birth: Optional[str] = None
    gender: Optional[str] = None
    work_location: Optional[str] = None
    work_mode: Optional[str] = None
    employment_type: Optional[str] = None
    employment_status: Optional[str] = None
    status: Optional[str] = None
    user_type: Optional[str] = None
    address: Optional[str] = None
    pan_number: Optional[str] = None
    uan_number: Optional[str] = None
    bank_account: Optional[dict] = None
    emergency_contact: Optional[dict] = None
    avatar_url: Optional[str] = None


async def _resolve_manager_doc(raw_ref: Optional[str]) -> Optional[dict]:
    if raw_ref is None:
        return None
    ref = str(raw_ref).strip()
    if not ref or ref.lower() in ("none", "null"):
        return None
    import re
    return await users_col.find_one(
        {
            "$or": [
                {"id": ref},
                {"employee_id": ref},
                {"email": {"$regex": f"^{re.escape(ref)}$", "$options": "i"}},
            ]
        },
        {"_id": 0, "id": 1, "name": 1, "email": 1, "employee_id": 1},
    )


# Phase 21.B — Self-service section update payload
class SelfProfileSection(BaseModel):
    # personal (subset)
    mobile: Optional[str] = None
    alt_contact: Optional[str] = None
    address: Optional[dict] = None  # {line1, line2, city, state, pincode, country}
    # bank (HR will verify)
    bank_account: Optional[dict] = None  # {account_number, ifsc, bank_name, holder_name}
    pan_number: Optional[str] = None
    # emergency contact
    emergency_contact: Optional[dict] = None  # {name, relation, mobile, alt_mobile}
    # preferences
    avatar_url: Optional[str] = None
    work_location: Optional[str] = None


class RoleChange(BaseModel):
    new_role: str
    new_department: Optional[str] = None
    new_designation: Optional[str] = None
    reason: Optional[str] = None
    effective_date: Optional[str] = None  # ISO date string


# ────────────────────────────────────────────────────────────
# Endpoints
# ────────────────────────────────────────────────────────────
@router.get("")
async def list_employees(
    department: Optional[str] = None,
    role: Optional[str] = None,
    status: Optional[str] = None,
    search: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all")),
):
    and_clauses = [{
        "$or": [
            {"user_type": "internal"},
            {"employee_id": {"$exists": True, "$ne": None, "$ne": ""}},
            {"department": {"$exists": True, "$ne": None, "$ne": ""}},
            {"rbac_role": {"$exists": True, "$ne": None, "$ne": ""}},
            {"role": {"$in": [
                "sales_executive", "sr_sales_executive", "sales_counsellor",
                "sales_manager", "sales_head", "employee", "hr", "operations",
                "case_manager", "salesperson"
            ]}}
        ]
    }]
    if department:
        if department == "unassigned":
            and_clauses.append({"$or": [{"department": {"$exists": False}}, {"department": None}, {"department": ""}]})
        else:
            and_clauses.append({"department": department})
    if role:
        if role == "unassigned":
            and_clauses.append({"$or": [{"rbac_role": {"$exists": False}}, {"rbac_role": None}, {"rbac_role": ""}]})
        else:
            and_clauses.append({"rbac_role": role})
    if status:
        if status == "active":
            and_clauses.append({
                "$or": [
                    {"employment_status": "active"},
                    {"employment_status": {"$in": [None, ""]}, "status": "active"},
                    {"employment_status": {"$exists": False}, "status": "active"},
                ]
            })
        elif status == "on_leave":
            and_clauses.append({"employment_status": "on_leave"})
        elif status == "inactive":
            and_clauses.append({
                "$or": [
                    {"employment_status": {"$in": ["inactive", "terminated", "resigned"]}},
                    {"status": "inactive"},
                ]
            })
        else:
            and_clauses.append({"$or": [{"employment_status": status}, {"status": status}]})
    if search:
        and_clauses.append({
            "$or": [
                {"name": {"$regex": search, "$options": "i"}},
                {"email": {"$regex": search, "$options": "i"}},
                {"employee_id": {"$regex": search, "$options": "i"}},
            ]
        })
    query = and_clauses[0] if len(and_clauses) == 1 else {"$and": and_clauses}
    cursor = users_col.find(query, {"_id": 0, "password": 0}).skip(skip).limit(limit).sort("created_at", -1)
    items = [_serialize_user(u) async for u in cursor]
    total = await users_col.count_documents(query)
    return {"items": items, "total": total, "skip": skip, "limit": limit}


def _active_employee_filter(base: dict) -> dict:
    return {
        **base,
        "$or": [
            {"employment_status": "active"},
            {"employment_status": {"$exists": False}, "status": "active"},
            {"employment_status": None, "status": "active"},
            {"employment_status": "", "status": "active"},
        ],
    }


@router.get("/stats")
async def employees_stats(current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all"))):
    """Top-line employee & admin operational stats for dashboard."""
    base = {"user_type": "internal"}
    total = await users_col.count_documents(base)
    active = await users_col.count_documents(_active_employee_filter(base))
    on_leave = await users_col.count_documents({**base, "employment_status": "on_leave"})
    terminated = await users_col.count_documents({**base, "employment_status": {"$in": ["terminated", "resigned"]}})
    inactive = max(0, total - active - on_leave - terminated)

    # New this month (supports both datetime and YYYY-MM-DD strings)
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_start_str = month_start.strftime("%Y-%m-01")
    new_this_month = await users_col.count_documents({
        **base,
        "$or": [
            {"date_of_joining": {"$gte": month_start}},
            {"date_of_joining": {"$type": "string", "$gte": month_start_str}},
        ],
    })

    # Department display name lookup
    dept_names = {}
    async for d in departments_col.find({}, {"_id": 0, "key": 1, "name": 1}):
        if d.get("key"):
            dept_names[d["key"]] = d.get("name") or d["key"]

    # Department breakdown
    pipeline = [
        {"$match": base},
        {"$group": {"_id": "$department", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    dept_breakdown = []
    unassigned_department_count = 0
    async for d in users_col.aggregate(pipeline):
        raw_dept = d["_id"]
        if not raw_dept:
            unassigned_department_count += d["count"]
            dept_breakdown.append({
                "department": "unassigned",
                "department_name": "Unassigned",
                "count": d["count"],
            })
        else:
            dept_breakdown.append({
                "department": raw_dept,
                "department_name": dept_names.get(raw_dept) or raw_dept.replace("_", " ").title(),
                "count": d["count"],
            })

    # Merge any duplicate unassigned buckets if both None and "" existed
    merged_depts = {}
    for row in dept_breakdown:
        k = row["department"]
        if k in merged_depts:
            merged_depts[k]["count"] += row["count"]
        else:
            merged_depts[k] = row
    dept_breakdown = sorted(merged_depts.values(), key=lambda x: x["count"], reverse=True)

    # Role breakdown
    pipeline_role = [
        {"$match": base},
        {"$group": {"_id": "$rbac_role", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    role_breakdown = []
    async for r in users_col.aggregate(pipeline_role):
        role_key = r["_id"] or "unassigned"
        role_breakdown.append({"role": role_key, "count": r["count"]})

    # Missing manager hygiene check
    missing_manager_count = await users_col.count_documents({
        **base,
        "$or": [{"reports_to": {"$exists": False}}, {"reports_to": None}, {"reports_to": ""}],
    })

    # Today's live attendance summary (IST)
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    today_ist = datetime.now(ist_tz).date().isoformat()
    active_ids = [
        u["id"] async for u in users_col.find(_active_employee_filter(base), {"_id": 0, "id": 1}) if u.get("id")
    ]
    present_count = 0
    late_count = 0
    wfh_count = 0
    punched_ids = set()
    if active_ids:
        async for log in db["attendance_logs"].find(
            {"user_id": {"$in": active_ids}, "date": today_ist},
            {"_id": 0, "user_id": 1, "is_late": 1, "work_mode": 1},
        ):
            uid = log.get("user_id")
            if uid:
                punched_ids.add(uid)
            if log.get("is_late"):
                late_count += 1
            else:
                present_count += 1
            if log.get("work_mode") == "wfh":
                wfh_count += 1

    approved_leave_today_ids = set()
    if active_ids:
        async for lr in db["leave_requests"].find(
            {
                "user_id": {"$in": active_ids},
                "status": "approved",
                "from_date": {"$lte": today_ist},
                "to_date": {"$gte": today_ist},
            },
            {"_id": 0, "user_id": 1},
        ):
            if lr.get("user_id"):
                approved_leave_today_ids.add(lr["user_id"])

    not_punched_in = max(0, len(active_ids) - len(punched_ids | approved_leave_today_ids))

    # Pending admin/HR approvals across operational collections
    pending_leaves = await db["leave_requests"].count_documents({"status": {"$in": ["pending_l1", "pending_final"]}})
    pending_regularizations = await db["attendance_regularizations"].count_documents({"status": "pending"})
    pending_reimbursements = await db["reimbursement_claims"].count_documents(
        {"status": {"$in": ["submitted", "manager_approved"]}}
    )
    draft_payslips = await db["payslips"].count_documents({"status": "draft"})
    open_tickets = await db["tickets"].count_documents({"status": {"$in": ["open", "in_progress"]}})

    return {
        "total": total,
        "active": active,
        "on_leave": on_leave,
        "terminated": terminated,
        "inactive": inactive,
        "new_this_month": new_this_month,
        "unassigned_department_count": unassigned_department_count,
        "missing_manager_count": missing_manager_count,
        "department_breakdown": dept_breakdown,
        "role_breakdown": role_breakdown,
        "today_attendance": {
            "date": today_ist,
            "total_active": len(active_ids),
            "present": present_count,
            "late": late_count,
            "wfh": wfh_count,
            "on_leave": len(approved_leave_today_ids),
            "not_punched_in": not_punched_in,
        },
        "pending_approvals": {
            "leaves": pending_leaves,
            "regularizations": pending_regularizations,
            "reimbursements": pending_reimbursements,
            "draft_payslips": draft_payslips,
            "open_tickets": open_tickets,
        },
    }


def _sort_join_key(u: dict) -> str:
    val = u.get("date_of_joining") or u.get("created_at") or ""
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


@router.get("/recent")
async def recent_joiners(
    limit: int = 5,
    current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all")),
):
    items = [
        u async for u in users_col.find(
            _active_employee_filter({"user_type": "internal"}),
            {"_id": 0, "password": 0},
        )
    ]
    items.sort(key=_sort_join_key, reverse=True)
    return [_serialize_user(u) for u in items[:limit]]


@router.get("/org-chart")
async def org_chart(
    current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all", "team.view.all")),
):
    """Build hierarchical org chart from reports_to relationships."""
    users = []
    async for u in users_col.find({"user_type": "internal"}, {"_id": 0, "password": 0}):
        users.append({
            "id": u["id"],
            "name": u.get("name"),
            "email": u.get("email"),
            "employee_id": u.get("employee_id"),
            "designation": u.get("designation"),
            "department": u.get("department"),
            "rbac_role": u.get("rbac_role"),
            "avatar_url": u.get("avatar_url"),
            "reports_to": u.get("reports_to"),
            "employment_status": u.get("employment_status"),
            "children": [],
        })

    by_id = {u["id"]: u for u in users}
    roots = []
    for u in users:
        parent_id = u.get("reports_to")
        if parent_id and parent_id in by_id:
            by_id[parent_id]["children"].append(u)
        else:
            roots.append(u)

    return {"roots": roots, "total": len(users)}


_GLOBAL_ADMIN_ROLES = ["admin", "admin_owner", "super_admin", "superadmin"]
_GLOBAL_ADMIN_ROLES_LOWER = {r.lower() for r in _GLOBAL_ADMIN_ROLES}
_GLOBAL_ADMIN_ROLE_QUERY = [
    "admin", "Admin", "ADMIN",
    "admin_owner", "Admin_Owner", "ADMIN_OWNER",
    "super_admin", "Super_Admin", "SUPER_ADMIN",
    "superadmin", "SuperAdmin", "SUPERADMIN",
]


def _rank_from_level_code(level_code: Optional[str]) -> Optional[int]:
    if not level_code:
        return None
    upper = str(level_code).strip().upper()
    if upper in ("NOT ELIGIBLE", "NOT_ELIGIBLE", "INELIGIBLE", "NE", "N/A"):
        return 6
    if upper.startswith("L") and upper[1:].isdigit():
        return int(upper[1:])
    return None


def _role_hierarchy_rank(role_doc: Optional[dict]) -> int:
    if not role_doc:
        return 1
    h = role_doc.get("hierarchy_level")
    if isinstance(h, (int, float)) and h >= 0:
        return int(h)
    code_rank = _rank_from_level_code(role_doc.get("growth_pool_level"))
    return code_rank if code_rank is not None else 1


@router.get("/managers-for-role/{role_key}")
async def managers_for_role(
    role_key: str,
    level_grade: Optional[str] = Query(None, description="Optional employee Growth Pool level (e.g. L1, L2, L3)"),
    current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all", _legacy_role="admin")),
):
    """Return active users whose role or level can manage the given role.

    Always includes active global Admin / Owner accounts across all departments,
    active internal staff matching role.reports_to_roles, and any active internal
    staff in the same department at a strictly higher hierarchy/level rank.
    """
    role = await roles_col.find_one({"key": role_key}, {"_id": 0})
    if not role:
        raise HTTPException(status_code=404, detail=f"Role '{role_key}' not found")

    dept = role.get("department")
    target_rank = _role_hierarchy_rank(role)
    override_rank = _rank_from_level_code(level_grade)
    effective_target_rank = override_rank if override_rank is not None else target_rank

    dept_role_ranks: dict = {}
    higher_dept_roles: list = []
    if dept:
        async for dr in roles_col.find(
            {"department": dept, "is_active": {"$ne": False}},
            {"_id": 0, "key": 1, "hierarchy_level": 1, "growth_pool_level": 1},
        ):
            r_key = dr.get("key")
            if not r_key:
                continue
            r_rank = _role_hierarchy_rank(dr)
            dept_role_ranks[r_key] = r_rank
            if r_rank > effective_target_rank:
                higher_dept_roles.append(r_key)

    # Also include cross-department / all-department leadership roles (e.g., Branch Manager, VP)
    higher_cross_dept_roles: list = []
    async for cr in roles_col.find(
        {
            "$or": [
                {"department": None},
                {"department": ""},
                {"department": {"$exists": False}},
                {"all_departments": True},
            ],
            "is_active": {"$ne": False},
        },
        {"_id": 0, "key": 1, "hierarchy_level": 1, "growth_pool_level": 1},
    ):
        c_key = cr.get("key")
        if not c_key or c_key == role_key:
            continue
        if _role_hierarchy_rank(cr) > effective_target_rank:
            higher_cross_dept_roles.append(c_key)

    parent_roles = list(role.get("reports_to_roles") or [])
    staff_roles = list(dict.fromkeys([*parent_roles, *higher_dept_roles, *higher_cross_dept_roles]))
    eligible_role_set = set([*staff_roles, *_GLOBAL_ADMIN_ROLE_QUERY])

    admin_match_clause = {
        "$or": [
            {"rbac_role": {"$in": _GLOBAL_ADMIN_ROLE_QUERY}},
            {"role": {"$in": _GLOBAL_ADMIN_ROLE_QUERY}},
            {"permissions": "*"},
        ]
    }
    staff_role_or_dept_clauses = [
        {"rbac_role": {"$in": staff_roles}},
        {"role": {"$in": staff_roles}},
    ]
    if dept:
        staff_role_or_dept_clauses.append({"department": dept})

    active_staff_filter = {
        "$and": [
            {
                "$or": [
                    admin_match_clause,
                    {
                        "$and": [
                            {"$or": staff_role_or_dept_clauses},
                            {"user_type": {"$in": ["internal", "system", None, ""]}},
                        ]
                    },
                ]
            },
            {
                "$or": [
                    {"status": "active"},
                    {"employment_status": "active"},
                ]
            },
            {"status": {"$nin": ["inactive", "suspended", "deleted"]}},
            {"employment_status": {"$nin": ["inactive", "terminated", "resigned", "suspended"]}},
        ]
    }

    items = []
    seen_ids = set()
    async for u in users_col.find(
        active_staff_filter,
        {
            "_id": 0,
            "id": 1,
            "name": 1,
            "designation": 1,
            "email": 1,
            "rbac_role": 1,
            "role": 1,
            "department": 1,
            "level_grade": 1,
            "permissions": 1,
            "avatar_url": 1,
        },
    ).sort("name", 1):
        uid = u.get("id")
        if not uid or uid in seen_ids:
            continue

        u_rbac = u.get("rbac_role")
        u_role = u.get("role")
        u_perms = u.get("permissions") or []
        is_global_admin = (
            str(u_rbac or "").strip().lower() in _GLOBAL_ADMIN_ROLES_LOWER
            or str(u_role or "").strip().lower() in _GLOBAL_ADMIN_ROLES_LOWER
            or "*" in u_perms
        )
        if not is_global_admin and u_rbac not in eligible_role_set and u_role not in eligible_role_set:
            if not dept or u.get("department") != dept:
                continue
            if u_rbac in dept_role_ranks:
                r_rank = dept_role_ranks[u_rbac]
            elif u_role in dept_role_ranks:
                r_rank = dept_role_ranks[u_role]
            else:
                r_rank = 1
            g_rank = _rank_from_level_code(u.get("level_grade")) or 1
            if max(r_rank, g_rank) <= effective_target_rank:
                continue

        seen_ids.add(uid)
        if not u_rbac and u_role:
            u["rbac_role"] = u_role
        u.pop("level_grade", None)
        u.pop("permissions", None)
        items.append(u)
    return items


# ────────────────────────────────────────────────────────────
# Phase 21.B — Employee Self-Service Endpoints (BEFORE /{employee_id} catch-all)
# ────────────────────────────────────────────────────────────
@router.get("/me/profile")
async def get_my_profile(current_user: dict = Depends(get_current_user)):
    """Return current employee's full profile (self-service view)."""
    user = await users_col.find_one({"id": current_user["id"]}, {"_id": 0, "password": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Profile not found")

    # Manager info
    manager = None
    if user.get("reports_to"):
        m = await users_col.find_one(
            {"id": user["reports_to"]},
            {"_id": 0, "id": 1, "name": 1, "designation": 1, "email": 1, "avatar_url": 1},
        )
        if m:
            manager = m

    # Document count (Phase 21.C placeholder — collection may not exist yet)
    try:
        doc_count = await db["employee_documents"].count_documents(
            {"user_id": current_user["id"], "deleted": {"$ne": True}}
        )
    except Exception:
        doc_count = 0

    return {
        **_serialize_user(user),
        "manager": manager,
        "doc_count": doc_count,
    }


SECTION_FIELD_MAP = {
    "personal": {"mobile", "alt_contact", "address"},
    "bank": {"bank_account", "pan_number"},
    "emergency": {"emergency_contact"},
    "preferences": {"avatar_url", "work_location"},
}


@router.patch("/me/section/{section_name}")
async def update_my_profile_section(
    section_name: str,
    payload: SelfProfileSection,
    current_user: dict = Depends(get_current_user),
):
    """Auto-save a section of the user's profile. Debounced from frontend (1s)."""
    if section_name not in SECTION_FIELD_MAP:
        raise HTTPException(status_code=400, detail=f"Unknown section '{section_name}'")
    allowed_fields = SECTION_FIELD_MAP[section_name]
    updates_raw = payload.model_dump(exclude_unset=True)
    updates = {k: v for k, v in updates_raw.items() if k in allowed_fields}
    if not updates:
        return {"message": "No changes", "section": section_name, "updated_fields": []}

    # IFSC validation (lightweight)
    if "bank_account" in updates and updates["bank_account"]:
        ifsc = (updates["bank_account"] or {}).get("ifsc", "")
        if ifsc and (len(ifsc) != 11 or not ifsc[:4].isalpha() or not ifsc[4] == "0"):
            raise HTTPException(status_code=400, detail="Invalid IFSC code format (expected 11 chars, e.g. SBIN0001234)")

    # PAN validation (lightweight)
    if "pan_number" in updates and updates["pan_number"]:
        pan = updates["pan_number"].strip().upper()
        if len(pan) != 10 or not (pan[:5].isalpha() and pan[5:9].isdigit() and pan[9].isalpha()):
            raise HTTPException(status_code=400, detail="Invalid PAN format (expected ABCDE1234F)")
        updates["pan_number"] = pan

    # Snapshot before for audit
    before = await users_col.find_one(
        {"id": current_user["id"]},
        {"_id": 0, **{k: 1 for k in updates.keys()}},
    )

    updates["updated_at"] = datetime.now(timezone.utc)
    await users_col.update_one({"id": current_user["id"]}, {"$set": updates})

    # Audit log
    await activity_log_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "entity_type": "employee_self_profile",
        "entity_id": current_user["id"],
        "action": f"section_updated:{section_name}",
        "details": {
            "section": section_name,
            "before": {k: (before or {}).get(k) for k in updates if k != "updated_at"},
            "after": {k: v for k, v in updates.items() if k != "updated_at"},
        },
        "created_at": datetime.now(timezone.utc),
    })

    return {
        "message": "Section saved",
        "section": section_name,
        "updated_fields": [k for k in updates.keys() if k != "updated_at"],
        "saved_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/me/audit-history")
async def my_profile_audit_history(
    limit: int = 30,
    current_user: dict = Depends(get_current_user),
):
    """Last N self-service profile section saves (for the drawer)."""
    items = []
    async for a in activity_log_col.find(
        {"entity_type": "employee_self_profile", "user_id": current_user["id"]},
        {"_id": 0},
    ).sort("created_at", -1).limit(limit):
        if isinstance(a.get("created_at"), datetime):
            a["created_at"] = a["created_at"].isoformat()
        items.append(a)
    return items


@router.get("/me/documents")
async def list_my_documents(current_user: dict = Depends(get_current_user)):
    """List employee's own uploaded personal documents."""
    items = []
    async for d in db["employee_documents"].find(
        {"user_id": current_user["id"], "deleted": {"$ne": True}},
        {"_id": 0},
    ).sort("created_at", -1):
        if isinstance(d.get("created_at"), datetime):
            d["created_at"] = d["created_at"].isoformat()
        items.append(d)
    return items


@router.post("/me/documents")
async def upload_my_document(
    payload: dict,
    current_user: dict = Depends(get_current_user),
):
    """Register a personal document. Body: {doc_type, file_name, file_url, notes?}

    File upload is expected to happen via a dedicated upload endpoint elsewhere
    (Phase 21.C). This route just records the metadata.
    """
    doc_type = (payload.get("doc_type") or "").strip()
    file_name = (payload.get("file_name") or "").strip()
    file_url = (payload.get("file_url") or "").strip()
    if not doc_type or not file_url:
        raise HTTPException(status_code=400, detail="doc_type and file_url are required")
    doc = {
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "doc_type": doc_type,
        "file_name": file_name or doc_type,
        "file_url": file_url,
        "notes": payload.get("notes", ""),
        "uploaded_by": current_user["id"],
        "uploaded_by_name": current_user.get("name"),
        "status": "pending_verification",
        "deleted": False,
        "created_at": datetime.now(timezone.utc),
    }
    await db["employee_documents"].insert_one(doc)

    await activity_log_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "entity_type": "employee_document",
        "entity_id": doc["id"],
        "action": "document_uploaded",
        "details": {"doc_type": doc_type, "file_name": file_name},
        "created_at": datetime.now(timezone.utc),
    })

    return {
        "message": "Document recorded",
        "id": doc["id"],
        "status": doc["status"],
    }




@router.get("/{employee_id}")
async def get_employee(
    employee_id: str,
    current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all", "employee.view.own")),
):
    # Guard: /me alias should be handled by /me endpoints above, not here
    if employee_id == "me":
        raise HTTPException(status_code=404, detail="Use /employees/me endpoints")
    user = await users_col.find_one({"id": employee_id}, {"_id": 0, "password": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")

    # Manager + team info
    manager = None
    if user.get("reports_to"):
        m = await users_col.find_one({"id": user["reports_to"]}, {"_id": 0, "id": 1, "name": 1, "designation": 1, "email": 1, "avatar_url": 1})
        if m:
            manager = m

    # Direct reports
    reports = []
    async for r in users_col.find({"reports_to": employee_id}, {"_id": 0, "id": 1, "name": 1, "designation": 1, "rbac_role": 1, "avatar_url": 1, "employment_status": 1}):
        reports.append(r)

    return {
        **_serialize_user(user),
        "manager": manager,
        "direct_reports": reports,
    }


@router.get("/{employee_id}/history")
async def employee_role_history(
    employee_id: str,
    current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all")),
):
    items = []
    async for h in user_role_history_col.find({"user_id": employee_id}, {"_id": 0}).sort("effective_date", -1).limit(50):
        if isinstance(h.get("effective_date"), datetime):
            h["effective_date"] = h["effective_date"].isoformat()
        if isinstance(h.get("created_at"), datetime):
            h["created_at"] = h["created_at"].isoformat()
        items.append(h)
    return items


@router.get("/{employee_id}/activity")
async def employee_activity(
    employee_id: str,
    limit: int = 50,
    current_user: dict = Depends(require_any_permission("employee.view.all", "user.view.all", "activity_log.view.all")),
):
    items = []
    async for a in activity_log_col.find({"user_id": employee_id}, {"_id": 0}).sort("created_at", -1).limit(limit):
        if isinstance(a.get("created_at"), datetime):
            a["created_at"] = a["created_at"].isoformat()
        items.append(a)
    return items


@router.post("")
async def create_employee(
    payload: EmployeeCreate,
    current_user: dict = Depends(require_any_permission("employee.create.any", "user.create.any")),
):
    # Validate department (optional for cross-department roles like Branch Manager / VP) + role
    raw_dept = (payload.department or "").strip()
    dept_key = None if raw_dept.lower() in ("", "__none__", "none", "unassigned", "null") else raw_dept
    if dept_key:
        dept = await departments_col.find_one({"key": dept_key}, {"_id": 0})
        if not dept:
            raise HTTPException(status_code=400, detail=f"Department '{dept_key}' not found")

    role_doc = await roles_col.find_one({"key": payload.role}, {"_id": 0})
    if not role_doc:
        raise HTTPException(status_code=400, detail=f"Role '{payload.role}' not found")

    if role_doc.get("user_type") not in ("internal", None):
        raise HTTPException(status_code=400, detail=f"Role '{payload.role}' is not an internal employee role")

    if role_doc.get("requires_location") and not (payload.work_location or "").strip():
        raise HTTPException(status_code=400, detail=f"Branch / Work Location is required for role '{role_doc.get('name', payload.role)}'")

    # Email uniqueness
    if await users_col.find_one({"email": payload.email}, {"_id": 0, "id": 1}):
        raise HTTPException(status_code=400, detail="Email already exists")

    # Build legacy 'role' for backward compat
    legacy_role_map = {
        "admin_owner": "admin",
        "case_manager": "case_manager",
    }
    legacy_role = legacy_role_map.get(payload.role, payload.role)

    password = payload.password or _gen_password()
    emp_id = await _next_employee_id()

    # 2FA: enabled by default for internal employees unless explicitly set to False
    require_2fa = True if payload.require_2fa is None else payload.require_2fa
    resolved_mgr = await _resolve_manager_doc(payload.reports_to)
    canonical_reports_to = resolved_mgr["id"] if resolved_mgr else (
        payload.reports_to.strip() if payload.reports_to and payload.reports_to.strip().lower() not in ("none", "null", "") else None
    )

    # Growth Pool Level: auto-assigned from the role's configured level (or position)
    role_level = role_doc.get("growth_pool_level") or resolve_employee_level(
        designation=payload.designation or role_doc.get("name"),
        rbac_role=payload.role,
        role=legacy_role,
    )
    final_level_grade = (payload.level_grade or "").strip() or role_level
    is_manual_level = bool(payload.level_grade and payload.level_grade.strip() != role_level)

    now = datetime.now(timezone.utc)
    doj = now
    if payload.date_of_joining:
        try:
            doj = datetime.fromisoformat(payload.date_of_joining.replace("Z", "+00:00"))
        except Exception:
            pass

    from core.rbac.capability_service import CapabilityService
    role_packs = role_doc.get("capability_packs") or CapabilityService.smart_default_packs(
        dept_key, payload.role, all_departments=bool(role_doc.get("all_departments"))
    )

    user = {
        "id": str(uuid.uuid4()),
        "email": payload.email,
        "password": get_password_hash(password),
        "name": payload.name,
        "mobile": payload.mobile or "",
        "role": legacy_role,                # legacy preserved
        "rbac_role": payload.role,          # new RBAC key
        "user_type": "internal",
        "department": dept_key,
        "designation": payload.designation or role_doc.get("name"),
        "level_grade": final_level_grade,
        "level_grade_manual_override": is_manual_level,
        "reports_to": canonical_reports_to,
        "reporting_manager_id": canonical_reports_to,
        "team_id": payload.team_id,
        "employee_id": emp_id,
        "date_of_joining": doj,
        "employment_status": "active",
        "employment_type": payload.employment_type,
        "work_mode": payload.work_mode,
        "work_location": payload.work_location,
        "status": "active",
        "commission_rate": 0.0,
        "permissions": role_doc.get("permissions", []),
        "ui_modules": role_doc.get("ui_modules", []),
        "capability_packs": role_packs,
        "custom_permissions_granted": [],
        "custom_permissions_revoked": [],
        "two_fa_enabled": False,
        "two_fa_required": require_2fa,
        "two_fa_secret": None,
        "failed_login_count": 0,
        "created_at": now,
        "created_by": current_user["id"],
    }
    if payload.date_of_birth:
        user["date_of_birth"] = payload.date_of_birth

    await users_col.insert_one(user)
    await _log_role_change(user["id"], None, payload.role, current_user["id"], "Initial role assignment")

    # Initial Salary Structure created alongside onboarding (predefined Indian Govt statutory rules)
    created_salary = None
    if payload.salary_structure and isinstance(payload.salary_structure, dict):
        try:
            from core.database import salary_structures_col
            from core.payroll_engine import compute_structure_summary
            from routers.payroll_enterprise import get_statutory_config_for_period, log_payroll_audit

            comp = payload.salary_structure.get("components") or {}
            ded = payload.salary_structure.get("deductions") or {"statutory_mode": "govt_auto", "pt_mode": "auto_slab", "tds_mode": "auto"}
            ded.setdefault("statutory_mode", "govt_auto")
            eff_from = payload.salary_structure.get("effective_from") or doj.strftime("%Y-%m-%d")
            stat_cfg = await get_statutory_config_for_period(eff_from[:7])
            summary = compute_structure_summary(comp, ded, stat_cfg=stat_cfg, gender=user.get("gender"))
            if summary["gross_monthly_inr"] > 0:
                sal_doc = {
                    "id": str(uuid.uuid4()),
                    "employee_id": user["id"],
                    "effective_from": eff_from,
                    "effective_until": None,
                    "components": comp,
                    "deductions": ded,
                    **summary,
                    "source": "employee_creation",
                    "status": "active",
                    "created_by": current_user["id"],
                    "created_by_name": current_user.get("name"),
                    "created_at": now,
                    "updated_at": now,
                    "audit_log": [{"action": "created_on_onboarding", "actor_id": current_user["id"], "timestamp": now.isoformat()}],
                }
                await salary_structures_col.insert_one(sal_doc)
                await log_payroll_audit("initial_salary_on_onboarding", "salary_structure", sal_doc["id"], current_user, {
                    "employee_id": user["id"], "gross_monthly_inr": summary["gross_monthly_inr"],
                })
                created_salary = summary["gross_monthly_inr"]
        except Exception as e:
            print(f"[Employee Create] Salary structure seed failed: {e}")

    # Phase 3A: Create leave balance docs for the new internal employee
    try:
        from core.database import leave_balances_col, leave_types_col
        year = now.year
        async for lt in leave_types_col.find(
            {"is_active": True, "applicable_to": {"$in": ["all"]}}, {"_id": 0}
        ):
            opening = lt["annual_quota"] if lt["key"] not in ("lwp", "comp_off") else 0
            await leave_balances_col.insert_one({
                "id": str(uuid.uuid4()),
                "user_id": user["id"],
                "year": year,
                "leave_type_key": lt["key"],
                "opening_balance": opening,
                "earned": 0,
                "used": 0,
                "carried_forward": 0,
                "available": opening,
                "monthly_used": {},
                "created_at": now,
                "updated_at": now,
            })
    except Exception as e:
        print(f"[Employee Create] Leave balance seed failed: {e}")

    # Activity log
    await activity_log_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "entity_type": "employee",
        "entity_id": user["id"],
        "action": "employee_created",
        "details": {"name": payload.name, "email": payload.email, "role": payload.role, "department": dept_key},
        "created_at": now,
    })

    from routers.growth_pool import auto_recalculate_open_pools
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Employee added: {payload.name} ({final_level_grade})",
    )

    # MOCK welcome email (Resend integration pending)
    welcome_email_sent = False
    if payload.send_welcome_email:
        welcome_email_sent = True  # mocked

    return {
        "id": user["id"],
        "employee_id": emp_id,
        "email": payload.email,
        "level_grade": final_level_grade,
        "temporary_password": password,  # show once for admin to share
        "welcome_email_sent": welcome_email_sent,
        "require_2fa": require_2fa,
        "gross_monthly_inr": created_salary,
        "message": f"Employee {payload.name} created successfully",
    }


@router.patch("/{employee_id}")
async def update_employee(
    employee_id: str,
    payload: EmployeeUpdate,
    current_user: dict = Depends(require_any_permission("employee.update.all", "user.update.any")),
):
    user = await users_col.find_one({"id": employee_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")

    raw_payload = payload.model_dump(exclude_unset=True)
    updates = {k: v for k, v in raw_payload.items() if v is not None}

    manager_changed = False
    new_mgr_doc = None
    if "reports_to" in raw_payload or "reporting_manager_id" in raw_payload:
        requested_mgr_ref = raw_payload.get("reports_to") if "reports_to" in raw_payload else raw_payload.get("reporting_manager_id")
        new_mgr_doc = await _resolve_manager_doc(requested_mgr_ref)
        cleaned_mgr_val = new_mgr_doc["id"] if new_mgr_doc else (
            str(requested_mgr_ref).strip()
            if requested_mgr_ref and str(requested_mgr_ref).strip().lower() not in ("none", "null", "")
            else None
        )
        if cleaned_mgr_val == employee_id:
            raise HTTPException(status_code=400, detail="Employee cannot report to themselves")
        old_mgr_ref = user.get("reports_to") or user.get("reporting_manager_id")
        old_mgr_doc = await _resolve_manager_doc(old_mgr_ref)
        old_mgr_canonical = old_mgr_doc["id"] if old_mgr_doc else (str(old_mgr_ref).strip() if old_mgr_ref else None)
        updates["reports_to"] = cleaned_mgr_val
        updates["reporting_manager_id"] = cleaned_mgr_val
        if cleaned_mgr_val != old_mgr_canonical:
            manager_changed = True

    if not updates:
        return {"message": "No changes"}

    # Validate department if being changed (allow clearing for cross-department roles)
    if "department" in updates:
        raw_d = str(updates["department"] or "").strip()
        if raw_d.lower() in ("", "__none__", "none", "unassigned", "null"):
            updates["department"] = None
        else:
            dept = await departments_col.find_one({"key": raw_d}, {"_id": 0})
            if not dept:
                raise HTTPException(status_code=400, detail=f"Department '{raw_d}' not found")
            updates["department"] = raw_d

    # Validate user_type if being changed
    if "user_type" in updates:
        if updates["user_type"] not in ("internal", "external"):
            raise HTTPException(status_code=400, detail="User type must be either 'internal' or 'external'")

    # Handle Role change (rbac_role / role) cleanly right from employee CRUD update
    requested_role = updates.pop("rbac_role", None) or updates.pop("role", None)
    new_role_doc = None
    if requested_role is not None:
        requested_role = str(requested_role).strip()
        if requested_role:
            new_role_doc = await roles_col.find_one({"key": requested_role}, {"_id": 0})
            if not new_role_doc:
                raise HTTPException(status_code=404, detail=f"Role '{requested_role}' not found")
            if requested_role != user.get("rbac_role"):
                legacy_role_map = {"admin_owner": "admin", "case_manager": "case_manager"}
                updates["rbac_role"] = requested_role
                updates["role"] = legacy_role_map.get(requested_role, requested_role)
                updates["permissions"] = new_role_doc.get("permissions", [])
                updates["ui_modules"] = new_role_doc.get("ui_modules", [])
                if new_role_doc.get("capability_packs"):
                    updates["capability_packs"] = list(new_role_doc["capability_packs"])
                if "department" not in updates:
                    if new_role_doc.get("department"):
                        updates["department"] = new_role_doc["department"]
                    elif new_role_doc.get("all_departments"):
                        updates["department"] = None

    # Handle Growth Pool Level override / sync
    if "level_grade" in updates:
        lg_clean = str(updates["level_grade"]).strip()
        if lg_clean:
            ref_role_key = updates.get("rbac_role") or user.get("rbac_role")
            ref_role_doc = new_role_doc or (
                await roles_col.find_one({"key": ref_role_key}, {"_id": 0}) if ref_role_key else None
            )
            role_default_level = (
                (ref_role_doc or {}).get("growth_pool_level")
                or resolve_employee_level(
                    designation=updates.get("designation") or user.get("designation"),
                    rbac_role=ref_role_key,
                    role=updates.get("role") or user.get("role"),
                )
            )
            updates["level_grade"] = lg_clean
            updates["level_grade_manual_override"] = (lg_clean != role_default_level)
        else:
            updates.pop("level_grade", None)
    elif new_role_doc and updates.get("rbac_role") and not user.get("level_grade_manual_override"):
        updates["level_grade"] = new_role_doc.get("growth_pool_level") or resolve_employee_level(
            designation=updates.get("designation") or new_role_doc.get("name"),
            rbac_role=updates["rbac_role"],
            role=updates.get("role"),
        )

    # Parse date_of_joining if provided as YYYY-MM-DD
    if "date_of_joining" in updates and isinstance(updates["date_of_joining"], str):
        doj_str = updates["date_of_joining"].strip()
        if doj_str:
            try:
                updates["date_of_joining"] = datetime.fromisoformat(doj_str.replace("Z", "+00:00"))
            except Exception:
                raise HTTPException(status_code=400, detail="Invalid date_of_joining format")
        else:
            updates.pop("date_of_joining", None)

    # Keep employment_status and status aligned
    if "employment_status" in updates and "status" not in updates:
        updates["status"] = "active" if updates["employment_status"] == "active" else "inactive"
    elif "status" in updates and "employment_status" not in updates:
        updates["employment_status"] = "active" if updates["status"] == "active" else updates["status"]

    now = datetime.now(timezone.utc)
    updates["updated_at"] = now
    update_ops = {"$set": updates}
    if manager_changed:
        update_ops["$unset"] = {"current_mfa_challenge": ""}
    await users_col.update_one({"id": employee_id}, update_ops)

    if updates.get("rbac_role") and updates["rbac_role"] != user.get("rbac_role"):
        await _log_role_change(
            employee_id,
            user.get("rbac_role"),
            updates["rbac_role"],
            current_user["id"],
            "Updated via Employee Profile Edit",
        )

    if manager_changed:
        try:
            from core.database import db
            await db["notifications"].update_many(
                {"type": "security_mfa", "employee_id": employee_id, "read": False},
                {
                    "$set": {
                        "read": True,
                        "invalidated_by_manager_change": True,
                        "invalidated_at": now,
                    }
                },
            )
            if new_mgr_doc:
                await db["notifications"].insert_one({
                    "id": str(uuid.uuid4()),
                    "user_id": new_mgr_doc["id"],
                    "title": f"New Direct Report: {user.get('name', 'Employee')}",
                    "message": (
                        f"{user.get('name', 'Employee')} ({user.get('email', '')}) now reports to you. "
                        "Device-login verification codes and MFA reset controls for this employee are now routed to you."
                    ),
                    "type": "reporting_manager_assigned",
                    "employee_id": employee_id,
                    "read": False,
                    "created_at": now,
                })
        except Exception:
            pass

    await activity_log_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "entity_type": "employee",
        "entity_id": employee_id,
        "action": "employee_updated",
        "details": updates,
        "created_at": datetime.now(timezone.utc),
    })

    if any(k in updates for k in ("department", "designation", "employment_type", "level_grade", "rbac_role", "employment_status")):
        from routers.growth_pool import auto_recalculate_open_pools
        await auto_recalculate_open_pools(
            current_user=current_user,
            reason=f"Employee {user.get('name', employee_id)} updated",
        )

    return {"message": "Updated", "updated_fields": list(updates.keys())}


@router.patch("/{employee_id}/role")
async def change_role(
    employee_id: str,
    payload: RoleChange,
    current_user: dict = Depends(require_any_permission("employee.update.all", "user.update.any")),
):
    user = await users_col.find_one({"id": employee_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")

    role_doc = await roles_col.find_one({"key": payload.new_role}, {"_id": 0})
    if not role_doc:
        raise HTTPException(status_code=400, detail=f"Role '{payload.new_role}' not found")

    # Validate reason min 20 chars (sensitive action)
    reason = (payload.reason or "").strip()
    if len(reason) < 20:
        raise HTTPException(status_code=400, detail="Reason is required (minimum 20 characters)")

    old_role = user.get("rbac_role")
    if old_role == payload.new_role:
        return {"message": "No change — role is already set"}

    # Parse effective_date if provided
    effective_date = datetime.now(timezone.utc)
    if payload.effective_date:
        try:
            effective_date = datetime.fromisoformat(payload.effective_date.replace("Z", "+00:00"))
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid effective_date format (use ISO 8601)")

    legacy_role_map = {"admin_owner": "admin", "case_manager": "case_manager"}
    legacy_role = legacy_role_map.get(payload.new_role, payload.new_role)
    new_department = payload.new_department or role_doc.get("department") or user.get("department")
    new_designation = payload.new_designation or role_doc.get("name") or user.get("designation")
    new_level_grade = role_doc.get("growth_pool_level") or resolve_employee_level(
        designation=new_designation,
        rbac_role=payload.new_role,
        role=legacy_role,
    )

    # Clear reports_to if old manager not valid for new role (Admins & higher same-dept managers remain valid)
    parent_roles = role_doc.get("reports_to_roles", [])
    new_reports_to = user.get("reports_to")
    if new_reports_to and parent_roles:
        manager = await users_col.find_one(
            {"id": new_reports_to},
            {"_id": 0, "rbac_role": 1, "role": 1, "department": 1, "level_grade": 1},
        )
        same_dept_higher = False
        if manager and new_department and manager.get("department") == new_department:
            new_role_rank = _role_hierarchy_rank(role_doc)
            mgr_role_key = manager.get("rbac_role") or manager.get("role")
            mgr_role_doc = (
                await roles_col.find_one({"key": mgr_role_key}, {"_id": 0, "hierarchy_level": 1, "growth_pool_level": 1})
                if mgr_role_key else None
            )
            mgr_rank = max(_role_hierarchy_rank(mgr_role_doc), _rank_from_level_code(manager.get("level_grade")) or 1)
            same_dept_higher = mgr_rank > new_role_rank
        if not manager or (
            manager.get("rbac_role") not in parent_roles
            and str(manager.get("rbac_role") or "").strip().lower() not in _GLOBAL_ADMIN_ROLES_LOWER
            and str(manager.get("role") or "").strip().lower() not in _GLOBAL_ADMIN_ROLES_LOWER
            and not same_dept_higher
        ):
            new_reports_to = None

    await users_col.update_one(
        {"id": employee_id},
        {"$set": {
            "rbac_role": payload.new_role,
            "role": legacy_role,
            "department": new_department,
            "designation": new_designation,
            "level_grade": new_level_grade,
            "level_grade_manual_override": False,
            "reports_to": new_reports_to,
            "permissions": role_doc.get("permissions", []),
            "ui_modules": role_doc.get("ui_modules", []),
            "updated_at": datetime.now(timezone.utc),
        }}
    )

    # Log to user_role_history with structured before/after
    await user_role_history_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": employee_id,
        "changed_from": old_role,
        "changed_from_detail": {
            "role": old_role,
            "department": user.get("department"),
            "designation": user.get("designation"),
        },
        "changed_to": payload.new_role,
        "changed_to_detail": {
            "role": payload.new_role,
            "department": new_department,
            "designation": new_designation,
        },
        "changed_by": current_user["id"],
        "changed_by_name": current_user.get("name"),
        "reason": reason,
        "effective_date": effective_date,
        "created_at": datetime.now(timezone.utc),
    })

    # Invalidate RBAC cache (user counts in /roles/{key} would be stale)
    try:
        from routers.rbac_admin import invalidate_cache
        invalidate_cache()
    except Exception:
        pass

    # Notify the employee
    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": employee_id,
        "title": "Your role was updated",
        "message": f"Your role has been changed to {role_doc.get('name')}. Reason: {reason}. Please log out and log in again to refresh your access.",
        "type": "role_change",
        "read": False,
        "created_at": datetime.now(timezone.utc),
    })

    from routers.growth_pool import auto_recalculate_open_pools
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Employee role changed: {user.get('name', employee_id)} → {new_designation} ({new_level_grade})",
    )

    return {
        "message": "Role changed",
        "from": old_role,
        "to": payload.new_role,
        "new_department": new_department,
        "new_designation": new_designation,
        "new_level_grade": new_level_grade,
        "effective_date": effective_date.isoformat(),
    }


@router.post("/{employee_id}/deactivate")
async def deactivate_employee(
    employee_id: str,
    reason: str = Query(""),
    current_user: dict = Depends(require_any_permission("employee.terminate.any", "employee.update.all", "user.delete.any")),
):
    user = await users_col.find_one({"id": employee_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")
    await users_col.update_one(
        {"id": employee_id},
        {"$set": {
            "status": "inactive",
            "employment_status": "terminated",
            "date_of_leaving": datetime.now(timezone.utc),
            "deactivation_reason": reason,
        }}
    )
    await activity_log_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "entity_type": "employee",
        "entity_id": employee_id,
        "action": "employee_deactivated",
        "details": {"reason": reason},
        "created_at": datetime.now(timezone.utc),
    })
    from routers.growth_pool import auto_recalculate_open_pools
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Employee deactivated: {user.get('name', employee_id)}",
    )
    return {"message": "Employee deactivated"}


@router.post("/{employee_id}/reactivate")
async def reactivate_employee(
    employee_id: str,
    current_user: dict = Depends(require_any_permission("employee.update.all", "user.update.any")),
):
    user = await users_col.find_one({"id": employee_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")
    await users_col.update_one(
        {"id": employee_id},
        {"$set": {
            "status": "active",
            "employment_status": "active",
            "date_of_leaving": None,
            "deactivation_reason": None,
        }}
    )
    await activity_log_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "entity_type": "employee",
        "entity_id": employee_id,
        "action": "employee_reactivated",
        "details": {},
        "created_at": datetime.now(timezone.utc),
    })
    from routers.growth_pool import auto_recalculate_open_pools
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Employee reactivated: {user.get('name', employee_id)}",
    )
    return {"message": "Employee reactivated"}


@router.post("/{employee_id}/reset-password")
async def reset_employee_password(
    employee_id: str,
    current_user: dict = Depends(require_any_permission("employee.update.all", "user.update.any")),
):
    user = await users_col.find_one({"id": employee_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")
    new_pwd = _gen_password()
    await users_col.update_one(
        {"id": employee_id},
        {"$set": {
            "password": get_password_hash(new_pwd),
            "last_password_change": datetime.now(timezone.utc),
        }}
    )
    return {"message": "Password reset", "temporary_password": new_pwd}


@router.delete("/{employee_id}")
async def delete_employee(
    employee_id: str,
    current_user: dict = Depends(require_any_permission("employee.terminate.any", "user.delete.any", "employee.update.all", _legacy_role="admin")),
):
    """Permanently delete a non-admin employee and clean up their operational records."""
    caller_role = str(current_user.get("rbac_role") or current_user.get("role") or "").strip().lower()
    if not (
        PermissionService.has_any_permission(current_user, ["employee.terminate.any", "user.delete.any"])
        or caller_role in {"admin", "admin_owner", "super_admin", "superadmin", "hr_head", "hr_admin"}
    ):
        raise HTTPException(status_code=403, detail="Only Admin or HR Head can permanently delete employees")

    if employee_id == current_user.get("id"):
        raise HTTPException(status_code=400, detail="You cannot delete your own account")

    user = await users_col.find_one({"id": employee_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")

    target_email = str(user.get("email") or "").strip().lower()
    target_role = str(user.get("rbac_role") or user.get("role") or "").strip().lower()
    if target_email == "admin@leamss.com" or target_role in {"admin", "admin_owner", "super_admin", "superadmin"}:
        raise HTTPException(status_code=403, detail="Primary Admin accounts cannot be deleted")

    # Clear reporting-manager references pointing to this deleted employee
    mgr_refs = [v for v in {employee_id, user.get("employee_id"), user.get("email")} if v]
    cleared_reports_to = 0
    if mgr_refs:
        res_reports = await users_col.update_many(
            {"$or": [{"reports_to": {"$in": mgr_refs}}, {"reporting_manager_id": {"$in": mgr_refs}}]},
            {"$set": {"reports_to": None, "reporting_manager_id": None}},
        )
        cleared_reports_to = res_reports.modified_count

    deleted_counts = {}
    user_id_collections = [
        "attendance_logs",
        "attendance_activity_logs",
        "attendance_regularizations",
        "employee_shift_preferences",
        "late_marks_tracker",
        "leave_requests",
        "leave_balances",
        "leave_balance_history",
        "lwp_records",
        "overtime_requests",
        "wfh_requests",
        "wfh_acknowledgements",
        "flexi_time_requests",
        "unauthorised_absence_alerts",
        "user_role_history",
        "notifications",
    ]
    for col_name in user_id_collections:
        res = await db[col_name].delete_many({"user_id": employee_id})
        if res.deleted_count:
            deleted_counts[col_name] = res.deleted_count

    employee_id_collections = [
        "salary_structures",
        "payslips",
        "payroll_adjustments",
        "salary_advances",
        "advance_recovery_schedules",
        "salary_revisions",
        "employee_tax_declarations",
    ]
    emp_identifiers = [v for v in {employee_id, user.get("employee_id")} if v]
    for col_name in employee_id_collections:
        res = await db[col_name].delete_many({"employee_id": {"$in": emp_identifiers}})
        if res.deleted_count:
            deleted_counts[col_name] = res.deleted_count

    await users_col.delete_one({"id": employee_id})

    now = datetime.now(timezone.utc)
    audit_details = {
        "deleted_employee_id": employee_id,
        "deleted_employee_code": user.get("employee_id"),
        "deleted_employee_name": user.get("name"),
        "deleted_employee_email": user.get("email"),
        "cleared_reports_to_count": cleared_reports_to,
        "deleted_records": deleted_counts,
    }
    await activity_log_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "entity_type": "employee",
        "entity_id": employee_id,
        "action": "employee_deleted",
        "details": audit_details,
        "created_at": now,
    })
    await db["audit_logs"].insert_one({
        "id": str(uuid.uuid4()),
        "module": "employees",
        "action": "employee_deleted",
        "actor_id": current_user["id"],
        "actor_name": current_user.get("name") or current_user.get("email"),
        "target_id": employee_id,
        "target_name": user.get("name") or user.get("email"),
        "details": audit_details,
        "created_at": now,
    })

    return {
        "message": f"Employee {user.get('name') or employee_id} permanently deleted",
        "deleted_employee_id": employee_id,
        "cleared_reports_to_count": cleared_reports_to,
        "deleted_records": deleted_counts,
    }


@router.post("/{employee_id}/reset-mfa")
async def reset_employee_mfa(
    employee_id: str,
    current_user: dict = Depends(require_any_permission("employee.update.all", "user.update.any")),
):
    user = await users_col.find_one({"id": employee_id}, {"_id": 0})
    if not user:
        raise HTTPException(status_code=404, detail="Employee not found")
    await users_col.update_one(
        {"id": employee_id},
        {"$set": {
            "two_fa_enabled": False,
            "two_fa_required": False,
            "two_fa_secret": None,
            "totp_verified_session": False,
            "mfa_verified": False,
        }}
    )
    await activity_log_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": current_user["id"],
        "entity_type": "employee",
        "entity_id": employee_id,
        "action": "mfa_reset",
        "details": {"employee_name": user.get("name"), "employee_email": user.get("email")},
        "created_at": datetime.now(timezone.utc),
    })
    return {"message": f"MFA / 2FA verification removed for {user.get('name')}"}


