"""Unit tests for the upgraded Email Marketing Campaigns router."""
from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from routers import campaigns as camp_mod


class _FakeCursor:
    def __init__(self, docs):
        self._docs = list(docs)

    def sort(self, field, direction):
        return self

    async def to_list(self, limit):
        return [dict(d) for d in self._docs[:limit]]


class _FakeCollection:
    def __init__(self, initial=None):
        self.docs = [dict(d) for d in (initial or [])]

    def _matches(self, doc, query):
        for k, v in (query or {}).items():
            if k == "$or":
                if not any(self._matches(doc, sub) for sub in v):
                    return False
            elif isinstance(v, dict):
                if "$in" in v and doc.get(k) not in v["$in"]:
                    return False
                if "$ne" in v and doc.get(k) == v["$ne"]:
                    return False
                if "$regex" in v:
                    import re
                    flags = re.IGNORECASE if "i" in (v.get("$options") or "") else 0
                    if not re.search(v["$regex"], str(doc.get(k) or ""), flags):
                        return False
            elif doc.get(k) != v:
                return False
        return True

    def find(self, query=None, projection=None):
        matched = [dict(d) for d in self.docs if self._matches(d, query)]
        return _FakeCursor(matched)

    async def find_one(self, query=None, projection=None):
        for d in self.docs:
            if self._matches(d, query):
                return dict(d)
        return None

    async def insert_one(self, doc):
        self.docs.append(dict(doc))
        return MagicMock(inserted_id=doc.get("id"))

    async def update_one(self, query, update):
        for d in self.docs:
            if self._matches(d, query):
                for k, v in (update.get("$set") or {}).items():
                    d[k] = v
                for k, v in (update.get("$inc") or {}).items():
                    d[k] = (d.get(k) or 0) + v
                return MagicMock(matched_count=1)
        return MagicMock(matched_count=0)

    async def update_many(self, query, update):
        count = 0
        for d in self.docs:
            if self._matches(d, query):
                for k, v in (update.get("$set") or {}).items():
                    d[k] = v
                count += 1
        return MagicMock(matched_count=count)

    async def delete_one(self, query):
        for idx, d in enumerate(self.docs):
            if self._matches(d, query):
                self.docs.pop(idx)
                return MagicMock(deleted_count=1)
        return MagicMock(deleted_count=0)

    async def delete_many(self, query):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not self._matches(d, query)]
        return MagicMock(deleted_count=before - len(self.docs))

    async def count_documents(self, query=None):
        return sum(1 for d in self.docs if self._matches(d, query))


def test_render_placeholders_and_branded_html():
    recipient = {"name": "Aarav Sharma", "email": "aarav@example.com"}
    subj = camp_mod._render_placeholders("Hi {{first_name}}!", recipient)
    assert subj == "Hi Aarav!"

    html_out = camp_mod._wrap_branded_html(
        subject="Test",
        body="Hello {{name}}\n\nWelcome to LEAMSS.",
        unsubscribe_url="https://api.leamss.com/api/campaigns/unsubscribe/123",
        tracking_pixel_url="https://api.leamss.com/api/campaigns/track/open/123",
    )
    assert "LEAMSS" in html_out
    assert "Unsubscribe here" in html_out
    assert "track/open/123" in html_out


