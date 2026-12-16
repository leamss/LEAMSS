"""LEAMSS Shared Success Incentive Policy v1.1 — Part H (H1–H6): Freelance Partner Commission Framework.

Encodes:
  - H1: Partner Types (referral_partner | associate_partner)
  - H2: Tier Rates (Silver < ₹5L, Gold ₹5L–₹15L, Platinum > ₹15L) + Associate Uplift + 2-quarter downgrade rule
  - H3: Payment Terms (15-day payout post hold, 2% TDS above ₹20,000/yr under s.393, GST invoice, clawbacks)
  - H4 & H6: Regulatory boundaries, employee/relative conflict block, 24-month non-circumvention
  - H5: Partner-sourced employee handling factor (50% Sales rate card; 100% Case Mgmt / Ops / Accounts)
"""
from typing import Dict, Any, List


H2_PARTNER_RATE_CARD: Dict[str, Dict[str, float]] = {
    "australia_canada_pr": {"silver": 10.0, "gold": 12.5, "platinum": 15.0, "associate_uplift": 5.0},
    "work_study_visa": {"silver": 10.0, "gold": 12.5, "platinum": 15.0, "associate_uplift": 5.0},
    "visitor_visa": {"silver": 25.0, "gold": 30.0, "platinum": 35.0, "associate_uplift": 5.0},
    "international_education": {"silver": 30.0, "gold": 35.0, "platinum": 40.0, "associate_uplift": 10.0},
    "domestic_education": {"silver": 20.0, "gold": 25.0, "platinum": 30.0, "associate_uplift": 5.0},
}

H5_EMPLOYEE_FACTORS = {
    "sales": 0.50,
    "case_management": 1.00,
    "operations": 1.00,
    "accounts": 1.00,
}


def resolve_partner_tier(
    *,
    rolling_12m_nrr_inr: float,
    current_tier: str = "silver",
    consecutive_quarters_below: int = 0,
) -> Dict[str, Any]:
    """H2: Determine partner tier with immediate upgrade and 2-consecutive-quarter downgrade protection."""
    nrr = max(0.0, float(rolling_12m_nrr_inr or 0.0))
    if nrr > 1500000.0:
        earned_tier = "platinum"
    elif nrr >= 500000.0:
        earned_tier = "gold"
    else:
        earned_tier = "silver"

    rank = {"silver": 1, "gold": 2, "platinum": 3}
    cur = (current_tier or "silver").strip().lower()
    if cur not in rank:
        cur = "silver"

    if rank[earned_tier] > rank[cur]:
        effective_tier = earned_tier
        reason = "Upgraded based on rolling 12-month NRR"
    elif rank[earned_tier] < rank[cur]:
        if int(consecutive_quarters_below or 0) >= 2:
            effective_tier = earned_tier
            reason = "Downgraded after 2 consecutive quarters below threshold"
        else:
            effective_tier = cur
            reason = "Retained current tier (requires 2 consecutive quarters below threshold to downgrade)"
    else:
        effective_tier = cur
        reason = "Tier unchanged"

    return {
        "rolling_12m_nrr_inr": round(nrr, 2),
        "earned_tier": earned_tier,
        "effective_tier": effective_tier,
        "reason": reason,
    }


def compute_partner_commission(
    *,
    product_type: str,
    commission_base_inr: float,
    partner_type: str = "referral_partner",
    tier: str = "silver",
    annual_paid_ytd_inr: float = 0.0,
    is_gst_registered: bool = False,
    gst_invoice_received: bool = False,
    is_employee_or_relative: bool = False,
    regulatory_breach: bool = False,
    hold_period_cleared: bool = True,
) -> Dict[str, Any]:
    """H1–H6: Compute partner commission, TDS (2% above ₹20k/yr), and compliance checks."""
    reasons: List[str] = []
    if is_employee_or_relative:
        reasons.append("Employees and their relatives cannot act as freelance partners or receive partner commissions (H6)")
    if regulatory_breach:
        reasons.append("Commission suspended due to H4 regulatory boundary breach")
    if not hold_period_cleared:
        reasons.append("Commission payable within 15 days after money received and hold period ends (H3)")
    if is_gst_registered and not gst_invoice_received:
        reasons.append("GST invoice required from GST-registered partner before payout (H3)")

    p_key = (product_type or "").strip().lower()
    card = H2_PARTNER_RATE_CARD.get(p_key)
    if not card:
        return {"eligible": False, "gross_commission": 0.0, "net_payable": 0.0, "reasons": [f"Unsupported product_type '{product_type}'"]}

    t_key = (tier or "silver").strip().lower()
    if t_key not in ("silver", "gold", "platinum"):
        t_key = "silver"

    base_rate = card[t_key]
    is_assoc = (partner_type or "").strip().lower() == "associate_partner"
    uplift = card["associate_uplift"] if is_assoc else 0.0
    total_rate = base_rate + uplift

    if reasons:
        return {
            "eligible": False,
            "product_type": p_key,
            "partner_type": "associate_partner" if is_assoc else "referral_partner",
            "tier": t_key,
            "rate_pct": total_rate,
            "gross_commission": 0.0,
            "tds_deducted": 0.0,
            "net_payable": 0.0,
            "reasons": reasons,
        }

    base_amt = max(0.0, float(commission_base_inr or 0.0))
    gross = round(base_amt * (total_rate / 100.0), 2)
    projected_ytd = max(0.0, float(annual_paid_ytd_inr or 0.0)) + gross
    tds_applicable = projected_ytd > 20000.0
    tds = round(gross * 0.02, 2) if tds_applicable else 0.0
    net = round(gross - tds, 2)

    return {
        "eligible": True,
        "product_type": p_key,
        "partner_type": "associate_partner" if is_assoc else "referral_partner",
        "tier": t_key,
        "base_rate_pct": base_rate,
        "associate_uplift_pct": uplift,
        "total_rate_pct": total_rate,
        "commission_base_inr": round(base_amt, 2),
        "gross_commission": gross,
        "tds_applicable": tds_applicable,
        "tds_deducted": tds,
        "net_payable": net,
        "employee_handling_factors": H5_EMPLOYEE_FACTORS,
        "non_circumvention_months": 24,
        "reasons": [],
    }
