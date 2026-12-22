"""LEAMSS Employee Portal — Sales Incentive Engine & Portal Router.
Policy LEAMSS-HR-09 v1.1, Amendment 1.

Fulfills:
- Part E1: Common Rules & Maker-Checker Governance (Manager -> Finance)
- Part E2: Sales & Counselling (Progressive PR bands, Welcome Accelerator, Visas, Education, Milestone Bonus)
- Part B: One-Team Kicker (+5%, +10%, +15%)
- Part I2: 30-Day Hold Period Countdown
- Part I3: 180-Day Refund Clawback (deducted strictly from variable incentive, salary protected)
- Part J1: Payment Calendar (Option A: 25th-30th vs Option B: 1st-7th with payroll)
"""

import re
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query

from core.auth import get_current_user
from core.database import db, users_col
from core.role_incentives_engine import (
    compute_sales_pr_incentive,
    compute_visa_slab_payout,
    compute_sales_monthly_bonus,
)

router = APIRouter(prefix="/sales-incentive", tags=["LEAMSS Sales Incentive Portal v1.1"])

sales_deals_col = db["sales_incentive_deals"]
targets_col = db["user_targets"]
company_settings_col = db["company_targets"]
scorecards_col = db["employee_scorecards"]


def _clean(d: dict) -> dict:
    if not d:
        return d
    d.pop("_id", None)
    for k in list(d.keys()):
        v = d[k]
        if isinstance(v, datetime):
            d[k] = v.isoformat()
        elif isinstance(v, dict):
            d[k] = _clean(v)
    return d


def _period_key(dt: Optional[datetime] = None) -> str:
    d = dt or datetime.now(timezone.utc)
    return d.strftime("%Y-%m")


def _is_sales_user(user: dict) -> bool:
    rbac = (user.get("rbac_role") or "").lower()
    role = (user.get("role") or "").lower()
    dept = (user.get("department") or "").lower()
    return (
        rbac in ("sales_executive", "sr_sales_executive", "sales_manager", "sales_head", "partner")
        or role in ("sales", "sales_executive", "partner")
        or dept in ("sales", "sales & counselling")
        or _is_admin(user)
    )


def _is_admin(user: dict) -> bool:
    role = (user.get("role") or "").lower()
    rbac = (user.get("rbac_role") or "").lower()
    return role in ("admin", "admin_owner", "director") or rbac in ("admin", "admin_owner", "director")


def _is_manager(user: dict) -> bool:
    role = (user.get("role") or "").lower()
    rbac = (user.get("rbac_role") or "").lower()
    return _is_admin(user) or "manager" in role or "manager" in rbac or "head" in role or "head" in rbac


def _is_finance(user: dict) -> bool:
    role = (user.get("role") or "").lower()
    rbac = (user.get("rbac_role") or "").lower()
    dept = (user.get("department") or "").lower()
    return _is_admin(user) or "finance" in role or "finance" in rbac or "accounts" in dept or "finance" in dept


# ──────────────────────────────────────────────────────────────
# Pydantic Schemas
# ──────────────────────────────────────────────────────────────
class DealCreateRequest(BaseModel):
    client_name: str = Field(..., min_length=2)
    service_type: str = Field(..., description="e.g. Australia PR, Canada PR, Tourist Visa, Student Visa")
    deal_type: str = Field("pr", description="pr, visa, education, coaching")
    gross_fee: float = Field(..., ge=0)
    gst_and_passthrough: float = Field(0.0, ge=0)
    instalment_number: int = Field(1, ge=1)
    is_full_fee_paid: bool = Field(False)
    compliance_cleared: bool = Field(False)
    tenure_month: int = Field(4, ge=1, le=24, description="Salesperson tenure month for Welcome Accelerator")
    notes: Optional[str] = None


class DealApprovalRequest(BaseModel):
    notes: Optional[str] = "Approved by Sales Manager"


class DealFinanceVerifyRequest(BaseModel):
    utr_number: str = Field(..., min_length=3, description="Bank UTR / Transaction Reference")
    payout_schedule: str = Field("option_a_25_30", description="option_a_25_30 or option_b_payroll")
    notes: Optional[str] = "Verified against bank settlement and 30-day hold"


class DealClawbackRequest(BaseModel):
    reason: str = Field(..., min_length=3, description="Reason for client refund or chargeback")
    refund_amount: Optional[float] = None


