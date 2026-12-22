"""LEAMSS Shared Success Incentive Policy v1.1 — Part I (I1–I6): Gates, Safeguards, Clawbacks & Legal Protections.

Encodes:
  - I1: Four Gates (Collection, Quality, Integrity, Company)
  - I2: Hold Periods (30d / agreement refund window for PR/visas; census/clawback for Edu; F3 for Hiring)
  - I3: Clawbacks (180-day window, exemptions for LEAMSS/goodwill/govt changes, 50% Code on Wages limit)
  - I4: Code on Wages 50% exclusion monitoring for CA/Accounts
  - I5: Exit Settlement Rules (good_leaver, death_or_disability, resignation_without_notice, misconduct_dismissal)
  - I6: Discretion & Change Control (prospective only, 30-day written notice + Incentive Council review)
"""
from typing import Dict, Any, List, Optional


def evaluate_four_gates(
    *,
    department: str,
    money_received_and_retained: bool = True,
    hold_period_ended: bool = True,
    recorded_in_crm: bool = True,
    quality_score: float = 75.0,
    integrity_inquiry_pending: bool = False,
    integrity_breach_proven: bool = False,
    company_gate_met: bool = True,
    is_pool_or_kicker: bool = False,
) -> Dict[str, Any]:
    """I1: Evaluate Collection, Quality, Integrity, and Company gates."""
    dept = (department or "").strip().lower()
    min_q = 70.0 if dept in ("sales", "case_management") else 60.0
    failures: List[str] = []

    collection_ok = bool(money_received_and_retained and hold_period_ended and recorded_in_crm)
    if not collection_ok:
        failures.append("Collection gate unmet (requires received & retained funds, ended hold period, and CRM record)")

    quality_ok = float(quality_score or 0.0) >= min_q
    if not quality_ok:
        failures.append(f"Quality gate unmet (score {quality_score} < {min_q})")

    integrity_status = "clear"
    if integrity_breach_proven:
        integrity_status = "forfeited"
        failures.append("Integrity gate failed: proven breach forfeits related incentives")
    elif integrity_inquiry_pending:
        integrity_status = "suspended_pending_inquiry"
        failures.append("Integrity gate: variable pay immediately suspended pending inquiry")

    company_ok = True if not is_pool_or_kicker else bool(company_gate_met)
    if not company_ok:
        failures.append("Company gate unmet for Growth Pool / One-Team Kicker")

    return {
        "all_gates_passed": len(failures) == 0,
        "collection_gate": collection_ok,
        "quality_gate": quality_ok,
        "min_quality_required": min_q,
        "integrity_status": integrity_status,
        "company_gate": company_ok,
        "failures": failures,
    }


def compute_hold_days(revenue_type: str, agreement_refund_window_days: int = 30) -> Dict[str, Any]:
    """I2: Hold periods before incentive release."""
    r_type = (revenue_type or "").strip().lower()
    if r_type in ("pr", "visa", "professional_fee", "professional_fees"):
        days = max(30, int(agreement_refund_window_days or 30))
        return {"revenue_type": r_type, "hold_days": days, "rule": "Later of 30 days from receipt or agreement refund window"}
    if r_type in ("education", "education_commission"):
        return {"revenue_type": r_type, "hold_days": None, "rule": "Until commission received and institution clawback/census period ends"}
    if r_type == "hiring_referral":
        return {"revenue_type": r_type, "hold_days": None, "rule": "50% on joining, 50% on probation confirmation (F3)"}
    return {"revenue_type": r_type, "hold_days": 30, "rule": "Standard 30-day hold"}


def evaluate_clawback(
    *,
    incentive_paid_inr: float,
    days_since_incentive_paid: int,
    caused_by_leamss_policy: bool = False,
    caused_by_approved_goodwill: bool = False,
    caused_by_govt_change: bool = False,
    employee_contributed_to_cause: bool = False,
    fixed_wages_inr: float = 0.0,
) -> Dict[str, Any]:
    """I3: Evaluate 180-day clawback eligibility and Code on Wages 50% deduction cap."""
    paid = round(max(0.0, float(incentive_paid_inr or 0.0)), 2)
    within_180 = int(days_since_incentive_paid or 0) <= 180
    exempt_reason = (caused_by_leamss_policy or caused_by_approved_goodwill or caused_by_govt_change) and not employee_contributed_to_cause

    if not within_180:
        return {"clawback_applicable": False, "recoverable_amount_inr": 0.0, "reason": "Outside 180-day clawback window"}
    if exempt_reason:
        return {"clawback_applicable": False, "recoverable_amount_inr": 0.0, "reason": "Exempt under I3 (LEAMSS decision, approved goodwill, or govt change)"}

    max_wage_deduction = round(max(0.0, float(fixed_wages_inr or 0.0)) * 0.50, 2)
    return {
        "clawback_applicable": True,
        "recoverable_amount_inr": paid,
        "recover_from": "future_variable_pay",
        "max_lawful_wage_deduction_50pct": max_wage_deduction,
        "reason": "Clawback applies within 180 days; adjust against future variable pay",
    }


