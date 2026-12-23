"""Document Security Service: Sensitivity Classification, Ephemeral Tokens, and Watermarking.

Provides:
- Sensitivity tier detection based on document type
- Ephemeral, short-lived preview tokens (15-minute default)
- Dynamic visual watermarking on PDF and image previews (viewer email, timestamp, case ref)
- Audit integration for preview and download events
"""
from __future__ import annotations

import io
import logging
import os
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, Optional, Tuple

import jwt
from PIL import Image, ImageDraw, ImageFont
from PyPDF2 import PdfReader, PdfWriter
from reportlab.lib.colors import Color
from reportlab.pdfgen import canvas

from core.auth import JWT_SECRET
from core.case_workspace_models import DocumentSensitivityTier

logger = logging.getLogger(__name__)

SENSITIVE_DOC_TYPES = {
    "passport", "national_id", "aadhaar", "pcc", "police_clearance",
    "medical", "health_examination", "bank_statement", "proof_of_funds",
    "financial", "tax_return", "birth_certificate", "marriage_certificate"
}

RESTRICTED_DOC_TYPES = {
    "adoption", "protection_visa_statement", "legal_affidavit", "court_order"
}


def classify_sensitivity(doc_type: Optional[str]) -> DocumentSensitivityTier:
    """Classify document sensitivity tier by document type keyword."""
    if not doc_type:
        return DocumentSensitivityTier.STANDARD
    t = doc_type.lower().strip()
    for r in RESTRICTED_DOC_TYPES:
        if r in t:
            return DocumentSensitivityTier.HIGHLY_RESTRICTED
    for s in SENSITIVE_DOC_TYPES:
        if s in t:
            return DocumentSensitivityTier.SENSITIVE_IDENTITY
    return DocumentSensitivityTier.STANDARD