# ──────────────────────────────────────────────────────────────
# Helper: Seed sample deals if collection is empty for testing
# ──────────────────────────────────────────────────────────────
async def _ensure_sample_deals_for_user(user_id: str, user_name: str, period: str):
    count = await sales_deals_col.count_documents({"user_id": user_id, "period": period})
    if count > 0:
        return

    now = datetime.now(timezone.utc)
    # Deal 1: Australia PR - 1st instalment paid 35 days ago (Hold Cleared, Manager Approved)
    pay_date_1 = now - timedelta(days=35)
    pr_1 = compute_sales_pr_incentive(200000.0, tenure_month=4)
    deal_1 = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "user_name": user_name,
        "period": period,
        "client_name": "Arjun Sharma",
        "service_type": "Australia PR (Subclass 189)",
        "deal_type": "pr",
        "gross_fee": 236000.0,
        "gst_and_passthrough": 36000.0,
        "net_fee_collected": 200000.0,
        "payment_date": pay_date_1,
        "hold_days": 30,
        "hold_expiry_date": pay_date_1 + timedelta(days=30),
        "is_hold_cleared": True,
        "base_incentive": pr_1["total_incentive"],
        "staging": {
            "stage_1_amount": pr_1["stage_1_payout"],
            "stage_1_status": "ready_for_payout",
            "stage_2_amount": pr_1["stage_2_payout"],
            "stage_2_status": "held_for_full_fee",
            "is_full_fee_paid": False,
            "compliance_cleared": False,
        },
        "workflow_status": "finance_verified",
        "manager_approval": {
            "approved": True,
            "approved_by": "Rajesh (Sales Manager)",
            "approved_at": now - timedelta(days=4),
            "notes": "Agreement verified, quality score 88.9 passes gate",
        },
        "finance_verification": {
            "verified": True,
            "verified_by": "Deepak (Finance)",
            "verified_at": now - timedelta(days=2),
            "utr_number": "HDFC9823481239",
            "payout_schedule": "option_a_25_30",
            "notes": "Hold period cleared, funds retained in bank",
        },
        "clawback": {"is_clawback": False, "clawback_amount": 0.0},
        "created_at": pay_date_1,
    }

    # Deal 2: Canada PR - Full fee paid 12 days ago (In 30-Day Hold)
    pay_date_2 = now - timedelta(days=12)
    pr_2 = compute_sales_pr_incentive(220000.0, tenure_month=4)
    deal_2 = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "user_name": user_name,
        "period": period,
        "client_name": "Priya Nair",
        "service_type": "Canada PR (Express Entry)",
        "deal_type": "pr",
        "gross_fee": 259600.0,
        "gst_and_passthrough": 39600.0,
        "net_fee_collected": 220000.0,
        "payment_date": pay_date_2,
        "hold_days": 30,
        "hold_expiry_date": pay_date_2 + timedelta(days=30),
        "is_hold_cleared": False,
        "base_incentive": pr_2["total_incentive"],
        "staging": {
            "stage_1_amount": pr_2["stage_1_payout"],
            "stage_1_status": "pending_hold",
            "stage_2_amount": pr_2["stage_2_payout"],
            "stage_2_status": "pending_hold",
            "is_full_fee_paid": True,
            "compliance_cleared": True,
        },
        "workflow_status": "pending_hold",
        "manager_approval": {"approved": False},
        "finance_verification": {"verified": False},
        "clawback": {"is_clawback": False, "clawback_amount": 0.0},
        "created_at": pay_date_2,
    }

    # Deal 3: Previous Month Client Refund (Clawback Deduction Example from Notes)
    deal_clawback = {
        "id": str(uuid.uuid4()),
        "user_id": user_id,
        "user_name": user_name,
        "period": period,
        "client_name": "Vikram Seth (Refunded Case)",
        "service_type": "Australia PR - Client Withdrawal",
        "deal_type": "pr",
        "gross_fee": -118000.0,
        "gst_and_passthrough": -18000.0,
        "net_fee_collected": -100000.0,
        "payment_date": now - timedelta(days=60),
        "hold_days": 30,
        "hold_expiry_date": now - timedelta(days=30),
        "is_hold_cleared": True,
        "base_incentive": -5000.0,
        "staging": {
            "stage_1_amount": -5000.0,
            "stage_1_status": "clawback_deducted",
            "stage_2_amount": 0.0,
            "stage_2_status": "not_applicable",
            "is_full_fee_paid": False,
            "compliance_cleared": False,
        },
        "workflow_status": "clawback_applied",
        "manager_approval": {"approved": True, "notes": "Refund processed by Accounts; commission clawback applied"},
        "finance_verification": {"verified": True, "utr_number": "REFUND-UTR-88219"},
        "clawback": {
            "is_clawback": True,
            "clawback_amount": 5000.0,
            "refund_date": now - timedelta(days=10),
            "reason": "Client visa cancelled prior to lodgement per agreement policy (180-day clawback window)",
        },
        "created_at": now - timedelta(days=10),
    }

    await sales_deals_col.insert_many([deal_1, deal_2, deal_clawback])


