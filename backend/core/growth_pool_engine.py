"""LEAMSS – Shared Success Incentive & Growth Pool Calculation Engine

Implements the official LEAMSS policy:
1. Growth Pool Distribution:
   - Equal Share: 30% pro-rated by Eligible Days Factor
   - Contribution Share: 70% pro-rated by Contribution Points
   - Final Incentive = Equal Share + Contribution Share

2. Contribution Points Formula:
   Contribution Points = RCW × Level Factor × Performance Multiplier × Eligible Days Factor

3. Role Contribution Weight (RCW):
   RCW = 0.4 + (0.2 × Weighted Score)
   Weighted Score = (F1 × 0.30) + (F2 × 0.25) + (F3 × 0.15) + (F4 × 0.15) + (F5 × 0.15)
   Where F1..F5 are scores from 1 to 5:
   - F1: Revenue generation (30%)
   - F2: Client outcome and delivery (25%)
   - F3: Risk and compliance protection (15%)
   - F4: Efficiency and enablement (15%)
   - F5: Brand and future growth (15%)

4. Initial Assessment Matrix:
   - Case Management: F1=3, F2=5, F3=4, F4=2, F5=3 -> Weighted Score = 3.50 -> RCW = 1.10
   - Sales and Counselling: F1=5, F2=3, F3=2, F4=2, F5=3 -> Weighted Score = 3.30 -> RCW = 1.06
   - Operations, Documentation & Admissions: F1=2, F2=4, F3=4, F4=3, F5=2 -> Weighted Score = 2.95 -> RCW = 0.99
   - IT and Technology: F1=2, F2=2, F3=4, F4=5, F5=3 -> Weighted Score = 2.90 -> RCW = 0.98
   - Marketing and Digital: F1=4, F2=1, F3=2, F4=2, F5=5 -> Weighted Score = 2.80 -> RCW = 0.96
   * IMPORTANT: Accounts, HR, Trainers, and Front Office are initially unassessed (pending admin assessment).

5. Validations & 11-Step Approval Workflow handling.
"""

import re
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

# ──────────────────────────────────────────────────────────────
# 1. Official Value Factor Weights & Formulas
# ──────────────────────────────────────────────────────────────

VALUE_FACTORS_WEIGHTS = {
    "F1": {"name": "Revenue Generation", "weight": 0.30, "description": "How directly does this role bring money into LEAMSS?"},
    "F2": {"name": "Client Outcome & Delivery", "weight": 0.25, "description": "How much does this role determine whether the client succeeds (visa, admission, score)?"},
    "F3": {"name": "Risk & Compliance Protection", "weight": 0.15, "description": "How much does this role protect LEAMSS from refunds, penalties, fraud and data breaches?"},
    "F4": {"name": "Efficiency & Enablement", "weight": 0.15, "description": "How much does this role make others faster, cheaper or better?"},
    "F5": {"name": "Brand & Future Growth", "weight": 0.15, "description": "How much does this role build reputation, pipeline, talent and long-term value?"},
}

EQUAL_SHARE_RATIO = 0.30  # 30%
CONTRIBUTION_SHARE_RATIO = 0.70  # 70%
DEFAULT_NRR_POOL_SHARE_PCT = 10.0  # Default % of surplus NRR allocated to Growth Pool


def compute_nrr_pool_budget(
    target_nrr: float,
    actual_nrr: float,
    pool_share_pct: float = DEFAULT_NRR_POOL_SHARE_PCT,
) -> Dict[str, Any]:
    """Computes Quarterly Growth Pool budget from Target NRR vs Actual NRR using Surplus Share.

    Formula:
      - Surplus NRR = max(0, Actual NRR - Target NRR)
      - Calculated Pool = Surplus NRR * (Pool Share % / 100)
      - Gate Met = Actual NRR > Target NRR (₹0 pool when Actual NRR <= Target NRR)
    """
    target_val = round(max(0.0, float(target_nrr or 0.0)), 2)
    actual_val = round(max(0.0, float(actual_nrr or 0.0)), 2)
    share_pct = round(max(0.0, min(100.0, float(pool_share_pct if pool_share_pct is not None else DEFAULT_NRR_POOL_SHARE_PCT))), 2)

    surplus = round(max(0.0, actual_val - target_val), 2)
    shortfall = round(max(0.0, target_val - actual_val), 2)
    gate_met = actual_val > target_val
    achievement_pct = round((actual_val / target_val) * 100.0, 2) if target_val > 0 else (100.0 if actual_val > 0 else 0.0)
    calculated_pool = round(surplus * (share_pct / 100.0), 2) if gate_met else 0.0

    return {
        "company_target_nrr": target_val,
        "actual_nrr": actual_val,
        "nrr_pool_share_pct": share_pct,
        "surplus_nrr": surplus,
        "shortfall_nrr": shortfall,
        "nrr_achievement_pct": achievement_pct,
        "nrr_gate_met": gate_met,
        "calculated_pool_amount": calculated_pool,
    }


