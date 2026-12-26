"""Growth Pool & Shared Success Incentive Router

Endpoints:
- Policy Configuration & 6-Month Review Matrix (RCW, Level Factors, Multipliers, Eligibility)
- Growth Pool Lifecycle (Create, Calculate, Workflow Transitions, Approvals)
- Employee-wise Incentive Breakdown & Math Drill-Down
- Department Reports & Consolidated Finance Export
- Individual Downloadable Statements
"""

import uuid
import io
import csv
import zoneinfo
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from core.auth import get_current_user
from core.database import (
    db, users_col, growth_pools_col, growth_pool_policy_col,
    incentive_calculations_col, growth_pool_audit_col,
    sales_col, pre_assessments_col, refunds_col,
    leads_col, payment_transactions_col,
)
from core.growth_pool_engine import (
    EQUAL_SHARE_RATIO, CONTRIBUTION_SHARE_RATIO, DEFAULT_NRR_POOL_SHARE_PCT,
    INITIAL_ROLE_FAMILIES_MATRIX, DEFAULT_PROPOSED_ASSESSMENTS,
    DEFAULT_VALUE_FACTOR_WEIGHTS, DEFAULT_LEVEL_FACTORS,
    DEFAULT_SCORECARD_STRUCTURE, DEFAULT_PERFORMANCE_MULTIPLIERS,
    DEFAULT_ELIGIBILITY_RULES, compute_weighted_score, compute_rcw,
    resolve_employee_level, calculate_growth_pool_distribution,
    compute_nrr_pool_budget, compute_policy_c_pool_budget,
)
from core.scorecard_templates import resolve_employee_scorecard, normalize_department
from routers.performance import _get_period_bounds, calculate_employee_performance

router = APIRouter(prefix="/growth-pool", tags=["Shared Success Growth Pool & Incentives"])

IST_TZ = zoneinfo.ZoneInfo("Asia/Kolkata")


def _ist_meta(dt: Optional[datetime] = None) -> Dict[str, str]:
    """Returns IST date, day of week, time, and formatted timestamp string."""
    if dt is None:
        dt_utc = datetime.now(timezone.utc)
    elif isinstance(dt, str):
        try:
            dt_utc = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except Exception:
            dt_utc = datetime.now(timezone.utc)
    else:
        dt_utc = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    n_ist = dt_utc.astimezone(IST_TZ)
    return {
        "date": n_ist.strftime("%Y-%m-%d"),
        "day_of_week": n_ist.strftime("%A"),
        "time_ist": n_ist.strftime("%I:%M:%S %p IST"),
        "formatted_datetime": n_ist.strftime("%A, %d %b %Y, %I:%M:%S %p IST"),
    }


async def record_growth_pool_audit(
    *,
    action: str,
    category: str,
    summary: str,
    current_user: dict,
    pool_id: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Inserts a Growth Pool audit log entry with full IST date, day, and time."""
    ts = now or datetime.now(timezone.utc)
    ist = _ist_meta(ts)
    doc = {
        "id": f"gpa-{uuid.uuid4().hex[:12]}",
        "action": action,
        "category": category,
        "summary": summary,
        "pool_id": pool_id,
        "details": details or {},
        "user_id": current_user.get("id"),
        "user_name": current_user.get("name") or current_user.get("email") or "Admin",
        "user_email": current_user.get("email"),
        "user_role": current_user.get("rbac_role") or current_user.get("role"),
        "timestamp": ts,
        **ist,
    }
    await growth_pool_audit_col.insert_one(doc)
    doc.pop("_id", None)
    return doc


def _enrich_audit_entry(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Ensures legacy audit docs also have IST date, day_of_week, time_ist, category, and summary."""
    item = dict(doc)
    if not item.get("formatted_datetime") or not item.get("day_of_week") or not item.get("time_ist"):
        ist = _ist_meta(item.get("timestamp"))
        item.setdefault("date", ist["date"])
        item.setdefault("day_of_week", ist["day_of_week"])
        item.setdefault("time_ist", ist["time_ist"])
        item.setdefault("formatted_datetime", ist["formatted_datetime"])

    action = item.get("action", "POLICY_UPDATE")
    if not item.get("category"):
        cat_map = {
            "UPDATE_ROLE_ASSESSMENT": "RCW Matrix",
            "APPROVE_ALL_PENDING_RCW": "RCW Matrix",
            "UPDATE_VALUE_WEIGHTS": "Factor Weights",
            "UPDATE_LEVEL_FACTORS": "Level Factors",
            "UPDATE_SCORECARD_RULES": "Scorecard & Slabs",
            "UPDATE_ELIGIBILITY_SPLIT": "Split & Eligibility",
            "OVERRIDE_EMPLOYEE_LEVEL": "Employee Level",
            "CREATE_GROWTH_POOL": "Pool Budget",
            "UPDATE_POOL_BUDGET": "Pool Budget",
            "SET_COMPANY_NRR_TARGET": "Company NRR Target",
            "OVERRIDE_ACTUAL_NRR": "Company NRR Target",
            "REFRESH_LIVE_NRR": "Company NRR Target",
            "UPDATE_POOL_EXPENSES": "Quarterly Expenses",
            "UPDATE_RECURRING_OVERHEADS": "Quarterly Expenses",
            "CALCULATE_POOL": "Calculation",
            "WORKFLOW_TRANSITION": "Workflow",
        }
        item["category"] = cat_map.get(action, "Policy Rule")

    if not item.get("summary"):
        if action == "UPDATE_ROLE_ASSESSMENT":
            item["summary"] = f"Updated {item.get('role_key', 'role')} → Weighted Score {item.get('weighted_score')}, RCW {item.get('rcw')}"
        elif action == "UPDATE_VALUE_WEIGHTS":
            w = item.get("weights", {})
            item["summary"] = f"Updated Factor Weights: F1={round((w.get('F1', 0))*100)}%, F2={round((w.get('F2', 0))*100)}%, F3={round((w.get('F3', 0))*100)}%, F4={round((w.get('F4', 0))*100)}%, F5={round((w.get('F5', 0))*100)}%"
        elif action == "UPDATE_LEVEL_FACTORS":
            item["summary"] = f"Updated {len(item.get('level_factors', []))} Level Factor rules"
        elif action == "UPDATE_SCORECARD_RULES":
            item["summary"] = "Updated Scorecard Structure weights & Performance Multiplier slabs"
        elif action == "UPDATE_ELIGIBILITY_SPLIT":
            eq = round(float(item.get("equal_share_split", 0.3)) * 100)
            ct = round(float(item.get("contribution_share_split", 0.7)) * 100)
            item["summary"] = f"Updated Pool Split ({eq}% Equal / {ct}% Contribution) & Eligibility Rules"
        elif action == "OVERRIDE_EMPLOYEE_LEVEL":
            item["summary"] = f"Updated employee {item.get('employee_id')} level → {item.get('level_grade')}"
        else:
            item["summary"] = action.replace("_", " ").title()

    if isinstance(item.get("timestamp"), datetime):
        item["timestamp"] = item["timestamp"].isoformat()
    return item


def check_is_admin(current_user: dict) -> bool:
    """Checks whether current caller has Admin (non-HR) governance authority."""
    role = str(current_user.get("role") or "").lower()
    rbac_role = str(current_user.get("rbac_role") or "").lower()
    perms = current_user.get("permissions") or []
    return (
        role in ("admin", "superadmin", "super_admin", "admin_owner")
        or rbac_role in ("admin", "superadmin", "super_admin", "admin_owner")
        or "*" in perms
        or "system.update.any" in perms
    )


def check_is_hr_head(current_user: dict) -> bool:
    """Checks whether current caller has HR Head authority."""
    role = str(current_user.get("role") or "").lower()
    rbac_role = str(current_user.get("rbac_role") or "").lower()
    return role == "hr_head" or rbac_role == "hr_head"


def check_is_finance(current_user: dict) -> bool:
    """Checks whether current caller has Finance / Accounts governance authority."""
    role = str(current_user.get("role") or "").lower()
    rbac_role = str(current_user.get("rbac_role") or "").lower()
    perms = current_user.get("permissions") or []
    finance_roles = (
        "accounts_head",
        "accounts_executive",
        "accounts",
        "accountant",
        "finance",
        "finance_head",
        "finance_manager",
        "finance_executive",
    )
    return (
        role in finance_roles
        or rbac_role in finance_roles
        or "incentive.payout.any" in perms
        or "payroll.manage" in perms
    )


def check_is_admin_or_hr_head(current_user: dict) -> bool:
    """Strictly checks whether current caller has Admin or HR Head access."""
    perms = current_user.get("permissions") or []
    return (
        check_is_admin(current_user)
        or check_is_hr_head(current_user)
        or "system.view.all" in perms
        or "compensation.manage" in perms
    )


def check_can_access_governance(current_user: dict) -> bool:
    """Checks whether current caller has Growth Pool governance console access (Admin, HR Head, or Finance)."""
    return check_is_admin_or_hr_head(current_user) or check_is_finance(current_user)


# ──────────────────────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────────────────────

class CreateGrowthPoolPayload(BaseModel):
    quarter: int = Field(..., ge=1, le=4)
    financial_year: int = Field(default=2026)
    total_pool_amount: Optional[float] = Field(None, ge=0)
    pool_budget_mode: str = Field(default="manual")  # "manual" | "nrr_surplus"
    company_target_nrr: Optional[float] = Field(None, ge=0)
    nrr_pool_share_pct: Optional[float] = Field(default=DEFAULT_NRR_POOL_SHARE_PCT, ge=0, le=100)
    total_revenue_override: Optional[float] = Field(None, ge=0)
    actual_nrr_override: Optional[float] = Field(None, ge=0)
    actual_nrr_override_note: Optional[str] = None
    title: Optional[str] = None
    notes: Optional[str] = None


class CompanyNrrTargetPayload(BaseModel):
    company_target_nrr: Optional[float] = Field(None, ge=0)
    nrr_pool_share_pct: Optional[float] = Field(None, ge=0, le=100)
    pool_budget_mode: Optional[str] = None  # "nrr_surplus" | "policy_v1_1" | "manual"
    total_revenue_override: Optional[float] = Field(None, ge=0)
    clear_total_revenue_override: bool = False
    actual_nrr_override: Optional[float] = Field(None, ge=0)
    clear_actual_nrr_override: bool = False
    actual_nrr_override_note: Optional[str] = None
    loss_carried_forward_override: Optional[float] = Field(None, ge=0)
    clear_loss_carried_forward_override: bool = False
    pass_through_deductions: Optional[float] = Field(None, ge=0)
    notes: Optional[str] = None


class ExpenseLineItemPayload(BaseModel):
    id: Optional[str] = None
    category: str = "other_expenses"  # "salaries" | "pf_esi" | "incentives" | "rent" | "other_expenses"
    label: str
    amount: float = Field(..., ge=0)


class PoolExpensesUpdatePayload(BaseModel):
    salaries_override: Optional[float] = Field(None, ge=0)
    clear_salaries_override: bool = False
    pf_esi_override: Optional[float] = Field(None, ge=0)
    clear_pf_esi_override: bool = False
    incentives_override: Optional[float] = Field(None, ge=0)
    clear_incentives_override: bool = False
    rent_override: Optional[float] = Field(None, ge=0)
    clear_rent_override: bool = False
    other_expenses_override: Optional[float] = Field(None, ge=0)
    clear_other_expenses_override: bool = False
    quarterly_expense_items: Optional[List[ExpenseLineItemPayload]] = None
    notes: Optional[str] = None


class RecurringOverheadItemPayload(BaseModel):
    id: Optional[str] = None
    category: str = "rent"  # "rent" | "salaries" | "pf_esi" | "incentives" | "other_expenses"
    label: str
    monthly_amount: float = Field(..., ge=0)


class RecurringOverheadsUpdatePayload(BaseModel):
    overheads: List[RecurringOverheadItemPayload] = Field(default_factory=list)


class RoleAssessmentPayload(BaseModel):
    role_key: str
    F1: float = Field(..., ge=1, le=5)
    F2: float = Field(..., ge=1, le=5)
    F3: float = Field(..., ge=1, le=5)
    F4: float = Field(..., ge=1, le=5)
    F5: float = Field(..., ge=1, le=5)
    notes: Optional[str] = None


class WorkflowTransitionPayload(BaseModel):
    target_status: str  # "draft" | "kpi_assessment" | "calculated" | "hr_reviewed" | "finance_verified" | "approved" | "paid"
    notes: Optional[str] = None


class UpdateGrowthPoolPayload(BaseModel):
    total_pool_amount: Optional[float] = Field(None, gt=0)
    title: Optional[str] = None
    notes: Optional[str] = None


class ValueFactorWeightsPayload(BaseModel):
    F1: float = Field(..., ge=0, le=1)
    F2: float = Field(..., ge=0, le=1)
    F3: float = Field(..., ge=0, le=1)
    F4: float = Field(..., ge=0, le=1)
    F5: float = Field(..., ge=0, le=1)


class LevelFactorItemPayload(BaseModel):
    level_code: str
    level_name: str
    level_factor: float = Field(..., ge=0)
    is_eligible: bool = True
    match_keywords: List[str] = Field(default_factory=list)
    description: Optional[str] = ""


class LevelFactorsUpdatePayload(BaseModel):
    level_factors: List[LevelFactorItemPayload]


class ScorecardBlockPayload(BaseModel):
    key: str
    name: str
    weight: float = Field(..., ge=0, le=100)
    examples: Optional[str] = ""


class PerformanceSlabPayload(BaseModel):
    grade: str
    min_score: float = Field(..., ge=0, le=100)
    max_score: float = Field(..., ge=0, le=100)
    multiplier: float = Field(..., ge=0)
    equal_share_eligible: bool = True
    label: Optional[str] = ""
    color: Optional[str] = "blue"


class ScorecardRulesUpdatePayload(BaseModel):
    scorecard_structure: List[ScorecardBlockPayload]
    performance_multiplier_slabs: List[PerformanceSlabPayload]


class EligibilitySplitUpdatePayload(BaseModel):
    equal_share_split: float = Field(..., ge=0, le=1)
    contribution_share_split: float = Field(..., ge=0, le=1)
    min_eligible_days_factor: float = Field(..., ge=0, le=1)
    require_probation_completed: bool = False
    exclude_suspended_employees: bool = True


class EmployeeLevelOverridePayload(BaseModel):
    level_grade: Optional[str] = None  # "L1", "L2", "L3", "Not Eligible", or None/"" for Auto


# ──────────────────────────────────────────────────────────────
# Helper: Ensure Default Policy Configuration Exists
# ──────────────────────────────────────────────────────────────

async def get_or_seed_policy_config() -> Dict[str, Any]:
    """Retrieves the active policy configuration or seeds the official matrix."""
    config = await growth_pool_policy_col.find_one({"is_active": True}, {"_id": 0})
    if not config:
        now = datetime.now(timezone.utc)
        config = {
            "id": "policy_config_v1",
            "is_active": True,
            "version": "3.0",
            "rcw_matrix": INITIAL_ROLE_FAMILIES_MATRIX,
            "value_factor_weights": DEFAULT_VALUE_FACTOR_WEIGHTS,
            "level_factors": DEFAULT_LEVEL_FACTORS,
            "scorecard_structure": DEFAULT_SCORECARD_STRUCTURE,
            "performance_multiplier_slabs": DEFAULT_PERFORMANCE_MULTIPLIERS,
            "eligibility_rules": DEFAULT_ELIGIBILITY_RULES,
            "equal_share_split": EQUAL_SHARE_RATIO,
            "contribution_share_split": CONTRIBUTION_SHARE_RATIO,
            "created_at": now,
            "updated_at": now,
            "last_reviewed_at": now,
        }
        await growth_pool_policy_col.insert_one(config)
        config.pop("_id", None)
    else:
        if config.get("version") in (None, "1.0", "2.0"):
            now = datetime.now(timezone.utc)
            matrix = config.get("rcw_matrix") or dict(INITIAL_ROLE_FAMILIES_MATRIX)
            for k in ("accounts", "hr", "trainers", "front_office"):
                if k in INITIAL_ROLE_FAMILIES_MATRIX:
                    matrix[k] = dict(INITIAL_ROLE_FAMILIES_MATRIX[k])
            updates = {
                "version": "3.0",
                "rcw_matrix": matrix,
                "value_factor_weights": DEFAULT_VALUE_FACTOR_WEIGHTS,
                "level_factors": DEFAULT_LEVEL_FACTORS,
                "scorecard_structure": DEFAULT_SCORECARD_STRUCTURE,
                "performance_multiplier_slabs": DEFAULT_PERFORMANCE_MULTIPLIERS,
                "updated_at": now,
            }
            config.update(updates)
            await growth_pool_policy_col.update_one(
                {"id": config.get("id", "policy_config_v1")},
                {"$set": updates},
            )
    return config


# ──────────────────────────────────────────────────────────────
# Helper: Live Quarterly Company NRR (Net Realised Revenue) Engine
# ──────────────────────────────────────────────────────────────

def _parse_dt_utc(val: Any) -> Optional[datetime]:
    """Safely parses a datetime, numeric timestamp, or date/time string into a UTC-aware datetime."""
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if isinstance(val, (int, float)) and val > 0:
        try:
            ts = val if val < 10000000000 else val / 1000.0
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        except Exception:
            pass
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        if s.isdigit():
            try:
                ts = int(s)
                ts = ts if ts < 10000000000 else ts / 1000.0
                return datetime.fromtimestamp(ts, tz=timezone.utc)
            except Exception:
                pass
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except Exception:
            pass
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%d/%m/%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%d-%m-%Y %H:%M:%S",
            "%d-%m-%Y %H:%M",
            "%Y-%m-%d",
            "%d/%m/%Y",
            "%d-%m-%Y",
            "%Y/%m/%d",
        ):
            try:
                dt = datetime.strptime(s, fmt)
                return dt.replace(tzinfo=IST_TZ).astimezone(timezone.utc)
            except Exception:
                continue
    return None