@pytest.mark.asyncio
async def test_campaign_lifecycle_send_and_tracking():
    fake_campaigns = _FakeCollection()
    fake_recipients = _FakeCollection()
    fake_unsubs = _FakeCollection([{"id": "u0", "email": "optout@example.com"}])
    fake_senders = _FakeCollection()
    fake_audits = _FakeCollection()
    fake_users = _FakeCollection([
        {"id": "1", "email": "alice@example.com", "name": "Alice", "role": "client", "status": "active"},
        {"id": "2", "email": "optout@example.com", "name": "Opt Out", "role": "client", "status": "active"},
        {"id": "3", "email": "ALICE@example.com", "name": "Alice Dup", "role": "client", "status": "active"},
    ])
    fake_leads = _FakeCollection()

    admin_user = {"id": "admin-1", "email": "admin@leamss.com", "name": "Rohit", "role": "admin"}
    req = MagicMock()
    req.base_url = "https://api.leamss.com/"
    req.headers = {}
    req.client = MagicMock(host="127.0.0.1")

    with (
        patch.object(camp_mod, "campaigns_col", fake_campaigns),
        patch.object(camp_mod, "campaign_recipients_col", fake_recipients),
        patch.object(camp_mod, "email_unsubscribes_col", fake_unsubs),
        patch.object(camp_mod, "sender_profiles_col", fake_senders),
        patch.object(camp_mod, "audit_logs_col", fake_audits),
        patch.object(camp_mod, "users_col", fake_users),
        patch.object(camp_mod, "leads_col", fake_leads),
        patch.object(camp_mod, "send_email", new=AsyncMock(return_value={"status": "preview_only", "delivery": "logged"})),
    ):
        sender_res = await camp_mod.create_sender_profile(
            {
                "from_name": "Priya — Sales",
                "from_address": "priya@leamss.com",
                "department": "sales",
                "is_default": True,
            },
            request=req,
            current_user=admin_user,
        )
        assert sender_res["profile"]["from_address"] == "priya@leamss.com"

        created = await camp_mod.create_campaign(
            {
                "name": "PR Promo",
                "subject": "Hi {{first_name}}",
                "body": "Body for {{name}}",
                "from_name": "Priya — Sales",
                "from_address": "priya@leamss.com",
                "target_audience": "clients",
            },
            request=req,
            current_user=admin_user,
        )
        cid = created["id"]

        preview = await camp_mod.preview_audience(target_audience="clients", target_roles=None, current_user=admin_user)
        assert preview["count"] == 1
        assert preview["unsubscribed_excluded"] == 1

        send_res = await camp_mod.send_campaign(cid, req, current_user=admin_user)
        assert send_res["sent_count"] == 1
        assert send_res["unsubscribed_excluded"] == 1

        rec_id = fake_recipients.docs[0]["id"]
        await camp_mod.track_open(rec_id)
        await camp_mod.track_click(rec_id, url="https://app.leamss.com")

        detail = await camp_mod.get_campaign(cid, current_user=admin_user)
        assert detail["opened_count"] == 1
        assert detail["clicked_count"] == 1

        dup = await camp_mod.duplicate_campaign(cid, request=req, current_user=admin_user)
        assert dup["id"] != cid

        del_res = await camp_mod.delete_campaign(dup["id"], request=req, current_user=admin_user)
        assert del_res["message"] == "Campaign deleted"

        audit_res = await camp_mod.list_audit_logs(
            action=None, actor_email=None, q=None, limit=200, current_user=admin_user
        )
        actions = [l["action"] for l in audit_res["logs"]]
        assert "sender_profile.created" in actions
        assert "campaign.created" in actions
        assert "campaign.sent" in actions
        assert "campaign.duplicated" in actions
        assert "campaign.deleted" in actions
        assert audit_res["by_actor"][0]["emails_dispatched"] == 1

        stats = await camp_mod.campaign_stats(current_user=admin_user)
        assert stats["total_campaigns"] == 1
        assert stats["sent_campaigns"] == 1
        assert stats["open_rate"] == 100.0