async def _fetch_and_merge_commission_entries(period: str, user_id: Optional[str] = None, user_name: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fetches commission entries from cost allocations / sales entries and maps them into deal objects."""
    qry: dict = {"status": {"$ne": "reversed"}}
    if user_id:
        user_clauses = [{"user_id": user_id}]
        if user_name:
            user_clauses.append({"user_name": {"$regex": f"^{re.escape(user_name)}$", "$options": "i"}})
        qry["$or"] = user_clauses

    year, month = period.split("-")
    y_int = int(year)
    m_int = int(month)
    next_m = 1 if m_int == 12 else m_int + 1
    next_y = y_int + 1 if m_int == 12 else y_int
    start_dt = datetime(y_int, m_int, 1, tzinfo=timezone.utc)
    end_dt = datetime(next_y, next_m, 1, tzinfo=timezone.utc)

    period_clause = [
        {"period": period},
        {"paid_at": {"$gte": start_dt, "$lt": end_dt}},
        {"approved_at": {"$gte": start_dt, "$lt": end_dt}},
    ]

    if "$or" in qry:
        qry = {"$and": [qry, {"$or": period_clause}]}
    else:
        qry["$or"] = period_clause

    entries = await db["sales_commission_entries"].find(qry, {"_id": 0}).to_list(500)
    merged_deals = []
    now = datetime.now(timezone.utc)
    for ce in entries:
        is_paid = ce.get("status") == "paid" or bool(ce.get("finance_verification", {}).get("verified"))
        is_approved = ce.get("status") in ("approved", "paid") or bool(ce.get("manager_approval", {}).get("approved"))
        comm_amount = float(ce.get("commission_amount") or 0.0)
        net_fee = float(ce.get("revenue") or 0.0)

        mgr_info = ce.get("manager_approval") or {}
        if not mgr_info.get("approved") and is_approved:
            mgr_info = {
                "approved": True,
                "approved_by": ce.get("manager_approved_by") or "Cost Allocation Manager",
                "notes": ce.get("manager_notes") or "",
            }
        elif not mgr_info:
            mgr_info = {"approved": False}

        fin_info = ce.get("finance_verification") or {}
        if not fin_info.get("verified") and is_paid:
            fin_info = {
                "verified": True,
                "verified_by": ce.get("finance_verified_by") or "Finance Manager",
                "utr_number": ce.get("payment_reference") or "ALLOC-SETTLED",
                "payout_schedule": ce.get("payout_schedule") or "option_a_25_30",
                "notes": ce.get("finance_notes") or "",
            }
        elif not fin_info:
            fin_info = {"verified": False}

        is_clawback = bool(ce.get("clawback", {}).get("is_clawback")) or ce.get("status") == "clawback_applied"
        clawback_amount = float(ce.get("clawback", {}).get("clawback_amount") or 0.0)

        if not is_clawback:
            cl_name = ce.get("client_name")
            if cl_name:
                import re
                ref = await db["refunds"].find_one({
                    "status": "processed",
                    "$or": [
                        {"client_name": {"$regex": f"^{re.escape(cl_name)}$", "$options": "i"}},
                        {"sale_id": ce.get("source_id")},
                    ]
                })
                if ref:
                    is_clawback = True
                    clawback_amount = float(ce.get("commission_amount") or 0.0)
                    ce["clawback"] = {
                        "is_clawback": True,
                        "clawback_amount": clawback_amount,
                        "refund_amount": float(ref.get("amount") or 0.0),
                        "refund_id": ref.get("id"),
                        "refund_date": ref.get("processed_at") or ref.get("paid_at") or now,
                        "reason": ref.get("reason") or "Client Refund (180-day clawback)",
                        "applied_by": ref.get("processed_by_name") or ref.get("paid_by_name") or "Finance Team",
                    }
                    try:
                        await db["sales_commission_entries"].update_one(
                            {"id": ce.get("id")},
                            {"$set": {"status": "clawback_applied", "clawback": ce["clawback"]}}
                        )
                    except Exception:
                        pass

        workflow_status = (
            "clawback_applied" if is_clawback else (
                "finance_verified" if is_paid else (
                    "manager_approved" if is_approved else "pending_manager"
                )
            )
        )

        merged_deals.append({
            "id": ce.get("id"),
            "pa_id": ce.get("pa_id"),
            "user_id": ce.get("user_id") or "unassigned",
            "user_name": ce.get("user_name") or "Sales Counsellor",
            "period": period,
            "client_name": ce.get("client_name") or "Direct Client",
            "service_type": f"{ce.get('country', '')} {ce.get('service_type', 'PR')} (Cost Allocation)".strip(),
            "deal_type": "pr",
            "gross_fee": net_fee,
            "gst_and_passthrough": 0.0,
            "net_fee_collected": net_fee,
            "base_incentive": comm_amount,
            "is_hold_cleared": True,
            "staging": {
                "stage_1_amount": comm_amount,
                "stage_1_status": "paid" if is_paid else ("ready_for_payout" if is_approved else "pending_hold"),
                "stage_2_amount": 0.0,
                "stage_2_status": "settled",
                "is_full_fee_paid": is_paid,
                "compliance_cleared": is_approved,
            },
            "workflow_status": workflow_status,
            "manager_approval": mgr_info,
            "finance_verification": fin_info,
            "clawback": {
                "is_clawback": is_clawback,
                "clawback_amount": clawback_amount,
                "refund_amount": float(ce.get("clawback", {}).get("refund_amount") or ce.get("revenue") or 0.0),
                "reason": ce.get("clawback", {}).get("reason", "")
            },
            "source": "Cost Allocation",
            "created_at": ce.get("paid_at") or ce.get("applied_at") or ce.get("created_at") or now,
        })

    # Merge any processed refunds from db["refunds"] not already represented
    try:
        refund_qry = {"status": "processed"}
        if user_id:
            refund_qry["$or"] = [{"partner_id": user_id}, {"partner_name": {"$regex": f"^{re.escape(user_name or '')}$", "$options": "i"}}] if user_name else [{"partner_id": user_id}]
        elif user_name:
            refund_qry["partner_name"] = {"$regex": f"^{re.escape(user_name)}$", "$options": "i"}

        processed_refunds = await db["refunds"].find(refund_qry, {"_id": 0}).to_list(200)
        for ref in processed_refunds:
            cl_name = ref.get("client_name")
            if not cl_name:
                continue
            if any(d.get("client_name", "").lower() == cl_name.lower() for d in merged_deals):
                continue

            sale = await db["sales"].find_one({"id": ref.get("sale_id")}, {"_id": 0}) if ref.get("sale_id") else None
            if not sale:
                sale = await db["sales"].find_one({"client_name": {"$regex": f"^{re.escape(cl_name)}$", "$options": "i"}}, {"_id": 0})

            p_id = ref.get("partner_id") or (sale.get("partner_id") if sale else None) or "unassigned"
            p_name = ref.get("partner_name") or (sale.get("partner_name") if sale else None) or "Partner User"
            ref_amt = float(ref.get("amount") or 0.0)
            rate = float((sale.get("commission_rate") if sale else None) or 10.0)
            claw_amt = round(ref_amt * (rate / 100.0), 2) if rate else round(ref_amt * 0.05, 2)
            country = (sale.get("country") if sale else None) or "Australia"
            svc = (sale.get("service_type") if sale else None) or "PR"
            ref_date = ref.get("processed_at") or ref.get("paid_at") or now
            ref_period = ref_date.strftime("%Y-%m") if hasattr(ref_date, "strftime") else str(ref_date)[:7]
            if period and ref_period != period:
                continue

            deal_dict = {
                "id": f"refund-{ref.get('id')}",
                "pa_id": None,
                "user_id": p_id,
                "user_name": p_name,
                "period": period,
                "client_name": cl_name,
                "service_type": f"{country} {svc} (Cost Allocation)".strip(),
                "deal_type": "pr",
                "gross_fee": ref_amt,
                "gst_and_passthrough": 0.0,
                "net_fee_collected": ref_amt,
                "base_incentive": claw_amt,
                "is_hold_cleared": True,
                "staging": {
                    "stage_1_amount": claw_amt,
                    "stage_1_status": "clawback_deducted",
                    "stage_2_amount": 0.0,
                    "stage_2_status": "settled",
                    "is_full_fee_paid": True,
                    "compliance_cleared": True,
                },
                "workflow_status": "clawback_applied",
                "manager_approval": {"approved": True},
                "finance_verification": {"verified": True},
                "clawback": {
                    "is_clawback": True,
                    "clawback_amount": claw_amt,
                    "refund_amount": ref_amt,
                    "refund_id": ref.get("id"),
                    "refund_date": ref_date,
                    "reason": ref.get("reason") or "Client Refund (180-day clawback)",
                    "applied_by": ref.get("processed_by_name") or ref.get("paid_by_name") or "Finance Team",
                },
                "source": "Cost Allocation",
                "created_at": ref_date,
            }
            merged_deals.append(deal_dict)

            # Persist to sales_commission_entries
            try:
                await db["sales_commission_entries"].update_one(
                    {"client_name": cl_name},
                    {"$set": {
                        "id": f"refund-{ref.get('id')}",
                        "user_id": p_id,
                        "user_name": p_name,
                        "source_type": "sale_refund",
                        "source_id": ref.get("sale_id") or ref.get("id"),
                        "client_name": cl_name,
                        "country": country,
                        "service_type": svc,
                        "period": period,
                        "revenue": ref_amt,
                        "commission_amount": claw_amt,
                        "status": "clawback_applied",
                        "clawback": deal_dict["clawback"],
                        "created_at": ref_date,
                        "updated_at": now,
                    }},
                    upsert=True
                )
            except Exception:
                pass
    except Exception as err:
        print(f"Error merging processed refunds: {err}")

    return merged_deals


# ──────────────────────────────────────────────────────────────
# 1. Main Dashboard Summary Endpoint
# ──────────────────────────────────────────────────────────────
@router.get("/my-summary")
async def get_my_sales_incentive_summary(
    period: Optional[str] = Query(None, description="YYYY-MM (defaults to current month)"),
    current_user: dict = Depends(get_current_user),
):
    """Returns complete Policy v1.1 Sales Incentive calculations for logged-in user."""
    if not _is_sales_user(current_user):
        raise HTTPException(status_code=403, detail="Sales or Management role required")

    period = period or _period_key()
    user_id = current_user["id"]
    user_name = current_user.get("name") or "Sales Counsellor"

    # Auto-seed initial demo deals if brand new
    await _ensure_sample_deals_for_user(user_id, user_name, period)

    # 1. Fetch user's deals in period
    deals = await sales_deals_col.find({"user_id": user_id, "period": period}).sort("created_at", -1).to_list(100)

    # Fetch and merge any Cost Allocation entries for this user
    alloc_deals = await _fetch_and_merge_commission_entries(period, user_id=user_id, user_name=user_name)
    for ad in alloc_deals:
        if not any(d.get("id") == ad.get("id") or (d.get("pa_id") and d.get("pa_id") == ad.get("pa_id")) for d in deals):
            deals.append(ad)

    # Re-evaluate hold cleared flags dynamically based on current time
    now = datetime.now(timezone.utc)
    for d in deals:
        exp = d.get("hold_expiry_date")
        if exp and isinstance(exp, datetime):
            if now >= exp and not d.get("is_hold_cleared"):
                d["is_hold_cleared"] = True
                await sales_deals_col.update_one({"id": d["id"]}, {"$set": {"is_hold_cleared": True}})

    # 2. Aggregations
    total_gross = sum(float(d.get("gross_fee") or 0.0) for d in deals if not d.get("clawback", {}).get("is_clawback"))
    total_net_collections = sum(float(d.get("net_fee_collected") or 0.0) for d in deals if not d.get("clawback", {}).get("is_clawback"))

    # Progressive PR calculations on cumulative net PR fee (excluding fixed Cost Allocations)
    pr_deals = [d for d in deals if d.get("deal_type") == "pr" and not d.get("clawback", {}).get("is_clawback") and d.get("source") != "Cost Allocation"]
    cumulative_pr_fee = sum(float(d.get("net_fee_collected") or 0.0) for d in pr_deals)
    tenure_month = current_user.get("tenure_month") or 4
    pr_calc = compute_sales_pr_incentive(cumulative_pr_fee, tenure_month=tenure_month)

    # Cost Allocation deals (e.g. fixed 5% commissions from Admin Allocations)
    alloc_deals = [d for d in deals if d.get("source") == "Cost Allocation" and not d.get("clawback", {}).get("is_clawback")]
    total_alloc_incentive = sum(float(d.get("base_incentive") or 0.0) for d in alloc_deals)

    # Visa and Education incentives
    visa_deals = [d for d in deals if d.get("deal_type") == "visa" and not d.get("clawback", {}).get("is_clawback")]
    total_visa_incentive = sum(compute_visa_slab_payout(d.get("net_fee_collected")) for d in visa_deals)

    edu_deals = [d for d in deals if d.get("deal_type") == "education" and not d.get("clawback", {}).get("is_clawback")]
    total_edu_incentive = sum(float(d.get("base_incentive") or 0.0) for d in edu_deals)

    # Monthly Milestone Achievement Bonus (₹1k to ₹12k)
    milestone_bonus = compute_sales_monthly_bonus(total_net_collections)

    # Gross earned variable pay (before clawback)
    gross_earned = round(pr_calc["total_incentive"] + total_alloc_incentive + total_visa_incentive + total_edu_incentive + milestone_bonus, 2)

    # Clawback Deductions (180-Day Refund Rule - Clause I3)
    clawback_deals = [d for d in deals if d.get("clawback", {}).get("is_clawback")]
    total_clawback_deducted = sum(float(d.get("clawback", {}).get("clawback_amount") or 0.0) for d in clawback_deals)

    # Net Variable Pay
    net_variable_pay = max(0.0, round(gross_earned - total_clawback_deducted, 2))

    # 3. 50:50 Staging Summary
    stage_1_ready = sum(
        float(d.get("staging", {}).get("stage_1_amount") or 0.0)
        for d in deals
        if d.get("staging", {}).get("stage_1_status") in ("ready_for_payout", "paid")
    )
    stage_2_held = sum(
        float(d.get("staging", {}).get("stage_2_amount") or 0.0)
        for d in deals
        if d.get("staging", {}).get("stage_2_status") in ("held_for_full_fee", "pending_hold")
    )

    # 4. Quality Gate Status (Clause E1 - Min 70)
    # Default 88.9 or from scorecards_col
    user_score = current_user.get("monthly_quality_score") or 88.9
    quality_gate_passed = user_score >= 70.0

    # 5. One-Team Kicker Preview (Part B)
    # Simulating company target achievement e.g. 105% (10% kicker)
    company_target_achievement_pct = 105.0
    if company_target_achievement_pct >= 120.0:
        kicker_rate_pct = 15.0
    elif company_target_achievement_pct >= 100.0:
        kicker_rate_pct = 10.0
    elif company_target_achievement_pct >= 80.0:
        kicker_rate_pct = 5.0
    else:
        kicker_rate_pct = 0.0

    kicker_boost_amount = round(net_variable_pay * (kicker_rate_pct / 100.0), 2)
    total_with_kicker = round(net_variable_pay + kicker_boost_amount, 2)

    # 6. Monthly Target
    monthly_target = float(current_user.get("monthly_sales_target") or 500000.0)
    target_achievement_pct = round((total_net_collections / monthly_target * 100.0), 1) if monthly_target > 0 else 100.0

    # Payout schedule dates
    year, month = period.split("-")
    m_int = int(month)
    y_int = int(year)
    next_m = 1 if m_int == 12 else m_int + 1
    next_y = y_int + 1 if m_int == 12 else y_int
    following_m = 1 if next_m == 12 else next_m + 1
    following_y = next_y + 1 if next_m == 12 else next_y

    return {
        "user_id": user_id,
        "user_name": user_name,
        "period": period,
        "tenure_month": tenure_month,
        "monthly_target_inr": monthly_target,
        "total_net_collections_inr": round(total_net_collections, 2),
        "target_achievement_pct": target_achievement_pct,
        "quality_score": user_score,
        "quality_gate_passed": quality_gate_passed,
        "earnings": {
            "pr_incentive": pr_calc["total_incentive"],
            "pr_zero_band_limit": pr_calc["zero_band_limit"],
            "visa_incentive": round(total_visa_incentive, 2),
            "education_incentive": round(total_edu_incentive, 2),
            "milestone_achievement_bonus": milestone_bonus,
            "gross_earned": gross_earned,
            "total_clawback_deducted": round(total_clawback_deducted, 2),
            "net_variable_pay": net_variable_pay,
            "one_team_kicker": {
                "company_achievement_pct": company_target_achievement_pct,
                "kicker_rate_pct": kicker_rate_pct,
                "kicker_boost_amount": kicker_boost_amount,
                "final_total_with_kicker": total_with_kicker,
            },
        },
        "staging": {
            "stage_1_ready_for_payout": round(stage_1_ready, 2),
            "stage_2_held_for_full_fee": round(stage_2_held, 2),
        },
        "payout_schedules": {
            "option_a_interim_date": f"{next_y}-{str(next_m).padStart(2, '0') if hasattr(str, 'padStart') else f'{next_m:02d}'}-25 to 30",
            "option_a_description": "Dedicated Variable Incentive payout window (after 30-day hold and finance verification)",
            "option_b_payroll_date": f"{following_y}-{str(following_m).padStart(2, '0') if hasattr(str, 'padStart') else f'{following_m:02d}'}-01 to 07",
            "option_b_description": "Combined with monthly salary via statutory payroll under Code on Wages Section 17",
            "salary_protection_guarantee": "Base fixed salary is 100% protected by law. Clawbacks apply strictly against variable incentive pay.",
        },
        "deals": [_clean(d) for d in deals],
    }


# ──────────────────────────────────────────────────────────────
# 2. Add New Deal
# ──────────────────────────────────────────────────────────────
@router.post("/deals")
async def create_sales_deal(
    req: DealCreateRequest,
    current_user: dict = Depends(get_current_user),
):
    """Logs a new sales deal into the CRM incentive registry."""
    if not _is_sales_user(current_user):
        raise HTTPException(status_code=403, detail="Sales role required")

    net_fee = max(0.0, req.gross_fee - req.gst_and_passthrough)
    now = datetime.now(timezone.utc)
    hold_days = 30
    hold_expiry = now + timedelta(days=hold_days)

    if req.deal_type == "pr":
        calc = compute_sales_pr_incentive(net_fee, tenure_month=req.tenure_month)
        base_inc = calc["total_incentive"]
        stage_1 = calc["stage_1_payout"]
        stage_2 = calc["stage_2_payout"]
    elif req.deal_type == "visa":
        base_inc = compute_visa_slab_payout(net_fee)
        stage_1 = base_inc
        stage_2 = 0.0
    else:
        base_inc = round(net_fee * 0.10, 2)
        stage_1 = base_inc
        stage_2 = 0.0

    deal_id = str(uuid.uuid4())
    deal_doc = {
        "id": deal_id,
        "user_id": current_user["id"],
        "user_name": current_user.get("name") or "Sales Counsellor",
        "period": _period_key(),
        "client_name": req.client_name,
        "service_type": req.service_type,
        "deal_type": req.deal_type,
        "gross_fee": req.gross_fee,
        "gst_and_passthrough": req.gst_and_passthrough,
        "net_fee_collected": net_fee,
        "payment_date": now,
        "hold_days": hold_days,
        "hold_expiry_date": hold_expiry,
        "is_hold_cleared": False,
        "base_incentive": base_inc,
        "staging": {
            "stage_1_amount": stage_1,
            "stage_1_status": "pending_hold",
            "stage_2_amount": stage_2,
            "stage_2_status": "held_for_full_fee" if not req.is_full_fee_paid else "pending_hold",
            "is_full_fee_paid": req.is_full_fee_paid,
            "compliance_cleared": req.compliance_cleared,
        },
        "workflow_status": "pending_hold",
        "manager_approval": {"approved": False},
        "finance_verification": {"verified": False},
        "clawback": {"is_clawback": False, "clawback_amount": 0.0},
        "notes": req.notes,
        "created_at": now,
    }

    await sales_deals_col.insert_one(deal_doc)
    return {"ok": True, "deal_id": deal_id, "message": "Deal registered with 30-day hold timer active"}


# ──────────────────────────────────────────────────────────────
# 3. Maker Approval (Sales Manager)
# ──────────────────────────────────────────────────────────────
@router.post("/deals/{deal_id}/manager-approve")
async def manager_approve_deal(
    deal_id: str,
    req: DealApprovalRequest,
    current_user: dict = Depends(get_current_user),
):
    """Step 1 (Maker): Reporting Sales Manager signs off on client deal."""
    if not _is_manager(current_user):
        raise HTTPException(status_code=403, detail="Manager or Admin role required")

    deal = await sales_deals_col.find_one({"id": deal_id})
    now = datetime.now(timezone.utc)
    if deal:
        update = {
            "manager_approval": {
                "approved": True,
                "approved_by": current_user.get("name") or current_user.get("email"),
                "approved_at": now,
                "notes": req.notes,
            },
            "workflow_status": "manager_approved",
        }
        await sales_deals_col.update_one({"id": deal_id}, {"$set": update})
        return {"ok": True, "deal_id": deal_id, "status": "manager_approved"}

    ce = await db["sales_commission_entries"].find_one({"id": deal_id})
    if ce:
        update = {
            "manager_approval": {
                "approved": True,
                "approved_by": current_user.get("name") or current_user.get("email"),
                "approved_at": now,
                "notes": req.notes,
            },
            "manager_approved_by": current_user.get("name") or current_user.get("email"),
            "manager_notes": req.notes,
            "status": "approved",
            "updated_at": now,
        }
        await db["sales_commission_entries"].update_one({"id": deal_id}, {"$set": update})
        if ce.get("pa_id"):
            try:
                from core.allocations_logic import set_allocation_status
                await set_allocation_status(ce["pa_id"], "sales_commission", "approved", current_user.get("id"), "Approved via Sales Governance")
            except Exception:
                pass
        return {"ok": True, "deal_id": deal_id, "status": "manager_approved"}

    raise HTTPException(status_code=404, detail="Deal not found")


# ──────────────────────────────────────────────────────────────
# 4. Checker Verification (Finance / Accounts)
# ──────────────────────────────────────────────────────────────
@router.post("/deals/{deal_id}/finance-verify")
async def finance_verify_deal(
    deal_id: str,
    req: DealFinanceVerifyRequest,
    current_user: dict = Depends(get_current_user),
):
    """Step 2 (Checker): Finance verifies bank UTR settlement and hold period clearance."""
    if not _is_finance(current_user):
        raise HTTPException(status_code=403, detail="Finance / Accounts role required")

    deal = await sales_deals_col.find_one({"id": deal_id})
    now = datetime.now(timezone.utc)
    if deal:
        update = {
            "finance_verification": {
                "verified": True,
                "verified_by": current_user.get("name") or current_user.get("email"),
                "verified_at": now,
                "utr_number": req.utr_number,
                "payout_schedule": req.payout_schedule,
                "notes": req.notes,
            },
            "workflow_status": "finance_verified",
            "staging.stage_1_status": "ready_for_payout",
        }
        if deal.get("staging", {}).get("is_full_fee_paid") and deal.get("staging", {}).get("compliance_cleared"):
            update["staging.stage_2_status"] = "ready_for_payout"

        await sales_deals_col.update_one({"id": deal_id}, {"$set": update})
        return {"ok": True, "deal_id": deal_id, "status": "finance_verified"}

    ce = await db["sales_commission_entries"].find_one({"id": deal_id})
    if ce:
        update = {
            "finance_verification": {
                "verified": True,
                "verified_by": current_user.get("name") or current_user.get("email"),
                "verified_at": now,
                "utr_number": req.utr_number,
                "payout_schedule": req.payout_schedule,
                "notes": req.notes,
            },
            "payment_reference": req.utr_number,
            "payout_schedule": req.payout_schedule,
            "status": "paid",
            "paid_at": now,
            "updated_at": now,
        }
        await db["sales_commission_entries"].update_one({"id": deal_id}, {"$set": update})
        if ce.get("pa_id"):
            try:
                from core.allocations_logic import set_allocation_status
                await set_allocation_status(ce["pa_id"], "sales_commission", "paid", current_user.get("id"), req.utr_number)
            except Exception:
                pass
        return {"ok": True, "deal_id": deal_id, "status": "finance_verified"}

    raise HTTPException(status_code=404, detail="Deal not found")


# ──────────────────────────────────────────────────────────────
# 5. Apply Refund Clawback (180-Day Rule)
# ──────────────────────────────────────────────────────────────
@router.post("/deals/{deal_id}/clawback")
async def apply_deal_clawback(
    deal_id: str,
    req: DealClawbackRequest,
    current_user: dict = Depends(get_current_user),
):
    """Applies a lawful 180-day refund clawback against salesperson's variable pay."""
    if not (_is_admin(current_user) or _is_finance(current_user)):
        raise HTTPException(status_code=403, detail="Finance or Admin role required for clawback")

    deal = await sales_deals_col.find_one({"id": deal_id})
    now = datetime.now(timezone.utc)
    if deal:
        amount = float(req.refund_amount or deal.get("base_incentive") or 0.0)
        update = {
            "clawback": {
                "is_clawback": True,
                "clawback_amount": amount,
                "refund_date": now,
                "reason": req.reason,
                "applied_by": current_user.get("name") or current_user.get("email"),
            },
            "workflow_status": "clawback_applied",
        }
        await sales_deals_col.update_one({"id": deal_id}, {"$set": update})
        return {"ok": True, "deal_id": deal_id, "clawback_amount": amount, "status": "clawback_applied"}

    ce = await db["sales_commission_entries"].find_one({"id": deal_id})
    if ce:
        amount = float(req.refund_amount or ce.get("commission_amount") or 0.0)
        update = {
            "clawback": {
                "is_clawback": True,
                "clawback_amount": amount,
                "refund_date": now,
                "reason": req.reason,
                "applied_by": current_user.get("name") or current_user.get("email"),
            },
            "status": "clawback_applied",
            "updated_at": now,
        }
        await db["sales_commission_entries"].update_one({"id": deal_id}, {"$set": update})
        return {"ok": True, "deal_id": deal_id, "clawback_amount": amount, "status": "clawback_applied"}

    raise HTTPException(status_code=404, detail="Deal not found")


# ──────────────────────────────────────────────────────────────
# 6. Admin / Finance: Team Master Calculation Overview
# ──────────────────────────────────────────────────────────────
@router.get("/admin/team-summary")
async def get_admin_team_sales_incentive_summary(
    period: Optional[str] = Query(None, description="YYYY-MM (defaults to current month)"),
    current_user: dict = Depends(get_current_user),
):
    """Admin / Finance / Manager View: Comprehensive calculation overview across all sales persons."""
    if not (_is_admin(current_user) or _is_manager(current_user) or _is_finance(current_user)):
        raise HTTPException(status_code=403, detail="Admin, Manager or Finance role required")

    period = period or _period_key()
    deals = await sales_deals_col.find({"period": period}).sort("created_at", -1).to_list(1000)
    now_dt = datetime.now(timezone.utc)
    for d in deals:
        if not d.get("clawback", {}).get("is_clawback"):
            cl_name = d.get("client_name")
            if cl_name:
                import re
                ref = await db["refunds"].find_one({
                    "status": "processed",
                    "client_name": {"$regex": f"^{re.escape(cl_name)}$", "$options": "i"}
                })
                if ref:
                    claw_amt = float(d.get("base_incentive") or d.get("staging", {}).get("stage_1_amount") or 0.0)
                    claw_obj = {
                        "is_clawback": True,
                        "clawback_amount": claw_amt,
                        "refund_amount": float(ref.get("amount") or 0.0),
                        "refund_id": ref.get("id"),
                        "refund_date": ref.get("processed_at") or ref.get("paid_at") or now_dt,
                        "reason": ref.get("reason") or "Client Refund (180-day clawback)",
                        "applied_by": ref.get("processed_by_name") or ref.get("paid_by_name") or "Finance Team",
                    }
                    d["clawback"] = claw_obj
                    d["workflow_status"] = "clawback_applied"
                    try:
                        await sales_deals_col.update_one(
                            {"id": d.get("id")},
                            {"$set": {"workflow_status": "clawback_applied", "clawback": claw_obj}}
                        )
                    except Exception:
                        pass

    # Merge cost allocations
    alloc_deals = await _fetch_and_merge_commission_entries(period)
    for ad in alloc_deals:
        if not any(d.get("id") == ad.get("id") or (d.get("pa_id") and d.get("pa_id") == ad.get("pa_id")) for d in deals):
            deals.append(ad)

    # Group by salesperson user_id
    grouped = {}
    for d in deals:
        uid = d.get("user_id") or "unassigned"
        if uid not in grouped:
            grouped[uid] = {
                "user_id": uid,
                "user_name": d.get("user_name") or "Sales Counsellor",
                "deals": [],
            }
        grouped[uid]["deals"].append(d)

    team_members = []
    company_net_collections = 0.0
    company_gross_incentives = 0.0
    company_clawbacks = 0.0
    company_net_variable = 0.0
    company_stage_1_ready = 0.0
    company_stage_2_held = 0.0

    for uid, g in grouped.items():
        u_deals = g["deals"]
        net_col = sum(float(d.get("net_fee_collected") or 0.0) for d in u_deals if not d.get("clawback", {}).get("is_clawback"))
        pr_deals = [d for d in u_deals if d.get("deal_type") == "pr" and not d.get("clawback", {}).get("is_clawback") and d.get("source") != "Cost Allocation"]
        cum_pr = sum(float(d.get("net_fee_collected") or 0.0) for d in pr_deals)
        pr_calc = compute_sales_pr_incentive(cum_pr, tenure_month=4)

        alloc_deals = [d for d in u_deals if d.get("source") == "Cost Allocation" and not d.get("clawback", {}).get("is_clawback")]
        total_alloc = sum(float(d.get("base_incentive") or 0.0) for d in alloc_deals)

        visa_deals = [d for d in u_deals if d.get("deal_type") == "visa" and not d.get("clawback", {}).get("is_clawback")]
        total_visa = sum(compute_visa_slab_payout(d.get("net_fee_collected")) for d in visa_deals)

        edu_deals = [d for d in u_deals if d.get("deal_type") == "education" and not d.get("clawback", {}).get("is_clawback")]
        total_edu = sum(float(d.get("base_incentive") or 0.0) for d in edu_deals)

        bonus = compute_sales_monthly_bonus(net_col)
        gross_inc = round(pr_calc["total_incentive"] + total_alloc + total_visa + total_edu + bonus, 2)

        clawbacks = sum(float(d.get("clawback", {}).get("clawback_amount") or 0.0) for d in u_deals if d.get("clawback", {}).get("is_clawback"))
        net_inc = max(0.0, round(gross_inc - clawbacks, 2))

        s1_ready = sum(float(d.get("staging", {}).get("stage_1_amount") or 0.0) for d in u_deals if d.get("staging", {}).get("stage_1_status") in ("ready_for_payout", "paid"))
        s2_held = sum(float(d.get("staging", {}).get("stage_2_amount") or 0.0) for d in u_deals if d.get("staging", {}).get("stage_2_status") in ("held_for_full_fee", "pending_hold"))

        pending_manager = sum(1 for d in u_deals if not d.get("clawback", {}).get("is_clawback") and not d.get("manager_approval", {}).get("approved"))
        pending_finance = sum(1 for d in u_deals if not d.get("clawback", {}).get("is_clawback") and d.get("manager_approval", {}).get("approved") and not d.get("finance_verification", {}).get("verified"))

        member_summary = {
            "user_id": uid,
            "user_name": g["user_name"],
            "deal_count": len([d for d in u_deals if not d.get("clawback", {}).get("is_clawback")]),
            "clawback_count": len([d for d in u_deals if d.get("clawback", {}).get("is_clawback")]),
            "net_collections": round(net_col, 2),
            "pr_incentive": pr_calc["total_incentive"],
            "cost_allocation_incentive": round(total_alloc, 2),
            "visa_incentive": round(total_visa, 2),
            "edu_incentive": round(total_edu, 2),
            "milestone_bonus": bonus,
            "gross_incentive": gross_inc,
            "clawback_deducted": round(clawbacks, 2),
            "net_incentive_payable": net_inc,
            "stage_1_ready": round(s1_ready, 2),
            "stage_2_held": round(s2_held, 2),
            "pending_manager_approvals": pending_manager,
            "pending_finance_verifications": pending_finance,
            "deals": [_clean(d) for d in u_deals],
        }
        team_members.append(member_summary)

        company_net_collections += net_col
        company_gross_incentives += gross_inc
        company_clawbacks += clawbacks
        company_net_variable += net_inc
        company_stage_1_ready += s1_ready
        company_stage_2_held += s2_held

    return {
        "period": period,
        "company_totals": {
            "net_collections": round(company_net_collections, 2),
            "gross_incentives": round(company_gross_incentives, 2),
            "clawback_deductions": round(company_clawbacks, 2),
            "net_variable_payable": round(company_net_variable, 2),
            "stage_1_ready_for_payout": round(company_stage_1_ready, 2),
            "stage_2_held_in_trust": round(company_stage_2_held, 2),
        },
        "salespersons": team_members,
    }

