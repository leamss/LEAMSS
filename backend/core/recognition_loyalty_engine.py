"""LEAMSS Shared Success Incentive Policy v1.1 — Part G (G1–G4): Appreciation, Recognition & Long-Term Loyalty.

Encodes:
  - G1: Appreciation Awards (Thank-You Points, Spot Award, Star of the Month 100-pt metric,
        One-LEAMSS Champion, Annual Awards, Global Trip, Long-Service Recognition, Nomination rules)
  - G2: Annual Loyalty Reserve (20% quarterly holdback, 10% 31-March top-up, Good/Bad leaver & Death/Disability rules)
  - G3: Phase 2 Growth Units (24+ months service, inactive until separate scheme document)
  - G4: LEAMSS Care Fund (3% pool + 3% LEAMSS match, emergency advance/grant rules)
"""
from typing import Dict, Any, List, Optional


G1_RECOGNITION_VALUES = {"Client First", "Quality", "Teamwork", "Ownership", "Innovation"}

G1_AWARD_CATALOG = {
    "thank_you_points": {"max_monthly_award_per_sender": 300, "quarterly_redemption_cap_inr": 1000.0, "inr_per_point": 1.0},
    "spot_award": {"min_inr": 500.0, "max_inr": 2000.0, "requires_hr_check": True},
    "star_of_the_month": {"payout_inr": 2500.0, "no_consecutive_wins": True, "min_monthly_score": 75.0},
    "one_leamss_champion_quarter": {"payout_inr": 5000.0},
    "annual_awards": {"min_inr": 10000.0, "max_inr": 25000.0, "categories": ["Client Hero", "Growth Builder", "Quality Guardian", "Innovation", "Rising Star"]},
    "global_trip": {"top_n": 3, "requires_zero_compliance_breaches": True},
    "long_service": {1: 2000.0, 3: 10000.0, 5: 25000.0},
}


def validate_nomination(
    *,
    nominator_id: str,
    nominee_id: str,
    value_tag: str,
    example_text: str,
    evidence_link: Optional[str],
    nominator_awards_this_month: int = 0,
    nominee_count_from_nominator_this_quarter: int = 0,
    mutual_nomination_same_month: bool = False,
) -> Dict[str, Any]:
    reasons: List[str] = []
    if nominator_id == nominee_id:
        reasons.append("Self-nomination is not permitted")
    if value_tag not in G1_RECOGNITION_VALUES:
        reasons.append(f"Value must be one of {sorted(G1_RECOGNITION_VALUES)}")
    if not (example_text or "").strip():
        reasons.append("Specific example is required")
    if not (evidence_link or "").strip():
        reasons.append("Evidence link is required (nominations without evidence are not counted)")
    if nominator_awards_this_month >= 1:
        reasons.append("Limit of 1 nomination per award per month per nominator reached")
    if nominee_count_from_nominator_this_quarter >= 2:
        reasons.append("Limit of 2 nominations of the same person in a quarter reached")

    return {
        "valid": len(reasons) == 0,
        "flagged_for_hr_review": bool(mutual_nomination_same_month),
        "reasons": reasons,
    }


def compute_star_of_month_score(
    *,
    locked_monthly_score: float,
    cross_dept_nominations: int = 0,
    same_dept_nominations: int = 0,
    verified_client_compliments: int = 0,
    has_disciplinary_action: bool = False,
    has_unresolved_p1_caused: bool = False,
    won_previous_month: bool = False,
) -> Dict[str, Any]:
    """G1: Star of the Month 100-point metric (50 Scorecard + 30 Nominations + 20 Client Appreciation)."""
    reasons: List[str] = []
    score_val = max(0.0, min(100.0, float(locked_monthly_score or 0.0)))
    if score_val < 75.0:
        reasons.append("Monthly score must be >= 75 to be eligible")
    if has_disciplinary_action:
        reasons.append("Ineligible due to disciplinary action")
    if has_unresolved_p1_caused:
        reasons.append("Ineligible due to unresolved P1 ticket caused by employee")
    if won_previous_month:
        reasons.append("Same person cannot win Star of the Month twice in a row")

    scorecard_pts = round(score_val * 0.50, 2)
    nom_pts = min(30.0, max(0, int(cross_dept_nominations)) * 10.0 + max(0, int(same_dept_nominations)) * 5.0)
    client_pts = min(20.0, max(0, int(verified_client_compliments)) * 10.0)
    total_pts = round(scorecard_pts + nom_pts + client_pts, 2)

    return {
        "eligible": len(reasons) == 0,
        "total_points": total_pts,
        "breakdown": {
            "monthly_scorecard_pts": scorecard_pts,
            "nominations_pts": nom_pts,
            "client_appreciation_pts": client_pts,
        },
        "reasons": reasons,
    }


def compute_long_service_recognition(completed_years: int) -> Dict[str, Any]:
    yrs = int(completed_years or 0)
    if yrs >= 5:
        return {"milestone_years": 5, "payout_inr": 25000.0, "extra": "Additional benefit decided by Director"}
    if yrs >= 3:
        return {"milestone_years": 3, "payout_inr": 10000.0, "extra": None}
    if yrs >= 1:
        return {"milestone_years": 1, "payout_inr": 2000.0, "extra": "Certificate"}
    return {"milestone_years": 0, "payout_inr": 0.0, "extra": None}


def compute_g2_loyalty_reserve_split(quarterly_growth_pool_share_inr: float) -> Dict[str, Any]:
    """G2: 20% of quarterly Growth Pool share credited to Annual Loyalty Reserve; 80% paid immediately."""
    share = round(max(0.0, float(quarterly_growth_pool_share_inr or 0.0)), 2)
    reserve_20pct = round(share * 0.20, 2)
    immediate_80pct = round(share - reserve_20pct, 2)
    return {
        "total_quarterly_share": share,
        "immediate_payout_80pct": immediate_80pct,
        "loyalty_reserve_credit_20pct": reserve_20pct,
    }


def compute_g2_loyalty_settlement(
    *,
    reserve_balance_inr: float,
    status: str = "active_on_march_31",  # "active_on_march_31" | "good_leaver" | "death_or_disability" | "bad_leaver"
) -> Dict[str, Any]:
    """G2: Annual Loyalty Reserve settlement on 31 March or exit."""
    bal = round(max(0.0, float(reserve_balance_inr or 0.0)), 2)
    st = (status or "").strip().lower()
    if st in ("active_on_march_31", "death_or_disability"):
        top_up = round(bal * 0.10, 2)
        return {"status": st, "reserve_balance": bal, "top_up_10pct": top_up, "total_payable": round(bal + top_up, 2), "forfeited": 0.0}
    if st == "good_leaver":
        return {"status": st, "reserve_balance": bal, "top_up_10pct": 0.0, "total_payable": bal, "forfeited": 0.0}
    if st == "bad_leaver":
        return {"status": st, "reserve_balance": bal, "top_up_10pct": 0.0, "total_payable": 0.0, "forfeited": bal}
    raise ValueError(f"Invalid loyalty settlement status '{status}'")


def get_g3_growth_units_status(months_of_service: int = 0, scheme_document_issued: bool = False) -> Dict[str, Any]:
    """G3: Phase 2 Phantom Equity (inactive until separate scheme document is issued)."""
    return {
        "active": bool(scheme_document_issued),
        "eligible_service_met": int(months_of_service or 0) >= 24,
        "min_service_months": 24,
        "vesting_years": 3,
        "note": "No Growth Units granted until a separate scheme document is drafted and issued.",
    }
