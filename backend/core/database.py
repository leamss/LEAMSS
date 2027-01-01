"""MongoDB Database Connection"""
import os
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "leamss")
# client = AsyncIOMotorClient(MONGO_URL)
def _dynamic_get_io_loop(self=None):
    try:
        loop = asyncio.get_running_loop()
        if not loop.is_closed():
            if self is not None:
                self._io_loop = loop
            return loop
    except RuntimeError:
        pass
    loop = getattr(self, "_io_loop", None) if self is not None else None
    if loop is None or loop.is_closed():
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
        if self is not None:
            self._io_loop = loop
    return loop

AsyncIOMotorClient.get_io_loop = _dynamic_get_io_loop
AsyncIOMotorClient.io_loop = property(_dynamic_get_io_loop)

client = AsyncIOMotorClient(MONGO_URL, tz_aware=True)
db = client[DB_NAME]

# Collections
users_col = db["users"]
products_col = db["products"]
product_master_col = db["product_master"]
workflow_steps_col = db["workflow_steps"]
sales_col = db["sales"]
sale_documents_col = db["sale_documents"]
cases_col = db["cases"]
case_steps_col = db["case_steps"]
documents_col = db["documents"]
additional_doc_requests_col = db["additional_doc_requests"]
tickets_col = db["tickets"]
ticket_messages_col = db["ticket_messages"]
notifications_col = db["notifications"]
audit_logs_col = db["audit_logs"]
settings_col = db["settings"]
information_sheets_col = db["information_sheets"]
payment_transactions_col = db["payment_transactions"]
refunds_col = db["refunds"]
partner_product_commissions_col = db["partner_product_commissions"]
chat_messages_col = db["chat_messages"]
chat_conversations_col = db["chat_conversations"]
surveys_col = db["surveys"]
knowledge_base_col = db["knowledge_base"]
case_transfers_col = db["case_transfers"]
appointments_col = db["appointments"]
case_notes_col = db["case_notes"]
canned_responses_col = db["canned_responses"]
referrals_col = db["referrals"]
greetings_col = db["greetings"]
pre_assessments_col = db["pre_assessments"]
pre_assessment_docs_col = db["pre_assessment_documents"]
case_deadlines_col = db["case_deadlines"]
intake_forms_col = db["intake_forms"]
companies_col = db["companies"]
integrations_col = db["integrations"]
crm_meetings_col = db["crm_meetings"]
follow_ups_col = db["follow_ups"]
leads_col = db["leads"]

# RBAC Phase 1 — new collections
departments_col = db["departments"]
roles_col = db["roles"]
permissions_col = db["permissions"]
teams_col = db["teams"]
user_role_history_col = db["user_role_history"]
migrations_col = db["migrations"]

# RBAC Phase 3 — Attendance & Leave Management
attendance_settings_col = db["attendance_settings"]
attendance_logs_col = db["attendance_logs"]
attendance_activity_logs_col = db["attendance_activity_logs"]
leave_types_col = db["leave_types"]
leave_balances_col = db["leave_balances"]
leave_requests_col = db["leave_requests"]
holidays_col = db["holidays"]
late_marks_tracker_col = db["late_marks_tracker"]
leave_balance_history_col = db["leave_balance_history"]
lwp_records_col = db["lwp_records"]
attendance_regularizations_col = db["attendance_regularizations"]
employee_shift_preferences_col = db["employee_shift_preferences"]
saturday_policy_requests_col = db["saturday_policy_requests"]
saturday_policy_audit_col = db["saturday_policy_audit"]
shifts_master_col = db["shifts_master"]
shift_policy_requests_col = db["shift_policy_requests"]
shift_policy_audit_col = db["shift_policy_audit"]
settings_policy_requests_col = db["settings_policy_requests"]
settings_policy_audit_col = db["settings_policy_audit"]
leave_grant_requests_col = db["leave_grant_requests"]
leave_grant_audit_col = db["leave_grant_audit"]

# Policy 6 — Overtime, Hybrid/WFH, Flexi-Time, Unauthorised Absence
overtime_requests_col = db["overtime_requests"]
wfh_requests_col = db["wfh_requests"]
wfh_acknowledgements_col = db["wfh_acknowledgements"]
flexi_time_requests_col = db["flexi_time_requests"]
unauthorised_absence_alerts_col = db["unauthorised_absence_alerts"]

# Scorecards & Quarterly KPI Engine (Annexure 2)
scorecards_col = db["scorecards"]
scorecard_overrides_col = db["scorecard_overrides"]
scorecard_approvals_col = db["scorecard_approvals"]
kpi_master_col = db["kpi_master"]

# LEAMSS Shared Success Incentive & Growth Pool Engine
growth_pools_col = db["growth_pools"]
growth_pool_policy_col = db["growth_pool_policy"]
incentive_calculations_col = db["incentive_calculations"]
growth_pool_audit_col = db["growth_pool_audit"]