def check_code_on_wages_50pct_cap(fixed_wages_inr: float, excluded_variable_pay_inr: float) -> Dict[str, Any]:
    """I4: Flag when excluded variable components exceed 50% of total remuneration."""
    wages = max(0.0, float(fixed_wages_inr or 0.0))
    var = max(0.0, float(excluded_variable_pay_inr or 0.0))
    total = round(wages + var, 2)
    half_total = round(total * 0.50, 2)
    excess = round(max(0.0, var - half_total), 2)
    return {
        "total_remuneration": total,
        "excluded_variable_pay": round(var, 2),
        "exceeds_50pct": excess > 0,
        "excess_treated_as_wages": excess,
    }


def evaluate_exit_settlement(
    *,
    exit_type: str,  # "good_leaver" | "death_or_disability" | "resignation_without_notice" | "misconduct_dismissal"
    met_role_incentives_inr: float = 0.0,
    pending_hold_role_incentives_inr: float = 0.0,
    completed_quarter_pool_inr: float = 0.0,
    current_quarter_prorata_pool_inr: float = 0.0,
    full_locked_months_in_quarter: int = 0,
    loyalty_reserve_balance_inr: float = 0.0,
) -> Dict[str, Any]:
    """I5: Exit settlement rules for role incentives, Growth Pool, and Loyalty Reserve."""
    et = (exit_type or "").strip().lower()
    met_role = round(max(0.0, float(met_role_incentives_inr or 0.0)), 2)
    pending_role = round(max(0.0, float(pending_hold_role_incentives_inr or 0.0)), 2)
    comp_pool = round(max(0.0, float(completed_quarter_pool_inr or 0.0)), 2)
    cur_pool = round(max(0.0, float(current_quarter_prorata_pool_inr or 0.0)), 2)
    res_bal = round(max(0.0, float(loyalty_reserve_balance_inr or 0.0)), 2)

    if et == "good_leaver":
        cur_pool_pay = cur_pool if int(full_locked_months_in_quarter or 0) >= 1 else 0.0
        return {
            "exit_type": et,
            "role_incentives_immediate": met_role,
            "role_incentives_post_hold_90d_window": pending_role,
            "growth_pool_payable": round(comp_pool + cur_pool_pay, 2),
            "loyalty_reserve_payable": res_bal,
            "loyalty_top_up_10pct": 0.0,
            "final_wage_settlement_working_days": 2,
        }
    if et == "death_or_disability":
        cur_pool_pay = cur_pool if int(full_locked_months_in_quarter or 0) >= 1 else 0.0
        top_up = round(res_bal * 0.10, 2)
        return {
            "exit_type": et,
            "payable_to": "nominee",
            "role_incentives_immediate": met_role,
            "role_incentives_post_hold_90d_window": pending_role,
            "growth_pool_payable": round(comp_pool + cur_pool_pay, 2),
            "loyalty_reserve_payable": round(res_bal + top_up, 2),
            "loyalty_top_up_10pct": top_up,
            "final_wage_settlement_working_days": 2,
        }
    if et == "resignation_without_notice":
        return {
            "exit_type": et,
            "role_incentives_immediate": met_role,
            "role_incentives_post_hold_90d_window": 0.0,  # Pending items lapse
            "growth_pool_payable": comp_pool,  # Current quarter not paid
            "loyalty_reserve_payable": 0.0,  # Forfeited
            "loyalty_top_up_10pct": 0.0,
            "final_wage_settlement_working_days": 2,
        }
    if et == "misconduct_dismissal":
        return {
            "exit_type": et,
            "role_incentives_immediate": 0.0,
            "role_incentives_post_hold_90d_window": 0.0,
            "growth_pool_payable": 0.0,
            "loyalty_reserve_payable": 0.0,
            "loyalty_top_up_10pct": 0.0,
            "final_wage_settlement_working_days": 2,
            "note": "Statutory wages paid as required by law; misconduct-related items & reserve forfeited",
        }
    raise ValueError(f"Unsupported exit_type '{exit_type}'")


def validate_policy_change(
    *,
    is_prospective: bool,
    notice_days: int,
    council_reviewed: bool,
    reduces_already_earned: bool = False,
) -> Dict[str, Any]:
    """I6: Discretion & change control validation."""
    errors: List[str] = []
    if reduces_already_earned:
        errors.append("Cannot reduce an incentive that has already been earned (I6)")
    if not is_prospective:
        errors.append("Changes to rates, targets, or weights may be applied prospectively only")
    if int(notice_days or 0) < 30:
        errors.append("Requires at least 30 days' written notice on the portal")
    if not council_reviewed:
        errors.append("Requires Incentive Council review")
    return {"valid": len(errors) == 0, "errors": errors}
