"""LEAMSS Shared Success Incentive Policy v1.1 — Part E (E1–E12): Department-Wise Role Incentives.

Encodes:
  - E1: Common rules, quality gates (70 Sales/CM monthly, 60 others quarterly), maker-checker (Manager -> Accounts)
  - E2: Sales & Counselling (PR progressive bands + Welcome Accelerator + First Win, Visa slabs, Edu 70:30, Monthly bonus)
  - E3: Case Management (Tier A/B/C milestones M1-M4, QC/30-day watch, RFI 50%, CSAT +10%, Clean Portfolio ₹1,500)
  - E4: Operations, Documentation & Admissions (30% Edu pool, SLA Bonus, Error-Free Streak, Client Save)
  - E5: Marketing & Digital (SQL above baseline, 2% NRR attribution, Cost Efficiency Gainshare, Organic Growth, Event)
  - E6: IT & Technology (Delivery Milestone S/M/L, Reliability ₹2,000, Automation Gainshare, Digital Conversion)
  - E7: Accounts & Finance (Collection Efficiency, Overdue Recovery, Commission Recovery, Compliance, Fast Close, Vendor Savings)
  - E8: Human Resources (Quality Hire L1/L2/L3, Retention, Compliance & Culture, Engagement eNPS, Onboarding Excellence)
  - E9: Trainers (Score Achievement ₹500, Batch Fill ₹1,000 @ >=80%, Coaching-to-Client Conversion)
  - E10: Front Office & Administration (Walk-in ₹100, Lead Capture Accuracy ₹1,000/mo, Office Excellence ₹1,500/qtr)
  - E11: Product Contribution Map (6 products across departments)
  - E12: Shared Deals & Credit Splits (80:20, 70:30, 50:50, 60:25:15, Mentor 100%+10%, binding rules & refund split)
"""
from typing import Dict, Any, List, Optional


# ──────────────────────────────────────────────────────────────
# E1: Common Rules & Quality Gates
# ──────────────────────────────────────────────────────────────

E1_COMMON_RULES = {
    "maker_checker_flow": ["reporting_manager", "accounts"],
    "min_monthly_quality_score": {"sales": 70.0, "case_management": 70.0},
    "min_quarterly_scorecard_other_roles": 60.0,
    "payout_timing": "Salary of the month following trigger verification and hold period",
    "tax_treatment": "Taxed as salary",
    "crm_required": True,
    "external_factors_protected": True,
}


def check_e1_eligibility(
    department: str,
    quality_or_quarterly_score: float,
    verified_in_crm: bool = True,
    approver_id: Optional[str] = None,
    employee_id: Optional[str] = None,
) -> Dict[str, Any]:
    dept = (department or "").strip().lower()
    min_score = 70.0 if dept in ("sales", "case_management") else 60.0
    reasons: List[str] = []
    if not verified_in_crm:
        reasons.append("Trigger must be verified in CRM, portal, or books")
    if float(quality_or_quarterly_score or 0.0) < min_score:
        reasons.append(f"Score ({quality_or_quarterly_score}) below minimum {min_score} for {dept or 'role'}")
    if employee_id and approver_id and employee_id == approver_id and dept in ("accounts", "hr"):
        reasons.append(f"{dept.upper()} staff cannot approve their own incentive")
    return {"eligible": len(reasons) == 0, "min_score_required": min_score, "reasons": reasons}


# ──────────────────────────────────────────────────────────────
# E2: Sales & Counselling
# ──────────────────────────────────────────────────────────────

def compute_sales_pr_incentive(
    net_pr_fee_inr: float,
    tenure_month: int = 4,
) -> Dict[str, Any]:
    """Progressive PR bands with Welcome Accelerator for months 1–3.
    Month 1-2 zero band: ₹1.5L; Month 3: ₹2.25L; Month 4+: ₹3.0L.
    """
    fee = max(0.0, float(net_pr_fee_inr or 0.0))
    if tenure_month <= 2:
        zero_limit = 150000.0
    elif tenure_month == 3:
        zero_limit = 225000.0
    else:
        zero_limit = 300000.0

    band1 = max(0.0, min(fee, 500000.0) - zero_limit) * 0.05
    band2 = max(0.0, min(fee, 750000.0) - 500000.0) * 0.075
    band3 = max(0.0, fee - 750000.0) * 0.10
    total = round(band1 + band2 + band3, 2)
    return {
        "net_pr_fee_inr": round(fee, 2),
        "tenure_month": tenure_month,
        "zero_band_limit": zero_limit,
        "total_incentive": total,
        "stage_1_payout": round(total * 0.50, 2),  # Agreement + 1st instalment
        "stage_2_payout": round(total * 0.50, 2),  # Full fee + compliance review
    }