# LEAMSS Payroll, Salary & Benefits Management (Policy 8)
salary_structures_col = db["salary_structures"]
payslips_col = db["payslips"]
statutory_configs_col = db["statutory_configurations"]
monthly_payroll_runs_col = db["monthly_payroll_runs"]
payroll_adjustments_col = db["payroll_adjustments"]
salary_advances_col = db["salary_advances"]
advance_recovery_schedules_col = db["advance_recovery_schedules"]
salary_revisions_col = db["salary_revisions"]
tax_declarations_col = db["employee_tax_declarations"]
company_benefits_col = db["company_benefits"]
policy_versions_col = db["policy_versions"]
payroll_audit_logs_col = db["payroll_audit_logs"]

# Phase 4B — Sales Targets Management
sales_targets_col = db["sales_targets"]
target_templates_col = db["target_templates"]

# Phase 4C — Vendor Master & Commission
vendor_categories_col = db["vendor_categories"]
vendors_col = db["vendors"]
cost_structures_col = db["product_cost_structures"]


async def init_db():
    """Create indexes"""
    await users_col.create_index("email", unique=True)
    await users_col.create_index("role")
    await users_col.create_index("status")
    await users_col.create_index([("role", 1), ("status", 1)])
    await sales_col.create_index("partner_id")
    await sales_col.create_index("status")
    await sales_col.create_index("collection_deadline")
    await sales_col.create_index([("status", 1), ("created_at", -1)])
    await cases_col.create_index("client_id")
    await cases_col.create_index("case_manager_id")
    await cases_col.create_index("case_id", unique=True)
    await cases_col.create_index([("status", 1), ("created_at", -1)])
    await documents_col.create_index("case_id")
    await tickets_col.create_index("created_by")
    await tickets_col.create_index("assigned_to")
    await tickets_col.create_index("status")
    await tickets_col.create_index([("status", 1), ("created_at", -1)])
    await audit_logs_col.create_index("created_at")
    await notifications_col.create_index("user_id")
    # Phase 20.4 — case_id can be null for entity_type-based universal info sheets;
    # use partial index so multiple null/missing case_id docs don't collide.
    try:
        await information_sheets_col.create_index(
            "case_id", unique=True, name="case_id_unique_partial",
            partialFilterExpression={"case_id": {"$type": "string"}},
        )
    except Exception:
        pass  # Already exists from startup hook
    await refunds_col.create_index("sale_id")
    await chat_messages_col.create_index([("conversation_id", 1), ("created_at", 1)])
    await chat_conversations_col.create_index("case_id")
    await surveys_col.create_index("case_id")
    await knowledge_base_col.create_index("category")
    await case_transfers_col.create_index("case_id")
    await appointments_col.create_index([("user_id", 1), ("date", 1)])
    await case_notes_col.create_index("case_id")
    await canned_responses_col.create_index("user_id")
    await referrals_col.create_index("referrer_id")
    await greetings_col.create_index("user_id")
    await pre_assessments_col.create_index("partner_id")
    await pre_assessments_col.create_index("stage")
    await pre_assessments_col.create_index([("partner_id", 1), ("stage", 1)])
    await pre_assessments_col.create_index("updated_at")
    await pre_assessments_col.create_index("client_user_id")
    await pre_assessments_col.create_index("client_email")
    await pre_assessments_col.create_index("case_id")
    # Heavy-read collections touched on every PA expand
    await pre_assessment_docs_col.create_index("pre_assessment_id")
    await db["proposal_consent_emails"].create_index("pre_assessment_id")
    await db["pa_invoices"].create_index("pre_assessment_id")
    await db["pa_nudges"].create_index([("pre_assessment_id", 1), ("sent_at", -1)])
    await db["pa_signatures"].create_index("pre_assessment_id")
    await db["case_milestones"].create_index("case_id")
    await db["case_milestones"].create_index([("case_id", 1), ("status", 1)])
    await db["activity_log"].create_index([("user_id", 1), ("created_at", -1)])
    await db["activity_log"].create_index([("entity_id", 1), ("created_at", -1)])
    await notifications_col.create_index([("user_id", 1), ("read", 1), ("created_at", -1)])
    await case_deadlines_col.create_index("case_id")
    await case_deadlines_col.create_index("due_date")
    await db["partner_product_commissions"].create_index(
        [("partner_id", 1), ("product_id", 1)], unique=True
    )
        # Multi-Company & Integrations Hub
    try:
        await db["companies"].create_index("id", unique=True)
        await db["integrations"].create_index([("company_id", 1), ("provider", 1)])
        await db["integrations"].create_index("id", unique=True)
        await db["integration_sync_logs"].create_index([("integration_id", 1), ("timestamp", -1)])
        await db["integration_sync_logs"].create_index([("company_id", 1), ("timestamp", -1)])
        await leads_col.create_index([("company_id", 1), ("phone", 1)])
        await leads_col.create_index([("company_id", 1), ("email", 1)])
        await leads_col.create_index([("created_at", -1)])
        await leads_col.create_index("source")
        await leads_col.create_index("tags")
        await leads_col.create_index("lead_category")
        await leads_col.create_index("id", unique=True, sparse=True)
    except Exception as e:
        print(f"[Index creation WARN] {e}")

    # Attendance Shifts, Policy 6, and Payroll (Policy 8) indexes
    try:
        await employee_shift_preferences_col.create_index([("user_id", 1), ("week_start_date", 1)], unique=True)
        await saturday_policy_requests_col.create_index([("status", 1), ("created_at", -1)])
        await saturday_policy_audit_col.create_index("created_at")
        await shifts_master_col.create_index("id", unique=True)
        await shift_policy_requests_col.create_index([("status", 1), ("created_at", -1)])
        await shift_policy_audit_col.create_index("created_at")
        await settings_policy_requests_col.create_index([("status", 1), ("created_at", -1)])
        await settings_policy_audit_col.create_index("created_at")
        await salary_structures_col.create_index([("employee_id", 1), ("effective_from", -1)])
        await salary_structures_col.create_index([("employee_id", 1), ("status", 1)])
        try:
            await payslips_col.create_index([("employee_id", 1), ("period", 1)], unique=True)
        except Exception:
            await payslips_col.create_index([("employee_id", 1), ("period", 1)])
        await payslips_col.create_index([("period", -1), ("status", 1)])
        await statutory_configs_col.create_index([("effective_from", -1), ("status", 1)])
        try:
            await monthly_payroll_runs_col.create_index("period", unique=True)
        except Exception:
            await monthly_payroll_runs_col.create_index("period")
        await payroll_adjustments_col.create_index([("payslip_id", 1), ("created_at", -1)])
        await salary_advances_col.create_index([("employee_id", 1), ("created_at", -1)])
        await salary_advances_col.create_index("status")
        await advance_recovery_schedules_col.create_index([("employee_id", 1), ("due_period", 1)])
        await advance_recovery_schedules_col.create_index([("advance_id", 1), ("installment_no", 1)], unique=True)
        await salary_revisions_col.create_index([("employee_id", 1), ("effective_date", -1)])
        await tax_declarations_col.create_index([("employee_id", 1), ("financial_year", 1)], unique=True)
        await company_benefits_col.create_index("id", unique=True)
        await policy_versions_col.create_index([("policy_key", 1), ("version_number", -1)])
        await payroll_audit_logs_col.create_index([("entity_id", 1), ("created_at", -1)])
        await payroll_audit_logs_col.create_index("created_at")
        await overtime_requests_col.create_index([("user_id", 1), ("date", 1)])
        await overtime_requests_col.create_index([("status", 1), ("created_at", -1)])
        await wfh_requests_col.create_index([("user_id", 1), ("year_month", 1), ("status", 1)])
        await wfh_requests_col.create_index([("status", 1), ("created_at", -1)])
        await wfh_acknowledgements_col.create_index("user_id", unique=True)
        await flexi_time_requests_col.create_index([("user_id", 1), ("effective_from", 1), ("effective_to", 1)])
        await flexi_time_requests_col.create_index([("status", 1), ("created_at", -1)])
        await attendance_logs_col.create_index([("date", 1), ("punch_in_ip", 1)])
        await attendance_logs_col.create_index([("user_id", 1), ("auto_punched_out", 1), ("date", -1)])
        await attendance_logs_col.create_index([("user_id", 1), ("missed_punch_out", 1), ("date", -1)])
        await attendance_activity_logs_col.create_index([("user_id", 1), ("date", 1), ("timestamp", -1)])
        await attendance_activity_logs_col.create_index([("date", 1), ("timestamp", -1)])
        await unauthorised_absence_alerts_col.create_index([("user_id", 1), ("streak_start_date", 1)], unique=True)
        await unauthorised_absence_alerts_col.create_index([("status", 1), ("created_at", -1)])
        # Occupation Master indexes (eliminates full-collection sorts on /api/occupation-master)
        occ_master_col = db["occupation_master"]
        await occ_master_col.create_index([("country_code", 1), ("code", 1)])
        await occ_master_col.create_index([("country_code", 1), ("status", 1), ("code", 1)])
        await occ_master_col.create_index([("status", 1), ("country_code", 1), ("code", 1)])
        await occ_master_col.create_index("occupation_id")
        await occ_master_col.create_index("assessing_authority.body_id")
    except Exception as e:
        print(f"[HR/Payroll Index creation WARN] {e}")
    print("Database indexes created")
