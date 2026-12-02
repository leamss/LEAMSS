"""LEAMSS Payroll, Salary & Benefits Calculation Engine (Policy 8 Compliant).

All salary, statutory deduction (PF, ESI, Maharashtra PT, TDS Old/New Regime),
50% Code on Wages check, joining/exit pro-rata, 50% max deduction cap,
gratuity, statutory bonus, masking, PDF & Excel exports are computed server-side
from effective-dated statutory configurations.
"""
import io
import calendar
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple


# ════════════════════════════════════════════════════
# MASKING HELPERS
# ════════════════════════════════════════════════════

def mask_pan(val: Optional[str]) -> str:
    s = str(val or "").strip().upper()
    if not s:
        return "—"
    if len(s) <= 4:
        return "X" * len(s)
    return ("X" * (len(s) - 4)) + s[-4:]


def mask_uan(val: Optional[str]) -> str:
    s = str(val or "").strip()
    if not s:
        return "—"
    if len(s) <= 4:
        return "X" * len(s)
    return ("X" * (len(s) - 4)) + s[-4:]


def mask_bank_account(val: Optional[str]) -> str:
    s = str(val or "").strip()
    if not s:
        return "—"
    if len(s) <= 4:
        return "X" * len(s)
    return ("X" * (len(s) - 4)) + s[-4:]


# ════════════════════════════════════════════════════
# DEFAULT STATUTORY CONFIG, BENEFITS & POLICY 8
# ════════════════════════════════════════════════════

DEFAULT_STATUTORY_CONFIG: Dict[str, Any] = {
    "id": "stat-cfg-default-fy25-26",
    "version": 1,
    "financial_year": "2025-26",
    "effective_from": "2025-04-01",
    "status": "active",
    "company_info": {
        "name": "LEAMSS Private Limited",
        "address": "Thane West, Maharashtra 400601, India",
        "target_pay_day": "First working day of following month",
        "statutory_deadline_day": 7,
    },
    "working_day_basis": "calendar_days",  # calendar_days | fixed_30 | fixed_26
    "wage_code_50_rule_enabled": True,
    "wage_code_min_pct": 50.0,
    "max_deduction_cap_pct": 50.0,
    "pf": {
        "enabled": True,
        "wage_ceiling_inr": 15000,
        "employee_pct": 12.0,
        "employer_pct": 12.0,
        "employer_epf_pct": 3.67,
        "employer_eps_pct": 8.33,
        "enforce_cap_by_default": True,
    },
    "esi": {
        "enabled": True,
        "gross_ceiling_inr": 21000,
        "employee_pct": 0.75,
        "employer_pct": 3.25,
    },
    "professional_tax": {
        "enabled": True,
        "state": "Maharashtra",
        "feb_amount_inr": 300,
        "female_exempt_upto_inr": 25000,
        "slabs": [
            {"min_gross": 0, "max_gross": 7500, "amount_inr": 0, "gender": "all"},
            {"min_gross": 7501, "max_gross": 10000, "amount_inr": 175, "gender": "all"},
            {"min_gross": 10001, "max_gross": 99999999, "amount_inr": 200, "gender": "all"},
        ],
    },
    "income_tax": {
        "cess_pct": 4.0,
        "new_regime": {
            "standard_deduction_inr": 75000,
            "rebate_87a_limit_inr": 1200000,
            "marginal_relief_enabled": True,
            "slabs": [
                {"min": 0, "max": 400000, "rate_pct": 0.0},
                {"min": 400000, "max": 800000, "rate_pct": 5.0},
                {"min": 800000, "max": 1200000, "rate_pct": 10.0},
                {"min": 1200000, "max": 1600000, "rate_pct": 15.0},
                {"min": 1600000, "max": 2000000, "rate_pct": 20.0},
                {"min": 2000000, "max": 2400000, "rate_pct": 25.0},
                {"min": 2400000, "max": None, "rate_pct": 30.0},
            ],
        },
        "old_regime": {
            "standard_deduction_inr": 50000,
            "rebate_87a_limit_inr": 500000,
            "marginal_relief_enabled": False,
            "slabs": [
                {"min": 0, "max": 250000, "rate_pct": 0.0},
                {"min": 250000, "max": 500000, "rate_pct": 5.0},
                {"min": 500000, "max": 1000000, "rate_pct": 20.0},
                {"min": 1000000, "max": None, "rate_pct": 30.0},
            ],
        },
    },
    "gratuity": {
        "formula_numerator": 15,
        "formula_denominator": 26,
        "continuous_service_years": 5.0,
        "fixed_term_service_years": 1.0,
        "max_gratuity_inr": 2000000,
    },
    "statutory_bonus": {
        "enabled": True,
        "gross_eligibility_ceiling_inr": 21000,
        "calculation_wage_ceiling_inr": 7000,
        "default_bonus_pct": 8.33,
        "min_bonus_pct": 8.33,
        "max_bonus_pct": 20.0,
        "min_working_days_in_fy": 30,
    },
    "advance_policy": {
        "max_months_net_salary": 1.0,
        "interest_rate_pct": 0.0,
        "max_installments": 6,
        "max_approved_per_year": 1,
    },
}

DEFAULT_COMPANY_BENEFITS: List[Dict[str, Any]] = [
    {
        "id": "ben-group-medical",
        "code": "group_medical_insurance",
        "title": "Group Medical Insurance",
        "category": "Insurance",
        "available": True,
        "eligibility": "All confirmed full-time employees & immediate family from Date of Joining",
        "annual_limit_inr": 500000,
        "coverage_summary": "₹5,00,000 family floater cashless hospitalization + maternity & critical care cover",
        "description": "Company-sponsored Group Medical Insurance covering hospitalization, day-care procedures, and emergency cover.",
    },
    {
        "id": "ben-care-fund",
        "code": "care_fund_emergency",
        "title": "Care Fund for Emergencies",
        "category": "Emergency Support",
        "available": True,
        "eligibility": "All active LEAMSS employees facing verified medical or family emergencies",
        "annual_limit_inr": 100000,
        "coverage_summary": "Up to ₹1,00,000 discretionary hardship & medical emergency assistance",
        "description": "Interest-free emergency support grant / bridge aid approved jointly by HR Head and Management.",
    },
    {
        "id": "ben-learning-cert",
        "code": "learning_certification",
        "title": "Learning and Certification Reimbursement",
        "category": "Upskilling",
        "available": True,
        "eligibility": "All active employees post 3 months of service with manager approval",
        "annual_limit_inr": 25000,
        "coverage_summary": "Up to ₹25,000/year for job-relevant certifications, courses, and exams",
        "description": "Reimbursement of tuition/exam fees upon successful completion & invoice submission.",
    },
    {
        "id": "ben-april-review",
        "code": "annual_salary_review",
        "title": "Annual Salary Review (April)",
        "category": "Compensation",
        "available": True,
        "eligibility": "Employees who completed at least 6 months prior to April 1 review cycle",
        "annual_limit_inr": 0,
        "coverage_summary": "Annual performance-linked appraisal & compensation revision effective April 1",
        "description": "Structured annual compensation & grade revision governed by Policy 8.5 and Annexure 2 KPI Scorecards.",
    },
]