def compute_policy_c_pool_budget(
    *,
    target_nrr: float,
    actual_nrr: float,
    operating_cost: float,
    direct_variable_cost: float,
    fixed_payroll: float,
    loss_carried_forward: float = 0.0,
    prev_quarter_guardrail_exceeded: bool = False,
) -> Dict[str, Any]:
    """Official LEAMSS Shared Success Incentive Policy v1.1 (Clauses C2, C3, C4, C5).

    C2 Definitions:
      - COP = NRR - OC - DVC
      - Business Reserve = 10% of NRR
      - DP = COP - Business Reserve - LCF
    C3 Pool Funding Rule:
      - Base Rate: 20% of DP if DP > 0
      - Accelerator: 25% of DP if NRR >= 110% of Quarterly Company Target
      - Cap: <= 50% of quarterly fixed payroll; excess split 50% Annual Loyalty Reserve / 50% LEAMSS
      - Care Fund: 3% of capped pool + equal 3% LEAMSS match
      - Zero/Negative DP: Pool = 0, |DP| -> LCF (up to 2 quarters)
    C4/C5 Guardrails:
      - Variable pay <= 15% of NRR (2 consecutive quarters > 15% triggers Incentive Council review)
      - One-Team Kicker disabled when NRR < 80% of target
    """
    nrr = round(max(0.0, float(actual_nrr or 0.0)), 2)
    target = round(max(0.0, float(target_nrr or 0.0)), 2)
    oc = round(max(0.0, float(operating_cost or 0.0)), 2)
    dvc = round(max(0.0, float(direct_variable_cost or 0.0)), 2)
    payroll = round(max(0.0, float(fixed_payroll or 0.0)), 2)
    lcf = round(max(0.0, float(loss_carried_forward or 0.0)), 2)

    cop = round(nrr - oc - dvc, 2)
    business_reserve = round(nrr * 0.10, 2)
    distributable_profit = round(cop - business_reserve - lcf, 2)

    achievement_pct = round((nrr / target) * 100.0, 2) if target > 0 else (100.0 if nrr > 0 else 0.0)
    accelerator_active = bool(target > 0 and nrr >= target * 1.10 and distributable_profit > 0)
    kicker_eligible = bool(target <= 0 or nrr >= target * 0.80)

    funding_rate_pct = 25.0 if accelerator_active else 20.0

    if distributable_profit <= 0:
        uncapped_pool = 0.0
        payroll_cap = round(payroll * 0.50, 2) if payroll > 0 else 0.0
        capped_pool = 0.0
        excess_above_cap = 0.0
        annual_loyalty_reserve = 0.0
        leamss_retained_excess = 0.0
        care_fund_from_pool = 0.0
        care_fund_leamss_match = 0.0
        net_distributable_pool = 0.0
        new_loss_to_carry_forward = round(abs(distributable_profit), 2)
    else:
        uncapped_pool = round(distributable_profit * (funding_rate_pct / 100.0), 2)
        payroll_cap = round(payroll * 0.50, 2) if payroll > 0 else uncapped_pool
        capped_pool = round(min(uncapped_pool, payroll_cap), 2) if payroll > 0 else uncapped_pool
        excess_above_cap = round(max(0.0, uncapped_pool - capped_pool), 2)
        annual_loyalty_reserve = round(excess_above_cap * 0.50, 2)
        leamss_retained_excess = round(excess_above_cap - annual_loyalty_reserve, 2)
        care_fund_from_pool = round(capped_pool * 0.03, 2)
        care_fund_leamss_match = care_fund_from_pool
        net_distributable_pool = round(max(0.0, capped_pool - care_fund_from_pool), 2)
        new_loss_to_carry_forward = 0.0

    combined_variable_pay = round(net_distributable_pool + dvc, 2)
    variable_pay_pct_of_nrr = round((combined_variable_pay / nrr) * 100.0, 2) if nrr > 0 else 0.0
    guardrail_15pct_exceeded = bool(nrr > 0 and variable_pay_pct_of_nrr > 15.0)
    council_review_required = bool(guardrail_15pct_exceeded and prev_quarter_guardrail_exceeded)

    return {
        "nrr": nrr,
        "company_target_nrr": target,
        "achievement_pct": achievement_pct,
        "operating_cost": oc,
        "direct_variable_cost": dvc,
        "fixed_payroll": payroll,
        "core_operating_profit": cop,
        "business_reserve": business_reserve,
        "loss_carried_forward": lcf,
        "distributable_profit": distributable_profit,
        "funding_rate_pct": funding_rate_pct,
        "accelerator_active": accelerator_active,
        "uncapped_pool": uncapped_pool,
        "payroll_cap": payroll_cap,
        "cap_applied": bool(payroll > 0 and uncapped_pool > payroll_cap),
        "capped_pool": capped_pool,
        "excess_above_cap": excess_above_cap,
        "annual_loyalty_reserve": annual_loyalty_reserve,
        "leamss_retained_excess": leamss_retained_excess,
        "care_fund_from_pool": care_fund_from_pool,
        "care_fund_leamss_match": care_fund_leamss_match,
        "total_care_fund": round(care_fund_from_pool + care_fund_leamss_match, 2),
        "net_distributable_pool": net_distributable_pool,
        "new_loss_to_carry_forward": new_loss_to_carry_forward,
        "combined_variable_pay": combined_variable_pay,
        "variable_pay_pct_of_nrr": variable_pay_pct_of_nrr,
        "guardrail_15pct_exceeded": guardrail_15pct_exceeded,
        "council_review_required": council_review_required,
        "kicker_eligible": kicker_eligible,
    }

# ──────────────────────────────────────────────────────────────
# 2. Initial Role Contribution Matrix
# ──────────────────────────────────────────────────────────────