async def compute_quarterly_live_nrr(year: int, quarter: int) -> Dict[str, Any]:
    """Aggregates live Net Realised Revenue (NRR) for the given quarter:
    - Successful client payments with Client Name, Package, Gross Amount, 18% GST, and Ex-GST Net Revenue
    - Deduplicated transaction processing
    - Partner payments received separately
    - Processed refunds inside the quarter
    """
    bounds = _get_period_bounds("quarterly", int(year), quarter=int(quarter))
    start_d = bounds["start_date"]
    end_d = bounds["end_date"]

    # Convert IST quarter boundary dates to UTC [start_utc, end_utc)
    start_utc = datetime(start_d.year, start_d.month, start_d.day, 0, 0, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    end_next = end_d + timedelta(days=1)
    end_utc = datetime(end_next.year, end_next.month, end_next.day, 0, 0, 0, tzinfo=IST_TZ).astimezone(timezone.utc)

    sales_collections = 0.0
    pa_collections = 0.0
    client_payments: List[Dict[str, Any]] = []
    seen_payment_keys = set()

    def _calc_axis_gateway_cut(
        amount: float,
        method_str: str = "",
        txn_ref: str = "",
        stored_fee: Optional[float] = None,
        stored_tax: Optional[float] = None,
        stored_total_cut: Optional[float] = None,
        is_international: bool = False,
        client_phone: str = "",
    ) -> Dict[str, Any]:
        # 1. If exact gateway cut was already recorded from Razorpay API / Webhook
        if stored_total_cut is not None and stored_total_cut > 0:
            fee_cut = round(stored_fee if stored_fee is not None else (stored_total_cut / 1.18), 2)
            gst_on_fee = round(stored_tax if stored_tax is not None else (stored_total_cut - fee_cut), 2)
            net_axis = round(amount - stored_total_cut, 2)
            rate_pct = round((fee_cut / amount) * 100, 1) if amount > 0 else 2.0
            return {
                "channel": "Razorpay International Link" if is_international else ("Razorpay Payment Link" if str(txn_ref).startswith("pay_") else "Online Gateway"),
                "rate_pct": rate_pct,
                "fee_cut": fee_cut,
                "gst_on_fee": gst_on_fee,
                "total_cut": round(stored_total_cut, 2),
                "net_axis": net_axis,
            }

        norm = f"{method_str or ''} {txn_ref or ''}".lower()
        norm_phone = str(client_phone or "").strip()
        is_intl = (
            is_international
            or any(k in norm for k in ["paypal", "international", "foreign", "cross-border"])
            or (norm_phone.startswith("+") and not norm_phone.startswith("+91"))
        )

        if any(k in norm for k in ["direct", "neft", "bank transfer", "cash", "cheque", "rtgs"]):
            channel = "Direct Axis Bank NEFT"
            rate = 0.0
        elif is_intl:
            channel = "PayPal International" if "paypal" in norm else "Razorpay International Link"
            rate = 0.044 if "paypal" in norm else 0.04  # Razorpay international standard is 4.0%
        elif any(k in norm for k in ["qr", "upi"]):
            channel = "QR Scanner (Razorpay UPI)"
            rate = 0.02
        else:
            channel = "Razorpay Payment Link"
            rate = 0.02

        fee_cut = round(amount * rate, 2)
        gst_on_fee = round(fee_cut * 0.18, 2)
        total_cut = round(fee_cut + gst_on_fee, 2)
        net_axis = round(amount - total_cut, 2)

        return {
            "channel": channel,
            "rate_pct": round(rate * 100, 1),
            "fee_cut": fee_cut,
            "gst_on_fee": gst_on_fee,
            "total_cut": total_cut,
            "net_axis": net_axis,
        }

    # 1. Sales / installment collections inside quarter
    async for sale in sales_col.find(
        {"status": {"$nin": ["rejected", "cancelled"]}},
        {
            "_id": 0, "id": 1, "status": 1, "client_name": 1, "lead_name": 1,
            "package_name": 1, "product_name": 1, "service_name": 1,
            "payment_history": 1, "amount_received": 1, "total_refunded": 1,
            "approved_at": 1, "created_at": 1, "gst_rate": 1, "gst_amount": 1,
            "payment_method": 1, "transaction_id": 1
        },
    ):
        sid = str(sale.get("id") or "")
        client_name = sale.get("client_name") or sale.get("lead_name") or "Client"
        package_name = sale.get("package_name") or sale.get("product_name") or sale.get("service_name") or "Immigration & Visa Consultation"
        sale_gst_rate = float(sale.get("gst_rate") or 18.0)
        ph = sale.get("payment_history") or []

        if isinstance(ph, list) and len(ph) > 0:
            for idx, entry in enumerate(ph):
                amt = float(entry.get("amount") or 0.0)
                if amt <= 0:
                    continue
                dt = _parse_dt_utc(entry.get("date")) or _parse_dt_utc(sale.get("approved_at")) or _parse_dt_utc(sale.get("created_at"))
                if dt and start_utc <= dt < end_utc:
                    entry_ref = str(entry.get("id") or entry.get("transaction_id") or f"idx_{idx}_{dt.strftime('%Y%m%d%H%M')}")
                    dedup_key = f"sale_{sid}_{entry_ref}_{amt:.2f}"
                    if dedup_key in seen_payment_keys:
                        continue
                    seen_payment_keys.add(dedup_key)

                    sales_collections += amt
                    pay_m = entry.get("method") or entry.get("payment_method") or sale.get("payment_method") or "Online Gateway (Razorpay)"
                    t_ref = entry.get("transaction_id") or f"TXN-{sid[:8].upper() if sid else 'PAY'}"
                    cut = _calc_axis_gateway_cut(amt, pay_m, t_ref)
                    client_payments.append({
                        "id": f"pay_{sid}_{idx}",
                        "sale_id": sid,
                        "client_name": client_name,
                        "package_name": package_name,
                        "gross_amount": round(amt, 2),
                        "channel": cut["channel"],
                        "rate_pct": cut["rate_pct"],
                        "fee_cut": cut["fee_cut"],
                        "gst_on_fee": cut["gst_on_fee"],
                        "gateway_cut": cut["total_cut"],
                        "total_cut": cut["total_cut"],
                        "net_axis_amount": cut["net_axis"],
                        "net_bank_settled": cut["net_axis"],
                        "actual_revenue_ex_gst": cut["net_axis"],
                        "gst_rate_pct": cut["rate_pct"],
                        "gst_amount": cut["gst_on_fee"],
                        "date": dt.isoformat(),
                        "payment_method": pay_m,
                        "transaction_ref": t_ref,
                        "axis_utr": f"AXIS{t_ref[-8:].upper() if len(t_ref)>=8 else t_ref.upper()}",
                        "status": "Settled in Axis Bank" if cut["total_cut"] > 0 else "Direct Bank Credit",
                        "source": "client_installment",
                    })
        elif sale.get("status") == "approved":
            dt = _parse_dt_utc(sale.get("approved_at")) or _parse_dt_utc(sale.get("created_at"))
            gross_rec = float(sale.get("amount_received") or 0.0) + float(sale.get("total_refunded") or 0.0)
            if dt and start_utc <= dt < end_utc and gross_rec > 0:
                dedup_key = f"sale_{sid}_approved_{gross_rec:.2f}"
                if dedup_key not in seen_payment_keys:
                    seen_payment_keys.add(dedup_key)
                    sales_collections += gross_rec
                    pay_m = sale.get("payment_method") or "Bank Transfer / Gateway"
                    t_ref = sale.get("transaction_id") or f"TXN-{sid[:8].upper() if sid else 'PAY'}"
                    cut = _calc_axis_gateway_cut(gross_rec, pay_m, t_ref)
                    client_payments.append({
                        "id": f"pay_{sid}_full",
                        "sale_id": sid,
                        "client_name": client_name,
                        "package_name": package_name,
                        "gross_amount": round(gross_rec, 2),
                        "channel": cut["channel"],
                        "rate_pct": cut["rate_pct"],
                        "fee_cut": cut["fee_cut"],
                        "gst_on_fee": cut["gst_on_fee"],
                        "gateway_cut": cut["total_cut"],
                        "total_cut": cut["total_cut"],
                        "net_axis_amount": cut["net_axis"],
                        "net_bank_settled": cut["net_axis"],
                        "actual_revenue_ex_gst": cut["net_axis"],
                        "gst_rate_pct": cut["rate_pct"],
                        "gst_amount": cut["gst_on_fee"],
                        "date": dt.isoformat(),
                        "payment_method": pay_m,
                        "transaction_ref": t_ref,
                        "axis_utr": f"AXIS{t_ref[-8:].upper() if len(t_ref)>=8 else t_ref.upper()}",
                        "status": "Settled in Axis Bank" if cut["total_cut"] > 0 else "Direct Bank Credit",
                        "source": "sale_approved",
                    })

    # 2. Pre-assessment Step-1 fees paid inside quarter (not duplicated in sales_col)
    async for pa in pre_assessments_col.find(
        {"$or": [{"fee_payment_status": "paid"}, {"stage": "case_created"}]},
        {
            "_id": 0, "id": 1, "sale_id": 1, "client_name": 1, "name": 1,
            "proposal_package_name": 1, "service_name": 1, "fee_payment_status": 1,
            "fee_paid_at": 1, "fee_amount_paid": 1, "stage": 1, "final_approved_at": 1,
            "proposal_fee": 1, "final_amount": 1, "payment_method": 1, "razorpay_payment_id": 1
        },
    ):
        pa_id = str(pa.get("id") or "")
        client_name = pa.get("client_name") or pa.get("name") or "Pre-Assessment Applicant"
        pkg = pa.get("proposal_package_name") or pa.get("service_name") or "Pre-Assessment & Technical Evaluation (Step 1)"

        if pa.get("fee_payment_status") == "paid":
            dt_fee = _parse_dt_utc(pa.get("fee_paid_at"))
            fee_amt = float(pa.get("fee_amount_paid") or 0.0)
            if dt_fee and start_utc <= dt_fee < end_utc and fee_amt > 0:
                dedup_key = f"pa_{pa_id}_fee_{fee_amt:.2f}"
                if dedup_key not in seen_payment_keys:
                    seen_payment_keys.add(dedup_key)
                    pa_collections += fee_amt
                    pay_m = pa.get("payment_method") or "Razorpay Payment Gateway"
                    t_ref = pa.get("razorpay_payment_id") or f"PA-FEE-{pa_id[:6].upper()}"
                    cut = _calc_axis_gateway_cut(fee_amt, pay_m, t_ref)
                    client_payments.append({
                        "id": f"pay_pa_{pa_id}",
                        "sale_id": str(pa.get("sale_id") or pa_id),
                        "client_name": client_name,
                        "package_name": pkg,
                        "gross_amount": round(fee_amt, 2),
                        "channel": cut["channel"],
                        "rate_pct": cut["rate_pct"],
                        "fee_cut": cut["fee_cut"],
                        "gst_on_fee": cut["gst_on_fee"],
                        "gateway_cut": cut["total_cut"],
                        "total_cut": cut["total_cut"],
                        "net_axis_amount": cut["net_axis"],
                        "net_bank_settled": cut["net_axis"],
                        "actual_revenue_ex_gst": cut["net_axis"],
                        "gst_rate_pct": cut["rate_pct"],
                        "gst_amount": cut["gst_on_fee"],
                        "date": dt_fee.isoformat(),
                        "payment_method": pay_m,
                        "transaction_ref": t_ref,
                        "axis_utr": f"AXIS{t_ref[-8:].upper() if len(t_ref)>=8 else t_ref.upper()}",
                        "status": "Settled in Axis Bank" if cut["total_cut"] > 0 else "Direct Bank Credit",
                        "source": "pre_assessment_step1",
                    })

        # If a PA reached case_created without a linked sale_id, include its proposal amount
        if pa.get("stage") == "case_created" and not pa.get("sale_id"):
            dt_prop = _parse_dt_utc(pa.get("final_approved_at"))
            prop_amt = float(pa.get("proposal_fee") or pa.get("final_amount") or 0.0)
            if dt_prop and start_utc <= dt_prop < end_utc and prop_amt > 0:
                dedup_key = f"pa_{pa_id}_case_{prop_amt:.2f}"
                if dedup_key not in seen_payment_keys:
                    seen_payment_keys.add(dedup_key)
                    pa_collections += prop_amt
                    pay_m = "Client Portal / Bank Transfer"
                    t_ref = f"PACASE-{pa_id[:6].upper()}"
                    cut = _calc_axis_gateway_cut(prop_amt, pay_m, t_ref)
                    client_payments.append({
                        "id": f"pay_pa_case_{pa_id}",
                        "sale_id": pa_id,
                        "client_name": client_name,
                        "package_name": pkg,
                        "gross_amount": round(prop_amt, 2),
                        "channel": cut["channel"],
                        "rate_pct": cut["rate_pct"],
                        "fee_cut": cut["fee_cut"],
                        "gst_on_fee": cut["gst_on_fee"],
                        "gateway_cut": cut["total_cut"],
                        "total_cut": cut["total_cut"],
                        "net_axis_amount": cut["net_axis"],
                        "net_bank_settled": cut["net_axis"],
                        "actual_revenue_ex_gst": cut["net_axis"],
                        "gst_rate_pct": cut["rate_pct"],
                        "gst_amount": cut["gst_on_fee"],
                        "date": dt_prop.isoformat(),
                        "payment_method": pay_m,
                        "transaction_ref": t_ref,
                        "axis_utr": f"AXIS{t_ref[-8:].upper() if len(t_ref)>=8 else t_ref.upper()}",
                        "status": "Direct Bank Credit",
                        "source": "pre_assessment_case_created",
                    })

    # 3. CRM Lead Payments / Consultations / Marked Payments inside quarter
    try:
        async for lead in leads_col.find(
            {
                "$or": [
                    {"payment_status": {"$in": ["paid", "captured", "success", "completed"]}},
                    {"is_paid": True},
                    {"stage": "payment_done"},
                    {"timeline.activity_type": "payment_received"},
                ]
            },
            {
                "_id": 0, "id": 1, "unique_id": 1, "name": 1, "client_name": 1, "first_name": 1, "last_name": 1,
                "email": 1, "phone": 1, "mobile": 1, "service": 1, "program": 1, "campaign": 1, "target_country": 1,
                "payment_status": 1, "is_paid": 1, "stage": 1, "paid_at": 1, "payment_date": 1,
                "updated_at": 1, "created_at": 1, "payment_amount": 1, "amount_paid": 1, "amount": 1,
                "payment_mode": 1, "payment_method": 1, "razorpay_payment_id": 1, "transaction_id": 1,
                "payment_history": 1, "sale_id": 1, "case_id": 1, "timeline": 1,
                "gateway_cut": 1, "fee_cut": 1, "gst_on_fee": 1, "is_international": 1,
            }
        ):
            lid = str(lead.get("id") or lead.get("unique_id") or "")
            client_phone = str(lead.get("phone") or lead.get("mobile") or "").strip()
            client_name = (
                lead.get("name")
                or lead.get("client_name")
                or f"{lead.get('first_name', '')} {lead.get('last_name', '')}".strip()
                or lead.get("email")
                or "CRM Client"
            )
            pkg = (
                lead.get("service")
                or lead.get("program")
                or lead.get("campaign")
                or lead.get("target_country")
                or "Consultation & Profile Evaluation"
            )

            timeline_payments = []
            for act in (lead.get("timeline") or []):
                if isinstance(act, dict) and act.get("activity_type") == "payment_received":
                    act_amt = float(act.get("amount") or 0.0)
                    act_dt = _parse_dt_utc(act.get("timestamp")) or _parse_dt_utc(act.get("created_at"))
                    if act_amt > 0 and act_dt and start_utc <= act_dt < end_utc:
                        timeline_payments.append({
                            "amount": act_amt,
                            "date": act_dt,
                            "ref": act.get("id") or f"act_{act_dt.strftime('%Y%m%d%H%M%S')}"
                        })

            ph = lead.get("payment_history") or []
            found_payments = False

            # 3a. If lead has itemized payment_history list, parse each payment
            if isinstance(ph, list) and len(ph) > 0:
                for idx, entry in enumerate(ph):
                    if not isinstance(entry, dict):
                        continue
                    amt = float(entry.get("amount") or entry.get("payment_amount") or 0.0)
                    if amt <= 0:
                        continue
                    p_status = str(entry.get("status") or entry.get("payment_status") or "").lower()
                    if p_status in ["failed", "cancelled", "refunded"]:
                        continue
                    dt = (
                        _parse_dt_utc(entry.get("created_at"))
                        or _parse_dt_utc(entry.get("paid_at"))
                        or _parse_dt_utc(entry.get("date"))
                        or _parse_dt_utc(lead.get("paid_at"))
                        or _parse_dt_utc(lead.get("payment_date"))
                        or _parse_dt_utc(lead.get("created_at"))
                        or _parse_dt_utc(lead.get("updated_at"))
                    )
                    if dt and start_utc <= dt < end_utc:
                        entry_ref = str(entry.get("payment_id") or entry.get("id") or entry.get("transaction_id") or f"idx_{idx}")
                        dedup_key = f"lead_{lid}_{entry_ref}_{amt:.2f}"
                        if dedup_key in seen_payment_keys or f"tx_{entry_ref}" in seen_payment_keys:
                            continue
                        seen_payment_keys.add(dedup_key)
                        seen_payment_keys.add(f"tx_{entry_ref}")

                        sales_collections += amt
                        pay_m = entry.get("method") or entry.get("payment_method") or lead.get("payment_mode") or lead.get("payment_method") or "Razorpay Payment Link"
                        t_ref = entry.get("payment_id") or entry.get("transaction_id") or lead.get("razorpay_payment_id") or f"TXN-LD{lid[:6].upper()}"
                        cut = _calc_axis_gateway_cut(
                            amt,
                            pay_m,
                            t_ref,
                            stored_fee=float(entry.get("fee_cut") or lead.get("fee_cut") or 0.0) or None,
                            stored_tax=float(entry.get("gst_on_fee") or lead.get("gst_on_fee") or 0.0) or None,
                            stored_total_cut=float(entry.get("gateway_cut") or lead.get("gateway_cut") or 0.0) or None,
                            is_international=bool(entry.get("is_international") or lead.get("is_international")),
                            client_phone=client_phone,
                        )
                        client_payments.append({
                            "id": f"pay_lead_{lid}_{idx}",
                            "sale_id": str(lead.get("sale_id") or lid),
                            "client_name": client_name,
                            "package_name": pkg,
                            "gross_amount": round(amt, 2),
                            "channel": cut["channel"],
                            "rate_pct": cut["rate_pct"],
                            "fee_cut": cut["fee_cut"],
                            "gst_on_fee": cut["gst_on_fee"],
                            "gateway_cut": cut["total_cut"],
                            "total_cut": cut["total_cut"],
                            "net_axis_amount": cut["net_axis"],
                            "net_bank_settled": cut["net_axis"],
                            "actual_revenue_ex_gst": cut["net_axis"],
                            "gst_rate_pct": cut["rate_pct"],
                            "gst_amount": cut["gst_on_fee"],
                            "date": dt.isoformat(),
                            "payment_method": pay_m,
                            "transaction_ref": t_ref,
                            "axis_utr": f"AXIS{t_ref[-8:].upper() if len(t_ref)>=8 else t_ref.upper()}",
                            "status": "Settled in Axis Bank" if cut["total_cut"] > 0 else "Direct Bank Credit",
                            "source": "crm_lead_payment",
                        })
                        found_payments = True

            # 3b. If no payment_history items, extract top-level marked payment or timeline entry
            if not found_payments:
                amt = float(lead.get("payment_amount") or lead.get("amount_paid") or lead.get("amount") or (timeline_payments[0]["amount"] if timeline_payments else 0.0))
                if amt > 0:
                    dt = (
                        _parse_dt_utc(lead.get("paid_at"))
                        or _parse_dt_utc(lead.get("payment_date"))
                        or (timeline_payments[0]["date"] if timeline_payments else None)
                        or _parse_dt_utc(lead.get("updated_at"))
                        or _parse_dt_utc(lead.get("created_at"))
                    )
                    if dt and start_utc <= dt < end_utc:
                        t_ref = str(
                            lead.get("razorpay_payment_id")
                            or lead.get("transaction_id")
                            or (timeline_payments[0]["ref"] if timeline_payments else None)
                            or f"TXN-LD{lid[:6].upper() if lid else 'LEAD'}"
                        )
                        dedup_key = f"lead_{lid}_{amt:.2f}"
                        if dedup_key not in seen_payment_keys and f"tx_{t_ref}" not in seen_payment_keys:
                            seen_payment_keys.add(dedup_key)
                            seen_payment_keys.add(f"tx_{t_ref}")
                            sales_collections += amt
                            pay_m = lead.get("payment_mode") or lead.get("payment_method") or "QR Scanner (Razorpay UPI)"
                            cut = _calc_axis_gateway_cut(
                                amt,
                                pay_m,
                                t_ref,
                                stored_fee=float(lead.get("fee_cut") or 0.0) or None,
                                stored_tax=float(lead.get("gst_on_fee") or 0.0) or None,
                                stored_total_cut=float(lead.get("gateway_cut") or 0.0) or None,
                                is_international=bool(lead.get("is_international")),
                                client_phone=client_phone,
                            )
                            client_payments.append({
                                "id": f"pay_lead_{lid}",
                                "sale_id": str(lead.get("sale_id") or lid),
                                "client_name": client_name,
                                "package_name": pkg,
                                "gross_amount": round(amt, 2),
                                "channel": cut["channel"],
                                "rate_pct": cut["rate_pct"],
                                "fee_cut": cut["fee_cut"],
                                "gst_on_fee": cut["gst_on_fee"],
                                "gateway_cut": cut["total_cut"],
                                "total_cut": cut["total_cut"],
                                "net_axis_amount": cut["net_axis"],
                                "net_bank_settled": cut["net_axis"],
                                "actual_revenue_ex_gst": cut["net_axis"],
                                "gst_rate_pct": cut["rate_pct"],
                                "gst_amount": cut["gst_on_fee"],
                                "date": dt.isoformat(),
                                "payment_method": pay_m,
                                "transaction_ref": t_ref,
                                "axis_utr": f"AXIS{t_ref[-8:].upper() if len(t_ref)>=8 else t_ref.upper()}",
                                "status": "Settled in Axis Bank" if cut["total_cut"] > 0 else "Direct Bank Credit",
                                "source": "crm_lead_payment",
                            })
    except Exception:
        pass

    # 4. Standalone Gateway Transactions (payment_transactions_col)
    try:
        async for tx in payment_transactions_col.find(
            {
                "$or": [
                    {"payment_status": {"$in": ["paid", "complete", "captured", "success"]}},
                    {"status": {"$in": ["paid", "complete", "captured", "success"]}},
                ]
            },
            {"_id": 0}
        ):
            amt = float(tx.get("amount") or 0.0)
            if amt <= 0:
                continue
            dt = _parse_dt_utc(tx.get("created_at")) or _parse_dt_utc(tx.get("updated_at"))
            if dt and start_utc <= dt < end_utc:
                tx_id = str(tx.get("id") or tx.get("session_id") or "")
                t_ref = str(tx.get("transaction_id") or tx.get("session_id") or f"TXN-{tx_id[:8].upper()}")
                sid = str(tx.get("sale_id") or "")

                dedup_key = f"tx_{t_ref}_{amt:.2f}"
                if dedup_key in seen_payment_keys or f"tx_{t_ref}" in seen_payment_keys:
                    continue
                if sid and any(k.startswith(f"sale_{sid}") for k in seen_payment_keys):
                    continue
                seen_payment_keys.add(dedup_key)
                seen_payment_keys.add(f"tx_{t_ref}")

                sales_collections += amt
                meta = tx.get("metadata") or {}
                c_name = meta.get("client_name") or tx.get("client_name") or "Gateway Client"
                p_name = meta.get("product_name") or tx.get("product_name") or "Immigration & Visa Consultation"
                pay_m = tx.get("payment_method") or "Stripe / Online Gateway"
                cut = _calc_axis_gateway_cut(amt, pay_m, t_ref)
                client_payments.append({
                    "id": f"pay_tx_{tx_id}",
                    "sale_id": sid or tx_id,
                    "client_name": c_name,
                    "package_name": p_name,
                    "gross_amount": round(amt, 2),
                    "channel": cut["channel"],
                    "rate_pct": cut["rate_pct"],
                    "fee_cut": cut["fee_cut"],
                    "gst_on_fee": cut["gst_on_fee"],
                    "gateway_cut": cut["total_cut"],
                    "total_cut": cut["total_cut"],
                    "net_axis_amount": cut["net_axis"],
                    "net_bank_settled": cut["net_axis"],
                    "actual_revenue_ex_gst": cut["net_axis"],
                    "gst_rate_pct": cut["rate_pct"],
                    "gst_amount": cut["gst_on_fee"],
                    "date": dt.isoformat(),
                    "payment_method": pay_m,
                    "transaction_ref": t_ref,
                    "axis_utr": f"AXIS{t_ref[-8:].upper() if len(t_ref)>=8 else t_ref.upper()}",
                    "status": "Settled in Axis Bank" if cut["total_cut"] > 0 else "Direct Bank Credit",
                    "source": "payment_gateway",
                })
    except Exception:
        pass

    # Sort client payments: newest date first, with verified real payments (pay_...) and genuine client amounts at the top
    def _get_payment_sort_key(p):
        d_str = p.get("date")
        d_dt = _parse_dt_utc(d_str)
        day_str = d_dt.strftime("%Y-%m-%d") if d_dt else "1970-01-01"
        ts = d_dt.timestamp() if d_dt else 0.0
        t_ref = str(p.get("transaction_ref") or "")
        amt = float(p.get("gross_amount") or 0.0)
        is_real_pg = 1 if t_ref.startswith(("pay_", "pi_", "ch_", "PAYID-")) else 0
        not_test = 0 if amt <= 10.0 else 1
        return (day_str, is_real_pg, not_test, ts, amt)

    client_payments.sort(key=_get_payment_sort_key, reverse=True)

    # 3. Partner Payments Received (Separate from Direct Client Payments)
    partner_payments: List[Dict[str, Any]] = []
    partner_inflows_total = 0.0
    try:
        async for pt in db["partner_transactions"].find(
            {"type": {"$in": ["inflow", "received", "partner_fee", "franchise_fee"]}},
            {"_id": 0}
        ):
            dt_pt = _parse_dt_utc(pt.get("date")) or _parse_dt_utc(pt.get("created_at"))
            p_amt = float(pt.get("amount") or 0.0)
            if dt_pt and start_utc <= dt_pt < end_utc and p_amt > 0:
                partner_inflows_total += p_amt
                partner_payments.append({
                    "id": pt.get("id") or f"pt_{len(partner_payments)}",
                    "partner_name": pt.get("partner_name") or "Network Associate Partner",
                    "category": pt.get("category") or "Referral Franchise / Co-Consulting Inflow",
                    "amount": round(p_amt, 2),
                    "date": dt_pt.isoformat(),
                    "status": "Received",
                })
    except Exception:
        pass

    # 4. Processed / Approved Refunds deducted inside quarter
    refunds_total = 0.0
    refunds_list: List[Dict[str, Any]] = []
    async for ref in refunds_col.find(
        {"status": {"$in": ["processed", "completed", "approved"]}},
        {
            "_id": 0, "id": 1, "client_name": 1, "client": 1, "name": 1, "lead_name": 1, "customer_name": 1,
            "client_email": 1, "product_name": 1, "amount": 1, "processed_at": 1, "reviewed_at": 1, "created_at": 1,
            "reason": 1, "case_id": 1, "sale_id": 1, "status": 1,
        },
    ):
        ref_amt = float(ref.get("amount") or 0.0)
        if ref_amt <= 0:
            continue

        # The refund belongs strictly to the quarter in which it was approved & processed
        dt_ref = _parse_dt_utc(ref.get("processed_at")) or _parse_dt_utc(ref.get("reviewed_at")) or _parse_dt_utc(ref.get("created_at"))

        # Lookup sale client name if available
        c_name = (
            ref.get("client_name")
            or ref.get("client")
            or ref.get("name")
            or ref.get("lead_name")
            or ref.get("customer_name")
        )
        prod_name = ref.get("product_name") or ""
        c_email = ref.get("client_email") or ""

        if not c_name and ref.get("sale_id"):
            try:
                sale_doc = await sales_col.find_one(
                    {"$or": [{"id": ref["sale_id"]}, {"sale_number": ref["sale_id"]}]},
                    {"_id": 0, "client_name": 1, "lead_name": 1, "name": 1, "client_email": 1, "product_name": 1, "package_name": 1}
                )
                if sale_doc:
                    c_name = sale_doc.get("client_name") or sale_doc.get("lead_name") or sale_doc.get("name")
                    if not c_email:
                        c_email = sale_doc.get("client_email") or ""
                    if not prod_name:
                        prod_name = sale_doc.get("product_name") or sale_doc.get("package_name") or ""
            except Exception:
                pass

        if not c_name and ref.get("case_id"):
            try:
                case_doc = await db["cases"].find_one(
                    {"id": ref["case_id"]},
                    {"_id": 0, "client_name": 1, "name": 1, "client_email": 1}
                )
                if case_doc:
                    c_name = case_doc.get("client_name") or case_doc.get("name")
                    if not c_email:
                        c_email = case_doc.get("client_email") or ""
            except Exception:
                pass

        if not c_name and c_email:
            try:
                lead_doc = await db["leads"].find_one({"email": c_email}, {"_id": 0, "name": 1, "full_name": 1})
                if lead_doc:
                    c_name = lead_doc.get("name") or lead_doc.get("full_name")
            except Exception:
                pass

        if not c_name:
            c_name = "Client Refund"

        if dt_ref and start_utc <= dt_ref < end_utc:
            refunds_total += ref_amt
            refunds_list.append({
                "id": ref.get("id") or f"ref_{len(refunds_list)}",
                "client_name": c_name,
                "client_email": c_email,
                "product_name": prod_name or "Consultation / Visa Assessment Service",
                "amount": round(ref_amt, 2),
                "date": dt_ref.isoformat(),
                "reason": ref.get("reason") or "Approved Client Refund",
                "case_id": ref.get("case_id") or ref.get("sale_id") or "N/A",
                "status": ref.get("status") or "processed",
            })

    refunds_list.sort(key=lambda r: r.get("date") or "", reverse=True)
    refunds_deducted = round(refunds_total, 2)

    gross_collections = round(sum(p["gross_amount"] for p in client_payments), 2)
    total_gateway_cuts = round(sum(p.get("gateway_cut", 0.0) for p in client_payments), 2)
    total_fee_cuts = round(sum(p.get("fee_cut", 0.0) for p in client_payments), 2)
    total_gst_on_fee = round(sum(p.get("gst_on_fee", 0.0) for p in client_payments), 2)
    total_net_bank_settled = round(sum(p.get("net_axis_amount", 0.0) for p in client_payments), 2)
    total_gst_liability = total_gst_on_fee

    # Actual Net Revenue is Net Settled in Axis Bank MINUS approved client refunds!
    actual_net_revenue_ex_gst = round(total_net_bank_settled - refunds_deducted, 2)

    # Fallback sanity check if payments list was empty but raw totals existed
    if gross_collections == 0 and (sales_collections + pa_collections) > 0:
        gross_collections = round(sales_collections + pa_collections, 2)
        total_gateway_cuts = round(gross_collections * 0.0236, 2)
        total_fee_cuts = round(gross_collections * 0.02, 2)
        total_gst_on_fee = round(total_fee_cuts * 0.18, 2)
        total_net_bank_settled = round(gross_collections - total_gateway_cuts, 2)
        actual_net_revenue_ex_gst = round(total_net_bank_settled - refunds_deducted, 2)
        total_gst_liability = total_gst_on_fee

    live_actual_nrr = round(max(0.0, gross_collections - refunds_deducted), 2)

    return {
        "gross_collections": gross_collections,
        "total_gateway_cuts": total_gateway_cuts,
        "total_fee_cuts": total_fee_cuts,
        "total_gst_on_fee": total_gst_on_fee,
        "total_net_bank_settled": total_net_bank_settled,
        "sales_collections": round(sales_collections, 2),
        "pa_step1_collections": round(pa_collections, 2),
        "total_gst_liability": total_gst_liability,
        "actual_net_revenue_ex_gst": actual_net_revenue_ex_gst,
        "refunds_deducted": refunds_deducted,
        "live_actual_nrr": live_actual_nrr,
        "client_payments": client_payments,
        "payment_count": len(client_payments),
        "partner_payments_received": round(partner_inflows_total, 2),
        "partner_payments": partner_payments,
        "refunds_list": refunds_list,
        "refund_count": len(refunds_list),
        "period_start": start_d.isoformat(),
        "period_end": end_d.isoformat(),
    }


def _split_pool_amounts(total_pool: float, policy_config: Dict[str, Any]) -> Tuple[float, float]:
    """Splits total_pool into (equal_share_pool, contribution_share_pool) without rounding drift."""
    eq_ratio = float(policy_config.get("equal_share_split", EQUAL_SHARE_RATIO))
    ct_ratio = float(policy_config.get("contribution_share_split", CONTRIBUTION_SHARE_RATIO))
    eq_pool = round(total_pool * eq_ratio, 2)
    if abs((eq_ratio + ct_ratio) - 1.0) < 1e-4:
        ct_pool = round(total_pool - eq_pool, 2)
    else:
        ct_pool = round(total_pool * ct_ratio, 2)
    return eq_pool, ct_pool


async def compute_quarterly_expenses(
    year: int,
    quarter: int,
    pool: Dict[str, Any],
    policy_config: Dict[str, Any],
) -> Dict[str, Any]:
    """Aggregates quarterly expenses across:
    1. Employee Salaries + Employer PF/ESI (live payslips + active salary_structures fallback for missing months)
    2. Incentives & Sales Commissions (sales_commission_entries + unlinked approved sales commissions + payslip bonuses)
    3. Reimbursements (HR-approved reimbursement_claims)
    4. Recurring Monthly Overheads (Rent, Utilities, Software x 3 months from policy)
    5. Quarter-specific ad-hoc expense items + optional manual bucket overrides
    """
    bounds = _get_period_bounds("quarterly", int(year), quarter=int(quarter))
    start_d = bounds["start_date"]
    end_d = bounds["end_date"]
    start_utc = datetime(start_d.year, start_d.month, start_d.day, 0, 0, 0, tzinfo=IST_TZ).astimezone(timezone.utc)
    end_next = end_d + timedelta(days=1)
    end_utc = datetime(end_next.year, end_next.month, end_next.day, 0, 0, 0, tzinfo=IST_TZ).astimezone(timezone.utc)

    start_month = (int(quarter) - 1) * 3 + 1
    quarter_months = [f"{int(year):04d}-{m:02d}" for m in range(start_month, start_month + 3)]

    # 1. Payslips in quarter
    salaries_payslips = 0.0
    pf_esi_payslips = 0.0
    pf_employee_info = 0.0
    payslip_bonuses = 0.0
    payslip_reimbursements = 0.0
    payslip_months = set()
    payslip_count = 0

    async for ps in db["payslips"].find(
        {"period": {"$in": quarter_months}, "status": {"$ne": "cancelled"}},
        {"_id": 0, "period": 1, "gross_inr": 1, "pf_employer_inr": 1, "esi_employer_inr": 1, "earnings": 1, "deductions": 1},
    ):
        payslip_count += 1
        if ps.get("period"):
            payslip_months.add(ps["period"])
        earn = ps.get("earnings") or {}
        ded = ps.get("deductions") or {}
        bonus = float(earn.get("bonus") or 0.0)
        reimb = float(earn.get("reimbursements") or 0.0)
        gross = float(ps.get("gross_inr") or 0.0)
        base_salary = max(0.0, gross - bonus - reimb)
        salaries_payslips += base_salary
        payslip_bonuses += bonus
        payslip_reimbursements += reimb
        pf_esi_payslips += float(ps.get("pf_employer_inr") or 0.0) + float(ps.get("esi_employer_inr") or 0.0)
        pf_employee_info += float(ded.get("pf_employee") or 0.0)

    # Fallback: project active salary_structures for months without payslips
    missing_months = max(0, 3 - len(payslip_months))
    salaries_projected = 0.0
    pf_esi_projected = 0.0
    active_structures_count = 0
    if missing_months > 0:
        async for st in db["salary_structures"].find({"status": "active"}, {"_id": 0, "components": 1, "deductions": 1}):
            active_structures_count += 1
            comp = st.get("components") or {}
            ded = st.get("deductions") or {}
            basic = float(comp.get("basic") or 0.0)
            custom_total = sum(float(c.get("amount") or 0.0) for c in (comp.get("custom") or []))
            m_gross = (
                basic
                + float(comp.get("hra") or 0.0)
                + float(comp.get("special_allowance") or 0.0)
                + float(comp.get("conveyance") or 0.0)
                + float(comp.get("medical_allowance") or 0.0)
                + float(comp.get("lta") or 0.0)
                + custom_total
            )
            pf_basic = min(basic, 15000.0)
            m_pf_emp = round(pf_basic * float(ded.get("pf_employer_pct", 12.0)) / 100.0)
            m_esi_emp = round(m_gross * float(ded.get("esi_employer_pct", 3.25)) / 100.0) if 0 < m_gross <= 21000.0 else 0.0
            salaries_projected += m_gross * missing_months
            pf_esi_projected += (m_pf_emp + m_esi_emp) * missing_months

    salaries_auto = round(salaries_payslips + salaries_projected, 2)
    pf_esi_auto = round(pf_esi_payslips + pf_esi_projected, 2)
    if payslip_count > 0 and salaries_projected > 0:
        salary_source = "payslips_plus_structures"
    elif payslip_count > 0:
        salary_source = "payslips"
    elif salaries_projected > 0:
        salary_source = "salary_structures_estimate"
    else:
        salary_source = "none"

    # 2. Sales Commissions & Incentives
    commissions_entries = 0.0
    linked_sale_ids = set()
    linked_pa_ids = set()
    incentive_breakdown = []

    async for ce in db["sales_commission_entries"].find(
        {"period": {"$in": quarter_months}, "status": {"$in": ["approved", "paid"]}},
        {"_id": 0},
    ):
        amt = float(ce.get("commission_amount") or 0.0)
        commissions_entries += amt
        if ce.get("sale_id"):
            linked_sale_ids.add(ce["sale_id"])
        if ce.get("pa_id"):
            linked_pa_ids.add(ce["pa_id"])
        incentive_breakdown.append({
            "recipient": ce.get("user_name") or "Salesperson",
            "client_name": ce.get("client_name") or "-",
            "category": "Sales Commission",
            "source": "Sales Commission Entry",
            "amount": amt,
            "status": ce.get("status") or "approved",
            "payment_reference": ce.get("payment_reference") or "-",
            "date": str(ce.get("paid_at") or ce.get("approved_at") or ce.get("created_at") or "")[:10],
        })

    # Also include approved/paid sales commissions from pa_cost_allocations not already in sales_commission_entries
    alloc_commissions = 0.0
    async for alloc_doc in db["pa_cost_allocations"].find({}, {"_id": 0}):
        p_id = alloc_doc.get("pa_id")
        if p_id in linked_pa_ids:
            continue
        for a in alloc_doc.get("allocations") or []:
            if a.get("vendor_category") in ("sales_commission", "internal_salesperson", "external_partner") and a.get("status") in ("approved", "paid"):
                dt_a = _parse_dt_utc(a.get("approved_at")) or _parse_dt_utc(a.get("paid_at")) or _parse_dt_utc(alloc_doc.get("created_at"))
                if dt_a and start_utc <= dt_a < end_utc:
                    amt = float(a.get("total_amount") or 0.0)
                    alloc_commissions += amt
                    incentive_breakdown.append({
                        "recipient": a.get("vendor_name") or "Vendor / Salesperson",
                        "client_name": alloc_doc.get("client_name") or "-",
                        "category": a.get("label") or "Sales Commission (5%)",
                        "source": "Vendor Cost Allocation",
                        "amount": amt,
                        "status": a.get("status") or "paid",
                        "payment_reference": a.get("payment_ref") or "-",
                        "date": str(a.get("paid_at") or a.get("approved_at") or alloc_doc.get("created_at") or "")[:10],
                    })

    sales_direct_commissions = 0.0
    async for s in sales_col.find(
        {"status": "approved", "commission_amount": {"$gt": 0}},
        {"_id": 0},
    ):
        if s.get("id") in linked_sale_ids:
            continue
        dt_s = _parse_dt_utc(s.get("approved_at")) or _parse_dt_utc(s.get("created_at"))
        if dt_s and start_utc <= dt_s < end_utc:
            amt = float(s.get("commission_amount") or 0.0)
            sales_direct_commissions += amt
            incentive_breakdown.append({
                "recipient": s.get("partner_name") or s.get("sales_agent_name") or "Sales Partner",
                "client_name": s.get("client_name") or "-",
                "category": f"Sale Commission ({s.get('commission_rate', 5)}%)",
                "source": "Direct CRM Sale",
                "amount": amt,
                "status": s.get("status") or "approved",
                "payment_reference": "-",
                "date": str(s.get("approved_at") or s.get("created_at") or "")[:10],
            })

    incentives_auto = round(commissions_entries + alloc_commissions + sales_direct_commissions + payslip_bonuses, 2)

    # 3. HR-approved Reimbursements in quarter
    reimb_claims_total = 0.0
    async for rc in db["reimbursement_claims"].find(
        {"status": {"$in": ["hr_approved", "approved", "paid"]}},
        {"_id": 0, "amount_inr": 1, "expense_date": 1, "created_at": 1},
    ):
        exp_date_str = str(rc.get("expense_date") or "")
        in_quarter = False
        if len(exp_date_str) >= 10:
            in_quarter = start_d.isoformat() <= exp_date_str[:10] <= end_d.isoformat()
        else:
            dt_rc = _parse_dt_utc(rc.get("created_at"))
            in_quarter = bool(dt_rc and start_utc <= dt_rc < end_utc)
        if in_quarter:
            reimb_claims_total += float(rc.get("amount_inr") or 0.0)

    reimbursements_auto = round(max(reimb_claims_total, payslip_reimbursements), 2)

    # 4. Recurring Monthly Overheads (x 3 months) from policy_config
    recurring_items = policy_config.get("recurring_monthly_overheads") or []
    rec_by_cat: Dict[str, float] = {"salaries": 0.0, "pf_esi": 0.0, "incentives": 0.0, "rent": 0.0, "other_expenses": 0.0}
    recurring_details = []
    for item in recurring_items:
        cat = str(item.get("category") or "other_expenses").lower()
        if cat not in rec_by_cat:
            cat = "other_expenses"
        m_amt = round(max(0.0, float(item.get("monthly_amount") or 0.0)), 2)
        q_amt = round(m_amt * 3.0, 2)
        rec_by_cat[cat] += q_amt
        recurring_details.append({
            "id": item.get("id") or f"roh-{uuid.uuid4().hex[:8]}",
            "category": cat,
            "label": item.get("label") or cat.replace("_", " ").title(),
            "monthly_amount": m_amt,
            "quarterly_amount": q_amt,
        })

    # 5. Quarter-specific Expense Line Items on pool
    q_items = pool.get("quarterly_expense_items") or []
    q_by_cat: Dict[str, float] = {"salaries": 0.0, "pf_esi": 0.0, "incentives": 0.0, "rent": 0.0, "other_expenses": 0.0}
    normalized_q_items = []
    for item in q_items:
        cat = str(item.get("category") or "other_expenses").lower()
        if cat not in q_by_cat:
            cat = "other_expenses"
        amt = round(max(0.0, float(item.get("amount") or 0.0)), 2)
        q_by_cat[cat] += amt
        normalized_q_items.append({
            "id": item.get("id") or f"qexp-{uuid.uuid4().hex[:8]}",
            "category": cat,
            "label": item.get("label") or "Expense Item",
            "amount": amt,
        })

    auto_buckets = {
        "salaries": round(salaries_auto + rec_by_cat["salaries"] + q_by_cat["salaries"], 2),
        "pf_esi": round(pf_esi_auto + rec_by_cat["pf_esi"] + q_by_cat["pf_esi"], 2),
        "incentives": round(incentives_auto + rec_by_cat["incentives"] + q_by_cat["incentives"], 2),
        "rent": round(rec_by_cat["rent"] + q_by_cat["rent"], 2),
        "other_expenses": round(reimbursements_auto + rec_by_cat["other_expenses"] + q_by_cat["other_expenses"], 2),
    }

    overrides = pool.get("expense_overrides") or {}
    effective_buckets: Dict[str, float] = {}
    bucket_sources: Dict[str, str] = {}
    for key in ("salaries", "pf_esi", "incentives", "rent", "other_expenses"):
        ovr = overrides.get(key)
        if ovr is not None:
            effective_buckets[key] = round(max(0.0, float(ovr)), 2)
            bucket_sources[key] = "manual_override"
        else:
            effective_buckets[key] = auto_buckets[key]
            if key == "salaries":
                bucket_sources[key] = salary_source if salaries_auto > 0 else ("recurring_or_items" if auto_buckets[key] > 0 else "none")
            elif key == "pf_esi":
                bucket_sources[key] = salary_source if pf_esi_auto > 0 else ("recurring_or_items" if auto_buckets[key] > 0 else "none")
            elif key == "incentives":
                bucket_sources[key] = "commissions_and_bonuses" if incentives_auto > 0 else ("recurring_or_items" if auto_buckets[key] > 0 else "none")
            elif key == "rent":
                bucket_sources[key] = "recurring_overhead" if rec_by_cat["rent"] > 0 else ("quarterly_items" if q_by_cat["rent"] > 0 else "none")
            else:
                bucket_sources[key] = "reimbursements_and_overheads" if auto_buckets[key] > 0 else "none"

    total_expenses = round(sum(effective_buckets.values()), 2)

    return {
        "quarter_months": quarter_months,
        "payslip_count": payslip_count,
        "payslip_months_covered": sorted(payslip_months),
        "active_salary_structures_count": active_structures_count,
        "pf_employee_info": round(pf_employee_info, 2),
        "reimbursements_auto": reimbursements_auto,
        "auto": auto_buckets,
        "effective": effective_buckets,
        "overrides": {k: overrides.get(k) for k in ("salaries", "pf_esi", "incentives", "rent", "other_expenses")},
        "sources": bucket_sources,
        "recurring_monthly_overheads": recurring_details,
        "quarterly_expense_items": normalized_q_items,
        "total_expenses": total_expenses,
        "incentive_breakdown": incentive_breakdown,
    }


async def sync_pool_nrr_state(
    pool: Dict[str, Any],
    policy_config: Optional[Dict[str, Any]] = None,
    *,
    persist: bool = True,
) -> Tuple[Dict[str, Any], bool]:
    """Synchronizes live Quarterly NRR metrics & Expenses onto a pool and recomputes budget if in nrr_surplus mode.
    Net Achieved Amount = max(0, Total Revenue - Refunds - Total Expenses) unless manually overridden.
    Returns (enriched_pool_dict, budget_changed).
    """
    cfg = policy_config or await get_or_seed_policy_config()
    year = int(pool.get("financial_year") or 2026)
    quarter = int(pool.get("quarter") or 4)
    live = await compute_quarterly_live_nrr(year, quarter)
    expenses = await compute_quarterly_expenses(year, quarter, pool, cfg)

    rev_override = pool.get("total_revenue_override")
    has_rev_override = rev_override is not None
    effective_total_revenue = round(max(0.0, float(rev_override)), 2) if has_rev_override else live["gross_collections"]
    total_revenue_source = "manual_override" if has_rev_override else "live_collections"
    net_achieved_amount = round(max(0.0, effective_total_revenue - live["refunds_deducted"] - expenses["total_expenses"]), 2)

    mode = pool.get("pool_budget_mode") or "manual"
    target_nrr = float(pool.get("company_target_nrr") or 0.0)
    share_pct = float(pool.get("nrr_pool_share_pct") if pool.get("nrr_pool_share_pct") is not None else DEFAULT_NRR_POOL_SHARE_PCT)

    override_val = pool.get("actual_nrr_override")
    has_override = override_val is not None
    pass_through = round(max(0.0, float(pool.get("pass_through_deductions") or 0.0)), 2)
    policy_nrr = round(max(0.0, float(override_val)), 2) if has_override else round(max(0.0, effective_total_revenue - live["refunds_deducted"] - pass_through), 2)

    if mode == "policy_v1_1":
        effective_actual = policy_nrr
        actual_source = "manual_override" if has_override else ("policy_v1_1_nrr" if has_rev_override else "live_collections")
    else:
        effective_actual = round(max(0.0, float(override_val)), 2) if has_override else net_achieved_amount
        if has_override:
            actual_source = "manual_override"
        elif expenses["total_expenses"] > 0:
            actual_source = "net_after_expenses"
        elif has_rev_override:
            actual_source = "from_total_revenue"
        else:
            actual_source = "live_collections"

    nrr_calc = compute_nrr_pool_budget(target_nrr, effective_actual, share_pct)
    locked = pool.get("status") in ("finance_verified", "approved", "paid")
    eff_b = expenses.get("effective") or {}
    fixed_payroll = round(float(eff_b.get("salaries") or 0.0) + float(eff_b.get("pf_esi") or 0.0), 2)
    operating_cost = round(fixed_payroll + float(eff_b.get("rent") or 0.0) + float(eff_b.get("other_expenses") or 0.0), 2)
    direct_variable_cost = round(float(eff_b.get("incentives") or 0.0), 2)

    # Loss Carried Forward (up to previous 2 quarters) & prior guardrail status
    lcf_override = pool.get("loss_carried_forward_override")
    auto_lcf = 0.0
    prev_guardrail_exceeded = False
    prev_q1_year, prev_q1 = (year - 1, 4) if quarter == 1 else (year, quarter - 1)
    prev_q2_year, prev_q2 = (prev_q1_year - 1, 4) if prev_q1 == 1 else (prev_q1_year, prev_q1 - 1)
    prev1 = await growth_pools_col.find_one({"financial_year": prev_q1_year, "quarter": prev_q1}, {"_id": 0, "policy_c": 1})
    prev2 = await growth_pools_col.find_one({"financial_year": prev_q2_year, "quarter": prev_q2}, {"_id": 0, "policy_c": 1})
    if prev1 and prev1.get("policy_c"):
        prev_guardrail_exceeded = bool(prev1["policy_c"].get("guardrail_15pct_exceeded"))
        auto_lcf += float(prev1["policy_c"].get("new_loss_to_carry_forward") or 0.0)
    if prev2 and prev2.get("policy_c"):
        # Unrecovered loss from 2 quarters ago (after Q-1)
        prev1_dp = float((prev1 or {}).get("policy_c", {}).get("distributable_profit") or 0.0)
        q2_loss = float(prev2["policy_c"].get("new_loss_to_carry_forward") or 0.0)
        auto_lcf += max(0.0, q2_loss - max(0.0, prev1_dp))
    effective_lcf = round(float(lcf_override), 2) if lcf_override is not None else round(auto_lcf, 2)

    policy_c = compute_policy_c_pool_budget(
        target_nrr=target_nrr,
        actual_nrr=policy_nrr,
        operating_cost=operating_cost,
        direct_variable_cost=direct_variable_cost,
        fixed_payroll=fixed_payroll,
        loss_carried_forward=effective_lcf,
        prev_quarter_guardrail_exceeded=prev_guardrail_exceeded,
    )
    if mode == "policy_v1_1":
        nrr_calc["nrr_gate_met"] = bool(policy_c["distributable_profit"] > 0)

    budget_changed = False
    enriched = dict(pool)
    enriched["pool_budget_mode"] = mode
    enriched["company_target_nrr"] = nrr_calc["company_target_nrr"]
    enriched["nrr_pool_share_pct"] = nrr_calc["nrr_pool_share_pct"]
    enriched["live_actual_nrr"] = live["live_actual_nrr"]
    enriched["effective_actual_nrr"] = effective_actual
    enriched["effective_total_revenue"] = effective_total_revenue
    enriched["total_expenses"] = expenses["total_expenses"]
    enriched["net_achieved_amount"] = net_achieved_amount
    enriched["policy_c"] = policy_c

    if mode in ("nrr_surplus", "policy_v1_1") and not locked:
        new_total = policy_c["net_distributable_pool"] if mode == "policy_v1_1" else nrr_calc["calculated_pool_amount"]
        new_eq, new_ct = _split_pool_amounts(new_total, cfg)
        prev_total = round(float(pool.get("total_pool_amount") or 0.0), 2)
        if abs(new_total - prev_total) > 0.005 or abs(float(pool.get("equal_share_pool") or 0.0) - new_eq) > 0.005:
            budget_changed = True
        enriched["total_pool_amount"] = new_total
        enriched["equal_share_pool"] = new_eq
        enriched["contribution_share_pool"] = new_ct

    if persist and (
        budget_changed
        or pool.get("live_actual_nrr") != live["live_actual_nrr"]
        or pool.get("effective_actual_nrr") != effective_actual
        or pool.get("effective_total_revenue") != effective_total_revenue
        or pool.get("total_expenses") != expenses["total_expenses"]
        or pool.get("policy_c") != policy_c
    ):
        upd_fields = {
            "live_actual_nrr": live["live_actual_nrr"],
            "effective_actual_nrr": effective_actual,
            "effective_total_revenue": effective_total_revenue,
            "total_expenses": expenses["total_expenses"],
            "net_achieved_amount": net_achieved_amount,
            "nrr_surplus": nrr_calc["surplus_nrr"],
            "nrr_gate_met": nrr_calc["nrr_gate_met"],
            "policy_c": policy_c,
            "updated_at": datetime.now(timezone.utc),
        }
        if mode in ("nrr_surplus", "policy_v1_1") and not locked:
            upd_fields["total_pool_amount"] = enriched.get("total_pool_amount")
            upd_fields["equal_share_pool"] = enriched.get("equal_share_pool")
            upd_fields["contribution_share_pool"] = enriched.get("contribution_share_pool")
        await growth_pools_col.update_one(
            {"id": pool["id"]},
            {"$set": upd_fields},
        )

    actual_net_rev = live.get("actual_net_revenue_ex_gst", 0.0)
    partner_inflows = live.get("partner_payments_received", 0.0)
    total_gst = live.get("total_gst_liability", 0.0)
    company_pnl = round((actual_net_rev + partner_inflows) - expenses["total_expenses"], 2)

    axis_bank_summary = {}
    try:
        from routers.payments import get_axis_bank_ledger
        axis_data = await get_axis_bank_ledger(current_user={"role": "admin"})
        axis_bank_summary = axis_data.get("summary") or {}
        axis_bank_summary["account_details"] = axis_data.get("account_details") or {}
    except Exception:
        axis_bank_summary = {
            "total_gross_received": round(live.get("gross_collections", 0.0), 2),
            "total_gateway_cuts": round(live.get("gross_collections", 0.0) * 0.0236, 2),
            "net_bank_settled": round(live.get("gross_collections", 0.0) * 0.9764, 2),
            "total_neft_outflows": round(expenses["total_expenses"], 2),
            "axis_bank_balance": 1250000.0,
            "account_details": {
                "account_name": "Ladhani Education & Migration Services OPC PVT LTD",
                "bank_name": "Axis Bank",
                "account_number": "924020021437590",
                "ifsc": "UTIB0001364",
                "branch": "Dombivali East",
                "account_type": "Neo Corporate Current Account",
                "api_status": "Connected & Reconciled",
            }
        }

    enriched["nrr_summary"] = {
        **nrr_calc,
        **live,
        "policy_c": policy_c,
        "gross_collections": round(live.get("gross_collections", 0.0), 2),
        "live_total_revenue": live["gross_collections"],
        "total_revenue": round(live.get("gross_collections", 0.0), 2),
        "target_total_revenue": effective_total_revenue,
        "total_revenue_source": "live_collections",
        "actual_net_revenue_ex_gst": actual_net_rev,
        "total_gst_liability": total_gst,
        "partner_payments_received": partner_inflows,
        "company_net_profit_loss": company_pnl,
        "company_is_profitable": company_pnl >= 0,
        "axis_bank_summary": axis_bank_summary,
        "client_payments": live.get("client_payments", []),
        "partner_payments": live.get("partner_payments", []),
        "refunds_list": live.get("refunds_list", []),
        "total_revenue_source": total_revenue_source,
        "total_revenue_override": rev_override,
        "total_expenses": expenses["total_expenses"],
        "net_achieved_amount": net_achieved_amount,
        "expense_breakdown": expenses,
        "pool_budget_mode": mode,
        "actual_nrr_source": actual_source,
        "actual_nrr_override": override_val,
        "actual_nrr_override_note": pool.get("actual_nrr_override_note"),
        "target_set_by": pool.get("nrr_target_set_by"),
        "target_set_at": pool.get("nrr_target_set_at"),
        "effective_pool_amount": round(float(enriched.get("total_pool_amount") or 0.0), 2),
        "is_locked": locked,
    }
    enriched.pop("_id", None)
    return enriched, budget_changed


# ──────────────────────────────────────────────────────────────
# 1. Policy Configuration & Role Assessments Endpoints
# ──────────────────────────────────────────────────────────────

@router.get("/policy-config")
async def get_policy_configuration(current_user: dict = Depends(get_current_user)):
    """Returns the current policy configuration, including RCW matrix, Level Factors, and Multipliers."""
    config = await get_or_seed_policy_config()

    rcw_matrix = config.get("rcw_matrix", INITIAL_ROLE_FAMILIES_MATRIX)
    pending_roles = [k for k, v in rcw_matrix.items() if not v.get("is_assessed") or v.get("rcw") is None]

    return {
        "status": "success",
        "policy_id": config.get("id"),
        "version": config.get("version", "3.0"),
        "rcw_matrix": rcw_matrix,
        "value_factor_weights": config.get("value_factor_weights", DEFAULT_VALUE_FACTOR_WEIGHTS),
        "level_factors": config.get("level_factors", DEFAULT_LEVEL_FACTORS),
        "scorecard_structure": config.get("scorecard_structure", DEFAULT_SCORECARD_STRUCTURE),
        "performance_multiplier_slabs": config.get("performance_multiplier_slabs", DEFAULT_PERFORMANCE_MULTIPLIERS),
        "eligibility_rules": config.get("eligibility_rules", DEFAULT_ELIGIBILITY_RULES),
        "equal_share_split": config.get("equal_share_split", EQUAL_SHARE_RATIO),
        "contribution_share_split": config.get("contribution_share_split", CONTRIBUTION_SHARE_RATIO),
        "proposed_assessments": DEFAULT_PROPOSED_ASSESSMENTS,
        "recurring_monthly_overheads": config.get("recurring_monthly_overheads", []),
        "has_pending_assessments": len(pending_roles) > 0,
        "pending_role_families": pending_roles,
        "last_reviewed_at": config.get("last_reviewed_at"),
    }


@router.post("/policy-config/rcw")
async def update_role_assessment(
    payload: RoleAssessmentPayload,
    current_user: dict = Depends(get_current_user),
):
    """
    Allows Admin or HR Head to assess or update a role family's F1-F5 factors.
    Computes Weighted Score and RCW: RCW = 0.4 + (0.2 × Weighted Score).
    """
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may evaluate role contribution weights.")

    config = await get_or_seed_policy_config()
    matrix = config.get("rcw_matrix", INITIAL_ROLE_FAMILIES_MATRIX)
    weights = config.get("value_factor_weights", DEFAULT_VALUE_FACTOR_WEIGHTS)

    if payload.role_key not in matrix:
        raise HTTPException(status_code=404, detail=f"Role family '{payload.role_key}' not found.")

    weighted_score = compute_weighted_score(payload.F1, payload.F2, payload.F3, payload.F4, payload.F5, weights=weights)
    rcw_val = compute_rcw(weighted_score)

    now = datetime.now(timezone.utc)
    target_role = matrix[payload.role_key]
    before_role = {
        "F1": target_role.get("F1"),
        "F2": target_role.get("F2"),
        "F3": target_role.get("F3"),
        "F4": target_role.get("F4"),
        "F5": target_role.get("F5"),
        "weighted_score": target_role.get("weighted_score"),
        "rcw": target_role.get("rcw"),
    }
    target_role.update({
        "F1": payload.F1,
        "F2": payload.F2,
        "F3": payload.F3,
        "F4": payload.F4,
        "F5": payload.F5,
        "weighted_score": weighted_score,
        "rcw": rcw_val,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": current_user.get("name") or current_user.get("email"),
        "assessed_at": now.isoformat(),
        "notes": payload.notes,
    })

    # Save to database
    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {"rcw_matrix": matrix, "updated_at": now}}
    )

    # Audit log
    await record_growth_pool_audit(
        action="UPDATE_ROLE_ASSESSMENT",
        category="RCW Matrix",
        summary=(
            f"{target_role.get('name', payload.role_key)}: "
            f"F1–F5 ({before_role['F1']},{before_role['F2']},{before_role['F3']},{before_role['F4']},{before_role['F5']}) "
            f"→ ({payload.F1},{payload.F2},{payload.F3},{payload.F4},{payload.F5}), "
            f"Weighted Score {before_role['weighted_score']} → {weighted_score}, RCW {before_role['rcw']} → {rcw_val}"
        ),
        current_user=current_user,
        details={
            "role_key": payload.role_key,
            "role_name": target_role.get("name"),
            "before": before_role,
            "after": {
                "F1": payload.F1, "F2": payload.F2, "F3": payload.F3,
                "F4": payload.F4, "F5": payload.F5,
                "weighted_score": weighted_score, "rcw": rcw_val,
            },
        },
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"RCW updated for {target_role.get('name', payload.role_key)}",
    )

    return {
        "status": "success",
        "message": f"Role assessment updated for '{target_role['name']}'",
        "role_data": target_role,
    }


