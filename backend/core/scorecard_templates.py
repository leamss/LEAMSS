"""Annexure 2: Quarterly Scorecard Templates & Department Activity Engine

Defines official templates for:
- 9 Department Role KPIs (50 Points)
  * Sales (50)
  * Case Management (50)
  * Operations (50)
  * Marketing (50)
  * IT (50)
  * Accounts (50)
  * HR (50)
  * Trainers (50)
  * Front Office (50)

- Common KPIs (50 Points)
  1. Quality and Compliance (20)
  2. One-LEAMSS Teamwork (15)
  3. Discipline and Learning (15)

Total Score = Role KPIs (50) + Common KPIs (50) = 100 Points.
"""

from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from core.database import (
    db, sales_col, cases_col, tickets_col, documents_col,
    surveys_col, sales_targets_col, users_col, scorecards_col,
    scorecard_overrides_col, growth_pool_policy_col,
)
from core.growth_pool_engine import (
    DEFAULT_SCORECARD_STRUCTURE, DEFAULT_PERFORMANCE_MULTIPLIERS,
    resolve_performance_slab,
)

# ──────────────────────────────────────────────────────────────
# 1. Official Department Role KPI Templates (Annexure 2)
# ──────────────────────────────────────────────────────────────

ANNEXURE_2_DEPARTMENT_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "sales": {
        "department_key": "sales",
        "department_name": "Sales",
        "icon": "TrendingUp",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "collections",
                "label": "Collections against target",
                "max_points": 20.0,
                "type": "higher",
                "unit": "₹",
                "default_target": 1500000.0,
                "default_actual": 1380000.0,
                "description": "Total gross client collections and stage payments received against sales quota.",
                "activity_source": "Actual stage payments & collections recorded in Sales/Payments module.",
            },
            {
                "key": "conversion_rate",
                "label": "Conversion rate",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 15.0,
                "default_actual": 14.2,
                "description": "Percentage of assigned leads converted to paying retained clients.",
                "activity_source": "Lead pipeline conversion ratio from Leads & CRM module.",
            },
            {
                "key": "followup_compliance",
                "label": "Follow-up compliance",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 95.0,
                "default_actual": 96.5,
                "description": "Adherence to mandatory client follow-up SLAs and timely call logging.",
                "activity_source": "Follow-up activity logs, reminders, and CRM interaction logs.",
            },
            {
                "key": "refund_rate",
                "label": "Refund rate",
                "max_points": 10.0,
                "type": "lower",
                "unit": "%",
                "default_target": 3.0,
                "default_actual": 1.2,
                "description": "Percentage of deals requested for refund or disputed due to mis-selling.",
                "activity_source": "Refund claims and dispute logs in Accounts/Refunds module.",
            },
        ],
    },

    "case_management": {
        "department_key": "case_management",
        "department_name": "Case Management",
        "icon": "Briefcase",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "sla_adherence",
                "label": "SLA adherence",
                "max_points": 15.0,
                "type": "higher",
                "unit": "%",
                "default_target": 95.0,
                "default_actual": 96.0,
                "description": "Timely processing and submission of case stages within committed milestones.",
                "activity_source": "Case deadline adherence and milestone tracking in Cases module.",
            },
            {
                "key": "error_free_lodgements",
                "label": "Error-free lodgements",
                "max_points": 15.0,
                "type": "higher",
                "unit": "%",
                "default_target": 98.0,
                "default_actual": 97.5,
                "description": "Percentage of visa/skills assessment files lodged without application defects.",
                "activity_source": "Case review audits and lodging QA verification checklist.",
            },
            {
                "key": "rfi_rate_leamss_error",
                "label": "RFI rate due to LEAMSS error",
                "max_points": 10.0,
                "type": "lower",
                "unit": "%",
                "default_target": 2.0,
                "default_actual": 1.1,
                "description": "Requests for Further Information (RFI) from immigration bodies due to internal omission.",
                "activity_source": "Authority communication logs and RFI reason categorizations.",
            },
            {
                "key": "client_satisfaction",
                "label": "Client satisfaction",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 90.0,
                "default_actual": 94.0,
                "description": "Client feedback ratings, post-milestone NPS, and survey feedback.",
                "activity_source": "Client Portal survey responses and feedback ratings.",
            },
        ],
    },

    "operations": {
        "department_key": "operations",
        "department_name": "Operations",
        "icon": "Layers",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "turnaround_time",
                "label": "Turnaround time",
                "max_points": 15.0,
                "type": "lower",
                "unit": "hours",
                "default_target": 24.0,
                "default_actual": 21.5,
                "description": "Average duration taken to process and verify submitted client documents.",
                "activity_source": "Document verification queues and task completion logs.",
            },
            {
                "key": "rework_rate",
                "label": "Rework rate",
                "max_points": 15.0,
                "type": "lower",
                "unit": "%",
                "default_target": 3.0,
                "default_actual": 2.4,
                "description": "Percentage of operational tasks or document checklists rejected back for rework.",
                "activity_source": "QA document audit rejections and task rework timestamps.",
            },
            {
                "key": "document_accuracy",
                "label": "Document accuracy",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 99.0,
                "default_actual": 98.8,
                "description": "Accuracy in validating statutory criteria, transcripts, and affidavits.",
                "activity_source": "Document extractor and internal verification checks.",
            },
            {
                "key": "client_response_time",
                "label": "Client response time",
                "max_points": 10.0,
                "type": "lower",
                "unit": "hours",
                "default_target": 2.0,
                "default_actual": 1.4,
                "description": "Speed of addressing inbound client queries via portal chat, email, or WhatsApp.",
                "activity_source": "Communication inbox response metrics and support ticket logs.",
            },
        ],
    },

    "marketing": {
        "department_key": "marketing",
        "department_name": "Marketing",
        "icon": "Sparkles",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "sql_against_plan",
                "label": "Sales-qualified leads against plan",
                "max_points": 15.0,
                "type": "higher",
                "unit": "leads",
                "default_target": 180.0,
                "default_actual": 175.0,
                "description": "Volume of verified, sales-ready prospects generated against quarterly quota.",
                "activity_source": "Marketing campaign lead logs and verified qualification stages.",
            },
            {
                "key": "cost_per_paid_client",
                "label": "Cost per paid client",
                "max_points": 15.0,
                "type": "lower",
                "unit": "₹",
                "default_target": 7500.0,
                "default_actual": 6900.0,
                "description": "Total blended marketing spend per newly retained paying customer (CAC).",
                "activity_source": "Campaign expense tracking divided by paid retained client acquisitions.",
            },
            {
                "key": "attributed_nrr",
                "label": "Attributed NRR",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 110.0,
                "default_actual": 114.0,
                "description": "Net Revenue Retention driven through upsells, family visa expansions, and cross-sells.",
                "activity_source": "Addon product sales, secondary stages, and referral campaigns.",
            },
            {
                "key": "organic_growth",
                "label": "Organic growth",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 25.0,
                "default_actual": 27.5,
                "description": "Growth rate in organic search visibility, SEO scorecards, website blogs, social media handles, and word-of-mouth.",
                "activity_source": "Website Blogs (leamss.com), Social Media Management logs, Public Atlas traffic, and SEO analytics.",
            },
        ],
    },

    "it": {
        "department_key": "it",
        "department_name": "IT",
        "icon": "Cpu",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "on_time_delivery",
                "label": "On-time delivery",
                "max_points": 15.0,
                "type": "higher",
                "unit": "%",
                "default_target": 95.0,
                "default_actual": 94.0,
                "description": "Feature releases, security updates, and sprint commitments delivered on schedule.",
                "activity_source": "Sprint milestone deliverables and development tracker commits.",
            },
            {
                "key": "uptime_security_hygiene",
                "label": "Uptime and security hygiene",
                "max_points": 15.0,
                "type": "higher",
                "unit": "%",
                "default_target": 99.9,
                "default_actual": 99.95,
                "description": "Core portal availability, database uptime, TLS certificate hygiene, and zero breaches.",
                "activity_source": "System uptime health monitors and automated vulnerability scans.",
            },
            {
                "key": "defect_leakage",
                "label": "Defect leakage",
                "max_points": 10.0,
                "type": "lower",
                "unit": "%",
                "default_target": 1.5,
                "default_actual": 0.8,
                "description": "Percentage of defects or bugs detected in production after QA sign-off.",
                "activity_source": "Bug tracker severity reports and post-deployment hotfix audits.",
            },
            {
                "key": "ticket_resolution_time",
                "label": "Ticket resolution time",
                "max_points": 10.0,
                "type": "lower",
                "unit": "hours",
                "default_target": 4.0,
                "default_actual": 3.2,
                "description": "Mean time to resolve (MTTR) internal IT and staff system support requests.",
                "activity_source": "Internal IT Helpdesk SLA tracking and ticket resolution metrics.",
            },
        ],
    },

    "accounts": {
        "department_key": "accounts",
        "department_name": "Accounts",
        "icon": "Receipt",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "collection_efficiency",
                "label": "Collection efficiency",
                "max_points": 15.0,
                "type": "higher",
                "unit": "%",
                "default_target": 95.0,
                "default_actual": 96.2,
                "description": "Receivables collected against billed milestones within defined payment terms.",
                "activity_source": "Invoice aging reports, installment collections, and credit recovery.",
            },
            {
                "key": "statutory_compliance",
                "label": "Statutory compliance",
                "max_points": 15.0,
                "type": "higher",
                "unit": "%",
                "default_target": 100.0,
                "default_actual": 100.0,
                "description": "Zero default on GST, TDS, PF, ESI, professional tax, and statutory filings.",
                "activity_source": "Statutory tax challans, portal filing receipts, and compliance calendar.",
            },
            {
                "key": "close_timeliness",
                "label": "Close timeliness",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 100.0,
                "default_actual": 100.0,
                "description": "Monthly and quarterly financial books closed by the 3rd business day.",
                "activity_source": "Financial close sign-off logs and management account finalizations.",
            },
            {
                "key": "reconciliation_accuracy",
                "label": "Reconciliation accuracy",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 99.8,
                "default_actual": 99.9,
                "description": "Bank account, payment gateway, vendor ledger, and client account match accuracy.",
                "activity_source": "Bank reconciliation statements and audit trail cross-verification.",
            },
        ],
    },

    "hr": {
        "department_key": "hr",
        "department_name": "HR",
        "icon": "Users",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "time_to_hire_and_quality",
                "label": "Time to hire and quality of hire",
                "max_points": 15.0,
                "type": "higher",
                "unit": "%",
                "default_target": 90.0,
                "default_actual": 92.0,
                "description": "Roles filled within target requisition days and retained past the 90-day probationary mark.",
                "activity_source": "Recruitment pipeline metrics, offer letters, and probationary reviews.",
            },
            {
                "key": "retention",
                "label": "Retention",
                "max_points": 15.0,
                "type": "higher",
                "unit": "%",
                "default_target": 95.0,
                "default_actual": 96.5,
                "description": "Overall employee retention rate, minimizing unprompted and regret turnover.",
                "activity_source": "Headcount rosters, exit interviews, and active tenure tracking.",
            },
            {
                "key": "compliance",
                "label": "Compliance",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 100.0,
                "default_actual": 100.0,
                "description": "Labor law compliance, POSH committee reviews, employee file completeness.",
                "activity_source": "HR statutory audit reports, onboarding files, and compliance records.",
            },
            {
                "key": "engagement_and_training",
                "label": "Engagement and training",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 90.0,
                "default_actual": 93.0,
                "description": "Quarterly employee engagement score and execution of planned training programs.",
                "activity_source": "Internal pulse survey responses and training session completion records.",
            },
        ],
    },

    "trainers": {
        "department_key": "trainers",
        "department_name": "Trainers",
        "icon": "Award",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "score_achievement",
                "label": "Score achievement",
                "max_points": 20.0,
                "type": "higher",
                "unit": "%",
                "default_target": 85.0,
                "default_actual": 88.0,
                "description": "Percentage of coached students achieving target test scores (IELTS 7+ / PTE 65+).",
                "activity_source": "Official test scorecard uploads and student exam outcome tracker.",
            },
            {
                "key": "batch_fill",
                "label": "Batch fill",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 90.0,
                "default_actual": 91.5,
                "description": "Classroom and online coaching batch seat capacity utilization rate.",
                "activity_source": "Coaching batch enrollment logs and schedule capacity reports.",
            },
            {
                "key": "attendance_and_feedback",
                "label": "Attendance and feedback",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 92.0,
                "default_actual": 94.0,
                "description": "Student lecture attendance rate and anonymous faculty feedback survey rating.",
                "activity_source": "LMS attendance logs and end-of-batch student satisfaction forms.",
            },
            {
                "key": "conversions",
                "label": "Conversions",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 20.0,
                "default_actual": 22.0,
                "description": "Test preparation candidates transitioning to full immigration/visa processing.",
                "activity_source": "Cross-departmental leads referred to Sales and retained for processing.",
            },
        ],
    },

    "front_office": {
        "department_key": "front_office",
        "department_name": "Front Office",
        "icon": "Compass",
        "total_role_points": 50.0,
        "role_kpis": [
            {
                "key": "crm_capture",
                "label": "CRM capture",
                "max_points": 20.0,
                "type": "higher",
                "unit": "%",
                "default_target": 100.0,
                "default_actual": 98.5,
                "description": "Immediate same-day logging of all walk-in visitors, inquiries, and inbound reception calls.",
                "activity_source": "Front-desk visitor register reconciled against CRM intake records.",
            },
            {
                "key": "walk_in_conversion",
                "label": "Walk-in conversion",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 30.0,
                "default_actual": 32.5,
                "description": "Percentage of walk-in consultations converting to formal pre-assessments or leads.",
                "activity_source": "Appointment desk check-ins matched to same-day counseling sessions.",
            },
            {
                "key": "office_audits",
                "label": "Office audits",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 95.0,
                "default_actual": 96.0,
                "description": "Branch reception hygiene, client lounge hospitality, and facility audit standards.",
                "activity_source": "Facility manager inspection checklists and weekly mystery audits.",
            },
            {
                "key": "visitor_client_experience",
                "label": "Visitor and client experience",
                "max_points": 10.0,
                "type": "higher",
                "unit": "%",
                "default_target": 95.0,
                "default_actual": 97.0,
                "description": "Client greeting rating, reception waiting time under 5 minutes, and visitor feedback.",
                "activity_source": "Digital visitor kiosk feedback and reception exit star ratings.",
            },
        ],
    },
}