def generate_ephemeral_preview_token(
    doc_id: str,
    user_id: str,
    user_email: str,
    case_id: Optional[str] = None,
    expires_minutes: int = 15,
) -> str:
    """Generate a short-lived token specifically for previewing a document."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": user_email,
        "doc_id": doc_id,
        "case_id": case_id,
        "purpose": "doc_preview",
        "iat": int(now.timestamp()),
        "exp": now + timedelta(minutes=expires_minutes),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def verify_ephemeral_preview_token(token: str) -> Dict[str, Any]:
    """Verify ephemeral preview token and return payload."""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        if payload.get("purpose") != "doc_preview":
            raise ValueError("Invalid token purpose")
        return payload
    except Exception as e:
        raise ValueError(f"Invalid preview token: {e}") from e


def create_pdf_watermark_overlay(watermark_text: str, width: float, height: float) -> io.BytesIO:
    """Generate a single-page transparent watermark overlay with ReportLab."""
    packet = io.BytesIO()
    can = canvas.Canvas(packet, pagesize=(width, height))
    can.saveState()
    
    # 45-degree angle, semi-transparent grey
    can.setFont("Helvetica-Bold", 18)
    can.setFillColor(Color(0.5, 0.5, 0.5, alpha=0.22))
    can.rotate(45)

    # Repeating diagonal watermark grid
    for x in range(-int(height), int(width + height), 260):
        for y in range(-int(height), int(width + height), 120):
            can.drawString(x, y, watermark_text)

    can.restoreState()
    can.save()
    packet.seek(0)
    return packet


def watermark_pdf_bytes(pdf_bytes: bytes, watermark_text: str) -> bytes:
    """Stamp repeating watermark on all pages of a PDF."""
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        writer = PdfWriter()

        for page in reader.pages:
            w = float(page.mediabox.width)
            h = float(page.mediabox.height)
            overlay_stream = create_pdf_watermark_overlay(watermark_text, w, h)
            overlay_pdf = PdfReader(overlay_stream)
            overlay_page = overlay_pdf.pages[0]

            page.merge_page(overlay_page)
            writer.add_page(page)

        output = io.BytesIO()
        writer.write(output)
        return output.getvalue()
    except Exception as e:
        logger.error("Failed to watermark PDF: %s", e)
        # Fall back to original bytes if watermarking fails
        return pdf_bytes


def watermark_image_bytes(image_bytes: bytes, watermark_text: str, mime_type: str = "image/jpeg") -> bytes:
    """Stamp semi-transparent diagonal text across an image using PIL."""
    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        txt_layer = Image.new("RGBA", img.size, (255, 255, 255, 0))
        draw = ImageDraw.Draw(txt_layer)

        w, h = img.size
        step_x = max(240, w // 3)
        step_y = max(120, h // 5)

        for x in range(0, w, step_x):
            for y in range(0, h, step_y):
                draw.text((x, y), watermark_text, fill=(128, 128, 128, 70))

        watermarked = Image.alpha_composite(img, txt_layer)
        out = io.BytesIO()
        if "png" in mime_type.lower():
            watermarked.save(out, format="PNG")
        else:
            watermarked.convert("RGB").save(out, format="JPEG", quality=85)
        return out.getvalue()
    except Exception as e:
        logger.error("Failed to watermark image: %s", e)
        return image_bytes


def build_content_disposition(filename: str, disposition: str = "inline") -> str:
    """Build a latin-1-safe RFC 5987 Content-Disposition header for Unicode filenames."""
    import re
    from urllib.parse import quote

    clean = str(filename or "document").replace("\r", " ").replace("\n", " ").strip() or "document"
    ascii_fallback = re.sub(r"[^\x20-\x7e]", "_", clean).replace('"', "'").replace("\\", "_")
    utf8_encoded = quote(clean, safe="")
    return f'{disposition}; filename="{ascii_fallback}"; filename*=UTF-8\'\'{utf8_encoded}'


async def lookup_case_document_record(db: Any, doc_id: str) -> Optional[Dict[str, Any]]:
    """Find a document metadata record across documents, pre_assessment_documents, and sales_assessments."""
    doc = await db["documents"].find_one(
        {"$or": [{"id": doc_id}, {"file_id": doc_id}]},
        {"_id": 0},
    )
    if doc:
        return doc

    pa_doc = await db["pre_assessment_documents"].find_one(
        {"$or": [{"id": doc_id}, {"file_id": doc_id}]},
        {"_id": 0},
    )
    if pa_doc:
        fname = pa_doc.get("file_name") or pa_doc.get("filename") or "Pre-Assessment Report.pdf"
        return {
            **pa_doc,
            "id": pa_doc.get("id") or doc_id,
            "filename": fname,
            "file_name": fname,
            "file_path": pa_doc.get("file_path"),
            "file_id": pa_doc.get("file_id"),
            "gridfs_file_id": pa_doc.get("gridfs_file_id") or pa_doc.get("file_id"),
            "content_type": pa_doc.get("content_type")
            or ("application/pdf" if str(fname).lower().endswith(".pdf") else "application/octet-stream"),
        }

    sa = await db["sales_assessments"].find_one(
        {"$or": [{"resume_file_id": doc_id}, {"id": doc_id}]},
        {"_id": 0},
    )
    if sa:
        fname = sa.get("resume_filename", "Assessment_Report.pdf")
        return {
            "id": doc_id,
            "filename": fname,
            "file_name": fname,
            "file_path": sa.get("resume_file_path") or os.path.join("./uploads", f"{doc_id}.pdf"),
            "file_id": sa.get("resume_file_id"),
            "gridfs_file_id": sa.get("resume_file_id"),
            "content_type": "application/pdf" if str(fname).lower().endswith(".pdf") else "application/octet-stream",
        }

    return None


async def save_document_to_gridfs(
    db: Any,
    filename: str,
    file_bytes: bytes,
    content_type: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Persist uploaded document bytes in MongoDB GridFS so files survive ephemeral container restarts."""
    if not file_bytes:
        return None
    try:
        from motor.motor_asyncio import AsyncIOMotorGridFSBucket

        bucket = AsyncIOMotorGridFSBucket(db, bucket_name="case_documents")
        meta = dict(metadata or {})
        if content_type:
            meta["content_type"] = content_type
        fid = await bucket.upload_from_stream(
            filename or "document",
            io.BytesIO(file_bytes),
            metadata=meta,
        )
        return str(fid)
    except Exception as e:
        logger.warning("Failed to persist document in GridFS: %s", e)
        return None


async def read_document_from_gridfs(
    db: Any,
    doc: Optional[Dict[str, Any]],
    extra_ids: Optional[list] = None,
) -> Optional[bytes]:
    """Read stored document bytes from GridFS across known buckets if local disk file is unavailable."""
    if not doc and not extra_ids:
        return None

    import re
    from bson import ObjectId
    from motor.motor_asyncio import AsyncIOMotorGridFSBucket

    raw_candidates = []
    if doc:
        for key in ("gridfs_file_id", "gridfs_id", "file_id", "resume_file_id"):
            if doc.get(key):
                raw_candidates.append(str(doc[key]))
        for url_key in ("file_path", "file_url"):
            val = str(doc.get(url_key) or "")
            raw_candidates.extend(re.findall(r"\b[0-9a-fA-F]{24}\b", val))
    for eid in extra_ids or []:
        if eid:
            raw_candidates.append(str(eid))

    object_ids = []
    seen = set()
    for cand in raw_candidates:
        c = cand.strip()
        if c and c not in seen and ObjectId.is_valid(c):
            seen.add(c)
            object_ids.append(ObjectId(c))

    if not object_ids:
        return None

    for oid in object_ids:
        for bucket_name in ("case_documents", "fs", "bulk_resumes", "resumes", "pre_assessments"):
            try:
                bucket = AsyncIOMotorGridFSBucket(db, bucket_name=bucket_name)
                stream = await bucket.open_download_stream(oid)
                data = await stream.read()
                if data:
                    return data
            except Exception:
                continue
    return None