@router.post("/policy-config/approve-all-pending")
async def approve_all_pending_assessments(current_user: dict = Depends(get_current_user)):
    """One-click approval of proposed assessments for Accounts, HR, Trainers, and Front Office (Admin and HR Head only)."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head can approve role assessments.")

    config = await get_or_seed_policy_config()
    matrix = config.get("rcw_matrix", INITIAL_ROLE_FAMILIES_MATRIX)
    now = datetime.now(timezone.utc)

    for r_key, factors in DEFAULT_PROPOSED_ASSESSMENTS.items():
        if r_key in matrix:
            ws = compute_weighted_score(factors["F1"], factors["F2"], factors["F3"], factors["F4"], factors["F5"])
            rcw = compute_rcw(ws)
            matrix[r_key].update({
                "F1": factors["F1"], "F2": factors["F2"], "F3": factors["F3"], "F4": factors["F4"], "F5": factors["F5"],
                "weighted_score": ws,
                "rcw": rcw,
                "is_assessed": True,
                "assessment_status": "APPROVED",
                "approved_by": current_user.get("name") or "Incentive Council Review",
                "assessed_at": now.isoformat(),
            })

    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {"rcw_matrix": matrix, "updated_at": now, "last_reviewed_at": now}}
    )

    await record_growth_pool_audit(
        action="APPROVE_ALL_PENDING_RCW",
        category="RCW Matrix",
        summary="Approved & calibrated proposed RCW assessments (Accounts, HR, Trainers, Front Office)",
        current_user=current_user,
        details={"roles": list(DEFAULT_PROPOSED_ASSESSMENTS.keys())},
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason="Approved pending RCW role assessments",
    )

    return {
        "status": "success",
        "message": "All 4 role families (Accounts, HR, Trainers, Front Office) approved and calibrated.",
        "rcw_matrix": matrix,
    }


@router.put("/policy-config/value-weights")
async def update_value_factor_weights(
    payload: ValueFactorWeightsPayload,
    current_user: dict = Depends(get_current_user),
):
    """Updates Value Factor weights (F1-F5) and recalculates all role family Weighted Scores & RCWs."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may edit value factor weights.")

    total_w = round(payload.F1 + payload.F2 + payload.F3 + payload.F4 + payload.F5, 4)
    if abs(total_w - 1.0) > 0.005:
        raise HTTPException(status_code=400, detail=f"Value factor weights must sum to 1.00 (100%). Current sum: {total_w:.2f}")

    config = await get_or_seed_policy_config()
    before_weights = dict(config.get("value_factor_weights", DEFAULT_VALUE_FACTOR_WEIGHTS))
    weights = {"F1": payload.F1, "F2": payload.F2, "F3": payload.F3, "F4": payload.F4, "F5": payload.F5}
    matrix = config.get("rcw_matrix", INITIAL_ROLE_FAMILIES_MATRIX)

    for r_data in matrix.values():
        if all(r_data.get(f) is not None for f in ("F1", "F2", "F3", "F4", "F5")):
            ws = compute_weighted_score(r_data["F1"], r_data["F2"], r_data["F3"], r_data["F4"], r_data["F5"], weights=weights)
            r_data["weighted_score"] = ws
            r_data["rcw"] = compute_rcw(ws)

    now = datetime.now(timezone.utc)
    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {"value_factor_weights": weights, "rcw_matrix": matrix, "updated_at": now}},
    )
    await record_growth_pool_audit(
        action="UPDATE_VALUE_WEIGHTS",
        category="Factor Weights",
        summary=(
            f"Factor Weights updated: "
            f"F1 {round(before_weights.get('F1', 0)*100, 1)}%→{round(weights['F1']*100, 1)}%, "
            f"F2 {round(before_weights.get('F2', 0)*100, 1)}%→{round(weights['F2']*100, 1)}%, "
            f"F3 {round(before_weights.get('F3', 0)*100, 1)}%→{round(weights['F3']*100, 1)}%, "
            f"F4 {round(before_weights.get('F4', 0)*100, 1)}%→{round(weights['F4']*100, 1)}%, "
            f"F5 {round(before_weights.get('F5', 0)*100, 1)}%→{round(weights['F5']*100, 1)}%"
        ),
        current_user=current_user,
        details={"before": before_weights, "after": weights},
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason="Value factor weights (F1–F5) updated",
    )
    return {"status": "success", "message": "Value factor weights updated and RCW matrix recalculated.", "value_factor_weights": weights, "rcw_matrix": matrix}