# ──────────────────────────────────────────────────────────────
# 2. Common KPIs Template (50 Points across all departments)
# ──────────────────────────────────────────────────────────────

COMMON_KPIS_CONFIG: Dict[str, Any] = {
    "total_common_points": 50.0,
    "blocks": [
        {
            "block_id": "quality_and_compliance",
            "name": "Quality and Compliance",
            "max_points": 20.0,
            "weight_label": "20 Points",
            "icon": "ShieldCheck",
            "color": "emerald",
            "metrics": [
                {
                    "key": "sop_process_compliance",
                    "label": "SOP & Regulatory Compliance",
                    "max_points": 10.0,
                    "default_points": 9.5,
                    "description": "Strict adherence to LEAMSS operational guidelines, statutory laws, and audit checklists.",
                    "activity_source": "Internal quality audits, statutory compliance filings, and supervisor reviews.",
                },
                {
                    "key": "error_free_execution",
                    "label": "Error-Free Execution & Zero Escalations",
                    "max_points": 10.0,
                    "default_points": 9.5,
                    "description": "Flawless output accuracy, zero critical compliance notices, and zero unresolved client escalations.",
                    "activity_source": "Incident logs, client escalation tickets, and file QA spot-checks.",
                },
            ],
        },
        {
            "block_id": "one_leamss_teamwork",
            "name": "One-LEAMSS Teamwork",
            "max_points": 15.0,
            "weight_label": "15 Points",
            "icon": "Users",
            "color": "blue",
            "metrics": [
                {
                    "key": "cross_functional_support",
                    "label": "Cross-Functional Collaboration",
                    "max_points": 10.0,
                    "default_points": 9.2,
                    "description": "Active inter-departmental support (Sales ↔ Case Management ↔ Operations ↔ Accounts ↔ HR).",
                    "activity_source": "Cross-departmental handoffs, joint task participation, and peer feedback.",
                },
                {
                    "key": "peer_responsiveness",
                    "label": "Peer Responsiveness & Handover Speed",
                    "max_points": 5.0,
                    "default_points": 4.8,
                    "description": "Prompt response times on internal channels, aiding teammates during peak volume, One-LEAMSS culture.",
                    "activity_source": "Internal collaboration metrics, team response SLAs, and quarterly peer surveys.",
                },
            ],
        },
        {
            "block_id": "discipline_and_learning",
            "name": "Discipline and Learning",
            "max_points": 15.0,
            "weight_label": "15 Points",
            "icon": "Award",
            "color": "teal",
            "metrics": [
                {
                    "key": "attendance_day_factor",
                    "label": "Attendance Reliability & Day Factor",
                    "max_points": 5.0,
                    "default_points": 5.0,
                    "description": "Directly derived from the Eligible Day Factor (100% pool share = full credit, no pool loss for legal leave).",
                    "activity_source": "Eligible Day Factor Card (attendance punches, statutory holidays, and approved paid leaves).",
                    "is_dynamic_day_factor": True,
                },
                {
                    "key": "punctuality_shift_discipline",
                    "label": "Punctuality & Shift Adherence",
                    "max_points": 5.0,
                    "default_points": 4.5,
                    "description": "Consistent on-time arrival, shift discipline, and staying within monthly grace mark allowances.",
                    "activity_source": "Biometric / Web punch arrival logs, grace mark balance, and late penalty records.",
                    "is_dynamic_punctuality": True,
                },
                {
                    "key": "learning_skill_development",
                    "label": "Continuous Learning & Skill Development",
                    "max_points": 5.0,
                    "default_points": 4.5,
                    "description": "Active participation in training modules, regulatory updates, product quizzes, and certifications.",
                    "activity_source": "LMS training modules completed, product certifications, and policy acknowledgments.",
                },
            ],
        },
    ],
}