def compute_visa_slab_payout(net_contribution_inr: float) -> float:
    c = float(net_contribution_inr or 0.0)
    if c < 500:
        return 0.0
    if c < 1000:
        return 100.0
    if c < 2000:
        return 250.0
    if c < 4000:
        return 500.0
    if c < 6000:
        return 750.0
    if c < 10000:
        return 1250.0
    return round(min(3000.0, c * 0.15), 2)


def compute_sales_monthly_bonus(net_fee_collected_inr: float) -> float:
    f = float(net_fee_collected_inr or 0.0)
    if f >= 750000:
        return 12000.0
    if f >= 500000:
        return 8000.0
    if f >= 300000:
        return 5000.0
    if f >= 200000:
        return 2500.0
    if f >= 100000:
        return 1000.0
    return 0.0


# ──────────────────────────────────────────────────────────────
# E3: Case Management
# ──────────────────────────────────────────────────────────────

CASE_MGMT_MILESTONE_RATES = {
    "tier_a": {"M1": 500.0, "M2": 750.0, "M3": 1000.0, "M4": 2000.0},
    "tier_b": {"M1": 200.0, "M2": 0.0, "M3": 400.0, "M4": 600.0},
    "tier_c": {"M1": 0.0, "M2": 0.0, "M3": 50.0, "M4": 50.0},
}


def compute_case_management_milestone(
    tier: str,
    milestone: str,
    qc_first_time_right: bool = True,
    leamss_error_rfi_or_rework: bool = False,
    leamss_error_refusal: bool = False,
    csat_score: Optional[float] = None,
) -> Dict[str, Any]:
    t_key = tier.strip().lower()
    m_key = milestone.strip().upper()
    base = CASE_MGMT_MILESTONE_RATES.get(t_key, {}).get(m_key, 0.0)
    if base == 0.0:
        return {"tier": t_key, "milestone": m_key, "base_amount": 0.0, "final_amount": 0.0, "notes": "Not applicable"}

    amount = base
    notes: List[str] = []
    if m_key == "M4" and leamss_error_refusal:
        amount = 0.0
        notes.append("M4 withheld due to LEAMSS-error refusal")
    elif leamss_error_rfi_or_rework or not qc_first_time_right:
        amount = round(base * 0.50, 2)
        notes.append("50% applied due to LEAMSS-error RFI/rework or QC return")

    if amount > 0 and csat_score is not None and float(csat_score) >= 4.5:
        amount = round(amount * 1.10, 2)
        notes.append("+10% CSAT bonus (>= 4.5/5)")

    return {"tier": t_key, "milestone": m_key, "base_amount": base, "final_amount": round(amount, 2), "notes": "; ".join(notes) or "Standard error-free payout"}


# ──────────────────────────────────────────────────────────────
# E4–E10: Department Incentive Calculators
# ──────────────────────────────────────────────────────────────

def compute_operations_payout(
    edu_pool_30pct_share: float = 0.0,
    sla_pct: float = 0.0,
    rework_pct: float = 0.0,
    error_free_streaks_50: int = 0,
    client_saves: int = 0,
) -> Dict[str, Any]:
    sla_bonus = 2000.0 if (sla_pct >= 95.0 and rework_pct <= 2.0) else (1000.0 if 90.0 <= sla_pct < 95.0 else 0.0)
    streak_bonus = max(0, int(error_free_streaks_50)) * 1500.0
    save_bonus = max(0, int(client_saves)) * 500.0
    edu_share = round(max(0.0, float(edu_pool_30pct_share)), 2)
    return {
        "education_processing_share": edu_share,
        "sla_achievement_bonus": sla_bonus,
        "error_free_streak_bonus": streak_bonus,
        "client_save_bonus": save_bonus,
        "total_payout": round(edu_share + sla_bonus + streak_bonus + save_bonus, 2),
    }