INITIAL_ROLE_FAMILIES_MATRIX: Dict[str, Dict[str, Any]] = {
    "case_management": {
        "key": "case_management",
        "name": "Case Management",
        "roles_included": "PR, skilled, visa case owners, lodgement specialists",
        "F1": 3, "F2": 5, "F3": 4, "F4": 2, "F5": 3,
        "weighted_score": 3.50,
        "rcw": 1.10,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Initial Policy",
    },
    "sales": {
        "key": "sales",
        "name": "Sales and Counselling",
        "roles_included": "Sales consultants, counsellors, telecallers, branch sales",
        "F1": 5, "F2": 3, "F3": 2, "F4": 2, "F5": 3,
        "weighted_score": 3.30,
        "rcw": 1.06,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Initial Policy",
    },
    "operations": {
        "key": "operations",
        "name": "Operations, Documentation and Admissions",
        "roles_included": "Document verifiers, process executives, admissions coordinators",
        "F1": 2, "F2": 4, "F3": 4, "F4": 3, "F5": 2,
        "weighted_score": 2.95,
        "rcw": 0.99,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Initial Policy",
    },
    "it": {
        "key": "it",
        "name": "IT and Technology",
        "roles_included": "Software engineers, systems, developers, infra, cybersecurity",
        "F1": 2, "F2": 2, "F3": 4, "F4": 5, "F5": 3,
        "weighted_score": 2.90,
        "rcw": 0.98,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Initial Policy",
    },
    "marketing": {
        "key": "marketing",
        "name": "Marketing and Digital",
        "roles_included": "SEO, content, growth, campaign managers, social media",
        "F1": 4, "F2": 1, "F3": 2, "F4": 2, "F5": 5,
        "weighted_score": 2.80,
        "rcw": 0.96,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Initial Policy",
    },
    # ── OFFICIAL COUNCIL-ASSESSED ROLES (UPDATED POLICY) ──
    "accounts": {
        "key": "accounts",
        "name": "Accounts and Finance",
        "roles_included": "Accountants, finance officers, billing, audit, statutory",
        "F1": 2, "F2": 1, "F3": 5, "F4": 3, "F5": 1,
        "weighted_score": 2.20,
        "rcw": 0.84,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Policy",
    },
    "hr": {
        "key": "hr",
        "name": "Human Resources",
        "roles_included": "HR executives, recruiters, people ops, compliance",
        "F1": 1, "F2": 1, "F3": 4, "F4": 3, "F5": 4,
        "weighted_score": 2.20,
        "rcw": 0.84,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Policy",
    },
    "trainers": {
        "key": "trainers",
        "name": "Trainers (IELTS / PTE / Language)",
        "roles_included": "IELTS, PTE, TOEFL coaches, language & classroom trainers",
        "F1": 2, "F2": 4, "F3": 1, "F4": 1, "F5": 3,
        "weighted_score": 2.35,
        "rcw": 0.87,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Policy",
    },
    "front_office": {
        "key": "front_office",
        "name": "Front Office and Administration",
        "roles_included": "Front desk executives, receptionists, administration",
        "F1": 2, "F2": 2, "F3": 2, "F4": 2, "F5": 2,
        "weighted_score": 2.00,
        "rcw": 0.80,
        "is_assessed": True,
        "assessment_status": "APPROVED",
        "approved_by": "Incentive Council Policy",
    },
}

# Official proposed/default assessments for Accounts, HR, Trainers, Front Office
DEFAULT_PROPOSED_ASSESSMENTS = {
    "accounts": {"F1": 2, "F2": 1, "F3": 5, "F4": 3, "F5": 1},     # 2.20 -> RCW = 0.84
    "hr": {"F1": 1, "F2": 1, "F3": 4, "F4": 3, "F5": 4},           # 2.20 -> RCW = 0.84
    "trainers": {"F1": 2, "F2": 4, "F3": 1, "F4": 1, "F5": 3},     # 2.35 -> RCW = 0.87
    "front_office": {"F1": 2, "F2": 2, "F3": 2, "F4": 2, "F5": 2}, # 2.00 -> RCW = 0.80
}

DEFAULT_VALUE_FACTOR_WEIGHTS = {
    "F1": 0.30,
    "F2": 0.25,
    "F3": 0.15,
    "F4": 0.15,
    "F5": 0.15,
}

# ──────────────────────────────────────────────────────────────
# 3. Level Factors, Scorecard Structure & Multiplier Tables
# ──────────────────────────────────────────────────────────────

NOT_ELIGIBLE_LEVEL_CODE = "Not Eligible"

DEFAULT_LEVEL_FACTORS = [
    {
        "level_code": "L1",
        "level_name": "Intern, trainee (if eligible), associate, executive",
        "level_factor": 1.00,
        "is_eligible": True,
        "match_keywords": ["intern", "trainee", "associate", "executive", "case_manager", "case manager", "counsellor", "counselor", "developer", "accountant", "consultant", "specialist", "verifier", "doc_verifier"],
        "description": "Entry & core execution roles: Intern, trainee (if eligible), associate, executive",
    },
    {
        "level_code": "L2",
        "level_name": "Senior executive, senior counsellor, senior developer, senior accountant",
        "level_factor": 1.25,
        "is_eligible": True,
        "match_keywords": ["senior", "sr.", "sr"],
        "description": "Senior individual contributors: Senior executive, senior counsellor, senior developer, senior accountant",
    },
    {
        "level_code": "L3",
        "level_name": "Lead, manager, team leader, department head",
        "level_factor": 1.50,
        "is_eligible": True,
        "match_keywords": ["lead", "leader", "manager", "mgr", "team leader", "team lead", "department head", "dept head", "head"],
        "description": "Leadership & management roles: Lead, manager, team leader, department head",
    },
    {
        "level_code": NOT_ELIGIBLE_LEVEL_CODE,
        "level_name": "Director / Owner",
        "level_factor": 0.00,
        "is_eligible": False,
        "match_keywords": ["director", "owner", "admin_owner", "founder", "cofounder", "partner", "vp", "chief", "ceo", "cfo", "cto", "coo", "superadmin", "admin"],
        "description": "Not eligible; the owner's return comes from retained profit",
    },
]