# ──────────────────────────────────────────────────────────────
# 3. Helper Functions & Math
# ──────────────────────────────────────────────────────────────

def normalize_department(dept_raw: Optional[str], rbac_role: Optional[str] = None, designation: Optional[str] = None) -> str:
    """Normalizes any department / role string to one of the 9 official Annexure 2 keys."""
    dept_key = str(dept_raw or "").strip().lower()
    official_keys = {
        "sales", "case_management", "operations", "marketing",
        "it", "accounts", "hr", "trainers", "front_office",
    }
    if dept_key in official_keys:
        return dept_key
    if dept_key in ("admin", "administration"):
        return "front_office"
    if dept_key in ("compliance", "legal", "compliance_legal"):
        return "hr"

    combined = f"{dept_raw or ''} {rbac_role or ''} {designation or ''}".lower()

    if any(k in combined for k in ["sale", "bd", "business_dev", "telecaller", "counsellor", "counselor"]):
        return "sales"
    if any(k in combined for k in ["case_manager", "case manager", "case_management", "filing", "visa_specialist"]):
        return "case_management"
    if any(k in combined for k in ["operation", "ops", "doc_verif", "admission", "backend"]):
        return "operations"
    if any(k in combined for k in ["market", "seo", "content", "campaign", "growth"]):
        return "marketing"
    if any(k in combined for k in ["it_", "_it", "tech", "dev", "software", "system", "network", "security"]) or dept_key == "it":
        return "it"
    if any(k in combined for k in ["account", "finance", "billing", "audit", "tax"]):
        return "accounts"
    if any(k in combined for k in ["hr", "human", "people", "talent", "recruit", "compliance"]):
        return "hr"
    if any(k in combined for k in ["train", "coach", "ielts", "pte", "faculty", "tutor"]):
        return "trainers"
    if any(k in combined for k in ["front", "recept", "desk", "visitor", "walk_in", "admin_front"]):
        return "front_office"

    # Default fallback
    return "hr" if "hr" in combined else "sales"