def compute_marketing_payout(
    sql_above_baseline: Dict[str, int] = None,
    attributed_nrr_inr: float = 0.0,
    cac_within_budget: bool = True,
    cac_budget_saving_inr: float = 0.0,
    organic_growth_pct: float = 0.0,
    qualifying_events: int = 0,
    integrity_breach: bool = False,
) -> Dict[str, Any]:
    if integrity_breach:
        return {"total_payout": 0.0, "forfeited": True, "reason": "Integrity rule breach cancels quarterly Marketing incentives"}
    sql = sql_above_baseline or {}
    sql_payout = (
        max(0, int(sql.get("pr", 0))) * 100.0
        + max(0, int(sql.get("education", 0))) * 50.0
        + max(0, int(sql.get("work_study", 0))) * 40.0
        + max(0, int(sql.get("visitor", 0))) * 20.0
    )
    nrr_share = round(max(0.0, float(attributed_nrr_inr)) * 0.02, 2) if cac_within_budget else 0.0
    cost_gainshare = round(min(15000.0, max(0.0, float(cac_budget_saving_inr)) * 0.10), 2)
    organic_bonus = 3000.0 if float(organic_growth_pct or 0.0) >= 20.0 else 0.0
    event_bonus = max(0, int(qualifying_events)) * 1000.0
    return {
        "qualified_lead_incentive": sql_payout,
        "revenue_attribution_share": nrr_share,
        "cost_efficiency_gainshare": cost_gainshare,
        "organic_growth_bonus": organic_bonus,
        "event_webinar_bonus": event_bonus,
        "total_payout": round(sql_payout + nrr_share + cost_gainshare + organic_bonus + event_bonus, 2),
        "forfeited": False,
    }


def compute_it_payout(
    small_items: int = 0,
    medium_items: int = 0,
    large_items: int = 0,
    uptime_pct: float = 0.0,
    zero_p1_security: bool = True,
    backups_verified: bool = True,
    automation_savings_12m_inr: float = 0.0,
    digital_conversion_growth_pct: float = 0.0,
    security_breach: bool = False,
) -> Dict[str, Any]:
    delivery = max(0, int(small_items)) * 2000.0 + max(0, int(medium_items)) * 6000.0 + max(0, int(large_items)) * 15000.0
    reliability = 0.0 if security_breach else (2000.0 if (uptime_pct >= 99.5 and zero_p1_security and backups_verified) else 0.0)
    automation = round(min(50000.0, max(0.0, float(automation_savings_12m_inr)) * 0.15), 2)
    digital_conv = 3000.0 if float(digital_conversion_growth_pct or 0.0) >= 15.0 else 0.0
    return {
        "delivery_milestone_bonus": delivery,
        "reliability_bonus": reliability,
        "automation_gainshare": automation,
        "digital_conversion_bonus": digital_conv,
        "total_payout": round(delivery + reliability + automation + digital_conv, 2),
    }


def compute_accounts_payout(
    collection_efficiency_pct: float = 0.0,
    overdue_60d_recovered_inr: float = 0.0,
    commissions_claimed_7d_inr: float = 0.0,
    commissions_overdue_90d_inr: float = 0.0,
    compliance_perfect: bool = False,
    fast_close_day5: bool = False,
    vendor_savings_1y_inr: float = 0.0,
) -> Dict[str, Any]:
    coll = 2000.0 if float(collection_efficiency_pct or 0.0) >= 95.0 else 0.0
    overdue = round(min(10000.0, max(0.0, float(overdue_60d_recovered_inr)) * 0.01), 2)
    comm_rec = round(max(0.0, float(commissions_claimed_7d_inr)) * 0.01 + max(0.0, float(commissions_overdue_90d_inr)) * 0.02, 2)
    compliance = 5000.0 if compliance_perfect else 0.0
    fast_close = 1500.0 if fast_close_day5 else 0.0
    vendor = round(min(20000.0, max(0.0, float(vendor_savings_1y_inr)) * 0.10), 2)
    return {
        "collection_efficiency_bonus": coll,
        "overdue_recovery": overdue,
        "institution_commission_recovery": comm_rec,
        "compliance_perfect_score": compliance,
        "fast_close_bonus": fast_close,
        "vendor_savings": vendor,
        "total_payout": round(coll + overdue + comm_rec + compliance + fast_close + vendor, 2),
    }


