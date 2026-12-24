"""Social Media Management & Performance KPI Tracking Router."""
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from core.auth import get_current_user
from core.database import db
from core.scorecard_templates import resolve_employee_scorecard

router = APIRouter(prefix="/social-media", tags=["Social Media Management"])

social_logs_col = db["social_media_logs"]
social_audit_col = db["social_media_audit"]
website_blogs_col = db["website_blogs"]
users_col = db["users"]

IST = timezone(timedelta(hours=5, minutes=30))

PLATFORMS = [
    "Instagram",
    "Facebook",
    "LinkedIn",
    "YouTube",
    "X (Twitter)",
    "Threads",
    "Pinterest",
    "Google Business Profile",
    "WhatsApp Channel",
    "Other",
]

ACTIVITY_TYPES = [
    "Reel / Short Video",
    "Feed Post / Carousel",
    "Story",
    "Video Upload",
    "Article / Newsletter",
    "Comment / DM Engagement",
    "Live Session",
    "Ad Creative",
    "Profile / Bio Optimization",
    "Other",
]

LEADER_ROLES = {
    "admin", "superadmin", "super_admin", "admin_owner",
    "hr_head", "hr_executive", "marketing_head", "marketing_manager",
    "branch_manager", "hod",
}


ADMIN_ROLES = {"admin", "superadmin", "super_admin", "admin_owner"}
HEAD_ROLES = {"marketing_head", "marketing_manager", "hr_head", "hod", "branch_manager"}


def _now_ist() -> datetime:
    return datetime.now(IST)


def _is_admin(user: Dict[str, Any]) -> bool:
    email = str(user.get("email") or "").strip().lower()
    role = str(user.get("role") or "").strip().lower()
    rbac = str(user.get("rbac_role") or "").strip().lower()
    return email == "admin@leamss.com" or role in ADMIN_ROLES or rbac in ADMIN_ROLES


def _is_head(user: Dict[str, Any]) -> bool:
    role = str(user.get("role") or "").strip().lower()
    rbac = str(user.get("rbac_role") or "").strip().lower()
    return role in HEAD_ROLES or rbac in HEAD_ROLES


def _is_leader(user: Dict[str, Any]) -> bool:
    role = str(user.get("role") or "").strip().lower()
    rbac = str(user.get("rbac_role") or "").strip().lower()
    return _is_admin(user) or role in LEADER_ROLES or rbac in LEADER_ROLES


async def _notify_marketing_head(actor: Dict[str, Any], title: str, message: str, notif_type: str = "marketing_approval"):
    try:
        actor_is_head = _is_head(actor) and not _is_admin(actor)
        recipient_ids = set()
        if actor_is_head:
            # Marketing Head work requires Admin approval
            admins = await users_col.find(
                {"is_active": {"$ne": False}, "role": {"$in": ["admin", "admin_owner", "super_admin", "superadmin"]}},
                {"_id": 0, "id": 1},
            ).to_list(15)
            recipient_ids = {a["id"] for a in admins if a.get("id")}
        else:
            heads = await users_col.find(
                {
                    "is_active": {"$ne": False},
                    "$or": [
                        {"role": {"$in": ["marketing_head", "marketing_manager"]}},
                        {"rbac_role": {"$in": ["marketing_head", "marketing_manager"]}},
                    ],
                },
                {"_id": 0, "id": 1},
            ).to_list(20)
            recipient_ids = {h["id"] for h in heads if h.get("id")}
            for ref_field in ("reports_to", "reporting_manager_id"):
                ref = actor.get(ref_field)
                if ref:
                    mgr = await users_col.find_one(
                        {"$or": [{"id": ref}, {"employee_id": ref}, {"email": ref}]},
                        {"_id": 0, "id": 1},
                    )
                    if mgr and mgr.get("id"):
                        recipient_ids.add(mgr["id"])
            if not recipient_ids:
                admins = await users_col.find(
                    {"is_active": {"$ne": False}, "role": {"$in": ["admin", "admin_owner", "super_admin", "superadmin"]}},
                    {"_id": 0, "id": 1},
                ).to_list(10)
                recipient_ids = {a["id"] for a in admins if a.get("id")}
        recipient_ids.discard(actor.get("id"))
        now = datetime.now(timezone.utc)
        for rid in recipient_ids:
            await db["notifications"].insert_one({
                "id": str(uuid.uuid4()),
                "user_id": rid,
                "title": title,
                "message": message,
                "type": notif_type,
                "link": "/portal/marketing/content-studio",
                "read": False,
                "created_at": now,
            })
    except Exception:
        pass