def compute_kpi_score(kpi_type: str, max_points: float, target: float, actual: float) -> float:
    """
    Computes points according to standard M9 rules:
    - 'higher': max_points * min(1.0, actual / target) if (actual / target) >= 0.5 else 0.0
    - 'lower': max_points * min(1.0, target / actual) if (target / actual) >= 0.5 else 0.0
    - 'bool': max_points if actual else 0.0
    """
    kpi_type = (kpi_type or "higher").lower()

    if kpi_type in ("bool", "boolean", "yes_no"):
        return float(max_points) if bool(actual) else 0.0

    if kpi_type == "higher":
        if target <= 0:
            return float(max_points) if actual > 0 else 0.0
        achieve = actual / target
        if achieve < 0.5:
            return 0.0
        return round(float(max_points * min(1.0, achieve)), 1)

    if kpi_type == "lower":
        if actual <= target:
            return float(max_points)
        if actual <= 0:
            return float(max_points)
        achieve = target / actual
        if achieve < 0.5:
            return 0.0
        return round(float(max_points * min(1.0, achieve)), 1)

    return 0.0


# ──────────────────────────────────────────────────────────────
# 4. Activity Linking Engine
# ──────────────────────────────────────────────────────────────

def _resolve_common_metric_points(
    metric_key: str,
    default_points: float,
    max_points: float,
    common_overrides: Dict[str, Any],
) -> Tuple[float, float, bool]:
    """Resolves points_awarded, achievement_pct, and override flag for a Common KPI metric."""
    raw = common_overrides.get(metric_key)
    is_overridden = raw is not None
    if isinstance(raw, dict):
        raw = raw.get("points", raw.get("points_awarded", raw.get("actual")))
    pts = float(raw) if raw is not None else float(default_points)
    pts = round(max(0.0, min(float(max_points), pts)), 2)
    ach = round((pts / float(max_points)) * 100.0, 1) if max_points > 0 else 0.0
    return pts, ach, is_overridden