def compute_hr_payout(
    hires_l1: int = 0,
    hires_l2: int = 0,
    hires_l3: int = 0,
    retention_met: bool = False,
    compliance_culture_met: bool = False,
    enps_improved: bool = False,
    onboarding_4plus_count: int = 0,
) -> Dict[str, Any]:
    hires = max(0, int(hires_l1)) * 2000.0 + max(0, int(hires_l2)) * 3500.0 + max(0, int(hires_l3)) * 5000.0
    retention = 3000.0 if retention_met else 0.0
    compliance = 2000.0 if compliance_culture_met else 0.0
    enps = 2000.0 if enps_improved else 0.0
    onboarding = max(0, int(onboarding_4plus_count)) * 500.0
    return {
        "quality_hire_bonus": hires,
        "retention_bonus": retention,
        "compliance_culture_bonus": compliance,
        "engagement_bonus": enps,
        "onboarding_excellence": onboarding,
        "total_payout": round(hires + retention + compliance + enps + onboarding, 2),
    }


def compute_trainer_payout(
    students_target_achieved: int = 0,
    batches_80pct_filled: int = 0,
) -> Dict[str, Any]:
    score_ach = max(0, int(students_target_achieved)) * 500.0
    batch_fill = max(0, int(batches_80pct_filled)) * 1000.0
    return {
        "score_achievement_bonus": score_ach,
        "batch_fill_bonus": batch_fill,
        "total_payout": round(score_ach + batch_fill, 2),
    }


def compute_front_office_payout(
    walkin_paid_consultations: int = 0,
    lead_capture_100pct_monthly: bool = False,
    office_excellence_quarterly: bool = False,
) -> Dict[str, Any]:
    """E10: Front Office & Administration Triggers."""
    walkin = max(0, int(walkin_paid_consultations)) * 100.0
    lead_acc = 1000.0 if lead_capture_100pct_monthly else 0.0
    office_exc = 1500.0 if office_excellence_quarterly else 0.0
    return {
        "walkin_to_paid_consultation": walkin,
        "lead_capture_accuracy_monthly": lead_acc,
        "office_excellence_quarterly": office_exc,
        "total_payout": round(walkin + lead_acc + office_exc, 2),
    }


# ──────────────────────────────────────────────────────────────
# E11: Product Contribution Map
# ──────────────────────────────────────────────────────────────

PRODUCT_CONTRIBUTION_MAP: Dict[str, Dict[str, str]] = {
    "australia_canada_pr": {
        "name": "Australia / Canada PR",
        "marketing": "Qualified lead + 2% attribution",
        "sales": "Progressive PR bands",
        "case_management": "M1 to M4 Tier A",
        "operations": "Error-free streak, client save",
        "accounts": "Collection and overdue recovery",
        "support_teams": "Growth Pool + Kicker",
    },
    "visitor_visa": {
        "name": "Visitor Visa",
        "marketing": "Qualified lead + attribution",
        "sales": "Margin slab",
        "case_management": "Tier C per file",
        "operations": "SLA bonus",
        "accounts": "Collection efficiency",
        "support_teams": "Growth Pool + Kicker",
    },
    "international_education": {
        "name": "International Education",
        "marketing": "Qualified lead + attribution",
        "sales": "70% of the education pool",
        "case_management": "Not applicable",
        "operations": "30% of the education pool",
        "accounts": "Commission recovery",
        "support_teams": "Growth Pool + Kicker",
    },
    "domestic_education": {
        "name": "Domestic Education",
        "marketing": "Qualified lead + attribution",
        "sales": "70% of the education pool",
        "case_management": "Not applicable",
        "operations": "30% of the education pool",
        "accounts": "Commission recovery",
        "support_teams": "Growth Pool + Kicker",
    },
    "coaching": {
        "name": "Coaching",
        "marketing": "Qualified lead",
        "sales": "Lead Finder share if referred",
        "case_management": "Not applicable",
        "operations": "Not applicable",
        "accounts": "Collection efficiency",
        "support_teams": "Trainer score and batch-fill bonuses",
    },
    "partner_sourced_case": {
        "name": "Partner-Sourced Case",
        "marketing": "Not applicable",
        "sales": "Reduced handling credit (H5)",
        "case_management": "Full milestones",
        "operations": "Full operations triggers",
        "accounts": "Partner payout processing",
        "support_teams": "Growth Pool + Kicker",
    },
}


