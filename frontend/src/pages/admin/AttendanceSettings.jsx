import { useState, useEffect, useCallback } from 'react';
import { useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Switch } from '@/components/ui/switch';
import { toast } from 'sonner';
import {
  Save, RotateCcw, ChevronDown, AlertTriangle, Clock, Calendar,
  ShieldAlert, Users, Check, X, History, Plus, Edit, Trash2,
  FileCheck2, ShieldCheck, Search, Filter, CalendarDays, Layers,
  MapPin, Building, Baby, HeartPulse, Scale, Award, Send,
  RefreshCw, Sparkles, CheckCircle2, Info, ArrowUpRight, FileText,
  Pencil, EyeOff, Eye,
} from 'lucide-react';
import HRSettingsLayout from '@/components/hr/HRSettingsLayout';
import {
  LeaveTypeCard,
  EditCreateModal as EditLeaveTypeModal,
  DeleteModal as DeleteLeaveTypeModal,
  DeactivateModal as DeactivateLeaveTypeModal,
} from './LeaveTypesManager';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const DAY_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export default function AttendanceSettings() {
  const [searchParams] = useSearchParams();
  const initialTab = searchParams.get('tab') || 'rules';
  const [activeTab, setActiveTab] = useState(initialTab);
  const [settings, setSettings] = useState(null);
  const [original, setOriginal] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState({ timing: true, late: true, comp: true, leave: true, lwp: true, geofence: true, leaveQuotas: true });

  // Timing & Rules approval & history state
  const [settingsHistory, setSettingsHistory] = useState([]);
  const [showRulesReasonModal, setShowRulesReasonModal] = useState(false);
  const [rulesReason, setRulesReason] = useState('');
  const [submittingRulesRequest, setSubmittingRulesRequest] = useState(false);

  // Earned Leave & Casual Leave bucket state
  const currentDateObj = new Date();
  const currentMonthNum = currentDateObj.getMonth() + 1;
  const currentQuarterName = `Q${Math.floor(currentDateObj.getMonth() / 3) + 1}`;
  const currentYearNum = currentDateObj.getFullYear();

  const [elAccrualData, setElAccrualData] = useState(null);
  const [loadingElAccrual, setLoadingElAccrual] = useState(false);
  const [elPeriodType, setElPeriodType] = useState('quarter'); // 'quarter' | 'month' | 'year'
  const [elSelectedQuarter, setElSelectedQuarter] = useState(currentQuarterName);
  const [elSelectedMonth, setElSelectedMonth] = useState(currentMonthNum);
  const [elSelectedYear, setElSelectedYear] = useState(currentYearNum);

  const [elFilterDept, setElFilterDept] = useState('all');
  const [elFilterEligible, setElFilterEligible] = useState('all'); // 'all' | 'eligible' | 'ineligible'
  const [elSearch, setElSearch] = useState('');
  const [showGrantELModal, setShowGrantELModal] = useState(null); // selected employee object or 'batch'
  const [grantELDays, setGrantELDays] = useState(1);
  const [grantELReason, setGrantELReason] = useState('');
  const [submittingGrantEL, setSubmittingGrantEL] = useState(false);

  const [showCreditCLModal, setShowCreditCLModal] = useState(false);
  const [clPeriodType, setClPeriodType] = useState('month'); // 'month' | 'quarter' | 'custom'
  const [clSelectedQuarter, setClSelectedQuarter] = useState(currentQuarterName);
  const [clSelectedMonth, setClSelectedMonth] = useState(currentMonthNum);
  const [creditCLDays, setCreditCLDays] = useState(1.0);
  const [creditCLReason, setCreditCLReason] = useState('');
  const [submittingCreditCL, setSubmittingCreditCL] = useState(false);

  const [grantRequests, setGrantRequests] = useState([]);

  // Leave Types & Policies state (unified inside Leave Quotas & Statutory Rules)
  const [leaveTypes, setLeaveTypes] = useState([]);
  const [loadingLeaveTypes, setLoadingLeaveTypes] = useState(false);
  const [showCreateLeaveType, setShowCreateLeaveType] = useState(false);
  const [editLeaveTypeItem, setEditLeaveTypeItem] = useState(null);
  const [deleteLeaveTypeItem, setDeleteLeaveTypeItem] = useState(null);
  const [deactivateLeaveTypeItem, setDeactivateLeaveTypeItem] = useState(null);
  const [showLeaveTypesAudit, setShowLeaveTypesAudit] = useState(false);
  const [leaveTypesAuditLog, setLeaveTypesAuditLog] = useState([]);

  // Live published holidays preview (synced with Holiday Calendar)
  const [holidaysList, setHolidaysList] = useState([]);
  const [loadingHolidaysList, setLoadingHolidaysList] = useState(false);

  // Shift configuration state
  const [shiftsData, setShiftsData] = useState(null);
  const [shiftsHistory, setShiftsHistory] = useState([]);
  const [loadingShifts, setLoadingShifts] = useState(false);
  const [showShiftModal, setShowShiftModal] = useState(false);
  const [shiftForm, setShiftForm] = useState({
    shift_id: null,
    name: '',
    start_time: '10:00',
    end_time: '19:00',
    late_threshold_minutes: 15,
    total_span_hours: 8.0,
    work_hours: 7.0,
    lunch_break_hours: 1.0,
    allowed_departments: ['all'],
    reason: '',
  });
  const [submittingShift, setSubmittingShift] = useState(false);

  // Saturday policy state
  const [satData, setSatData] = useState(null);
  const [satHistory, setSatHistory] = useState([]);
  const [loadingSat, setLoadingSat] = useState(false);
  const [showSatModal, setShowSatModal] = useState(null);
  const [satFormDept, setSatFormDept] = useState('');
  const [satFormPolicy, setSatFormPolicy] = useState('alternate_saturdays_off');
  const [satFormReason, setSatFormReason] = useState('');
  const [submittingSat, setSubmittingSat] = useState(false);

  // Shift tracking state (Date-wise, Week-wise, Month-wise, Department-wise)
  const todayObj = new Date();
  const initTodayStr = `${todayObj.getFullYear()}-${String(todayObj.getMonth() + 1).padStart(2, '0')}-${String(todayObj.getDate()).padStart(2, '0')}`;
  const [trackingFilterType, setTrackingFilterType] = useState('week'); // 'week' | 'date' | 'month'
  const [trackingWeek, setTrackingWeek] = useState('next'); // 'next' | 'current' | 'prev' | 'custom'
  const [trackingCustomWeekStart, setTrackingCustomWeekStart] = useState('');
  const [trackingDate, setTrackingDate] = useState(initTodayStr);
  const [trackingMonth, setTrackingMonth] = useState(todayObj.getMonth() + 1);
  const [trackingYear, setTrackingYear] = useState(todayObj.getFullYear());
  const [trackingDept, setTrackingDept] = useState('all');
  const [trackingShift, setTrackingShift] = useState('all');
  const [trackingSearch, setTrackingSearch] = useState('');
  const [groupByDept, setGroupByDept] = useState(false);
  const [trackingData, setTrackingData] = useState(null);
  const [loadingTracking, setLoadingTracking] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const [r, rHist] = await Promise.all([
        axios.get(`${API}/hr/settings`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/hr/settings/history`, { headers: { Authorization: `Bearer ${token}` } }).catch(() => ({ data: { history: [] } })),
      ]);
      setSettings(r.data);
      setOriginal(JSON.parse(JSON.stringify(r.data)));
      setSettingsHistory(rHist.data?.history || []);
    } catch (e) {
      toast.error('Failed to load settings');
    } finally {
      setLoading(false);
    }
  }, []);

  const loadShifts = useCallback(async () => {
    setLoadingShifts(true);
    try {
      const token = localStorage.getItem('token');
      const [rShifts, rHist] = await Promise.all([
        axios.get(`${API}/hr/shifts`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/hr/shifts/history`, { headers: { Authorization: `Bearer ${token}` } }),
      ]);
      setShiftsData(rShifts.data);
      setShiftsHistory(rHist.data?.history || []);
    } catch (e) {
      // silent
    } finally {
      setLoadingShifts(false);
    }
  }, []);

  const loadSaturdayPolicies = useCallback(async () => {
    setLoadingSat(true);
    try {
      const token = localStorage.getItem('token');
      const [rPolicies, rHistory] = await Promise.all([
        axios.get(`${API}/hr/saturday-policy`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/hr/saturday-policy/history`, { headers: { Authorization: `Bearer ${token}` } }),
      ]);
      setSatData(rPolicies.data);
      setSatHistory(rHistory.data?.history || []);
    } catch (e) {
      // silent
    } finally {
      setLoadingSat(false);
    }
  }, []);

  const loadShiftTracking = useCallback(async () => {
    setLoadingTracking(true);
    try {
      const token = localStorage.getItem('token');
      const params = new URLSearchParams();
      params.append('filter_type', trackingFilterType);
      params.append('week', trackingWeek);
      if (trackingCustomWeekStart) params.append('week_start', trackingCustomWeekStart);
      if (trackingDate) params.append('target_date', trackingDate);
      if (trackingMonth) params.append('month', trackingMonth);
      if (trackingYear) params.append('year', trackingYear);
      if (trackingDept) params.append('department', trackingDept);
      if (trackingShift) params.append('shift_id', trackingShift);

      const r = await axios.get(
        `${API}/attendance/shifts/all-tracking?${params.toString()}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      setTrackingData(r.data);
    } catch (e) {
      // silent
    } finally {
      setLoadingTracking(false);
    }
  }, [
    trackingFilterType,
    trackingWeek,
    trackingCustomWeekStart,
    trackingDate,
    trackingMonth,
    trackingYear,
    trackingDept,
    trackingShift,
  ]);

  const loadElAccrual = useCallback(async (overrideParams = {}) => {
    setLoadingElAccrual(true);
    try {
      const token = localStorage.getItem('token');
      const pType = overrideParams.period_type !== undefined ? overrideParams.period_type : elPeriodType;
      const qtr = overrideParams.quarter !== undefined ? overrideParams.quarter : elSelectedQuarter;
      const mth = overrideParams.month !== undefined ? overrideParams.month : elSelectedMonth;
      const yr = overrideParams.year !== undefined ? overrideParams.year : elSelectedYear;

      const params = new URLSearchParams();
      params.append('period_type', pType);
      params.append('quarter', qtr);
      params.append('month', mth);
      params.append('year', yr);

      const [rAccrual, rReqs] = await Promise.all([
        axios.get(`${API}/hr/leaves/earned-leave-accrual?${params.toString()}`, {
          headers: { Authorization: `Bearer ${token}` }
        }),
        axios.get(`${API}/hr/leaves/grant-requests`, {
          headers: { Authorization: `Bearer ${token}` }
        }).catch(() => ({ data: [] })),
      ]);
      setElAccrualData(rAccrual.data);
      setGrantRequests(rReqs.data || []);
    } catch (e) {
      toast.error('Failed to load Earned Leave accruals');
    } finally {
      setLoadingElAccrual(false);
    }
  }, [elPeriodType, elSelectedQuarter, elSelectedMonth, elSelectedYear]);

  const loadHolidays = useCallback(async () => {
    setLoadingHolidaysList(true);
    try {
      const token = localStorage.getItem('token');
      const y = new Date().getFullYear();
      const r = await axios.get(`${API}/hr/holidays?year=${y}`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setHolidaysList(r.data || []);
    } catch (e) {
      // silent
    } finally {
      setLoadingHolidaysList(false);
    }
  }, []);

  const loadLeaveTypes = useCallback(async () => {
    setLoadingLeaveTypes(true);
    try {
      const token = localStorage.getItem('token');
      const [r1, r2] = await Promise.all([
        axios.get(`${API}/hr/leave-types`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/hr/audit-log?limit=30`, { headers: { Authorization: `Bearer ${token}` } }).catch(() => ({ data: [] })),
      ]);
      setLeaveTypes(r1.data || []);
      setLeaveTypesAuditLog((r2.data || []).filter((a) => a.scope?.startsWith('leave_type')));
    } catch (e) {
      // silent
    } finally {
      setLoadingLeaveTypes(false);
    }
  }, []);

  const handleToggleLeaveTypeActive = async (lt, next) => {
    try {
      const token = localStorage.getItem('token');
      if (next) {
        await axios.post(`${API}/hr/leave-types/${lt.key}/activate`, {}, { headers: { Authorization: `Bearer ${token}` } });
        toast.success(`${lt.name} reactivated`);
        loadLeaveTypes();
      } else {
        setDeactivateLeaveTypeItem(lt);
      }
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed');
    }
  };

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    const t = searchParams.get('tab');
    if (t && ['rules', 'leaves', 'el_accrual', 'shifts', 'saturday', 'tracking'].includes(t)) {
      setActiveTab(t);
    }
  }, [searchParams]);

  useEffect(() => {
    if (activeTab === 'shifts') {
      loadShifts();
    } else if (activeTab === 'saturday') {
      loadSaturdayPolicies();
    } else if (activeTab === 'tracking') {
      loadShiftTracking();
    } else if (activeTab === 'el_accrual') {
      loadElAccrual();
    } else if (activeTab === 'leaves' || activeTab === 'rules') {
      loadElAccrual();
      loadHolidays();
      loadLeaveTypes();
    }
  }, [activeTab, loadShifts, loadSaturdayPolicies, loadShiftTracking, loadElAccrual, loadHolidays, loadLeaveTypes]);

  const formatFieldName = (key) => {
    const map = {
      office_start_time: 'Office Start Time',
      office_end_time: 'Office End Time',
      min_work_hours: 'Min Work Hours / Day',
      weekly_work_hours: 'Weekly Work Hours Standard',
      overtime_enabled: 'Overtime Tracking Enabled',
      overtime_grace_minutes: 'Overtime Grace (mins)',
      late_threshold_minutes: 'Late Mark Grace (mins)',
      late_marks_for_leave_deduction: 'Late Marks Allowed / Month',
      enforce_work_hours_compensation: 'Enforce Work Hours Compensation',
      enforce_sandwich_leave: 'Sandwich Rule',
      enforce_monthly_cl_limit: 'Monthly CL Limit Enforced',
      monthly_cl_limit: 'Monthly CL Limit (days)',
      max_consecutive_leave_days: 'Max Consecutive Leave (days)',
      max_long_leaves_per_year: 'Max Long Leaves / Year',
      long_leave_threshold_days: 'Long Leave Threshold (days)',
      auto_mark_lwp_for_unapproved_absence: 'Auto Mark LWP for Unapproved Absence',
      regularization_grace_days: 'Regularization Grace Days',
      working_days: 'Working Days',
      weekly_off_days: 'Weekly Off Days',
      final_approver_logic: 'Final Approver Logic',
      final_approver_user_id: 'Final Approver User',
      department_saturday_policies: 'Saturday Policies',
      cl_annual_quota: 'Casual Leave Annual Quota',
      cl_monthly_cap: 'Casual Leave Monthly Cap',
      el_days_per_work_days: 'Earned Leave Work Days Per Accrual',
      el_min_days_service_eligibility: 'Earned Leave Service Eligibility (Days)',
      el_carry_forward_cap: 'Earned Leave Carry Forward Cap',
      el_min_notice_days: 'Earned Leave Min Notice (Days)',
      sl_annual_quota: 'Sick Leave Annual Quota',
      sl_requires_proof_after_days: 'Medical Certificate Threshold (Days)',
      maternity_total_weeks: 'Maternity Leave Total (Weeks)',
      maternity_pre_delivery_weeks: 'Maternity Pre-Delivery Max (Weeks)',
      maternity_weeks_two_plus_children: 'Maternity (2+ Children Weeks)',
      maternity_eligibility_work_days: 'Maternity Eligibility Prior Work Days',
      paternity_days: 'Paternity Leave (Days)',
      paternity_validity_months: 'Paternity Validity Window (Months)',
      bereavement_days: 'Bereavement Leave (Days)',
      marriage_days: 'Marriage Leave (Days)',
      marriage_advance_notice_days: 'Marriage Advance Notice (Days)',
      public_holidays_min_per_year: 'Minimum Public Holidays / Year',
      work_on_holiday_benefit: 'Work on Holiday Compensation',
    };
    return map[key] || key.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
  };

  const formatFieldValue = (val) => {
    if (val === null || val === undefined) return 'None';
    if (typeof val === 'boolean') return val ? 'Enabled (Yes)' : 'Disabled (No)';
    if (Array.isArray(val)) return `[${val.join(', ')}]`;
    if (typeof val === 'object') return JSON.stringify(val);
    return String(val);
  };

  const computeDiff = () => {
    const diff = {};
    if (!settings || !original) return diff;
    const ignoredKeys = new Set([
      '_id', 'id', 'updated_at', 'created_at', 'updated_by', 'updated_by_name',
      'pending_requests', 'is_admin', 'is_hr_head', 'can_approve', 'can_request',
    ]);
    for (const key of Object.keys(settings)) {
      if (ignoredKeys.has(key)) continue;
      if (JSON.stringify(settings[key]) !== JSON.stringify(original[key])) {
        diff[key] = settings[key];
      }
    }
    return diff;
  };

  const dirty = Object.keys(computeDiff()).length > 0;

  const handleSave = () => {
    const diff = computeDiff();
    if (Object.keys(diff).length === 0) {
      toast.info('No changes to save');
      return;
    }
    // If user is not Admin (e.g. HR Head), open reason/justification modal
    if (!settings?.is_admin) {
      setRulesReason('');
      setShowRulesReasonModal(true);
    } else {
      // Admin: can configure directly or confirm
      if (!window.confirm(`Save ${Object.keys(diff).length} setting change(s)?\n\nAs Admin, these will take effect immediately company-wide.`)) return;
      handleConfirmSaveRulesDirect(diff);
    }
  };

  const handleConfirmSaveRulesDirect = async (diff) => {
    setSaving(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.patch(
        `${API}/hr/settings`,
        { ...diff, reason: 'Direct Admin configuration' },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(`✅ ${r.data.fields?.length || Object.keys(diff).length} field(s) updated directly by Admin.`);
      await load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Save failed');
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmSaveRules = async () => {
    const diff = computeDiff();
    if (Object.keys(diff).length === 0) {
      toast.info('No changes to save');
      setShowRulesReasonModal(false);
      return;
    }
    if (!settings?.is_admin && !rulesReason.trim()) {
      toast.error('Please enter the reason / justification for this change');
      return;
    }
    setSubmittingRulesRequest(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.patch(
        `${API}/hr/settings`,
        { ...diff, reason: rulesReason.trim() },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (r.data.requires_approval) {
        toast.success('✅ Request submitted to Admin for approval. Current active settings remain unchanged.');
        // Revert local form state so unapproved changes are not seen as active
        setSettings(JSON.parse(JSON.stringify(original)));
      } else {
        toast.success(r.data.message || 'Settings updated successfully.');
      }
      setShowRulesReasonModal(false);
      setRulesReason('');
      await load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to submit settings');
    } finally {
      setSubmittingRulesRequest(false);
    }
  };

  const handleDecideRulesRequest = async (requestId, decision) => {
    const note = window.prompt(`Enter optional note for Admin ${decision}:`) || '';
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/hr/settings/requests/${requestId}/decide`,
        { decision, note },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(r.data.message);
      await load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Decision failed');
    }
  };

  const discard = () => {
    setSettings(JSON.parse(JSON.stringify(original)));
    toast.info('Changes discarded');
  };

  const resetToDefaults = () => {
    if (!window.confirm('Reset ALL attendance settings to factory defaults? This cannot be undone (audit-logged).')) return;
    const defaults = {
      office_start_time: '10:00',
      office_end_time: '19:00',
      min_work_hours: 8.0,
      weekly_work_hours: 48.0,
      overtime_enabled: true,
      overtime_grace_minutes: 0,
      late_threshold_minutes: 15,
      late_marks_for_leave_deduction: 3,
      enforce_work_hours_compensation: true,
      enforce_sandwich_leave: true,
      enforce_monthly_cl_limit: true,
      monthly_cl_limit: 1,
      max_consecutive_leave_days: 7,
      max_long_leaves_per_year: 1,
      long_leave_threshold_days: 5,
      auto_mark_lwp_for_unapproved_absence: true,
      regularization_grace_days: 3,
      working_days: [0, 1, 2, 3, 4, 5],
      weekly_off_days: [6],
      cl_annual_quota: 12,
      cl_monthly_cap: 1,
      el_days_per_work_days: 20,
      el_min_days_service_eligibility: 180,
      el_carry_forward_cap: 30,
      el_min_notice_days: 7,
      sl_annual_quota: 6,
      sl_requires_proof_after_days: 2,
      maternity_total_weeks: 26,
      maternity_pre_delivery_weeks: 8,
      maternity_weeks_two_plus_children: 12,
      maternity_eligibility_work_days: 80,
      paternity_days: 5,
      paternity_validity_months: 3,
      bereavement_days: 3,
      marriage_days: 3,
      marriage_advance_notice_days: 15,
      public_holidays_min_per_year: 8,
      work_on_holiday_benefit: 'comp_off_or_double_pay',
    };
    setSettings({ ...settings, ...defaults });
    toast.info('Defaults loaded. Click "Save Changes" to apply.');
  };

  // ── Earned Leave & Casual Leave Handlers ──
  const handleCreditCL = async () => {
    setSubmittingCreditCL(true);
    try {
      const token = localStorage.getItem('token');
      const monthNames = ['', 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
      let periodLabel = `${monthNames[clSelectedMonth]} ${elSelectedYear}`;
      let periodKey = `${elSelectedYear}_${String(clSelectedMonth).padStart(2, '0')}`;
      if (clPeriodType === 'quarter') {
        periodLabel = `${clSelectedQuarter} ${elSelectedYear}`;
        periodKey = `${clSelectedQuarter}_${elSelectedYear}`;
      } else if (clPeriodType === 'custom') {
        periodLabel = `Allocation ${elSelectedYear}`;
        periodKey = `custom_${Date.now()}`;
      }

      const res = await axios.post(`${API}/hr/leaves/credit-cl`, {
        days: parseFloat(creditCLDays),
        reason: creditCLReason || `Casual Leave Credit for ${periodLabel}`,
        period_type: clPeriodType,
        period_label: periodLabel,
        period_key: periodKey,
        quarter: clSelectedQuarter,
        month: clSelectedMonth,
        year: elSelectedYear,
      }, { headers: { Authorization: `Bearer ${token}` } });
      if (res.data?.status === 'applied') {
        toast.success(res.data.message || `Casual Leave credited for ${periodLabel} successfully`);
      } else {
        toast.info(res.data.message || 'Casual Leave credit request submitted for Admin approval');
      }
      setShowCreditCLModal(false);
      setCreditCLReason('');
      await load();
      if (activeTab === 'el_accrual' || activeTab === 'leaves') await loadElAccrual();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to credit Casual Leave');
    } finally {
      setSubmittingCreditCL(false);
    }
  };

  const handleGrantEL = async (emp = null) => {
    const isBatch = (emp === 'batch' || showGrantELModal === 'batch');
    const targetUserId = emp && emp !== 'batch' ? emp.user_id : (showGrantELModal && showGrantELModal !== 'batch' ? showGrantELModal.user_id : null);
    const targetUserIds = isBatch
      ? (elAccrualData?.employees || []).filter(e => e.is_eligible && e.pending_to_credit > 0).map(e => e.user_id)
      : (targetUserId ? [targetUserId] : []);

    if (targetUserIds.length === 0) {
      toast.info('No eligible employees with pending accrued leave found.');
      return;
    }

    setSubmittingGrantEL(true);
    try {
      const token = localStorage.getItem('token');
      const pLabel = elAccrualData?.period_label || `${elSelectedQuarter} ${elSelectedYear}`;
      const res = await axios.post(`${API}/hr/leaves/grant-earned-leave`, {
        user_ids: targetUserIds,
        days: parseFloat(grantELDays),
        reason: grantELReason || `Earned Leave Accrual Grant for ${pLabel} (1 day per 20 days worked)`,
        period_type: elAccrualData?.period_type || elPeriodType,
        period_label: elAccrualData?.period_label || pLabel,
        period_key: elAccrualData?.period_key || `${elSelectedQuarter}_${elSelectedYear}`,
        quarter: elAccrualData?.quarter || elSelectedQuarter,
        month: elAccrualData?.month || elSelectedMonth,
        year: elAccrualData?.year || elSelectedYear,
      }, { headers: { Authorization: `Bearer ${token}` } });

      if (res.data?.status === 'applied') {
        toast.success(res.data.message || 'Earned Leave credited successfully!');
      } else {
        toast.info(res.data.message || 'Earned Leave grant request submitted for Admin approval.');
      }
      setShowGrantELModal(null);
      setGrantELReason('');
      await loadElAccrual();
      await load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to grant Earned Leave');
    } finally {
      setSubmittingGrantEL(false);
    }
  };

  const handleDecideGrantRequest = async (requestId, decision) => {
    const note = window.prompt(`Enter optional note for Admin ${decision}:`) || '';
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/hr/leaves/decide-grant-request/${requestId}`, {
        decision,
        note,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(res.data.message || `Request ${decision}d.`);
      await loadElAccrual();
      await load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Decision failed');
    }
  };

  // Saturday policy request / direct apply handler
  const handleSubmitSaturdayPolicy = async () => {
    if (!satFormDept) {
      toast.error('Please select a department');
      return;
    }
    setSubmittingSat(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/hr/saturday-policy/request`,
        { department: satFormDept, policy: satFormPolicy, reason: satFormReason },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(r.data.message);
      setShowSatModal(false);
      setSatFormReason('');
      await loadSaturdayPolicies();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Request failed');
    } finally {
      setSubmittingSat(false);
    }
  };

  // Admin decision handler (approve/reject)
  const handleDecideSaturdayRequest = async (requestId, decision) => {
    const note = window.prompt(`Enter optional note for ${decision}:`) || '';
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/hr/saturday-policy/requests/${requestId}/decide`,
        { decision, note },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(r.data.message);
      await loadSaturdayPolicies();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Decision failed');
    }
  };

  // Shift policy modal openers & handlers
  const handleOpenAddShift = () => {
    setShiftForm({
      shift_id: null,
      name: '',
      start_time: '10:00',
      end_time: '19:00',
      late_threshold_minutes: 15,
      total_span_hours: 8.0,
      work_hours: 7.0,
      lunch_break_hours: 1.0,
      allowed_departments: ['all'],
      reason: '',
    });
    setShowShiftModal(true);
  };

  const handleOpenEditShift = (shift) => {
    setShiftForm({
      shift_id: shift.id,
      name: shift.name,
      start_time: shift.start_time,
      end_time: shift.end_time,
      late_threshold_minutes: shift.late_threshold_minutes || 15,
      total_span_hours: shift.total_span_hours || 8.0,
      work_hours: shift.work_hours || 7.0,
      lunch_break_hours: shift.lunch_break_hours || 1.0,
      allowed_departments: shift.allowed_departments || ['all'],
      reason: '',
    });
    setShowShiftModal(true);
  };

  const handleToggleDept = (deptName) => {
    const current = shiftForm.allowed_departments || ['all'];
    if (deptName === 'all') {
      setShiftForm({ ...shiftForm, allowed_departments: ['all'] });
      return;
    }
    let updated = current.filter(d => d !== 'all');
    if (updated.includes(deptName)) {
      updated = updated.filter(d => d !== deptName);
      if (updated.length === 0) updated = ['all'];
    } else {
      updated.push(deptName);
    }
    setShiftForm({ ...shiftForm, allowed_departments: updated });
  };

  const handleSubmitShiftPolicy = async () => {
    if (!shiftForm.name?.trim()) {
      toast.error('Please enter a shift name');
      return;
    }
    if (!shiftForm.start_time?.trim()) {
      toast.error('Please enter a valid start time (HH:MM)');
      return;
    }
    setSubmittingShift(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/hr/shifts/request`,
        shiftForm,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(r.data.message);
      setShowShiftModal(false);
      await loadShifts();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to submit shift policy');
    } finally {
      setSubmittingShift(false);
    }
  };

  const handleDecideShiftRequest = async (requestId, decision) => {
    const note = window.prompt(`Enter optional note for Admin ${decision}:`) || '';
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/hr/shifts/requests/${requestId}/decide`,
        { decision, note },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(r.data.message);
      await loadShifts();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Decision failed');
    }
  };

  const handleDeactivateShift = async (shiftId, shiftName) => {
    if (!window.confirm(`Deactivate shift "${shiftName}"? Employees will no longer be able to select it.`)) return;
    try {
      const token = localStorage.getItem('token');
      const r = await axios.delete(
        `${API}/hr/shifts/${shiftId}`,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(r.data.message);
      await loadShifts();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Deactivation failed');
    }
  };

  if (loading || !settings) {
    return (
      <HRSettingsLayout title="Attendance Settings" breadcrumb="Attendance Settings">
        <div className="text-slate-500 text-sm">Loading attendance settings...</div>
      </HRSettingsLayout>
    );
  }

  const set = (key, val) => setSettings({ ...settings, [key]: val });
  const toggleDay = (idx) => {
    const wo = settings.weekly_off_days || [6];
    const newWO = wo.includes(idx) ? wo.filter((d) => d !== idx) : [...wo, idx].sort();
    setSettings({ ...settings, weekly_off_days: newWO });
  };

  return (
    <HRSettingsLayout
      title="Attendance & Shift Management"
      subtitle="Configure shifts, department Saturday off policies, and company-wide tracking"
      breadcrumb="Attendance Settings"
    >
      {/* Top Navigation Tabs */}
      <div className="flex items-center gap-2 border-b border-slate-200 pb-2 mb-4">
        <button
          onClick={() => setActiveTab('rules')}
          className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
            activeTab === 'rules'
              ? 'bg-slate-900 text-white shadow-sm'
              : 'text-slate-600 hover:bg-slate-100'
          }`}
          data-testid="tab-rules"
        >
          <Clock className="h-3.5 w-3.5" /> Company Timing & Rules
          {settings?.pending_requests?.length > 0 && (
            <span className="ml-1 bg-amber-400 text-slate-900 text-[10px] font-bold px-1.5 py-0.2 rounded-full">
              {settings.pending_requests.length}
            </span>
          )}
        </button>

        <button
          onClick={() => setActiveTab('leaves')}
          className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
            activeTab === 'leaves'
              ? 'bg-teal-800 text-white shadow-sm'
              : 'text-slate-600 hover:bg-slate-100'
          }`}
          data-testid="tab-leaves"
        >
          <FileText className="h-3.5 w-3.5" /> Leave Quotas & Statutory Rules
        </button>

        <button
          onClick={() => setActiveTab('el_accrual')}
          className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
            activeTab === 'el_accrual'
              ? 'bg-emerald-700 text-white shadow-sm'
              : 'text-slate-600 hover:bg-slate-100'
          }`}
          data-testid="tab-el-accrual"
        >
          <Award className="h-3.5 w-3.5" /> Earned Leave Accrual & Grants
          {grantRequests?.filter(r => r.status === 'pending_admin_approval').length > 0 && (
            <span className="ml-1 bg-amber-400 text-slate-900 text-[10px] font-bold px-1.5 py-0.2 rounded-full">
              {grantRequests.filter(r => r.status === 'pending_admin_approval').length}
            </span>
          )}
        </button>

        <button
          onClick={() => setActiveTab('shifts')}
          className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
            activeTab === 'shifts'
              ? 'bg-indigo-700 text-white shadow-sm'
              : 'text-slate-600 hover:bg-slate-100'
          }`}
          data-testid="tab-shifts"
        >
          <Clock className="h-3.5 w-3.5" /> Shift Timing & Departments
          {shiftsData?.pending_requests?.length > 0 && (
            <span className="ml-1 bg-amber-400 text-slate-900 text-[10px] font-bold px-1.5 py-0.2 rounded-full">
              {shiftsData.pending_requests.length}
            </span>
          )}
        </button>

        <button
          onClick={() => setActiveTab('saturday')}
          className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
            activeTab === 'saturday'
              ? 'bg-emerald-700 text-white shadow-sm'
              : 'text-slate-600 hover:bg-slate-100'
          }`}
          data-testid="tab-saturday"
        >
          <Calendar className="h-3.5 w-3.5" /> Department Saturday Policies
          {satData?.pending_requests?.length > 0 && (
            <span className="ml-1 bg-amber-400 text-slate-900 text-[10px] font-bold px-1.5 py-0.2 rounded-full">
              {satData.pending_requests.length}
            </span>
          )}
        </button>

        <button
          onClick={() => setActiveTab('tracking')}
          className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
            activeTab === 'tracking'
              ? 'bg-blue-700 text-white shadow-sm'
              : 'text-slate-600 hover:bg-slate-100'
          }`}
          data-testid="tab-tracking"
        >
          <Users className="h-3.5 w-3.5" /> All Employee Shifts Tracker
        </button>
      </div>

      {/* ════════════════════ TAB 1: RULES ════════════════════ */}
      {activeTab === 'rules' && (
        <>
          {/* Governance info banner */}
          <div className="p-3 bg-slate-50 border border-slate-200 rounded-lg flex items-center justify-between flex-wrap gap-2 mb-4 text-xs">
            <div className="flex items-center gap-2 text-slate-700">
              <ShieldCheck className="h-4 w-4 text-slate-900 shrink-0" />
              <span>
                {settings?.is_admin ? (
                  <><strong>Admin Control Mode:</strong> You have direct authority to update timing and rules immediately, and decide on HR Head approval requests.</>
                ) : (
                  <><strong>HR Head Proposal Mode:</strong> Any timing & rule changes you make <strong>require Admin approval</strong> with justification. Changes will not be applied or seen as active until Admin approves.</>
                )}
              </span>
            </div>
            <Badge variant="outline" className={`font-mono text-[11px] ${settings?.is_admin ? 'border-slate-800 text-slate-900 bg-slate-100 font-bold' : 'border-amber-500 text-amber-800 bg-amber-50 font-semibold'}`}>
              {settings?.is_admin ? 'Role: Admin (Direct Apply)' : 'Role: HR Head (Approval Required)'}
            </Badge>
          </div>

          {/* Pending Approval Requests for Timing & Rules */}
          {settings?.pending_requests?.length > 0 && (
            <Card className="p-4 bg-amber-50/80 border-2 border-amber-300 rounded-xl space-y-3 mb-6" data-testid="pending-rules-requests">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center gap-2">
                  <div className="p-2 bg-amber-500 text-white rounded-lg">
                    <ShieldAlert className="h-5 w-5" />
                  </div>
                  <div>
                    <h3 className="font-bold text-sm text-amber-950 flex items-center gap-2">
                      Pending Timing & Rules Change Requests
                      <Badge className="bg-amber-600 text-white text-xs">{settings.pending_requests.length}</Badge>
                    </h3>
                    <p className="text-xs text-amber-800">
                      Proposed by HR Head. Admin approval is required before these changes take effect on company timings and attendance rules.
                    </p>
                  </div>
                </div>
                {settings?.is_admin && (
                  <Badge variant="outline" className="border-amber-500 text-amber-800 bg-amber-100 font-semibold">
                    Admin Action Required
                  </Badge>
                )}
              </div>

              <div className="space-y-3 pt-2">
                {settings.pending_requests.map((req) => (
                  <div key={req.id} className="p-3 bg-white border border-amber-200 rounded-lg shadow-sm space-y-2.5">
                    <div className="flex items-start justify-between flex-wrap gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-slate-900 text-sm">{req.requested_by_name || 'HR Head'}</span>
                          <Badge variant="outline" className="text-[10px] bg-slate-50 text-slate-600">
                            {req.requested_by_role || 'HR Head'}
                          </Badge>
                        </div>
                        <p className="text-[11px] text-slate-500 font-mono mt-0.5">
                          📅 {req.formatted_datetime || `${req.day_of_week}, ${req.date} ${req.time_ist}`}
                        </p>
                      </div>

                      {settings?.can_approve ? (
                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold h-8"
                            onClick={() => handleDecideRulesRequest(req.id, 'approve')}
                            data-testid={`approve-rules-btn-${req.id}`}
                          >
                            <Check className="h-3.5 w-3.5 mr-1" /> Approve & Apply
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="text-rose-600 hover:bg-rose-50 border-rose-300 text-xs font-semibold h-8"
                            onClick={() => handleDecideRulesRequest(req.id, 'reject')}
                            data-testid={`reject-rules-btn-${req.id}`}
                          >
                            <X className="h-3.5 w-3.5 mr-1" /> Reject
                          </Button>
                        </div>
                      ) : (
                        <Badge variant="outline" className="border-amber-400 bg-amber-50 text-amber-800 text-xs">
                          ⏳ Awaiting Admin Approval
                        </Badge>
                      )}
                    </div>

                    {/* Reason */}
                    <div className="p-2.5 bg-amber-50/60 border border-amber-100 rounded text-xs text-amber-950">
                      <span className="font-semibold text-amber-900">Reason / Justification: </span>
                      <span className="italic">"{req.reason || 'No justification provided'}"</span>
                    </div>

                    {/* Proposed changes diff */}
                    {req.diff && Object.keys(req.diff).length > 0 && (
                      <div className="overflow-x-auto">
                        <table className="w-full text-xs text-left">
                          <thead className="bg-slate-50 text-slate-500 uppercase text-[10px]">
                            <tr>
                              <th className="py-1 px-2">Setting / Rule</th>
                              <th className="py-1 px-2">Current Active Value</th>
                              <th className="py-1 px-2">Proposed New Value</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {Object.entries(req.diff).map(([fieldKey, diffVal]) => (
                              <tr key={fieldKey}>
                                <td className="py-1.5 px-2 font-semibold text-slate-700 font-mono">
                                  {formatFieldName(fieldKey)}
                                </td>
                                <td className="py-1.5 px-2 text-rose-600 line-through">
                                  {formatFieldValue(diffVal.before)}
                                </td>
                                <td className="py-1.5 px-2 font-bold text-emerald-700 font-mono">
                                  {formatFieldValue(diffVal.after)}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          )}

          <div className="flex items-center justify-between flex-wrap gap-3 mb-4">
            <div className="text-xs text-slate-500">
              {settings?.is_admin
                ? 'As Admin, changes apply company-wide immediately upon saving.'
                : 'As HR Head, changes will be submitted to Admin for approval before taking effect.'}
            </div>
            <Button variant="outline" size="sm" onClick={resetToDefaults} className="text-xs text-rose-600 hover:text-rose-700" data-testid="reset-defaults-btn">
              <RotateCcw className="h-3 w-3 mr-1" /> Reset to Factory Defaults
            </Button>
          </div>

          <div className="space-y-4">
            {/* Section 1: Office Timing & Late Mark */}
            <Section title="Office Timing & Late Mark Rules" icon={Clock} open={open.timing} onToggle={() => setOpen({ ...open, timing: !open.timing })} testid="section-timing">
              <Field label="Standard Working Schedule" tooltip="Standard daily working schedule (8 hours including 1 hour lunch break, 48 hours weekly)">
                <div className="flex items-center gap-3">
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs text-slate-500">In:</span>
                    <input type="time" value={settings.office_start_time || '10:00'} onChange={(e) => set('office_start_time', e.target.value)} className="px-2 py-1.5 border rounded text-sm font-mono" data-testid="office-start" />
                  </div>
                  <span className="text-slate-400">to</span>
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs text-slate-500">Out:</span>
                    <input type="time" value={settings.office_end_time || '19:00'} onChange={(e) => set('office_end_time', e.target.value)} className="px-2 py-1.5 border rounded text-sm font-mono" data-testid="office-end" />
                  </div>
                  <Badge variant="outline" className="text-xs font-mono bg-blue-50 text-blue-700 border-blue-200">
                    8h Total Span (1h lunch included)
                  </Badge>
                </div>
              </Field>

              <Field label="Minimum Work Hours / Day" tooltip="Required daily duration: 8.0 hours including 1 hour lunch break">
                <div className="flex items-center gap-2">
                  <input type="number" step="0.5" min="4" max="14" value={settings.min_work_hours ?? 8.0} onChange={(e) => set('min_work_hours', parseFloat(e.target.value))} className="px-2 py-1.5 border rounded text-sm w-24" data-testid="min-work-hours" />
                  <span className="text-xs text-slate-500">hours / day (1h lunch break included)</span>
                </div>
              </Field>

              <Field label="Weekly Work Hours Standard" tooltip="Standard weekly work duration: 48.0 hours per week (8h/day × 6 days)">
                <div className="flex items-center gap-2">
                  <input type="number" step="1" min="20" max="72" value={settings.weekly_work_hours ?? 48.0} onChange={(e) => set('weekly_work_hours', parseFloat(e.target.value))} className="px-2 py-1.5 border rounded text-sm w-24" data-testid="weekly-work-hours" />
                  <span className="text-xs text-slate-500">hours / week (used for weekly progress &amp; weekly overtime)</span>
                </div>
              </Field>

              <Field label="Overtime Grace Period" tooltip="Minimum extra minutes beyond daily 8h / weekly 48h before overtime is counted (0 = count immediately)">
                <div className="flex items-center gap-2">
                  <input type="number" min="0" max="120" value={settings.overtime_grace_minutes ?? 0} onChange={(e) => set('overtime_grace_minutes', parseInt(e.target.value || '0', 10))} className="px-2 py-1.5 border rounded text-sm w-24" data-testid="overtime-grace-minutes" />
                  <span className="text-xs text-slate-500">minutes buffer before overtime starts</span>
                </div>
              </Field>

              <ToggleRow
                label="Track Daily & Weekly Overtime"
                description="Automatically calculate overtime hours when punch duration exceeds 8h/day or 48h/week"
                value={settings.overtime_enabled !== false}
                onChange={(v) => set('overtime_enabled', v)}
                testid="overtime-enabled"
              />

              <Field label="Meal Break Exclusion (mins)" tooltip="One-hour meal break excluded from actual net working hours on shifts >= 5h">
                <div className="flex items-center gap-3 flex-wrap">
                  <input type="number" min="0" max="120" value={settings.meal_break_minutes ?? 60} onChange={(e) => set('meal_break_minutes', parseInt(e.target.value || '60', 10))} className="px-2 py-1.5 border rounded text-sm w-24" />
                  <label className="flex items-center gap-1.5 text-xs text-slate-700 cursor-pointer">
                    <input type="checkbox" checked={settings.exclude_meal_break_from_work_hours !== false} onChange={(e) => set('exclude_meal_break_from_work_hours', e.target.checked)} />
                    Exclude meal break from net working hours
                  </label>
                </div>
              </Field>

              <Field label="Overtime Wage Multiplier & Prior Approval" tooltip="Policy 6: 2x normal wage rate for eligible workers; prior manager approval required">
                <div className="flex items-center gap-3 flex-wrap">
                  <input type="number" step="0.5" min="1" max="3" value={settings.overtime_rate_multiplier ?? 2.0} onChange={(e) => set('overtime_rate_multiplier', parseFloat(e.target.value || '2.0'))} className="px-2 py-1.5 border rounded text-sm w-24" />
                  <span className="text-xs text-slate-500">x wage rate</span>
                  <label className="flex items-center gap-1.5 text-xs text-slate-700 cursor-pointer">
                    <input type="checkbox" checked={settings.overtime_requires_prior_approval !== false} onChange={(e) => set('overtime_requires_prior_approval', e.target.checked)} />
                    Require prior Reporting Manager approval
                  </label>
                </div>
              </Field>

              <Field label="Late Arrivals per 0.5 CL Deduction" tooltip="Policy 6: Every 3 applicable late arrivals after the 3 monthly 15m grace instances deduct 0.5 day CL (or LWP if CL is 0)">
                <div className="flex items-center gap-2">
                  <input type="number" min="1" max="10" value={settings.late_deduction_every_n_arrivals ?? 3} onChange={(e) => set('late_deduction_every_n_arrivals', parseInt(e.target.value || '3', 10))} className="px-2 py-1.5 border rounded text-sm w-24" />
                  <span className="text-xs text-slate-500">late arrivals after grace = 0.5 day Casual Leave / Unpaid Absence</span>
                </div>
              </Field>

              <Field label="Hybrid / WFH Monthly Limit & Eligible Depts" tooltip="Policy 6: Eligible roles (IT, Marketing, Accounts) may take up to 4 regular WFH days/month">
                <div className="flex items-center gap-2 flex-wrap">
                  <input type="number" min="0" max="30" value={settings.wfh_monthly_limit_days ?? 4} onChange={(e) => set('wfh_monthly_limit_days', parseInt(e.target.value || '4', 10))} className="px-2 py-1.5 border rounded text-sm w-20" />
                  <span className="text-xs text-slate-500">days/month · Depts:</span>
                  <input
                    type="text"
                    value={(settings.wfh_eligible_departments || ['it', 'marketing', 'accounts']).join(', ')}
                    onChange={(e) => set('wfh_eligible_departments', e.target.value.split(',').map((s) => s.trim()).filter(Boolean))}
                    className="px-2 py-1.5 border rounded text-xs flex-1 min-w-[220px]"
                  />
                </div>
              </Field>

              <Field label="Flexi-Time Window & Core Coverage" tooltip="Policy 6: Start between 08:30-10:30, core hours 10:30-17:30, min team coverage %">
                <div className="flex items-center gap-2 flex-wrap text-xs">
                  <span>Start:</span>
                  <input type="time" value={settings.flexi_time_min_start || '08:30'} onChange={(e) => set('flexi_time_min_start', e.target.value)} className="px-2 py-1 border rounded font-mono" />
                  <span>to</span>
                  <input type="time" value={settings.flexi_time_max_start || '10:30'} onChange={(e) => set('flexi_time_max_start', e.target.value)} className="px-2 py-1 border rounded font-mono" />
                  <span>· Core:</span>
                  <input type="time" value={settings.flexi_core_start || '10:30'} onChange={(e) => set('flexi_core_start', e.target.value)} className="px-2 py-1 border rounded font-mono" />
                  <span>–</span>
                  <input type="time" value={settings.flexi_core_end || '17:30'} onChange={(e) => set('flexi_core_end', e.target.value)} className="px-2 py-1 border rounded font-mono" />
                  <span>· Min Coverage %:</span>
                  <input type="number" min="0" max="100" value={settings.flexi_min_team_coverage_pct ?? 50} onChange={(e) => set('flexi_min_team_coverage_pct', parseInt(e.target.value || '50', 10))} className="px-2 py-1 border rounded w-16" />
                </div>
              </Field>

              <Field label="Unauthorised Absence Alert Threshold" tooltip="Flag employees absent for more than N consecutive working days without leave/notification">
                <div className="flex items-center gap-2">
                  <input type="number" min="1" max="15" value={settings.unauthorised_absence_threshold_days ?? 3} onChange={(e) => set('unauthorised_absence_threshold_days', parseInt(e.target.value || '3', 10))} className="px-2 py-1.5 border rounded text-sm w-20" />
                  <span className="text-xs text-slate-500">consecutive working days (&gt; threshold triggers HR alert)</span>
                </div>
              </Field>

              <Field label="Late Mark Grace Period" tooltip="Grace threshold: 15 minutes cutoff shift-wise (10:15 for 10 AM shift, 11:15 for 11 AM shift)">
                <div className="flex items-center gap-2">
                  <input type="number" min="0" max="60" value={settings.late_threshold_minutes ?? 15} onChange={(e) => set('late_threshold_minutes', parseInt(e.target.value))} className="px-2 py-1.5 border rounded text-sm w-24" data-testid="late-threshold" />
                  <span className="text-xs text-slate-500">minutes after shift start</span>
                  <Badge variant="outline" className="text-xs font-mono bg-amber-50 text-amber-800 border-amber-300">
                    Cutoff: {addMinutes(settings.office_start_time || '10:00', settings.late_threshold_minutes ?? 15)} (10:15 / 11:15)
                  </Badge>
                </div>
              </Field>

              <Field label="Late Marks Allowed / Month" tooltip="3 late marks per month are allowed. Beyond 3 arrivals, each is adjusted as 0.5 CL or unpaid absence">
                <div className="flex items-center gap-2">
                  <input type="number" min="1" max="10" value={settings.late_marks_for_leave_deduction ?? 3} onChange={(e) => set('late_marks_for_leave_deduction', parseInt(e.target.value))} className="px-2 py-1.5 border rounded text-sm w-24" data-testid="late-marks-deduction" />
                  <span className="text-xs text-slate-500">late marks / month allowed (grace: 3 OK, &gt;3 adjusted as 0.5 CL / unpaid)</span>
                </div>
              </Field>

              <ToggleRow
                label="Enforce Work Hours Compensation"
                description="Late arrivals can compensate by staying late on the same day"
                value={settings.enforce_work_hours_compensation !== false}
                onChange={(v) => set('enforce_work_hours_compensation', v)}
                testid="enforce-comp"
              />
            </Section>

            {/* Section 2: Working Days & Weekly Off */}
            <Section title="Working Days & Weekly Off" icon={Calendar} open={open.late} onToggle={() => setOpen({ ...open, late: !open.late })} testid="section-working-days">
              <Field label="Weekly Off Days" tooltip="Saturdays off (per department policy) and Sundays are monthly paid leaves (no salary cut)">
                <div className="flex gap-1.5 flex-wrap">
                  {DAY_LABELS.map((d, i) => {
                    const isOff = (settings.weekly_off_days || [6]).includes(i);
                    return (
                      <button
                        key={d}
                        type="button"
                        onClick={() => toggleDay(i)}
                        className={`px-3 py-1.5 rounded text-xs font-medium border transition-colors ${
                          isOff
                            ? 'bg-rose-50 text-rose-700 border-rose-300 font-semibold'
                            : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100'
                        }`}
                        data-testid={`day-${i}`}
                      >
                        {d} {isOff && '✓'}
                      </button>
                    );
                  })}
                </div>
              </Field>
              <div className="text-xs text-emerald-800 bg-emerald-50 border border-emerald-200 p-2.5 rounded">
                • <strong>Paid Off Policy:</strong> Weekly off Saturday (by department policy) and Sunday are full monthly paid days (no pay cut, not treated as absence/LWP).
              </div>
            </Section>

            {/* Section 3: Company Leave Quotas & Statutory Rules */}
            <Section
              title="Company Leave Quotas, Bucket Crediting & Statutory Rules"
              icon={FileText}
              open={open.leaveQuotas !== false}
              onToggle={() => setOpen({ ...open, leaveQuotas: !open.leaveQuotas })}
              testid="section-leave-quotas"
            >
              <div className="space-y-4">
                {/* 1. Casual Leave (CL) */}
                <div className="p-3.5 bg-blue-50/60 rounded-xl border border-blue-200 space-y-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center gap-2">
                      <span className="w-2.5 h-2.5 rounded-full bg-blue-600"></span>
                      <h4 className="font-bold text-sm text-blue-950">Casual Leave (CL) — Quota & Bucket Crediting</h4>
                      <Badge className="bg-blue-100 text-blue-800 text-[10px] border-blue-200">Company Rule</Badge>
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => setShowCreditCLModal(true)}
                      className="bg-blue-600 hover:bg-blue-700 text-white text-xs h-7 px-2.5 shadow-xs"
                      data-testid="credit-cl-btn"
                    >
                      <Sparkles className="h-3.5 w-3.5 mr-1" /> Credit CL to Employee Bucket List
                    </Button>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <Field label="Annual Casual Leave Quota" tooltip="Total annual CL credited to employee bucket per year">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="1"
                          max="30"
                          value={settings.cl_annual_quota ?? 12}
                          onChange={(e) => set('cl_annual_quota', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="cl-annual-input"
                        />
                        <span className="text-xs text-slate-500">days / year</span>
                      </div>
                    </Field>

                    <Field label="Monthly CL Limit" tooltip="Maximum CL an employee is allowed to avail in a single calendar month">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="1"
                          max="10"
                          value={settings.cl_monthly_cap ?? settings.monthly_cl_limit ?? 1}
                          onChange={(e) => {
                            const val = parseInt(e.target.value);
                            set('cl_monthly_cap', val);
                            set('monthly_cl_limit', val);
                          }}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="cl-limit-input"
                        />
                        <span className="text-xs text-slate-500">CL allowed / month</span>
                      </div>
                    </Field>
                  </div>

                  <ToggleRow
                    label="Enforce Monthly CL Limit"
                    description="Prevent employees from booking more than the monthly CL limit in a single month"
                    value={settings.enforce_monthly_cl_limit !== false}
                    onChange={(v) => set('enforce_monthly_cl_limit', v)}
                    testid="enforce-cl-limit"
                  />
                </div>

                {/* 2. Earned Leave (EL / Privilege Leave) */}
                <div className="p-3.5 bg-emerald-50/60 rounded-xl border border-emerald-200 space-y-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center gap-2">
                      <span className="w-2.5 h-2.5 rounded-full bg-emerald-600"></span>
                      <h4 className="font-bold text-sm text-emerald-950">Earned Leave (EL / PL) — Statutory Accrual</h4>
                      <Badge className="bg-emerald-100 text-emerald-800 text-[10px] border-emerald-200">Statutory: Factories Act / Shops Act</Badge>
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      onClick={() => setActiveTab('el_accrual')}
                      className="bg-emerald-700 hover:bg-emerald-800 text-white text-xs h-7 px-2.5 shadow-xs"
                      data-testid="open-el-manager-btn"
                    >
                      <Award className="h-3.5 w-3.5 mr-1" /> Open Earned Leave Calculator & Grants ↗
                    </Button>
                  </div>

                  <div className="p-2.5 bg-emerald-100/60 rounded-lg text-xs text-emerald-900 border border-emerald-200">
                    • <strong>Statutory Rule:</strong> <strong>1 day of Earned Leave for every 20 days of work performed</strong>. Eligible only after completing <strong>180 days</strong> of work/service in the calendar year. Admin can grant directly; HR Head & Department Head can propose with approval.
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                    <Field label="Accrual Rate (Days of Work)" tooltip="Number of actual work days required to accrue 1 day of Earned Leave">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="1"
                          max="60"
                          value={settings.el_days_per_work_days ?? 20}
                          onChange={(e) => set('el_days_per_work_days', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="el-rate-input"
                        />
                        <span className="text-xs text-slate-500">work days = 1 EL</span>
                      </div>
                    </Field>

                    <Field label="Eligibility Service Threshold" tooltip="Minimum days on rolls / worked in the calendar year before an employee becomes eligible for Earned Leave">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="30"
                          max="365"
                          value={settings.el_min_days_service_eligibility ?? 180}
                          onChange={(e) => set('el_min_days_service_eligibility', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="el-threshold-input"
                        />
                        <span className="text-xs text-slate-500">days of service</span>
                      </div>
                    </Field>

                    <Field label="Carry Forward Cap" tooltip="Maximum unused Earned Leave days carried forward into next calendar year">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="0"
                          max="90"
                          value={settings.el_carry_forward_cap ?? 30}
                          onChange={(e) => set('el_carry_forward_cap', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="el-carry-input"
                        />
                        <span className="text-xs text-slate-500">days cap</span>
                      </div>
                    </Field>
                  </div>
                </div>

                {/* 3. Sick Leave (SL / Medical) */}
                <div className="p-3.5 bg-rose-50/60 rounded-xl border border-rose-200 space-y-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center gap-2">
                      <span className="w-2.5 h-2.5 rounded-full bg-rose-600"></span>
                      <h4 className="font-bold text-sm text-rose-950">Sick Leave (SL) — 6 Days & Medical Certificate Rule</h4>
                      <Badge className="bg-rose-100 text-rose-800 text-[10px] border-rose-200">Medical Proof Required</Badge>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <Field label="Annual Sick Leave Quota" tooltip="Total annual sick leave days allowed (default: 6 days per year)">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="1"
                          max="30"
                          value={settings.sl_annual_quota ?? 6}
                          onChange={(e) => set('sl_annual_quota', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="sl-quota-input"
                        />
                        <span className="text-xs text-slate-500">days / year</span>
                      </div>
                    </Field>

                    <Field label="Medical Certificate Threshold" tooltip="Number of consecutive sick leave days beyond which an official medical certificate is mandatory">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="1"
                          max="10"
                          value={settings.sl_requires_proof_after_days ?? 2}
                          onChange={(e) => set('sl_requires_proof_after_days', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="sl-proof-input"
                        />
                        <span className="text-xs text-slate-500">consecutive days (cert required for &gt; 2)</span>
                      </div>
                    </Field>
                  </div>
                  <div className="text-xs text-rose-800 bg-rose-100/70 p-2 rounded">
                    • <strong>Medical Proof Policy:</strong> For more than <strong>{settings.sl_requires_proof_after_days ?? 2} consecutive days</strong>, employee must submit a medical certificate from a registered medical practitioner. Supported leaves count 100% as eligible days in Day Factor.
                  </div>
                </div>

                {/* 4. Maternity Leave */}
                <div className="p-3.5 bg-pink-50/60 rounded-xl border border-pink-200 space-y-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center gap-2">
                      <span className="w-2.5 h-2.5 rounded-full bg-pink-600"></span>
                      <h4 className="font-bold text-sm text-pink-950">Maternity Leave — Statutory Benefit & Protection</h4>
                      <Badge className="bg-pink-100 text-pink-800 text-[10px] border-pink-200">Maternity Benefit Act 1961</Badge>
                    </div>
                  </div>

                  <div className="p-2.5 bg-pink-100/60 rounded-lg text-xs text-pink-950 border border-pink-200 space-y-1">
                    <p>• <strong>Entitlement:</strong> Up to <strong>26 weeks</strong> (including up to <strong>8 weeks before delivery</strong>). <strong>12 weeks</strong> for a woman with two or more surviving children, and for adoptive/commissioning mothers.</p>
                    <p>• <strong>Eligibility:</strong> Must have worked at least <strong>80 days</strong> in the 12 months immediately preceding the expected delivery date.</p>
                    <p>• <strong>Statutory Guarantees:</strong> Paid at 100% average daily wage. Legally protected against dismissal/termination during leave. 100% credited (+1.0 eligible day, 0% pool loss) in Day Factor.</p>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                    <Field label="Total Maternity Duration" tooltip="Standard statutory maternity duration for female employees">
                      <div className="flex items-center gap-1.5">
                        <input
                          type="number"
                          min="12"
                          max="52"
                          value={settings.maternity_total_weeks ?? 26}
                          onChange={(e) => set('maternity_total_weeks', parseInt(e.target.value))}
                          className="px-2 py-1.5 border rounded text-sm w-20 font-semibold"
                          data-testid="mat-total-input"
                        />
                        <span className="text-xs text-slate-500">weeks</span>
                      </div>
                    </Field>

                    <Field label="Max Pre-Delivery" tooltip="Maximum weeks permitted before expected delivery date">
                      <div className="flex items-center gap-1.5">
                        <input
                          type="number"
                          min="4"
                          max="12"
                          value={settings.maternity_pre_delivery_weeks ?? 8}
                          onChange={(e) => set('maternity_pre_delivery_weeks', parseInt(e.target.value))}
                          className="px-2 py-1.5 border rounded text-sm w-20 font-semibold"
                          data-testid="mat-pre-input"
                        />
                        <span className="text-xs text-slate-500">weeks</span>
                      </div>
                    </Field>

                    <Field label="2+ Children / Adoptive" tooltip="Duration for mother with 2 or more surviving children, or commissioning/adopting mother">
                      <div className="flex items-center gap-1.5">
                        <input
                          type="number"
                          min="6"
                          max="26"
                          value={settings.maternity_weeks_two_plus_children ?? 12}
                          onChange={(e) => set('maternity_weeks_two_plus_children', parseInt(e.target.value))}
                          className="px-2 py-1.5 border rounded text-sm w-20 font-semibold"
                          data-testid="mat-two-input"
                        />
                        <span className="text-xs text-slate-500">weeks</span>
                      </div>
                    </Field>

                    <Field label="Prior Service Work Days" tooltip="Minimum working days in preceding 12 months for maternity benefit eligibility">
                      <div className="flex items-center gap-1.5">
                        <input
                          type="number"
                          min="30"
                          max="240"
                          value={settings.maternity_eligibility_work_days ?? 80}
                          onChange={(e) => set('maternity_eligibility_work_days', parseInt(e.target.value))}
                          className="px-2 py-1.5 border rounded text-sm w-20 font-semibold"
                          data-testid="mat-service-input"
                        />
                        <span className="text-xs text-slate-500">days</span>
                      </div>
                    </Field>
                  </div>
                </div>

                {/* 5. Paternity Leave */}
                <div className="p-3.5 bg-cyan-50/60 rounded-xl border border-cyan-200 space-y-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center gap-2">
                      <span className="w-2.5 h-2.5 rounded-full bg-cyan-600"></span>
                      <h4 className="font-bold text-sm text-cyan-950">Paternity Leave</h4>
                      <Badge className="bg-cyan-100 text-cyan-800 text-[10px] border-cyan-200">5 Working Days</Badge>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <Field label="Paternity Leave Quota" tooltip="Paid working days allocated to eligible male employees for childbirth or adoption">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="1"
                          max="15"
                          value={settings.paternity_days ?? 5}
                          onChange={(e) => set('paternity_days', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="pat-days-input"
                        />
                        <span className="text-xs text-slate-500">working days</span>
                      </div>
                    </Field>

                    <Field label="Validity Window (Months)" tooltip="Period within which paternity leave must be availed from date of childbirth or legal adoption">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="1"
                          max="12"
                          value={settings.paternity_validity_months ?? 3}
                          onChange={(e) => set('paternity_validity_months', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="pat-window-input"
                        />
                        <span className="text-xs text-slate-500">months from childbirth / adoption</span>
                      </div>
                    </Field>
                  </div>
                </div>

                {/* 6. Bereavement Leave & Marriage Leave */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  {/* Bereavement */}
                  <div className="p-3.5 bg-slate-100/70 rounded-xl border border-slate-200 space-y-3">
                    <div className="flex items-center gap-2">
                      <span className="w-2.5 h-2.5 rounded-full bg-slate-600"></span>
                      <h4 className="font-bold text-sm text-slate-900">Bereavement Leave</h4>
                      <Badge className="bg-slate-200 text-slate-800 text-[10px]">3 Working Days</Badge>
                    </div>
                    <Field label="Bereavement Leave Quota" tooltip="Paid working days granted on the demise of an immediate family member">
                      <div className="flex items-center gap-2">
                        <input
                          type="number"
                          min="1"
                          max="10"
                          value={settings.bereavement_days ?? 3}
                          onChange={(e) => set('bereavement_days', parseInt(e.target.value))}
                          className="px-2.5 py-1.5 border rounded text-sm w-24 font-semibold"
                          data-testid="bereave-input"
                        />
                        <span className="text-xs text-slate-500">working days (immediate family)</span>
                      </div>
                    </Field>
                    <p className="text-[11px] text-slate-500">
                      Demise of spouse, child, parent, sibling, or parent-in-law. 100% credited in Day Factor.
                    </p>
                  </div>

                  {/* Marriage */}
                  <div className="p-3.5 bg-amber-50/70 rounded-xl border border-amber-200 space-y-3">
                    <div className="flex items-center gap-2">
                      <span className="w-2.5 h-2.5 rounded-full bg-amber-600"></span>
                      <h4 className="font-bold text-sm text-amber-950">Marriage Leave</h4>
                      <Badge className="bg-amber-100 text-amber-800 text-[10px]">3 Days (15d Notice)</Badge>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <Field label="Quota" tooltip="Paid days granted once during company employment for marriage">
                        <div className="flex items-center gap-1.5">
                          <input
                            type="number"
                            min="1"
                            max="7"
                            value={settings.marriage_days ?? 3}
                            onChange={(e) => set('marriage_days', parseInt(e.target.value))}
                            className="px-2 py-1.5 border rounded text-sm w-16 font-semibold"
                            data-testid="marriage-days-input"
                          />
                          <span className="text-xs text-slate-500">days</span>
                        </div>
                      </Field>
                      <Field label="Advance Notice" tooltip="Minimum days in advance an employee must apply">
                        <div className="flex items-center gap-1.5">
                          <input
                            type="number"
                            min="1"
                            max="60"
                            value={settings.marriage_advance_notice_days ?? 15}
                            onChange={(e) => set('marriage_advance_notice_days', parseInt(e.target.value))}
                            className="px-2 py-1.5 border rounded text-sm w-16 font-semibold"
                            data-testid="marriage-notice-input"
                          />
                          <span className="text-xs text-slate-500">days</span>
                        </div>
                      </Field>
                    </div>
                    <p className="text-[11px] text-amber-800">
                      Availed once during employment. Must apply at least 15 days in advance.
                    </p>
                  </div>
                </div>
              </div>
            </Section>

            {/* Section 4: Consecutive Leave & Sandwich Policy */}
            <Section title="Consecutive Leave & Sandwich Rules" icon={ShieldAlert} open={open.leave} onToggle={() => setOpen({ ...open, leave: !open.leave })} testid="section-sandwich">
              <Field label="Max Consecutive Leave Days">
                <input type="number" min="1" max="30" value={settings.max_consecutive_leave_days ?? 7} onChange={(e) => set('max_consecutive_leave_days', parseInt(e.target.value))} className="px-2 py-1.5 border rounded text-sm w-24" data-testid="consec-leave" />
              </Field>
              <ToggleRow
                label="Enforce Sandwich Leave"
                description="Friday + Monday leaves count weekend too (per company policy)"
                value={settings.enforce_sandwich_leave !== false}
                onChange={(v) => set('enforce_sandwich_leave', v)}
                testid="enforce-sandwich"
              />
            </Section>

            {/* Section 5: LWP & Regularization */}
            <Section title="LWP & Regularization" icon={ShieldAlert} open={open.lwp} onToggle={() => setOpen({ ...open, lwp: !open.lwp })} testid="section-lwp">
              <ToggleRow
                label="Auto-Mark LWP for Unapproved Absence"
                description="Employees absent without approved leave automatically marked LWP"
                value={settings.auto_mark_lwp_for_unapproved_absence !== false}
                onChange={(v) => set('auto_mark_lwp_for_unapproved_absence', v)}
                testid="enforce-lwp"
              />
              <Field label="Regularization Grace Days" tooltip="Days after the absence to submit a regularization request">
                <input type="number" min="0" max="30" value={settings.regularization_grace_days ?? 3} onChange={(e) => set('regularization_grace_days', parseInt(e.target.value))} className="px-2 py-1.5 border rounded text-sm w-24" data-testid="grace-days" />
              </Field>
            </Section>

            {/* Section 6: Office Location & Geofence (LEAMSS Thane HQ) */}
            <Section title="Office Location & Geofence (LEAMSS Thane HQ)" icon={MapPin} open={open.geofence} onToggle={() => setOpen({ ...open, geofence: !open.geofence })} testid="section-geofence">
              <Field label="Registered Office Name" tooltip="Official company office name for attendance verification">
                <input
                  type="text"
                  value={settings.office_name || 'Ladhani Education & Migration Services (Thane HQ)'}
                  onChange={(e) => set('office_name', e.target.value)}
                  className="px-2.5 py-1.5 border rounded text-sm w-full max-w-md font-medium"
                  data-testid="office-name-input"
                />
              </Field>

              <Field label="Office Street Address" tooltip="Physical building & street address in Thane West">
                <textarea
                  rows={2}
                  value={settings.office_address || 'Office No. 10, Laxmi Chambers, Londhe Compound, Shivaji Path Cross Rd, Near Goandevi Maidan, Naupada, Thane West - 400602'}
                  onChange={(e) => set('office_address', e.target.value)}
                  className="px-2.5 py-1.5 border rounded text-sm w-full max-w-md"
                  data-testid="office-address-input"
                />
              </Field>

              <Field label="GPS Coordinates & Verification Radius" tooltip="Exact latitude, longitude, and geofence radius for proximity detection">
                <div className="flex flex-wrap items-center gap-3">
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs text-slate-500 font-mono">Lat:</span>
                    <input
                      type="number"
                      step="0.000001"
                      value={settings.office_latitude ?? 19.189210}
                      onChange={(e) => set('office_latitude', parseFloat(e.target.value))}
                      className="px-2 py-1.5 border rounded text-sm font-mono w-32"
                      data-testid="office-lat-input"
                    />
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs text-slate-500 font-mono">Lng:</span>
                    <input
                      type="number"
                      step="0.000001"
                      value={settings.office_longitude ?? 72.975428}
                      onChange={(e) => set('office_longitude', parseFloat(e.target.value))}
                      className="px-2 py-1.5 border rounded text-sm font-mono w-32"
                      data-testid="office-lng-input"
                    />
                  </div>
                  <div className="flex items-center gap-1.5">
                    <span className="text-xs text-slate-500 font-mono">Radius:</span>
                    <input
                      type="number"
                      min="10"
                      max="1000"
                      value={settings.office_radius_meters ?? 150}
                      onChange={(e) => set('office_radius_meters', parseInt(e.target.value))}
                      className="px-2 py-1.5 border rounded text-sm font-mono w-20"
                      data-testid="office-radius-input"
                    />
                    <span className="text-xs text-slate-500">meters</span>
                  </div>
                </div>
              </Field>

              <div className="text-xs text-indigo-900 bg-indigo-50 border border-indigo-200 p-2.5 rounded flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center gap-1.5">
                  <Building className="h-4 w-4 text-indigo-600 flex-shrink-0" />
                  <span>
                    Current office location set to: <strong>Ladhani Education & Migration Services</strong>, Naupada, Thane West 400602.
                  </span>
                </div>
                <a
                  href={`https://www.google.com/maps?q=${settings.office_latitude ?? 19.189210},${settings.office_longitude ?? 72.975428}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-blue-600 hover:text-blue-800 underline font-semibold flex items-center gap-1"
                >
                  View on Google Maps ↗
                </a>
              </div>
            </Section>
          </div>

          {/* Sticky footer for tab 1 */}
          <div className="mt-6 pt-4 border-t border-slate-200 flex items-center justify-between" data-testid="save-footer">
            <div className="text-xs text-slate-500">
              {dirty ? (
                <span className="text-amber-600 font-semibold">● Unsaved changes</span>
              ) : (
                <span className="text-emerald-600">✓ All changes saved</span>
              )}
            </div>
            <div className="flex gap-2">
              <Button variant="outline" onClick={discard} disabled={!dirty || saving} data-testid="discard-btn">
                Discard
              </Button>
              <Button
                onClick={handleSave}
                disabled={!dirty || saving}
                className={settings?.is_admin ? 'bg-slate-900 hover:bg-slate-800 text-white' : 'bg-amber-600 hover:bg-amber-700 text-white'}
                data-testid="save-settings-btn"
              >
                <Save className="h-4 w-4 mr-1.5" />
                {saving
                  ? 'Saving...'
                  : settings?.is_admin
                  ? 'Save Changes (Admin)'
                  : 'Submit for Admin Approval'}
              </Button>
            </div>
          </div>

          {/* Company Timing & Rules Audit Trail & History */}
          <Card className="mt-8 p-5 bg-white border border-slate-200 rounded-xl space-y-3" data-testid="rules-history-card">
            <div className="flex items-center justify-between flex-wrap gap-2 pb-2 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <div className="p-1.5 bg-slate-900 text-white rounded-lg">
                  <Clock className="h-4 w-4" />
                </div>
                <div>
                  <h3 className="font-bold text-sm text-slate-900">
                    Company Timing & Rules Track History & Audit Trail ({settingsHistory.length})
                  </h3>
                  <p className="text-xs text-slate-500">
                    Full history of timing adjustments, approvals, and decisions with date, day of week, and time.
                  </p>
                </div>
              </div>
              <Badge variant="outline" className="text-xs">Complete Admin Audit Trail</Badge>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 px-3">Date, Day & Time (IST)</th>
                    <th className="py-2 px-3">Action / Decision</th>
                    <th className="py-2 px-3">Actor / Admin</th>
                    <th className="py-2 px-3">Changes Summary</th>
                    <th className="py-2 px-3">Reason / Justification</th>
                    <th className="py-2 px-3">Admin Notes</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-700">
                  {settingsHistory.length === 0 ? (
                    <tr>
                      <td colSpan="6" className="py-4 text-center text-slate-400 italic">
                        No timing or rule changes recorded yet.
                      </td>
                    </tr>
                  ) : (
                    settingsHistory.map((item) => (
                      <tr key={item.id} className="hover:bg-slate-50/50">
                        <td className="py-2.5 px-3 font-mono text-slate-600 whitespace-nowrap">
                          {item.formatted_datetime || `${item.day_of_week || ''}, ${item.date || ''} ${item.time_ist || ''}`}
                        </td>
                        <td className="py-2.5 px-3">
                          <Badge
                            variant="outline"
                            className={`text-[11px] ${
                              item.status === 'approved' || item.status === 'applied'
                                ? 'border-emerald-400 text-emerald-800 bg-emerald-50'
                                : item.status === 'rejected'
                                ? 'border-rose-400 text-rose-800 bg-rose-50'
                                : 'border-amber-400 text-amber-800 bg-amber-50'
                            }`}
                          >
                            {item.action || item.status}
                          </Badge>
                        </td>
                        <td className="py-2.5 px-3">
                          <p className="font-medium text-slate-900">{item.actor_name || 'Admin'}</p>
                          <p className="text-[10px] text-slate-400">{item.actor_role}</p>
                        </td>
                        <td className="py-2.5 px-3 max-w-xs font-mono text-[11px]">
                          {item.diff && Object.keys(item.diff).length > 0 ? (
                            <div className="space-y-0.5">
                              {Object.entries(item.diff).slice(0, 3).map(([k, d]) => (
                                <div key={k} className="truncate">
                                  <span className="font-semibold text-slate-800">{formatFieldName(k)}: </span>
                                  <span className="text-rose-500 line-through">{formatFieldValue(d.before)}</span>
                                  <span className="text-slate-400"> → </span>
                                  <span className="text-emerald-700 font-bold">{formatFieldValue(d.after)}</span>
                                </div>
                              ))}
                              {Object.keys(item.diff).length > 3 && (
                                <span className="text-[10px] text-slate-400 italic">+{Object.keys(item.diff).length - 3} more</span>
                              )}
                            </div>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 text-slate-600 max-w-xs truncate" title={item.reason}>
                          {item.reason || '—'}
                        </td>
                        <td className="py-2.5 px-3 text-slate-600 max-w-xs truncate" title={item.admin_note}>
                          {item.admin_note || '—'}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}

      {/* ════════════════════ TAB: LEAVE ENTITLEMENTS & POLICY RULES ════════════════════ */}
      {activeTab === 'leaves' && (
        <div className="space-y-6">
          {/* Statutory Protection Overview Banner */}
          <Card className="p-4 bg-gradient-to-r from-teal-50 to-emerald-50 border border-teal-200 text-xs text-teal-950">
            <div className="flex items-start justify-between flex-wrap gap-3">
              <div>
                <p className="font-bold text-sm text-teal-950 flex items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-teal-700" />
                  Company Leave Quotas, Statutory Protections & Day Factor Preservation
                </p>
                <div className="mt-1 space-y-1 text-teal-900 leading-relaxed">
                  <p>
                    • <strong>Statutory & Legal Rights Protection:</strong> Approved paid leave, annual leaves, statutory holidays, maternity leaves, medical leave supported by certificate, and leaves for POSH / legal proceedings count as <strong>+1.0 eligible days</strong> in Day Factor calculation. <strong>Nobody loses pool share for exercising a legal right</strong>.
                  </p>
                  <p>
                    • <strong>Admin & HR Head Authority:</strong> Admin changes take effect immediately company-wide upon saving. HR Head changes submit an approval proposal for Admin decision.
                  </p>
                  <p>
                    • <strong>Audit Log:</strong> All rule modifications are tracked with exact date, day of week, and time (IST).
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <Button
                  size="sm"
                  onClick={() => setShowLeaveTypesAudit(!showLeaveTypesAudit)}
                  variant="outline"
                  className="bg-white text-xs border-slate-300"
                >
                  <History className="h-3.5 w-3.5 mr-1" /> Audit Trail
                </Button>
                <Button
                  size="sm"
                  onClick={() => setShowCreateLeaveType(true)}
                  className="bg-leamss-teal-600 hover:bg-leamss-teal-700 text-xs text-white shadow-xs"
                >
                  <Plus className="h-3.5 w-3.5 mr-1" /> Add Custom Type
                </Button>
                <Button
                  size="sm"
                  onClick={() => setShowCreditCLModal(true)}
                  className="bg-blue-600 hover:bg-blue-700 text-xs text-white shadow-xs"
                >
                  <Sparkles className="h-3.5 w-3.5 mr-1" /> Credit Casual Leave
                </Button>
                <Button
                  size="sm"
                  onClick={() => setActiveTab('el_accrual')}
                  className="bg-emerald-700 hover:bg-emerald-800 text-xs text-white shadow-xs"
                >
                  <Award className="h-3.5 w-3.5 mr-1" /> Earned Leave Accrual Table ↗
                </Button>
              </div>
            </div>

            {/* Badges bar */}
            <div className="mt-3 pt-3 border-t border-teal-200/60 flex items-center justify-between text-xs text-teal-950 flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 font-semibold text-[10px]">
                  {leaveTypes.filter(t => t.is_active && !t.soft_deleted).length} active
                </Badge>
                {leaveTypes.filter(t => !t.is_active && !t.soft_deleted).length > 0 && (
                  <Badge variant="outline" className="text-slate-600 text-[10px]">
                    {leaveTypes.filter(t => !t.is_active && !t.soft_deleted).length} inactive
                  </Badge>
                )}
                {leaveTypes.some(t => t.soft_deleted) && (
                  <Badge variant="outline" className="text-rose-600 text-[10px]">
                    {leaveTypes.filter(t => t.soft_deleted).length} deleted
                  </Badge>
                )}
              </div>
              <span className="text-[11px] text-teal-800 font-mono">
                Company policy covers all 10 statutory categories + custom types (100% Day Factor synced)
              </span>
            </div>
          </Card>

          {/* Audit panel (if open) */}
          {showLeaveTypesAudit && (
            <Card className="p-4 border-slate-200 bg-white space-y-3">
              <div className="flex items-center justify-between border-b pb-2">
                <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wide flex items-center gap-1.5">
                  <History className="h-4 w-4 text-slate-600" /> Recent Leave Policy & Quota Audit Trail
                </h3>
                <Button size="sm" variant="ghost" onClick={() => setShowLeaveTypesAudit(false)} className="h-7 w-7 p-0">
                  <X className="h-4 w-4" />
                </Button>
              </div>
              {leaveTypesAuditLog.length === 0 ? (
                <p className="text-xs text-slate-400 italic">No recent policy modifications logged.</p>
              ) : (
                <div className="divide-y divide-slate-100 text-xs">
                  {leaveTypesAuditLog.map((a, idx) => (
                    <div key={idx} className="py-2 flex items-start justify-between flex-wrap gap-2">
                      <div>
                        <span className="font-semibold text-slate-800">{a.action?.toUpperCase()}</span> on{' '}
                        <code className="text-slate-600 bg-slate-100 px-1 py-0.5 rounded text-[11px]">{a.scope}</code>
                        {a.reason && <span className="ml-1 text-slate-500 italic">"{a.reason}"</span>}
                        <p className="text-[10px] text-slate-400 mt-0.5">
                          By: {a.actor_name || 'Admin'} • {a.created_at ? new Date(a.created_at).toLocaleString('en-IN') : '—'}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          )}

          {/* Leave Cards Grid — All 10 System Leaves + Custom Types */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {loadingLeaveTypes ? (
              <div className="col-span-full py-12 text-center text-slate-400">
                <RefreshCw className="h-6 w-6 animate-spin mx-auto text-teal-600 mb-2" />
                Loading company leave policies & quotas...
              </div>
            ) : leaveTypes.length === 0 ? (
              <div className="col-span-full py-8 text-center text-slate-400 italic">
                No leave types found. Click "Add Custom Type" to create one.
              </div>
            ) : (
              leaveTypes.map((lt) => (
                <LeaveTypeCard
                  key={lt.key}
                  lt={lt}
                  onEdit={() => setEditLeaveTypeItem(lt)}
                  onDelete={() => setDeleteLeaveTypeItem(lt)}
                  onToggleActive={(v) => handleToggleLeaveTypeActive(lt, v)}
                />
              ))
            )}
          </div>

          {/* Sticky footer for Tab 2 */}
          <div className="mt-6 pt-4 border-t border-slate-200 flex items-center justify-between">
            <div className="text-xs text-slate-500">
              {dirty ? (
                <span className="text-amber-600 font-semibold">● Unsaved changes</span>
              ) : (
                <span className="text-emerald-600">✓ All changes saved</span>
              )}
            </div>
            <div className="flex gap-2">
              <Button variant="outline" onClick={discard} disabled={!dirty || saving}>
                Discard
              </Button>
              <Button
                onClick={handleSave}
                disabled={!dirty || saving}
                className={settings?.is_admin ? 'bg-slate-900 hover:bg-slate-800 text-white' : 'bg-amber-600 hover:bg-amber-700 text-white'}
              >
                <Save className="h-4 w-4 mr-1.5" />
                {saving
                  ? 'Saving...'
                  : settings?.is_admin
                  ? 'Save Changes (Admin)'
                  : 'Submit for Admin Approval'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ════════════════════ TAB: EARNED LEAVE ACCRUAL & GRANTS ════════════════════ */}
      {activeTab === 'el_accrual' && (
        <div className="space-y-6">
          {/* Top Banner */}
          <Card className="p-4 bg-emerald-50 border border-emerald-200 text-xs text-emerald-950">
            <div className="flex items-start justify-between flex-wrap gap-2">
              <div>
                <p className="font-bold text-sm text-emerald-950 flex items-center gap-1.5">
                  <Award className="h-4 w-4 text-emerald-600" />
                  Statutory Earned Leave Engine (1 Day / 20 Days Worked after 180 Days on Rolls)
                </p>
                <div className="mt-1 space-y-1 text-emerald-900 leading-relaxed">
                  <p>
                    • <strong>Statutory Rule:</strong> Employees accrue <strong>1 day of Earned Leave for every 20 days of actual work performed</strong> (days with attendance punch).
                  </p>
                  <p>
                    • <strong>Eligibility Condition:</strong> Eligible only after completing <strong>180 days</strong> of work/service in the calendar year.
                  </p>
                  <p>
                    • <strong>Grant Authority:</strong> <strong>Admin</strong> can directly grant / credit EL to employee bucket lists. <strong>HR Head</strong> and <strong>Department Head</strong> can submit grant requests for Admin approval.
                  </p>
                </div>
              </div>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  onClick={loadElAccrual}
                  variant="outline"
                  className="text-xs bg-white text-emerald-800 border-emerald-300"
                >
                  <RefreshCw className={`h-3.5 w-3.5 mr-1 ${loadingElAccrual ? 'animate-spin' : ''}`} /> Refresh Accruals
                </Button>
                {elAccrualData?.employees?.filter(e => e.is_eligible && e.pending_to_credit > 0).length > 0 && (
                  <Button
                    size="sm"
                    onClick={() => {
                      setShowGrantELModal('batch');
                      setGrantELDays(1);
                      setGrantELReason('Statutory batch accrual credit (1 day / 20 days worked)');
                    }}
                    className="bg-emerald-700 hover:bg-emerald-800 text-xs text-white shadow-xs"
                  >
                    <Sparkles className="h-3.5 w-3.5 mr-1" />
                    Batch Credit All Eligible (
                    {elAccrualData.employees.filter(e => e.is_eligible && e.pending_to_credit > 0).length} Emps)
                  </Button>
                )}
              </div>
            </div>
          </Card>

          {/* Period Selection & Cycle Selector Bar */}
          <Card className="p-4 bg-white border border-slate-200 shadow-2xs rounded-xl space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-3">
              <div className="flex items-center gap-2 flex-wrap">
                <Calendar className="h-4 w-4 text-emerald-600" />
                <span className="text-xs font-bold text-slate-800 uppercase tracking-wide">
                  Accrual Crediting Cycle:
                </span>
                <div className="inline-flex rounded-lg border border-slate-200 p-0.5 bg-slate-50 text-xs">
                  <button
                    type="button"
                    onClick={() => {
                      setElPeriodType('quarter');
                      loadElAccrual({ period_type: 'quarter', quarter: elSelectedQuarter, month: elSelectedMonth, year: elSelectedYear });
                    }}
                    className={`px-3 py-1 font-semibold rounded-md transition-all ${
                      elPeriodType === 'quarter' ? 'bg-emerald-600 text-white shadow-xs' : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    Quarterly Cycle (Q1 – Q4)
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setElPeriodType('month');
                      loadElAccrual({ period_type: 'month', quarter: elSelectedQuarter, month: elSelectedMonth, year: elSelectedYear });
                    }}
                    className={`px-3 py-1 font-semibold rounded-md transition-all ${
                      elPeriodType === 'month' ? 'bg-emerald-600 text-white shadow-xs' : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    Monthly Cycle (Jan – Dec)
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setElPeriodType('year');
                      loadElAccrual({ period_type: 'year', quarter: elSelectedQuarter, month: elSelectedMonth, year: elSelectedYear });
                    }}
                    className={`px-3 py-1 font-semibold rounded-md transition-all ${
                      elPeriodType === 'year' ? 'bg-emerald-600 text-white shadow-xs' : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    Full Year
                  </button>
                </div>
              </div>

              {/* Year Selector */}
              <div className="flex items-center gap-2 text-xs">
                <span className="text-slate-500 font-medium">Year:</span>
                <select
                  value={elSelectedYear}
                  onChange={(e) => {
                    const y = parseInt(e.target.value, 10);
                    setElSelectedYear(y);
                    loadElAccrual({ year: y });
                  }}
                  className="px-2.5 py-1 border rounded-lg bg-white text-slate-800 font-bold"
                >
                  <option value={2025}>2025</option>
                  <option value={2026}>2026</option>
                  <option value={2027}>2027</option>
                </select>
              </div>
            </div>

            {/* Sub-Pills for Quarter or Month */}
            {elPeriodType === 'quarter' && (
              <div className="pt-2 border-t border-slate-100 flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-[11px] font-semibold text-slate-500">Select Quarter:</span>
                  {[
                    { id: 'Q1', label: 'Q1 (Jan – Mar)' },
                    { id: 'Q2', label: 'Q2 (Apr – Jun)' },
                    { id: 'Q3', label: 'Q3 (Jul – Sep)' },
                    { id: 'Q4', label: 'Q4 (Oct – Dec)' },
                  ].map((q) => (
                    <button
                      key={q.id}
                      type="button"
                      onClick={() => {
                        setElSelectedQuarter(q.id);
                        loadElAccrual({ quarter: q.id, period_type: 'quarter' });
                      }}
                      className={`px-3 py-1 text-xs rounded-lg font-bold border transition-all ${
                        elSelectedQuarter === q.id
                          ? 'bg-emerald-50 text-emerald-800 border-emerald-400 ring-2 ring-emerald-200'
                          : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
                      }`}
                    >
                      {q.label}
                    </button>
                  ))}
                </div>
                <div className="text-[11px] text-emerald-800 bg-emerald-50/80 px-2.5 py-1 rounded-md border border-emerald-200 font-medium">
                  Work days & 1/20 accrual calculated strictly for: <strong>{elAccrualData?.period_label || `${elSelectedQuarter} ${elSelectedYear}`}</strong>
                </div>
              </div>
            )}

            {elPeriodType === 'month' && (
              <div className="pt-2 border-t border-slate-100 flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="text-[11px] font-semibold text-slate-500 mr-1">Select Month:</span>
                  {[
                    'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                    'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'
                  ].map((mName, idx) => {
                    const mNum = idx + 1;
                    return (
                      <button
                        key={mNum}
                        type="button"
                        onClick={() => {
                          setElSelectedMonth(mNum);
                          loadElAccrual({ month: mNum, period_type: 'month' });
                        }}
                        className={`px-2.5 py-1 text-xs rounded-lg font-semibold border transition-all ${
                          elSelectedMonth === mNum
                            ? 'bg-emerald-50 text-emerald-800 border-emerald-400 ring-2 ring-emerald-200 font-bold'
                            : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
                        }`}
                      >
                        {mName}
                      </button>
                    );
                  })}
                </div>
                <div className="text-[11px] text-emerald-800 bg-emerald-50/80 px-2.5 py-1 rounded-md border border-emerald-200 font-medium">
                  Work days & 1/20 accrual calculated strictly for: <strong>{elAccrualData?.period_label || `${elSelectedMonth}/${elSelectedYear}`}</strong>
                </div>
              </div>
            )}
          </Card>

          {/* Accrual Statistics Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            <Card className="p-3 bg-white border-slate-200 text-center">
              <p className="text-[10px] uppercase font-bold text-slate-500">Total Employees</p>
              <p className="text-xl font-bold font-mono text-slate-900 mt-0.5">
                {elAccrualData?.employees?.length || 0}
              </p>
            </Card>

            <Card className="p-3 bg-emerald-50/70 border-emerald-200 text-center">
              <p className="text-[10px] uppercase font-bold text-emerald-800">Eligible (≥180d)</p>
              <p className="text-xl font-bold font-mono text-emerald-700 mt-0.5">
                {(elAccrualData?.employees || []).filter(e => e.is_eligible).length}
              </p>
            </Card>

            <Card className="p-3 bg-teal-50/70 border-teal-200 text-center">
              <p className="text-[10px] uppercase font-bold text-teal-800">Accrued EL (Total)</p>
              <p className="text-xl font-bold font-mono text-teal-700 mt-0.5">
                {(elAccrualData?.employees || []).reduce((acc, e) => acc + (e.el_accrued || 0), 0)} d
              </p>
            </Card>

            <Card className="p-3 bg-blue-50/70 border-blue-200 text-center">
              <p className="text-[10px] uppercase font-bold text-blue-800">Credited to Buckets</p>
              <p className="text-xl font-bold font-mono text-blue-700 mt-0.5">
                {(elAccrualData?.employees || []).reduce((acc, e) => acc + (e.already_credited || 0), 0)} d
              </p>
            </Card>

            <Card className="p-3 bg-amber-50/70 border-amber-200 text-center">
              <p className="text-[10px] uppercase font-bold text-amber-800">Pending to Credit</p>
              <p className="text-xl font-bold font-mono text-amber-700 mt-0.5">
                {(elAccrualData?.employees || []).reduce((acc, e) => acc + (e.pending_to_credit || 0), 0)} d
              </p>
            </Card>
          </div>

          {/* Pending Approval Requests Banner (if any) */}
          {grantRequests?.filter(r => r.status === 'pending_admin_approval').length > 0 && (
            <Card className="p-4 bg-amber-50 border border-amber-300 rounded-xl space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  <h4 className="font-bold text-sm text-amber-950">
                    Pending Admin Approvals for Leave Grants ({grantRequests.filter(r => r.status === 'pending_admin_approval').length})
                  </h4>
                </div>
                <Badge className="bg-amber-200 text-amber-900 border-amber-300">Approval Required</Badge>
              </div>

              <div className="divide-y divide-amber-200/60 text-xs text-amber-950">
                {grantRequests.filter(r => r.status === 'pending_admin_approval').map(req => (
                  <div key={req.id} className="py-2.5 flex items-center justify-between flex-wrap gap-2">
                    <div>
                      <p className="font-semibold text-slate-900">
                        {req.leave_type_key === 'earned_leave' ? 'Earned Leave' : 'Casual Leave'} Grant Proposal — {req.days} Day(s) for {req.user_ids?.length || 1} employee(s)
                      </p>
                      <p className="text-[11px] text-slate-500">
                        Requested by: <strong>{req.requested_by_name}</strong> ({req.requested_by_role}) • Reason: "{req.reason}" • {req.formatted_datetime}
                      </p>
                    </div>
                    {settings?.is_admin && (
                      <div className="flex items-center gap-2">
                        <Button
                          size="sm"
                          onClick={() => handleDecideGrantRequest(req.id, 'approve')}
                          className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs h-7 px-2.5"
                        >
                          Approve & Credit
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => handleDecideGrantRequest(req.id, 'reject')}
                          className="text-xs text-rose-600 border-rose-300 hover:bg-rose-50 h-7 px-2.5"
                        >
                          Reject
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Filter Bar */}
          <div className="flex items-center justify-between flex-wrap gap-2 pb-2">
            <div className="flex items-center gap-2 flex-wrap">
              <div className="relative">
                <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
                <input
                  type="text"
                  placeholder="Search name or ID..."
                  value={elSearch}
                  onChange={(e) => setElSearch(e.target.value)}
                  className="pl-8 pr-3 py-1.5 border rounded-lg text-xs w-48 bg-white"
                />
              </div>

              <select
                value={elFilterEligible}
                onChange={(e) => setElFilterEligible(e.target.value)}
                className="px-2.5 py-1.5 border rounded-lg text-xs bg-white text-slate-700"
              >
                <option value="all">All Eligibility</option>
                <option value="eligible">Eligible (≥180 Days on Rolls)</option>
                <option value="ineligible">Ineligible (&lt;180 Days)</option>
              </select>

              <select
                value={elFilterDept}
                onChange={(e) => setElFilterDept(e.target.value)}
                className="px-2.5 py-1.5 border rounded-lg text-xs bg-white text-slate-700"
              >
                <option value="all">All Departments</option>
                {Array.from(new Set((elAccrualData?.employees || []).map(e => e.department))).filter(Boolean).map(d => (
                  <option key={d} value={d}>{d}</option>
                ))}
              </select>
            </div>

            <span className="text-xs text-slate-500 font-mono">
              Showing {(elAccrualData?.employees || []).filter(e => {
                if (elFilterDept !== 'all' && e.department !== elFilterDept) return false;
                if (elFilterEligible === 'eligible' && !e.is_eligible) return false;
                if (elFilterEligible === 'ineligible' && e.is_eligible) return false;
                if (elSearch && !e.name.toLowerCase().includes(elSearch.toLowerCase()) && !e.employee_id.toLowerCase().includes(elSearch.toLowerCase())) return false;
                return true;
              }).length} of {elAccrualData?.employees?.length || 0} employees
            </span>
          </div>

          {/* Employee Table */}
          <Card className="p-0 overflow-hidden border border-slate-200 rounded-xl bg-white">
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 text-slate-500 uppercase font-semibold border-b">
                  <tr>
                    <th className="py-2.5 px-3">Employee</th>
                    <th className="py-2.5 px-3">Service on Rolls</th>
                    <th className="py-2.5 px-3">Eligibility (≥180d)</th>
                    <th className="py-2.5 px-3 text-center">Days Worked</th>
                    <th className="py-2.5 px-3 text-center">Accrued EL (1/20)</th>
                    <th className="py-2.5 px-3 text-center">Credited</th>
                    <th className="py-2.5 px-3 text-center">Pending Credit</th>
                    <th className="py-2.5 px-3 text-center">Bucket Avail</th>
                    <th className="py-2.5 px-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-700">
                  {loadingElAccrual ? (
                    <tr>
                      <td colSpan="9" className="py-8 text-center text-slate-400">
                        <RefreshCw className="h-5 w-5 animate-spin mx-auto text-emerald-600 mb-1" />
                        Calculating Earned Leave accruals across company...
                      </td>
                    </tr>
                  ) : (elAccrualData?.employees || []).filter(e => {
                    if (elFilterDept !== 'all' && e.department !== elFilterDept) return false;
                    if (elFilterEligible === 'eligible' && !e.is_eligible) return false;
                    if (elFilterEligible === 'ineligible' && e.is_eligible) return false;
                    if (elSearch && !e.name.toLowerCase().includes(elSearch.toLowerCase()) && !e.employee_id.toLowerCase().includes(elSearch.toLowerCase())) return false;
                    return true;
                  }).length === 0 ? (
                    <tr>
                      <td colSpan="9" className="py-8 text-center text-slate-400 italic">
                        No employees match the selected criteria.
                      </td>
                    </tr>
                  ) : (
                    (elAccrualData?.employees || []).filter(e => {
                      if (elFilterDept !== 'all' && e.department !== elFilterDept) return false;
                      if (elFilterEligible === 'eligible' && !e.is_eligible) return false;
                      if (elFilterEligible === 'ineligible' && e.is_eligible) return false;
                      if (elSearch && !e.name.toLowerCase().includes(elSearch.toLowerCase()) && !e.employee_id.toLowerCase().includes(elSearch.toLowerCase())) return false;
                      return true;
                    }).map((emp) => (
                      <tr key={emp.user_id} className="hover:bg-slate-50/70 transition-colors">
                        <td className="py-2.5 px-3">
                          <div className="font-bold text-slate-900">{emp.name}</div>
                          <div className="text-[10px] text-slate-400 font-mono">
                            {emp.employee_id} • {emp.department} • {emp.designation}
                          </div>
                        </td>

                        <td className="py-2.5 px-3 font-mono">
                          <div className="font-semibold text-slate-800">{emp.days_on_rolls_year} days</div>
                          <div className="text-[10px] text-slate-400">{emp.date_of_joining ? `Joined ${emp.date_of_joining}` : 'From Jan 1'}</div>
                        </td>

                        <td className="py-2.5 px-3">
                          <Badge className={`text-[10px] ${
                            emp.is_eligible
                              ? 'bg-emerald-100 text-emerald-800 border-emerald-300'
                              : 'bg-slate-100 text-slate-600 border-slate-200'
                          }`}>
                            {emp.is_eligible ? '✅ Eligible' : `⏳ Ineligible (<${emp.min_service_days_required}d)`}
                          </Badge>
                        </td>

                        <td className="py-2.5 px-3 text-center font-mono font-bold text-slate-800">
                          {emp.days_worked}
                        </td>

                        <td className="py-2.5 px-3 text-center font-mono font-bold text-emerald-700 bg-emerald-50/30">
                          {emp.el_accrued}
                        </td>

                        <td className="py-2.5 px-3 text-center font-mono text-slate-600">
                          {emp.already_credited}
                        </td>

                        <td className="py-2.5 px-3 text-center font-mono">
                          {emp.pending_to_credit > 0 ? (
                            <span className="font-bold text-amber-700 bg-amber-50 px-2 py-0.5 rounded border border-amber-200">
                              +{emp.pending_to_credit}
                            </span>
                          ) : (
                            <span className="text-slate-400">0</span>
                          )}
                        </td>

                        <td className="py-2.5 px-3 text-center font-mono font-semibold text-teal-700">
                          {emp.current_available} d
                        </td>

                        <td className="py-2.5 px-3 text-right">
                          <Button
                            size="sm"
                            onClick={() => {
                              setShowGrantELModal(emp);
                              setGrantELDays(emp.pending_to_credit > 0 ? emp.pending_to_credit : 1);
                              setGrantELReason(`Earned leave accrual grant for ${emp.name} (${emp.days_worked} work days)`);
                            }}
                            className={`text-xs h-7 px-2.5 ${
                              emp.pending_to_credit > 0
                                ? 'bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs'
                                : 'bg-slate-100 hover:bg-slate-200 text-slate-700 border border-slate-200'
                            }`}
                          >
                            <Plus className="h-3.5 w-3.5 mr-1" />
                            {settings?.is_admin ? 'Credit EL' : 'Request Grant'}
                          </Button>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* ════════════════════ TAB 2: SHIFT TIMINGS & DEPARTMENT PERMISSIONS ════════════════════ */}
      {activeTab === 'shifts' && (
        <div className="space-y-6">
          {/* Shift Policy Overview Banner */}
          <Card className="p-4 bg-indigo-50 border border-indigo-200 text-xs text-indigo-950">
            <div className="flex items-start justify-between flex-wrap gap-2">
              <div>
                <p className="font-bold text-sm text-indigo-950 flex items-center gap-1.5">
                  <Clock className="h-4 w-4 text-indigo-600" />
                  Shift Timing, Department Permissions & Late Mark Cutoff Rules
                </p>
                <div className="mt-1 space-y-1 text-indigo-900">
                  <p>
                    • <strong>Normal Working Hours:</strong> Standard <strong>8 hours per day</strong> (including <strong>1 hour lunch break</strong>, net work 7 hours). Weekly standard is <strong>48 hours per week</strong> (Mon–Sat) or 40 hours (Mon–Fri).
                  </p>
                  <p>
                    • <strong>Shift-wise Late Mark Grace (+15 mins):</strong> Late mark grace strictly applies shift-wise:
                    <span className="ml-1 font-semibold text-indigo-950">10:00 AM Shift → Late after 10:15 AM</span> |
                    <span className="ml-1 font-semibold text-indigo-950">11:00 AM Shift → Late after 11:15 AM</span>.
                  </p>
                  <p>
                    • <strong>Late Mark Deduction Rule:</strong> <strong>3 late arrivals per month are allowed</strong> (grace period, no penalty). Arrivals beyond 3 (4th, 5th, etc.) are adjusted as <strong>half day (0.5 day) of Casual Leave (CL)</strong>. Only if no leave balance is available is it treated as <strong>unpaid absence (0.5 day LWP)</strong>.
                  </p>
                  <p>
                    • <strong>Department Permissions & Approval:</strong> How many shifts exist, their timings, and which departments can choose which shift are decided by <strong>HR Head</strong> and <strong>Admin</strong>. HR Head changes require <strong>Admin Approval</strong> before taking effect. Admin can configure directly. All track history is preserved with exact date, day of week, and time (IST).
                  </p>
                </div>
              </div>
              {shiftsData?.can_request && (
                <Button
                  size="sm"
                  className="bg-indigo-600 hover:bg-indigo-700 text-xs text-white"
                  onClick={handleOpenAddShift}
                  data-testid="add-shift-btn"
                >
                  <Plus className="h-3.5 w-3.5 mr-1" />
                  {shiftsData.is_admin ? 'Configure / Add Shift' : 'Request Shift Change'}
                </Button>
              )}
            </div>
          </Card>

          {/* Pending Shift Approval Requests (Admin Queue) */}
          {shiftsData?.pending_requests?.length > 0 && (
            <Card className="p-5 border-2 border-amber-300 bg-amber-50/50" data-testid="pending-shift-approvals-card">
              <div className="flex items-center justify-between mb-3 border-b border-amber-200 pb-2">
                <div className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-700" />
                  <h3 className="font-bold text-sm text-amber-900">
                    Pending Shift Policy Approval Requests ({shiftsData.pending_requests.length})
                  </h3>
                </div>
                <Badge className="bg-amber-200 text-amber-900 text-xs">Admin Approval Required</Badge>
              </div>

              <div className="space-y-3">
                {shiftsData.pending_requests.map((req) => (
                  <div key={req.id} className="bg-white p-4 rounded-lg border border-amber-200 shadow-sm flex items-start justify-between flex-wrap gap-3">
                    <div className="space-y-1.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-bold text-slate-900 text-sm">{req.shift_name}</span>
                        <Badge variant="outline" className="text-xs bg-indigo-50 text-indigo-700 border-indigo-200">
                          {req.start_time} - {req.end_time}
                        </Badge>
                        <Badge variant="outline" className="text-xs bg-amber-50 text-amber-800 border-amber-300 font-mono">
                          Grace Cutoff: {req.grace_cutoff_time || addMinutes(req.start_time, 15)}
                        </Badge>
                      </div>

                      <div className="text-xs text-slate-600 flex items-center gap-2 flex-wrap">
                        <span>Allowed Departments:</span>
                        {(req.allowed_departments || ['all']).includes('all') ? (
                          <Badge variant="secondary" className="text-[11px] bg-slate-100">All Departments</Badge>
                        ) : (
                          (req.allowed_departments || []).map((d) => (
                            <Badge key={d} variant="outline" className="text-[11px] bg-indigo-50/50 text-indigo-800 border-indigo-200">
                              {d}
                            </Badge>
                          ))
                        )}
                      </div>

                      <p className="text-xs text-slate-600">
                        Requested by: <strong>{req.requested_by_name}</strong> ({req.requested_by_role}) on {req.date ? `${req.day_of_week}, ${req.date} at ${req.time_ist}` : new Date(req.created_at).toLocaleString()}
                      </p>
                      {req.reason && (
                        <p className="text-xs text-slate-500 italic">"Reason: {req.reason}"</p>
                      )}
                    </div>

                    {shiftsData.can_approve && (
                      <div className="flex items-center gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          className="border-rose-300 text-rose-700 hover:bg-rose-50 h-8 text-xs"
                          onClick={() => handleDecideShiftRequest(req.id, 'reject')}
                        >
                          <X className="h-3.5 w-3.5 mr-1" /> Reject
                        </Button>
                        <Button
                          size="sm"
                          className="bg-emerald-600 hover:bg-emerald-700 h-8 text-xs text-white"
                          onClick={() => handleDecideShiftRequest(req.id, 'approve')}
                        >
                          <Check className="h-3.5 w-3.5 mr-1" /> Approve & Apply
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Master Shifts & Department Permissions List */}
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="font-bold text-sm text-slate-900">Active Company Shifts & Department Access</h3>
                <p className="text-xs text-slate-500">Each shift includes an 8-hour total daily span, 1-hour lunch break, and shift-wise late grace cutoff.</p>
              </div>
              <Badge variant="outline" className="text-xs">
                {shiftsData?.shifts?.length || 0} Shift Schedules Configured
              </Badge>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {(shiftsData?.shifts || []).map((shift) => {
                const cutoff = shift.grace_cutoff_time || addMinutes(shift.start_time, shift.late_threshold_minutes || 15);
                const isAllDepts = (shift.allowed_departments || ['all']).includes('all');
                return (
                  <Card key={shift.id} className="p-4 border border-slate-200 bg-white hover:border-indigo-300 transition-all flex flex-col justify-between">
                    <div className="space-y-3">
                      <div className="flex items-start justify-between">
                        <div>
                          <div className="flex items-center gap-2 flex-wrap">
                            <h4 className="font-bold text-slate-900 text-sm">{shift.name}</h4>
                            {shift.is_default && (
                              <Badge className="bg-blue-100 text-blue-800 text-[10px] font-semibold border border-blue-200">
                                Default Shift
                              </Badge>
                            )}
                            <Badge className="bg-emerald-100 text-emerald-800 text-[10px] font-semibold border border-emerald-200">
                              Active
                            </Badge>
                          </div>
                          <p className="text-xs text-slate-500 mt-1">{shift.description || `${shift.start_time} - ${shift.end_time}`}</p>
                        </div>
                      </div>

                      {/* Timing & Cutoff Grid */}
                      <div className="grid grid-cols-3 gap-2 py-2 px-3 bg-slate-50 rounded-lg border border-slate-100 text-center">
                        <div>
                          <span className="text-[10px] font-semibold uppercase text-slate-400 block">Shift Timing</span>
                          <span className="text-xs font-bold text-slate-800 font-mono">{shift.start_time} - {shift.end_time}</span>
                        </div>
                        <div>
                          <span className="text-[10px] font-semibold uppercase text-amber-600 block">Grace Cutoff</span>
                          <span className="text-xs font-bold text-amber-700 font-mono">{cutoff}</span>
                          <span className="text-[9px] text-slate-400 block">+15m grace</span>
                        </div>
                        <div>
                          <span className="text-[10px] font-semibold uppercase text-slate-400 block">Daily Span</span>
                          <span className="text-xs font-bold text-indigo-700 font-mono">8.0 Hours</span>
                          <span className="text-[9px] text-slate-400 block">1h lunch incl.</span>
                        </div>
                      </div>

                      {/* Allowed Departments */}
                      <div>
                        <span className="text-xs font-semibold text-slate-700 block mb-1.5">Permitted Departments:</span>
                        <div className="flex flex-wrap gap-1.5">
                          {isAllDepts ? (
                            <Badge variant="secondary" className="text-xs bg-indigo-50 text-indigo-700 border border-indigo-200">
                              All Departments (Company-wide)
                            </Badge>
                          ) : (
                            (shift.allowed_departments || []).map((dept) => (
                              <Badge key={dept} variant="outline" className="text-xs bg-slate-50 text-slate-800 border-slate-300">
                                {dept}
                              </Badge>
                            ))
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Card Actions */}
                    <div className="flex items-center justify-end gap-2 pt-3 mt-3 border-t border-slate-100">
                      {shiftsData?.can_request && (
                        <Button
                          size="sm"
                          variant="outline"
                          className="text-xs h-7 border-slate-300 text-slate-700 hover:bg-slate-50"
                          onClick={() => handleOpenEditShift(shift)}
                        >
                          <Edit className="h-3 w-3 mr-1" /> Edit Departments / Timing
                        </Button>
                      )}
                      {shiftsData?.is_admin && !shift.is_default && (
                        <Button
                          size="sm"
                          variant="ghost"
                          className="text-xs h-7 text-rose-600 hover:bg-rose-50"
                          onClick={() => handleDeactivateShift(shift.id, shift.name)}
                        >
                          <Trash2 className="h-3 w-3" />
                        </Button>
                      )}
                    </div>
                  </Card>
                );
              })}
            </div>
          </div>

          {/* Shift Policy Track History & Audit Trail */}
          <Card className="p-5 bg-white border border-slate-200" data-testid="shift-history-card">
            <div className="flex items-center justify-between mb-3 border-b border-slate-100 pb-2">
              <div className="flex items-center gap-2">
                <History className="h-4 w-4 text-indigo-600" />
                <h3 className="font-bold text-sm text-slate-900">
                  Shift Policy Track History & Audit Trail ({shiftsHistory.length})
                </h3>
              </div>
              <Badge variant="outline" className="text-xs">Proper Date, Day & Time (IST) Log</Badge>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 px-3">Date & Day</th>
                    <th className="py-2 px-3">Time (IST)</th>
                    <th className="py-2 px-3">Shift & Grace Cutoff</th>
                    <th className="py-2 px-3">Allowed Departments</th>
                    <th className="py-2 px-3">Action / Decision</th>
                    <th className="py-2 px-3">Actor & Role</th>
                    <th className="py-2 px-3">Notes & Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-700">
                  {shiftsHistory.length === 0 ? (
                    <tr>
                      <td colSpan="7" className="py-4 text-center text-slate-400 italic">
                        No shift policy changes recorded in history yet.
                      </td>
                    </tr>
                  ) : (
                    shiftsHistory.map((item) => (
                      <tr key={item.id} className="hover:bg-slate-50/50">
                        <td className="py-2.5 px-3">
                          <span className="font-semibold text-slate-900 block">{item.date || new Date(item.created_at).toLocaleDateString()}</span>
                          <span className="text-slate-500 text-[11px]">{item.day_of_week || '—'}</span>
                        </td>
                        <td className="py-2.5 px-3">
                          <span className="font-mono text-slate-700 bg-slate-100 px-1.5 py-0.5 rounded text-[11px]">
                            {item.time_ist || new Date(item.created_at).toLocaleTimeString()}
                          </span>
                        </td>
                        <td className="py-2.5 px-3">
                          <div className="font-semibold text-slate-900">{item.shift_name}</div>
                          <div className="text-[11px] text-slate-500 font-mono">
                            {item.start_time} - {item.end_time} • Grace: <strong className="text-amber-700">{item.grace_cutoff_time || '15m'}</strong>
                          </div>
                        </td>
                        <td className="py-2.5 px-3">
                          <div className="flex flex-wrap gap-1 max-w-xs">
                            {(item.allowed_departments || ['all']).includes('all') ? (
                              <Badge variant="secondary" className="text-[10px] bg-slate-100">All</Badge>
                            ) : (
                              (item.allowed_departments || []).map((d) => (
                                <Badge key={d} variant="outline" className="text-[10px] bg-slate-50 text-slate-700">
                                  {d}
                                </Badge>
                              ))
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 px-3">
                          <Badge variant="outline" className={`text-[11px] ${
                            item.status === 'approved' || item.status === 'applied' ? 'border-emerald-400 text-emerald-800 bg-emerald-50' :
                            item.status === 'rejected' ? 'border-rose-400 text-rose-800 bg-rose-50' :
                            'border-amber-400 text-amber-800 bg-amber-50'
                          }`}>
                            {item.action || item.status}
                          </Badge>
                        </td>
                        <td className="py-2.5 px-3">
                          <p className="font-medium text-slate-900">{item.actor_name || 'Admin'}</p>
                          <p className="text-[10px] text-slate-400">{item.actor_role}</p>
                        </td>
                        <td className="py-2.5 px-3 text-slate-500 max-w-xs truncate" title={item.admin_note || item.reason}>
                          {item.admin_note || item.reason || '—'}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* ════════════════════ TAB 3: SATURDAY POLICIES & APPROVAL ════════════════════ */}
      {activeTab === 'saturday' && (
        <div className="space-y-6">
          {/* Policy Overview banner */}
          <Card className="p-4 bg-emerald-50 border border-emerald-200 text-xs text-emerald-900">
            <div className="flex items-start justify-between flex-wrap gap-2">
              <div>
                <p className="font-bold text-sm text-emerald-950 flex items-center gap-1.5">
                  <ShieldCheck className="h-4 w-4 text-emerald-600" />
                  Department Saturday Off Policy & Approval Workflow
                </p>
                <p className="mt-1 leading-relaxed text-emerald-800">
                  • <strong>Decided by HR Head & Admin:</strong> Options include <strong>All Saturdays Off</strong> (5-day work week), <strong>Alternate Saturdays Off</strong> (2nd & 4th Saturday off, default), or <strong>All Saturdays Working</strong> (Mon-Sat working).
                </p>
                <p className="leading-relaxed text-emerald-800">
                  • <strong>Approval Rule:</strong> When <strong>HR Head</strong> initiates a change, it requires <strong>Admin approval</strong> before taking effect. Admin can approve or reject with comments, or apply updates directly.
                </p>
                <p className="leading-relaxed font-semibold text-emerald-900 mt-1">
                  • <strong>Paid Off Days:</strong> Weekly Saturday off and Sundays are off for all and are monthly paid days (not marked LWP and no salary cut).
                </p>
              </div>
              {satData?.can_request && (
                <Button
                  size="sm"
                  className="bg-emerald-600 hover:bg-emerald-700 text-xs text-white"
                  onClick={() => {
                    setSatFormDept(satData.departments[0] || 'General');
                    setShowSatModal(true);
                  }}
                  data-testid="request-sat-policy-btn"
                >
                  <Calendar className="h-3.5 w-3.5 mr-1" />
                  {satData.is_admin ? 'Update Department Policy' : 'Request Policy Change'}
                </Button>
              )}
            </div>
          </Card>

          {/* Pending Admin Approvals (Visible to Admin) */}
          {satData?.pending_requests?.length > 0 && (
            <Card className="p-5 border-2 border-amber-300 bg-amber-50/50" data-testid="pending-approvals-card">
              <div className="flex items-center justify-between mb-3 border-b border-amber-200 pb-2">
                <div className="flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-700" />
                  <h3 className="font-bold text-sm text-amber-900">
                    Pending Saturday Policy Approval Requests ({satData.pending_requests.length})
                  </h3>
                </div>
                <Badge className="bg-amber-200 text-amber-900 text-xs">Admin Approval Required</Badge>
              </div>

              <div className="space-y-3">
                {satData.pending_requests.map((req) => (
                  <div key={req.id} className="bg-white p-4 rounded-lg border border-amber-200 shadow-sm flex items-start justify-between flex-wrap gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="font-bold text-slate-900 text-sm">{req.department} Department</span>
                        <Badge variant="outline" className="text-xs bg-slate-50">
                          {req.old_policy || 'alternate_saturdays_off'} → <strong className="text-emerald-700">{req.requested_policy}</strong>
                        </Badge>
                      </div>
                      <p className="text-xs text-slate-600">
                        Requested by: <strong>{req.requested_by_name}</strong> ({req.requested_by_role}) on {new Date(req.created_at).toLocaleString()}
                      </p>
                      {req.reason && (
                        <p className="text-xs text-slate-500 italic">"Reason: {req.reason}"</p>
                      )}
                    </div>

                    {satData.can_approve && (
                      <div className="flex items-center gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          className="border-rose-300 text-rose-700 hover:bg-rose-50 h-8 text-xs"
                          onClick={() => handleDecideSaturdayRequest(req.id, 'reject')}
                        >
                          <X className="h-3.5 w-3.5 mr-1" /> Reject
                        </Button>
                        <Button
                          size="sm"
                          className="bg-emerald-600 hover:bg-emerald-700 h-8 text-xs text-white"
                          onClick={() => handleDecideSaturdayRequest(req.id, 'approve')}
                        >
                          <Check className="h-3.5 w-3.5 mr-1" /> Approve & Apply
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Department Policies Grid */}
          <Card className="p-5 bg-white border border-slate-200">
            <h3 className="font-bold text-sm text-slate-900 mb-3 flex items-center gap-2">
              <Calendar className="h-4 w-4 text-emerald-600" />
              Active Department Saturday Policies
            </h3>

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {(satData?.departments || []).map((dept) => {
                const deptKey = dept.toLowerCase();
                const policyKey = satData?.policies?.[deptKey] || 'alternate_saturdays_off';
                const policyObj = (satData?.policy_options || []).find((p) => p.id === policyKey) || {
                  name: policyKey.replace(/_/g, ' '),
                  description: 'Configured department policy',
                };

                return (
                  <div key={dept} className="p-4 rounded-xl border border-slate-200 bg-slate-50/50 hover:bg-slate-50 transition-all flex flex-col justify-between">
                    <div>
                      <div className="flex items-center justify-between">
                        <h4 className="font-bold text-sm text-slate-900">{dept}</h4>
                        <Badge className={`text-xs ${
                          policyKey === 'all_saturdays_off' ? 'bg-emerald-100 text-emerald-800' :
                          policyKey === 'all_saturdays_working' ? 'bg-amber-100 text-amber-800' :
                          'bg-blue-100 text-blue-800'
                        }`}>
                          {policyObj.name}
                        </Badge>
                      </div>
                      <p className="text-xs text-slate-500 mt-2 leading-relaxed">
                        {policyObj.description}
                      </p>
                    </div>

                    <div className="mt-3 pt-2 border-t border-slate-200/60 flex items-center justify-between">
                      <span className="text-[11px] text-emerald-700 font-medium">✓ Paid Off Day</span>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 text-xs text-slate-600 hover:text-slate-900"
                        onClick={() => {
                          setSatFormDept(dept);
                          setSatFormPolicy(policyKey);
                          setShowSatModal(true);
                        }}
                      >
                        Change Policy
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          {/* Audit Trail & Track History */}
          <Card className="p-5 bg-white border border-slate-200" data-testid="sat-history-card">
            <div className="flex items-center justify-between mb-3 border-b border-slate-100 pb-2">
              <div className="flex items-center gap-2">
                <History className="h-4 w-4 text-emerald-600" />
                <h3 className="font-bold text-sm text-slate-900">
                  Saturday Policy Track History & Audit Trail ({satHistory.length})
                </h3>
              </div>
              <Badge variant="outline" className="text-xs">Complete Admin Audit Log</Badge>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 text-slate-500 uppercase">
                  <tr>
                    <th className="py-2 px-3">Date & Time</th>
                    <th className="py-2 px-3">Department</th>
                    <th className="py-2 px-3">Policy Shift</th>
                    <th className="py-2 px-3">Action / Decision</th>
                    <th className="py-2 px-3">Actor / Admin</th>
                    <th className="py-2 px-3">Notes</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-slate-700">
                  {satHistory.length === 0 ? (
                    <tr>
                      <td colSpan="6" className="py-4 text-center text-slate-400 italic">
                        No policy changes recorded yet.
                      </td>
                    </tr>
                  ) : (
                    satHistory.map((item) => (
                      <tr key={item.id} className="hover:bg-slate-50/50">
                        <td className="py-2.5 px-3 text-slate-500 font-mono">
                          {new Date(item.created_at).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' })}
                        </td>
                        <td className="py-2.5 px-3 font-semibold text-slate-900">
                          {item.department}
                        </td>
                        <td className="py-2.5 px-3">
                          <span className="text-slate-400">{item.old_policy || 'alternate'}</span>
                          <span className="mx-1 text-slate-400">→</span>
                          <span className="font-bold text-emerald-700">{item.new_policy}</span>
                        </td>
                        <td className="py-2.5 px-3">
                          <Badge variant="outline" className={`text-[11px] ${
                            item.status === 'approved' || item.status === 'applied' ? 'border-emerald-400 text-emerald-800 bg-emerald-50' :
                            item.status === 'rejected' ? 'border-rose-400 text-rose-800 bg-rose-50' :
                            'border-amber-400 text-amber-800 bg-amber-50'
                          }`}>
                            {item.action || item.status}
                          </Badge>
                        </td>
                        <td className="py-2.5 px-3">
                          <p className="font-medium text-slate-900">{item.actor_name || 'Admin'}</p>
                          <p className="text-[10px] text-slate-400">{item.actor_role}</p>
                        </td>
                        <td className="py-2.5 px-3 text-slate-500 max-w-xs truncate" title={item.admin_note || item.reason}>
                          {item.admin_note || item.reason || '—'}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </Card>
        </div>
      )}

      {/* ════════════════════ TAB 3: SHIFT TRACKING ════════════════════ */}
      {activeTab === 'tracking' && (() => {
        // Filter records by search query
        const filteredRecords = (trackingData?.records || []).filter((r) => {
          if (!trackingSearch?.trim()) return true;
          const q = trackingSearch.toLowerCase();
          return (
            (r.name && r.name.toLowerCase().includes(q)) ||
            (r.email && r.email.toLowerCase().includes(q)) ||
            (r.designation && r.designation.toLowerCase().includes(q)) ||
            (r.employee_id && r.employee_id.toLowerCase().includes(q)) ||
            (r.department && r.department.toLowerCase().includes(q)) ||
            (r.shift_name && r.shift_name.toLowerCase().includes(q))
          );
        });

        // Group by department if enabled
        const deptGroups = {};
        if (groupByDept) {
          filteredRecords.forEach((r) => {
            const d = r.department || 'General';
            if (!deptGroups[d]) deptGroups[d] = [];
            deptGroups[d].push(r);
          });
        }

        const MONTH_NAMES = [
          'January', 'February', 'March', 'April', 'May', 'June',
          'July', 'August', 'September', 'October', 'November', 'December',
        ];

        return (
          <div className="space-y-5">
            {/* ── Filters & Control Bar ── */}
            <Card className="p-4 bg-white border border-slate-200 shadow-sm space-y-3.5">
              {/* Row 1: Primary View Switcher (Week-wise | Date-wise | Month-wise) */}
              <div className="flex items-center justify-between flex-wrap gap-3 border-b border-slate-100 pb-3">
                <div className="flex items-center gap-1.5 p-1 bg-slate-100 rounded-lg">
                  <button
                    type="button"
                    onClick={() => setTrackingFilterType('week')}
                    className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
                      trackingFilterType === 'week'
                        ? 'bg-white text-slate-900 shadow-sm'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                    data-testid="filter-type-week"
                  >
                    <Calendar className="h-3.5 w-3.5 text-indigo-600" />
                    Week-wise Filter
                  </button>

                  <button
                    type="button"
                    onClick={() => setTrackingFilterType('date')}
                    className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
                      trackingFilterType === 'date'
                        ? 'bg-white text-slate-900 shadow-sm'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                    data-testid="filter-type-date"
                  >
                    <Clock className="h-3.5 w-3.5 text-blue-600" />
                    Date-wise Filter
                  </button>

                  <button
                    type="button"
                    onClick={() => setTrackingFilterType('month')}
                    className={`px-3 py-1.5 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all ${
                      trackingFilterType === 'month'
                        ? 'bg-white text-slate-900 shadow-sm'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                    data-testid="filter-type-month"
                  >
                    <CalendarDays className="h-3.5 w-3.5 text-emerald-600" />
                    Month-wise Filter
                  </button>
                </div>

                <div className="flex items-center gap-2">
                  <Badge variant="outline" className="text-xs font-mono bg-slate-50 text-slate-700 border-slate-300">
                    Active Period: {trackingData?.filter_label || '—'}
                  </Badge>
                </div>
              </div>

              {/* Row 2: Mode-Specific Controls */}
              {trackingFilterType === 'week' && (
                <div className="flex items-center justify-between flex-wrap gap-3">
                  <div className="flex items-center gap-2 flex-wrap">
                    <Button
                      size="sm"
                      variant={trackingWeek === 'next' ? 'default' : 'outline'}
                      className={`text-xs h-8 ${trackingWeek === 'next' ? 'bg-indigo-600 text-white hover:bg-indigo-700' : ''}`}
                      onClick={() => { setTrackingWeek('next'); setTrackingCustomWeekStart(''); }}
                    >
                      Next Week ({trackingData?.week_range?.start || 'Upcoming'})
                    </Button>
                    <Button
                      size="sm"
                      variant={trackingWeek === 'current' ? 'default' : 'outline'}
                      className={`text-xs h-8 ${trackingWeek === 'current' ? 'bg-indigo-600 text-white hover:bg-indigo-700' : ''}`}
                      onClick={() => { setTrackingWeek('current'); setTrackingCustomWeekStart(''); }}
                    >
                      Current Week
                    </Button>
                    <Button
                      size="sm"
                      variant={trackingWeek === 'prev' ? 'default' : 'outline'}
                      className={`text-xs h-8 ${trackingWeek === 'prev' ? 'bg-indigo-600 text-white hover:bg-indigo-700' : ''}`}
                      onClick={() => { setTrackingWeek('prev'); setTrackingCustomWeekStart(''); }}
                    >
                      Previous Week
                    </Button>
                  </div>

                  <div className="flex items-center gap-1.5 text-xs text-slate-600">
                    <span className="font-medium">Pick Any Week:</span>
                    <input
                      type="date"
                      value={trackingCustomWeekStart}
                      onChange={(e) => {
                        setTrackingCustomWeekStart(e.target.value);
                        setTrackingWeek('custom');
                      }}
                      className="px-2 py-1 border rounded text-xs font-mono text-slate-800"
                      title="Select any date to jump to that week"
                    />
                  </div>
                </div>
              )}

              {trackingFilterType === 'date' && (
                <div className="flex items-center justify-between flex-wrap gap-3">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs font-semibold text-slate-700">Select Date:</span>
                    <input
                      type="date"
                      value={trackingDate}
                      onChange={(e) => setTrackingDate(e.target.value)}
                      className="px-3 py-1.5 border rounded text-xs font-mono font-medium text-slate-800"
                    />
                    <Button
                      size="sm"
                      variant="outline"
                      className="text-xs h-8"
                      onClick={() => setTrackingDate(initTodayStr)}
                    >
                      Today
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      className="text-xs h-8"
                      onClick={() => {
                        const y = new Date();
                        y.setDate(y.getDate() - 1);
                        setTrackingDate(`${y.getFullYear()}-${String(y.getMonth() + 1).padStart(2, '0')}-${String(y.getDate()).padStart(2, '0')}`);
                      }}
                    >
                      Yesterday
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      className="text-xs h-8"
                      onClick={() => {
                        const t = new Date();
                        t.setDate(t.getDate() + 1);
                        setTrackingDate(`${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`);
                      }}
                    >
                      Tomorrow
                    </Button>
                  </div>

                  <Badge className="bg-blue-100 text-blue-900 border border-blue-200 text-xs">
                    {trackingData?.target_day_name || ''} · {trackingData?.target_date || trackingDate}
                  </Badge>
                </div>
              )}

              {trackingFilterType === 'month' && (
                <div className="flex items-center justify-between flex-wrap gap-3">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-xs font-semibold text-slate-700">Select Month:</span>
                    <select
                      value={trackingMonth}
                      onChange={(e) => setTrackingMonth(Number(e.target.value))}
                      className="px-2.5 py-1.5 border rounded text-xs font-medium text-slate-800"
                    >
                      {MONTH_NAMES.map((m, idx) => (
                        <option key={m} value={idx + 1}>{m}</option>
                      ))}
                    </select>

                    <input
                      type="number"
                      min="2024"
                      max="2035"
                      value={trackingYear}
                      onChange={(e) => setTrackingYear(Number(e.target.value))}
                      className="w-20 px-2.5 py-1.5 border rounded text-xs font-mono font-medium text-slate-800"
                    />
                  </div>

                  <Badge className="bg-emerald-100 text-emerald-900 border border-emerald-200 text-xs">
                    {MONTH_NAMES[trackingMonth - 1]} {trackingYear}
                  </Badge>
                </div>
              )}

              {/* Row 3: Department, Shift, Search & Group-by Filters */}
              <div className="flex items-center justify-between flex-wrap gap-3 pt-2 border-t border-slate-100">
                <div className="flex items-center gap-2 flex-1 min-w-[220px]">
                  <div className="relative w-full max-w-sm">
                    <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
                    <input
                      type="text"
                      placeholder="Search employee, designation, email, ID..."
                      value={trackingSearch}
                      onChange={(e) => setTrackingSearch(e.target.value)}
                      className="w-full pl-8 pr-3 py-1.5 border rounded text-xs text-slate-800"
                      data-testid="tracking-search-input"
                    />
                  </div>
                </div>

                <div className="flex items-center gap-2 flex-wrap">
                  {/* Department Filter */}
                  <div className="flex items-center gap-1.5 text-xs">
                    <span className="text-slate-500 font-medium">Department:</span>
                    <select
                      value={trackingDept}
                      onChange={(e) => setTrackingDept(e.target.value)}
                      className="px-2.5 py-1.5 border rounded text-xs text-slate-800 bg-white"
                      data-testid="tracking-dept-select"
                    >
                      <option value="all">All Departments ({trackingData?.departments?.length || 0})</option>
                      {(trackingData?.departments || ['HR', 'Sales', 'Marketing', 'Operations', 'Accounts', 'Engineering', 'General']).map((d) => (
                        <option key={d} value={d}>{d}</option>
                      ))}
                    </select>
                  </div>

                  {/* Shift Filter */}
                  <div className="flex items-center gap-1.5 text-xs">
                    <span className="text-slate-500 font-medium">Shift:</span>
                    <select
                      value={trackingShift}
                      onChange={(e) => setTrackingShift(e.target.value)}
                      className="px-2.5 py-1.5 border rounded text-xs text-slate-800 bg-white"
                      data-testid="tracking-shift-select"
                    >
                      <option value="all">All Shifts</option>
                      <option value="shift_standard">Standard Shift (10 AM - 7 PM)</option>
                      <option value="shift_late">Second Shift (11 AM - 8 PM)</option>
                    </select>
                  </div>

                  {/* Group By Department Toggle */}
                  <Button
                    size="sm"
                    variant={groupByDept ? 'default' : 'outline'}
                    className={`text-xs h-8 ${groupByDept ? 'bg-indigo-600 text-white hover:bg-indigo-700' : 'text-slate-700'}`}
                    onClick={() => setGroupByDept(!groupByDept)}
                    data-testid="toggle-group-by-dept"
                  >
                    <Layers className="h-3.5 w-3.5 mr-1" />
                    {groupByDept ? 'Grouped by Dept ✓' : 'Group by Dept'}
                  </Button>
                </div>
              </div>
            </Card>

            {/* ── Stats Cards ── */}
            <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
              <div className="p-3 bg-white rounded-lg border border-slate-200 shadow-sm">
                <p className="text-[10px] uppercase font-bold text-slate-500">Total Employees</p>
                <p className="text-2xl font-bold text-slate-900">{filteredRecords.length}</p>
                <p className="text-[10px] text-slate-400 mt-0.5">Matched Filter</p>
              </div>
              <div className="p-3 bg-white rounded-lg border border-slate-200 shadow-sm">
                <p className="text-[10px] uppercase font-bold text-emerald-600">Standard (10-7)</p>
                <p className="text-2xl font-bold text-emerald-700">
                  {filteredRecords.filter(r => r.shift_id === 'shift_standard').length}
                </p>
                <p className="text-[10px] text-emerald-600/70 mt-0.5">10:15 Cutoff · 8h span</p>
              </div>
              <div className="p-3 bg-white rounded-lg border border-slate-200 shadow-sm">
                <p className="text-[10px] uppercase font-bold text-blue-600">Second Shift (11-8)</p>
                <p className="text-2xl font-bold text-blue-700">
                  {filteredRecords.filter(r => r.shift_id === 'shift_late').length}
                </p>
                <p className="text-[10px] text-blue-600/70 mt-0.5">11:15 Cutoff · 8h span</p>
              </div>
              <div className="p-3 bg-white rounded-lg border border-slate-200 shadow-sm">
                <p className="text-[10px] uppercase font-bold text-emerald-600">Selected</p>
                <p className="text-2xl font-bold text-emerald-700">
                  {filteredRecords.filter(r => r.has_selected).length}
                </p>
                <p className="text-[10px] text-slate-400 mt-0.5">Employee Preferred</p>
              </div>
              <div className="p-3 bg-white rounded-lg border border-slate-200 shadow-sm">
                <p className="text-[10px] uppercase font-bold text-slate-500">Pending / Default</p>
                <p className="text-2xl font-bold text-slate-600">
                  {filteredRecords.filter(r => !r.has_selected).length}
                </p>
                <p className="text-[10px] text-slate-400 mt-0.5">Default Policy</p>
              </div>
            </div>

            {/* ── Table / Records Directory ── */}
            {groupByDept ? (
              // Grouped Department-Wise View
              <div className="space-y-4">
                {Object.keys(deptGroups).length === 0 ? (
                  <Card className="p-6 text-center text-slate-400 italic bg-white border border-slate-200">
                    No employees matched the selected filters.
                  </Card>
                ) : (
                  Object.keys(deptGroups).map((deptName) => (
                    <Card key={deptName} className="p-5 bg-white border border-slate-200 shadow-sm">
                      <div className="flex items-center justify-between mb-3 border-b border-slate-100 pb-2">
                        <div className="flex items-center gap-2">
                          <Badge className="bg-indigo-100 text-indigo-900 border border-indigo-200 text-xs font-bold uppercase">
                            {deptName} Department
                          </Badge>
                          <span className="text-xs text-slate-500 font-medium">
                            ({deptGroups[deptName].length} Employee{deptGroups[deptName].length > 1 ? 's' : ''})
                          </span>
                        </div>
                        <Badge variant="outline" className="text-xs font-mono">
                          Period: {trackingData?.filter_label}
                        </Badge>
                      </div>

                      <div className="overflow-x-auto">
                        <table className="w-full text-xs text-left">
                          <thead className="bg-slate-50 text-slate-500 uppercase">
                            <tr>
                              <th className="py-2 px-3">Employee & Designation</th>
                              <th className="py-2 px-3">Reporting Manager</th>
                              <th className="py-2 px-3">Assigned Shift</th>
                              <th className="py-2 px-3">Daily Span & Grace Cutoff</th>
                              <th className="py-2 px-3">Effective Date / Week</th>
                              <th className="py-2 px-3">Selection Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 text-slate-700">
                            {deptGroups[deptName].map((r) => (
                              <tr key={r.user_id} className="hover:bg-slate-50/50">
                                <td className="py-2.5 px-3">
                                  <div className="space-y-0.5">
                                    <div className="flex items-center gap-1.5 flex-wrap">
                                      <span className="font-bold text-slate-900">{r.name}</span>
                                      {r.employee_id && r.employee_id !== '—' && (
                                        <span className="text-[10px] font-mono bg-slate-100 text-slate-600 px-1.5 py-0.2 rounded">
                                          {r.employee_id}
                                        </span>
                                      )}
                                    </div>
                                    <div className="flex items-center gap-1.5 flex-wrap">
                                      <span className="text-[11px] font-semibold text-indigo-700 bg-indigo-50 px-1.5 py-0.2 rounded border border-indigo-100">
                                        {r.designation}
                                      </span>
                                      <span className="text-[11px] text-slate-400">· {r.email}</span>
                                    </div>
                                  </div>
                                </td>
                                <td className="py-2.5 px-3">
                                  <span className="font-medium text-slate-800">{r.manager_name}</span>
                                </td>
                                <td className="py-2.5 px-3">
                                  <Badge variant="outline" className={`text-xs font-medium ${
                                    r.shift_id === 'shift_late' ? 'border-blue-400 text-blue-700 bg-blue-50' : 'border-emerald-400 text-emerald-700 bg-emerald-50'
                                  }`}>
                                    {r.shift_name}
                                  </Badge>
                                </td>
                                <td className="py-2.5 px-3">
                                  <div className="font-mono text-slate-800 font-semibold text-xs">
                                    {r.shift_start} — {r.shift_end}
                                  </div>
                                  <div className="text-[11px] text-slate-500">8.0h span (1h lunch incl.)</div>
                                  <div className="text-[10px] text-amber-700 font-semibold font-mono">
                                    Grace cutoff: {r.grace_cutoff_time || addMinutes(r.shift_start, 15)}
                                  </div>
                                </td>
                                <td className="py-2.5 px-3">
                                  <span className="font-mono text-slate-800 font-medium block">
                                    {trackingFilterType === 'date' ? r.target_date : r.effective_week}
                                  </span>
                                  {trackingFilterType === 'date' && r.punch_info && (
                                    <Badge className="bg-emerald-100 text-emerald-800 text-[10px] mt-0.5">
                                      Punched in: {r.punch_info.punch_in_time}
                                    </Badge>
                                  )}
                                </td>
                                <td className="py-2.5 px-3">
                                  {r.has_selected ? (
                                    <div>
                                      <span className="text-emerald-700 font-semibold flex items-center gap-1">
                                        <Check className="h-3.5 w-3.5" /> Selected by Employee
                                      </span>
                                      {r.selected_at && (
                                        <span className="text-[10px] text-slate-400 block font-mono">
                                          {new Date(r.selected_at).toLocaleDateString()}
                                        </span>
                                      )}
                                      {r.notes && (
                                        <span className="text-[10px] text-slate-500 italic block">
                                          "{r.notes}"
                                        </span>
                                      )}
                                    </div>
                                  ) : (
                                    <span className="text-slate-400 italic">Default Schedule</span>
                                  )}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </Card>
                  ))
                )}
              </div>
            ) : (
              // Unified Flat Directory View
              <Card className="p-5 bg-white border border-slate-200 shadow-sm">
                <div className="flex items-center justify-between mb-3 border-b border-slate-100 pb-2 flex-wrap gap-2">
                  <h3 className="font-bold text-sm text-slate-900 flex items-center gap-2">
                    <FileCheck2 className="h-4 w-4 text-emerald-600" />
                    Employee Shift Schedule Directory ({filteredRecords.length})
                  </h3>
                  <div className="flex items-center gap-2">
                    <Badge variant="outline" className="text-xs font-mono">
                      Period: {trackingData?.filter_label}
                    </Badge>
                    <Badge variant="outline" className="text-xs bg-indigo-50 text-indigo-700 border-indigo-200">
                      Standard: 8h daily (1h lunch included, 48h/wk)
                    </Badge>
                  </div>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-xs text-left">
                    <thead className="bg-slate-50 text-slate-500 uppercase">
                      <tr>
                        <th className="py-2.5 px-3">Employee & Designation</th>
                        <th className="py-2.5 px-3">Department</th>
                        <th className="py-2.5 px-3">Reporting Manager</th>
                        <th className="py-2.5 px-3">Assigned Shift</th>
                        <th className="py-2.5 px-3">Daily Span & Cutoff</th>
                        <th className="py-2.5 px-3">Date / Week Range</th>
                        <th className="py-2.5 px-3">Selection Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 text-slate-700">
                      {filteredRecords.length === 0 ? (
                        <tr>
                          <td colSpan="7" className="py-6 text-center text-slate-400 italic">
                            No employees found matching the current filters.
                          </td>
                        </tr>
                      ) : (
                        filteredRecords.map((r) => (
                          <tr key={r.user_id} className="hover:bg-slate-50/50">
                            <td className="py-3 px-3">
                              <div className="space-y-0.5">
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span className="font-bold text-slate-900 text-sm">{r.name}</span>
                                  {r.employee_id && r.employee_id !== '—' && (
                                    <span className="text-[10px] font-mono bg-slate-100 text-slate-600 px-1.5 py-0.2 rounded">
                                      {r.employee_id}
                                    </span>
                                  )}
                                </div>
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span className="text-[11px] font-semibold text-indigo-700 bg-indigo-50 px-1.5 py-0.2 rounded border border-indigo-100">
                                    {r.designation}
                                  </span>
                                  <span className="text-[11px] text-slate-400">· {r.email}</span>
                                </div>
                              </div>
                            </td>
                            <td className="py-3 px-3">
                              <Badge variant="outline" className="text-xs bg-slate-50 text-slate-800 font-semibold border-slate-300">
                                {r.department}
                              </Badge>
                            </td>
                            <td className="py-3 px-3">
                              <span className="font-medium text-slate-800">{r.manager_name}</span>
                            </td>
                            <td className="py-3 px-3">
                              <Badge variant="outline" className={`text-xs font-semibold ${
                                r.shift_id === 'shift_late' ? 'border-blue-400 text-blue-700 bg-blue-50' : 'border-emerald-400 text-emerald-700 bg-emerald-50'
                              }`}>
                                {r.shift_name}
                              </Badge>
                            </td>
                            <td className="py-3 px-3">
                              <div className="font-mono text-slate-800 font-semibold text-xs">
                                {r.shift_start} — {r.shift_end}
                              </div>
                              <div className="text-[11px] text-slate-500">8.0h span (1h lunch incl.)</div>
                              <div className="text-[10px] text-amber-700 font-semibold font-mono">
                                Grace: {r.grace_cutoff_time || addMinutes(r.shift_start, 15)} (+15m)
                              </div>
                            </td>
                            <td className="py-3 px-3">
                              <span className="font-mono text-slate-800 font-medium block">
                                {trackingFilterType === 'date' ? (
                                  <>
                                    <span className="font-bold text-slate-900">{r.target_date}</span>
                                    <span className="text-[10px] text-slate-400 block">{trackingData?.target_day_name}</span>
                                  </>
                                ) : (
                                  <>
                                    <span>{r.effective_week}</span>
                                    <span className="text-[10px] text-slate-400 block">Mon – Sat</span>
                                  </>
                                )}
                              </span>
                              {trackingFilterType === 'date' && r.punch_info && (
                                <Badge className="bg-emerald-100 text-emerald-800 text-[10px] mt-0.5">
                                  Punched: {r.punch_info.punch_in_time}
                                </Badge>
                              )}
                            </td>
                            <td className="py-3 px-3">
                              {r.has_selected ? (
                                <div>
                                  <span className="text-emerald-700 font-semibold flex items-center gap-1">
                                    <Check className="h-3.5 w-3.5" /> Selected by Employee
                                  </span>
                                  {r.selected_at && (
                                    <span className="text-[10px] text-slate-400 block font-mono">
                                      Confirmed on {new Date(r.selected_at).toLocaleDateString()}
                                    </span>
                                  )}
                                  {r.notes && (
                                    <span className="text-[10px] text-slate-500 italic block">
                                      "{r.notes}"
                                    </span>
                                  )}
                                </div>
                              ) : (
                                <span className="text-slate-400 italic">Default Schedule</span>
                              )}
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}
          </div>
        );
      })()}

      {/* Shift Configuration & Department Permissions Modal */}
      {showShiftModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowShiftModal(false)}>
          <Card className="max-w-lg w-full p-6 bg-white space-y-4 shadow-xl max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b border-slate-100 pb-3">
              <div>
                <h2 className="text-lg font-bold text-slate-900">
                  {shiftForm.shift_id ? 'Edit Shift Timing & Department Permissions' : 'Configure New Shift Schedule'}
                </h2>
                <p className="text-xs text-slate-500 mt-1">
                  {shiftsData?.is_admin
                    ? 'Admin Mode: Changes will apply immediately and be logged to track history with date, day & time.'
                    : 'HR Head Mode: Proposal will be submitted to Admin for approval before taking effect.'}
                </p>
              </div>
              <button onClick={() => setShowShiftModal(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3.5">
              {/* Shift Name */}
              <div>
                <label className="text-xs font-semibold text-slate-700 uppercase">Shift Name</label>
                <input
                  type="text"
                  value={shiftForm.name}
                  onChange={(e) => setShiftForm({ ...shiftForm, name: e.target.value })}
                  placeholder="e.g. Standard Shift (10 AM - 7 PM)"
                  className="w-full mt-1 px-3 py-2 border rounded text-xs text-slate-800"
                />
              </div>

              {/* Timing & Cutoff */}
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-semibold text-slate-700 uppercase">Shift Start Time</label>
                  <input
                    type="time"
                    value={shiftForm.start_time}
                    onChange={(e) => {
                      const newStart = e.target.value;
                      const [h, m] = (newStart || '10:00').split(':').map(Number);
                      const endH = (h + 9) % 24;
                      const newEnd = `${String(endH).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
                      setShiftForm({ ...shiftForm, start_time: newStart, end_time: newEnd });
                    }}
                    className="w-full mt-1 px-3 py-2 border rounded text-xs font-mono text-slate-800"
                  />
                </div>
                <div>
                  <label className="text-xs font-semibold text-slate-700 uppercase">Shift End Time</label>
                  <input
                    type="time"
                    value={shiftForm.end_time}
                    onChange={(e) => setShiftForm({ ...shiftForm, end_time: e.target.value })}
                    className="w-full mt-1 px-3 py-2 border rounded text-xs font-mono text-slate-800"
                  />
                </div>
              </div>

              {/* Grace Cutoff & Lunch Display */}
              <div className="p-3 bg-amber-50 rounded-lg border border-amber-200 text-xs text-amber-950 space-y-1">
                <div className="flex items-center justify-between">
                  <span className="font-semibold">Shift Late Mark Grace Cutoff:</span>
                  <Badge className="bg-amber-200 text-amber-900 font-mono text-xs font-bold border border-amber-300">
                    {addMinutes(shiftForm.start_time || '10:00', 15)} (Start + 15m)
                  </Badge>
                </div>
                <p className="text-[11px] text-amber-800">
                  Late mark applies strictly after {addMinutes(shiftForm.start_time || '10:00', 15)}. Employees arriving after cutoff receive a late mark.
                </p>
                <div className="pt-1 border-t border-amber-200/60 flex items-center justify-between text-[11px] text-amber-900 font-medium">
                  <span>Daily Schedule Duration:</span>
                  <span>8.0 Hours (1.0 hr lunch break included)</span>
                </div>
              </div>

              {/* Department Permissions */}
              <div>
                <label className="text-xs font-semibold text-slate-700 uppercase block mb-1.5">
                  Which Departments Can Choose This Shift?
                </label>
                <div className="space-y-2">
                  <button
                    type="button"
                    onClick={() => handleToggleDept('all')}
                    className={`w-full py-1.5 px-3 rounded text-xs font-semibold border flex items-center justify-between transition-colors ${
                      (shiftForm.allowed_departments || []).includes('all')
                        ? 'bg-indigo-600 text-white border-indigo-600 shadow-sm'
                        : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100'
                    }`}
                  >
                    <span>All Departments (Company-wide Access)</span>
                    {(shiftForm.allowed_departments || []).includes('all') && <Check className="h-3.5 w-3.5" />}
                  </button>

                  <div className="text-[11px] text-slate-500 font-medium mt-1">Or select specific permitted departments:</div>
                  <div className="flex flex-wrap gap-1.5">
                    {(shiftsData?.departments || ['General', 'Sales', 'Marketing', 'Operations', 'Accounts', 'Engineering', 'HR']).map((dept) => {
                      const isSelected = !(shiftForm.allowed_departments || []).includes('all') && (shiftForm.allowed_departments || []).includes(dept);
                      return (
                        <button
                          key={dept}
                          type="button"
                          onClick={() => handleToggleDept(dept)}
                          className={`px-2.5 py-1 rounded text-xs font-medium border flex items-center gap-1 transition-colors ${
                            isSelected
                              ? 'bg-indigo-100 text-indigo-900 border-indigo-400 font-semibold'
                              : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                          }`}
                        >
                          {isSelected && <Check className="h-3 w-3 text-indigo-700" />}
                          {dept}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Reason / Justification */}
              <div>
                <label className="text-xs font-semibold text-slate-700 uppercase">Reason / Notes</label>
                <textarea
                  value={shiftForm.reason}
                  onChange={(e) => setShiftForm({ ...shiftForm, reason: e.target.value })}
                  placeholder="Explain the reason for configuring or updating this shift timing and department permissions..."
                  rows={2}
                  className="w-full mt-1 px-3 py-2 border rounded text-xs text-slate-800"
                />
              </div>

              <div className="bg-slate-50 p-2.5 rounded border border-slate-200 text-xs text-slate-600">
                3 late marks allowed per month. &gt;3 arrivals adjusted as 0.5 CL (or unpaid absence if no balance). All changes tracked with IST date, day & time.
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <Button variant="outline" size="sm" onClick={() => setShowShiftModal(false)}>
                Cancel
              </Button>
              <Button
                size="sm"
                className="bg-indigo-600 hover:bg-indigo-700 text-white"
                onClick={handleSubmitShiftPolicy}
                disabled={submittingShift}
              >
                {submittingShift ? 'Saving...' : shiftsData?.is_admin ? 'Save & Apply Shift' : 'Submit for Admin Approval'}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* Saturday Policy Modal */}
      {showSatModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowSatModal(false)}>
          <Card className="max-w-md w-full p-6 bg-white space-y-4 shadow-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b border-slate-100 pb-3">
              <div>
                <h2 className="text-lg font-bold text-slate-900">
                  {satData?.is_admin ? 'Update Department Saturday Policy' : 'Request Saturday Policy Change'}
                </h2>
                <p className="text-xs text-slate-500 mt-1">
                  {satData?.is_admin
                    ? 'Changes will apply immediately and be recorded in the audit history.'
                    : 'Submitting this will notify Admin for approval before taking effect.'}
                </p>
              </div>
            </div>

            <div className="space-y-3">
              <div>
                <label className="text-xs font-semibold text-slate-700 uppercase">Department</label>
                <select
                  value={satFormDept}
                  onChange={(e) => setSatFormDept(e.target.value)}
                  className="w-full mt-1 px-3 py-2 border rounded text-sm text-slate-800"
                >
                  {(satData?.departments || []).map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="text-xs font-semibold text-slate-700 uppercase">Saturday Policy</label>
                <div className="space-y-2 mt-1.5">
                  {(satData?.policy_options || []).map((opt) => (
                    <label
                      key={opt.id}
                      className={`block p-2.5 rounded-lg border cursor-pointer text-xs transition-all ${
                        satFormPolicy === opt.id
                          ? 'border-emerald-600 bg-emerald-50 text-emerald-950 font-medium'
                          : 'border-slate-200 hover:bg-slate-50 text-slate-700'
                      }`}
                      onClick={() => setSatFormPolicy(opt.id)}
                    >
                      <div className="flex items-center justify-between">
                        <span>{opt.name}</span>
                        {satFormPolicy === opt.id && <Check className="h-4 w-4 text-emerald-600" />}
                      </div>
                      <p className="text-[11px] text-slate-500 mt-0.5">{opt.description}</p>
                    </label>
                  ))}
                </div>
              </div>

              <div>
                <label className="text-xs font-semibold text-slate-700 uppercase">Reason / Justification</label>
                <textarea
                  value={satFormReason}
                  onChange={(e) => setSatFormReason(e.target.value)}
                  placeholder="Explain why this department requires this Saturday policy..."
                  rows={3}
                  className="w-full mt-1 px-3 py-2 border rounded text-xs text-slate-800"
                />
              </div>

              <div className="bg-slate-50 p-2.5 rounded border border-slate-200 text-xs text-slate-600">
                Weekly off Saturdays and all Sundays are monthly paid leaves (not marked absent/LWP and no money cut).
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <Button variant="outline" size="sm" onClick={() => setShowSatModal(false)}>
                Cancel
              </Button>
              <Button
                size="sm"
                className="bg-emerald-600 hover:bg-emerald-700 text-white"
                onClick={handleSubmitSaturdayPolicy}
                disabled={submittingSat}
              >
                {submittingSat ? 'Submitting...' : satData?.is_admin ? 'Apply Policy Now' : 'Submit for Admin Approval'}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* Timing & Rules Reason / Approval Submission Modal */}
      {showRulesReasonModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowRulesReasonModal(false)}>
          <Card className="max-w-lg w-full p-6 bg-white space-y-4 shadow-2xl rounded-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-start justify-between border-b border-slate-100 pb-3">
              <div>
                <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                  <ShieldAlert className="h-5 w-5 text-amber-600" />
                  {settings?.is_admin ? 'Confirm Timing & Rules Update' : 'Submit Rules Change for Admin Approval'}
                </h2>
                <p className="text-xs text-slate-500 mt-1">
                  {settings?.is_admin
                    ? 'As Admin, this will update live company settings immediately and log to audit.'
                    : 'As HR Head, changes will NOT be applied immediately and will NOT be seen as active until Admin approves.'}
                </p>
              </div>
            </div>

            {/* Changed fields list */}
            <div>
              <p className="text-xs font-semibold text-slate-700 uppercase mb-1.5">
                Proposed Changes ({Object.keys(computeDiff()).length} field(s))
              </p>
              <div className="max-h-48 overflow-y-auto space-y-1.5 p-2 bg-slate-50 border border-slate-200 rounded-lg text-xs font-mono">
                {Object.entries(computeDiff()).map(([k, val]) => (
                  <div key={k} className="flex items-center justify-between py-1 px-2 bg-white rounded border border-slate-100">
                    <span className="font-semibold text-slate-700">{formatFieldName(k)}:</span>
                    <div className="flex items-center gap-2">
                      <span className="text-rose-600 line-through">{formatFieldValue(original?.[k])}</span>
                      <span className="text-slate-400">→</span>
                      <span className="text-emerald-700 font-bold">{formatFieldValue(val)}</span>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Reason input */}
            <div>
              <label className="text-xs font-semibold text-slate-700 uppercase flex items-center justify-between">
                <span>Reason / Justification for this change <span className="text-rose-500">*</span></span>
                <span className="text-[11px] text-slate-400 normal-case font-normal">Required for Admin Approval</span>
              </label>
              <textarea
                value={rulesReason}
                onChange={(e) => setRulesReason(e.target.value)}
                rows={3}
                placeholder="Explain why this change is necessary (e.g. Revised company policy for Q4, Adjusted office timing for winter hours)..."
                className="w-full mt-1.5 p-2.5 border border-slate-300 rounded-lg text-xs text-slate-800 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-amber-500"
              />
            </div>

            <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg text-xs text-amber-900 flex items-start gap-2">
              <Clock className="h-4 w-4 text-amber-700 shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold text-amber-950">Approval Workflow Notice:</p>
                <p className="text-[11px] text-amber-900 mt-0.5">
                  Upon submission, your proposal will be dispatched to Admin. The active settings on the system will remain unchanged and your changes will NOT be seen as active until an Admin explicitly reviews and approves.
                </p>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowRulesReasonModal(false)}
                disabled={submittingRulesRequest}
              >
                Cancel
              </Button>
              <Button
                size="sm"
                className="bg-amber-600 hover:bg-amber-700 text-white font-semibold"
                onClick={handleConfirmSaveRules}
                disabled={submittingRulesRequest || (!rulesReason.trim() && !settings?.is_admin)}
              >
                {submittingRulesRequest
                  ? 'Submitting...'
                  : settings?.is_admin
                  ? 'Apply Changes Immediately'
                  : 'Submit for Admin Approval'}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* ════════════════════ MODAL: CREDIT CASUAL LEAVE TO BUCKET LIST ════════════════════ */}
      {showCreditCLModal && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <Card className="max-w-lg w-full p-6 bg-white rounded-2xl shadow-2xl border border-slate-200 space-y-4">
            <div className="flex items-start justify-between border-b pb-3">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-blue-100 text-blue-700 rounded-xl">
                  <Sparkles className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-base text-slate-900">
                    Credit Casual Leave to Employee Bucket List
                  </h3>
                  <p className="text-xs text-slate-500">
                    Allocates CL balance to all active employees' leave buckets
                  </p>
                </div>
              </div>
              <button
                onClick={() => setShowCreditCLModal(false)}
                className="text-slate-400 hover:text-slate-600 p-1 rounded-lg"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3.5 text-xs text-slate-700">
              <div className="p-3 bg-blue-50/80 rounded-xl border border-blue-200 leading-relaxed text-blue-900">
                <p className="font-semibold text-blue-950 flex items-center gap-1.5 mb-1">
                  <CheckCircle2 className="h-3.5 w-3.5 text-blue-600" />
                  Casual Leave Allocation Cycle
                </p>
                Allocate Casual Leave monthly (1 day) or quarterly (3 days) or custom amount to employee bucket lists (<code>leave_balances_col</code>).
              </div>

              {/* Allocation Cycle Selector */}
              <div>
                <label className="font-semibold text-slate-700 uppercase text-[10px] block mb-1">
                  Allocation Cycle / Period <span className="text-rose-500">*</span>
                </label>
                <div className="grid grid-cols-3 gap-2 mb-2">
                  <button
                    type="button"
                    onClick={() => {
                      setClPeriodType('month');
                      setCreditCLDays(1.0);
                      const monthNames = ['', 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
                      setCreditCLReason(`Monthly Casual Leave Credit — ${monthNames[clSelectedMonth]} ${elSelectedYear}`);
                    }}
                    className={`py-1.5 px-2 text-xs rounded-lg font-semibold border text-center transition-all ${
                      clPeriodType === 'month'
                        ? 'bg-blue-50 border-blue-400 text-blue-800 ring-2 ring-blue-200 font-bold'
                        : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    Monthly (1 Day)
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setClPeriodType('quarter');
                      setCreditCLDays(3.0);
                      setCreditCLReason(`Quarterly Casual Leave Credit — ${clSelectedQuarter} ${elSelectedYear}`);
                    }}
                    className={`py-1.5 px-2 text-xs rounded-lg font-semibold border text-center transition-all ${
                      clPeriodType === 'quarter'
                        ? 'bg-blue-50 border-blue-400 text-blue-800 ring-2 ring-blue-200 font-bold'
                        : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    Quarterly (3 Days)
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setClPeriodType('custom');
                      setCreditCLReason(`Special Casual Leave Credit ${elSelectedYear}`);
                    }}
                    className={`py-1.5 px-2 text-xs rounded-lg font-semibold border text-center transition-all ${
                      clPeriodType === 'custom'
                        ? 'bg-blue-50 border-blue-400 text-blue-800 ring-2 ring-blue-200 font-bold'
                        : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'
                    }`}
                  >
                    Custom Days
                  </button>
                </div>

                {clPeriodType === 'month' && (
                  <div className="flex items-center gap-2 mt-1">
                    <span className="text-[11px] text-slate-500 font-medium">Select Month:</span>
                    <select
                      value={clSelectedMonth}
                      onChange={(e) => {
                        const m = parseInt(e.target.value, 10);
                        setClSelectedMonth(m);
                        const monthNames = ['', 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
                        setCreditCLReason(`Monthly Casual Leave Credit — ${monthNames[m]} ${elSelectedYear}`);
                      }}
                      className="px-2.5 py-1 border rounded-lg text-xs bg-white text-slate-800 font-semibold"
                    >
                      {['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'].map((mName, idx) => (
                        <option key={idx + 1} value={idx + 1}>{mName} {elSelectedYear}</option>
                      ))}
                    </select>
                  </div>
                )}

                {clPeriodType === 'quarter' && (
                  <div className="flex items-center gap-2 mt-1">
                    <span className="text-[11px] text-slate-500 font-medium">Select Quarter:</span>
                    <div className="flex gap-1.5">
                      {['Q1', 'Q2', 'Q3', 'Q4'].map((q) => (
                        <button
                          key={q}
                          type="button"
                          onClick={() => {
                            setClSelectedQuarter(q);
                            setCreditCLReason(`Quarterly Casual Leave Credit — ${q} ${elSelectedYear}`);
                          }}
                          className={`px-2.5 py-1 text-xs rounded-md font-semibold border transition-all ${
                            clSelectedQuarter === q
                              ? 'bg-blue-600 text-white border-blue-600'
                              : 'bg-white text-slate-700 border-slate-200'
                          }`}
                        >
                          {q}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div>
                <label className="font-semibold text-slate-700 uppercase text-[10px] block mb-1">
                  Days to Credit per Employee <span className="text-rose-500">*</span>
                </label>
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    step="0.5"
                    min="0.5"
                    max="12"
                    value={creditCLDays}
                    onChange={(e) => setCreditCLDays(parseFloat(e.target.value) || 1)}
                    className="px-3 py-2 border rounded-lg text-sm w-32 font-bold font-mono focus:ring-2 focus:ring-blue-500"
                  />
                  <span className="text-xs text-slate-500 font-medium">Day(s)</span>
                </div>
              </div>

              <div>
                <label className="font-semibold text-slate-700 uppercase text-[10px] block mb-1">
                  Credit Reason / Audit Note <span className="text-rose-500">*</span>
                </label>
                <textarea
                  rows={2}
                  value={creditCLReason}
                  onChange={(e) => setCreditCLReason(e.target.value)}
                  placeholder="e.g. Monthly Casual Leave Credit — November 2026"
                  className="w-full px-3 py-2 border rounded-lg text-xs focus:ring-2 focus:ring-blue-500"
                />
              </div>

              <div className="text-[11px] text-slate-500 bg-slate-50 p-2.5 rounded-lg border border-slate-200">
                {settings?.is_admin ? (
                  <span className="text-emerald-700 font-medium">
                    ● Admin Authority: This will immediately update all active employee leave buckets in <code>leave_balances_col</code>.
                  </span>
                ) : (
                  <span className="text-amber-700 font-medium">
                    ● HR Head Request: This proposal will be submitted to Admin for one-click approval before updating balances.
                  </span>
                )}
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-3 border-t">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowCreditCLModal(false)}
                disabled={submittingCreditCL}
              >
                Cancel
              </Button>
              <Button
                size="sm"
                onClick={handleCreditCL}
                disabled={submittingCreditCL || !creditCLDays || creditCLDays <= 0}
                className="bg-blue-600 hover:bg-blue-700 text-white font-semibold"
              >
                <Sparkles className="h-3.5 w-3.5 mr-1" />
                {submittingCreditCL
                  ? 'Crediting...'
                  : settings?.is_admin
                  ? `Credit ${creditCLDays} Day(s) Now`
                  : `Submit ${creditCLDays} Day(s) for Approval`}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* ════════════════════ MODAL: GRANT EARNED LEAVE (INDIVIDUAL OR BATCH) ════════════════════ */}
      {showGrantELModal && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <Card className="max-w-xl w-full p-6 bg-white rounded-2xl shadow-2xl border border-slate-200 space-y-4">
            <div className="flex items-start justify-between border-b pb-3">
              <div className="flex items-center gap-2.5">
                <div className="p-2 bg-emerald-100 text-emerald-700 rounded-xl">
                  <Award className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-base text-slate-900">
                    {showGrantELModal === 'batch'
                      ? 'Batch Grant Earned Leave (Statutory Accrual)'
                      : `Grant Earned Leave — ${showGrantELModal?.name || 'Employee'}`}
                  </h3>
                  <p className="text-xs text-slate-500">
                    {showGrantELModal === 'batch'
                      ? `Credit pending accrued leave to all eligible employees (1 day per 20 days worked)`
                      : `Employee ID: ${showGrantELModal?.employee_id} • ${showGrantELModal?.department}`}
                  </p>
                </div>
              </div>
              <button
                onClick={() => setShowGrantELModal(null)}
                className="text-slate-400 hover:text-slate-600 p-1 rounded-lg"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="space-y-3.5 text-xs text-slate-700">
              {showGrantELModal !== 'batch' && showGrantELModal && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 p-3 bg-slate-50 rounded-xl border border-slate-200 font-mono text-center">
                  <div className="p-2 bg-white rounded-lg border border-slate-100">
                    <p className="text-[10px] text-slate-400 uppercase">Service on Rolls</p>
                    <p className="text-sm font-bold text-slate-800">{showGrantELModal.days_on_rolls_year} d</p>
                    <p className="text-[9px] text-emerald-600 font-semibold">{showGrantELModal.is_eligible ? 'Eligible (≥180d)' : 'Ineligible'}</p>
                  </div>
                  <div className="p-2 bg-white rounded-lg border border-slate-100">
                    <p className="text-[10px] text-slate-400 uppercase">Days Worked</p>
                    <p className="text-sm font-bold text-slate-800">{showGrantELModal.days_worked} d</p>
                    <p className="text-[9px] text-slate-400">Punches logged</p>
                  </div>
                  <div className="p-2 bg-white rounded-lg border border-slate-100">
                    <p className="text-[10px] text-slate-400 uppercase">Accrued / Credited</p>
                    <p className="text-sm font-bold text-emerald-700">{showGrantELModal.el_accrued} / {showGrantELModal.already_credited} d</p>
                    <p className="text-[9px] text-slate-400">Accrued (1/20)</p>
                  </div>
                  <div className="p-2 bg-white rounded-lg border border-slate-100">
                    <p className="text-[10px] text-slate-400 uppercase">Pending to Credit</p>
                    <p className="text-sm font-bold text-amber-700">+{showGrantELModal.pending_to_credit} d</p>
                    <p className="text-[9px] text-amber-600 font-semibold">Recommended</p>
                  </div>
                </div>
              )}

              {showGrantELModal === 'batch' && (
                <div className="p-3 bg-emerald-50 rounded-xl border border-emerald-200 text-emerald-950 space-y-1">
                  <p className="font-semibold text-xs text-emerald-950 flex items-center gap-1.5">
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    Statutory Batch Credit to All Eligible Staff
                  </p>
                  <p className="text-[11px] text-emerald-900 leading-relaxed">
                    This will grant Earned Leave to all employees who have worked <strong>≥180 days</strong> in the calendar year and have accrued leaves waiting to be credited based on their recorded punch logs (1 day per 20 days worked).
                  </p>
                </div>
              )}

              <div className="p-2.5 bg-emerald-50/70 border border-emerald-200 rounded-lg flex items-center justify-between text-xs text-emerald-950">
                <span className="font-semibold">Accrual Period / Cycle:</span>
                <span className="font-mono font-bold bg-white px-2 py-0.5 rounded border border-emerald-300 text-emerald-800">
                  {elAccrualData?.period_label || `${elSelectedQuarter} ${elSelectedYear}`}
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="font-semibold text-slate-700 uppercase text-[10px] block mb-1">
                    Days to Grant <span className="text-rose-500">*</span>
                  </label>
                  <div className="flex items-center gap-2">
                    <input
                      type="number"
                      step="0.5"
                      min="0.5"
                      max="30"
                      value={grantELDays}
                      onChange={(e) => setGrantELDays(parseFloat(e.target.value) || 1)}
                      className="px-3 py-2 border rounded-lg text-sm w-28 font-bold font-mono focus:ring-2 focus:ring-emerald-500"
                    />
                    <span className="text-xs text-slate-500 font-medium">Day(s)</span>
                  </div>
                </div>

                <div>
                  <label className="font-semibold text-slate-700 uppercase text-[10px] block mb-1">
                    Statutory Formula Basis
                  </label>
                  <p className="text-xs text-slate-600 pt-1 font-mono">
                    1 Day / {settings?.el_days_per_work_days ?? 20} Days Worked
                  </p>
                </div>
              </div>

              <div>
                <label className="font-semibold text-slate-700 uppercase text-[10px] block mb-1">
                  Reason / Approval Note <span className="text-rose-500">*</span>
                </label>
                <textarea
                  rows={2}
                  value={grantELReason}
                  onChange={(e) => setGrantELReason(e.target.value)}
                  placeholder="e.g. Statutory Earned Leave accrual for work performed in 2026 (eligible after 180 days service)"
                  className="w-full px-3 py-2 border rounded-lg text-xs focus:ring-2 focus:ring-emerald-500"
                />
              </div>

              <div className="text-[11px] text-slate-500 bg-slate-50 p-2.5 rounded-lg border border-slate-200">
                {settings?.is_admin ? (
                  <span className="text-emerald-700 font-medium">
                    ● Admin Direct Apply: Leaves will be credited directly to employee bucket list (<code>leave_balances_col</code>).
                  </span>
                ) : (
                  <span className="text-amber-700 font-medium">
                    ● HR Head / Dept Head Request: Submitted to Admin for approval. Leaves will be credited upon Admin approval.
                  </span>
                )}
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-3 border-t">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowGrantELModal(null)}
                disabled={submittingGrantEL}
              >
                Cancel
              </Button>
              <Button
                size="sm"
                onClick={() => handleGrantEL(showGrantELModal)}
                disabled={submittingGrantEL || !grantELDays || grantELDays <= 0}
                className="bg-emerald-700 hover:bg-emerald-800 text-white font-semibold"
              >
                <Award className="h-3.5 w-3.5 mr-1" />
                {submittingGrantEL
                  ? 'Processing...'
                  : settings?.is_admin
                  ? `Grant ${grantELDays} Day(s) EL Now`
                  : `Submit ${grantELDays} Day(s) EL for Approval`}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* ════════════════════ LEAVE TYPE MODALS (CREATE, EDIT, DEACTIVATE, DELETE) ════════════════════ */}
      {showCreateLeaveType && (
        <EditLeaveTypeModal
          mode="create"
          onClose={() => setShowCreateLeaveType(false)}
          onSuccess={() => {
            setShowCreateLeaveType(false);
            loadLeaveTypes();
            load();
          }}
        />
      )}

      {editLeaveTypeItem && (
        <EditLeaveTypeModal
          mode="edit"
          item={editLeaveTypeItem}
          onClose={() => setEditLeaveTypeItem(null)}
          onSuccess={() => {
            setEditLeaveTypeItem(null);
            loadLeaveTypes();
            load();
          }}
        />
      )}

      {deactivateLeaveTypeItem && (
        <DeactivateLeaveTypeModal
          item={deactivateLeaveTypeItem}
          onClose={() => setDeactivateLeaveTypeItem(null)}
          onSuccess={() => {
            setDeactivateLeaveTypeItem(null);
            loadLeaveTypes();
            load();
          }}
        />
      )}

      {deleteLeaveTypeItem && (
        <DeleteLeaveTypeModal
          item={deleteLeaveTypeItem}
          onClose={() => setDeleteLeaveTypeItem(null)}
          onSuccess={() => {
            setDeleteLeaveTypeItem(null);
            loadLeaveTypes();
            load();
          }}
        />
      )}
    </HRSettingsLayout>
  );
}

function Section({ title, icon: Icon, open, onToggle, children, testid }) {
  return (
    <Card className="overflow-hidden" data-testid={testid}>
      <button onClick={onToggle} className="w-full px-5 py-3 flex items-center justify-between text-left hover:bg-slate-50 border-b border-slate-100">
        <span className="flex items-center gap-2 font-semibold text-slate-800">
          <Icon className="h-4 w-4 text-leamss-teal-600" /> {title}
        </span>
        <ChevronDown className={`h-4 w-4 text-slate-400 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && <div className="p-5 space-y-3">{children}</div>}
    </Card>
  );
}

function Field({ label, tooltip, children }) {
  return (
    <div className="grid grid-cols-1 md:grid-cols-3 gap-2 md:gap-4 items-center">
      <label className="text-xs font-semibold text-slate-600 uppercase tracking-wide" title={tooltip}>
        {label}{tooltip && <span className="text-slate-400 ml-1">ⓘ</span>}
      </label>
      <div className="md:col-span-2">{children}</div>
    </div>
  );
}

function ToggleRow({ label, description, value, onChange, testid }) {
  return (
    <div className="flex items-start justify-between gap-3 py-2 border-b border-slate-100 last:border-0">
      <div>
        <p className="text-sm font-medium text-slate-800">{label}</p>
        {description && <p className="text-xs text-slate-500 mt-0.5">{description}</p>}
      </div>
      <Switch checked={!!value} onCheckedChange={onChange} data-testid={testid} />
    </div>
  );
}

function addMinutes(time, mins) {
  if (!time) return '';
  const [h, m] = time.split(':').map(Number);
  const totalMins = h * 60 + m + (mins || 0);
  const h2 = Math.floor(totalMins / 60) % 24;
  const m2 = totalMins % 60;
  return `${String(h2).padStart(2, '0')}:${String(m2).padStart(2, '0')}`;
}