async def _compute_live_marketing_actuals(user_id: str = "", user: Optional[Dict[str, Any]] = None) -> Dict[str, Optional[float]]:
    """Compute live Marketing KPI actuals (individual-scoped for Executives, dept-scoped for Managers/HOD)."""
    actuals: Dict[str, Optional[float]] = {
        "sql_against_plan": None,
        "cost_per_paid_client": None,
        "attributed_nrr": None,
        "organic_growth": None,
    }
    try:
        from core.database import db
        user = user or {}
        rbac_role = str(user.get("rbac_role") or user.get("role") or "").lower()
        is_leader = int(user.get("hierarchy_level") or 0) >= 3 or rbac_role.endswith(("_head", "_manager"))
        user_email = str(user.get("email") or "").strip().lower()

        leads_col = db["leads"]
        pas_col = db["pre_assessments"]
        cases_col = db["cases"]
        expenses_col = db["company_expenses"]
        drafts_col = db["content_drafts"]
        campaigns_col = db["campaigns"]

        all_leads = await leads_col.find(
            {},
            {"_id": 0, "status": 1, "stage": 1, "is_paid": 1, "payment_status": 1, "source": 1,
             "assigned_to": 1, "assigned_to_email": 1, "created_by": 1},
        ).to_list(5000)

        if not all_leads:
            all_leads = []

        def _is_own_doc(doc: Dict[str, Any]) -> bool:
            if is_leader or not user_id:
                return True
            if doc.get("assigned_to") == user_id or doc.get("created_by") == user_id:
                return True
            if user_email and str(doc.get("assigned_to_email") or "").strip().lower() == user_email:
                return True
            return False

        sql_stages = {"qualified", "converted", "paid", "proposal_sent", "assessment_done"}
        paid_statuses = {"paid", "success", "completed", "captured"}
        organic_sources = ("website", "seo", "atlas", "organic", "referral", "public", "eligibility")

        sql_count = 0
        paid_lead_count = 0
        organic_count = 0
        for ld in all_leads:
            pst = str(ld.get("payment_status") or "").strip().lower()
            is_paid = bool(ld.get("is_paid")) or (pst in paid_statuses)
            if is_paid:
                paid_lead_count += 1
            if not _is_own_doc(ld):
                continue
            st = str(ld.get("status") or ld.get("stage") or "").strip().lower()
            src = str(ld.get("source") or "").strip().lower()
            if is_paid or st in sql_stages:
                sql_count += 1
            if any(tok in src for tok in organic_sources):
                organic_count += 1

        draft_q: Dict[str, Any] = {"$or": [{"status": "published"}, {"published": True}]}
        if not is_leader and user_id:
            draft_q["created_by"] = user_id
        published_content = await drafts_col.count_documents(draft_q)

        camp_q: Dict[str, Any] = {"status": "sent"}
        if not is_leader and user_id:
            camp_q["created_by"] = user_id
        sent_campaigns = await campaigns_col.count_documents(camp_q) if hasattr(campaigns_col, "count_documents") else 0

        # Website Blogs (leamss.com) + Social Media Management logs
        website_blogs_col = db["website_blogs"]
        social_logs_col = db["social_media_logs"]

        blog_q: Dict[str, Any] = {"status": "published"}
        social_q: Dict[str, Any] = {"status": "published"}
        if not is_leader and user_id:
            blog_q["$or"] = [
                {"author_employee_id": user_id},
                {"created_by": user_id},
                *([{"author_employee_email": user_email}] if user_email else []),
            ]
            social_q["$or"] = [
                {"employee_id": user_id},
                *([{"employee_email": user_email}] if user_email else []),
            ]
        published_blogs = await website_blogs_col.count_documents(blog_q)
        social_docs = await social_logs_col.find(social_q, {"_id": 0, "leads_generated": 1}).to_list(1000)
        published_social = len(social_docs)
        social_leads = sum(int(d.get("leads_generated") or 0) for d in social_docs)

        actuals["sql_against_plan"] = float(sql_count + social_leads)
        actuals["organic_growth"] = float(
            organic_count + published_content + sent_campaigns + published_blogs + published_social
        )

        # Attributed NRR (in ₹ Lakhs) & paid pre-assessments
        pas = await pas_col.find(
            {},
            {"_id": 0, "fee_payment_status": 1, "amount_received": 1, "fee_amount": 1, "lead_source": 1,
             "assigned_to": 1, "created_by": 1},
        ).to_list(2000)
        cases = await cases_col.find(
            {},
            {"_id": 0, "amount_received": 1, "fee_amount": 1, "lead_source": 1,
             "assigned_to": 1, "created_by": 1},
        ).to_list(2000)

        paid_pa_count = 0
        nrr_inr = 0.0
        for pa in pas:
            if str(pa.get("fee_payment_status") or "").lower() == "paid":
                paid_pa_count += 1
            amt = float(pa.get("amount_received") or 0.0)
            if amt > 0 and pa.get("lead_source") and _is_own_doc(pa):
                nrr_inr += amt
        for c in cases:
            amt = float(c.get("amount_received") or 0.0)
            if amt > 0 and c.get("lead_source") and _is_own_doc(c):
                nrr_inr += amt

        if nrr_inr > 0 or not is_leader:
            actuals["attributed_nrr"] = round(nrr_inr / 100000.0, 2)

        # Cost per paid client (₹)
        mkt_expenses = await expenses_col.find(
            {"$or": [
                {"department": {"$regex": "market", "$options": "i"}},
                {"category": {"$regex": "market|ad|campaign", "$options": "i"}},
            ]},
            {"_id": 0, "amount": 1},
        ).to_list(1000)
        total_spend = sum(float(e.get("amount") or 0.0) for e in mkt_expenses)
        total_paid_clients = paid_lead_count + paid_pa_count
        if total_spend > 0 and total_paid_clients > 0:
            actuals["cost_per_paid_client"] = round(total_spend / total_paid_clients, 0)
        else:
            actuals["cost_per_paid_client"] = 0.0
        if actuals["attributed_nrr"] is None:
            actuals["attributed_nrr"] = 0.0
    except Exception:
        pass
    return actuals


async def _compute_live_common_actuals(user_id: str, dept_key: str = "") -> Dict[str, Optional[float]]:
    """Compute live Tickets/SLA, Peer Rating, Collaboration, and Training actuals from MongoDB (0 when no activity)."""
    out: Dict[str, Optional[float]] = {
        "ticket_sla_ratio": 0.0,
        "ticket_error_free_ratio": 0.0,
        "peer_rating_avg": 0.0,
        "collaboration_pts": 0.0,
        "training_pts": 0.0,
    }
    try:
        from core.database import db
        tickets = await db["tickets"].find(
            {"$or": [{"assigned_to": user_id}, {"created_by": user_id}]},
            {"_id": 0, "sla_breached": 1, "reopened": 1, "own_error": 1},
        ).to_list(500)
        if tickets:
            total = len(tickets)
            in_sla = sum(1 for t in tickets if not t.get("sla_breached"))
            err_free = sum(1 for t in tickets if not (t.get("reopened") or t.get("own_error")))
            out["ticket_sla_ratio"] = in_sla / total
            out["ticket_error_free_ratio"] = err_free / total

        # Include Pre-Publish Content Approvals (Marketing only) in Error-Free Execution & Zero Escalations alongside Tickets
        if dept_key == "marketing":
            reviewed_approvals = await db["content_approvals"].find(
                {"employee_id": user_id, "review_status": {"$in": ["approved", "needs_revision", "rejected"]}},
                {"_id": 0, "review_status": 1, "revision_count": 1},
            ).to_list(500)
            reviewed_social = await db["social_media_logs"].find(
                {"employee_id": user_id, "review_status": {"$in": ["approved", "needs_revision", "rejected"]}},
                {"_id": 0, "review_status": 1, "revision_count": 1},
            ).to_list(500)
            reviewed_blogs = await db["website_blogs"].find(
                {"$or": [{"author_id": user_id}, {"created_by": user_id}], "review_status": {"$in": ["approved", "needs_revision", "rejected"]}},
                {"_id": 0, "review_status": 1, "revision_count": 1},
            ).to_list(500)
            qa_items = reviewed_approvals + reviewed_social + reviewed_blogs
            if qa_items:
                t_total = len(tickets) if tickets else 0
                t_err_free = float(out["ticket_error_free_ratio"] or 0.0) * t_total
                qa_total = len(qa_items)
                qa_err_free = 0.0
                for item in qa_items:
                    st = item.get("review_status")
                    rc = int(item.get("revision_count") or 0)
                    if st == "approved":
                        qa_err_free += max(0.0, 1.0 - 0.25 * rc)
                out["ticket_error_free_ratio"] = (t_err_free + qa_err_free) / (t_total + qa_total)

        ratings = await db["peer_ratings"].find(
            {"$or": [{"target_user_id": user_id}, {"ratee_id": user_id}]},
            {"_id": 0, "rating": 1, "score": 1},
        ).to_list(200)
        vals = [float(r.get("rating") or r.get("score") or 0) for r in ratings if (r.get("rating") or r.get("score"))]
        if vals:
            out["peer_rating_avg"] = sum(vals) / len(vals)

        # Collaboration from tasks completed + chat messages sent
        tasks_done = await db["tasks"].count_documents({"assigned_to": user_id, "status": {"$in": ["done", "completed"]}}) if "tasks" in db else 0
        msgs_sent = await db["chat_messages"].count_documents({"sender_id": user_id}) if "chat_messages" in db else 0
        collab_units = tasks_done + min(10, msgs_sent)
        if collab_units > 0:
            out["collaboration_pts"] = min(5.0, round((collab_units / 10.0) * 5.0, 2))

        # Training / policy acknowledgements
        trainings = await db["training_completions"].count_documents({"user_id": user_id}) if "training_completions" in db else 0
        acks = await db["policy_acknowledgements"].count_documents({"user_id": user_id}) if "policy_acknowledgements" in db else 0
        if (trainings + acks) > 0:
            out["training_pts"] = min(5.0, round(((trainings + acks) / 2.0) * 5.0, 2))
    except Exception:
        pass
    return out