# ──────────────────────────────────────────────────────────────
# E12: Shared Deals & Credit Splits
# ──────────────────────────────────────────────────────────────

CREDIT_SPLIT_PRESETS = {
    "minor_help": [80.0, 20.0],
    "real_help": [70.0, 30.0],
    "equal_joint": [50.0, 50.0],
    "three_way": [60.0, 25.0, 15.0],
    "mentor_junior": [100.0],  # + 10% extra Mentor Credit paid by LEAMSS
}


def validate_and_compute_credit_split(
    *,
    net_fee_inr: float,
    contributors: List[Dict[str, Any]],
    product_type: str = "pr",
    tagged_before_first_payment: bool = True,
    director_approved: bool = False,
    mentor_id: Optional[str] = None,
    refund_amount_inr: float = 0.0,
    fixed_incentive_inr: float = 0.0,
    education_total_pool_inr: float = 0.0,
) -> Dict[str, Any]:
    """Validate E12 binding rules and compute revenue credit, support shares, mentor credit, and refund splits."""
    errors: List[str] = []
    if not contributors or len(contributors) > 3:
        errors.append("Between 1 and 3 contributors may share one case (E12 max 3)")

    total_pct = round(sum(float(c.get("split_pct") or 0.0) for c in contributors), 2)
    if abs(total_pct - 100.0) > 0.01:
        errors.append(f"Credit split must total 100% (got {total_pct}%)")

    if not tagged_before_first_payment and not director_approved:
        errors.append("Support tag added after first payment requires Director approval")

    for c in contributors:
        if not c.get("is_primary") and not c.get("has_logged_activity", True):
            errors.append(f"Support contributor '{c.get('employee_id')}' has no logged CRM activity")
        if c.get("is_reporting_manager") and not c.get("did_real_counselling", False):
            errors.append("Managers cannot take a split on team deals without real counselling work")

    if errors:
        return {"valid": False, "errors": errors}

    fee = max(0.0, float(net_fee_inr or 0.0))
    refund = max(0.0, float(refund_amount_inr or 0.0))
    fixed_inc = max(0.0, float(fixed_incentive_inr or 0.0))
    edu_counsellor_pool = round(max(0.0, float(education_total_pool_inr or 0.0)) * 0.70, 2)
    edu_ops_share = round(max(0.0, float(education_total_pool_inr or 0.0)) * 0.30, 2)

    allocations = []
    for c in contributors:
        pct = float(c.get("split_pct") or 0.0)
        ratio = pct / 100.0
        rev_credit = round(fee * ratio, 2)
        refund_share = round(refund * ratio, 2)
        fixed_share = round(fixed_inc * ratio, 2)
        edu_share = round(edu_counsellor_pool * ratio, 2)
        non_sales_support = 0.0
        if c.get("is_non_sales"):
            if product_type.lower() in ("pr", "australia_canada_pr"):
                non_sales_support = round(ratio * fee * 0.05, 2)
            elif edu_counsellor_pool > 0:
                non_sales_support = edu_share
            else:
                non_sales_support = fixed_share
        allocations.append({
            "employee_id": c.get("employee_id"),
            "split_pct": pct,
            "revenue_credit_inr": rev_credit,
            "fixed_incentive_share_inr": fixed_share,
            "education_counsellor_share_inr": edu_share,
            "non_sales_support_share_inr": non_sales_support,
            "refund_clawback_share_inr": refund_share,
        })

    mentor_credit = round(fee * 0.10, 2) if mentor_id else 0.0  # 10% paid extra by LEAMSS
    return {
        "valid": True,
        "total_split_pct": total_pct,
        "allocations": allocations,
        "education_ops_30pct_unchanged_inr": edu_ops_share,
        "mentor_id": mentor_id,
        "mentor_credit_10pct_extra_inr": mentor_credit,
    }