DEFAULT_POLICY_8_SECTIONS: List[Dict[str, str]] = [
    {
        "code": "8.1",
        "title": "Salary Payment",
        "content": (
            "1. Monthly salaries are disbursed strictly via bank transfer (NEFT/RTGS/IMPS) to the employee's verified salary bank account.\n"
            "2. Statutory payment compliance is on or before the 7th day of the following month.\n"
            "3. LEAMSS target payment date is the first working day of the following month.\n"
            "4. Digital payslips with full earnings, deductions, statutory details, and Net Pay in words are published on the Employee Portal for every payroll cycle."
        ),
    },
    {
        "code": "8.2",
        "title": "Salary Structure",
        "content": (
            "1. In accordance with the Code on Wages, Basic Pay, Dearness Allowance (DA), and Retaining Allowance must collectively constitute at least 50% of total remuneration.\n"
            "2. Where excluded allowances (HRA, Conveyance, Medical, Special Allowance, Other Allowances) exceed 50% of total remuneration, the excess amount is deemed added back to Wages for statutory PF, Gratuity, and Bonus calculations.\n"
            "3. A Chartered Accountant (CA) / Payroll Compliance review is triggered whenever statutory slabs, EPFO/ESIC ceilings, or Finance Act rules change."
        ),
    },
    {
        "code": "8.3",
        "title": "Statutory Benefits",
        "content": (
            "1. Provident Fund (EPF): Employee (12%) & Employer (12%) contributions per EPFO eligibility and wage ceiling rules.\n"
            "2. Employee State Insurance (ESI): Employee (0.75%) & Employer (3.25%) for eligible employees within the notified ₹21,000 gross ceiling.\n"
            "3. Gratuity: Computed per Payment of Gratuity formula (15/26 × Last Drawn Wages × Completed Years) for employees completing 5 years continuous service (or 1 year under Fixed-Term Employment rules).\n"
            "4. Professional Tax (PT): Deducted per Maharashtra state slabs (including ₹300 in February).\n"
            "5. Income Tax (TDS): Computed per employee's chosen tax regime, approved tax declarations, and applicable Financial Year slabs.\n"
            "6. Statutory Bonus: Payable to eligible employees under Payment of Bonus Act coverage (8.33% minimum to 20% maximum)."
        ),
    },
    {
        "code": "8.4",
        "title": "Deductions",
        "content": (
            "1. Only legally permitted deductions may be made from wages: statutory deductions (PF, ESI, PT, TDS), proportionate Loss of Pay (LWP) for absence from duty, approved salary advance recoveries, and verified recovery for employee-attributable loss after giving a written opportunity to explain.\n"
            "2. Maximum Deduction Ceiling: Total authorised deductions for any wage period shall not exceed 50% of earned gross wages.\n"
            "3. Any advance recovery exceeding the 50% monthly cap is deferred and rescheduled rather than silently deducted below the statutory floor."
        ),
    },
    {
        "code": "8.5",
        "title": "Company Benefits & Annual Review",
        "content": (
            "1. Salary Advance: Interest-free advance up to 1 month's net salary, recovered in up to 6 equal monthly instalments, limited to 1 approved advance per employee per year, subject to HR/Admin approval.\n"
            "2. Group Medical Insurance: Employer-funded family floater hospitalization cover.\n"
            "3. Care Fund: Discretionary emergency financial support for employees in verified medical/personal crisis.\n"
            "4. Learning & Certification Reimbursement: Annual upskilling reimbursement up to policy limits.\n"
            "5. Annual Salary Review: Conducted every April with versioned revision history and effective-date control."
        ),
    },
    {
        "code": "8.6",
        "title": "Equal Pay",
        "content": (
            "LEAMSS guarantees equal remuneration and identical pay structures for equal work or work of a similar nature. "
            "No discrimination is permitted on grounds of gender, including transgender identity, marital status, or personal background in recruitment, compensation, increments, bonuses, or promotions."
        ),
    },
]


# ════════════════════════════════════════════════════
# FORMATTING & TEXT HELPERS
# ════════════════════════════════════════════════════

def format_period_label(period: str) -> str:
    try:
        y, m = int(period[:4]), int(period[5:7])
        return f"{calendar.month_name[m]} {y}"
    except Exception:
        return period or ""


def fmt_inr(val: Any) -> str:
    try:
        n = int(round(float(val or 0)))
    except Exception:
        return "0"
    neg = n < 0
    s = str(abs(n))
    if len(s) <= 3:
        out = s
    else:
        last3 = s[-3:]
        rest = s[:-3]
        parts = []
        while len(rest) > 2:
            parts.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            parts.append(rest)
        out = ",".join(reversed(parts)) + "," + last3
    return f"-{out}" if neg else out


