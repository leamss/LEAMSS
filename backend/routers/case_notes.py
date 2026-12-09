"""Case Notes & Tags Router"""
import uuid
from datetime import datetime, timezone, timedelta
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
from core.database import case_notes_col, cases_col
from core.auth import get_current_user, has_case_manager_portal_access
from core.services import log_activity

router = APIRouter(prefix="/case-notes", tags=["Case Notes"])

VALID_REMARK_TYPES = [
    "Dropped a Message",
    "Dropped a Mail",
    "Called the Client",
    "Other Remarks",
]


def _get_ist_tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Asia/Kolkata")
    except Exception:
        return timezone(timedelta(hours=5, minutes=30))


def _format_role_display(user: dict) -> str:
    raw = str(user.get("rbac_role") or user.get("role") or "case_manager").strip()
    dept = str(user.get("department") or "").strip()
    if dept and ("compliance" in dept.lower() or "legal" in dept.lower()):
        return dept
    low = raw.lower()
    if low in ("admin", "admin_owner", "super_admin"):
        return "Admin"
    return " ".join(w.capitalize() for w in raw.replace("_", " ").split()) or "Case Manager"


def _normalize_remark_type(note_type: Optional[str]) -> str:
    cleaned = (note_type or "").strip()
    if not cleaned:
        return "Other Remarks"
    for valid in VALID_REMARK_TYPES:
        if valid.lower() == cleaned.lower():
            return valid
    return cleaned


def _format_ist_parts(ts_val) -> tuple:
    if not ts_val:
        return "", ""
    dt = ts_val
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except Exception:
            return "", ""
    if not isinstance(dt, datetime):
        return "", ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt_ist = dt.astimezone(_get_ist_tz())
    return dt_ist.strftime("%b %d, %Y"), dt_ist.strftime("%I:%M %p")


def serialize_case_note(note: dict) -> dict:
    """Serialize a case_notes document with normalized remark type and IST display fields."""
    if not note:
        return note
    out = {k: v for k, v in note.items() if k != "_id"}
    for f in ["created_at", "updated_at"]:
        if isinstance(out.get(f), datetime):
            out[f] = out[f].isoformat()
    out["note_type"] = out.get("note_type") or "Other Remarks"
    out["author_name"] = out.get("author_name") or "Case Manager"
    out["author_role"] = out.get("author_role") or "Case Manager"
    if not out.get("date_display") or not out.get("time_display"):
        d_disp, t_disp = _format_ist_parts(note.get("created_at") or out.get("created_at"))
        out.setdefault("date_display", d_disp)
        out.setdefault("time_display", t_disp)
    return out


class NoteCreate(BaseModel):
    case_id: str
    content: str
    color: str = "yellow"
    is_pinned: bool = False
    note_type: Optional[str] = "Other Remarks"


class TagUpdate(BaseModel):
    case_id: str
    tags: List[str]


@router.post("")
async def create_note(request: NoteCreate, current_user: dict = Depends(get_current_user)):
    """Add a remark / sticky note to a case"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")

    content = (request.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="Remark content is required")

    now_utc = datetime.now(timezone.utc)
    date_display, time_display = _format_ist_parts(now_utc)
    author_name = current_user.get("name") or current_user.get("email") or "Case Manager"
    author_role = _format_role_display(current_user)
    note_type = _normalize_remark_type(request.note_type)

    note = {
        "id": str(uuid.uuid4()),
        "case_id": request.case_id,
        "content": content,
        "note_type": note_type,
        "color": request.color,
        "is_pinned": request.is_pinned,
        "author_id": current_user["id"],
        "author_name": author_name,
        "author_role": author_role,
        "date_display": date_display,
        "time_display": time_display,
        "created_at": now_utc,
        "updated_at": now_utc,
    }
    await case_notes_col.insert_one(note)
    serialized = serialize_case_note(note)
    await log_activity(
        current_user["id"],
        author_name,
        "add_case_note",
        "case",
        request.case_id,
        {"note_type": note_type, "color": request.color},
    )
    return serialized


@router.get("/case/{case_id}")
async def get_notes(case_id: str, current_user: dict = Depends(get_current_user)):
    """Get all remarks / notes for a case sorted newest first"""
    notes = await case_notes_col.find({"case_id": case_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    return [serialize_case_note(n) for n in notes]


@router.put("/{note_id}")
async def update_note(note_id: str, request: NoteCreate, current_user: dict = Depends(get_current_user)):
    """Update a remark / note"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")
    existing = await case_notes_col.find_one({"id": note_id}, {"_id": 0})
    if not existing:
        raise HTTPException(status_code=404, detail="Remark not found")
    content = (request.content or "").strip()
    if not content:
        raise HTTPException(status_code=400, detail="Remark content is required")
    now_utc = datetime.now(timezone.utc)
    note_type = _normalize_remark_type(request.note_type)
    await case_notes_col.update_one(
        {"id": note_id},
        {
            "$set": {
                "content": content,
                "note_type": note_type,
                "color": request.color,
                "is_pinned": request.is_pinned,
                "edited": True,
                "updated_at": now_utc,
            }
        },
    )
    updated_doc = await case_notes_col.find_one({"id": note_id}, {"_id": 0})
    serialized = serialize_case_note(updated_doc or existing)
    author_name = current_user.get("name") or current_user.get("email") or "Case Manager"
    await log_activity(
        current_user["id"],
        author_name,
        "update_case_note",
        "case",
        existing.get("case_id", request.case_id),
        {"note_id": note_id, "note_type": note_type},
    )
    return {"message": "Updated", **serialized}


@router.delete("/{note_id}")
async def delete_note(note_id: str, current_user: dict = Depends(get_current_user)):
    """Delete a remark / note"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")
    await case_notes_col.delete_one({"id": note_id})
    return {"message": "Deleted"}


# ============ TAGS ============

@router.post("/tags")
async def update_case_tags(request: TagUpdate, current_user: dict = Depends(get_current_user)):
    """Set tags for a case"""
    if not has_case_manager_portal_access(current_user):
        raise HTTPException(status_code=403, detail="Not authorized")
    author_name = current_user.get("name") or current_user.get("email") or "Case Manager"
    await cases_col.update_one({"id": request.case_id}, {"$set": {"tags": request.tags}})
    await log_activity(current_user["id"], author_name, "update_case_tags", "case", request.case_id, {"tags": request.tags})
    return {"message": "Tags updated", "tags": request.tags}


@router.get("/tags/{case_id}")
async def get_case_tags(case_id: str, current_user: dict = Depends(get_current_user)):
    """Get tags for a case"""
    case = await cases_col.find_one({"id": case_id}, {"_id": 0, "tags": 1})
    return {"tags": case.get("tags", []) if case else []}