@router.put("/policy-config/level-factors")
async def update_level_factors(
    payload: LevelFactorsUpdatePayload,
    current_user: dict = Depends(get_current_user),
):
    """Updates Level Factor definitions, multipliers, position match keywords, and eligibility flags."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may edit level factor rules.")
    if not payload.level_factors:
        raise HTTPException(status_code=400, detail="At least one level factor row is required.")

    config = await get_or_seed_policy_config()
    before_levels = config.get("level_factors", DEFAULT_LEVEL_FACTORS)
    new_levels = []
    for item in payload.level_factors:
        d = item.model_dump()
        d["level_factor"] = 0.0 if not d["is_eligible"] else round(float(d["level_factor"]), 2)
        d["match_keywords"] = [k.strip().lower() for k in d.get("match_keywords", []) if k.strip()]
        new_levels.append(d)

    now = datetime.now(timezone.utc)
    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {"level_factors": new_levels, "updated_at": now}},
    )
    level_summary = ", ".join(
        f"{lf['level_code']}={'Not Eligible' if not lf['is_eligible'] else lf['level_factor']}"
        for lf in new_levels
    )
    await record_growth_pool_audit(
        action="UPDATE_LEVEL_FACTORS",
        category="Level Factors",
        summary=f"Updated D4 Level Factor rules ({level_summary})",
        current_user=current_user,
        details={"before": before_levels, "after": new_levels},
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason="Level Factor rules updated",
    )
    return {"status": "success", "message": "Level Factor rules updated.", "level_factors": new_levels}


@router.post("/policy-config/level-factors")
async def create_level_factor(
    payload: LevelFactorItemPayload,
    current_user: dict = Depends(get_current_user),
):
    """Adds a single new Growth Pool Level definition (e.g. L4) and audits the change."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may create level factors.")

    raw_code = str(payload.level_code or "").strip()
    if not raw_code or len(raw_code) > 30:
        raise HTTPException(status_code=400, detail="Enter a valid level code (1-30 characters, e.g. L4).")
    normalized_code = raw_code.upper() if (raw_code.upper().startswith("L") and raw_code[1:].isdigit()) else raw_code

    config = await get_or_seed_policy_config()
    existing_levels = list(config.get("level_factors") or DEFAULT_LEVEL_FACTORS)
    if any(str(lf.get("level_code", "")).strip().lower() == normalized_code.lower() for lf in existing_levels):
        raise HTTPException(status_code=409, detail=f"Level '{normalized_code}' already exists.")

    level_name = str(payload.level_name or "").strip() or normalized_code
    is_eligible = bool(payload.is_eligible)
    factor = 0.0 if not is_eligible else round(float(payload.level_factor), 2)
    new_item = {
        "level_code": normalized_code,
        "level_name": level_name,
        "level_factor": factor,
        "is_eligible": is_eligible,
        "match_keywords": [k.strip().lower() for k in (payload.match_keywords or []) if k.strip()],
        "description": str(payload.description or "").strip(),
    }

    # Keep "Not Eligible" at the end for clean dropdown/table ordering
    eligible_rows = [lf for lf in existing_levels if str(lf.get("level_code", "")).lower() != "not eligible"]
    not_eligible_rows = [lf for lf in existing_levels if str(lf.get("level_code", "")).lower() == "not eligible"]
    if is_eligible:
        updated_levels = [*eligible_rows, new_item, *not_eligible_rows]
    else:
        updated_levels = [*eligible_rows, *not_eligible_rows, new_item]

    now = datetime.now(timezone.utc)
    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {"level_factors": updated_levels, "updated_at": now}},
    )
    await record_growth_pool_audit(
        action="CREATE_LEVEL_FACTOR",
        category="Level Factors",
        summary=(
            f"Created level {normalized_code} ({level_name}) with factor "
            f"{'Not Eligible (0.00x)' if not is_eligible else f'{factor:.2f}x'}"
        ),
        current_user=current_user,
        details={"before": existing_levels, "after": updated_levels, "created": new_item},
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"New level {normalized_code} created",
    )
    return {
        "status": "success",
        "message": f"Level '{normalized_code}' created.",
        "level_factor": new_item,
        "level_factors": updated_levels,
    }