DEFAULT_SCORECARD_STRUCTURE = [
    {
        "key": "role_kpis",
        "name": "Role KPIs",
        "weight": 50.0,
        "examples": "Department-specific KPIs in Part E",
    },
    {
        "key": "quality_and_compliance",
        "name": "Quality and Compliance",
        "weight": 20.0,
        "examples": "Error rate, client complaints, policy breaches, data handling",
    },
    {
        "key": "one_leamss_teamwork",
        "name": "One-LEAMSS Teamwork",
        "weight": 15.0,
        "examples": "Peer feedback from at least two other departments, handovers, helping others",
    },
    {
        "key": "discipline_and_learning",
        "name": "Discipline and Learning",
        "weight": 15.0,
        "examples": "Attendance excluding approved and statutory leave, portal and CRM hygiene, training completed",
    },
]

DEFAULT_PERFORMANCE_MULTIPLIERS = [
    {"grade": "A+", "min_score": 95.0, "max_score": 100.0, "multiplier": 1.30, "equal_share_eligible": True, "label": "Exceptional (95 to 100)", "color": "emerald"},
    {"grade": "A", "min_score": 85.0, "max_score": 94.99, "multiplier": 1.20, "equal_share_eligible": True, "label": "Above expectations (85 to 94)", "color": "teal"},
    {"grade": "B", "min_score": 70.0, "max_score": 84.99, "multiplier": 1.00, "equal_share_eligible": True, "label": "Meets expectations (70 to 84)", "color": "blue"},
    {"grade": "B-", "min_score": 60.0, "max_score": 69.99, "multiplier": 0.80, "equal_share_eligible": True, "label": "Below expectations (60 to 69)", "color": "amber"},
    {"grade": "C", "min_score": 50.0, "max_score": 59.99, "multiplier": 0.00, "equal_share_eligible": True, "label": "Equal Share only — no points share (50 to 59)", "color": "orange"},
    {"grade": "D", "min_score": 0.0, "max_score": 49.99, "multiplier": 0.00, "equal_share_eligible": False, "label": "Ineligible (< 50 or misconduct)", "color": "rose"},
]

DEFAULT_ELIGIBILITY_RULES = {
    "min_eligible_days_factor": 0.50,  # Minimum 50% eligible days on rolls in quarter required to participate
    "min_service_days": 30,  # D7: Must complete >= 30 days of service by quarter-end (else carries forward)
    "intern_equal_share_factor": 0.50,  # D7: Interns & trainees receive Equal Share at 50%
    "require_probation_completed": False,  # If False, joining employees participate pro-rated by Day Factor
    "exclude_suspended_employees": True,  # Disciplinary suspension disqualifies for quarter
    "active_status_required": True,
    "unused_pool_treatment": "ROLLOVER_NEXT_QUARTER",  # "ROLLOVER_NEXT_QUARTER" | "REALLOCATE_CONTRIBUTION"
}

# ──────────────────────────────────────────────────────────────
# 4. Mathematical Functions
# ──────────────────────────────────────────────────────────────

def compute_weighted_score(
    f1: float,
    f2: float,
    f3: float,
    f4: float,
    f5: float,
    weights: Optional[Dict[str, float]] = None,
) -> float:
    """
    Weighted Score = (F1 × w1) + (F2 × w2) + (F3 × w3) + (F4 × w4) + (F5 × w5)
    Default weights: F1=0.30, F2=0.25, F3=0.15, F4=0.15, F5=0.15.
    Each factor is between 1 and 5.
    """
    w = weights or DEFAULT_VALUE_FACTOR_WEIGHTS
    score = (
        (float(f1) * float(w.get("F1", 0.30)))
        + (float(f2) * float(w.get("F2", 0.25)))
        + (float(f3) * float(w.get("F3", 0.15)))
        + (float(f4) * float(w.get("F4", 0.15)))
        + (float(f5) * float(w.get("F5", 0.15)))
    )
    return round(score, 2)


def compute_rcw(weighted_score: float) -> float:
    """
    Role Contribution Weight (RCW) moderating formula:
    RCW = 0.4 + (0.2 × Weighted Score)
    """
    rcw = 0.4 + (0.2 * float(weighted_score))
    return round(rcw, 2)


def _matches_keyword(kw: str, combined_spaced: str, tokens: set) -> bool:
    kw_clean = re.sub(r"[^a-z0-9]+", " ", str(kw or "").lower()).strip()
    if not kw_clean:
        return False
    if " " in kw_clean:
        return kw_clean in combined_spaced
    return kw_clean in tokens


