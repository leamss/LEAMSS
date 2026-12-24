"""Website Blogs Router — Bi-directional sync with leamss.com/admin/blogs (MySQL)
and individual employee blog tracking + audit logs inside the LEAMSS Portal.
"""
from __future__ import annotations

import os
import re
import uuid
import secrets
import logging
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from core.auth import get_current_user
from core.database import db, users_col, audit_logs_col

logger = logging.getLogger("website_blogs")

router = APIRouter(prefix="/website-blogs", tags=["Website Blogs"])

blogs_col = db["website_blogs"]
categories_col = db["website_blog_categories"]
blog_audit_col = db["website_blog_audit_logs"]
settings_col = db["app_settings"]

_ADMIN_ROLES = {"admin", "admin_owner", "super_admin", "superadmin", "marketing_head", "hr_head"}


def _is_manager_or_admin(user: dict) -> bool:
    role = str(user.get("role") or "").lower()
    rbac = str(user.get("rbac_role") or "").lower()
    perms = set(user.get("permissions") or [])
    if role in _ADMIN_ROLES or rbac in _ADMIN_ROLES or "*" in perms:
        return True
    if perms & {"marketing.view.all", "content.view.all", "employee.view.all"}:
        return True
    return any(k in rbac for k in ("head", "manager", "director", "admin", "owner"))


def _slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or f"blog-{uuid.uuid4().hex[:8]}"


def _serialize_doc(doc: dict) -> dict:
    if not doc:
        return doc
    d = dict(doc)
    d.pop("_id", None)
    for k, v in list(d.items()):
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


async def _log_blog_audit(
    actor: dict,
    action: str,
    blog_id: Optional[str] = None,
    blog_title: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
):
    now = datetime.now(timezone.utc)
    entry = {
        "id": str(uuid.uuid4()),
        "actor_id": actor.get("id"),
        "actor_name": actor.get("name") or actor.get("email") or "Unknown",
        "actor_email": actor.get("email") or "",
        "actor_role": actor.get("rbac_role") or actor.get("role") or "",
        "action": action,
        "blog_id": blog_id,
        "blog_title": blog_title,
        "details": details or {},
        "date_str": now.strftime("%Y-%m-%d"),
        "day_str": now.strftime("%A"),
        "time_str": now.strftime("%H:%M:%S UTC"),
        "created_at": now,
    }
    await blog_audit_col.insert_one(entry)
    try:
        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()),
            "entity_type": "website_blog",
            "entity_id": blog_id or "",
            "action": action,
            "user_id": actor.get("id"),
            "user_name": entry["actor_name"],
            "details": {"title": blog_title, **(details or {})},
            "created_at": now,
        })
    except Exception:
        pass


async def _get_mysql_config() -> Dict[str, Any]:
    saved = await settings_col.find_one({"key": "website_mysql_config"}, {"_id": 0})
    cfg = (saved or {}).get("value") or {}
    bridge_url = (cfg.get("bridge_url") or os.environ.get("WEBSITE_BLOG_BRIDGE_URL") or "").strip()
    bridge_key = (cfg.get("bridge_key") or os.environ.get("WEBSITE_BLOG_BRIDGE_KEY") or "").strip()
    if not bridge_key:
        bridge_key = secrets.token_hex(20)
        await settings_col.update_one(
            {"key": "website_mysql_config"},
            {"$set": {"key": "website_mysql_config", "value": {**cfg, "bridge_key": bridge_key}, "updated_at": datetime.now(timezone.utc)}},
            upsert=True,
        )
    host = cfg.get("host") or os.environ.get("WEBSITE_MYSQL_HOST") or os.environ.get("MYSQL_HOST") or ""
    port = int(cfg.get("port") or os.environ.get("WEBSITE_MYSQL_PORT") or os.environ.get("MYSQL_PORT") or 3306)
    user = cfg.get("user") or os.environ.get("WEBSITE_MYSQL_USER") or os.environ.get("MYSQL_USER") or "hosldwuh_staging"
    password = cfg.get("password") or os.environ.get("WEBSITE_MYSQL_PASSWORD") or os.environ.get("MYSQL_PASSWORD") or ""
    database = cfg.get("database") or os.environ.get("WEBSITE_MYSQL_DB") or os.environ.get("MYSQL_DB") or "hosldwuh_staging"
    website_url = (cfg.get("website_url") or os.environ.get("WEBSITE_BASE_URL") or "https://leamss.com").rstrip("/")
    mode = cfg.get("mode") or ("bridge" if bridge_url else "mysql")
    bridge_ok = bool(bridge_url and bridge_key)
    mysql_ok = bool(host and user and database and (password or cfg.get("allow_empty_password")))
    configured = bridge_ok if mode == "bridge" else (mysql_ok or bridge_ok)
    return {
        "mode": mode,
        "bridge_url": bridge_url,
        "bridge_key": bridge_key,
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "database": database,
        "website_url": website_url,
        "configured": configured,
    }