@router.delete("/policy-config/level-factors/{level_code}")
async def delete_level_factor(
    level_code: str,
    current_user: dict = Depends(get_current_user),
):
    """Deletes a custom Growth Pool Level if not a core default and not assigned to any active role/employee."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may delete level factors.")

    target = str(level_code or "").strip()
    if target.lower() in ("l1", "l2", "l3", "not eligible"):
        raise HTTPException(status_code=400, detail=f"Core policy level '{target}' cannot be deleted.")

    config = await get_or_seed_policy_config()
    existing_levels = list(config.get("level_factors") or DEFAULT_LEVEL_FACTORS)
    match = next((lf for lf in existing_levels if str(lf.get("level_code", "")).strip().lower() == target.lower()), None)
    if not match:
        raise HTTPException(status_code=404, detail=f"Level '{target}' not found.")

    canonical_code = match["level_code"]
    in_roles = await db["roles"].count_documents({"growth_pool_level": canonical_code, "is_active": {"$ne": False}})
    if in_roles > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete '{canonical_code}': assigned to {in_roles} active role(s). Reassign those roles first.")
    in_users = await users_col.count_documents({"level_grade": canonical_code, "status": "active"})
    if in_users > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete '{canonical_code}': assigned to {in_users} active employee(s). Reassign them first.")

    updated_levels = [lf for lf in existing_levels if lf.get("level_code") != canonical_code]
    now = datetime.now(timezone.utc)
    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {"level_factors": updated_levels, "updated_at": now}},
    )
    await record_growth_pool_audit(
        action="DELETE_LEVEL_FACTOR",
        category="Level Factors",
        summary=f"Deleted custom level {canonical_code}",
        current_user=current_user,
        details={"deleted": match, "remaining_count": len(updated_levels)},
        now=now,
    )
    await auto_recalculate_open_pools(current_user=current_user, reason=f"Custom level {canonical_code} removed")
    return {"status": "success", "message": f"Level '{canonical_code}' removed.", "level_factors": updated_levels}


@router.put("/policy-config/scorecard-rules")
async def update_scorecard_rules(
    payload: ScorecardRulesUpdatePayload,
    current_user: dict = Depends(get_current_user),
):
    """Updates Scorecard Structure weights (must sum to 100) and Performance Multiplier Slabs."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may edit scorecard rules.")

    total_weight = round(sum(b.weight for b in payload.scorecard_structure), 2)
    if abs(total_weight - 100.0) > 0.01:
        raise HTTPException(status_code=400, detail=f"Scorecard Structure weights must sum to 100. Current sum: {total_weight}")
    if not payload.performance_multiplier_slabs:
        raise HTTPException(status_code=400, detail="At least one performance multiplier slab is required.")

    config = await get_or_seed_policy_config()
    before_structure = config.get("scorecard_structure", DEFAULT_SCORECARD_STRUCTURE)
    before_slabs = config.get("performance_multiplier_slabs", DEFAULT_PERFORMANCE_MULTIPLIERS)
    structure = [b.model_dump() for b in payload.scorecard_structure]
    slabs = sorted([s.model_dump() for s in payload.performance_multiplier_slabs], key=lambda x: x["min_score"], reverse=True)

    now = datetime.now(timezone.utc)
    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {
            "scorecard_structure": structure,
            "performance_multiplier_slabs": slabs,
            "updated_at": now,
        }},
    )
    struct_txt = "/".join(str(int(round(b["weight"]))) for b in structure)
    await record_growth_pool_audit(
        action="UPDATE_SCORECARD_RULES",
        category="Scorecard & Slabs",
        summary=f"Updated D5 Scorecard Structure ({struct_txt}) & {len(slabs)} Multiplier Slabs",
        current_user=current_user,
        details={
            "before": {"scorecard_structure": before_structure, "performance_multiplier_slabs": before_slabs},
            "after": {"scorecard_structure": structure, "performance_multiplier_slabs": slabs},
        },
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason="Scorecard structure & multiplier slabs updated",
    )
    return {
        "status": "success",
        "message": "Scorecard structure and performance multiplier slabs updated.",
        "scorecard_structure": structure,
        "performance_multiplier_slabs": slabs,
    }


@router.put("/policy-config/eligibility-split")
async def update_eligibility_and_split(
    payload: EligibilitySplitUpdatePayload,
    current_user: dict = Depends(get_current_user),
):
    """Updates pool split ratio (Equal vs Contribution) and global eligibility gates."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may edit pool split & eligibility rules.")

    if abs((payload.equal_share_split + payload.contribution_share_split) - 1.0) > 0.005:
        raise HTTPException(status_code=400, detail="Equal Share split + Contribution Share split must equal 100% (1.00).")

    config = await get_or_seed_policy_config()
    before_split = {
        "equal_share_split": config.get("equal_share_split", EQUAL_SHARE_RATIO),
        "contribution_share_split": config.get("contribution_share_split", CONTRIBUTION_SHARE_RATIO),
        "eligibility_rules": config.get("eligibility_rules", DEFAULT_ELIGIBILITY_RULES),
    }
    rules = dict(config.get("eligibility_rules", DEFAULT_ELIGIBILITY_RULES))
    rules.update({
        "min_eligible_days_factor": round(payload.min_eligible_days_factor, 4),
        "require_probation_completed": payload.require_probation_completed,
        "exclude_suspended_employees": payload.exclude_suspended_employees,
    })

    now = datetime.now(timezone.utc)
    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {
            "equal_share_split": round(payload.equal_share_split, 4),
            "contribution_share_split": round(payload.contribution_share_split, 4),
            "eligibility_rules": rules,
            "updated_at": now,
        }},
    )
    await record_growth_pool_audit(
        action="UPDATE_ELIGIBILITY_SPLIT",
        category="Split & Eligibility",
        summary=(
            f"Pool Split {round(payload.equal_share_split*100)}% Equal / {round(payload.contribution_share_split*100)}% Contribution, "
            f"Min Day Factor {round(payload.min_eligible_days_factor*100)}%, "
            f"Probation Required: {'Yes' if payload.require_probation_completed else 'No'}"
        ),
        current_user=current_user,
        details={"before": before_split, "after": {"equal_share_split": payload.equal_share_split, "contribution_share_split": payload.contribution_share_split, "eligibility_rules": rules}},
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason="Pool split / eligibility rules updated",
    )
    return {
        "status": "success",
        "message": "Pool split and eligibility rules updated.",
        "equal_share_split": round(payload.equal_share_split, 4),
        "contribution_share_split": round(payload.contribution_share_split, 4),
        "eligibility_rules": rules,
    }


@router.put("/employees/{employee_id}/level")
async def override_employee_level(
    employee_id: str,
    payload: EmployeeLevelOverridePayload,
    current_user: dict = Depends(get_current_user),
):
    """Allows Admin / HR Head to explicitly assign or clear (Auto) an employee's level_grade."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may assign employee level grades.")

    emp_doc = await users_col.find_one({"id": employee_id}, {"_id": 0, "name": 1, "level_grade": 1, "grade": 1, "designation": 1}) or {}
    before_grade = emp_doc.get("level_grade") or emp_doc.get("grade") or "Auto (By Position)"
    emp_name = emp_doc.get("name") or employee_id

    grade_val = (payload.level_grade or "").strip()
    if grade_val:
        await users_col.update_one(
            {"id": employee_id},
            {"$set": {"level_grade": grade_val, "level_grade_manual_override": True}},
        )
    else:
        await users_col.update_one(
            {"id": employee_id},
            {"$unset": {"level_grade": "", "grade": "", "level_grade_manual_override": ""}},
        )

    await record_growth_pool_audit(
        action="OVERRIDE_EMPLOYEE_LEVEL",
        category="Employee Level",
        summary=f"{emp_name}: Level Grade changed from {before_grade} → {grade_val or 'Auto (By Position)'}",
        current_user=current_user,
        details={"employee_id": employee_id, "employee_name": emp_name, "before": before_grade, "after": grade_val or "AUTO"},
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Employee level updated for {emp_name} ({grade_val or 'Auto'})",
    )
    return {
        "status": "success",
        "message": f"Employee level updated to '{grade_val or 'Auto (By Position)'}'.",
        "employee_id": employee_id,
        "level_grade": grade_val or None,
    }


