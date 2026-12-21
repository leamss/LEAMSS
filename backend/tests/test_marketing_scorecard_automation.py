"""Unit tests for automated Marketing KPI & Day-Factor Scorecard calculation."""
from __future__ import annotations

import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import scorecard_templates as st_mod


class _Cursor:
    def __init__(self, docs):
        self._docs = list(docs)

    async def to_list(self, limit):
        return [dict(d) for d in self._docs[:limit]]


class _FakeCol:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    def find(self, query=None, proj=None):
        return _Cursor(self.docs)

    async def find_one(self, query=None, proj=None, sort=None):
        return dict(self.docs[0]) if self.docs else None

    async def count_documents(self, query=None):
        q = query or {}
        if q.get("status") == "sent":
            return sum(
                1 for d in self.docs
                if d.get("status") == "sent" and (not q.get("created_by") or d.get("created_by") == q["created_by"])
            )
        return sum(
            1 for d in self.docs
            if (d.get("published") or d.get("status") == "published")
            and (not q.get("created_by") or d.get("created_by") == q["created_by"])
        )


@pytest.mark.asyncio
async def test_marketing_scorecard_live_automation_and_day_factor():
    fake_db = {
        "leads": _FakeCol([
            {"status": "qualified", "source": "website", "is_paid": True},
            {"status": "converted", "source": "seo", "payment_status": "paid"},
            {"status": "new", "source": "google_ads", "payment_status": "unpaid"},
        ]),
        "pre_assessments": _FakeCol([
            {"fee_payment_status": "paid", "amount_received": 51000.0, "lead_source": "website"},
        ]),
        "cases": _FakeCol([
            {"amount_received": 149000.0, "lead_source": "seo"},
        ]),
        "company_expenses": _FakeCol([
            {"department": "marketing", "amount": 15000.0},
        ]),
        "content_drafts": _FakeCol([
            {"status": "published", "published": True, "created_by": "yash-1"},
        ]),
        "campaigns": _FakeCol([
            {"status": "sent", "created_by": "yash-1"},
        ]),
        "tickets": _FakeCol([
            {"sla_breached": False, "reopened": False},
            {"sla_breached": True, "reopened": False},
        ]),
        "peer_ratings": _FakeCol([
            {"rating": 4.5},
        ]),
    }

    with (
        patch("core.database.db", fake_db),
        patch.object(st_mod, "scorecard_overrides_col", _FakeCol()),
        patch.object(st_mod, "growth_pool_policy_col", _FakeCol()),
    ):
        sc = await st_mod.resolve_employee_scorecard(
            user_id="mkt-1",
            user={"id": "mkt-1", "department": "marketing", "rbac_role": "marketing_head", "hierarchy_level": 4},
            bounds={"label": "Q4 2026", "period_key": "2026-Q4"},
            day_factor_elapsed=0.80,
            punctuality_rate=95.0,
            late_penalties=1,
        )

    assert sc["department_key"] == "marketing"
    assert sc["is_department_head"] is True
    assert sc["day_factor_elapsed"] == 0.8
    assert sc["day_factor_adjusted_score"] == round(sc["total_score"] * 0.8, 1)

    kpi_map = {k["key"]: k for k in sc["role_kpis"]}
    assert kpi_map["sql_against_plan"]["actual"] == 2.0
    assert kpi_map["sql_against_plan"]["is_live_auto"] is True
    assert kpi_map["cost_per_paid_client"]["actual"] == 5000.0
    assert kpi_map["attributed_nrr"]["actual"] == 2.0
    assert kpi_map["organic_growth"]["actual"] == 4.0

    # Individual Marketing Executive (yash-1) only gets own leads/content/campaigns
    with (
        patch("core.database.db", fake_db),
        patch.object(st_mod, "scorecard_overrides_col", _FakeCol()),
        patch.object(st_mod, "growth_pool_policy_col", _FakeCol()),
    ):
        exec_sc = await st_mod.resolve_employee_scorecard(
            user_id="yash-1",
            user={"id": "yash-1", "email": "yash@leamss.com", "department": "marketing", "rbac_role": "marketing_executive", "hierarchy_level": 1},
            bounds={"label": "Q4 2026", "period_key": "2026-Q4"},
            day_factor_elapsed=1.0,
            punctuality_rate=100.0,
            late_penalties=0,
        )
    exec_kpis = {k["key"]: k for k in exec_sc["role_kpis"]}
    assert exec_kpis["sql_against_plan"]["actual"] == 0.0
    assert exec_kpis["organic_growth"]["actual"] == 2.0  # 1 own published content + 1 own sent campaign


@pytest.mark.asyncio
async def test_brand_new_joiner_starts_at_zero():
    empty_db = {
        "leads": _FakeCol(),
        "pre_assessments": _FakeCol(),
        "cases": _FakeCol(),
        "company_expenses": _FakeCol(),
        "content_drafts": _FakeCol(),
        "campaigns": _FakeCol(),
        "tickets": _FakeCol(),
        "peer_ratings": _FakeCol(),
    }
    with (
        patch("core.database.db", empty_db),
        patch.object(st_mod, "scorecard_overrides_col", _FakeCol()),
        patch.object(st_mod, "growth_pool_policy_col", _FakeCol()),
    ):
        sc = await st_mod.resolve_employee_scorecard(
            user_id="new-emp",
            user={"id": "new-emp", "department": "marketing", "rbac_role": "marketing_executive", "hierarchy_level": 1},
            bounds={"label": "Q4 2026", "period_key": "2026-Q4"},
            day_factor_elapsed=0.0,
            punctuality_rate=0.0,
            late_penalties=0,
        )
    assert sc["total_score"] == 0.0
    assert sc["role_kpis_points"] == 0.0
    assert sc["common_kpis_points"] == 0.0