def resolve_employee_level(
    designation: Optional[str] = None,
    rbac_role: Optional[str] = None,
    role: Optional[str] = None,
    explicit_grade: Optional[str] = None,
    level_factors_table: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """
    Resolves an employee's position level code from explicit grade or position/role:
    - Not Eligible: Director / Owner (admin_owner, director, owner, founder, partner, vp, c-suite, admin)
    - L3: Lead, Manager, Team Leader, Department Head (hr_head, sales_head, ops_head, sales_manager, etc.)
    - L2: Senior Executive, Senior Counsellor, Senior Developer, Senior Accountant (and other Senior roles)
    - L1: Intern, Trainee (if eligible), Associate, Executive (default execution level)
    """
    table = level_factors_table or DEFAULT_LEVEL_FACTORS
    valid_codes = {str(lf.get("level_code", "")).upper(): str(lf.get("level_code", "")) for lf in table if lf.get("level_code")}

    if explicit_grade:
        g = str(explicit_grade).strip().upper()
        if g in valid_codes:
            return valid_codes[g]
        if g in ("L1", "L2", "L3"):
            return g
        if g in ("NOT ELIGIBLE", "NOT_ELIGIBLE", "INELIGIBLE", "NE", "N/A"):
            return NOT_ELIGIBLE_LEVEL_CODE

    desig_norm = str(designation or "").strip().lower()
    rbac_norm = str(rbac_role or "").strip().lower()
    role_norm = str(role or "").strip().lower()
    combined = f"{desig_norm} {rbac_norm} {role_norm}".strip()

    if not combined:
        return "L1"

    combined_spaced = re.sub(r"[^a-z0-9]+", " ", combined).strip()
    tokens = set(combined_spaced.split())
    combined_for_mgr = re.sub(r"\bcase manager\b", "case_worker", combined_spaced)
    tokens_for_l3 = set(combined_for_mgr.split())

    # Build keyword lookup from active policy table if available
    table_by_code = {str(lf.get("level_code", "")).upper(): lf for lf in table}

    # 1. Director / Owner -> Not Eligible
    ne_row = table_by_code.get(NOT_ELIGIBLE_LEVEL_CODE.upper(), {})
    ne_keywords = ne_row.get("match_keywords") or [
        "director", "owner", "founder", "cofounder", "partner",
        "vp", "chief", "ceo", "cfo", "cto", "coo", "superadmin",
        "admin owner", "super admin", "vice president", "c suite", "managing director", "executive director",
    ]
    for kw in ne_keywords:
        kw_low = str(kw).strip().lower()
        if kw_low == "admin":
            continue  # Handled below with staff-title guard
        if _matches_keyword(kw_low, combined_spaced, tokens):
            return ne_row.get("level_code") or NOT_ELIGIBLE_LEVEL_CODE

    admin_roles = {"admin", "superadmin", "super_admin", "admin_owner", "director", "owner"}
    if "admin" in [str(k).strip().lower() for k in ne_keywords] and (
        role_norm in admin_roles or rbac_norm in admin_roles
    ) and (
        not desig_norm or desig_norm in {"admin", "administrator", "owner", "director", "super admin", "admin owner"}
    ):
        return ne_row.get("level_code") or NOT_ELIGIBLE_LEVEL_CODE

    # 2. L3: Lead, Manager, Team Leader, Department Head
    if rbac_norm in {
        "hr_head", "hr_manager", "hr_admin", "sales_head", "sales_manager",
        "ops_head", "operations_head", "marketing_head", "accounts_head",
        "it_head", "case_manager_lead", "compliance_officer",
    } or role_norm in {"manager", "hr_head", "hr_manager", "hr_admin"}:
        return "L3"

    l3_row = table_by_code.get("L3", {})
    l3_keywords = l3_row.get("match_keywords") or [
        "head", "lead", "leader", "manager", "mgr",
        "team leader", "team lead", "department head", "dept head",
    ]
    if any(_matches_keyword(kw, combined_for_mgr, tokens_for_l3) for kw in l3_keywords):
        return "L3"

    # 3. L2: Senior Executive, Senior Counsellor, Senior Developer, Senior Accountant
    l2_row = table_by_code.get("L2", {})
    l2_keywords = l2_row.get("match_keywords") or ["senior", "sr.", "sr"]
    if any(_matches_keyword(kw, combined_spaced, tokens) for kw in l2_keywords):
        return "L2"

    # 4. L1: Intern, Trainee (if eligible), Associate, Executive (default)
    return "L1"


def resolve_level_factor(level_code_or_designation: Optional[str], level_factors_table: List[Dict[str, Any]]) -> float:
    """Resolves an employee's Level Factor from their grade or designation."""
    if not level_code_or_designation:
        return 1.00  # Default L1

    raw = str(level_code_or_designation).strip()
    upper = raw.upper()

    if upper in ("NOT ELIGIBLE", "NOT_ELIGIBLE", "INELIGIBLE", "NE", "N/A"):
        return 0.00

    # Exact level code match (L1..L3 or Not Eligible)
    for lf in level_factors_table:
        if str(lf.get("level_code", "")).upper() == upper:
            if lf.get("is_eligible") is False:
                return 0.00
            return float(lf.get("level_factor", 1.0))

    # Position / designation resolution
    resolved_code = resolve_employee_level(designation=raw, level_factors_table=level_factors_table)
    if resolved_code == NOT_ELIGIBLE_LEVEL_CODE:
        return 0.00

    for lf in level_factors_table:
        if str(lf.get("level_code", "")).upper() == resolved_code.upper():
            if lf.get("is_eligible") is False:
                return 0.00
            return float(lf.get("level_factor", 1.0))

    default_map = {"L1": 1.00, "L2": 1.25, "L3": 1.50, NOT_ELIGIBLE_LEVEL_CODE: 0.00}
    return default_map.get(resolved_code, 1.00)


def resolve_performance_slab(quarterly_score: float, slabs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolves full performance slab (multiplier, grade, label, equal_share_eligible) from quarterly score."""
    score = float(quarterly_score or 0.0)
    ordered = sorted(slabs or DEFAULT_PERFORMANCE_MULTIPLIERS, key=lambda s: float(s.get("min_score", 0.0)), reverse=True)

    for slab in ordered:
        min_s = float(slab.get("min_score", 0.0))
        max_s = float(slab.get("max_score", 100.0))
        # Allow inclusive upper check up to next slab boundary (e.g., 94.5 matches 85..94.99)
        if min_s <= score <= max_s or (min_s <= score < max_s + 1.0 and max_s < 100.0 and int(max_s) == max_s):
            return {
                "multiplier": float(slab.get("multiplier", 1.0)),
                "grade": slab.get("grade", "B"),
                "label": slab.get("label", ""),
                "equal_share_eligible": bool(slab.get("equal_share_eligible", float(slab.get("multiplier", 0.0)) > 0.0)),
            }

    if score >= 95.0:
        return {"multiplier": 1.30, "grade": "A+", "label": "Outstanding Performance", "equal_share_eligible": True}
    if score >= 85.0:
        return {"multiplier": 1.20, "grade": "A", "label": "Exceeds Expectations", "equal_share_eligible": True}
    if score >= 70.0:
        return {"multiplier": 1.00, "grade": "B", "label": "Meets Expectations", "equal_share_eligible": True}
    return {"multiplier": 0.00, "grade": "C", "label": "Below Threshold", "equal_share_eligible": False}


def resolve_performance_multiplier(quarterly_score: float, slabs: List[Dict[str, Any]]) -> Tuple[float, str, str]:
    """Resolves performance multiplier, grade, and label from the quarterly KPI score."""
    slab = resolve_performance_slab(quarterly_score, slabs)
    return slab["multiplier"], slab["grade"], slab["label"]


def compute_role_points(rcw: float, level_factor: float) -> int:
    """D4: Role Points = RCW × Level Factor × 100, rounded to the nearest 5."""
    raw = Decimal(str(float(rcw) * float(level_factor) * 100.0))
    rounded_five = (raw / Decimal("5")).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * Decimal("5")
    return int(rounded_five)


def compute_contribution_points(
    rcw: float,
    level_factor: float,
    performance_multiplier: float,
    eligible_days_factor: float,
) -> float:
    """D2: Your Points = Role Points × Performance % × Attendance %."""
    role_pts = compute_role_points(rcw, level_factor)
    cp = float(role_pts) * float(performance_multiplier) * float(eligible_days_factor)
    return round(cp, 4)


# ──────────────────────────────────────────────────────────────
# 5. Full Growth Pool Distribution Engine
# ──────────────────────────────────────────────────────────────

def calculate_growth_pool_distribution(
    total_pool_amount: float,
    employees_data: List[Dict[str, Any]],
    policy_config: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Runs the exact LEAMSS Shared Success Incentive Calculation:
    - Equal Share (30%) distributed pro-rata by Eligible Days Factor
    - Contribution Share (70%) distributed pro-rata by Contribution Points
    - Final Incentive = Equal Share + Contribution Share

    Validates:
    1. Equal Share + Contribution Share = Total Growth Pool
    2. Sum of distributed equal share = 30% of pool
    3. Sum of distributed contribution share = 70% of pool
    4. Ineligible employees receive 0
    """
    total_pool = round(max(0.0, float(total_pool_amount or 0.0)), 2)
    equal_split = float(policy_config.get("equal_share_split", EQUAL_SHARE_RATIO))
    contrib_split = float(policy_config.get("contribution_share_split", CONTRIBUTION_SHARE_RATIO))
    equal_pool_target = round(total_pool * equal_split, 2)
    if abs((equal_split + contrib_split) - 1.0) < 1e-4:
        contrib_pool_target = round(total_pool - equal_pool_target, 2)
    else:
        contrib_pool_target = round(total_pool * contrib_split, 2)

    # 1. Extract Approved Policy Rules
    rcw_matrix = policy_config.get("rcw_matrix", INITIAL_ROLE_FAMILIES_MATRIX)
    value_weights = policy_config.get("value_factor_weights", DEFAULT_VALUE_FACTOR_WEIGHTS)
    level_factors = policy_config.get("level_factors", DEFAULT_LEVEL_FACTORS)
    multiplier_slabs = policy_config.get("performance_multiplier_slabs", DEFAULT_PERFORMANCE_MULTIPLIERS)
    eligibility_rules = policy_config.get("eligibility_rules", DEFAULT_ELIGIBILITY_RULES)
    min_days_threshold = float(eligibility_rules.get("min_eligible_days_factor", 0.50))
    exclude_suspended = bool(eligibility_rules.get("exclude_suspended_employees", True))

    level_row_by_code = {str(lf.get("level_code", "")).upper(): lf for lf in level_factors}

    # Check if any role families are pending assessment
    pending_roles = [k for k, v in rcw_matrix.items() if not v.get("is_assessed") or v.get("rcw") is None]
    has_pending_assessments = len(pending_roles) > 0

    evaluated_employees = []
    sum_eligible_days_factors = 0.0
    sum_contribution_points = 0.0

    eligible_count = 0
    ineligible_count = 0

    # Pass 1: Determine Eligibility, RCW, Multipliers, and Contribution Points
    for emp in employees_data:
        emp_id = emp.get("id") or emp.get("user_id")
        emp_name = emp.get("name", "Unknown")
        dept_key = emp.get("department_key") or emp.get("department", "sales").lower()

        # Map department to role family
        role_assessment = rcw_matrix.get(dept_key) or rcw_matrix.get("sales")
        if role_assessment and all(role_assessment.get(f) is not None for f in ("F1", "F2", "F3", "F4", "F5")):
            ws_val = compute_weighted_score(
                role_assessment["F1"], role_assessment["F2"], role_assessment["F3"],
                role_assessment["F4"], role_assessment["F5"], weights=value_weights,
            )
            rcw_val = compute_rcw(ws_val)
        else:
            rcw_val = float(role_assessment.get("rcw")) if role_assessment and role_assessment.get("rcw") else 1.00
        is_role_assessed = bool(role_assessment and role_assessment.get("is_assessed"))

        # Level Code & Factor
        level_code = resolve_employee_level(
            designation=emp.get("designation"),
            rbac_role=emp.get("rbac_role"),
            role=emp.get("role"),
            explicit_grade=emp.get("level_grade") or emp.get("level_code"),
            level_factors_table=level_factors,
        )
        level_row = level_row_by_code.get(level_code.upper(), {})
        is_level_eligible = bool(level_row.get("is_eligible", level_code != NOT_ELIGIBLE_LEVEL_CODE))
        level_fac = resolve_level_factor(level_code, level_factors) if is_level_eligible else 0.0

        # Performance Score & Multiplier Slab (D5)
        kpi_score = float(emp.get("quarterly_kpi_score", emp.get("overall_score", 85.0)))
        has_proven_misconduct = bool(emp.get("has_proven_misconduct", False))
        slab = resolve_performance_slab(kpi_score, multiplier_slabs)
        perf_mult = 0.0 if has_proven_misconduct else slab["multiplier"]
        grade = "D" if has_proven_misconduct else slab["grade"]
        slab_equal_eligible = False if has_proven_misconduct else bool(slab["equal_share_eligible"])

        # Eligible Days Factor (D6 Attendance %)
        day_factor = float(emp.get("eligible_days_factor", emp.get("day_factor", 1.0)))
        day_factor = max(0.0, min(1.0, day_factor))

        # Check Eligibility (D7)
        is_suspended = bool(emp.get("is_suspended", False)) if exclude_suspended else False
        is_director_or_owner = (level_code == NOT_ELIGIBLE_LEVEL_CODE) or (not is_level_eligible)
        min_service_days = int(eligibility_rules.get("min_service_days", 30))
        service_days = emp.get("service_days_in_quarter")
        below_min_service = service_days is not None and float(service_days) < min_service_days
        carry_forward_days = float(service_days) if below_min_service else 0.0
        policy_ack_missing = emp.get("policy_acknowledged") is False
        misconduct_notice = bool(emp.get("misconduct_notice", False))

        is_intern_or_trainee = (
            "intern" in str(emp.get("employment_type", "")).lower()
            or "trainee" in str(emp.get("employment_type", "")).lower()
            or "intern" in str(emp.get("designation", "")).lower()
            or "trainee" in str(emp.get("designation", "")).lower()
        )
        intern_factor = float(eligibility_rules.get("intern_equal_share_factor", 0.50))
        equal_share_weight = round(day_factor * (intern_factor if is_intern_or_trainee else 1.0), 4)

        require_probation = bool(eligibility_rules.get("require_probation_completed", False))
        is_probation = bool(emp.get("is_probation", False)) or str(emp.get("probation_status", "")).lower() in ("probation", "on_probation", "pending")
        trainee_ineligible = (emp.get("incentive_eligible") is False) or (require_probation and is_probation)

        base_eligible = (
            not is_director_or_owner
            and not trainee_ineligible
            and not below_min_service
            and not policy_ack_missing
            and not misconduct_notice
            and not has_proven_misconduct
            and day_factor >= min_days_threshold
            and not is_suspended
            and emp.get("status", "active") == "active"
        )
        equal_share_eligible = base_eligible and slab_equal_eligible
        contrib_share_eligible = base_eligible and (perf_mult > 0.0) and (level_fac > 0.0)
        is_eligible = equal_share_eligible or contrib_share_eligible

        ineligibility_reasons = []
        if is_director_or_owner:
            ineligibility_reasons.append("Director / Owner position is not eligible for Growth Pool incentives")
        if trainee_ineligible:
            ineligibility_reasons.append("Trainee / probation eligibility requirement not met")
        if below_min_service:
            ineligibility_reasons.append(f"Completed {int(service_days)} days (< {min_service_days} days required; days carry forward to next quarter)")
        if policy_ack_missing:
            ineligibility_reasons.append("Policy acknowledgement not signed")
        if misconduct_notice:
            ineligibility_reasons.append("Serving notice period following termination for misconduct")
        if has_proven_misconduct:
            ineligibility_reasons.append("Proven misconduct during the quarter")
        if is_suspended:
            ineligibility_reasons.append("Active disciplinary suspension")
        if day_factor < min_days_threshold:
            ineligibility_reasons.append(f"Eligible Days Factor ({round(day_factor*100, 1)}%) below minimum threshold ({round(min_days_threshold*100, 1)}%)")
        if not slab_equal_eligible and perf_mult == 0.0:
            ineligibility_reasons.append(f"Quarterly Score ({kpi_score}/100) below incentive gate (Grade {grade})")
        elif not slab_equal_eligible:
            ineligibility_reasons.append(f"Equal Share ineligible for Grade {grade} ({kpi_score}/100)")

        if equal_share_eligible:
            sum_eligible_days_factors += equal_share_weight

        role_points = compute_role_points(rcw_val, level_fac) if is_level_eligible else 0
        if contrib_share_eligible:
            contrib_points = compute_contribution_points(rcw_val, level_fac, perf_mult, day_factor)
            sum_contribution_points += contrib_points
        else:
            contrib_points = 0.0

        if is_eligible:
            eligible_count += 1
        else:
            ineligible_count += 1

        evaluated_employees.append({
            "employee_id": emp_id,
            "name": emp_name,
            "email": emp.get("email"),
            "department": role_assessment.get("name", dept_key.title()) if role_assessment else dept_key.title(),
            "department_key": dept_key,
            "designation": emp.get("designation") or "Team Member",
            "level_code": level_code,
            "has_explicit_level": bool(emp.get("has_explicit_level", False)),
            "is_eligible": is_eligible,
            "equal_share_eligible": equal_share_eligible,
            "contrib_share_eligible": contrib_share_eligible,
            "ineligibility_reasons": ineligibility_reasons,
            "quarterly_kpi_score": kpi_score,
            "performance_grade": grade,
            "performance_multiplier": perf_mult,
            "rcw": rcw_val,
            "is_role_assessed": is_role_assessed,
            "level_factor": level_fac,
            "role_points": role_points,
            "eligible_days_factor": day_factor,
            "equal_share_weight": equal_share_weight,
            "carry_forward_days": carry_forward_days,
            "contribution_points": contrib_points,
            # Will be computed in Pass 2
            "equal_share_amount": 0.0,
            "contribution_share_amount": 0.0,
            "final_incentive_amount": 0.0,
        })

    sum_eligible_days_factors = round(sum_eligible_days_factors, 4)
    sum_contribution_points = round(sum_contribution_points, 4)

    # Pass 2: Calculate Exact Individual Payouts
    total_distributed_equal = 0.0
    total_distributed_contrib = 0.0

    department_summary: Dict[str, Dict[str, Any]] = {}
    for rk, r_meta in (rcw_matrix or INITIAL_ROLE_FAMILIES_MATRIX).items():
        department_summary[rk] = {
            "department_key": rk,
            "department_name": r_meta.get("name") or rk.replace("_", " ").title(),
            "total_employees": 0,
            "eligible_employees": 0,
            "sum_contribution_points": 0.0,
            "total_equal_share": 0.0,
            "total_contribution_share": 0.0,
            "total_payout": 0.0,
            "kpi_scores": [],
        }

    for emp in evaluated_employees:
        if emp["is_eligible"]:
            # Equal Share = (Pool × Equal Split) × (Equal Share Weight / Sum of Weights)
            if emp["equal_share_eligible"] and sum_eligible_days_factors > 0:
                eq_share = equal_pool_target * (emp["equal_share_weight"] / sum_eligible_days_factors)
            else:
                eq_share = 0.0

            # Contribution Share = (Pool × Contrib Split) × (Emp Points / Sum of Points)
            if emp["contrib_share_eligible"] and sum_contribution_points > 0:
                ct_share = contrib_pool_target * (emp["contribution_points"] / sum_contribution_points)
            else:
                ct_share = 0.0

            eq_share = round(eq_share, 2)
            ct_share = round(ct_share, 2)
            final_inc = round(eq_share + ct_share, 2)

            emp["equal_share_amount"] = eq_share
            emp["contribution_share_amount"] = ct_share
            emp["final_incentive_amount"] = final_inc

            total_distributed_equal += eq_share
            total_distributed_contrib += ct_share
        else:
            emp["equal_share_amount"] = 0.0
            emp["contribution_share_amount"] = 0.0
            emp["final_incentive_amount"] = 0.0

        # Rollup by department
        d_key = emp["department_key"]
        if d_key not in department_summary:
            department_summary[d_key] = {
                "department_key": d_key,
                "department_name": emp["department"],
                "total_employees": 0,
                "eligible_employees": 0,
                "sum_contribution_points": 0.0,
                "total_equal_share": 0.0,
                "total_contribution_share": 0.0,
                "total_payout": 0.0,
                "kpi_scores": [],
            }
        d_stat = department_summary[d_key]
        d_stat["total_employees"] += 1
        if emp["is_eligible"]:
            d_stat["eligible_employees"] += 1
            d_stat["sum_contribution_points"] += emp["contribution_points"]
            d_stat["total_equal_share"] += emp["equal_share_amount"]
            d_stat["total_contribution_share"] += emp["contribution_share_amount"]
            d_stat["total_payout"] += emp["final_incentive_amount"]
            d_stat["kpi_scores"].append(emp["quarterly_kpi_score"])

    # Finish department summaries
    dept_reports = []
    total_distributed_all = round(total_distributed_equal + total_distributed_contrib, 2)

    for d_key, d_stat in department_summary.items():
        avg_kpi = round(sum(d_stat["kpi_scores"]) / max(1, len(d_stat["kpi_scores"])), 1)
        dept_pct = round((d_stat["total_payout"] / max(1.0, total_distributed_all)) * 100.0, 1)
        dept_reports.append({
            "department_key": d_key,
            "department_name": d_stat["department_name"],
            "total_employees": d_stat["total_employees"],
            "eligible_employees": d_stat["eligible_employees"],
            "average_kpi_score": avg_kpi,
            "sum_contribution_points": round(d_stat["sum_contribution_points"], 2),
            "total_equal_share": round(d_stat["total_equal_share"], 2),
            "total_contribution_share": round(d_stat["total_contribution_share"], 2),
            "total_payout": round(d_stat["total_payout"], 2),
            "pool_share_percent": dept_pct,
        })

    # Sort department reports by total payout descending, then employee count descending, then name
    dept_reports.sort(key=lambda x: (-x["total_payout"], -x["total_employees"], x["department_name"]))

    # Sort employees by final incentive amount descending
    evaluated_employees.sort(key=lambda x: x["final_incentive_amount"], reverse=True)

    remaining_pool = round(total_pool - total_distributed_all, 2)

    # Validation Checks
    validations = {
        "pool_split_valid": round(equal_pool_target + contrib_pool_target, 2) == round(total_pool, 2),
        "equal_share_allocated_pct": round((total_distributed_equal / max(1.0, total_pool)) * 100.0, 1),
        "contribution_share_allocated_pct": round((total_distributed_contrib / max(1.0, total_pool)) * 100.0, 1),
        "total_allocated_pct": round((total_distributed_all / max(1.0, total_pool)) * 100.0, 1),
        "all_ineligible_zero": all(e["final_incentive_amount"] == 0.0 for e in evaluated_employees if not e["is_eligible"]),
        "has_pending_role_assessments": has_pending_assessments,
        "pending_role_families": pending_roles,
    }

    return {
        "status": "success",
        "total_growth_pool": total_pool,
        "equal_share_pool": equal_pool_target,
        "contribution_share_pool": contrib_pool_target,
        "total_distributed": total_distributed_all,
        "total_distributed_equal": round(total_distributed_equal, 2),
        "total_distributed_contrib": round(total_distributed_contrib, 2),
        "remaining_pool": remaining_pool,
        "total_employees": len(employees_data),
        "eligible_employees": eligible_count,
        "ineligible_employees": ineligible_count,
        "sum_eligible_days_factors": sum_eligible_days_factors,
        "sum_contribution_points": sum_contribution_points,
        "employees": evaluated_employees,
        "department_reports": dept_reports,
        "validations": validations,
    }