async def _write_audit(action: str, log_doc: Dict[str, Any], actor: Dict[str, Any], details: str = ""):
    now = _now_ist()
    await social_audit_col.insert_one({
        "id": str(uuid.uuid4()),
        "action": action,
        "log_id": log_doc.get("id", ""),
        "platform": log_doc.get("platform", ""),
        "title": log_doc.get("title", ""),
        "employee_id": log_doc.get("employee_id", ""),
        "employee_name": log_doc.get("employee_name", ""),
        "actor_id": actor.get("id", ""),
        "actor_name": actor.get("name") or actor.get("email") or "User",
        "details": details,
        "date": now.strftime("%Y-%m-%d"),
        "day": now.strftime("%A"),
        "time": now.strftime("%I:%M:%S %p IST"),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })


class SocialMediaLogCreate(BaseModel):
    platform: str
    activity_type: str = "Feed Post / Carousel"
    title: str
    description: str = ""
    post_url: str = ""
    activity_date: str = ""
    status: str = "published"  # published | scheduled | in_progress | draft
    reach: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    leads_generated: int = 0
    employee_id: Optional[str] = None


class SocialMediaLogUpdate(BaseModel):
    platform: Optional[str] = None
    activity_type: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    post_url: Optional[str] = None
    activity_date: Optional[str] = None
    status: Optional[str] = None
    reach: Optional[int] = None
    likes: Optional[int] = None
    comments: Optional[int] = None
    shares: Optional[int] = None
    leads_generated: Optional[int] = None
    employee_id: Optional[str] = None


class SocialMediaReviewRequest(BaseModel):
    review_status: str  # approved | needs_revision | rejected | pending
    review_note: str = ""


@router.get("/meta")
async def get_social_meta(current_user: Dict[str, Any] = Depends(get_current_user)):
    emps = await users_col.find(
        {"is_active": {"$ne": False}},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "department": 1, "role": 1, "rbac_role": 1},
    ).sort("name", 1).to_list(300)
    return {
        "platforms": PLATFORMS,
        "activity_types": ACTIVITY_TYPES,
        "employees": emps,
        "is_leader": _is_leader(current_user),
        "is_admin": _is_admin(current_user),
    }