async def _bridge_call(cfg: Dict[str, Any], action: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    body = {"action": action, "bridge_key": cfg["bridge_key"], **(payload or {})}
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        resp = await client.post(
            cfg["bridge_url"],
            params={"key": cfg["bridge_key"]},
            json=body,
            headers={"X-Bridge-Key": cfg["bridge_key"], "Content-Type": "application/json"},
        )
    try:
        data = resp.json()
    except Exception:
        raise RuntimeError(f"Bridge returned HTTP {resp.status_code}: {resp.text[:200]}")
    if resp.status_code >= 400 or not data.get("ok"):
        raise RuntimeError(data.get("error") or f"Bridge HTTP {resp.status_code}")
    return data


def _open_pymysql(cfg: Dict[str, Any]):
    import pymysql
    return pymysql.connect(
        host=cfg["host"],
        port=int(cfg["port"]),
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=10,
        read_timeout=20,
        write_timeout=20,
        charset="utf8mb4",
    )


def _discover_tables_and_cols(cur) -> Dict[str, Any]:
    cur.execute("SHOW TABLES")
    raw_tables = [list(r.values())[0] for r in cur.fetchall()]
    lower_map = {t.lower(): t for t in raw_tables}

    blog_table = None
    for cand in ("blogs", "blog", "blog_posts", "posts", "tbl_blogs"):
        if cand in lower_map:
            blog_table = lower_map[cand]
            break
    if not blog_table:
        for t in raw_tables:
            tl = t.lower()
            if "blog" in tl and "cat" not in tl and "tag" not in tl and "comment" not in tl:
                blog_table = t
                break

    cat_table = None
    for cand in ("blog_categories", "blog_category", "categories", "tbl_blog_categories"):
        if cand in lower_map:
            cat_table = lower_map[cand]
            break

    blog_cols: List[str] = []
    cat_cols: List[str] = []
    if blog_table:
        cur.execute(f"DESCRIBE `{blog_table}`")
        blog_cols = [r["Field"] for r in cur.fetchall()]
    if cat_table:
        cur.execute(f"DESCRIBE `{cat_table}`")
        cat_cols = [r["Field"] for r in cur.fetchall()]

    return {
        "blog_table": blog_table,
        "blog_cols": blog_cols,
        "cat_table": cat_table,
        "cat_cols": cat_cols,
    }


def _pick_col(cols: List[str], candidates: List[str]) -> Optional[str]:
    lower = {c.lower(): c for c in cols}
    for cand in candidates:
        if cand.lower() in lower:
            return lower[cand.lower()]
    return None


def _sync_mysql_pull_and_push_sync(cfg: Dict[str, Any], mongo_blogs: List[dict]) -> Dict[str, Any]:
    conn = _open_pymysql(cfg)
    try:
        with conn.cursor() as cur:
            schema = _discover_tables_and_cols(cur)
            blog_table = schema["blog_table"]
            blog_cols = schema["blog_cols"]
            cat_table = schema["cat_table"]
            cat_cols = schema["cat_cols"]

            if not blog_table:
                raise RuntimeError("No blogs table found in website MySQL database")

            categories: List[dict] = []
            if cat_table:
                cur.execute(f"SELECT * FROM `{cat_table}`")
                cat_rows = cur.fetchall()
                cid_col = _pick_col(cat_cols, ["id", "category_id"]) or "id"
                cname_col = _pick_col(cat_cols, ["name", "category_name", "title"]) or "name"
                cslug_col = _pick_col(cat_cols, ["slug", "url_slug"])
                for cr in cat_rows:
                    categories.append({
                        "website_category_id": str(cr.get(cid_col, "")),
                        "name": str(cr.get(cname_col) or "General"),
                        "slug": str(cr.get(cslug_col) or _slugify(str(cr.get(cname_col) or "general"))),
                    })

            cur.execute(f"SELECT * FROM `{blog_table}` ORDER BY 1 DESC LIMIT 500")
            rows = cur.fetchall()

            id_c = _pick_col(blog_cols, ["id", "blog_id"]) or "id"
            title_c = _pick_col(blog_cols, ["title", "blog_title", "heading", "name"])
            slug_c = _pick_col(blog_cols, ["slug", "url_slug", "blog_slug"])
            content_c = _pick_col(blog_cols, ["content", "description", "body", "long_description", "blog_description"])
            short_c = _pick_col(blog_cols, ["short_description", "excerpt", "summary", "short_desc"])
            cat_c = _pick_col(blog_cols, ["category_id", "category", "cat_id"])
            img_c = _pick_col(blog_cols, ["image", "featured_image", "thumbnail", "banner_image", "blog_image"])
            status_c = _pick_col(blog_cols, ["status", "is_active", "is_published", "publish_status"])
            created_c = _pick_col(blog_cols, ["created_at", "created_on", "date_created"])
            posted_c = _pick_col(blog_cols, ["posted_on", "published_at", "publish_date", "posted_date", "schedule_date"])
            meta_t_c = _pick_col(blog_cols, ["meta_title", "seo_title"])
            meta_d_c = _pick_col(blog_cols, ["meta_description", "seo_description"])
            meta_k_c = _pick_col(blog_cols, ["meta_keywords", "keywords", "tags"])

            pulled_rows: List[dict] = []
            for r in rows:
                raw_status = r.get(status_c) if status_c else 1
                posted_val = r.get(posted_c) if posted_c else None
                created_val = r.get(created_c) if created_c else None
                status_norm = "published"
                if isinstance(raw_status, str):
                    sl = raw_status.strip().lower()
                    if sl in ("0", "draft", "inactive", "pending"):
                        status_norm = "draft"
                    elif sl in ("scheduled", "2"):
                        status_norm = "scheduled"
                elif raw_status in (0, False):
                    status_norm = "draft"

                if posted_val and isinstance(posted_val, datetime) and posted_val > datetime.now():
                    status_norm = "scheduled"

                title_val = str(r.get(title_c) or "Untitled Blog") if title_c else "Untitled Blog"
                slug_val = str(r.get(slug_c) or _slugify(title_val)) if slug_c else _slugify(title_val)
                pulled_rows.append({
                    "website_blog_id": str(r.get(id_c, "")),
                    "title": title_val,
                    "slug": slug_val,
                    "content": str(r.get(content_c) or "") if content_c else "",
                    "short_description": str(r.get(short_c) or "") if short_c else "",
                    "category_id": str(r.get(cat_c) or "") if cat_c else "",
                    "featured_image": str(r.get(img_c) or "") if img_c else "",
                    "status": status_norm,
                    "created_on": created_val.isoformat() if isinstance(created_val, datetime) else str(created_val or ""),
                    "posted_on": posted_val.isoformat() if isinstance(posted_val, datetime) else str(posted_val or ""),
                    "meta_title": str(r.get(meta_t_c) or "") if meta_t_c else "",
                    "meta_description": str(r.get(meta_d_c) or "") if meta_d_c else "",
                    "meta_keywords": str(r.get(meta_k_c) or "") if meta_k_c else "",
                    "website_url": f"{cfg['website_url']}/blog/{slug_val}",
                })

            return {
                "schema": schema,
                "categories": categories,
                "blogs": pulled_rows,
            }
    finally:
        conn.close()


def _upsert_blog_in_mysql_sync(cfg: Dict[str, Any], blog_doc: dict) -> Optional[str]:
    conn = _open_pymysql(cfg)
    try:
        with conn.cursor() as cur:
            schema = _discover_tables_and_cols(cur)
            blog_table = schema["blog_table"]
            blog_cols = schema["blog_cols"]
            if not blog_table:
                return None

            id_c = _pick_col(blog_cols, ["id", "blog_id"]) or "id"
            col_map = {
                _pick_col(blog_cols, ["title", "blog_title", "heading", "name"]): blog_doc.get("title"),
                _pick_col(blog_cols, ["slug", "url_slug", "blog_slug"]): blog_doc.get("slug"),
                _pick_col(blog_cols, ["content", "description", "body", "long_description", "blog_description"]): blog_doc.get("content"),
                _pick_col(blog_cols, ["short_description", "excerpt", "summary", "short_desc"]): blog_doc.get("short_description"),
                _pick_col(blog_cols, ["category_id", "category", "cat_id"]): blog_doc.get("category_id") or None,
                _pick_col(blog_cols, ["image", "featured_image", "thumbnail", "banner_image", "blog_image"]): blog_doc.get("featured_image") or None,
                _pick_col(blog_cols, ["meta_title", "seo_title"]): blog_doc.get("meta_title") or blog_doc.get("title"),
                _pick_col(blog_cols, ["meta_description", "seo_description"]): blog_doc.get("meta_description") or blog_doc.get("short_description"),
                _pick_col(blog_cols, ["meta_keywords", "keywords", "tags"]): blog_doc.get("meta_keywords") or "",
            }
            status_c = _pick_col(blog_cols, ["status", "is_active", "is_published", "publish_status"])
            if status_c:
                col_map[status_c] = 1 if blog_doc.get("status") == "published" else (2 if blog_doc.get("status") == "scheduled" else 0)

            posted_c = _pick_col(blog_cols, ["posted_on", "published_at", "publish_date", "posted_date", "schedule_date"])
            if posted_c and blog_doc.get("posted_on"):
                col_map[posted_c] = str(blog_doc["posted_on"])[:19].replace("T", " ")

            filtered = {k: v for k, v in col_map.items() if k is not None and v is not None}
            if not filtered:
                return None

            wb_id = blog_doc.get("website_blog_id")
            if wb_id:
                set_clause = ", ".join(f"`{k}` = %s" for k in filtered.keys())
                cur.execute(f"UPDATE `{blog_table}` SET {set_clause} WHERE `{id_c}` = %s", list(filtered.values()) + [wb_id])
                conn.commit()
                return str(wb_id)

            created_c = _pick_col(blog_cols, ["created_at", "created_on", "date_created"])
            if created_c and created_c not in filtered:
                filtered[created_c] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            cols_sql = ", ".join(f"`{k}`" for k in filtered.keys())
            placeholders = ", ".join(["%s"] * len(filtered))
            cur.execute(f"INSERT INTO `{blog_table}` ({cols_sql}) VALUES ({placeholders})", list(filtered.values()))
            conn.commit()
            return str(cur.lastrowid) if cur.lastrowid else None
    finally:
        conn.close()


def _delete_blog_in_mysql_sync(cfg: Dict[str, Any], website_blog_id: str) -> None:
    conn = _open_pymysql(cfg)
    try:
        with conn.cursor() as cur:
            schema = _discover_tables_and_cols(cur)
            blog_table = schema["blog_table"]
            blog_cols = schema["blog_cols"]
            if not blog_table:
                return
            id_c = _pick_col(blog_cols, ["id", "blog_id"]) or "id"
            cur.execute(f"DELETE FROM `{blog_table}` WHERE `{id_c}` = %s", [website_blog_id])
            conn.commit()
    finally:
        conn.close()


# ────────────────────────────────────────────────────────────
# Request Models
# ────────────────────────────────────────────────────────────
class BlogCreateRequest(BaseModel):
    title: str
    slug: Optional[str] = None
    category_id: Optional[str] = None
    category_name: Optional[str] = "General"
    short_description: Optional[str] = ""
    content: str
    featured_image: Optional[str] = ""
    image_base64: Optional[str] = None
    image_alt: Optional[str] = ""
    faqs: Optional[List[Dict[str, str]]] = None
    meta_title: Optional[str] = ""
    meta_description: Optional[str] = ""
    meta_keywords: Optional[str] = ""
    seo_og_title: Optional[str] = ""
    seo_canonical_url: Optional[str] = ""
    seo_google_bot: Optional[str] = "index, follow"
    seo_robots: Optional[str] = "index, follow"
    status: str = "published"  # published | scheduled | draft
    posted_on: Optional[str] = None
    scheduled_at: Optional[str] = None
    author_id: Optional[str] = None
    sync_to_website: bool = True


class BlogUpdateRequest(BaseModel):
    title: Optional[str] = None
    slug: Optional[str] = None
    category_id: Optional[str] = None
    category_name: Optional[str] = None
    short_description: Optional[str] = None
    content: Optional[str] = None
    featured_image: Optional[str] = None
    image_base64: Optional[str] = None
    image_alt: Optional[str] = None
    faqs: Optional[List[Dict[str, str]]] = None
    meta_title: Optional[str] = None
    meta_description: Optional[str] = None
    meta_keywords: Optional[str] = None
    seo_og_title: Optional[str] = None
    seo_canonical_url: Optional[str] = None
    seo_google_bot: Optional[str] = None
    seo_robots: Optional[str] = None
    status: Optional[str] = None
    posted_on: Optional[str] = None
    scheduled_at: Optional[str] = None
    author_id: Optional[str] = None
    sync_to_website: bool = True


class CategoryCreateRequest(BaseModel):
    name: str
    slug: Optional[str] = None
    meta_title: Optional[str] = ""
    meta_description: Optional[str] = ""
    meta_keywords: Optional[str] = ""


class MysqlConfigRequest(BaseModel):
    mode: str = "bridge"  # bridge | mysql
    bridge_url: str = ""
    bridge_key: str = ""
    host: str = ""
    port: int = 3306
    user: str = ""
    password: str = ""
    database: str = ""
    website_url: str = "https://leamss.com"


# ────────────────────────────────────────────────────────────
# Endpoints
# ────────────────────────────────────────────────────────────
@router.get("")
async def list_website_blogs(
    status: str = Query("all"),
    author_id: str = Query("all"),
    category_id: str = Query("all"),
    search: str = Query(""),
    current_user: dict = Depends(get_current_user),
):
    query: Dict[str, Any] = {}
    if status and status != "all":
        query["status"] = status
    if author_id and author_id != "all":
        query["author_id"] = author_id
    if category_id and category_id != "all":
        query["category_id"] = category_id
    if search.strip():
        rx = {"$regex": re.escape(search.strip()), "$options": "i"}
        query["$or"] = [{"title": rx}, {"author_name": rx}, {"category_name": rx}, {"slug": rx}]

    docs = await blogs_col.find(query).sort("created_at", -1).to_list(500)
    cats = await categories_col.find({}).sort("name", 1).to_list(200)
    cfg = await _get_mysql_config()

    # Employees list for filter/assignment
    emp_docs = await users_col.find(
        {"role": {"$ne": "client"}},
        {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "rbac_role": 1, "department": 1},
    ).to_list(300)

    return {
        "blogs": [_serialize_doc(d) for d in docs],
        "categories": [_serialize_doc(c) for c in cats],
        "employees": emp_docs,
        "mysql_configured": cfg["configured"],
        "website_url": cfg["website_url"],
    }


@router.post("/sync")
async def sync_with_website(current_user: dict = Depends(get_current_user)):
    cfg = await _get_mysql_config()
    if not cfg["configured"]:
        return {
            "ok": False,
            "mysql_configured": False,
            "message": "Website MySQL credentials not configured yet. Set WEBSITE_MYSQL_HOST/USER/PASSWORD/DB or configure in Connection Settings.",
        }

    try:
        if cfg["mode"] == "bridge" and cfg["bridge_url"]:
            res = await _bridge_call(cfg, "list")
            for b in res.get("blogs", []):
                b["website_url"] = f"{cfg['website_url']}/blog/{b.get('slug', '')}"
        else:
            res = _sync_mysql_pull_and_push_sync(cfg, [])
    except Exception as exc:
        logger.warning("Website blog sync error: %s", exc)
        raise HTTPException(status_code=502, detail=f"Could not connect to leamss.com: {exc}")

    now = datetime.now(timezone.utc)
    cats_synced = 0
    for c in res["categories"]:
        await categories_col.update_one(
            {"slug": c["slug"]},
            {"$set": {**c, "updated_at": now}, "$setOnInsert": {"id": str(uuid.uuid4()), "created_at": now}},
            upsert=True,
        )
        cats_synced += 1

    cat_lookup = {c["website_category_id"]: c["name"] for c in res["categories"] if c.get("website_category_id")}
    blogs_synced = 0
    for b in res["blogs"]:
        existing = await blogs_col.find_one({"$or": [{"website_blog_id": b["website_blog_id"]}, {"slug": b["slug"]}]})
        update_fields = {
            "website_blog_id": b["website_blog_id"],
            "title": b["title"],
            "slug": b["slug"],
            "content": b["content"],
            "short_description": b["short_description"],
            "category_id": b["category_id"],
            "category_name": cat_lookup.get(b["category_id"], (existing or {}).get("category_name") or "General"),
            "featured_image": b["featured_image"],
            "blog_image": b.get("blog_image", ""),
            "image_alt": b.get("image_alt", ""),
            "faqs": b.get("faqs") or [],
            "status": b["status"],
            "created_on": b["created_on"] or (existing or {}).get("created_on") or now.strftime("%d %b, %Y"),
            "posted_on": b["posted_on"] or (existing or {}).get("posted_on") or now.strftime("%d %b, %Y"),
            "scheduled_at": b.get("scheduled_at") or (existing or {}).get("scheduled_at") or "",
            "meta_title": b["meta_title"],
            "meta_description": b["meta_description"],
            "meta_keywords": b["meta_keywords"],
            "seo_og_title": b.get("seo_og_title", ""),
            "seo_canonical_url": b.get("seo_canonical_url", ""),
            "seo_google_bot": b.get("seo_google_bot", "index, follow"),
            "seo_robots": b.get("seo_robots", "index, follow"),
            "website_url": b["website_url"],
            "synced_to_website": True,
            "last_synced_at": now,
            "updated_at": now,
        }
        if existing:
            await blogs_col.update_one({"id": existing["id"]}, {"$set": update_fields})
        else:
            await blogs_col.insert_one({
                "id": str(uuid.uuid4()),
                **update_fields,
                "author_id": "website_admin",
                "author_name": "leamss.com Admin",
                "author_email": "",
                "author_role": "website",
                "created_at": now,
            })
        blogs_synced += 1

    await _log_blog_audit(
        current_user,
        "synced_from_website",
        details={"blogs_synced": blogs_synced, "categories_synced": cats_synced},
    )
    return {
        "ok": True,
        "mysql_configured": True,
        "blogs_synced": blogs_synced,
        "categories_synced": cats_synced,
        "message": f"Synced {blogs_synced} blogs and {cats_synced} categories from {cfg['website_url']}",
    }


@router.post("")
async def create_website_blog(req: BlogCreateRequest, current_user: dict = Depends(get_current_user)):
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="Blog title is required")

    now = datetime.now(timezone.utc)
    author = current_user
    if req.author_id and req.author_id != current_user.get("id") and _is_manager_or_admin(current_user):
        found = await users_col.find_one({"id": req.author_id}, {"_id": 0, "password": 0})
        if found:
            author = found

    slug = _slugify(req.slug or req.title)
    cfg = await _get_mysql_config()
    posted_on = req.posted_on or now.strftime("%Y-%m-%d")

    doc = {
        "id": str(uuid.uuid4()),
        "website_blog_id": None,
        "title": req.title.strip(),
        "slug": slug,
        "category_id": req.category_id or "",
        "category_name": req.category_name or "General",
        "short_description": req.short_description or "",
        "content": req.content,
        "featured_image": req.featured_image or "",
        "image_alt": req.image_alt or req.title.strip(),
        "faqs": req.faqs or [],
        "meta_title": req.meta_title or req.title.strip(),
        "meta_description": req.meta_description or req.short_description or "",
        "meta_keywords": req.meta_keywords or "",
        "seo_og_title": req.seo_og_title or req.meta_title or req.title.strip(),
        "seo_canonical_url": req.seo_canonical_url or f"{cfg['website_url']}/{slug}",
        "seo_google_bot": req.seo_google_bot or "index, follow",
        "seo_robots": req.seo_robots or "index, follow",
        "status": req.status if req.status in ("published", "scheduled", "draft") else "published",
        "created_on": now.strftime("%Y-%m-%d"),
        "posted_on": posted_on,
        "scheduled_at": req.scheduled_at or "",
        "author_id": author.get("id"),
        "author_name": author.get("name") or author.get("email") or "Employee",
        "author_email": author.get("email") or "",
        "author_role": author.get("rbac_role") or author.get("role") or "",
        "department": author.get("department") or "",
        "website_url": f"{cfg['website_url']}/blog/{slug}",
        "synced_to_website": False,
        "last_synced_at": None,
        "created_at": now,
        "updated_at": now,
    }

    sync_error = None
    if req.sync_to_website and cfg["configured"]:
        try:
            if cfg["mode"] == "bridge" and cfg["bridge_url"]:
                bridge_payload = {**doc}
                if req.image_base64:
                    bridge_payload["image_base64"] = req.image_base64
                bres = await _bridge_call(cfg, "upsert", {"blog": bridge_payload})
                wb_id = bres.get("website_blog_id")
                if bres.get("blog_image"):
                    doc["blog_image"] = bres["blog_image"]
                    doc["featured_image"] = f"{cfg['website_url']}/public/assets/blogs/{bres['blog_image']}"
            else:
                wb_id = _upsert_blog_in_mysql_sync(cfg, doc)
            if wb_id:
                doc["website_blog_id"] = wb_id
                doc["synced_to_website"] = True
                doc["last_synced_at"] = now
        except Exception as exc:
            sync_error = str(exc)
            logger.warning("Failed to push new blog to website: %s", exc)

    await blogs_col.insert_one(doc)
    await _log_blog_audit(
        current_user,
        f"created_{doc['status']}",
        blog_id=doc["id"],
        blog_title=doc["title"],
        details={
            "author_name": doc["author_name"],
            "synced_to_website": doc["synced_to_website"],
            "sync_error": sync_error,
        },
    )
    try:
        from routers.social_media import _notify_marketing_head
        await _notify_marketing_head(
            current_user,
            "Website Blog Approval Needed",
            f"{doc.get('author_name', 'Employee')} submitted website blog \"{doc.get('title')}\" ({doc.get('status')}).",
            notif_type="website_blog_approval",
        )
    except Exception:
        pass

    return {
        "blog": _serialize_doc(doc),
        "synced_to_website": doc["synced_to_website"],
        "sync_error": sync_error,
    }


