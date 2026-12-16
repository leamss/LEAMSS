"""LEAMSS Shared Success Incentive Policy v1.1 — Part J (J1–J5): Payment Calendar, Governance & Disputes.

Encodes:
  - J1: Payment Calendar (25th calc / 7th salary; 30d/45d quarterly; 31 March/April loyalty; 15d partner)
  - J2: Incentive Council composition, cadence (monthly in pilot, quarterly after), public pool summary
  - J3: Dispute SLA (15d to raise, 5 working days Manager, 15 working days Council, Grievance Policy)
  - J4: Roll-out Plan (Pilot 90d / shadow mode, Calibrate 60-90d, Full adoption, Annual review April)
  - J5: Policy Acknowledgement gate for employees & partners
"""
from typing import Dict, Any, List


J1_PAYMENT_CALENDAR = {
    "monthly_role_incentives": {"calculated_by": "25th of following month", "paid_by": "With salary by 7th of next month"},
    "quarterly_pool_kicker_kpi": {"calculated_by": "Within 30 days of quarter end", "paid_by": "Within 45 days of quarter end"},
    "annual_loyalty_reserve": {"calculated_by": "31 March", "paid_by": "With April salary"},
    "partner_commissions": {"calculated_by": "Monthly statement", "paid_by": "Within 15 days of eligibility"},
}

J2_INCENTIVE_COUNCIL = {
    "members": [
        {"role": "Director (Chair)", "responsibility": "Final approval of budget and targets"},
        {"role": "HR Manager", "responsibility": "Scorecards, eligibility, and records"},
        {"role": "Accountant", "responsibility": "Financial figures and pool calculation"},
        {"role": "Elected Employee Rep (Front-line)", "responsibility": "Team voice, transparency, dispute review (1-year term)"},
        {"role": "Elected Employee Rep (Support)", "responsibility": "Team voice, transparency, dispute review (1-year term)"},
    ],
    "cadence": {"pilot": "monthly", "post_pilot": "quarterly"},
}

J4_ROLLOUT_PHASES = [
    {"phase": "pilot", "timing": "First 90 days", "shadow_mode_month_1": True, "actions": "Run all streams; shadow mode in month 1, pay from first full quarter"},
    {"phase": "calibrate", "timing": "Days 60 to 90", "actions": "Review C4 affordability, matrix weights, KPIs; adjust prospectively"},
    {"phase": "full_adoption", "timing": "From next quarter", "actions": "Publish v1.1 and automate portal workflows"},
    {"phase": "annual_review", "timing": "Every April", "actions": "Full review including Growth Units readiness"},
]


def build_public_pool_summary(policy_c: Dict[str, Any]) -> Dict[str, Any]:
    """J2: Quarterly summary published to all employees (individual payouts remain confidential)."""
    pc = policy_c or {}
    return {
        "nrr": pc.get("nrr", 0.0),
        "core_operating_profit": pc.get("core_operating_profit", 0.0),
        "business_reserve": pc.get("business_reserve", 0.0),
        "loss_carried_forward": pc.get("loss_carried_forward", 0.0),
        "distributable_profit": pc.get("distributable_profit", 0.0),
        "net_distributable_pool": pc.get("net_distributable_pool", 0.0),
        "individual_payouts_confidential": True,
    }


def evaluate_dispute_timeline(days_since_statement: int, worker_count: int = 15) -> Dict[str, Any]:
    """J3: Validate 15-day filing window and return statutory escalation SLAs."""
    within_window = int(days_since_statement or 0) <= 15
    return {
        "within_15_day_window": within_window,
        "step_1_manager_sla_working_days": 5,
        "step_2_council_sla_working_days": 15,
        "step_3_body": "Statutory Grievance Redressal Committee" if int(worker_count or 0) >= 20 else "Grievance Policy",
        "statutory_remedies_preserved": True,
    }


def check_policy_acknowledgement(acknowledged: bool, role_or_type: str = "employee") -> Dict[str, Any]:
    """J5: Employee or partner must acknowledge the policy before becoming eligible."""
    return {
        "subject_type": role_or_type,
        "acknowledged": bool(acknowledged),
        "eligible": bool(acknowledged),
        "reason": "" if acknowledged else "Policy acknowledgement required under J5 / Annexure 3 before eligibility",
    }


ANNEXURE_3_POLICY_VERSION = "1.1"
ANNEXURE_3_ACKNOWLEDGEMENT_TEXT = (
    "I, {name} ({subject_label} ID {subject_id}), confirm that I have read and understood the "
    "LEAMSS Shared Success Incentive Policy, Version 1.1. I understand how incentives are earned, "
    "held, paid and adjusted. I agree to record all work in the LEAMSS CRM and portal, to collect "
    "client money only through official LEAMSS channels, and never to make false promises to clients. "
    "I understand that my fixed salary is not affected by company results, and that I may raise any "
    "dispute through the process in Part J."
)


def build_annexure_3_acknowledgement_record(
    *,
    user_id: str,
    name: str,
    subject_id: str,
    subject_type: str = "employee",
    signature: str,
    acknowledged_date: str,
) -> Dict[str, Any]:
    """Annexure 3: Build a signed policy acknowledgement record."""
    if not (signature or "").strip():
        raise ValueError("Signature is required for Annexure 3 acknowledgement")
    s_type = "Partner" if str(subject_type).strip().lower() == "partner" else "Employee"
    rendered = ANNEXURE_3_ACKNOWLEDGEMENT_TEXT.format(
        name=(name or "").strip(),
        subject_label=s_type,
        subject_id=(subject_id or user_id).strip(),
    )
    return {
        "user_id": user_id,
        "name": (name or "").strip(),
        "subject_type": s_type.lower(),
        "subject_id": (subject_id or user_id).strip(),
        "policy_version": ANNEXURE_3_POLICY_VERSION,
        "statement_text": rendered,
        "signature": signature.strip(),
        "acknowledged_date": acknowledged_date,
        "policy_acknowledged": True,
    }