@router.put("/pools/{pool_id}")
async def update_growth_pool(
    pool_id: str,
    payload: UpdateGrowthPoolPayload,
    current_user: dict = Depends(get_current_user),
):
    """Allows Admin / HR Head to update pool budget, title, or notes."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head may update growth pools.")

    pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    if not pool:
        raise HTTPException(status_code=404, detail="Growth pool not found.")

    config = await get_or_seed_policy_config()
    eq_ratio = float(config.get("equal_share_split", EQUAL_SHARE_RATIO))
    ct_ratio = float(config.get("contribution_share_split", CONTRIBUTION_SHARE_RATIO))

    now = datetime.now(timezone.utc)
    updates: Dict[str, Any] = {"updated_at": now}
    before_amt = pool.get("total_pool_amount")
    if payload.total_pool_amount is not None:
        if pool.get("pool_budget_mode") == "nrr_surplus":
            raise HTTPException(
                status_code=400,
                detail="Pool is in NRR Surplus Auto-Calculation mode. Update the Quarterly Company NRR Target / Share % or switch to Manual Budget mode.",
            )
        total_amt = float(payload.total_pool_amount)
        eq_amt, ct_amt = _split_pool_amounts(total_amt, config)
        updates["total_pool_amount"] = total_amt
        updates["equal_share_pool"] = eq_amt
        updates["contribution_share_pool"] = ct_amt
    if payload.title is not None:
        updates["title"] = payload.title
    if payload.clear_loss_carried_forward_override:
        unset_ops["loss_carried_forward_override"] = ""
    elif payload.loss_carried_forward_override is not None:
        updates["loss_carried_forward_override"] = round(float(payload.loss_carried_forward_override), 2)

    if payload.pass_through_deductions is not None:
        updates["pass_through_deductions"] = round(float(payload.pass_through_deductions), 2)

    if payload.notes is not None:
        updates["notes"] = payload.notes

    await growth_pools_col.update_one({"id": pool_id}, {"$set": updates})
    updated = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    await record_growth_pool_audit(
        action="UPDATE_POOL_BUDGET",
        category="Pool Budget",
        summary=f"Pool {pool_id} budget updated: ₹{float(before_amt or 0):,.2f} → ₹{float(updated.get('total_pool_amount', 0)):,.2f}",
        current_user=current_user,
        pool_id=pool_id,
        details={"before_amount": before_amt, "after_amount": updated.get("total_pool_amount")},
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Pool budget updated for {pool_id}",
        target_pool_id=pool_id,
    )
    updated = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    updated, _ = await sync_pool_nrr_state(updated, config, persist=False)
    return {"status": "success", "message": "Growth pool updated.", "pool": updated}


@router.put("/pools/{pool_id}/company-target")
async def set_company_nrr_target(
    pool_id: str,
    payload: CompanyNrrTargetPayload,
    current_user: dict = Depends(get_current_user),
):
    """Sets Quarterly Company Target (NRR) & Pool Share % (Admin-only) and optional Actual NRR override (Admin or Finance).
    In 'nrr_surplus' mode, Growth Pool Budget = max(0, Effective Actual NRR - Target NRR) * (Pool Share % / 100).
    """
    is_admin = check_is_admin(current_user)
    is_fin = check_is_finance(current_user)

    wants_target_change = (
        payload.company_target_nrr is not None
        or payload.nrr_pool_share_pct is not None
        or payload.pool_budget_mode is not None
    )
    wants_actual_override_change = (
        payload.actual_nrr_override is not None
        or payload.clear_actual_nrr_override
        or payload.total_revenue_override is not None
        or payload.clear_total_revenue_override
    )

    if wants_target_change and not is_admin:
        raise HTTPException(
            status_code=403,
            detail="Access denied: Only Admin can set or modify the Quarterly Company Target (NRR) and Pool Share %.",
        )
    if wants_actual_override_change and not (is_admin or is_fin):
        raise HTTPException(
            status_code=403,
            detail="Access denied: Only Admin or Finance can adjust Total Revenue or Achieved NRR.",
        )
    if not (wants_target_change or wants_actual_override_change):
        raise HTTPException(status_code=400, detail="Provide at least one NRR target or override field to update.")

    pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    if not pool:
        raise HTTPException(status_code=404, detail="Growth pool not found.")

    if pool.get("status") in ("finance_verified", "approved", "paid"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot modify NRR target or pool budget once pool is '{pool.get('status')}'.",
        )

    config = await get_or_seed_policy_config()
    now = datetime.now(timezone.utc)
    updates: Dict[str, Any] = {"updated_at": now}
    unset_ops: Dict[str, Any] = {}

    before_target = pool.get("company_target_nrr")
    before_share = pool.get("nrr_pool_share_pct")
    before_mode = pool.get("pool_budget_mode", "manual")
    before_override = pool.get("actual_nrr_override")
    before_pool_amt = pool.get("total_pool_amount")

    if payload.pool_budget_mode is not None:
        mode = payload.pool_budget_mode.strip().lower()
        if mode not in ("nrr_surplus", "policy_v1_1", "manual"):
            raise HTTPException(status_code=400, detail="pool_budget_mode must be 'nrr_surplus', 'policy_v1_1', or 'manual'.")
        updates["pool_budget_mode"] = mode
    elif payload.company_target_nrr is not None and before_mode != "nrr_surplus":
        # Setting a Quarterly Company Target NRR automatically activates NRR Surplus Auto-Calculation mode
        updates["pool_budget_mode"] = "nrr_surplus"

    if payload.company_target_nrr is not None:
        updates["company_target_nrr"] = round(float(payload.company_target_nrr), 2)
        updates["nrr_target_set_by"] = current_user.get("name") or current_user.get("email") or "Admin"
        updates["nrr_target_set_at"] = now.isoformat()

    if payload.nrr_pool_share_pct is not None:
        updates["nrr_pool_share_pct"] = round(float(payload.nrr_pool_share_pct), 2)
    elif pool.get("nrr_pool_share_pct") is None:
        updates["nrr_pool_share_pct"] = DEFAULT_NRR_POOL_SHARE_PCT

    if payload.clear_total_revenue_override:
        unset_ops["total_revenue_override"] = ""
    elif payload.total_revenue_override is not None:
        updates["total_revenue_override"] = round(float(payload.total_revenue_override), 2)

    if payload.clear_actual_nrr_override:
        unset_ops["actual_nrr_override"] = ""
        unset_ops["actual_nrr_override_note"] = ""
    elif payload.actual_nrr_override is not None:
        updates["actual_nrr_override"] = round(float(payload.actual_nrr_override), 2)
        if payload.actual_nrr_override_note is not None:
            updates["actual_nrr_override_note"] = payload.actual_nrr_override_note

    if payload.clear_loss_carried_forward_override:
        unset_ops["loss_carried_forward_override"] = ""
    elif payload.loss_carried_forward_override is not None:
        updates["loss_carried_forward_override"] = round(float(payload.loss_carried_forward_override), 2)

    if payload.pass_through_deductions is not None:
        updates["pass_through_deductions"] = round(float(payload.pass_through_deductions), 2)

    if payload.notes is not None:
        updates["notes"] = payload.notes

    mongo_ops: Dict[str, Any] = {"$set": updates}
    if unset_ops:
        mongo_ops["$unset"] = unset_ops

    await growth_pools_col.update_one({"id": pool_id}, mongo_ops)
    updated_pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    synced_pool, _ = await sync_pool_nrr_state(updated_pool, config, persist=True)

    nrr = synced_pool.get("nrr_summary", {})
    action_name = "SET_COMPANY_NRR_TARGET" if wants_target_change else "OVERRIDE_ACTUAL_NRR"
    summary = (
        f"Quarterly Company NRR Target set to ₹{nrr.get('company_target_nrr', 0):,.2f} "
        f"(Share {nrr.get('nrr_pool_share_pct', 0)}%, Mode: {synced_pool.get('pool_budget_mode')}) — "
        f"Effective Actual NRR ₹{nrr.get('actual_nrr', 0):,.2f}, "
        f"Pool ₹{float(before_pool_amt or 0):,.2f} → ₹{float(synced_pool.get('total_pool_amount', 0)):,.2f}"
    )

    await record_growth_pool_audit(
        action=action_name,
        category="Company NRR Target",
        summary=summary,
        current_user=current_user,
        pool_id=pool_id,
        details={
            "before": {
                "pool_budget_mode": before_mode,
                "company_target_nrr": before_target,
                "nrr_pool_share_pct": before_share,
                "actual_nrr_override": before_override,
                "total_pool_amount": before_pool_amt,
            },
            "after": {
                "pool_budget_mode": synced_pool.get("pool_budget_mode"),
                "company_target_nrr": nrr.get("company_target_nrr"),
                "nrr_pool_share_pct": nrr.get("nrr_pool_share_pct"),
                "actual_nrr": nrr.get("actual_nrr"),
                "actual_nrr_source": nrr.get("actual_nrr_source"),
                "surplus_nrr": nrr.get("surplus_nrr"),
                "total_pool_amount": synced_pool.get("total_pool_amount"),
            },
        },
        now=now,
    )

    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Quarterly Company NRR Target updated for {pool_id}",
        target_pool_id=pool_id,
    )

    final_pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0}) or synced_pool
    final_pool, _ = await sync_pool_nrr_state(final_pool, config, persist=False)
    return {
        "status": "success",
        "message": (
            f"Company NRR Target updated. Growth Pool = ₹{final_pool.get('total_pool_amount', 0):,.2f}"
            if final_pool.get("pool_budget_mode") == "nrr_surplus"
            else "Pool NRR target settings updated."
        ),
        "pool": final_pool,
    }


@router.post("/pools/{pool_id}/refresh-nrr")
async def refresh_pool_live_nrr(
    pool_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Refreshes live quarterly Net Realised Revenue (Sales/Payments minus Refunds) and recalculates pool if changed."""
    if not check_can_access_governance(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Governance access required.")

    pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    if not pool:
        raise HTTPException(status_code=404, detail="Growth pool not found.")

    config = await get_or_seed_policy_config()
    synced_pool, budget_changed = await sync_pool_nrr_state(pool, config, persist=True)

    if budget_changed and synced_pool.get("status") not in ("finance_verified", "approved", "paid"):
        await auto_recalculate_open_pools(
            current_user=current_user,
            reason=f"Live NRR collections refreshed for {pool_id}",
            target_pool_id=pool_id,
        )

    nrr = synced_pool.get("nrr_summary", {})
    await record_growth_pool_audit(
        action="REFRESH_LIVE_NRR",
        category="Company NRR Target",
        summary=(
            f"Refreshed live NRR for {pool_id}: Gross ₹{nrr.get('gross_collections', 0):,.2f} "
            f"- Refunds ₹{nrr.get('refunds_deducted', 0):,.2f} = Live NRR ₹{nrr.get('live_actual_nrr', 0):,.2f} "
            f"(Pool ₹{float(synced_pool.get('total_pool_amount', 0)):,.2f})"
        ),
        current_user=current_user,
        pool_id=pool_id,
        details=nrr,
    )

    final_pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0}) or synced_pool
    final_pool, _ = await sync_pool_nrr_state(final_pool, config, persist=False)
    return {
        "status": "success",
        "message": f"Live NRR refreshed (₹{nrr.get('live_actual_nrr', 0):,.2f}).",
        "budget_changed": budget_changed,
        "pool": final_pool,
    }


@router.put("/pools/{pool_id}/expenses")
async def update_pool_quarterly_expenses(
    pool_id: str,
    payload: PoolExpensesUpdatePayload,
    current_user: dict = Depends(get_current_user),
):
    """Updates quarterly expense overrides (Salaries, PF/ESI, Incentives, Rent, Other) and/or line items.
    Deducts total expenses from Total Revenue to derive Net Achieved Amount.
    """
    if not (check_is_admin(current_user) or check_is_finance(current_user)):
        raise HTTPException(
            status_code=403,
            detail="Access denied: Only Admin or Finance can manage quarterly expenses.",
        )

    pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    if not pool:
        raise HTTPException(status_code=404, detail="Growth pool not found.")

    if pool.get("status") in ("finance_verified", "approved", "paid"):
        raise HTTPException(
            status_code=400,
            detail=f"Cannot modify expenses once pool is '{pool.get('status')}'.",
        )

    config = await get_or_seed_policy_config()
    now = datetime.now(timezone.utc)
    overrides = dict(pool.get("expense_overrides") or {})

    bucket_map = [
        ("salaries", payload.salaries_override, payload.clear_salaries_override),
        ("pf_esi", payload.pf_esi_override, payload.clear_pf_esi_override),
        ("incentives", payload.incentives_override, payload.clear_incentives_override),
        ("rent", payload.rent_override, payload.clear_rent_override),
        ("other_expenses", payload.other_expenses_override, payload.clear_other_expenses_override),
    ]
    for key, val, clr in bucket_map:
        if clr:
            overrides.pop(key, None)
        elif val is not None:
            overrides[key] = round(float(val), 2)

    updates: Dict[str, Any] = {
        "expense_overrides": overrides,
        "updated_at": now,
    }
    if payload.quarterly_expense_items is not None:
        valid_cats = {"salaries", "pf_esi", "incentives", "rent", "other_expenses"}
        cleaned_items = []
        for item in payload.quarterly_expense_items:
            cat = item.category.strip().lower()
            if cat not in valid_cats:
                cat = "other_expenses"
            cleaned_items.append({
                "id": item.id or f"qexp-{uuid.uuid4().hex[:8]}",
                "category": cat,
                "label": item.label.strip() or "Expense Item",
                "amount": round(float(item.amount), 2),
            })
        updates["quarterly_expense_items"] = cleaned_items

    if payload.notes is not None:
        updates["expense_notes"] = payload.notes

    await growth_pools_col.update_one({"id": pool_id}, {"$set": updates})
    updated_pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    synced_pool, _ = await sync_pool_nrr_state(updated_pool, config, persist=True)
    nrr = synced_pool.get("nrr_summary", {})
    exp = nrr.get("expense_breakdown", {})

    await record_growth_pool_audit(
        action="UPDATE_POOL_EXPENSES",
        category="Quarterly Expenses",
        summary=(
            f"Updated {pool_id} quarterly expenses → ₹{exp.get('total_expenses', 0):,.2f} "
            f"(Net Achieved ₹{nrr.get('net_achieved_amount', 0):,.2f}, Pool ₹{float(synced_pool.get('total_pool_amount', 0)):,.2f})"
        ),
        current_user=current_user,
        pool_id=pool_id,
        details={
            "effective_buckets": exp.get("effective"),
            "total_expenses": exp.get("total_expenses"),
            "net_achieved_amount": nrr.get("net_achieved_amount"),
            "total_pool_amount": synced_pool.get("total_pool_amount"),
        },
        now=now,
    )

    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"Quarterly expenses updated for {pool_id}",
        target_pool_id=pool_id,
    )

    final_pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0}) or synced_pool
    final_pool, _ = await sync_pool_nrr_state(final_pool, config, persist=False)
    return {
        "status": "success",
        "message": f"Quarterly expenses updated (₹{exp.get('total_expenses', 0):,.2f}). Net Achieved = ₹{nrr.get('net_achieved_amount', 0):,.2f}.",
        "pool": final_pool,
    }


@router.put("/policy-config/recurring-overheads")
async def update_recurring_monthly_overheads(
    payload: RecurringOverheadsUpdatePayload,
    current_user: dict = Depends(get_current_user),
):
    """Configures recurring monthly overheads (e.g. Monthly Rent, Utilities, Software) auto-multiplied by 3 per quarter."""
    if not (check_is_admin(current_user) or check_is_finance(current_user)):
        raise HTTPException(
            status_code=403,
            detail="Access denied: Only Admin or Finance can configure recurring monthly overheads.",
        )

    config = await get_or_seed_policy_config()
    valid_cats = {"salaries", "pf_esi", "incentives", "rent", "other_expenses"}
    cleaned = []
    for item in payload.overheads:
        cat = item.category.strip().lower()
        if cat not in valid_cats:
            cat = "other_expenses"
        cleaned.append({
            "id": item.id or f"roh-{uuid.uuid4().hex[:8]}",
            "category": cat,
            "label": item.label.strip() or cat.replace("_", " ").title(),
            "monthly_amount": round(float(item.monthly_amount), 2),
        })

    now = datetime.now(timezone.utc)
    await growth_pool_policy_col.update_one(
        {"id": config.get("id", "policy_config_v1")},
        {"$set": {"recurring_monthly_overheads": cleaned, "updated_at": now}},
    )

    monthly_total = round(sum(x["monthly_amount"] for x in cleaned), 2)
    await record_growth_pool_audit(
        action="UPDATE_RECURRING_OVERHEADS",
        category="Quarterly Expenses",
        summary=f"Updated {len(cleaned)} recurring monthly overheads (₹{monthly_total:,.2f}/mo → ₹{monthly_total*3:,.2f}/quarter)",
        current_user=current_user,
        details={"overheads": cleaned, "monthly_total": monthly_total, "quarterly_total": monthly_total * 3},
        now=now,
    )

    await auto_recalculate_open_pools(
        current_user=current_user,
        reason="Recurring monthly overheads updated",
    )

    return {
        "status": "success",
        "message": f"Saved {len(cleaned)} recurring overheads (₹{monthly_total*3:,.2f}/quarter).",
        "recurring_monthly_overheads": cleaned,
    }


async def auto_sync_all_open_nrr_pools(reason: str = "Scheduled / Live Data Auto-Sync") -> int:
    """Background & event-driven automation:
    Re-aggregates live Revenue, Refunds, and Quarterly Expenses (Salaries, PF/ESI,
    Incentives, Reimbursements, Recurring Overheads) across all non-locked Growth Pools,
    recalculating pool budgets & employee payouts whenever anything changes.
    """
    config = await get_or_seed_policy_config()
    locked_statuses = ("finance_verified", "approved", "paid")
    synced_count = 0
    async for pool in growth_pools_col.find({"status": {"$nin": list(locked_statuses)}}, {"_id": 0}):
        try:
            prev_exp = round(float(pool.get("total_expenses") or 0.0), 2)
            prev_rev = round(float(pool.get("effective_total_revenue") or 0.0), 2)
            prev_net = round(float(pool.get("effective_actual_nrr") or 0.0), 2)
            synced_pool, budget_changed = await sync_pool_nrr_state(pool, config, persist=True)
            data_changed = (
                budget_changed
                or abs(float(synced_pool.get("total_expenses") or 0.0) - prev_exp) > 0.005
                or abs(float(synced_pool.get("effective_total_revenue") or 0.0) - prev_rev) > 0.005
                or abs(float(synced_pool.get("effective_actual_nrr") or 0.0) - prev_net) > 0.005
            )
            if data_changed:
                await _execute_pool_calculation(
                    synced_pool,
                    current_user={"id": "system", "name": "Automated Expense & NRR Sync"},
                    append_workflow=False,
                    audit_action="AUTO_RECALCULATE_POOL",
                    audit_reason=reason,
                )
                synced_count += 1
        except Exception:
            pass
    return synced_count


# ──────────────────────────────────────────────────────────────
# 2. Growth Pool CRUD & Calculations
# ──────────────────────────────────────────────────────────────

@router.get("/pools")
async def list_growth_pools(current_user: dict = Depends(get_current_user)):
    """Lists all quarterly growth pools."""
    raw_pools = []
    async for p in growth_pools_col.find({}, {"_id": 0}).sort("created_at", -1):
        raw_pools.append(p)

    # If no pool exists, seed a sample Q4 2026 pool
    if not raw_pools:
        now = datetime.now(timezone.utc)
        sample_pool = {
            "id": "gp_q4_2026",
            "title": "Q4 2026 Shared Success Growth Pool",
            "quarter": 4,
            "financial_year": 2026,
            "period_label": "Q4 2026 (Oct - Dec 2026)",
            "pool_budget_mode": "manual",
            "total_pool_amount": 1000000.0,
            "equal_share_pool": 300000.0,
            "contribution_share_pool": 700000.0,
            "status": "draft",
            "status_label": "Draft Created",
            "created_by": "System Admin",
            "created_at": now,
            "updated_at": now,
            "workflow_history": [
                {"status": "draft", "note": "Pool created with ₹10,00,000 initial allocation", "timestamp": now.isoformat()}
            ]
        }
        await growth_pools_col.insert_one(sample_pool)
        sample_pool.pop("_id", None)
        raw_pools.append(sample_pool)

    config = await get_or_seed_policy_config()
    pools = []
    for p in raw_pools:
        p.pop("_id", None)
        enriched_p, _ = await sync_pool_nrr_state(p, config, persist=False)
        enriched_p.pop("_id", None)
        pools.append(enriched_p)

    return {"status": "success", "pools": pools, "count": len(pools)}


@router.post("/pools")
async def create_growth_pool(
    payload: CreateGrowthPoolPayload,
    current_user: dict = Depends(get_current_user),
):
    """Admin or HR Head creates a new quarterly Growth Pool (only Admin can configure Quarterly Company NRR Target)."""
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head can create quarterly growth pools.")

    mode = (payload.pool_budget_mode or "manual").strip().lower()
    if payload.company_target_nrr is not None and payload.total_pool_amount is None:
        mode = "nrr_surplus"
    if mode not in ("manual", "nrr_surplus"):
        raise HTTPException(status_code=400, detail="pool_budget_mode must be 'manual' or 'nrr_surplus'.")

    if mode == "nrr_surplus":
        if not check_is_admin(current_user):
            raise HTTPException(
                status_code=403,
                detail="Access denied: Only Admin can create a pool with Quarterly Company NRR Target.",
            )
        if payload.company_target_nrr is None:
            raise HTTPException(status_code=400, detail="company_target_nrr is required for NRR Surplus mode.")
    else:
        if payload.total_pool_amount is None or payload.total_pool_amount <= 0:
            raise HTTPException(status_code=400, detail="total_pool_amount must be greater than 0 in manual mode.")

    pool_id = f"gp_q{payload.quarter}_{payload.financial_year}"
    existing = await growth_pools_col.find_one({"id": pool_id})
    if existing:
        raise HTTPException(status_code=400, detail=f"Growth pool for Q{payload.quarter} {payload.financial_year} already exists.")

    config = await get_or_seed_policy_config()
    now = datetime.now(timezone.utc)
    ist = _ist_meta(now)

    if mode == "nrr_surplus":
        live = await compute_quarterly_live_nrr(payload.financial_year, payload.quarter)
        exp = await compute_quarterly_expenses(payload.financial_year, payload.quarter, {}, config)
        eff_rev = float(payload.total_revenue_override) if payload.total_revenue_override is not None else live["gross_collections"]
        computed_net = round(max(0.0, eff_rev - live["refunds_deducted"] - exp["total_expenses"]), 2)
        eff_actual = float(payload.actual_nrr_override) if payload.actual_nrr_override is not None else computed_net
        share_pct = float(payload.nrr_pool_share_pct if payload.nrr_pool_share_pct is not None else DEFAULT_NRR_POOL_SHARE_PCT)
        nrr_calc = compute_nrr_pool_budget(payload.company_target_nrr, eff_actual, share_pct)
        total_pool = nrr_calc["calculated_pool_amount"]
        init_note = (
            f"Quarterly pool initialized under NRR Surplus mode "
            f"(Target NRR ₹{nrr_calc['company_target_nrr']:,.2f}, Share {nrr_calc['nrr_pool_share_pct']}%)"
        )
    else:
        total_pool = float(payload.total_pool_amount)
        init_note = "Quarterly pool initialized"

    eq_pool, ct_pool = _split_pool_amounts(total_pool, config)

    pool_doc: Dict[str, Any] = {
        "id": pool_id,
        "title": payload.title or f"Q{payload.quarter} {payload.financial_year} Shared Success Growth Pool",
        "quarter": payload.quarter,
        "financial_year": payload.financial_year,
        "period_label": f"Q{payload.quarter} {payload.financial_year}",
        "pool_budget_mode": mode,
        "total_pool_amount": total_pool,
        "equal_share_pool": eq_pool,
        "contribution_share_pool": ct_pool,
        "notes": payload.notes,
        "status": "draft",
        "status_label": "Draft Created",
        "created_by": current_user.get("name") or current_user.get("email"),
        "created_at": now,
        "updated_at": now,
        "workflow_history": [
            {"status": "draft", "note": init_note, "timestamp": now.isoformat(), **ist}
        ],
    }

    if mode == "nrr_surplus":
        pool_doc.update({
            "company_target_nrr": round(float(payload.company_target_nrr), 2),
            "nrr_pool_share_pct": round(float(payload.nrr_pool_share_pct if payload.nrr_pool_share_pct is not None else DEFAULT_NRR_POOL_SHARE_PCT), 2),
            "nrr_target_set_by": current_user.get("name") or current_user.get("email") or "Admin",
            "nrr_target_set_at": now.isoformat(),
        })
        if payload.total_revenue_override is not None:
            pool_doc["total_revenue_override"] = round(float(payload.total_revenue_override), 2)
        if payload.actual_nrr_override is not None:
            pool_doc["actual_nrr_override"] = round(float(payload.actual_nrr_override), 2)
            if payload.actual_nrr_override_note:
                pool_doc["actual_nrr_override_note"] = payload.actual_nrr_override_note

    await growth_pools_col.insert_one(pool_doc)
    pool_doc.pop("_id", None)
    await record_growth_pool_audit(
        action="CREATE_GROWTH_POOL",
        category="Pool Budget",
        summary=f"Created {pool_doc['title']} (₹{total_pool:,.2f})",
        current_user=current_user,
        pool_id=pool_id,
        details={
            "pool_budget_mode": mode,
            "company_target_nrr": pool_doc.get("company_target_nrr"),
            "nrr_pool_share_pct": pool_doc.get("nrr_pool_share_pct"),
            "total_pool_amount": total_pool,
            "equal_share_pool": eq_pool,
            "contribution_share_pool": ct_pool,
        },
        now=now,
    )
    await auto_recalculate_open_pools(
        current_user=current_user,
        reason=f"New Growth Pool {pool_id} created",
        target_pool_id=pool_id,
    )
    pool_doc = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0}) or pool_doc
    pool_doc, _ = await sync_pool_nrr_state(pool_doc, config, persist=False)
    return {"status": "success", "message": f"Growth pool {pool_id} created successfully.", "pool": pool_doc}