@router.get("/logs")
async def list_social_logs(
    platform: Optional[str] = Query(None),
    employee_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    review_status: Optional[str] = Query(None),
    period_mode: Optional[str] = Query("all"),  # day | month | year | all
    date: Optional[str] = Query(None),
    month: Optional[str] = Query(None),
    year: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    q: Dict[str, Any] = {}
    if platform and platform != "all":
        q["platform"] = platform
    if status and status != "all":
        q["status"] = status
    if review_status and review_status != "all":
        if review_status == "pending":
            q["review_status"] = {"$in": ["pending", None, ""]}
        else:
            q["review_status"] = review_status

    if period_mode == "day" and date:
        q["activity_date"] = date
    elif period_mode == "month" and month:
        q["activity_date"] = {"$regex": f"^{month}"}
    elif period_mode == "year" and year:
        q["activity_date"] = {"$regex": f"^{year}"}
    elif month:
        q["activity_date"] = {"$regex": f"^{month}"}

    if employee_id and employee_id != "all":
        q["employee_id"] = employee_id
    elif not _is_leader(current_user):
        q["$or"] = [
            {"employee_id": current_user.get("id")},
            {"employee_email": str(current_user.get("email") or "").lower()},
        ]

    docs = await social_logs_col.find(q, {"_id": 0}).sort("activity_date", -1).to_list(1000)
    if search:
        s = search.strip().lower()
        docs = [
            d for d in docs
            if s in str(d.get("title") or "").lower()
            or s in str(d.get("description") or "").lower()
            or s in str(d.get("platform") or "").lower()
            or s in str(d.get("employee_name") or "").lower()
        ]

    platform_stats: Dict[str, Dict[str, Any]] = {}
    emp_stats: Dict[str, Dict[str, Any]] = {}
    day_stats: Dict[str, Dict[str, Any]] = {}
    month_stats: Dict[str, Dict[str, Any]] = {}
    year_stats: Dict[str, Dict[str, Any]] = {}

    total_logs = len(docs)
    totals = {"total": 0, "published": 0, "approved": 0, "pending": 0, "needs_revision": 0, "reach": 0, "engagement": 0, "leads": 0}

    for d in docs:
        plat = d.get("platform") or "Other"
        act_date = str(d.get("activity_date") or "")[:10] or _now_ist().strftime("%Y-%m-%d")
        act_month = act_date[:7]
        act_year = act_date[:4]
        try:
            day_name = datetime.strptime(act_date, "%Y-%m-%d").strftime("%A")
        except Exception:
            day_name = ""
        try:
            month_label = datetime.strptime(act_month + "-01", "%Y-%m-%d").strftime("%B %Y")
        except Exception:
            month_label = act_month

        rev = d.get("review_status") or "pending"
        is_pub = d.get("status") == "published"
        reach = int(d.get("reach") or 0)
        eng = int(d.get("likes") or 0) + int(d.get("comments") or 0) + int(d.get("shares") or 0)
        leads = int(d.get("leads_generated") or 0)

        totals["total"] += 1
        if is_pub:
            totals["published"] += 1
        if rev == "approved":
            totals["approved"] += 1
        elif rev == "needs_revision":
            totals["needs_revision"] += 1
        else:
            totals["pending"] += 1
        totals["reach"] += reach
        totals["engagement"] += eng
        totals["leads"] += leads

        # Platform
        ps = platform_stats.setdefault(plat, {
            "platform": plat, "total": 0, "published": 0, "approved": 0, "pending": 0,
            "reach": 0, "engagement": 0, "leads": 0,
        })
        ps["total"] += 1
        if is_pub:
            ps["published"] += 1
        if rev == "approved":
            ps["approved"] += 1
        elif rev == "pending":
            ps["pending"] += 1
        ps["reach"] += reach
        ps["engagement"] += eng
        ps["leads"] += leads

        # Employee
        eid = d.get("employee_id") or d.get("employee_email") or "unknown"
        es = emp_stats.setdefault(eid, {
            "employee_id": eid,
            "employee_name": d.get("employee_name") or "Unknown",
            "employee_email": d.get("employee_email") or "",
            "total_logs": 0,
            "published_logs": 0,
            "approved_logs": 0,
            "pending_logs": 0,
            "reach": 0,
            "engagement": 0,
            "leads": 0,
            "platforms": set(),
        })
        es["total_logs"] += 1
        if is_pub:
            es["published_logs"] += 1
        if rev == "approved":
            es["approved_logs"] += 1
        elif rev == "pending":
            es["pending_logs"] += 1
        es["reach"] += reach
        es["engagement"] += eng
        es["leads"] += leads
        es["platforms"].add(plat)

        # Day-wise
        ds = day_stats.setdefault(act_date, {
            "date": act_date, "day_name": day_name,
            "total": 0, "published": 0, "approved": 0, "pending": 0,
            "reach": 0, "engagement": 0, "leads": 0, "platforms": set(),
        })
        ds["total"] += 1
        if is_pub:
            ds["published"] += 1
        if rev == "approved":
            ds["approved"] += 1
        elif rev == "pending":
            ds["pending"] += 1
        ds["reach"] += reach
        ds["engagement"] += eng
        ds["leads"] += leads
        ds["platforms"].add(plat)

        # Month-wise
        ms = month_stats.setdefault(act_month, {
            "month": act_month, "month_label": month_label,
            "total": 0, "published": 0, "approved": 0, "pending": 0,
            "reach": 0, "engagement": 0, "leads": 0, "platforms": set(),
        })
        ms["total"] += 1
        if is_pub:
            ms["published"] += 1
        if rev == "approved":
            ms["approved"] += 1
        elif rev == "pending":
            ms["pending"] += 1
        ms["reach"] += reach
        ms["engagement"] += eng
        ms["leads"] += leads
        ms["platforms"].add(plat)

        # Year-wise
        ys = year_stats.setdefault(act_year, {
            "year": act_year,
            "total": 0, "published": 0, "approved": 0, "pending": 0,
            "reach": 0, "engagement": 0, "leads": 0, "platforms": set(),
        })
        ys["total"] += 1
        if is_pub:
            ys["published"] += 1
        if rev == "approved":
            ys["approved"] += 1
        elif rev == "pending":
            ys["pending"] += 1
        ys["reach"] += reach
        ys["engagement"] += eng
        ys["leads"] += leads
        ys["platforms"].add(plat)

    for ps in platform_stats.values():
        ps["share_pct"] = round((ps["total"] / total_logs) * 100, 1) if total_logs > 0 else 0.0

    emp_summary = []
    for es in emp_stats.values():
        es["platforms"] = sorted(es["platforms"])
        emp_summary.append(es)
    emp_summary.sort(key=lambda x: x["published_logs"], reverse=True)

    day_list = [{**v, "platforms": sorted(v["platforms"])} for v in day_stats.values()]
    day_list.sort(key=lambda x: x["date"], reverse=True)

    month_list = [{**v, "platforms": sorted(v["platforms"])} for v in month_stats.values()]
    month_list.sort(key=lambda x: x["month"], reverse=True)

    year_list = [{**v, "platforms": sorted(v["platforms"])} for v in year_stats.values()]
    year_list.sort(key=lambda x: x["year"], reverse=True)

    return {
        "logs": docs,
        "totals": totals,
        "platform_stats": sorted(platform_stats.values(), key=lambda x: x["total"], reverse=True),
        "employee_summary": emp_summary if _is_leader(current_user) else [],
        "day_stats": day_list,
        "month_stats": month_list,
        "year_stats": year_list,
    }


@router.post("/logs")
async def create_social_log(
    req: SocialMediaLogCreate,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Title / work summary is required")

    target_emp = current_user
    if req.employee_id and _is_leader(current_user) and req.employee_id != current_user.get("id"):
        found = await users_col.find_one({"id": req.employee_id}, {"_id": 0})
        if found:
            target_emp = found

    now = _now_ist()
    act_date = (req.activity_date or "").strip() or now.strftime("%Y-%m-%d")
    doc = {
        "id": str(uuid.uuid4()),
        "platform": req.platform.strip() or "Instagram",
        "activity_type": req.activity_type.strip() or "Feed Post / Carousel",
        "title": req.title.strip(),
        "description": req.description.strip(),
        "post_url": req.post_url.strip(),
        "activity_date": act_date,
        "status": req.status if req.status in ("published", "scheduled", "in_progress", "draft") else "published",
        "review_status": "pending",
        "review_note": "",
        "revision_count": 0,
        "requires_admin_approval": _is_head(target_emp) and not _is_admin(target_emp),
        "reviewed_by": "",
        "reviewed_by_name": "",
        "reviewed_at": "",
        "reach": max(0, int(req.reach or 0)),
        "likes": max(0, int(req.likes or 0)),
        "comments": max(0, int(req.comments or 0)),
        "shares": max(0, int(req.shares or 0)),
        "leads_generated": max(0, int(req.leads_generated or 0)),
        "employee_id": target_emp.get("id", ""),
        "employee_name": target_emp.get("name") or target_emp.get("email") or "User",
        "employee_email": str(target_emp.get("email") or "").lower(),
        "created_by": current_user.get("id", ""),
        "created_by_name": current_user.get("name") or current_user.get("email") or "User",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await social_logs_col.insert_one(doc)
    doc.pop("_id", None)
    await _write_audit("created", doc, current_user, f"{doc['platform']} • {doc['activity_type']} ({doc['status']})")
    await _notify_marketing_head(
        current_user,
        "Social Media Post Approval Needed",
        f"{doc['employee_name']} logged {doc['platform']} ({doc['activity_type']}): \"{doc['title']}\"",
        notif_type="social_post_approval",
    )
    return {"ok": True, "log": doc}


@router.put("/logs/{log_id}")
async def update_social_log(
    log_id: str,
    req: SocialMediaLogUpdate,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    existing = await social_logs_col.find_one({"id": log_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Social media log not found")
    if not _is_leader(current_user) and existing.get("employee_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="You can only edit your own social media logs")

    updates: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc).isoformat()}
    for field in ("platform", "activity_type", "title", "description", "post_url", "activity_date", "status"):
        val = getattr(req, field)
        if val is not None:
            updates[field] = val.strip()
    for field in ("reach", "likes", "comments", "shares", "leads_generated"):
        val = getattr(req, field)
        if val is not None:
            updates[field] = max(0, int(val))
    if req.employee_id and _is_leader(current_user):
        found = await users_col.find_one({"id": req.employee_id}, {"_id": 0})
        if found:
            updates["employee_id"] = found.get("id", "")
            updates["employee_name"] = found.get("name") or found.get("email") or "User"
            updates["employee_email"] = str(found.get("email") or "").lower()

    await social_logs_col.update_one({"id": log_id}, {"$set": updates})
    updated = await social_logs_col.find_one({"id": log_id}, {"_id": 0})
    await _write_audit("updated", updated, current_user, f"Updated {updated.get('platform')} log")
    return {"ok": True, "log": updated}


@router.post("/logs/{log_id}/review")
async def review_social_log(
    log_id: str,
    req: SocialMediaReviewRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if not _is_leader(current_user):
        raise HTTPException(status_code=403, detail="Only Marketing Head / Admin can review logs")
    existing = await social_logs_col.find_one({"id": log_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Social media log not found")
    if req.review_status not in ("approved", "needs_revision", "rejected", "pending"):
        raise HTTPException(status_code=400, detail="Invalid review_status")
    if (existing.get("requires_admin_approval") or existing.get("employee_id") == current_user.get("id")) and not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Admin approval is required for Marketing Head / own work")

    reviewer_name = current_user.get("name") or current_user.get("email") or "Reviewer"
    rev_count = int(existing.get("revision_count") or 0)
    if req.review_status == "needs_revision":
        rev_count += 1
    updates = {
        "review_status": req.review_status,
        "review_note": req.review_note.strip(),
        "revision_count": rev_count,
        "reviewed_by": current_user.get("id", ""),
        "reviewed_by_name": reviewer_name,
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await social_logs_col.update_one({"id": log_id}, {"$set": updates})
    updated = await social_logs_col.find_one({"id": log_id}, {"_id": 0})
    await _write_audit(
        f"review_{req.review_status}",
        updated,
        current_user,
        req.review_note.strip() or f"Marked {req.review_status}",
    )
    emp_id = updated.get("employee_id")
    if emp_id and emp_id != current_user.get("id"):
        try:
            await db["notifications"].insert_one({
                "id": str(uuid.uuid4()),
                "user_id": emp_id,
                "title": f"Social Media Post {req.review_status.replace('_', ' ').title()}",
                "message": f"{reviewer_name} marked \"{updated.get('title')}\" ({updated.get('platform')}) as {req.review_status}" + (f": {req.review_note.strip()}" if req.review_note.strip() else ""),
                "type": "social_post_review",
                "link": "/portal/marketing/content-studio",
                "read": False,
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass
    return {"ok": True, "log": updated}


@router.delete("/logs/{log_id}")
async def delete_social_log(
    log_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    existing = await social_logs_col.find_one({"id": log_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Social media log not found")
    if not _is_leader(current_user) and existing.get("employee_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="You can only delete your own social media logs")

    await social_logs_col.delete_one({"id": log_id})
    await _write_audit("deleted", existing, current_user, f"Deleted {existing.get('platform')} log")
    return {"ok": True}


@router.get("/kpi-summary")
async def get_social_and_blog_kpi_summary(
    employee_id: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Returns live Marketing Role KPI connection for Website Blogs + Social Media Management."""
    target_user = current_user
    if employee_id and employee_id != "all" and _is_leader(current_user):
        found = await users_col.find_one({"id": employee_id}, {"_id": 0})
        if found:
            target_user = found

    uid = str(target_user.get("id") or "")
    uemail = str(target_user.get("email") or "").strip().lower()
    is_leader_target = _is_leader(target_user)

    blog_q: Dict[str, Any] = {"status": "published"}
    social_q: Dict[str, Any] = {"status": "published"}
    if not is_leader_target and uid:
        blog_q["$or"] = [
            {"author_employee_id": uid},
            {"created_by": uid},
            *([{"author_employee_email": uemail}] if uemail else []),
        ]
        social_q["$or"] = [
            {"employee_id": uid},
            *([{"employee_email": uemail}] if uemail else []),
        ]

    published_blogs = await website_blogs_col.count_documents(blog_q)
    social_docs = await social_logs_col.find(social_q, {"_id": 0, "leads_generated": 1}).to_list(1000)
    published_social = len(social_docs)
    social_leads = sum(int(d.get("leads_generated") or 0) for d in social_docs)

    now = _now_ist()
    q_num = ((now.month - 1) // 3) + 1
    q_start = f"{now.year}-{((q_num - 1) * 3) + 1:02d}-01"
    q_end = now.strftime("%Y-%m-%d")
    bounds = {
        "period_type": "quarter",
        "label": f"Q{q_num} {now.year}",
        "start": q_start,
        "end": q_end,
    }
    scorecard = await resolve_employee_scorecard(
        user_id=uid,
        user=target_user,
        bounds=bounds,
        day_factor_elapsed=1.0,
        punctuality_rate=100.0,
        late_penalties=0,
        department_override="marketing",
    )
    organic_kpi = next((k for k in scorecard.get("role_kpis", []) if k.get("key") == "organic_growth"), None)
    error_free_kpi = None
    for blk in scorecard.get("common_kpis", []):
        for m in blk.get("metrics", []):
            if m.get("key") == "error_free_execution":
                error_free_kpi = m
                break

    return {
        "employee_id": uid,
        "employee_name": target_user.get("name") or target_user.get("email"),
        "is_leader_scope": is_leader_target,
        "published_website_blogs": published_blogs,
        "published_social_logs": published_social,
        "social_leads_generated": social_leads,
        "organic_kpi": organic_kpi,
        "error_free_kpi": error_free_kpi,
        "role_kpis_points": scorecard.get("role_kpis_points", 0.0),
        "role_kpis_max": 50.0,
    }


@router.get("/audit")
async def list_social_audit(
    limit: int = Query(100, ge=1, le=300),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    q: Dict[str, Any] = {}
    if not _is_leader(current_user):
        q["$or"] = [{"employee_id": current_user.get("id")}, {"actor_id": current_user.get("id")}]
    rows = await social_audit_col.find(q, {"_id": 0}).sort("created_at", -1).to_list(limit)
    return {"audit": rows}