@pytest.mark.asyncio
async def test_crm_and_navratri_segregation():
    fake_unsubs = _FakeCollection()
    fake_users = _FakeCollection([
        {"id": "u1", "email": "client@example.com", "name": "Client One", "role": "client", "status": "active"},
    ])
    fake_leads = _FakeCollection([
        {
            "id": "l1", "email": "paid_res@example.com", "name": "Paid Res",
            "payment_status": "paid", "resume_url": "https://cdn.example.com/cv.pdf",
            "status": "qualified", "source": "navratri", "country": "Australia",
            "is_navratri": True,
        },
        {
            "id": "l2", "email": "paid_nores@example.com", "name": "Paid NoRes",
            "payment_status": "paid", "resume_url": "",
            "status": "contacted", "source": "whatsapp", "country": "Canada",
            "tags": ["Navratri Offer 2026"],
        },
        {
            "id": "l3", "email": "unpaid@example.com", "name": "Unpaid",
            "payment_status": "unpaid", "status": "new", "source": "website", "country": "Australia",
            "category": "Business Investor",
        },
    ])
    fake_pas = _FakeCollection([
        {"id": "pa1", "client_email": "pa_paid@example.com", "client_name": "PA Paid", "fee_payment_status": "paid", "country": "Australia"},
        {"id": "pa2", "client_email": "pa_unpaid@example.com", "client_name": "PA Unpaid", "fee_payment_status": "unpaid", "country": "Canada"},
    ])
    fake_cases = _FakeCollection([
        {"id": "c1", "client_email": "case_act@example.com", "client_name": "Case Active", "status": "active", "country": "Australia"},
    ])

    admin_user = {"id": "admin-1", "email": "admin@leamss.com", "name": "Rohit", "role": "admin"}

    with (
        patch.object(camp_mod, "email_unsubscribes_col", fake_unsubs),
        patch.object(camp_mod, "users_col", fake_users),
        patch.object(camp_mod, "leads_col", fake_leads),
        patch.object(camp_mod, "pre_assessments_col", fake_pas),
        patch.object(camp_mod, "cases_col", fake_cases),
    ):
        segs = await camp_mod.get_audience_segments(current_user=admin_user)
        assert segs["leads"] == 3
        assert segs["navratri"]["all"] == 2
        assert segs["navratri"]["paid_resume_received"] == 1
        assert segs["navratri"]["paid_resume_pending"] == 1
        assert segs["navratri"]["unpaid"] == 0
        assert segs["pre_assessments"] == 2
        assert segs["cases"] == 1

        au_leads = await camp_mod.preview_audience(
            target_audience="leads",
            target_roles=None,
            lead_status=None,
            source="website",
            category=None,
            country="AU",
            navratri_status=None,
            pa_stage=None,
            case_status=None,
            current_user=admin_user,
        )
        assert au_leads["count"] == 1

        pa_paid = await camp_mod.preview_audience(
            target_audience="pre_assessments",
            target_roles=None,
            lead_status=None,
            source=None,
            category=None,
            country=None,
            navratri_status=None,
            pa_stage="paid",
            case_status=None,
            current_user=admin_user,
        )
        assert pa_paid["count"] == 1
        assert pa_paid["sample"][0]["email"] == "pa_paid@example.com"
        assert "lead_categories" in segs
        assert "PR" in segs["lead_categories"]
        assert "Business Investor" in segs["lead_categories"]
        assert any(c["key"] == "Business Investor" and c["count"] == 1 for c in segs["lead_category_list"])

        custom_cat = await camp_mod.preview_audience(
            target_audience="leads",
            target_roles=None,
            lead_status=None,
            source=None,
            category="Business Investor",
            country=None,
            navratri_status=None,
            pa_stage=None,
            case_status=None,
            current_user=admin_user,
        )
        assert custom_cat["count"] == 1
        assert custom_cat["sample"][0]["email"] == "unpaid@example.com"


@pytest.mark.asyncio
async def test_marketing_hierarchy_and_granular_email_permissions():
    from core.rbac.seed_data import ROLES, PERMISSIONS

    role_map = {r["key"]: r for r in ROLES}
    assert "marketing_head" in role_map
    assert "marketing_manager" in role_map
    assert "sr_marketing_executive" in role_map
    assert "marketing_executive" in role_map

    assert role_map["marketing_head"]["hierarchy_level"] > role_map["marketing_manager"]["hierarchy_level"]
    assert role_map["marketing_manager"]["hierarchy_level"] > role_map["sr_marketing_executive"]["hierarchy_level"]
    assert role_map["sr_marketing_executive"]["hierarchy_level"] > role_map["marketing_executive"]["hierarchy_level"]

    perm_codes = {p["key"] for p in PERMISSIONS}
    for code in (
        "email_campaign.sender.manage",
        "email_campaign.audit.view",
        "email_campaign.suppression.manage",
        "email_campaign.delete.any",
    ):
        assert code in perm_codes

    exec_perms = camp_mod._compute_email_permissions({
        "id": "u-exec", "role": "employee", "rbac_role": "marketing_executive",
        "permissions": role_map["marketing_executive"]["permissions"],
    })
    assert exec_perms["can_create"] is True
    assert exec_perms["can_view_all"] is False
    assert exec_perms["can_send"] is False
    assert exec_perms["can_manage_senders"] is False
    assert exec_perms["can_view_audit"] is False

    mgr_perms = camp_mod._compute_email_permissions({
        "id": "u-mgr", "role": "employee", "rbac_role": "marketing_manager",
        "permissions": role_map["marketing_manager"]["permissions"],
    })
    assert mgr_perms["can_view_all"] is True
    assert mgr_perms["can_send"] is True
    assert mgr_perms["can_view_audit"] is True
    assert mgr_perms["can_manage_senders"] is False