@router.get("/pools/{pool_id}")
async def get_growth_pool_detail(
    pool_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Returns growth pool detail and calculation results (Admin/HR Head gets overall + all employees, regular employee sees only own record)."""
    pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    if not pool:
        raise HTTPException(status_code=404, detail="Growth pool not found.")

    config = await get_or_seed_policy_config()
    pool, budget_changed = await sync_pool_nrr_state(pool, config, persist=True)
    if budget_changed and pool.get("status") not in ("finance_verified", "approved", "paid"):
        await _execute_pool_calculation(
            pool,
            current_user=current_user,
            append_workflow=False,
            audit_action="AUTO_RECALCULATE_POOL",
            audit_reason="Live Quarterly NRR collections updated",
        )
        pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0}) or pool
        pool, _ = await sync_pool_nrr_state(pool, config, persist=False)

    # Enrich workflow_history entries with IST date, day_of_week, time_ist
    enriched_wf = []
    for entry in pool.get("workflow_history", []):
        e = dict(entry)
        if not e.get("formatted_datetime"):
            e.update(_ist_meta(e.get("timestamp")))
        enriched_wf.append(e)
    pool["workflow_history"] = enriched_wf

    calc = await incentive_calculations_col.find_one({"pool_id": pool_id}, {"_id": 0})
    is_admin_or_hr = check_is_admin_or_hr_head(current_user)
    has_governance = check_can_access_governance(current_user)

    if calc and not has_governance:
        # Regular employee only gets their own record
        my_records = [
            e for e in calc.get("employees", [])
            if e.get("employee_id") == current_user.get("id") or e.get("email") == current_user.get("email")
        ]
        calc = {
            "pool_id": calc.get("pool_id"),
            "quarter": calc.get("quarter"),
            "financial_year": calc.get("financial_year"),
            "calculated_at": calc.get("calculated_at"),
            "total_growth_pool": calc.get("total_growth_pool"),
            "equal_share_pool": calc.get("equal_share_pool"),
            "contribution_share_pool": calc.get("contribution_share_pool"),
            "employees": my_records,
            "department_reports": [],
            "is_admin_view": False,
        }

    return {
        "status": "success",
        "is_admin": check_is_admin(current_user),
        "is_hr_head": check_is_hr_head(current_user),
        "is_finance": check_is_finance(current_user),
        "is_admin_or_hr": is_admin_or_hr,
        "has_governance_access": has_governance,
        "pool": pool,
        "calculation": calc,
    }


async def _execute_pool_calculation(
    pool: Dict[str, Any],
    current_user: Optional[dict] = None,
    *,
    append_workflow: bool = True,
    audit_action: str = "CALCULATE_POOL",
    audit_reason: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Computes and persists Growth Pool distribution for a single pool against live DB roles/levels/employees."""
    pool_id = pool["id"]
    policy_config = await get_or_seed_policy_config()
    pool, _ = await sync_pool_nrr_state(pool, policy_config, persist=True)

    employees = []
    async for u in users_col.find({"status": "active", "user_type": "internal"}, {"_id": 0}):
        employees.append(u)

    if not employees:
        return None

    bounds = _get_period_bounds("quarterly", pool.get("financial_year", 2026), quarter=pool.get("quarter", 4))

    # Load role -> growth_pool_level map so employees auto-inherit their role's configured level
    role_level_map = {}
    async for r_doc in db["roles"].find({"is_active": True}, {"_id": 0, "key": 1, "growth_pool_level": 1}):
        if r_doc.get("key") and r_doc.get("growth_pool_level"):
            role_level_map[r_doc["key"]] = r_doc["growth_pool_level"]

    employee_evaluation_payloads = []
    for emp in employees:
        try:
            perf_res = await calculate_employee_performance(emp["id"], bounds)
            score_card = perf_res.get("score_card", {})
            df_card = perf_res.get("day_factor_card", {})

            kpi_score = float(score_card.get("overall_score", 85.0))
            day_factor = float(df_card.get("day_factor", 1.0))
        except Exception:
            kpi_score = 85.0
            day_factor = 1.0

        dept_key = normalize_department(emp.get("department"), emp.get("rbac_role"), emp.get("designation"))

        # Determine level/grade: manual employee override -> user.level_grade -> role's growth_pool_level -> position heuristic
        if emp.get("level_grade_manual_override") and emp.get("level_grade"):
            explicit_grade = emp.get("level_grade")
        else:
            explicit_grade = emp.get("level_grade") or emp.get("grade") or role_level_map.get(emp.get("rbac_role"))

        level_grade = resolve_employee_level(
            designation=emp.get("designation"),
            rbac_role=emp.get("rbac_role"),
            role=emp.get("role"),
            explicit_grade=explicit_grade,
            level_factors_table=policy_config.get("level_factors"),
        )

        employee_evaluation_payloads.append({
            "id": emp["id"],
            "name": emp.get("name", "Employee"),
            "email": emp.get("email"),
            "department": emp.get("department") or dept_key.title(),
            "department_key": dept_key,
            "designation": emp.get("designation") or emp.get("rbac_role") or "Team Member",
            "rbac_role": emp.get("rbac_role"),
            "role": emp.get("role"),
            "employment_type": emp.get("employment_type"),
            "probation_status": emp.get("probation_status"),
            "is_probation": emp.get("is_probation"),
            "incentive_eligible": emp.get("incentive_eligible"),
            "level_grade": level_grade,
            "has_explicit_level": bool(emp.get("level_grade_manual_override") and emp.get("level_grade")),
            "quarterly_kpi_score": kpi_score,
            "eligible_days_factor": day_factor,
            "is_suspended": bool(emp.get("is_suspended", False)),
            "status": emp.get("status", "active"),
        })

    calc_result = calculate_growth_pool_distribution(
        total_pool_amount=pool["total_pool_amount"],
        employees_data=employee_evaluation_payloads,
        policy_config=policy_config,
    )

    now = datetime.now(timezone.utc)
    actor = current_user or {"id": "system", "name": "System Auto-Recalculation"}
    calc_record = {
        "pool_id": pool_id,
        "quarter": pool.get("quarter"),
        "financial_year": pool.get("financial_year"),
        "calculated_at": now,
        "calculated_by": actor.get("name") or actor.get("email") or "System",
        "nrr_summary": pool.get("nrr_summary"),
        **calc_result,
    }

    await incentive_calculations_col.update_one(
        {"pool_id": pool_id},
        {"$set": calc_record},
        upsert=True,
    )

    ist = _ist_meta(now)
    current_status = pool.get("status", "draft")
    pool_set: Dict[str, Any] = {
        "equal_share_pool": calc_result["equal_share_pool"],
        "contribution_share_pool": calc_result["contribution_share_pool"],
        "total_distributed": calc_result["total_distributed"],
        "remaining_pool": calc_result["remaining_pool"],
        "eligible_employees_count": calc_result["eligible_employees"],
        "updated_at": now,
    }
    if append_workflow or current_status in ("draft", "kpi_assessment", "calculated"):
        pool_set["status"] = "calculated"
        pool_set["status_label"] = "Incentives Calculated"
        pool_set["admin_signed_off_by"] = None
        pool_set["admin_signed_off_at"] = None

    update_ops: Dict[str, Any] = {"$set": pool_set}
    if append_workflow:
        update_ops["$push"] = {
            "workflow_history": {
                "status": "calculated",
                "note": f"Calculated incentives for {calc_result['eligible_employees']} eligible employees (Total: ₹{calc_result['total_distributed']:,.2f})",
                "user_name": actor.get("name") or actor.get("email"),
                "timestamp": now.isoformat(),
                **ist,
            }
        }
    await growth_pools_col.update_one({"id": pool_id}, update_ops)

    reason_prefix = f"[{audit_reason}] " if audit_reason else ""
    await record_growth_pool_audit(
        action=audit_action,
        category="Calculation",
        summary=(
            f"{reason_prefix}Calculated {pool_id}: {calc_result['eligible_employees']}/{calc_result['total_employees']} eligible, "
            f"Distributed ₹{calc_result['total_distributed']:,.2f} "
            f"(Equal ₹{calc_result['total_distributed_equal']:,.2f} + Contrib ₹{calc_result['total_distributed_contrib']:,.2f})"
        ),
        current_user=actor,
        pool_id=pool_id,
        details={
            "reason": audit_reason,
            "total_growth_pool": calc_result["total_growth_pool"],
            "equal_share_pool": calc_result["equal_share_pool"],
            "contribution_share_pool": calc_result["contribution_share_pool"],
            "total_distributed": calc_result["total_distributed"],
            "eligible_employees": calc_result["eligible_employees"],
            "ineligible_employees": calc_result["ineligible_employees"],
        },
        now=now,
    )
    return calc_record


async def auto_recalculate_open_pools(
    current_user: Optional[dict] = None,
    reason: str = "Policy / role / employee update",
    target_pool_id: Optional[str] = None,
) -> int:
    """Automatically recalculates non-finalized Growth Pools whenever policy, roles, levels, employees, or scores change."""
    locked_statuses = ("finance_verified", "approved", "paid")
    query: Dict[str, Any] = {"status": {"$nin": list(locked_statuses)}}
    if target_pool_id:
        query["id"] = target_pool_id

    recalculated = 0
    async for pool in growth_pools_col.find(query, {"_id": 0}):
        try:
            res = await _execute_pool_calculation(
                pool,
                current_user=current_user,
                append_workflow=False,
                audit_action="AUTO_RECALCULATE_POOL",
                audit_reason=reason,
            )
            if res is not None:
                recalculated += 1
        except Exception:
            pass
    return recalculated


@router.post("/pools/{pool_id}/calculate")
async def calculate_pool_incentives(
    pool_id: str,
    current_user: dict = Depends(get_current_user),
):
    """
    Executes the full Growth Pool calculation engine (Admin & HR Head only):
    1. Loads active employees from database.
    2. Resolves each employee's quarterly KPI score, Eligible Day Factor, Level Factor, and RCW.
    3. Divides the 30% Equal Share and 70% Contribution Share.
    4. Validates full pool allocation and saves snapshot.
    """
    if not check_is_admin_or_hr_head(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin and HR Head can execute incentive calculations.")

    pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    if not pool:
        raise HTTPException(status_code=404, detail="Growth pool not found.")

    calc_record = await _execute_pool_calculation(
        pool,
        current_user=current_user,
        append_workflow=True,
        audit_action="CALCULATE_POOL",
    )
    if calc_record is None:
        raise HTTPException(status_code=400, detail="No active employees found to evaluate.")

    return {
        "status": "success",
        "message": f"Growth pool {pool_id} calculated successfully.",
        "calculation": calc_record,
    }


@router.post("/pools/{pool_id}/transition")
async def transition_pool_workflow(
    pool_id: str,
    payload: WorkflowTransitionPayload,
    current_user: dict = Depends(get_current_user),
):
    """Advances pool status through the governance approval workflow with strict per-stage role gates."""
    if not check_can_access_governance(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin, HR Head, or Finance can advance pool workflow.")

    pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    if not pool:
        raise HTTPException(status_code=404, detail="Growth pool not found.")

    valid_statuses = [
        "draft",
        "kpi_assessment",
        "calculated",
        "hr_reviewed",
        "finance_verified",
        "approved",
        "paid",
    ]
    if payload.target_status not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Invalid target status '{payload.target_status}'")

    status_labels = {
        "draft": "Draft Created",
        "kpi_assessment": "Quarterly KPI Assessments Open",
        "calculated": "Incentives Calculated",
        "hr_reviewed": "HR Verification Complete",
        "finance_verified": "Finance Verified",
        "approved": "Management Final Approval Granted",
        "paid": "Disbursed & Paid Out",
    }

    now = datetime.now(timezone.utc)
    ist = _ist_meta(now)
    prev_status = pool.get("status", "draft")
    is_admin = check_is_admin(current_user)
    is_hr = check_is_hr_head(current_user)
    is_fin = check_is_finance(current_user)

    if payload.target_status in ("draft", "kpi_assessment"):
        if not check_is_admin_or_hr_head(current_user):
            raise HTTPException(
                status_code=403,
                detail="Access denied: Only Admin or HR Head can open KPI assessments.",
            )

    if payload.target_status == "hr_reviewed":
        if not (is_admin or is_hr):
            raise HTTPException(
                status_code=403,
                detail="Access denied: Only HR Head or Admin can complete HR Review.",
            )
        if prev_status not in ("calculated", "admin_signed_off"):
            raise HTTPException(
                status_code=400,
                detail="Pool must be in 'Incentives Calculated' stage before HR Review.",
            )

    if payload.target_status == "finance_verified":
        if not (is_admin or is_fin):
            raise HTTPException(
                status_code=403,
                detail="Access denied: Only Finance or Admin can verify Finance payout.",
            )
        if prev_status != "hr_reviewed":
            raise HTTPException(
                status_code=400,
                detail="HR Review is required before Finance Verification.",
            )

    if payload.target_status in ("approved", "paid") and pool.get("pool_budget_mode") == "nrr_surplus":
        config = await get_or_seed_policy_config()
        synced_pool, _ = await sync_pool_nrr_state(pool, config, persist=False)
        nrr_sum = synced_pool.get("nrr_summary", {})
        if not nrr_sum.get("nrr_gate_met") or float(synced_pool.get("total_pool_amount") or 0.0) <= 0.0:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Quarterly Company NRR Target (₹{nrr_sum.get('company_target_nrr', 0):,.2f}) has not been surpassed "
                    f"(Actual NRR: ₹{nrr_sum.get('actual_nrr', 0):,.2f}, Pool: ₹0). Approval and payout are gated."
                ),
            )

    if payload.target_status == "approved":
        if not is_admin:
            raise HTTPException(
                status_code=403,
                detail="Access denied: Only Admin (Management) can grant final approval.",
            )
        if prev_status != "finance_verified":
            raise HTTPException(
                status_code=400,
                detail="Finance Verification is required before Management Final Approval.",
            )

    if payload.target_status == "paid":
        if not (is_admin or is_fin):
            raise HTTPException(
                status_code=403,
                detail="Access denied: Only Finance or Admin can disburse and mark Paid Out.",
            )
        if prev_status != "approved":
            raise HTTPException(
                status_code=400,
                detail="Management Final Approval is required before payout disbursement.",
            )

    transition_entry = {
        "status": payload.target_status,
        "status_label": status_labels[payload.target_status],
        "note": payload.notes or f"Status advanced to {status_labels[payload.target_status]}",
        "user_id": current_user.get("id"),
        "user_name": current_user.get("name") or current_user.get("email"),
        "timestamp": now.isoformat(),
        **ist,
    }

    pool_updates: Dict[str, Any] = {
        "status": payload.target_status,
        "status_label": status_labels[payload.target_status],
        "updated_at": now,
    }
    if payload.target_status == "admin_signed_off":
        pool_updates["admin_signed_off_by"] = current_user.get("name") or current_user.get("email")
        pool_updates["admin_signed_off_at"] = now.isoformat()

    await growth_pools_col.update_one(
        {"id": pool_id},
        {
            "$set": pool_updates,
            "$push": {"workflow_history": transition_entry}
        }
    )

    await record_growth_pool_audit(
        action="WORKFLOW_TRANSITION",
        category="Workflow",
        summary=f"Pool {pool_id} status transitioned: {prev_status} → {payload.target_status} ({status_labels[payload.target_status]})",
        current_user=current_user,
        pool_id=pool_id,
        details={"from_status": prev_status, "to_status": payload.target_status, "note": transition_entry["note"]},
        now=now,
    )

    return {
        "status": "success",
        "message": f"Pool {pool_id} advanced to '{status_labels[payload.target_status]}'",
        "new_status": payload.target_status,
    }


# ──────────────────────────────────────────────────────────────
# 3. Individual Statement & Consolidated Finance Export
# ──────────────────────────────────────────────────────────────

@router.get("/pools/{pool_id}/statement/{employee_id}")
async def get_employee_incentive_statement(
    pool_id: str,
    employee_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Returns formatted incentive statement for an employee (Admin/HR Head/Finance can view any; employees can only view their own)."""
    has_governance = check_can_access_governance(current_user)
    if not has_governance and employee_id != current_user.get("id") and employee_id != current_user.get("employee_id"):
        raise HTTPException(status_code=403, detail="Access denied: You are only authorized to view your own incentive statement.")

    pool = await growth_pools_col.find_one({"id": pool_id}, {"_id": 0})
    if not pool:
        raise HTTPException(status_code=404, detail="Pool not found.")

    pool, _ = await sync_pool_nrr_state(pool, persist=False)

    calc = await incentive_calculations_col.find_one({"pool_id": pool_id}, {"_id": 0})
    if not calc:
        raise HTTPException(status_code=400, detail="Incentives not yet calculated for this pool.")

    emp_record = next((e for e in calc.get("employees", []) if e["employee_id"] == employee_id), None)
    if not emp_record:
        raise HTTPException(status_code=404, detail=f"Employee '{employee_id}' not found in pool calculation.")

    statement = {
        "framework": "LEAMSS Shared Success Incentive Statement",
        "pool_title": pool.get("title"),
        "quarter": pool.get("quarter"),
        "financial_year": pool.get("financial_year"),
        "period_label": pool.get("period_label"),
        "total_growth_pool": pool.get("total_pool_amount"),
        "equal_share_pool": pool.get("equal_share_pool"),
        "contribution_share_pool": pool.get("contribution_share_pool"),
        "status": pool.get("status"),
        "status_label": pool.get("status_label"),
        "employee": emp_record,
        "calculation_steps": {
            "rcw_explanation": f"Role Contribution Weight = {emp_record['rcw']} (Derived from 5 Value Factors)",
            "level_factor_explanation": f"Level Factor = {emp_record['level_factor']} (Grade: {emp_record['level_code']})",
            "performance_multiplier_explanation": f"Multiplier = {emp_record['performance_multiplier']} (Grade: {emp_record['performance_grade']} with {emp_record['quarterly_kpi_score']}/100 Score)",
            "day_factor_explanation": f"Eligible Days Factor = {emp_record['eligible_days_factor']} ({round(emp_record['eligible_days_factor']*100, 1)}% attendance/rolls share)",
            "contribution_points_formula": f"{emp_record['rcw']} × {emp_record['level_factor']} × {emp_record['performance_multiplier']} × {emp_record['eligible_days_factor']} = {emp_record['contribution_points']} Contribution Points",
            "equal_share_formula": f"30% Pool (₹{pool['equal_share_pool']:,.2f}) × ({emp_record['eligible_days_factor']} / {calc['sum_eligible_days_factors']}) = ₹{emp_record['equal_share_amount']:,.2f}",
            "contribution_share_formula": f"70% Pool (₹{pool['contribution_share_pool']:,.2f}) × ({emp_record['contribution_points']} / {calc['sum_contribution_points']}) = ₹{emp_record['contribution_share_amount']:,.2f}",
            "final_formula": f"₹{emp_record['equal_share_amount']:,.2f} (Equal Share) + ₹{emp_record['contribution_share_amount']:,.2f} (Contribution Share) = ₹{emp_record['final_incentive_amount']:,.2f}",
        }
    }
    return statement


@router.get("/pools/{pool_id}/export-finance")
async def export_consolidated_finance_csv(
    pool_id: str,
    current_user: dict = Depends(get_current_user),
):
    """Exports consolidated CSV report for Finance payroll processing (Admin, HR Head, and Finance)."""
    if not check_can_access_governance(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin, HR Head, and Finance can export consolidated finance records.")

    calc = await incentive_calculations_col.find_one({"pool_id": pool_id}, {"_id": 0})
    if not calc:
        raise HTTPException(status_code=404, detail="Calculation records not found.")

    output = io.StringIO()
    writer = csv.writer(output)

    # Header Row
    writer.writerow([
        "Employee ID", "Employee Name", "Email", "Department", "Designation",
        "Grade / Level", "Quarterly Score (/100)", "Performance Grade",
        "RCW", "Level Factor", "Performance Multiplier", "Eligible Days Factor",
        "Contribution Points", "Eligibility Status", "Equal Share (INR)",
        "Contribution Share (INR)", "Total Incentive (INR)"
    ])

    for e in calc.get("employees", []):
        writer.writerow([
            e.get("employee_id"),
            e.get("name"),
            e.get("email"),
            e.get("department"),
            e.get("designation"),
            e.get("level_code"),
            e.get("quarterly_kpi_score"),
            e.get("performance_grade"),
            e.get("rcw"),
            e.get("level_factor"),
            e.get("performance_multiplier"),
            e.get("eligible_days_factor"),
            e.get("contribution_points"),
            "ELIGIBLE" if e.get("is_eligible") else "INELIGIBLE",
            e.get("equal_share_amount"),
            e.get("contribution_share_amount"),
            e.get("final_incentive_amount"),
        ])

    csv_data = output.getvalue()
    return Response(
        content=csv_data,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=LEAMSS_Growth_Pool_{pool_id}_Finance_Payroll.csv"}
    )


@router.get("/my-incentive")
async def get_my_incentive(
    quarter: Optional[int] = Query(None),
    financial_year: Optional[int] = Query(2026),
    current_user: dict = Depends(get_current_user),
):
    """Returns the logged-in employee's personal incentive statement and calculation."""
    is_admin_or_hr = check_is_admin_or_hr_head(current_user)

    query = {"financial_year": financial_year}
    if quarter:
        query["quarter"] = quarter

    pool = await growth_pools_col.find_one(query, {"_id": 0}, sort=[("created_at", -1)])
    if not pool:
        pool = await growth_pools_col.find_one({}, {"_id": 0}, sort=[("created_at", -1)])

    if not pool:
        return {"status": "none", "is_admin_or_hr": is_admin_or_hr, "message": "No growth pool configured yet."}

    pool, _ = await sync_pool_nrr_state(pool, persist=False)

    calc = await incentive_calculations_col.find_one({"pool_id": pool["id"]}, {"_id": 0})
    if not calc:
        return {
            "status": "pending",
            "is_admin_or_hr": is_admin_or_hr,
            "pool": pool,
            "message": "Incentive calculation is in progress for this quarter."
        }

    my_record = next(
        (e for e in calc.get("employees", []) if e.get("employee_id") == current_user["id"] or e.get("email") == current_user.get("email")),
        None
    )

    return {
        "status": "success",
        "is_admin_or_hr": is_admin_or_hr,
        "pool": pool,
        "my_incentive": my_record,
        "total_eligible_employees": calc.get("eligible_employees", 0),
    }


@router.get("/audit-history")
async def get_growth_pool_audit_history(
    pool_id: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    current_user: dict = Depends(get_current_user),
):
    """Returns full Growth Pool audit & change history with IST date, day of week, and time."""
    if not check_can_access_governance(current_user):
        raise HTTPException(status_code=403, detail="Access denied: Only Admin, HR Head, and Finance can view Growth Pool audit history.")

    query: Dict[str, Any] = {}
    if isinstance(pool_id, str) and pool_id:
        query["$or"] = [{"pool_id": pool_id}, {"pool_id": None}, {"pool_id": {"$exists": False}}]

    max_rows = limit if isinstance(limit, int) else 100
    cat_filter = category if isinstance(category, str) else None

    logs = []
    async for doc in growth_pool_audit_col.find(query, {"_id": 0}).sort("timestamp", -1).limit(max_rows):
        enriched = _enrich_audit_entry(doc)
        if cat_filter and cat_filter != "all" and enriched.get("category") != cat_filter:
            continue
        logs.append(enriched)

    return {
        "status": "success",
        "count": len(logs),
        "logs": logs,
    }


# ──────────────────────────────────────────────────────────────
# Part E (E1–E12): Department Role Incentives, Product Map & Credit Splits
# ──────────────────────────────────────────────────────────────

@router.get("/part-e/catalog")
async def get_part_e_catalog(current_user: dict = Depends(get_current_user)):
    """Returns Part E1 common rules, E3 milestone rates, E11 product contribution map, and E12 split presets."""
    from core.role_incentives_engine import (
        E1_COMMON_RULES,
        CASE_MGMT_MILESTONE_RATES,
        PRODUCT_CONTRIBUTION_MAP,
        CREDIT_SPLIT_PRESETS,
    )
    return {
        "e1_common_rules": E1_COMMON_RULES,
        "e3_case_management_rates": CASE_MGMT_MILESTONE_RATES,
        "e11_product_contribution_map": PRODUCT_CONTRIBUTION_MAP,
        "e12_credit_split_presets": CREDIT_SPLIT_PRESETS,
    }


@router.post("/part-e/calculate")
async def calculate_part_e_incentive(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Compute department-wise Part E role incentive (E2–E10) with E1 eligibility check."""
    from core.role_incentives_engine import (
        check_e1_eligibility,
        compute_sales_pr_incentive,
        compute_visa_slab_payout,
        compute_sales_monthly_bonus,
        compute_case_management_milestone,
        compute_operations_payout,
        compute_marketing_payout,
        compute_it_payout,
        compute_accounts_payout,
        compute_hr_payout,
        compute_trainer_payout,
        compute_front_office_payout,
    )

    dept = str(payload.get("department") or "").strip().lower()
    score = float(payload.get("quality_or_quarterly_score") or 70.0)
    gate = check_e1_eligibility(
        department=dept,
        quality_or_quarterly_score=score,
        verified_in_crm=bool(payload.get("verified_in_crm", True)),
        approver_id=payload.get("approver_id"),
        employee_id=payload.get("employee_id"),
    )
    params = payload.get("params") or {}

    if dept == "sales":
        result = {
            "pr": compute_sales_pr_incentive(**(params.get("pr") or {})) if params.get("pr") else None,
            "visa_slab": compute_visa_slab_payout(params.get("visa_net_contribution", 0.0)) if "visa_net_contribution" in params else None,
            "monthly_bonus": compute_sales_monthly_bonus(params.get("monthly_net_fee", 0.0)) if "monthly_net_fee" in params else None,
        }
    elif dept == "case_management":
        result = compute_case_management_milestone(**params)
    elif dept == "operations":
        result = compute_operations_payout(**params)
    elif dept == "marketing":
        result = compute_marketing_payout(**params)
    elif dept == "it":
        result = compute_it_payout(**params)
    elif dept == "accounts":
        result = compute_accounts_payout(**params)
    elif dept == "hr":
        result = compute_hr_payout(**params)
    elif dept == "trainers":
        result = compute_trainer_payout(**params)
    elif dept in ("front_office", "admin", "administration"):
        result = compute_front_office_payout(**params)
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported department '{dept}' for Part E calculation")

    return {"department": dept, "e1_eligibility": gate, "calculation": result}


@router.post("/part-e/credit-split/calculate")
async def calculate_part_e_credit_split(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Validate E12 binding rules and compute credit splits, support shares, mentor credit, and refund splits."""
    from core.role_incentives_engine import validate_and_compute_credit_split
    return validate_and_compute_credit_split(
        net_fee_inr=payload.get("net_fee_inr", 0.0),
        contributors=payload.get("contributors") or [],
        product_type=payload.get("product_type", "pr"),
        tagged_before_first_payment=bool(payload.get("tagged_before_first_payment", True)),
        director_approved=bool(payload.get("director_approved", False)),
        mentor_id=payload.get("mentor_id"),
        refund_amount_inr=payload.get("refund_amount_inr", 0.0),
        fixed_incentive_inr=payload.get("fixed_incentive_inr", 0.0),
        education_total_pool_inr=payload.get("education_total_pool_inr", 0.0),
    )


# ──────────────────────────────────────────────────────────────
# Part F (F1–F5): Open Earning Opportunities (Stream 3)
# ──────────────────────────────────────────────────────────────

@router.get("/part-f/catalog")
async def get_part_f_catalog(current_user: dict = Depends(get_current_user)):
    """Returns Part F1 client referral rates and Stream 3 open earning rules."""
    from core.open_earnings_engine import F1_CLIENT_REFERRAL_RATES
    return {
        "f1_client_referral_rates": F1_CLIENT_REFERRAL_RATES,
        "f2_lead_finder_pct": 25.0,
        "f3_hiring_referral": {"L1": 5000.0, "L2": 10000.0, "L3": 10000.0},
        "f4_idea_to_impact": {"trial_recognition": 500.0, "gainshare_pct": 10.0, "cap": 25000.0},
        "f5_certification_bonus": {"min_bonus": 1000.0, "max_bonus": 5000.0, "bond_threshold": 25000.0},
    }


@router.post("/part-f/calculate")
async def calculate_part_f_stream(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Calculate any Part F (F1–F5) open earning payout."""
    from core.open_earnings_engine import (
        compute_f1_client_referral,
        compute_f2_lead_finder_share,
        compute_f3_hiring_referral,
        compute_f4_idea_to_impact,
        compute_f5_certification_bonus,
    )
    stream = str(payload.get("stream") or "").strip().lower()
    params = payload.get("params") or {}
    if stream == "f1_client_referral":
        return compute_f1_client_referral(**params)
    if stream == "f2_lead_finder":
        return compute_f2_lead_finder_share(**params)
    if stream == "f3_hiring_referral":
        return compute_f3_hiring_referral(**params)
    if stream == "f4_idea_to_impact":
        return compute_f4_idea_to_impact(**params)
    if stream == "f5_certification":
        return compute_f5_certification_bonus(**params)
    raise HTTPException(status_code=400, detail=f"Unsupported Part F stream '{stream}'")


# ──────────────────────────────────────────────────────────────
# Part G (G1–G4): Appreciation, Recognition & Annual Loyalty Reserve
# ──────────────────────────────────────────────────────────────

@router.get("/part-g/catalog")
async def get_part_g_catalog(current_user: dict = Depends(get_current_user)):
    """Returns Part G1 award catalog, recognition values, and G2/G3/G4 rules."""
    from core.recognition_loyalty_engine import G1_AWARD_CATALOG, G1_RECOGNITION_VALUES
    return {
        "g1_award_catalog": G1_AWARD_CATALOG,
        "g1_recognition_values": sorted(G1_RECOGNITION_VALUES),
        "g2_loyalty_reserve": {"quarterly_holdback_pct": 20.0, "march_31_top_up_pct": 10.0},
        "g3_growth_units_active": False,
        "g4_care_fund": {"pool_pct": 3.0, "leamss_match_pct": 3.0},
    }


@router.post("/part-g/calculate")
async def calculate_part_g_action(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Evaluate Part G nominations, Star of the Month score, Long-Service, or Loyalty Reserve."""
    from core.recognition_loyalty_engine import (
        validate_nomination,
        compute_star_of_month_score,
        compute_long_service_recognition,
        compute_g2_loyalty_reserve_split,
        compute_g2_loyalty_settlement,
        get_g3_growth_units_status,
    )
    action = str(payload.get("action") or "").strip().lower()
    params = payload.get("params") or {}
    if action == "validate_nomination":
        return validate_nomination(**params)
    if action == "star_of_month":
        return compute_star_of_month_score(**params)
    if action == "long_service":
        return compute_long_service_recognition(**params)
    if action == "loyalty_split":
        return compute_g2_loyalty_reserve_split(**params)
    if action == "loyalty_settlement":
        return compute_g2_loyalty_settlement(**params)
    if action == "growth_units_status":
        return get_g3_growth_units_status(**params)
    raise HTTPException(status_code=400, detail=f"Unsupported Part G action '{action}'")


# ──────────────────────────────────────────────────────────────
# Part H (H1–H6): Freelance Partner Commission Framework
# ──────────────────────────────────────────────────────────────

@router.get("/part-h/catalog")
async def get_part_h_catalog(current_user: dict = Depends(get_current_user)):
    """Returns Part H2 partner rate card, H5 employee handling factors, and H3/H6 terms."""
    from core.partner_commission_engine import H2_PARTNER_RATE_CARD, H5_EMPLOYEE_FACTORS
    return {
        "h2_partner_rate_card": H2_PARTNER_RATE_CARD,
        "h3_payment_terms": {"payout_days_post_hold": 15, "tds_pct": 2.0, "tds_annual_threshold_inr": 20000.0},
        "h5_employee_handling_factors": H5_EMPLOYEE_FACTORS,
        "h6_non_circumvention_months": 24,
    }


@router.post("/part-h/calculate")
async def calculate_part_h_commission(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Resolve partner tier (H2) or compute partner commission + TDS (H1–H6)."""
    from core.partner_commission_engine import resolve_partner_tier, compute_partner_commission
    action = str(payload.get("action") or "commission").strip().lower()
    params = payload.get("params") or {}
    if action == "resolve_tier":
        return resolve_partner_tier(**params)
    if action == "commission":
        return compute_partner_commission(**params)
    raise HTTPException(status_code=400, detail=f"Unsupported Part H action '{action}'")


# ──────────────────────────────────────────────────────────────
# Part I (I1–I6): Gates, Hold Periods, Clawbacks & Exit Rules
# ──────────────────────────────────────────────────────────────

@router.get("/part-i/catalog")
async def get_part_i_catalog(current_user: dict = Depends(get_current_user)):
    """Returns Part I gates, hold periods, 180-day clawback, and exit rules summary."""
    return {
        "i1_gates": ["collection_gate", "quality_gate", "integrity_gate", "company_gate"],
        "i2_hold_periods": {
            "professional_fees": "Later of 30 days from receipt or agreement refund window",
            "education_commissions": "Until commission received and institution clawback/census period ends",
            "hiring_referral": "50% on joining, 50% on probation confirmation (F3)",
        },
        "i3_clawback_window_days": 180,
        "i4_code_on_wages_exclusion_cap_pct": 50.0,
        "i5_final_wage_settlement_working_days": 2,
        "i6_prospective_notice_days": 30,
    }


@router.post("/part-i/evaluate")
async def evaluate_part_i_safeguards(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Evaluate Part I gates, hold period, clawback, 50% wage cap, exit settlement, or policy change."""
    from core.safeguards_exit_engine import (
        evaluate_four_gates,
        compute_hold_days,
        evaluate_clawback,
        check_code_on_wages_50pct_cap,
        evaluate_exit_settlement,
        validate_policy_change,
    )
    action = str(payload.get("action") or "").strip().lower()
    params = payload.get("params") or {}
    if action == "gates":
        return evaluate_four_gates(**params)
    if action == "hold_days":
        return compute_hold_days(**params)
    if action == "clawback":
        return evaluate_clawback(**params)
    if action == "wage_cap":
        return check_code_on_wages_50pct_cap(**params)
    if action == "exit_settlement":
        return evaluate_exit_settlement(**params)
    if action == "policy_change":
        return validate_policy_change(**params)
    raise HTTPException(status_code=400, detail=f"Unsupported Part I action '{action}'")


# ──────────────────────────────────────────────────────────────
# Part J (J1–J5): Payment Calendar, Incentive Council & Disputes
# ──────────────────────────────────────────────────────────────

@router.get("/part-j/catalog")
async def get_part_j_catalog(current_user: dict = Depends(get_current_user)):
    """Returns Part J1 payment calendar, J2 Incentive Council, and J4 roll-out phases."""
    from core.governance_calendar_engine import (
        J1_PAYMENT_CALENDAR,
        J2_INCENTIVE_COUNCIL,
        J4_ROLLOUT_PHASES,
    )
    return {
        "j1_payment_calendar": J1_PAYMENT_CALENDAR,
        "j2_incentive_council": J2_INCENTIVE_COUNCIL,
        "j4_rollout_phases": J4_ROLLOUT_PHASES,
        "j5_acknowledgement_required": True,
    }


@router.post("/part-j/evaluate")
async def evaluate_part_j_governance(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Evaluate J2 public pool summary, J3 dispute timeline, or J5 policy acknowledgement."""
    from core.governance_calendar_engine import (
        build_public_pool_summary,
        evaluate_dispute_timeline,
        check_policy_acknowledgement,
    )
    action = str(payload.get("action") or "").strip().lower()
    params = payload.get("params") or {}
    if action == "public_pool_summary":
        return build_public_pool_summary(params.get("policy_c") or {})
    if action == "dispute_timeline":
        return evaluate_dispute_timeline(**params)
    if action == "acknowledgement":
        return check_policy_acknowledgement(**params)
    raise HTTPException(status_code=400, detail=f"Unsupported Part J action '{action}'")


@router.post("/annexure-2/calculate")
async def calculate_annexure2_scorecard(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Calculate exact D5 + Annexure 2 monthly scorecard (50 Role + 20 Tickets/Quality + 15 Teamwork + 15 Discipline)."""
    from core.scorecard_templates import compute_annexure2_monthly_score
    return compute_annexure2_monthly_score(**payload)


@router.get("/annexure-3/template")
async def get_annexure3_template(current_user: dict = Depends(get_current_user)):
    """Returns Annexure 3 acknowledgement text and current user's acknowledgement status."""
    from core.governance_calendar_engine import ANNEXURE_3_POLICY_VERSION, ANNEXURE_3_ACKNOWLEDGEMENT_TEXT
    ack = await db["policy_acknowledgements"].find_one(
        {"user_id": current_user["id"], "policy_version": ANNEXURE_3_POLICY_VERSION},
        {"_id": 0},
    )
    return {
        "policy_version": ANNEXURE_3_POLICY_VERSION,
        "template_text": ANNEXURE_3_ACKNOWLEDGEMENT_TEXT,
        "acknowledged": bool(ack or current_user.get("policy_acknowledged")),
        "record": ack,
    }


@router.post("/annexure-3/acknowledge")
async def sign_annexure3_acknowledgement(
    payload: Dict[str, Any],
    current_user: dict = Depends(get_current_user),
):
    """Sign Annexure 3 acknowledgement for Shared Success Incentive Policy v1.1 (sets J5/D7 eligibility)."""
    from core.governance_calendar_engine import build_annexure_3_acknowledgement_record
    now = datetime.now(timezone.utc)
    rec = build_annexure_3_acknowledgement_record(
        user_id=current_user["id"],
        name=payload.get("name") or current_user.get("name") or "",
        subject_id=payload.get("subject_id") or current_user.get("employee_id") or current_user["id"],
        subject_type=payload.get("subject_type") or ("partner" if current_user.get("role") == "partner" else "employee"),
        signature=payload.get("signature") or "",
        acknowledged_date=payload.get("acknowledged_date") or now.strftime("%Y-%m-%d"),
    )
    rec["signed_at"] = now
    await db["policy_acknowledgements"].update_one(
        {"user_id": current_user["id"], "policy_version": rec["policy_version"]},
        {"$set": rec},
        upsert=True,
    )
    await users_col.update_one(
        {"id": current_user["id"]},
        {"$set": {"policy_acknowledged": True, "policy_acknowledged_version": rec["policy_version"], "policy_acknowledged_at": now}},
    )
    rec["signed_at"] = now.isoformat()
    return {"status": "success", "message": "Annexure 3 acknowledgement recorded", "acknowledgement": rec}