def inr_to_words(num: int) -> str:
    n = int(abs(round(float(num or 0))))
    if n == 0:
        return "Rupees Zero Only"
    ones = [
        "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
        "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
        "Seventeen", "Eighteen", "Nineteen",
    ]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def _below_1000(x: int) -> str:
        res = []
        if x >= 100:
            res.append(ones[x // 100] + " Hundred")
            x %= 100
        if x >= 20:
            res.append(tens[x // 10])
            x %= 10
        if x > 0:
            res.append(ones[x])
        return " ".join(res)

    parts = []
    crore = n // 10_000_000
    n %= 10_000_000
    lakh = n // 100_000
    n %= 100_000
    thousand = n // 1_000
    n %= 1_000
    if crore:
        parts.append(_below_1000(crore) + " Crore")
    if lakh:
        parts.append(_below_1000(lakh) + " Lakh")
    if thousand:
        parts.append(_below_1000(thousand) + " Thousand")
    if n:
        parts.append(_below_1000(n))
    return "Rupees " + " ".join(parts) + " Only"


def period_days(period: Optional[str], basis: str = "calendar_days", fallback: int = 30) -> Tuple[int, int]:
    """Return `(calendar_days_in_month, payroll_working_day_divisor)`."""
    cal_days = max(1, int(fallback or 30))
    try:
        if period and len(period) >= 7 and period[4] == "-":
            y, m = int(period[:4]), int(period[5:7])
            cal_days = calendar.monthrange(y, m)[1]
    except Exception:
        pass
    if basis == "fixed_30":
        return cal_days, 30
    if basis == "fixed_26":
        return cal_days, 26
    return cal_days, cal_days


def upcoming_payroll_date(ref_date: Optional[date] = None) -> Dict[str, str]:
    """Policy 8.1: Target payment = 1st working day of following month; deadline = 7th."""
    today = ref_date or datetime.now(timezone.utc).date()
    next_m = today.month + 1 if today.month < 12 else 1
    next_y = today.year if today.month < 12 else today.year + 1
    first_day = date(next_y, next_m, 1)
    # Shift Sat/Sun -> Monday
    wd = first_day.weekday()
    if wd == 5:
        target = date(next_y, next_m, 3)
    elif wd == 6:
        target = date(next_y, next_m, 2)
    else:
        target = first_day
    deadline = date(next_y, next_m, 7)
    return {
        "target_pay_date": target.isoformat(),
        "statutory_deadline_date": deadline.isoformat(),
        "next_period": f"{today.year:04d}-{today.month:02d}",
    }


# ════════════════════════════════════════════════════
# POLICY 8.2 (50% WAGE CODE RULE) & INCOME TAX
# ════════════════════════════════════════════════════

def sum_salary_components(comp: Dict[str, Any]) -> Dict[str, int]:
    basic = max(0, int(round(float(comp.get("basic", 0) or 0))))
    da = max(0, int(round(float(comp.get("da", 0) or 0))))
    retaining = max(0, int(round(float(comp.get("retaining_allowance", 0) or 0))))
    hra = max(0, int(round(float(comp.get("hra", 0) or 0))))
    conv = max(0, int(round(float(comp.get("conveyance", 0) or 0))))
    med = max(0, int(round(float(comp.get("medical_allowance", 0) or 0))))
    special = max(0, int(round(float(comp.get("special_allowance", 0) or 0))))
    lta = max(0, int(round(float(comp.get("lta", 0) or 0))))
    other = max(0, int(round(float(comp.get("other_allowances", 0) or 0))))
    overtime_default = max(0, int(round(float(comp.get("overtime", 0) or 0))))
    custom_total = sum(max(0, int(round(float(c.get("amount", 0) or 0)))) for c in (comp.get("custom") or []))
    fixed_gross = basic + da + retaining + hra + conv + med + special + lta + other + custom_total
    return {
        "basic": basic,
        "da": da,
        "retaining_allowance": retaining,
        "hra": hra,
        "conveyance": conv,
        "medical_allowance": med,
        "special_allowance": special,
        "lta": lta,
        "other_allowances": other,
        "overtime_default": overtime_default,
        "custom_total": custom_total,
        "fixed_gross": fixed_gross,
    }


def evaluate_wage_code_50_pct(comp: Dict[str, Any], stat_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Policy 8.2: Basic + DA + Retaining Allowance >= 50% of total remuneration.
    If excluded allowances exceed 50%, excess is added back to `statutory_wage_base_inr`.
    """
    cfg = stat_cfg or DEFAULT_STATUTORY_CONFIG
    enabled = bool(cfg.get("wage_code_50_rule_enabled", True))
    min_pct = float(cfg.get("wage_code_min_pct", 50.0) or 50.0)
    s = sum_salary_components(comp)
    core_wages = s["basic"] + s["da"] + s["retaining_allowance"]
    gross = s["fixed_gross"]
    excluded = max(0, gross - core_wages)

    if gross <= 0:
        return {
            "enabled": enabled,
            "compliant": True,
            "core_wages_inr": 0,
            "excluded_allowances_inr": 0,
            "core_wage_pct": 0.0,
            "excess_allowance_inr": 0,
            "statutory_wage_base_inr": 0,
        }

    core_pct = round((core_wages / float(gross)) * 100.0, 2)
    threshold_wages = int(round(gross * (min_pct / 100.0)))
    excess = max(0, threshold_wages - core_wages) if enabled else 0
    compliant = core_wages >= threshold_wages if enabled else True
    statutory_wage_base = core_wages + excess

    return {
        "enabled": enabled,
        "compliant": compliant,
        "core_wages_inr": core_wages,
        "excluded_allowances_inr": excluded,
        "core_wage_pct": core_pct,
        "excess_allowance_inr": excess,
        "statutory_wage_base_inr": statutory_wage_base,
    }


def calculate_income_tax_annual(
    annual_gross_inr: float,
    regime: str = "new",
    declaration: Optional[Dict[str, Any]] = None,
    stat_cfg: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Config-driven annual & monthly TDS computation supporting New & Old tax regimes."""
    cfg = (stat_cfg or DEFAULT_STATUTORY_CONFIG).get("income_tax") or DEFAULT_STATUTORY_CONFIG["income_tax"]
    reg_key = "old_regime" if (regime or "new").lower() == "old" else "new_regime"
    reg_cfg = cfg.get(reg_key) or DEFAULT_STATUTORY_CONFIG["income_tax"][reg_key]

    annual_gross = max(0, int(round(float(annual_gross_inr or 0))))
    if annual_gross == 0:
        return {
            "regime": "old" if reg_key == "old_regime" else "new",
            "annual_gross_inr": 0,
            "standard_deduction_inr": 0,
            "chapter_via_deductions_inr": 0,
            "taxable_income_inr": 0,
            "slab_tax_inr": 0,
            "rebate_87a_inr": 0,
            "cess_inr": 0,
            "annual_tax_inr": 0,
            "monthly_tds_inr": 0,
        }

    std_ded = int(reg_cfg.get("standard_deduction_inr", 75000 if reg_key == "new_regime" else 50000))
    dec = declaration or {}
    chapter_via = 0
    if reg_key == "old_regime":
        sec_80c = min(150000, max(0, int(round(float(dec.get("sec_80c_inr", 0) or 0)))))
        sec_80d = min(100000, max(0, int(round(float(dec.get("sec_80d_inr", 0) or 0)))))
        hra_ex = max(0, int(round(float(dec.get("hra_exemption_inr", 0) or 0))))
        nps_80ccd = min(50000, max(0, int(round(float(dec.get("nps_80ccd_inr", 0) or 0)))))
        home_loan = min(200000, max(0, int(round(float(dec.get("home_loan_interest_inr", 0) or 0)))))
        other_ex = max(0, int(round(float(dec.get("other_exemptions_inr", 0) or 0))))
        chapter_via = sec_80c + sec_80d + hra_ex + nps_80ccd + home_loan + other_ex
    else:
        # Employer NPS 80CCD(2) if declared is allowed even in new regime
        chapter_via = max(0, int(round(float(dec.get("employer_nps_80ccd2_inr", 0) or 0))))

    taxable = max(0, annual_gross - std_ded - chapter_via)
    slab_tax = 0.0
    for sl in (reg_cfg.get("slabs") or []):
        s_min = float(sl.get("min", 0) or 0)
        s_max = float(sl["max"]) if sl.get("max") is not None else float("inf")
        rate = float(sl.get("rate_pct", 0) or 0) / 100.0
        if taxable <= s_min:
            break
        band = max(0.0, min(float(taxable), s_max) - s_min)
        slab_tax += band * rate

    rebate_limit = float(reg_cfg.get("rebate_87a_limit_inr", 1200000 if reg_key == "new_regime" else 500000))
    rebate = 0.0
    tax_after_rebate = slab_tax
    if taxable <= rebate_limit:
        rebate = slab_tax
        tax_after_rebate = 0.0
    elif reg_cfg.get("marginal_relief_enabled"):
        excess = float(taxable) - rebate_limit
        if slab_tax > excess:
            rebate = slab_tax - excess
            tax_after_rebate = excess

    cess_pct = float(cfg.get("cess_pct", 4.0) or 4.0) / 100.0
    cess = tax_after_rebate * cess_pct
    annual_tax = int(round(tax_after_rebate + cess))
    monthly_tds = int(round(annual_tax / 12.0))

    return {
        "regime": "old" if reg_key == "old_regime" else "new",
        "annual_gross_inr": annual_gross,
        "standard_deduction_inr": std_ded,
        "chapter_via_deductions_inr": chapter_via,
        "taxable_income_inr": taxable,
        "slab_tax_inr": int(round(slab_tax)),
        "rebate_87a_inr": int(round(rebate)),
        "cess_inr": int(round(cess)),
        "annual_tax_inr": annual_tax,
        "monthly_tds_inr": monthly_tds,
    }


def compute_professional_tax(
    ded: Dict[str, Any],
    wage_base_inr: float,
    period: Optional[str] = None,
    gender: Optional[str] = None,
    stat_cfg: Optional[Dict[str, Any]] = None,
) -> int:
    if wage_base_inr <= 0:
        return 0
    cfg = stat_cfg or DEFAULT_STATUTORY_CONFIG
    pt_cfg = cfg.get("professional_tax") or DEFAULT_STATUTORY_CONFIG["professional_tax"]
    if not pt_cfg.get("enabled", True):
        return 0

    mode = ded.get("pt_mode") or "manual"
    if mode == "manual":
        return max(0, int(round(float(ded.get("professional_tax_inr", 200) or 0))))

    # Maharashtra PT slab lookup
    g = (gender or "").strip().lower()
    female_exempt = float(pt_cfg.get("female_exempt_upto_inr", 25000) or 0)
    if g == "female" and female_exempt > 0 and wage_base_inr <= female_exempt:
        return 0

    amt = 0
    for slab in (pt_cfg.get("slabs") or []):
        sg = (slab.get("gender") or "all").lower()
        if sg != "all" and sg != g:
            continue
        smin = float(slab.get("min_gross", 0) or 0)
        smax = float(slab.get("max_gross", 999999999) or 999999999)
        if smin <= wage_base_inr <= smax:
            amt = int(round(float(slab.get("amount_inr", 0) or 0)))
            break

    if amt > 0 and period and len(period) >= 7 and period[5:7] == "02":
        return int(pt_cfg.get("feb_amount_inr", 300) or 300)
    return amt


# ════════════════════════════════════════════════════
# STRUCTURE PREVIEW & FULL PAYSLIP ENGINE
# ════════════════════════════════════════════════════

def _resolve_statutory_policy(
    ded: Dict[str, Any],
    wage_rule: Dict[str, Any],
    fixed_gross: int,
    cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """Resolve EPFO PF, ESIC, PT, and TDS using Indian Government statutory rules by default."""
    pf_cfg = cfg.get("pf") or DEFAULT_STATUTORY_CONFIG["pf"]
    esi_cfg = cfg.get("esi") or DEFAULT_STATUTORY_CONFIG["esi"]
    stat_mode = ded.get("statutory_mode") or "govt_auto"

    pf_ceiling = int(pf_cfg.get("wage_ceiling_inr", 15000))
    pf_base = wage_rule["statutory_wage_base_inr"]
    pf_mandatory = 0 < pf_base <= pf_ceiling
    if stat_mode == "govt_auto":
        # Mandatory if wage <= 15,000; above 15,000 capped at 15,000 unless explicitly opted out
        pf_eligible = pf_cfg.get("enabled", True) and fixed_gross > 0 and (pf_mandatory or ded.get("pf_eligible", True))
        pf_cap = ded.get("pf_wage_cap", pf_cfg.get("enforce_cap_by_default", True))
        pf_emp_pct = float(pf_cfg.get("employee_pct", 12.0))
        pf_empr_pct = float(pf_cfg.get("employer_pct", 12.0))
    else:
        pf_eligible = pf_cfg.get("enabled", True) and fixed_gross > 0 and (pf_mandatory or ded.get("pf_eligible", True))
        pf_cap = ded.get("pf_wage_cap", pf_cfg.get("enforce_cap_by_default", True))
        pf_emp_pct = float(ded.get("pf_employee_pct", pf_cfg.get("employee_pct", 12.0)) or 0)
        pf_empr_pct = float(ded.get("pf_employer_pct", pf_cfg.get("employer_pct", 12.0)) or 0)

    esi_ceiling = int(esi_cfg.get("gross_ceiling_inr", 21000))
    esi_in_ceiling = 0 < fixed_gross <= esi_ceiling
    if stat_mode == "govt_auto":
        esi_eligible = esi_cfg.get("enabled", True) and esi_in_ceiling
        esi_emp_pct = float(esi_cfg.get("employee_pct", 0.75))
        esi_empr_pct = float(esi_cfg.get("employer_pct", 3.25))
    else:
        esi_eligible = esi_cfg.get("enabled", True) and esi_in_ceiling and ded.get("esi_eligible", True)
        esi_emp_pct = float(ded.get("esi_employee_pct", esi_cfg.get("employee_pct", 0.75)) or 0)
        esi_empr_pct = float(ded.get("esi_employer_pct", esi_cfg.get("employer_pct", 3.25)) or 0)

    return {
        "statutory_mode": stat_mode,
        "pf_mandatory": pf_mandatory,
        "pf_eligible": pf_eligible,
        "pf_ceiling": pf_ceiling,
        "pf_cap": pf_cap,
        "pf_emp_pct": pf_emp_pct,
        "pf_empr_pct": pf_empr_pct,
        "pf_reason": (
            f"Mandatory EPF (PF wage ≤ ₹{fmt_inr(pf_ceiling)})"
            if pf_mandatory else
            (f"EPF Capped at ₹{fmt_inr(pf_ceiling)} statutory limit" if (pf_eligible and pf_cap)
             else ("Voluntary Full-Wage EPF" if pf_eligible else f"Opted out (> ₹{fmt_inr(pf_ceiling)} limit)"))
        ),
        "esi_eligible": esi_eligible,
        "esi_ceiling": esi_ceiling,
        "esi_emp_pct": esi_emp_pct,
        "esi_empr_pct": esi_empr_pct,
        "esi_reason": (
            f"ESIC Covered (Gross ≤ ₹{fmt_inr(esi_ceiling)})"
            if esi_eligible else
            f"ESIC Exempt (Gross ₹{fmt_inr(fixed_gross)} > ₹{fmt_inr(esi_ceiling)} ceiling)"
        ),
    }


def compute_structure_summary(
    comp: Dict[str, Any],
    ded: Dict[str, Any],
    period: Optional[str] = None,
    stat_cfg: Optional[Dict[str, Any]] = None,
    declaration: Optional[Dict[str, Any]] = None,
    gender: Optional[str] = None,
) -> Dict[str, Any]:
    cfg = stat_cfg or DEFAULT_STATUTORY_CONFIG
    s = sum_salary_components(comp)
    wage_rule = evaluate_wage_code_50_pct(comp, cfg)
    gross_monthly = s["fixed_gross"]

    pol = _resolve_statutory_policy(ded, wage_rule, gross_monthly, cfg)
    pf_cfg = cfg.get("pf") or DEFAULT_STATUTORY_CONFIG["pf"]

    pf_base = wage_rule["statutory_wage_base_inr"]
    pf_wage = min(pf_base, pol["pf_ceiling"]) if pol["pf_cap"] else pf_base
    pf_emp_m = int(round(pf_wage * pol["pf_emp_pct"] / 100.0)) if pol["pf_eligible"] else 0
    pf_empr_m = int(round(pf_wage * pol["pf_empr_pct"] / 100.0)) if pol["pf_eligible"] else 0
    epf_share = float(pf_cfg.get("employer_epf_pct", 3.67))
    eps_share = float(pf_cfg.get("employer_eps_pct", 8.33))
    tot_empr_share = max(0.01, epf_share + eps_share)
    pf_employer_eps_m = int(round(pf_empr_m * (eps_share / tot_empr_share))) if pol["pf_eligible"] else 0
    pf_employer_epf_m = pf_empr_m - pf_employer_eps_m

    esi_emp_m = int(round(gross_monthly * pol["esi_emp_pct"] / 100.0)) if pol["esi_eligible"] else 0
    esi_empr_m = int(round(gross_monthly * pol["esi_empr_pct"] / 100.0)) if pol["esi_eligible"] else 0

    ded_pt = dict(ded)
    if pol["statutory_mode"] == "govt_auto" and "pt_mode" not in ded_pt:
        ded_pt["pt_mode"] = "auto_slab"
    pt_m = compute_professional_tax(ded_pt, gross_monthly, period=period, gender=gender, stat_cfg=cfg)

    manual_tds_explicit = int(round(float(ded.get("tds_inr", 0) or 0))) > 0 and ded.get("tds_mode") != "auto"
    tds_mode = "manual" if (ded.get("tds_mode") == "manual" or manual_tds_explicit) else (ded.get("tds_mode") or "auto")
    tax_regime = (declaration or {}).get("tax_regime") or ded.get("tax_regime") or "new"
    tds_info = calculate_income_tax_annual(gross_monthly * 12, regime=tax_regime, declaration=declaration, stat_cfg=cfg)
    tds_m = tds_info["monthly_tds_inr"] if tds_mode == "auto" else max(0, int(round(float(ded.get("tds_inr", 0) or 0))))

    custom_ded_m = sum(max(0, int(round(float(c.get("amount", 0) or 0)))) for c in (ded.get("custom_deductions") or []))
    total_ded_m = pf_emp_m + esi_emp_m + pt_m + tds_m + custom_ded_m
    net_in_hand_m = gross_monthly - total_ded_m
    ctc_monthly = gross_monthly + pf_empr_m + esi_empr_m

    return {
        "gross_monthly_inr": gross_monthly,
        "wage_code_50_check": wage_rule,
        "statutory_rules_applied": pol,
        "pf_eligible": pol["pf_eligible"],
        "pf_mandatory": pol["pf_mandatory"],
        "pf_employee_monthly_inr": pf_emp_m,
        "pf_employer_monthly_inr": pf_empr_m,
        "pf_employer_epf_monthly_inr": pf_employer_epf_m,
        "pf_employer_eps_monthly_inr": pf_employer_eps_m,
        "esi_eligible": pol["esi_eligible"],
        "esi_employee_monthly_inr": esi_emp_m,
        "esi_employer_monthly_inr": esi_empr_m,
        "professional_tax_inr": pt_m,
        "tds_monthly_inr": tds_m,
        "tds_mode": tds_mode,
        "tds_breakdown": tds_info,
        "custom_deductions_inr": custom_ded_m,
        "total_deductions_monthly_inr": total_ded_m,
        "net_in_hand_monthly_inr": net_in_hand_m,
        "ctc_monthly_inr": ctc_monthly,
        "ctc_annual_inr": ctc_monthly * 12,
    }


def _parse_iso_date(val: Any) -> Optional[date]:
    if not val:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val)[:10])
    except Exception:
        return None


def compute_joining_exit_proration(
    period: str,
    date_of_joining: Any = None,
    date_of_leaving: Any = None,
    working_day_basis: str = "calendar_days",
) -> Dict[str, Any]:
    """Compute active calendar days in `period` accounting for mid-month joining or exit."""
    py, pm = int(period[:4]), int(period[5:7])
    cal_days, divisor = period_days(period, basis=working_day_basis)
    p_start = date(py, pm, 1)
    p_end = date(py, pm, cal_days)

    doj = _parse_iso_date(date_of_joining)
    lwd = _parse_iso_date(date_of_leaving)

    if doj and doj > p_end:
        return {"cal_days": cal_days, "divisor": divisor, "eligible_days": 0, "inactive_days": cal_days, "proration_note": f"Joins after {period}"}
    if lwd and lwd < p_start:
        return {"cal_days": cal_days, "divisor": divisor, "eligible_days": 0, "inactive_days": cal_days, "proration_note": f"Exited before {period}"}

    active_start = max(p_start, doj) if doj else p_start
    active_end = min(p_end, lwd) if lwd else p_end
    if active_end < active_start:
        return {"cal_days": cal_days, "divisor": divisor, "eligible_days": 0, "inactive_days": cal_days, "proration_note": "No active service days in period"}

    active_cal_days = (active_end - active_start).days + 1
    inactive_cal_days = max(0, cal_days - active_cal_days)
    # Map proportionally if divisor differs (e.g. 26/30)
    eligible_days = round(divisor * (active_cal_days / float(cal_days)), 2) if cal_days > 0 else float(divisor)
    notes = []
    if doj and doj > p_start:
        notes.append(f"Mid-month join on {doj.isoformat()}")
    if lwd and lwd < p_end:
        notes.append(f"Last working day {lwd.isoformat()}")
    return {
        "cal_days": cal_days,
        "divisor": divisor,
        "active_calendar_days": active_cal_days,
        "eligible_days": eligible_days,
        "inactive_days": inactive_cal_days,
        "proration_note": "; ".join(notes),
    }


def compute_payslip_v2(
    structure: Dict[str, Any],
    attendance: Dict[str, Any],
    bonus_inr: int = 0,
    reimbursements_inr: int = 0,
    period: Optional[str] = None,
    stat_cfg: Optional[Dict[str, Any]] = None,
    employee: Optional[Dict[str, Any]] = None,
    declaration: Optional[Dict[str, Any]] = None,
    overtime_inr: int = 0,
    incentives_inr: int = 0,
    advance_recovery_inr: int = 0,
    custom_deduction_overrides: Optional[List[Dict[str, Any]]] = None,
    tds_override_inr: Optional[int] = None,
) -> Dict[str, Any]:
    """Full Policy 8 backend payroll calculation engine."""
    cfg = stat_cfg or DEFAULT_STATUTORY_CONFIG
    emp = employee or {}
    comp = structure.get("components", {}) or {}
    ded = structure.get("deductions", {}) or {}

    s = sum_salary_components(comp)
    wage_rule = evaluate_wage_code_50_pct(comp, cfg)
    fixed_gross = s["fixed_gross"]

    basis = cfg.get("working_day_basis", "calendar_days")
    if period and len(period) >= 7 and period[4] == "-":
        proration = compute_joining_exit_proration(
            period,
            date_of_joining=emp.get("date_of_joining"),
            date_of_leaving=emp.get("date_of_leaving") or emp.get("last_working_date") or emp.get("resignation_date"),
            working_day_basis=basis,
        )
        divisor = float(proration["divisor"])
        eligible_days = float(proration["eligible_days"])
        proration_note = proration.get("proration_note", "")
    else:
        divisor = float(int(attendance.get("working_days") or 30))
        eligible_days = divisor
        proration_note = ""

    lwp_days = max(0.0, float(attendance.get("lwp_days", 0) or 0))
    half_days = max(0.0, float(attendance.get("half_days", 0) or 0))
    effective_lwp = round(min(eligible_days, lwp_days + 0.5 * half_days), 2)
    paid_days = round(max(0.0, eligible_days - effective_lwp), 2)
    paid_ratio = (paid_days / divisor) if divisor > 0 else 0.0

    # Proportionate earned fixed salary components (accounts for DOJ/LWD proration AND LWP)
    earned_basic = int(round(s["basic"] * paid_ratio))
    earned_da = int(round(s["da"] * paid_ratio))
    earned_retaining = int(round(s["retaining_allowance"] * paid_ratio))
    earned_hra = int(round(s["hra"] * paid_ratio))
    earned_conv = int(round(s["conveyance"] * paid_ratio))
    earned_med = int(round(s["medical_allowance"] * paid_ratio))
    earned_special = int(round(s["special_allowance"] * paid_ratio))
    earned_lta = int(round(s["lta"] * paid_ratio))
    earned_other = int(round(s["other_allowances"] * paid_ratio))
    earned_custom = int(round(s["custom_total"] * paid_ratio))

    # LWP + pro-rata shortfall recorded cleanly
    lwp_per_day = (fixed_gross / divisor) if divisor > 0 else 0.0
    lwp_deduction = min(fixed_gross, int(round(lwp_per_day * effective_lwp)))
    proration_shortfall = min(fixed_gross, int(round(lwp_per_day * max(0.0, divisor - eligible_days))))

    # Active period fixed earnings reflect joining/exit proration; Gross shown on payslip for active period
    # Note: To match Indian corporate payslip accounting cleanly, fixed gross minus proration is active period gross,
    # while LWP deduction appears in Deductions (so Gross - Deductions == Net Pay identically!).
    period_fixed_gross = max(0, fixed_gross - proration_shortfall)
    earned_fixed_gross = max(0, period_fixed_gross - lwp_deduction)

    bonus_val = max(0, int(round(float(bonus_inr or 0))))
    incentive_val = max(0, int(round(float(incentives_inr or 0))))
    overtime_val = max(0, int(round(float(overtime_inr or s["overtime_default"] or 0))))
    reimb_val = max(0, int(round(float(reimbursements_inr or 0))))
    total_variable_incentives = bonus_val + incentive_val

    pol = _resolve_statutory_policy(ded, wage_rule, fixed_gross, cfg)
    pf_eligible = pol["pf_eligible"] and earned_fixed_gross > 0
    pf_emp = 0
    pf_employer = 0
    if pf_eligible:
        earned_stat_wage = int(round(wage_rule["statutory_wage_base_inr"] * paid_ratio))
        pf_wage = min(earned_stat_wage, pol["pf_ceiling"]) if pol["pf_cap"] else earned_stat_wage
        pf_emp = int(round(pf_wage * pol["pf_emp_pct"] / 100.0))
        pf_employer = int(round(pf_wage * pol["pf_empr_pct"] / 100.0))

    # Statutory ESI (eligible if full monthly gross <= 21,000; applied on earned wages + incentives/OT)
    esi_wage = earned_fixed_gross + total_variable_incentives + overtime_val
    esi_emp = 0
    esi_employer = 0
    if pol["esi_eligible"] and esi_wage > 0:
        esi_emp = int(round(esi_wage * pol["esi_emp_pct"] / 100.0))
        esi_employer = int(round(esi_wage * pol["esi_empr_pct"] / 100.0))

    # Professional Tax (Maharashtra slabs / manual; 0 if earned wage == 0)
    ded_pt = dict(ded)
    if pol["statutory_mode"] == "govt_auto" and "pt_mode" not in ded_pt:
        ded_pt["pt_mode"] = "auto_slab"
    pt = compute_professional_tax(
        ded_pt,
        earned_fixed_gross + total_variable_incentives + overtime_val,
        period=period,
        gender=emp.get("gender"),
        stat_cfg=cfg,
    )

    # Income Tax / TDS
    earned_wage_for_tax = earned_fixed_gross + total_variable_incentives + overtime_val
    manual_tds_explicit = int(round(float(ded.get("tds_inr", 0) or 0))) > 0 and ded.get("tds_mode") != "auto"
    eff_tds_mode = "manual" if (ded.get("tds_mode") == "manual" or manual_tds_explicit) else (ded.get("tds_mode") or "auto")
    if tds_override_inr is not None:
        tds = max(0, int(round(float(tds_override_inr))))
    elif earned_wage_for_tax <= 0:
        tds = 0
    elif eff_tds_mode == "auto":
        tax_regime = (declaration or {}).get("tax_regime") or ded.get("tax_regime") or "new"
        tds = calculate_income_tax_annual(
            earned_wage_for_tax * 12,
            regime=tax_regime,
            declaration=declaration,
            stat_cfg=cfg,
        )["monthly_tds_inr"]
    else:
        tds = max(0, int(round(float(ded.get("tds_inr", 0) or 0))))

    custom_items = [
        {"name": str(c.get("name") or "Other Deduction"), "amount": max(0, int(round(float(c.get("amount", 0) or 0))))}
        for c in (list(ded.get("custom_deductions") or []) + list(custom_deduction_overrides or []))
        if float(c.get("amount", 0) or 0) > 0
    ]
    raw_custom_total = sum(i["amount"] for i in custom_items)
    raw_adv_rec = max(0, int(round(float(advance_recovery_inr or 0))))

    # Policy 8.4: Maximum 50% deduction limit on earned wage period
    cap_pct = float(cfg.get("max_deduction_cap_pct", 50.0) or 50.0)
    earned_wage_base = earned_fixed_gross + total_variable_incentives + overtime_val
    max_allowed_non_lwp = int(round(earned_wage_base * (cap_pct / 100.0)))
    statutory_ded_total = pf_emp + esi_emp + pt + tds

    remaining_headroom = max(0, max_allowed_non_lwp - statutory_ded_total)
    capped_adv_rec = min(raw_adv_rec, remaining_headroom)
    remaining_after_adv = max(0, remaining_headroom - capped_adv_rec)
    capped_custom_total = min(raw_custom_total, remaining_after_adv)

    excess_adv_deferred = raw_adv_rec - capped_adv_rec
    excess_other_deferred = raw_custom_total - capped_custom_total
    excess_deferred_total = excess_adv_deferred + excess_other_deferred
    deduction_cap_applied = excess_deferred_total > 0 or (statutory_ded_total > max_allowed_non_lwp and earned_wage_base > 0)

    # Scale custom_items proportionally if capped by 50% rule so item sum matches capped_custom_total
    final_custom_items = []
    if capped_custom_total == raw_custom_total:
        final_custom_items = custom_items
    elif raw_custom_total > 0 and capped_custom_total > 0:
        leftover = capped_custom_total
        for idx, it in enumerate(custom_items):
            if idx == len(custom_items) - 1:
                amt = leftover
            else:
                amt = min(leftover, int(round(it["amount"] * (capped_custom_total / float(raw_custom_total)))))
            if amt > 0:
                final_custom_items.append({"name": it["name"], "amount": amt})
                leftover -= amt

    gross_earnings = period_fixed_gross + total_variable_incentives + overtime_val + reimb_val
    total_deductions = statutory_ded_total + lwp_deduction + capped_adv_rec + capped_custom_total
    net_pay = max(0, gross_earnings - total_deductions)

    # Active-period component breakdown (scaled if mid-month join/exit)
    active_ratio = (eligible_days / divisor) if divisor > 0 else 0.0
    earnings = {
        "basic": int(round(s["basic"] * active_ratio)),
        "da": int(round(s["da"] * active_ratio)),
        "retaining_allowance": int(round(s["retaining_allowance"] * active_ratio)),
        "hra": int(round(s["hra"] * active_ratio)),
        "conveyance": int(round(s["conveyance"] * active_ratio)),
        "medical_allowance": int(round(s["medical_allowance"] * active_ratio)),
        "special_allowance": int(round(s["special_allowance"] * active_ratio)),
        "lta": int(round(s["lta"] * active_ratio)),
        "other_allowances": int(round(s["other_allowances"] * active_ratio)) + int(round(s["custom_total"] * active_ratio)),
        "overtime": overtime_val,
        "incentives": incentive_val,
        "bonus": bonus_val,
        "reimbursements": reimb_val,
        "custom_total": int(round(s["custom_total"] * active_ratio)),
    }
    # Align basic/special rounding delta cleanly to period_fixed_gross if active
    comp_sum = (
        earnings["basic"] + earnings["da"] + earnings["retaining_allowance"]
        + earnings["hra"] + earnings["conveyance"] + earnings["medical_allowance"]
        + earnings["special_allowance"] + earnings["lta"] + earnings["other_allowances"]
    )
    if comp_sum != period_fixed_gross and period_fixed_gross > 0:
        earnings["special_allowance"] = max(0, earnings["special_allowance"] + (period_fixed_gross - comp_sum))

    deductions = {
        "pf_employee": pf_emp,
        "esi_employee": esi_emp,
        "professional_tax": pt,
        "tds": tds,
        "lwp_deduction": lwp_deduction,
        "advance_recovery": capped_adv_rec,
        "other_deductions": capped_custom_total,
        "custom_total": capped_custom_total,
        "custom_items": final_custom_items,
        "excess_recovery_deferred": excess_deferred_total,
        "excess_advance_deferred": excess_adv_deferred,
        "max_deduction_limit_inr": max_allowed_non_lwp,
        "deduction_cap_applied": deduction_cap_applied,
    }

    return {
        "earnings": earnings,
        "deductions": deductions,
        "gross_inr": gross_earnings,
        "earned_gross_inr": earned_fixed_gross + total_variable_incentives + overtime_val + reimb_val,
        "paid_days": paid_days,
        "working_days_divisor": int(divisor),
        "proration_note": proration_note,
        "wage_code_50_check": wage_rule,
        "total_deductions_inr": total_deductions,
        "net_pay_inr": net_pay,
        "pf_employer_inr": pf_employer,
        "esi_employer_inr": esi_employer,
    }


def compute_gratuity_estimate(employee: Dict[str, Any], structure: Optional[Dict[str, Any]], stat_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = (stat_cfg or DEFAULT_STATUTORY_CONFIG).get("gratuity") or DEFAULT_STATUTORY_CONFIG["gratuity"]
    doj = _parse_iso_date(employee.get("date_of_joining"))
    exit_d = _parse_iso_date(employee.get("date_of_leaving") or employee.get("last_working_date"))
    ref_d = exit_d or datetime.now(timezone.utc).date()

    service_days = max(0, (ref_d - doj).days) if doj else 0
    years_exact = round(service_days / 365.25, 2)
    # Gratuity Act rounding: >= 6 months above completed year rounds up
    completed_years = int(service_days // 365.25)
    rem_days = service_days - completed_years * 365.25
    gratuity_years = completed_years + (1 if rem_days >= 182 else 0)

    emp_type = (employee.get("employment_type") or "full_time").lower()
    req_years = float(cfg.get("fixed_term_service_years", 1.0) if "fixed" in emp_type or "contract" in emp_type else cfg.get("continuous_service_years", 5.0))
    eligible = years_exact >= req_years

    comp = (structure or {}).get("components") or {}
    wage_rule = evaluate_wage_code_50_pct(comp, stat_cfg)
    last_drawn_wage = wage_rule["statutory_wage_base_inr"] or int(comp.get("basic", 0) or 0) + int(comp.get("da", 0) or 0)

    num = int(cfg.get("formula_numerator", 15) or 15)
    den = int(cfg.get("formula_denominator", 26) or 26)
    raw_amt = int(round((last_drawn_wage * num * gratuity_years) / float(den))) if gratuity_years > 0 else 0
    max_cap = int(cfg.get("max_gratuity_inr", 2000000) or 2000000)
    capped_amt = min(raw_amt, max_cap)

    return {
        "employee_id": employee.get("id") or employee.get("employee_id"),
        "employee_code": employee.get("employee_id") or employee.get("id"),
        "name": employee.get("name") or employee.get("email"),
        "department": employee.get("department") or "—",
        "employment_type": emp_type,
        "date_of_joining": doj.isoformat() if doj else None,
        "service_years_exact": years_exact,
        "completed_years_rounded": gratuity_years,
        "required_years": req_years,
        "eligible": eligible,
        "last_drawn_wage_inr": last_drawn_wage,
        "estimated_gratuity_inr": capped_amt if eligible else 0,
        "accrued_estimate_inr": capped_amt,
    }


def compute_statutory_bonus_estimate(employee: Dict[str, Any], structure: Optional[Dict[str, Any]], worked_days_in_fy: int = 240, stat_cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = (stat_cfg or DEFAULT_STATUTORY_CONFIG).get("statutory_bonus") or DEFAULT_STATUTORY_CONFIG["statutory_bonus"]
    comp = (structure or {}).get("components") or {}
    s = sum_salary_components(comp)
    wage_rule = evaluate_wage_code_50_pct(comp, stat_cfg)
    ceiling = int(cfg.get("gross_eligibility_ceiling_inr", 21000) or 21000)
    calc_cap = int(cfg.get("calculation_wage_ceiling_inr", 7000) or 7000)
    pct = float(cfg.get("default_bonus_pct", 8.33) or 8.33)
    min_days = int(cfg.get("min_working_days_in_fy", 30) or 30)

    eligible = bool(cfg.get("enabled", True)) and 0 < s["fixed_gross"] <= ceiling and worked_days_in_fy >= min_days
    calc_wage = max(calc_cap, min(wage_rule["statutory_wage_base_inr"], s["fixed_gross"])) if s["fixed_gross"] > 0 else 0
    bonus_base = min(calc_wage, calc_cap) if calc_cap > 0 else calc_wage
    monthly_accrual = int(round(bonus_base * (pct / 100.0))) if eligible else 0
    annual_bonus = monthly_accrual * 12
    return {
        "employee_id": employee.get("id") or employee.get("employee_id"),
        "name": employee.get("name") or employee.get("email"),
        "department": employee.get("department") or "—",
        "fixed_gross_inr": s["fixed_gross"],
        "eligibility_ceiling_inr": ceiling,
        "worked_days_in_fy": worked_days_in_fy,
        "eligible": eligible,
        "bonus_pct": pct,
        "monthly_accrual_inr": monthly_accrual,
        "annual_bonus_inr": annual_bonus,
    }


# ════════════════════════════════════════════════════
# PAYSLIP ROWS, PDF & EXCEL EXPORTERS
# ════════════════════════════════════════════════════

def build_payslip_rows(payslip: Dict[str, Any]) -> Tuple[List[Tuple[str, Any]], List[Tuple[str, Any]]]:
    e = payslip.get("earnings") or {}
    d = payslip.get("deductions") or {}
    incentives_total = (
        float(e.get("incentives", 0) or 0)
        + float(e.get("bonus", 0) or 0)
    )
    raw_earnings = [
        ("Basic Salary", e.get("basic", 0)),
        ("Dearness Allowance (DA)", e.get("da", 0)),
        ("Retaining Allowance", e.get("retaining_allowance", 0)),
        ("House Rent Allowance (HRA)", e.get("hra", 0)),
        ("Conveyance Allowance", e.get("conveyance", 0)),
        ("Medical Allowance", e.get("medical_allowance", 0)),
        ("Special Allowance", e.get("special_allowance", 0)),
        ("Other Allowances", float(e.get("other_allowances", 0) or 0) + float(e.get("lta", 0) or 0)),
        ("Incentives / Bonuses", incentives_total),
        ("Overtime", e.get("overtime", 0)),
        ("Reimbursements", e.get("reimbursements", 0)),
    ]
    earnings_rows = [
        (lbl, val) for idx, (lbl, val) in enumerate(raw_earnings)
        if idx == 0 or float(val or 0) > 0
    ]

    other_ded = float(d.get("other_deductions", 0) if d.get("other_deductions") is not None else d.get("custom_total", 0) or 0)
    raw_deductions = [
        ("Employee PF", d.get("pf_employee", 0)),
        ("Employee ESI", d.get("esi_employee", 0)),
        ("Professional Tax", d.get("professional_tax", 0)),
        ("Income Tax / TDS", d.get("tds", 0)),
        ("LWP Deduction", d.get("lwp_deduction", 0)),
        ("Advance Recovery", d.get("advance_recovery", 0)),
        ("Other Deductions", other_ded),
    ]
    deduction_rows = [(lbl, val) for (lbl, val) in raw_deductions if float(val or 0) > 0]
    if not deduction_rows:
        deduction_rows = [("No Deductions Applicable", 0)]
    return earnings_rows, deduction_rows


def generate_payslip_pdf_bytes(payslip: Dict[str, Any], employee: Dict[str, Any], company_info: Optional[Dict[str, Any]] = None) -> bytes:
    """Corporate A4 PDF Payslip matching LEAMSS Policy 8 Section 6 spec."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.graphics.shapes import Drawing, Rect, String

    comp_meta = company_info or DEFAULT_STATUTORY_CONFIG["company_info"]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4,
        leftMargin=13 * mm, rightMargin=13 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
        title=f"LEAMSS Payslip - {payslip.get('period', '')}",
    )
    styles = getSampleStyleSheet()
    teal = colors.HexColor("#0e6065")
    slate_bg = colors.HexColor("#f8fafc")
    border_col = colors.HexColor("#cbd5e1")
    orange_bg = colors.HexColor("#fff7ed")
    orange_txt = colors.HexColor("#c2410c")
    dark_txt = colors.HexColor("#0f172a")
    muted_txt = colors.HexColor("#475569")

    s_title = ParagraphStyle("t", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=15, textColor=colors.white, leading=18)
    s_sub = ParagraphStyle("s", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, textColor=colors.HexColor("#fde68a"), leading=11)
    s_addr = ParagraphStyle("a", parent=styles["Normal"], fontName="Helvetica", fontSize=7.5, textColor=colors.HexColor("#ccfbf1"), leading=10)
    s_badge = ParagraphStyle("b", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, textColor=colors.white, alignment=2, leading=11)
    s_lbl = ParagraphStyle("l", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.8, textColor=muted_txt, leading=10)
    s_val = ParagraphStyle("v", parent=styles["Normal"], fontName="Helvetica", fontSize=8.8, textColor=dark_txt, leading=11.5)
    s_th = ParagraphStyle("th", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.8, textColor=teal, leading=11)
    s_td = ParagraphStyle("td", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=dark_txt, leading=11)
    s_td_r = ParagraphStyle("tdr", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=dark_txt, alignment=2, leading=11)
    s_tot = ParagraphStyle("tot", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=9, textColor=dark_txt, leading=11)
    s_tot_r = ParagraphStyle("totr", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=9, textColor=dark_txt, alignment=2, leading=11)
    s_net_l = ParagraphStyle("nl", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=11, textColor=orange_txt, leading=14)
    s_net_r = ParagraphStyle("nr", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=13, textColor=orange_txt, alignment=2, leading=15)
    s_foot = ParagraphStyle("f", parent=styles["Normal"], fontName="Helvetica", fontSize=7.5, textColor=muted_txt, alignment=1, leading=10.5)

    # Drawn LEAMSS Logo badge
    logo = Drawing(24, 24)
    logo.add(Rect(0, 0, 24, 24, rx=4, ry=4, fillColor=colors.HexColor("#f97316"), strokeColor=colors.white, strokeWidth=0.6))
    logo.add(String(12, 8, "L", fontName="Helvetica-Bold", fontSize=14, fillColor=colors.white, textAnchor="middle"))

    period = payslip.get("period", "")
    period_lbl = format_period_label(period)
    gen_dt = str(payslip.get("generated_at") or "")[:10] or "—"
    status_txt = str(payslip.get("status") or "draft").upper()
    att = payslip.get("attendance_summary") or {}
    paid_days = payslip.get("paid_days") if payslip.get("paid_days") is not None else max(0, (att.get("working_days", 30) - att.get("lwp_days", 0)))

    # Mask sensitive IDs strictly even if caller passed raw employee fields
    pan_masked = mask_pan(employee.get("pan_number"))
    uan_masked = mask_uan(employee.get("uan_number"))
    bank_masked = mask_bank_account(employee.get("bank_account_no"))
    emp_id_disp = employee.get("employee_id") or employee.get("id") or payslip.get("employee_id") or "—"
    doj_disp = str(employee.get("date_of_joining") or "—")[:10]

    story = []
    hdr_tbl = Table(
        [[
            logo,
            [
                Paragraph(comp_meta.get("name", "LEAMSS Private Limited").upper(), s_sub),
                Paragraph(comp_meta.get("address", "Thane West, Maharashtra, India"), s_addr),
                Paragraph(f"SALARY SLIP — {period_lbl.upper()}", s_title),
            ],
            [
                Paragraph(f"STATUS: {status_txt}", s_badge),
                Paragraph(f"Period: {period}", s_badge),
                Paragraph(f"Generated: {gen_dt}", s_badge),
            ],
        ]],
        colWidths=[12 * mm, 120 * mm, 52 * mm],
    )
    hdr_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), teal),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("ROUNDEDCORNERS", [5, 5, 5, 5]),
    ]))
    story.append(hdr_tbl)
    story.append(Spacer(1, 3.5 * mm))

    emp_info_rows = [
        [Paragraph("Employee Name", s_lbl), Paragraph(str(employee.get("name") or "—"), s_val),
         Paragraph("Employee ID", s_lbl), Paragraph(str(emp_id_disp), s_val)],
        [Paragraph("Department", s_lbl), Paragraph(str(employee.get("department") or "—"), s_val),
         Paragraph("Designation", s_lbl), Paragraph(str(employee.get("designation") or "—"), s_val)],
        [Paragraph("Date of Joining", s_lbl), Paragraph(doj_disp, s_val),
         Paragraph("PAN (Masked)", s_lbl), Paragraph(pan_masked, s_val)],
        [Paragraph("UAN (Masked)", s_lbl), Paragraph(uan_masked, s_val),
         Paragraph("Bank A/C (Masked)", s_lbl), Paragraph(f"{employee.get('bank_name') or ''} {bank_masked}".strip(), s_val)],
        [Paragraph("Paid Days / Working Days", s_lbl), Paragraph(f"{paid_days} / {att.get('working_days', 30)}", s_val),
         Paragraph("LWP Days & UTR", s_lbl), Paragraph(f"LWP: {att.get('lwp_days', 0)} · {payslip.get('payment_reference') or 'Pending'}", s_val)],
        [Paragraph("Attendance Breakdown", s_lbl), Paragraph(
            f"Present: {att.get('present_days', 0)} · Paid Leave: {att.get('paid_leave_days', 0)} · Half Days: {att.get('half_days', 0)}",
            s_val,
        ),
         Paragraph("Approved Overtime", s_lbl), Paragraph(f"{att.get('ot_hours', 0)} hrs", s_val)],
    ]
    emp_tbl = Table(emp_info_rows, colWidths=[38 * mm, 54 * mm, 38 * mm, 54 * mm])
    emp_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
        ("BOX", (0, 0), (-1, -1), 0.7, border_col),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e2e8f0")),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(emp_tbl)
    story.append(Spacer(1, 3.5 * mm))

    earnings_rows, deduction_rows = build_payslip_rows(payslip)
    max_len = max(len(earnings_rows), len(deduction_rows))
    comp_rows = [[
        Paragraph("EARNINGS", s_th), Paragraph("AMOUNT (Rs.)", ParagraphStyle("thr", parent=s_th, alignment=2)),
        Paragraph("DEDUCTIONS", s_th), Paragraph("AMOUNT (Rs.)", ParagraphStyle("thr2", parent=s_th, alignment=2)),
    ]]
    for i in range(max_len):
        e_lbl, e_val = earnings_rows[i] if i < len(earnings_rows) else ("", None)
        d_lbl, d_val = deduction_rows[i] if i < len(deduction_rows) else ("", None)
        comp_rows.append([
            Paragraph(e_lbl, s_td),
            Paragraph(f"Rs. {fmt_inr(e_val)}" if e_val is not None else "", s_td_r),
            Paragraph(d_lbl, s_td),
            Paragraph(f"Rs. {fmt_inr(d_val)}" if d_val is not None else "", s_td_r),
        ])
    comp_rows.append([
        Paragraph("Gross Earnings", s_tot),
        Paragraph(f"Rs. {fmt_inr(payslip.get('gross_inr', 0))}", s_tot_r),
        Paragraph("Total Deductions", s_tot),
        Paragraph(f"Rs. {fmt_inr(payslip.get('total_deductions_inr', 0))}", s_tot_r),
    ])

    comp_tbl = Table(comp_rows, colWidths=[56 * mm, 36 * mm, 56 * mm, 36 * mm])
    comp_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0fdfa")),
        ("BACKGROUND", (0, -1), (-1, -1), slate_bg),
        ("BOX", (0, 0), (-1, -1), 0.8, border_col),
        ("LINEBELOW", (0, 0), (-1, 0), 0.8, teal),
        ("LINEABOVE", (0, -1), (-1, -1), 0.8, teal),
        ("LINEBEFORE", (2, 0), (2, -1), 0.8, border_col),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#e2e8f0")),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(comp_tbl)
    story.append(Spacer(1, 3.5 * mm))

    net_pay = int(round(float(payslip.get("net_pay_inr", 0) or 0)))
    net_tbl = Table(
        [
            [Paragraph("NET SALARY PAYABLE", s_net_l), Paragraph(f"Rs. {fmt_inr(net_pay)}", s_net_r)],
            [Paragraph(f"In Words: {inr_to_words(net_pay)}", ParagraphStyle("nw", parent=s_val, fontName="Helvetica-Oblique", fontSize=8.5)), ""],
        ],
        colWidths=[116 * mm, 68 * mm],
    )
    net_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), orange_bg),
        ("BOX", (0, 0), (-1, -1), 0.9, colors.HexColor("#fdba74")),
        ("SPAN", (0, 1), (1, 1)),
        ("TOPPADDING", (0, 0), (-1, -1), 6.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(net_tbl)
    story.append(Spacer(1, 3 * mm))

    ded = payslip.get("deductions") or {}
    pf_empr = int(round(float(payslip.get("pf_employer_inr", 0) or 0)))
    esi_empr = int(round(float(payslip.get("esi_employer_inr", 0) or 0)))
    ctc_val = int(round(float(payslip.get("gross_inr", 0) or 0))) + pf_empr + esi_empr
    extra_note = ""
    if float(ded.get("excess_recovery_deferred", 0) or 0) > 0:
        extra_note = f" · Policy 8.4 (50% Cap): Rs. {fmt_inr(ded['excess_recovery_deferred'])} excess advance recovery deferred to next cycle."

    ctc_tbl = Table([[
        Paragraph(f"Employer PF: Rs. {fmt_inr(pf_empr)} · Employer ESI: Rs. {fmt_inr(esi_empr)} · Monthly CTC: Rs. {fmt_inr(ctc_val)}{extra_note}", s_val)
    ]], colWidths=[184 * mm])
    ctc_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), slate_bg),
        ("BOX", (0, 0), (-1, -1), 0.6, border_col),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(ctc_tbl)
    story.append(Spacer(1, 5 * mm))
    story.append(Paragraph(
        f"{comp_meta.get('name', 'LEAMSS Private Limited')} · System-generated digital payslip under LEAMSS Policy 8. Does not require signature.",
        s_foot,
    ))
    doc.build(story)
    return buf.getvalue()


def export_tabular_excel(title: str, headers: List[str], rows: List[List[Any]]) -> bytes:
    """Create styled .xlsx workbook in memory using openpyxl."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = Workbook()
    ws = wb.active
    ws.title = title[:31] or "Report"
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=13, color="0E6065")
    ws.append([f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"])
    ws.append([])
    ws.append(headers)
    hdr_row = ws.max_row
    fill = PatternFill("solid", fgColor="0E6065")
    hdr_font = Font(bold=True, color="FFFFFF")
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=hdr_row, column=col_idx)
        c.fill = fill
        c.font = hdr_font
        c.alignment = Alignment(horizontal="left", vertical="center")
    for r in rows:
        ws.append(r)
    for col in ws.columns:
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(42, max(12, max_len + 3))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def export_tabular_pdf(title: str, subtitle: str, headers: List[str], rows: List[List[Any]]) -> bytes:
    """Create landscape A4 ReportLab PDF table for any payroll report."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=10 * mm, title=title)
    styles = getSampleStyleSheet()
    teal = colors.HexColor("#0e6065")
    s_h = ParagraphStyle("rh", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=13, textColor=teal)
    s_sub = ParagraphStyle("rsub", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=colors.HexColor("#475569"))
    s_th = ParagraphStyle("rth", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=7.5, textColor=colors.white)
    s_td = ParagraphStyle("rtd", parent=styles["Normal"], fontName="Helvetica", fontSize=7.5, textColor=colors.HexColor("#0f172a"))

    story = [Paragraph(title, s_h), Paragraph(subtitle, s_sub), Spacer(1, 3 * mm)]
    tbl_data = [[Paragraph(str(h), s_th) for h in headers]]
    for row in rows[:500]:
        tbl_data.append([Paragraph(str(v if v is not None else "—"), s_td) for v in row])
    if len(tbl_data) == 1:
        tbl_data.append([Paragraph("No records", s_td)] + [Paragraph("", s_td) for _ in headers[1:]])

    avail_w = 277 * mm
    col_w = avail_w / max(1, len(headers))
    tbl = Table(tbl_data, colWidths=[col_w] * len(headers), repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), teal),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(tbl)
    doc.build(story)
    return buf.getvalue()
