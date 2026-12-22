"""LEAMSS Shared Success Incentive Policy v1.1 — Part F (F1–F5): Open Earning Opportunities (Stream 3).

Available to every employee across all departments from Day 1:
  - F1: Client Referral ("Every employee is a LEAMSS ambassador")
  - F2: Lead Finder Share (25% of closing counsellor's incentive, paid extra)
  - F3: Hiring Referral (L1 ₹5,000; L2/L3 ₹10,000, 50% joining / 50% confirmation)
  - F4: Idea-to-Impact Award (₹500 trial recognition + 10% of 12-month savings/margin capped at ₹25,000)
  - F5: Certification & Skill Bonus (fee reimbursement + ₹1,000–₹5,000 bonus; bond if fee > ₹25,000)
"""
from typing import Dict, Any, List, Optional


F1_CLIENT_REFERRAL_RATES = {
    "australia_canada_pr": {"type": "pct_clamped", "pct": 0.02, "min": 2000.0, "max": 6000.0, "label": "Australia / Canada PR"},
    "work_study_visa": {"type": "fixed", "amount": 750.0, "label": "Work or Study Visa"},
    "education": {"type": "fixed", "amount": 1000.0, "label": "International or Domestic Education (after commission)"},
    "visitor_visa": {"type": "fixed", "amount": 200.0, "label": "Visitor Visa"},
    "coaching": {"type": "fixed", "amount": 300.0, "label": "Coaching"},
}


def compute_f1_client_referral(
    *,
    product_type: str,
    net_pr_fee_inr: float = 0.0,
    is_sales_or_counsellor_assigned: bool = False,
    logged_before_first_contact: bool = True,
    duplicate_in_180_days: bool = False,
    payment_and_hold_cleared: bool = True,
) -> Dict[str, Any]:
    reasons: List[str] = []
    if is_sales_or_counsellor_assigned:
        reasons.append("Sales/counselling staff cannot earn referral rewards on leads already assigned to them")
    if not logged_before_first_contact:
        reasons.append("Referral must be logged in 'Refer a Client' before first contact")
    if duplicate_in_180_days:
        reasons.append("Client matches an existing lead from the last 180 days")
    if not payment_and_hold_cleared:
        reasons.append("Reward is released only after payment is received and hold period ends")

    p_key = (product_type or "").strip().lower()
    rule = F1_CLIENT_REFERRAL_RATES.get(p_key)
    if not rule:
        reasons.append(f"Unknown referral product_type '{product_type}'")
        return {"eligible": False, "payout": 0.0, "reasons": reasons}

    if reasons:
        return {"eligible": False, "payout": 0.0, "product": p_key, "reasons": reasons}

    if rule["type"] == "pct_clamped":
        raw = max(0.0, float(net_pr_fee_inr or 0.0)) * rule["pct"]
        payout = round(max(rule["min"], min(rule["max"], raw)), 2)
    else:
        payout = rule["amount"]

    return {"eligible": True, "payout": payout, "product": p_key, "reasons": []}


def compute_f2_lead_finder_share(
    *,
    closing_counsellor_incentive_inr: float,
    is_non_sales_employee: bool = True,
    logged_in_crm: bool = True,
) -> Dict[str, Any]:
    """F2: Non-sales employee earns 25% of closing counsellor's incentive, paid in addition (never deducted)."""
    reasons: List[str] = []
    if not is_non_sales_employee:
        reasons.append("Lead Finder share applies to non-sales employees only")
    if not logged_in_crm:
        reasons.append("Add-on / new need must be logged in CRM")
    if reasons:
        return {"eligible": False, "payout": 0.0, "reasons": reasons}

    share = round(max(0.0, float(closing_counsellor_incentive_inr or 0.0)) * 0.25, 2)
    return {
        "eligible": True,
        "payout": share,
        "counsellor_incentive_unchanged": round(max(0.0, float(closing_counsellor_incentive_inr or 0.0)), 2),
        "reasons": [],
    }


def compute_f3_hiring_referral(
    *,
    hired_level: str,
    is_hr_team: bool = False,
    is_hiring_manager: bool = False,
    joined: bool = True,
    probation_confirmed: bool = False,
) -> Dict[str, Any]:
    """F3: L1 ₹5,000; L2/L3 ₹10,000 (50% on joining, 50% on confirmation after probation)."""
    reasons: List[str] = []
    if is_hr_team or is_hiring_manager:
        reasons.append("HR team members and the hiring manager for that role are not eligible")
    lvl = (hired_level or "").strip().upper()
    if lvl == "L1":
        total = 5000.0
    elif lvl in ("L2", "L3"):
        total = 10000.0
    else:
        reasons.append(f"Hiring referral applies to L1, L2, or L3 hires (got '{hired_level}')")
        total = 0.0

    if reasons:
        return {"eligible": False, "total_reward": 0.0, "payable_now": 0.0, "reasons": reasons}

    joining_tranche = round(total * 0.50, 2) if joined else 0.0
    confirmation_tranche = round(total * 0.50, 2) if (joined and probation_confirmed) else 0.0
    return {
        "eligible": True,
        "hired_level": lvl,
        "total_reward": total,
        "joining_tranche": joining_tranche,
        "confirmation_tranche": confirmation_tranche,
        "payable_now": round(joining_tranche + confirmation_tranche, 2),
        "reasons": [],
    }


def compute_f4_idea_to_impact(
    *,
    accepted_for_trial: bool = False,
    measured_12m_savings_or_margin_inr: float = 0.0,
    submitted_before_implementation: bool = True,
    has_owner_and_measurement: bool = True,
) -> Dict[str, Any]:
    """F4: ₹500 on Council trial acceptance + 10% of 12-month savings/margin capped at ₹25,000."""
    reasons: List[str] = []
    if not submitted_before_implementation:
        reasons.append("Idea must be submitted through the portal before implementation")
    if not has_owner_and_measurement:
        reasons.append("Idea must include a named owner and measurement method")
    if reasons:
        return {"eligible": False, "trial_recognition": 0.0, "impact_gainshare": 0.0, "total_payout": 0.0, "reasons": reasons}

    trial_bonus = 500.0 if accepted_for_trial else 0.0
    gainshare = round(min(25000.0, max(0.0, float(measured_12m_savings_or_margin_inr or 0.0)) * 0.10), 2)
    return {
        "eligible": True,
        "trial_recognition": trial_bonus,
        "impact_gainshare": gainshare,
        "total_payout": round(trial_bonus + gainshare, 2),
        "reasons": [],
    }


def compute_f5_certification_bonus(
    *,
    certification_fee_inr: float = 0.0,
    skill_bonus_inr: float = 1000.0,
    approved_and_role_relevant: bool = True,
    completed: bool = True,
) -> Dict[str, Any]:
    """F5: Fee reimbursement + ₹1,000–₹5,000 skill bonus; Exit Policy bond if fee > ₹25,000."""
    if not approved_and_role_relevant or not completed:
        return {"eligible": False, "fee_reimbursement": 0.0, "skill_bonus": 0.0, "exit_bond_required": False}
    fee = round(max(0.0, float(certification_fee_inr or 0.0)), 2)
    bonus = round(max(1000.0, min(5000.0, float(skill_bonus_inr or 1000.0))), 2)
    return {
        "eligible": True,
        "fee_reimbursement": fee,
        "skill_bonus": bonus,
        "exit_bond_required": fee > 25000.0,
        "total_payout": round(fee + bonus, 2),
    }
