"""Pre-Publish Content Approvals Router (Social Media Posts & Website Blogs)."""
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from core.auth import get_current_user
from core.database import db
from core.scorecard_templates import resolve_employee_scorecard
from routers.social_media import _is_admin, _is_head, _is_leader, _notify_marketing_head

router = APIRouter(prefix="/content-approvals", tags=["Pre-Publish Content Approvals"])

approvals_col = db["content_approvals"]
social_logs_col = db["social_media_logs"]
website_blogs_col = db["website_blogs"]
users_col = db["users"]

IST = timezone(timedelta(hours=5, minutes=30))


def _now_ist() -> datetime:
    return datetime.now(IST)


class ApprovalSubmitRequest(BaseModel):
    target_type: str = "social"  # social | blog
    platform: str = "Instagram"
    activity_type: str = "Feed Post / Carousel"
    title: str
    content: str = ""
    reference_url: str = ""
    planned_date: str = ""


class ApprovalUpdateRequest(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None
    platform: Optional[str] = None
    activity_type: Optional[str] = None
    reference_url: Optional[str] = None
    planned_date: Optional[str] = None


class ApprovalReviewRequest(BaseModel):
    review_status: str  # approved | needs_revision | rejected
    review_note: str = ""


class PublishRecordRequest(BaseModel):
    post_url: str = ""
    activity_date: str = ""


@router.get("")
async def list_approvals(
    target_type: Optional[str] = Query(None),
    review_status: Optional[str] = Query(None),
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    q: Dict[str, Any] = {}
    if target_type and target_type != "all":
        q["target_type"] = target_type
    if review_status and review_status != "all":
        q["review_status"] = review_status
    if not _is_leader(current_user):
        q["employee_id"] = current_user.get("id")

    items = await approvals_col.find(q, {"_id": 0}).sort("created_at", -1).to_list(500)

    # Error-Free Execution KPI for current user
    uid = str(current_user.get("id") or "")
    now = _now_ist()
    q_num = ((now.month - 1) // 3) + 1
    bounds = {
        "period_type": "quarter",
        "label": f"Q{q_num} {now.year}",
        "start": f"{now.year}-{((q_num - 1) * 3) + 1:02d}-01",
        "end": now.strftime("%Y-%m-%d"),
    }
    scorecard = await resolve_employee_scorecard(
        user_id=uid,
        user=current_user,
        bounds=bounds,
        day_factor_elapsed=1.0,
        punctuality_rate=100.0,
        late_penalties=0,
    )
    error_free_kpi = None
    for blk in scorecard.get("common_kpis", []):
        for m in blk.get("metrics", []):
            if m.get("key") == "error_free_execution":
                error_free_kpi = m
                break

    return {
        "items": items,
        "is_leader": _is_leader(current_user),
        "is_admin": _is_admin(current_user),
        "error_free_kpi": error_free_kpi,
    }


@router.post("")
async def submit_for_approval(
    req: ApprovalSubmitRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Title is required")

    now_ist = _now_ist()
    doc = {
        "id": str(uuid.uuid4()),
        "target_type": "blog" if req.target_type == "blog" else "social",
        "platform": req.platform.strip() or ("leamss.com" if req.target_type == "blog" else "Instagram"),
        "activity_type": req.activity_type.strip() or "Feed Post / Carousel",
        "title": req.title.strip(),
        "content": req.content.strip(),
        "reference_url": req.reference_url.strip(),
        "planned_date": (req.planned_date or "").strip() or now_ist.strftime("%Y-%m-%d"),
        "review_status": "pending",
        "review_note": "",
        "revision_count": 0,
        "requires_admin_approval": _is_head(current_user) and not _is_admin(current_user),
        "reviewed_by": "",
        "reviewed_by_name": "",
        "reviewed_at": "",
        "published_recorded": False,
        "published_record_id": "",
        "employee_id": current_user.get("id", ""),
        "employee_name": current_user.get("name") or current_user.get("email") or "User",
        "employee_email": str(current_user.get("email") or "").lower(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    await approvals_col.insert_one(doc)
    doc.pop("_id", None)

    await _notify_marketing_head(
        current_user,
        "Pre-Publish Approval Needed",
        f"{doc['employee_name']} submitted {doc['target_type'].upper()} draft ({doc['platform']}): \"{doc['title']}\"",
        notif_type="content_pre_approval",
    )
    return {"ok": True, "item": doc}


@router.put("/{item_id}")
async def update_approval_draft(
    item_id: str,
    req: ApprovalUpdateRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    existing = await approvals_col.find_one({"id": item_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Approval item not found")
    if not _is_leader(current_user) and existing.get("employee_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="You can only edit your own submissions")

    updates: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc).isoformat()}
    for f in ("title", "content", "platform", "activity_type", "reference_url", "planned_date"):
        v = getattr(req, f)
        if v is not None:
            updates[f] = v.strip()
    # Resubmitting after needs_revision puts it back in pending
    if existing.get("review_status") == "needs_revision":
        updates["review_status"] = "pending"
    await approvals_col.update_one({"id": item_id}, {"$set": updates})
    updated = await approvals_col.find_one({"id": item_id}, {"_id": 0})
    if updates.get("review_status") == "pending":
        await _notify_marketing_head(
            current_user,
            "Revised Draft Resubmitted",
            f"{updated.get('employee_name')} resubmitted \"{updated.get('title')}\" after suggested changes.",
            notif_type="content_pre_approval",
        )
    return {"ok": True, "item": updated}


@router.post("/{item_id}/review")
async def review_approval_item(
    item_id: str,
    req: ApprovalReviewRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    if not _is_leader(current_user):
        raise HTTPException(status_code=403, detail="Only Marketing Head / Admin can review")
    existing = await approvals_col.find_one({"id": item_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Approval item not found")
    if req.review_status not in ("approved", "needs_revision", "rejected"):
        raise HTTPException(status_code=400, detail="Invalid review_status")
    if (existing.get("requires_admin_approval") or existing.get("employee_id") == current_user.get("id")) and not _is_admin(current_user):
        raise HTTPException(status_code=403, detail="Admin approval is required for Marketing Head / own work")

    reviewer_name = current_user.get("name") or current_user.get("email") or "Reviewer"
    rev_count = int(existing.get("revision_count") or 0)
    if req.review_status == "needs_revision":
        rev_count += 1

    await approvals_col.update_one(
        {"id": item_id},
        {"$set": {
            "review_status": req.review_status,
            "review_note": req.review_note.strip(),
            "revision_count": rev_count,
            "reviewed_by": current_user.get("id", ""),
            "reviewed_by_name": reviewer_name,
            "reviewed_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    updated = await approvals_col.find_one({"id": item_id}, {"_id": 0})

    emp_id = updated.get("employee_id")
    if emp_id and emp_id != current_user.get("id"):
        try:
            await db["notifications"].insert_one({
                "id": str(uuid.uuid4()),
                "user_id": emp_id,
                "title": f"Draft {req.review_status.replace('_', ' ').title()}",
                "message": f"{reviewer_name} marked \"{updated.get('title')}\" as {req.review_status}" + (f": {req.review_note.strip()}" if req.review_note.strip() else ""),
                "type": "content_approval_review",
                "link": "/portal/marketing/content-studio",
                "read": False,
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass
    return {"ok": True, "item": updated}


@router.post("/{item_id}/publish-record")
async def publish_and_record(
    item_id: str,
    req: PublishRecordRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    existing = await approvals_col.find_one({"id": item_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Approval item not found")
    if existing.get("review_status") != "approved":
        raise HTTPException(status_code=400, detail="Only approved drafts can be published & recorded")
    if existing.get("published_recorded"):
        raise HTTPException(status_code=400, detail="Already published and recorded")
    if not _is_leader(current_user) and existing.get("employee_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="Not authorized")

    now_ist = _now_ist()
    act_date = (req.activity_date or "").strip() or existing.get("planned_date") or now_ist.strftime("%Y-%m-%d")
    rec_id = str(uuid.uuid4())

    if existing.get("target_type") == "blog":
        slug = "-".join("".join(ch if ch.isalnum() else " " for ch in existing["title"].lower()).split()) or f"blog-{rec_id[:8]}"
        await website_blogs_col.insert_one({
            "id": rec_id,
            "title": existing["title"],
            "slug": slug,
            "content": existing.get("content", ""),
            "short_description": existing.get("content", "")[:180],
            "category_name": "General",
            "status": "published",
            "review_status": "approved",
            "revision_count": existing.get("revision_count", 0),
            "author_id": existing.get("employee_id", ""),
            "author_name": existing.get("employee_name", ""),
            "author_email": existing.get("employee_email", ""),
            "created_by": existing.get("employee_id", ""),
            "posted_on": act_date,
            "created_on": act_date,
            "synced_to_website": False,
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        })
    else:
        await social_logs_col.insert_one({
            "id": rec_id,
            "platform": existing.get("platform") or "Instagram",
            "activity_type": existing.get("activity_type") or "Feed Post / Carousel",
            "title": existing["title"],
            "description": existing.get("content", ""),
            "post_url": (req.post_url or existing.get("reference_url") or "").strip(),
            "activity_date": act_date,
            "status": "published",
            "review_status": "approved",
            "revision_count": existing.get("revision_count", 0),
            "reach": 0,
            "likes": 0,
            "comments": 0,
            "shares": 0,
            "leads_generated": 0,
            "employee_id": existing.get("employee_id", ""),
            "employee_name": existing.get("employee_name", ""),
            "employee_email": existing.get("employee_email", ""),
            "created_by": existing.get("employee_id", ""),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })

    await approvals_col.update_one(
        {"id": item_id},
        {"$set": {
            "published_recorded": True,
            "published_record_id": rec_id,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }},
    )
    updated = await approvals_col.find_one({"id": item_id}, {"_id": 0})
    return {"ok": True, "item": updated, "published_record_id": rec_id}


@router.delete("/{item_id}")
async def delete_approval_item(item_id: str, current_user: Dict[str, Any] = Depends(get_current_user)):
    existing = await approvals_col.find_one({"id": item_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Item not found")
    if not _is_leader(current_user) and existing.get("employee_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="Not authorized")
    await approvals_col.delete_one({"id": item_id})
    return {"ok": True}