async def resolve_employee_scorecard(
    user_id: str,
    user: Dict[str, Any],
    bounds: Dict[str, Any],
    day_factor_elapsed: float,
    punctuality_rate: float,
    late_penalties: int,
    department_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Calculates the full Quarterly Performance Score Card (Annexure 2):
    - Role KPIs (50 Points) linked to department activities
    - Common KPIs (50 Points) linked to compliance, teamwork, Day Factor, and punctuality
    - Overall Score (100 Points) and Grade
    """
    # 1. Resolve Department Template
    dept_key = department_override or normalize_department(
        user.get("department"), user.get("rbac_role"), user.get("designation")
    )
    template = ANNEXURE_2_DEPARTMENT_TEMPLATES.get(dept_key) or ANNEXURE_2_DEPARTMENT_TEMPLATES["sales"]

    # 2. Check for any manual supervisor overrides saved in database (supports both period_key e.g. '2026-Q4' and label e.g. 'Quarter 4 (2026)')
    candidate_periods = [p for p in (bounds.get("period_key"), bounds.get("label")) if p]
    period_filter = {"$in": candidate_periods} if candidate_periods else "Quarter"
    saved_override = await scorecard_overrides_col.find_one(
        {"user_id": user_id, "period": period_filter},
        {"_id": 0},
        sort=[("updated_at", -1)],
    ) or {}

    role_overrides = saved_override.get("role_kpis", {})
    common_overrides = saved_override.get("common_kpis", {}) or {}

    # 3. Evaluate Role KPIs (50 Points)
    live_marketing = await _compute_live_marketing_actuals(user_id=user_id, user=user) if dept_key == "marketing" else {}
    live_common = await _compute_live_common_actuals(user_id, dept_key=dept_key)
    evaluated_role_kpis = []
    total_role_points = 0.0

    for rk in template["role_kpis"]:
        k_key = rk["key"]
        k_override = role_overrides.get(k_key, {})

        target = float(k_override.get("target") if k_override.get("target") is not None else rk["default_target"])
        if k_override.get("actual") is not None:
            actual = float(k_override["actual"])
            is_live_auto = False
        elif live_marketing.get(k_key) is not None:
            actual = float(live_marketing[k_key])
            is_live_auto = True
        else:
            actual = float(rk["default_actual"])
            is_live_auto = False
        if k_key == "cost_per_paid_client" and actual <= 0:
            pts = 0.0
            achieve_pct = 0.0
        else:
            pts = compute_kpi_score(rk["type"], rk["max_points"], target, actual)
            achieve_pct = round((actual / target * 100.0), 1) if (rk["type"] == "higher" and target > 0) else (
                round((target / actual * 100.0), 1) if (rk["type"] == "lower" and actual > 0) else 0.0
            )

        item = {
            "key": k_key,
            "label": rk["label"],
            "max_points": rk["max_points"],
            "type": rk["type"],
            "unit": rk["unit"],
            "target": target,
            "actual": actual,
            "achievement_pct": achieve_pct,
            "points_awarded": pts,
            "description": rk["description"],
            "activity_source": rk["activity_source"],
            "is_live_auto": is_live_auto,
        }
        evaluated_role_kpis.append(item)
        total_role_points += pts

    total_role_points_raw = round(min(50.0, total_role_points), 1)

    # Load admin-configured scorecard weights & multiplier slabs (if present)
    policy_doc = await growth_pool_policy_col.find_one({"is_active": True}, {"_id": 0}) or {}
    structure_rows = policy_doc.get("scorecard_structure") or DEFAULT_SCORECARD_STRUCTURE
    weight_map = {str(r.get("key")): float(r.get("weight", 0.0)) for r in structure_rows}
    w_role = weight_map.get("role_kpis", 50.0)
    w_qc = weight_map.get("quality_and_compliance", 20.0)
    w_team = weight_map.get("one_leamss_teamwork", 15.0)
    w_disc = weight_map.get("discipline_and_learning", 15.0)

    total_role_points = round(min(w_role, (total_role_points_raw / 50.0) * w_role), 1)

    # 4. Evaluate Common KPIs (scaled to admin-configured weights)
    common_blocks = []
    total_common_points = 0.0

    # Common Block 1: Quality and Compliance (default 20 Points — 0 until tickets/audits recorded)
    qc_scale = w_qc / 20.0
    sop_max = round(10.0 * qc_scale, 2)
    sop_base = float(live_common.get("ticket_sla_ratio") or 0.0) * 10.0
    sop_pts, sop_ach, sop_ovr = _resolve_common_metric_points("sop_compliance", sop_base * qc_scale, sop_max, common_overrides)
    err_max = round(10.0 * qc_scale, 2)
    err_base = float(live_common.get("ticket_error_free_ratio") or 0.0) * 10.0
    err_pts, err_ach, err_ovr = _resolve_common_metric_points("error_free_execution", err_base * qc_scale, err_max, common_overrides)
    qc_metrics = [
        {
            "key": "sop_compliance",
            "label": "SOP & Regulatory Compliance",
            "max_points": sop_max,
            "points_awarded": sop_pts,
            "achievement_pct": sop_ach,
            "is_overridden": sop_ovr,
            "description": "Zero audit non-compliances and adherence to standard operating procedures.",
            "activity_source": "Quality audit reports and internal review logs.",
        },
        {
            "key": "error_free_execution",
            "label": "Error-Free Execution & Zero Escalations",
            "max_points": err_max,
            "points_awarded": err_pts,
            "achievement_pct": err_ach,
            "is_overridden": err_ovr,
            "description": "Quality output with zero client escalations or compliance notices.",
            "activity_source": "Case reviews and customer experience feedback.",
        },
    ]
    qc_points = sum(m["points_awarded"] for m in qc_metrics)
    total_common_points += qc_points
    common_blocks.append({
        "block_id": "quality_and_compliance",
        "name": "Quality and Compliance",
        "max_points": round(w_qc, 1),
        "points_awarded": round(qc_points, 1),
        "metrics": qc_metrics,
    })

    # Common Block 2: One-LEAMSS Teamwork (default 15 Points — 0 until peer ratings/collaboration recorded)
    team_scale = w_team / 15.0
    cf_max = round(10.0 * team_scale, 2)
    peer_base = min(10.0, (float(live_common.get("peer_rating_avg") or 0.0) / 5.0) * 10.0)
    cf_pts, cf_ach, cf_ovr = _resolve_common_metric_points("cross_functional_support", peer_base * team_scale, cf_max, common_overrides)
    pr_max = round(5.0 * team_scale, 2)
    collab_base = float(live_common.get("collaboration_pts") or 0.0)
    pr_pts, pr_ach, pr_ovr = _resolve_common_metric_points("peer_responsiveness", collab_base * team_scale, pr_max, common_overrides)
    teamwork_metrics = [
        {
            "key": "cross_functional_support",
            "label": "Cross-Functional Collaboration",
            "max_points": cf_max,
            "points_awarded": cf_pts,
            "achievement_pct": cf_ach,
            "is_overridden": cf_ovr,
            "description": "Active support and coordination with other departments.",
            "activity_source": "Inter-departmental handovers and peer feedback.",
        },
        {
            "key": "peer_responsiveness",
            "label": "Peer Responsiveness & Handover Speed",
            "max_points": pr_max,
            "points_awarded": pr_pts,
            "achievement_pct": pr_ach,
            "is_overridden": pr_ovr,
            "description": "Fast response times on internal communication and positive peer rating.",
            "activity_source": "Team interaction speed and quarterly peer reviews.",
        },
    ]
    teamwork_points = sum(m["points_awarded"] for m in teamwork_metrics)
    total_common_points += teamwork_points
    common_blocks.append({
        "block_id": "one_leamss_teamwork",
        "name": "One-LEAMSS Teamwork",
        "max_points": round(w_team, 1),
        "points_awarded": round(teamwork_points, 1),
        "metrics": teamwork_metrics,
    })

    # Common Block 3: Discipline and Learning (default 15 Points)
    disc_scale = w_disc / 15.0
    # Dynamic Link 1: Attendance Reliability derived from Day Factor (unless overridden)
    df_max = round(5.0 * disc_scale, 2)
    df_default = round(max(0.0, min(5.0, day_factor_elapsed * 5.0)) * disc_scale, 2)
    df_pts, df_achieve, df_ovr = _resolve_common_metric_points("attendance_day_factor", df_default, df_max, common_overrides)

    # Dynamic Link 2: Punctuality derived from on-time arrival rate and late penalties (unless overridden)
    punct_max = round(5.0 * disc_scale, 2)
    punct_default = round(max(0.0, min(5.0, round((punctuality_rate / 100.0) * 5.0 - (0.5 * late_penalties), 1))) * disc_scale, 2)
    punct_pts, punct_ach, punct_ovr = _resolve_common_metric_points("punctuality_shift_discipline", punct_default, punct_max, common_overrides)

    learn_max = round(5.0 * disc_scale, 2)
    learn_base = float(live_common.get("training_pts") or 0.0)
    learn_pts, learn_ach, learn_ovr = _resolve_common_metric_points("learning_skill_development", learn_base * disc_scale, learn_max, common_overrides)

    discipline_metrics = [
        {
            "key": "attendance_day_factor",
            "label": "Attendance Reliability & Day Factor",
            "max_points": df_max,
            "points_awarded": df_pts,
            "achievement_pct": df_achieve if df_ovr else round(day_factor_elapsed * 100.0, 1),
            "is_overridden": df_ovr,
            "description": f"Directly synchronized with Eligible Day Factor ({round(day_factor_elapsed * 100.0, 1)}%). Full credit awarded for legal and approved leaves.",
            "activity_source": "Card 2 (Eligible Day Factor Card).",
            "is_linked_to_day_factor": True,
        },
        {
            "key": "punctuality_shift_discipline",
            "label": "Punctuality & Shift Adherence",
            "max_points": punct_max,
            "points_awarded": punct_pts,
            "achievement_pct": punct_ach if punct_ovr else punctuality_rate,
            "is_overridden": punct_ovr,
            "description": f"On-time punch punctuality ({punctuality_rate}%) adjusted for late penalty cuts.",
            "activity_source": "Punch logs and monthly late mark counter.",
            "is_linked_to_punctuality": True,
        },
        {
            "key": "learning_skill_development",
            "label": "Continuous Learning & Training",
            "max_points": learn_max,
            "points_awarded": learn_pts,
            "achievement_pct": learn_ach,
            "is_overridden": learn_ovr,
            "description": "Completion of regulatory training, policy certifications, and skill development modules.",
            "activity_source": "LMS modules and company training records.",
        },
    ]
    discipline_points = sum(m["points_awarded"] for m in discipline_metrics)
    total_common_points += discipline_points
    common_blocks.append({
        "block_id": "discipline_and_learning",
        "name": "Discipline and Learning",
        "max_points": round(w_disc, 1),
        "points_awarded": round(discipline_points, 1),
        "metrics": discipline_metrics,
    })

    common_max = round(w_qc + w_team + w_disc, 1)
    total_common_points = round(min(common_max, total_common_points), 1)

    # 5. Grand Total Score (0 - 100 Points) & Day-Factor Adjusted Effective Score
    total_score = round(total_role_points + total_common_points, 1)
    total_score = max(0.0, min(100.0, total_score))
    day_factor_adjusted_score = round(total_score * max(0.0, min(1.0, float(day_factor_elapsed or 0.0))), 1)
    is_dept_head = (
        int(user.get("hierarchy_level") or 0) >= 3
        or str(user.get("rbac_role") or "").endswith("_head")
    )

    # 6. Performance Grade & Incentive Multiplier (driven by active policy slabs)
    slabs = policy_doc.get("performance_multiplier_slabs") or DEFAULT_PERFORMANCE_MULTIPLIERS
    slab = resolve_performance_slab(total_score, slabs)
    grade = slab["grade"]
    grade_label = slab["label"] or grade
    mult_pct = int(round(slab["multiplier"] * 100))
    multiplier = f"{mult_pct}% Pool Multiplier"
    color_map = {"A+": "emerald", "A": "teal", "B": "blue", "C": "amber", "D": "rose"}
    grade_color = color_map.get(grade, "blue" if slab["multiplier"] >= 1.0 else "rose")

    # All available department templates metadata (for UI dropdown switcher)
    dept_options = [
        {"key": k, "name": v["department_name"], "icon": v["icon"]}
        for k, v in ANNEXURE_2_DEPARTMENT_TEMPLATES.items()
    ]

    return {
        "framework": "Annexure 2: Quarterly Scorecard",
        "department_key": dept_key,
        "department_name": template["department_name"],
        "department_options": dept_options,
        "total_score": total_score,
        "day_factor_elapsed": round(float(day_factor_elapsed or 0.0), 4),
        "day_factor_adjusted_score": day_factor_adjusted_score,
        "is_department_head": is_dept_head,
        "grade": grade,
        "grade_label": grade_label,
        "grade_color": grade_color,
        "multiplier": multiplier,
        "role_kpis": evaluated_role_kpis,
        "role_kpis_points": total_role_points,
        "role_kpis_max": round(w_role, 1),
        "common_kpis": common_blocks,
        "common_kpis_points": total_common_points,
        "common_kpis_max": common_max,
        "weights_summary": {
            "role_kpis_weight": f"{int(round(w_role))} Points",
            "quality_compliance_weight": f"{int(round(w_qc))} Points",
            "teamwork_weight": f"{int(round(w_team))} Points",
            "discipline_learning_weight": f"{int(round(w_disc))} Points",
            "total_points": f"{int(round(w_role + common_max))} Points",
        },
    }


def compute_annexure2_monthly_score(
    *,
    department: str,
    role_kpi_inputs: Optional[Dict[str, Dict[str, float]]] = None,
    tickets_total: int = 0,
    tickets_in_sla: int = 0,
    own_error_tickets: int = 0,
    valid_client_complaints: int = 0,
    peer_rating_1_to_5: float = 4.0,
    collaboration_pct: float = 100.0,
    late_marks_beyond_grace: int = 0,
    same_day_update_pct: float = 100.0,
    training_completed: bool = True,
    is_l3_head: bool = False,
) -> Dict[str, Any]:
    """D5 + Annexure 2 exact monthly scorecard calculator (100 points: 50 Role + 20 Tickets/Quality + 15 Teamwork + 15 Discipline)."""
    dept_key = normalize_department(department)
    tmpl = ANNEXURE_2_DEPARTMENT_TEMPLATES.get(dept_key, ANNEXURE_2_DEPARTMENT_TEMPLATES["sales"])
    inputs = role_kpi_inputs or {}

    role_items = []
    block_a = 0.0
    for rk in tmpl["role_kpis"]:
        k = rk["key"]
        ov = inputs.get(k) or {}
        tgt = float(ov.get("target", rk["default_target"]))
        act = float(ov.get("actual", rk["default_actual"]))
        pts = compute_kpi_score(rk["type"], rk["max_points"], tgt, act)
        role_items.append({"key": k, "label": rk["label"], "max_points": rk["max_points"], "target": tgt, "actual": act, "points": pts})
        block_a += pts
    block_a = round(min(50.0, block_a), 1)

    # Block B: Tickets & Quality (20)
    tot_t = max(0, int(tickets_total or 0))
    sla_t = max(0, min(tot_t, int(tickets_in_sla or 0)))
    if tot_t == 0:
        b1 = 10.0
    else:
        sla_ratio = sla_t / tot_t
        b1 = round(10.0 * sla_ratio, 1) if sla_ratio >= 0.50 else 0.0
    b2 = round(max(0.0, 10.0 - 2.0 * max(0, int(own_error_tickets or 0)) - 5.0 * max(0, int(valid_client_complaints or 0))), 1)
    block_b = round(b1 + b2, 1)

    # Block C: Teamwork (15)
    c1 = round(min(10.0, max(0.0, float(peer_rating_1_to_5 or 0.0) * 2.0)), 1)
    c2 = round(min(5.0, max(0.0, 5.0 * (float(collaboration_pct or 0.0) / 100.0))), 1)
    block_c = round(c1 + c2, 1)

    # Block D: Discipline (15)
    d1 = round(max(0.0, 5.0 - max(0, int(late_marks_beyond_grace or 0))), 1)
    d2 = round(min(5.0, max(0.0, 5.0 * (float(same_day_update_pct or 0.0) / 100.0))), 1)
    d3 = 5.0 if training_completed else 0.0
    block_d = round(d1 + d2 + d3, 1)

    monthly_score = round(block_a + block_b + block_c + block_d, 1)
    return {
        "department": dept_key,
        "block_a_role_kpis": block_a,
        "block_b_tickets_quality": block_b,
        "block_b_breakdown": {"b1_ticket_sla": b1, "b2_error_free": b2},
        "block_c_teamwork": block_c,
        "block_c_breakdown": {"c1_peer_rating": c1, "c2_collaboration": c2},
        "block_d_discipline": block_d,
        "block_d_breakdown": {"d1_punctuality": d1, "d2_same_day_updates": d2, "d3_training": d3},
        "monthly_score": monthly_score,
        "role_kpi_items": role_items,
        "l3_repeat_issue_kpi_applicable": bool(is_l3_head),
    }