@router.put("/{blog_id}")
async def update_website_blog(blog_id: str, req: BlogUpdateRequest, current_user: dict = Depends(get_current_user)):
    existing = await blogs_col.find_one({"id": blog_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Blog not found")

    if existing.get("author_id") != current_user.get("id") and not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only the author or an admin/manager can edit this blog")

    now = datetime.now(timezone.utc)
    updates: Dict[str, Any] = {"updated_at": now}
    for field in (
        "title", "slug", "category_id", "category_name", "short_description",
        "content", "featured_image", "image_alt", "faqs", "meta_title", "meta_description", "meta_keywords",
        "seo_og_title", "seo_canonical_url", "seo_google_bot", "seo_robots",
        "status", "posted_on", "scheduled_at",
    ):
        val = getattr(req, field)
        if val is not None:
            updates[field] = val

    if req.author_id and _is_manager_or_admin(current_user):
        found = await users_col.find_one({"id": req.author_id}, {"_id": 0, "password": 0})
        if found:
            updates["author_id"] = found.get("id")
            updates["author_name"] = found.get("name") or found.get("email")
            updates["author_email"] = found.get("email") or ""
            updates["author_role"] = found.get("rbac_role") or found.get("role") or ""

    cfg = await _get_mysql_config()
    if "slug" in updates:
        updates["slug"] = _slugify(updates["slug"])
        updates["website_url"] = f"{cfg['website_url']}/blog/{updates['slug']}"

    merged = {**existing, **updates}
    sync_error = None
    if req.sync_to_website and cfg["configured"]:
        try:
            if cfg["mode"] == "bridge" and cfg["bridge_url"]:
                bridge_payload = {**merged}
                if req.image_base64:
                    bridge_payload["image_base64"] = req.image_base64
                bres = await _bridge_call(cfg, "upsert", {"blog": bridge_payload})
                wb_id = bres.get("website_blog_id")
                if bres.get("blog_image"):
                    updates["blog_image"] = bres["blog_image"]
                    updates["featured_image"] = f"{cfg['website_url']}/public/assets/blogs/{bres['blog_image']}"
            else:
                wb_id = _upsert_blog_in_mysql_sync(cfg, merged)
            if wb_id:
                updates["website_blog_id"] = wb_id
                updates["synced_to_website"] = True
                updates["last_synced_at"] = now
        except Exception as exc:
            sync_error = str(exc)

    await blogs_col.update_one({"id": blog_id}, {"$set": updates})
    updated = await blogs_col.find_one({"id": blog_id})
    await _log_blog_audit(
        current_user,
        "updated",
        blog_id=blog_id,
        blog_title=(updated or {}).get("title"),
        details={"status": (updated or {}).get("status"), "sync_error": sync_error},
    )
    return {"blog": _serialize_doc(updated), "sync_error": sync_error}


@router.delete("/{blog_id}")
async def delete_website_blog(blog_id: str, current_user: dict = Depends(get_current_user)):
    existing = await blogs_col.find_one({"id": blog_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Blog not found")
    if existing.get("author_id") != current_user.get("id") and not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Not authorized to delete this blog")

    cfg = await _get_mysql_config()
    if existing.get("website_blog_id") and cfg["configured"]:
        try:
            if cfg["mode"] == "bridge" and cfg["bridge_url"]:
                await _bridge_call(cfg, "delete", {"website_blog_id": str(existing["website_blog_id"])})
            else:
                _delete_blog_in_mysql_sync(cfg, str(existing["website_blog_id"]))
        except Exception as exc:
            logger.warning("Failed to delete blog from website: %s", exc)

    await blogs_col.delete_one({"id": blog_id})
    await _log_blog_audit(
        current_user,
        "deleted",
        blog_id=blog_id,
        blog_title=existing.get("title"),
    )
    return {"ok": True}


@router.get("/categories")
async def list_categories(current_user: dict = Depends(get_current_user)):
    cats = await categories_col.find({}).sort("name", 1).to_list(200)
    return {"categories": [_serialize_doc(c) for c in cats]}


@router.post("/categories")
async def create_category(req: CategoryCreateRequest, current_user: dict = Depends(get_current_user)):
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="Category name required")
    now = datetime.now(timezone.utc)
    slug = _slugify(req.slug or req.name)
    existing = await categories_col.find_one({"slug": slug})
    if existing:
        return {"category": _serialize_doc(existing)}
    doc = {
        "id": str(uuid.uuid4()),
        "name": req.name.strip(),
        "slug": slug,
        "created_by": current_user.get("name") or current_user.get("email"),
        "created_at": now,
    }
    await categories_col.insert_one(doc)
    await _log_blog_audit(current_user, "category_created", blog_title=doc["name"])
    return {"category": _serialize_doc(doc)}


@router.get("/employee-stats")
async def employee_blog_stats(current_user: dict = Depends(get_current_user)):
    is_mgr = _is_manager_or_admin(current_user)
    query: Dict[str, Any] = {} if is_mgr else {"author_id": current_user.get("id")}
    blogs = await blogs_col.find(query).to_list(1000)

    month_prefix = datetime.now(timezone.utc).strftime("%Y-%m")
    by_emp: Dict[str, Dict[str, Any]] = {}
    for b in blogs:
        aid = b.get("author_id") or "unknown"
        if aid not in by_emp:
            by_emp[aid] = {
                "author_id": aid,
                "author_name": b.get("author_name") or "Unknown",
                "author_email": b.get("author_email") or "",
                "author_role": b.get("author_role") or "",
                "total_blogs": 0,
                "published_count": 0,
                "scheduled_count": 0,
                "draft_count": 0,
                "synced_to_website_count": 0,
                "this_month_count": 0,
                "last_posted_on": "",
            }
        rec = by_emp[aid]
        rec["total_blogs"] += 1
        st = b.get("status") or "published"
        if st == "published":
            rec["published_count"] += 1
        elif st == "scheduled":
            rec["scheduled_count"] += 1
        else:
            rec["draft_count"] += 1
        if b.get("synced_to_website"):
            rec["synced_to_website_count"] += 1
        ca = b.get("created_at")
        ca_str = ca.isoformat() if isinstance(ca, datetime) else str(ca or "")
        if ca_str.startswith(month_prefix) or str(b.get("posted_on") or "").startswith(month_prefix):
            rec["this_month_count"] += 1
        po = str(b.get("posted_on") or b.get("created_on") or "")
        if po > rec["last_posted_on"]:
            rec["last_posted_on"] = po

    leaderboard = sorted(by_emp.values(), key=lambda x: (x["published_count"], x["total_blogs"]), reverse=True)
    audit_query = {} if is_mgr else {"actor_id": current_user.get("id")}
    audits = await blog_audit_col.find(audit_query).sort("created_at", -1).to_list(100)

    return {
        "is_manager": is_mgr,
        "is_admin": str(current_user.get("role") or "").lower() in ("admin", "admin_owner", "super_admin", "superadmin") or str(current_user.get("rbac_role") or "").lower() in ("admin", "admin_owner", "super_admin", "superadmin") or str(current_user.get("email") or "").lower() == "admin@leamss.com",
        "employee_stats": leaderboard if is_mgr else [],
        "audit_logs": [_serialize_doc(a) for a in audits],
    }


class BlogReviewRequest(BaseModel):
    review_status: str  # approved | needs_revision | rejected | pending
    review_note: str = ""


@router.post("/{blog_id}/review")
async def review_website_blog(blog_id: str, req: BlogReviewRequest, current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Only Marketing Head / Admin can approve or review blogs")
    existing = await blogs_col.find_one({"id": blog_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Blog not found")
    if req.review_status not in ("approved", "needs_revision", "rejected", "pending"):
        raise HTTPException(status_code=400, detail="Invalid review_status")
    caller_role = str(current_user.get("rbac_role") or current_user.get("role") or "").lower()
    is_admin_caller = caller_role in ("admin", "admin_owner", "super_admin", "superadmin") or str(current_user.get("email") or "").lower() == "admin@leamss.com"
    author_role = str(existing.get("author_role") or "").lower()
    if (author_role in ("marketing_head", "marketing_manager") or existing.get("author_id") == current_user.get("id")) and not is_admin_caller:
        raise HTTPException(status_code=403, detail="Admin approval is required for Marketing Head / own blog")
    reviewer_name = current_user.get("name") or current_user.get("email") or "Marketing Head"
    now = datetime.now(timezone.utc)
    rev_count = int(existing.get("revision_count") or 0)
    if req.review_status == "needs_revision":
        rev_count += 1
    await blogs_col.update_one(
        {"id": blog_id},
        {"$set": {
            "review_status": req.review_status,
            "review_note": req.review_note.strip(),
            "revision_count": rev_count,
            "reviewed_by": current_user.get("id", ""),
            "reviewed_by_name": reviewer_name,
            "reviewed_at": now,
            "updated_at": now,
        }},
    )
    await _log_blog_audit(
        current_user,
        f"review_{req.review_status}",
        blog_id=blog_id,
        blog_title=existing.get("title"),
        details={"review_note": req.review_note.strip()},
    )
    author_id = existing.get("author_id") or existing.get("created_by")
    if author_id and author_id != current_user.get("id"):
        try:
            await db["notifications"].insert_one({
                "id": str(uuid.uuid4()),
                "user_id": author_id,
                "title": f"Website Blog {req.review_status.replace('_', ' ').title()}",
                "message": f"{reviewer_name} marked \"{existing.get('title')}\" as {req.review_status}" + (f": {req.review_note.strip()}" if req.review_note.strip() else ""),
                "type": "website_blog_review",
                "link": "/portal/marketing/content-studio",
                "read": False,
                "created_at": now,
            })
        except Exception:
            pass
    updated = await blogs_col.find_one({"id": blog_id})
    return {"ok": True, "blog": _serialize_doc(updated)}


@router.get("/config")
async def get_blog_mysql_config(current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Admin / HOD only")
    cfg = await _get_mysql_config()
    return {
        "mode": cfg["mode"],
        "bridge_url": cfg["bridge_url"],
        "bridge_key": cfg["bridge_key"],
        "host": cfg["host"],
        "port": cfg["port"],
        "user": cfg["user"],
        "database": cfg["database"],
        "website_url": cfg["website_url"],
        "configured": cfg["configured"],
        "has_password": bool(cfg["password"]),
    }


@router.post("/config")
async def save_blog_mysql_config(req: MysqlConfigRequest, current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Admin / HOD only")
    existing = await _get_mysql_config()
    password = req.password if req.password else existing["password"]
    bridge_key = req.bridge_key.strip() if req.bridge_key.strip() else existing["bridge_key"]
    val = {
        "mode": req.mode if req.mode in ("bridge", "mysql") else "bridge",
        "bridge_url": req.bridge_url.strip(),
        "bridge_key": bridge_key,
        "host": req.host.strip(),
        "port": int(req.port or 3306),
        "user": req.user.strip(),
        "password": password,
        "database": req.database.strip(),
        "website_url": (req.website_url or "https://leamss.com").strip().rstrip("/"),
    }
    await settings_col.update_one(
        {"key": "website_mysql_config"},
        {"$set": {"key": "website_mysql_config", "value": val, "updated_at": datetime.now(timezone.utc)}},
        upsert=True,
    )
    await _log_blog_audit(
        current_user,
        "website_config_updated",
        details={"mode": val["mode"], "bridge_url": val["bridge_url"], "host": val["host"]},
    )
    return {"ok": True, "configured": True}


@router.get("/bridge-script")
async def download_bridge_script(current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Admin / HOD only")
    cfg = await _get_mysql_config()
    tpl_path = Path(__file__).resolve().parent.parent / "templates" / "leamss_blog_bridge.php"
    if not tpl_path.is_file():
        raise HTTPException(status_code=404, detail="Bridge template missing")
    content = tpl_path.read_text(encoding="utf-8").replace("__BRIDGE_KEY__", cfg["bridge_key"])
    return PlainTextResponse(
        content=content,
        headers={
            "Content-Disposition": 'attachment; filename="leamss-blog-bridge.php"',
            "Cache-Control": "no-store, no-cache, must-revalidate",
        },
    )


@router.post("/test-bridge")
async def test_bridge_connection(current_user: dict = Depends(get_current_user)):
    if not _is_manager_or_admin(current_user):
        raise HTTPException(status_code=403, detail="Admin / HOD only")
    cfg = await _get_mysql_config()
    if not cfg["bridge_url"]:
        raise HTTPException(status_code=400, detail="Bridge URL is not set yet")
    try:
        res = await _bridge_call(cfg, "ping")
        return {"ok": True, **res}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Bridge test failed: {exc}")
