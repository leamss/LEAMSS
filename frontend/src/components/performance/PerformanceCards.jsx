import { useState, useEffect, useCallback, useMemo } from 'react';
import axios from 'axios';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { toast } from 'sonner';
import {
  TrendingUp, Award, Clock, Calendar, ShieldCheck, Scale, CheckCircle2,
  AlertTriangle, HeartPulse, Baby, FileText, Sparkles, ChevronRight,
  Info, Users, RefreshCw, UserCheck, Check, AlertCircle, XCircle,
  HelpCircle, ChevronDown, ChevronUp, Layers, Compass, Briefcase,
  Cpu, Receipt, BookOpen, Target, CheckCheck, Link2, Building2,
  ArrowLeft, Filter, User, CheckSquare, MoreHorizontal
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const MONTH_NAMES = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'
];

// Helper to render department icon
const renderDeptIcon = (deptKey, className = "h-4 w-4") => {
  switch (deptKey) {
    case 'sales': return <TrendingUp className={`${className} text-emerald-600`} />;
    case 'case_management': return <Briefcase className={`${className} text-blue-600`} />;
    case 'operations': return <Layers className={`${className} text-indigo-600`} />;
    case 'marketing': return <Sparkles className={`${className} text-purple-600`} />;
    case 'it': return <Cpu className={`${className} text-cyan-600`} />;
    case 'accounts': return <Receipt className={`${className} text-amber-600`} />;
    case 'hr': return <Users className={`${className} text-rose-600`} />;
    case 'trainers': return <Award className={`${className} text-orange-600`} />;
    case 'front_office': return <Compass className={`${className} text-teal-600`} />;
    default: return <Award className={`${className} text-emerald-600`} />;
  }
};

export default function PerformanceCards({ defaultUserId = null, showEmployeePicker = true }) {
  const now = new Date();
  const currentYear = now.getFullYear();
  const currentMonth = now.getMonth() + 1;
  const currentQuarter = Math.floor((now.getMonth()) / 3) + 1;
  const currentHalf = now.getMonth() < 6 ? 1 : 2;

  // Timeframe states
  const [periodType, setPeriodType] = useState('quarterly'); // 'monthly' | 'quarterly' | 'half_yearly' | 'yearly'
  const [year, setYear] = useState(currentYear);
  const [month, setMonth] = useState(currentMonth);
  const [quarter, setQuarter] = useState(currentQuarter);
  const [half, setHalf] = useState(currentHalf);

  // Department Template Switcher (Annexure 2)
  const [selectedDeptOverride, setSelectedDeptOverride] = useState('');

  // User and team selection
  const currentUser = JSON.parse(localStorage.getItem('user') || '{}');
  const userRole = String(currentUser?.role || '').toLowerCase();
  const userRbacRole = String(currentUser?.rbac_role || '').toLowerCase();
  const perms = currentUser?.permissions || [];
  const isDirectAdminOrHr = ['admin', 'superadmin', 'admin_owner', 'hr_head'].includes(userRole) ||
    ['admin', 'superadmin', 'admin_owner', 'hr_head'].includes(userRbacRole) ||
    perms.includes('system.view.all') ||
    perms.includes('compensation.manage');

  const [isAdminOrHr, setIsAdminOrHr] = useState(isDirectAdminOrHr);
  const [adminMode, setAdminMode] = useState(isDirectAdminOrHr ? 'approval_hub' : 'drilldown'); // 'approval_hub' | 'drilldown' | 'my_scorecard'

  const [selectedUserId, setSelectedUserId] = useState(defaultUserId || currentUser.id || '');
  const [availableEmployees, setAvailableEmployees] = useState([]);

  // Performance data state (single employee detailed view)
  const [data, setData] = useState(null);
  const [roleIncentive, setRoleIncentive] = useState(null);
  const [loading, setLoading] = useState(false);
  const [showAuditModal, setShowAuditModal] = useState(false);
  const [auditFilter, setAuditFilter] = useState('all'); // 'all' | 'legal' | 'half_day' | 'deductions'
  const [showAttendanceDetails, setShowAttendanceDetails] = useState(false);
  const [showEditKpiModal, setShowEditKpiModal] = useState(false);
  const [editKpiForm, setEditKpiForm] = useState({});
  const [savingKpis, setSavingKpis] = useState(false);

  // Department & Designation Approval Hub State
  const [rosterData, setRosterData] = useState(null);
  const [rosterLoading, setRosterLoading] = useState(false);
  const [selectedDeptKey, setSelectedDeptKey] = useState('all');
  const [selectedDesignation, setSelectedDesignation] = useState('all');
  const [searchRosterTerm, setSearchRosterTerm] = useState('');
  const [approvalStatusFilter, setApprovalStatusFilter] = useState('all'); // 'all' | 'pending' | 'approved'
  const [approvingUserId, setApprovingUserId] = useState(null);
  const [bulkApprovingDept, setBulkApprovingDept] = useState(false);
  const [selectedEmpIds, setSelectedEmpIds] = useState([]);

  // Load available employees for selector
  useEffect(() => {
    const fetchEmployees = async () => {
      try {
        const token = localStorage.getItem('token');
        const res = await axios.get(`${API}/performance/employees`, {
          headers: { Authorization: `Bearer ${token}` }
        });
        setAvailableEmployees(res.data.employees || []);
        if (res.data.is_admin_or_hr !== undefined) {
          setIsAdminOrHr(Boolean(res.data.is_admin_or_hr));
        }
      } catch (err) {
        console.error('Failed to load employee list', err);
      }
    };
    fetchEmployees();
  }, []);

  // Fetch performance metrics for single employee deep-dive
  const loadPerformance = useCallback(async () => {
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const params = new URLSearchParams({
        period: periodType,
        year: String(year),
      });

      if (periodType === 'monthly') params.set('month', String(month));
      if (periodType === 'quarterly') params.set('quarter', String(quarter));
      if (periodType === 'half_yearly') params.set('half', String(half));
      if (selectedUserId) params.set('user_id', selectedUserId);
      if (selectedDeptOverride) params.set('department', selectedDeptOverride);

      const [res, incRes] = await Promise.all([
        axios.get(`${API}/performance/overview?${params.toString()}`, {
          headers: { Authorization: `Bearer ${token}` }
        }),
        axios.get(`${API}/growth-pool/my-role-incentive?${params.toString()}`, {
          headers: { Authorization: `Bearer ${token}` }
        }).catch(() => ({ data: null })),
      ]);
      setData(res.data);
      setRoleIncentive(incRes?.data || null);
    } catch (err) {
      console.error(err);
      toast.error(err.response?.data?.detail || 'Failed to load performance metrics');
    } finally {
      setLoading(false);
    }
  }, [periodType, year, month, quarter, half, selectedUserId, selectedDeptOverride]);

  // Fetch Department & Designation Roster for Admin Approval Hub
  const loadRoster = useCallback(async () => {
    if (!isAdminOrHr) return;
    setRosterLoading(true);
    try {
      const token = localStorage.getItem('token');
      const params = new URLSearchParams({
        period: periodType,
        year: String(year),
      });
      if (periodType === 'quarterly') params.set('quarter', String(quarter));
      if (periodType === 'monthly') params.set('month', String(month));
      if (periodType === 'half_yearly') params.set('half', String(half));

      const res = await axios.get(`${API}/performance/department-roster?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setRosterData(res.data);
    } catch (err) {
      console.error('Failed to load department roster', err);
      toast.error('Failed to load department scorecards');
    } finally {
      setRosterLoading(false);
    }
  }, [isAdminOrHr, periodType, year, quarter, month, half]);

  useEffect(() => {
    if (isAdminOrHr && adminMode === 'approval_hub') {
      loadRoster();
    }
  }, [isAdminOrHr, adminMode, loadRoster]);

  useEffect(() => {
    if (adminMode === 'drilldown' || !isAdminOrHr) {
      loadPerformance();
    }
  }, [adminMode, isAdminOrHr, loadPerformance]);

  // Approve a single employee's scorecard
  const handleApproveEmployee = async (userId, e) => {
    if (e) e.stopPropagation();
    setApprovingUserId(userId);
    try {
      const token = localStorage.getItem('token');
      const periodKey = rosterData?.period_key || `${periodType}_${year}_${quarter}`;
      const res = await axios.post(`${API}/performance/scorecard/approve`, {
        user_id: userId,
        period: periodKey,
        action: 'approve',
        notes: `Approved by ${currentUser.name || 'Admin'}`,
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message || 'Scorecard approved successfully!');
      await loadRoster();
      if (selectedUserId === userId) {
        await loadPerformance();
      }
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Approval failed');
    } finally {
      setApprovingUserId(null);
    }
  };

  // Bulk approve entire department
  const handleBulkApproveDepartment = async (deptKey) => {
    setBulkApprovingDept(true);
    try {
      const token = localStorage.getItem('token');
      const periodKey = rosterData?.period_key || `${periodType}_${year}_${quarter}`;
      const res = await axios.post(`${API}/performance/department/approve`, {
        department: deptKey,
        period: periodKey,
        action: 'approve',
        notes: `Department bulk approved by ${currentUser.name || 'Admin'}`,
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message || `Department ${deptKey} approved!`);
      await loadRoster();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Bulk approval failed');
    } finally {
      setBulkApprovingDept(false);
    }
  };

  // Bulk approve checked employees
  const handleApproveSelected = async () => {
    if (selectedEmpIds.length === 0) return;
    setBulkApprovingDept(true);
    try {
      const token = localStorage.getItem('token');
      const periodKey = rosterData?.period_key || `${periodType}_${year}_${quarter}`;
      const res = await axios.post(`${API}/performance/department/approve`, {
        department: 'all',
        period: periodKey,
        action: 'approve',
        user_ids: selectedEmpIds,
        notes: `Bulk approved ${selectedEmpIds.length} scorecards`,
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message || `Approved ${selectedEmpIds.length} scorecards!`);
      setSelectedEmpIds([]);
      await loadRoster();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Bulk approval failed');
    } finally {
      setBulkApprovingDept(false);
    }
  };

  // Open single employee detailed drilldown
  const handleInspectEmployee = (userId) => {
    setSelectedUserId(userId);
    setSelectedDeptOverride('');
    setAdminMode('drilldown');
  };

  // Toggle selection for bulk actions
  const handleToggleSelectEmp = (userId) => {
    setSelectedEmpIds(prev =>
      prev.includes(userId) ? prev.filter(id => id !== userId) : [...prev, userId]
    );
  };

  const handleOpenEditKpis = () => {
    const initial = {};
    (data?.score_card?.role_kpis || []).forEach(k => {
      initial[k.key] = {
        target: k.target,
        actual: k.actual,
        label: k.label,
        max_points: k.max_points,
        type: k.type,
        unit: k.unit,
        description: k.description,
      };
    });
    setEditKpiForm(initial);
    setShowEditKpiModal(true);
  };

  const handleSaveKpiOverrides = async () => {
    setSavingKpis(true);
    try {
      const token = localStorage.getItem('token');
      const payloadKpis = {};
      Object.keys(editKpiForm).forEach(k => {
        payloadKpis[k] = {
          target: Number(editKpiForm[k].target),
          actual: Number(editKpiForm[k].actual),
        };
      });

      const periodKey = data?.period?.period_key || `${periodType}_${year}_${quarter}`;
      const res = await axios.post(`${API}/performance/scorecard/override`, {
        user_id: selectedUserId || currentUser.id,
        period: periodKey,
        role_kpis: payloadKpis,
        notes: 'Supervisor KPI actuals override via performance console',
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });

      toast.success(res.data.message || 'Scorecard overrides saved!');
      setShowEditKpiModal(false);
      await loadPerformance();
      if (isAdminOrHr) await loadRoster();
    } catch (err) {
      console.error(err);
      toast.error(err.response?.data?.detail || 'Failed to save KPI overrides');
    } finally {
      setSavingKpis(false);
    }
  };

  const handleResetKpiOverrides = async () => {
    setSavingKpis(true);
    try {
      const token = localStorage.getItem('token');
      const periodKey = data?.period?.period_key || `${periodType}_${year}_${quarter}`;
      const res = await axios.post(`${API}/performance/scorecard/override`, {
        user_id: selectedUserId || currentUser.id,
        period: periodKey,
        role_kpis: {},
        notes: 'Reset to default template actuals',
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message || 'Overrides reset to template defaults');
      setShowEditKpiModal(false);
      await loadPerformance();
      if (isAdminOrHr) await loadRoster();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to reset overrides');
    } finally {
      setSavingKpis(false);
    }
  };

  // Filter roster by department, designation, search, and approval status
  const activeDeptData = rosterData?.departments?.find(d => d.department_key === selectedDeptKey);

  const availableDesignations = useMemo(() => {
    const source = selectedDeptKey === 'all'
      ? (rosterData?.all_records || [])
      : (activeDeptData?.employees || []);
    const set = new Set();
    source.forEach(e => {
      if (e.designation) set.add(e.designation);
    });
    return Array.from(set).sort();
  }, [rosterData, selectedDeptKey, activeDeptData]);

  const filteredRosterEmployees = useMemo(() => {
    const source = selectedDeptKey === 'all'
      ? (rosterData?.all_records || [])
      : (activeDeptData?.employees || []);

    return source.filter(emp => {
      const matchSearch = !searchRosterTerm ||
        emp.name?.toLowerCase().includes(searchRosterTerm.toLowerCase()) ||
        emp.employee_id?.toLowerCase().includes(searchRosterTerm.toLowerCase());

      const matchDesignation = selectedDesignation === 'all' || emp.designation === selectedDesignation;

      const matchStatus = approvalStatusFilter === 'all' ||
        (approvalStatusFilter === 'approved' && emp.is_approved) ||
        (approvalStatusFilter === 'pending' && !emp.is_approved);

      return matchSearch && matchDesignation && matchStatus;
    });
  }, [rosterData, selectedDeptKey, activeDeptData, searchRosterTerm, selectedDesignation, approvalStatusFilter]);

  const scoreCard = data?.score_card;
  const dayFactorCard = data?.day_factor_card;
  const employee = data?.user;
  const periodMeta = data?.period;

  // Day Factor Color Tiers (Best / Better / Good / Needs Attention)
  const getDayFactorTierMeta = (factor) => {
    const val = Number(factor || 0);
    if (val >= 0.95) {
      return {
        tier: 'best',
        label: 'Best',
        badgeText: '⭐ Best (Full 100% Pool Share)',
        boxClass: 'bg-emerald-50 border-emerald-300',
        textClass: 'text-emerald-700',
        subTextClass: 'text-emerald-600',
        badgeClass: 'bg-emerald-600 text-white border-emerald-600',
        gradient: 'from-emerald-500 via-teal-500 to-green-600',
      };
    }
    if (val >= 0.80) {
      return {
        tier: 'better',
        label: 'Better',
        badgeText: '✨ Better (High Factor)',
        boxClass: 'bg-blue-50 border-blue-300',
        textClass: 'text-blue-700',
        subTextClass: 'text-blue-600',
        badgeClass: 'bg-blue-600 text-white border-blue-600',
        gradient: 'from-blue-500 via-teal-500 to-blue-600',
      };
    }
    if (val >= 0.65) {
      return {
        tier: 'good',
        label: 'Good',
        badgeText: '👌 Good (Standard Factor)',
        boxClass: 'bg-amber-50 border-amber-300',
        textClass: 'text-amber-800',
        subTextClass: 'text-amber-700',
        badgeClass: 'bg-amber-500 text-white border-amber-500',
        gradient: 'from-amber-500 via-yellow-500 to-amber-600',
      };
    }
    return {
      tier: 'needs_attention',
      label: 'Needs Attention',
      badgeText: `⚠️ Needs Attention (${(val * 100).toFixed(1)}%)`,
      boxClass: 'bg-rose-50 border-rose-300',
      textClass: 'text-rose-700',
      subTextClass: 'text-rose-600',
      badgeClass: 'bg-rose-600 text-white border-rose-600',
      gradient: 'from-rose-500 via-orange-500 to-red-600',
    };
  };

  const dfTierMeta = getDayFactorTierMeta(dayFactorCard?.day_factor);

  // Filter day audits
  const filteredAudits = (data?.audits || []).filter(item => {
    if (auditFilter === 'legal') return item.legal_right;
    if (auditFilter === 'half_day') return item.status === 'half_day';
    if (auditFilter === 'deductions') return item.status === 'unauthorized_absence' || item.status === 'suspended' || item.status === 'half_day';
    return true;
  });

  return (
    <div className="space-y-6 max-w-7xl mx-auto" data-testid="performance-cards-container">
      {/* ── TOP CONTROL BAR: TIMEFRAME & VIEW MODE ── */}
      <Card className="border-slate-200 shadow-xs bg-white">
        <CardContent className="p-4 sm:p-5 space-y-4">
          <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
            {/* Period Type Buttons */}
            <div className="space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 uppercase tracking-wider">
                <Calendar className="h-3.5 w-3.5 text-emerald-600" /> Evaluation Period
              </div>
              <div className="inline-flex p-1 bg-slate-100 rounded-lg gap-1 border border-slate-200">
                {[
                  { id: 'monthly', label: 'Monthly' },
                  { id: 'quarterly', label: 'Quarterly' },
                  { id: 'half_yearly', label: '6 Months (Half-Year)' },
                  { id: 'yearly', label: 'Yearly' },
                ].map(p => (
                  <button
                    key={p.id}
                    onClick={() => setPeriodType(p.id)}
                    className={`px-3 py-1.5 text-xs font-medium rounded-md transition-all ${
                      periodType === p.id
                        ? 'bg-white text-emerald-700 font-semibold shadow-xs'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                    data-testid={`period-tab-${p.id}`}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Sub-period & Year Pickers */}
            <div className="flex flex-wrap items-center gap-2">
              {/* Year Selector */}
              <select
                value={year}
                onChange={e => setYear(Number(e.target.value))}
                className="h-9 px-3 text-xs font-semibold border border-slate-300 rounded-lg bg-white text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500 shadow-2xs"
                data-testid="year-select"
              >
                {[2025, 2026, 2027].map(y => (
                  <option key={y} value={y}>{y}</option>
                ))}
              </select>

              {/* Monthly Picker */}
              {periodType === 'monthly' && (
                <select
                  value={month}
                  onChange={e => setMonth(Number(e.target.value))}
                  className="h-9 px-3 text-xs font-semibold border border-slate-300 rounded-lg bg-white text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500 shadow-2xs"
                  data-testid="month-select"
                >
                  {MONTH_NAMES.map((mName, idx) => (
                    <option key={mName} value={idx + 1}>{mName}</option>
                  ))}
                </select>
              )}

              {/* Quarterly Picker */}
              {periodType === 'quarterly' && (
                <div className="flex items-center gap-1.5">
                  {[
                    { q: 1, label: 'Q1 (Jan-Mar)' },
                    { q: 2, label: 'Q2 (Apr-Jun)' },
                    { q: 3, label: 'Q3 (Jul-Sep)' },
                    { q: 4, label: 'Q4 (Oct-Dec)' },
                  ].map(item => (
                    <button
                      key={item.q}
                      onClick={() => setQuarter(item.q)}
                      className={`px-3 py-1.5 text-xs font-medium rounded-lg border transition-all ${
                        quarter === item.q
                          ? 'bg-emerald-600 text-white border-emerald-600 font-semibold shadow-xs'
                          : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                      }`}
                      data-testid={`quarter-btn-${item.q}`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              )}

              {/* Half-Yearly Selector */}
              {periodType === 'half_yearly' && (
                <div className="flex items-center gap-1.5">
                  {[
                    { h: 1, label: 'H1 (Jan - Jun)' },
                    { h: 2, label: 'H2 (Jul - Dec)' },
                  ].map(item => (
                    <button
                      key={item.h}
                      onClick={() => setHalf(item.h)}
                      className={`px-3 py-1.5 text-xs font-medium rounded-lg border transition-all ${
                        half === item.h
                          ? 'bg-emerald-600 text-white border-emerald-600 font-semibold shadow-xs'
                          : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                      }`}
                      data-testid={`half-btn-${item.h}`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              )}

              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  if (isAdminOrHr && adminMode === 'approval_hub') loadRoster();
                  else loadPerformance();
                }}
                className="h-9 px-3 text-slate-600"
                title="Refresh metrics"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${(loading || rosterLoading) ? 'animate-spin' : ''}`} />
              </Button>
            </div>
          </div>

          {/* Admin & HR Head View Mode Switcher */}
          {isAdminOrHr && (
            <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setAdminMode('approval_hub')}
                  className={`px-3.5 py-1.5 text-xs font-bold rounded-lg transition-all flex items-center gap-2 ${
                    adminMode === 'approval_hub'
                      ? 'bg-emerald-600 text-white shadow-xs'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                  }`}
                  data-testid="admin-approval-hub-btn"
                >
                  <Building2 className="h-4 w-4" /> Department & Designation Approval Hub
                  {rosterData?.summary?.total_pending > 0 && (
                    <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-amber-400 text-amber-950 font-mono font-black">
                      {rosterData.summary.total_pending} Pending
                    </span>
                  )}
                </button>

                <button
                  type="button"
                  onClick={() => setAdminMode('drilldown')}
                  className={`px-3.5 py-1.5 text-xs font-bold rounded-lg transition-all flex items-center gap-2 ${
                    adminMode === 'drilldown'
                      ? 'bg-emerald-600 text-white shadow-xs'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                  }`}
                  data-testid="admin-drilldown-btn"
                >
                  <Award className="h-4 w-4" /> Individual Scorecard Deep-Dive
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setSelectedUserId(currentUser.id);
                    setSelectedDeptOverride('');
                    setAdminMode('drilldown');
                  }}
                  className={`px-3.5 py-1.5 text-xs font-bold rounded-lg transition-all flex items-center gap-2 ${
                    adminMode === 'drilldown' && selectedUserId === currentUser.id
                      ? 'bg-emerald-600 text-white shadow-xs'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                  }`}
                >
                  <User className="h-4 w-4" /> My Scorecard
                </button>
              </div>

              {/* Bulk actions banner if items checked */}
              {selectedEmpIds.length > 0 && adminMode === 'approval_hub' && (
                <div className="flex items-center gap-2 animate-in fade-in">
                  <Badge className="bg-emerald-100 text-emerald-900 border-emerald-300 font-mono text-xs">
                    {selectedEmpIds.length} Selected
                  </Badge>
                  <Button
                    size="sm"
                    onClick={handleApproveSelected}
                    disabled={bulkApprovingDept}
                    className="h-8 text-xs bg-emerald-600 hover:bg-emerald-700 text-white font-semibold"
                  >
                    <CheckCheck className="h-3.5 w-3.5 mr-1" />
                    {bulkApprovingDept ? 'Approving...' : 'Approve Selected'}
                  </Button>
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* ══════════════════════════════════════════════════════════════
          MODE 1: DEPARTMENT & DESIGNATION APPROVAL HUB (ADMIN DEFAULT)
         ══════════════════════════════════════════════════════════════ */}
      {isAdminOrHr && adminMode === 'approval_hub' && (
        <div className="space-y-6">
          {/* Top Summary Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3 sm:gap-4">
            <Card className="border-slate-200 bg-white shadow-xs">
              <CardContent className="p-3.5 space-y-1">
                <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider flex items-center justify-between">
                  <span>Evaluated Staff</span>
                  <Users className="h-4 w-4 text-slate-400" />
                </div>
                <div className="text-2xl font-black text-slate-900 font-mono">
                  {rosterData?.summary?.total_employees ?? '—'}
                </div>
                <div className="text-[10px] text-slate-400">9 Official Departments</div>
              </CardContent>
            </Card>

            <Card className="border-slate-200 bg-white shadow-xs">
              <CardContent className="p-3.5 space-y-1">
                <div className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider flex items-center justify-between">
                  <span>Company Average</span>
                  <Award className="h-4 w-4 text-emerald-600" />
                </div>
                <div className="text-2xl font-black text-emerald-700 font-mono">
                  {rosterData?.summary?.company_avg_score ?? '—'}<span className="text-xs text-slate-400">/100</span>
                </div>
                <div className="text-[10px] text-emerald-600 font-medium">Annexure 2 Composite</div>
              </CardContent>
            </Card>

            <Card className="border-amber-200 bg-amber-50/50 shadow-xs">
              <CardContent className="p-3.5 space-y-1">
                <div className="text-[11px] font-semibold text-amber-800 uppercase tracking-wider flex items-center justify-between">
                  <span>Pending Approval</span>
                  <Clock className="h-4 w-4 text-amber-600" />
                </div>
                <div className="text-2xl font-black text-amber-900 font-mono">
                  {rosterData?.summary?.total_pending ?? 0}
                </div>
                <div className="text-[10px] text-amber-700 font-medium">Awaiting HR / Admin Sign-Off</div>
              </CardContent>
            </Card>

            <Card className="border-emerald-200 bg-emerald-50/50 shadow-xs">
              <CardContent className="p-3.5 space-y-1">
                <div className="text-[11px] font-semibold text-emerald-800 uppercase tracking-wider flex items-center justify-between">
                  <span>Approved Scorecards</span>
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                </div>
                <div className="text-2xl font-black text-emerald-900 font-mono">
                  {rosterData?.summary?.total_approved ?? 0}
                </div>
                <div className="text-[10px] text-emerald-700 font-medium">
                  {rosterData?.summary?.approval_percentage ?? 0}% Completed
                </div>
              </CardContent>
            </Card>

            <Card className="border-teal-200 bg-teal-50/50 shadow-xs">
              <CardContent className="p-3.5 space-y-1">
                <div className="text-[11px] font-semibold text-teal-800 uppercase tracking-wider flex items-center justify-between">
                  <span>Avg Day Factor</span>
                  <Scale className="h-4 w-4 text-teal-600" />
                </div>
                <div className="text-2xl font-black text-teal-900 font-mono">
                  {rosterData?.summary?.company_avg_day_factor ?? '1.0000'}
                </div>
                <div className="text-[10px] text-teal-700 font-medium">100% Legal Leave Safe</div>
              </CardContent>
            </Card>
          </div>

          {/* Department Filter Pills */}
          <div className="flex gap-2 overflow-x-auto pb-2 snap-x text-xs">
            <button
              onClick={() => { setSelectedDeptKey('all'); setSelectedDesignation('all'); }}
              className={`px-3.5 py-2 rounded-xl font-bold flex items-center gap-1.5 whitespace-nowrap transition-all shadow-2xs ${
                selectedDeptKey === 'all'
                  ? 'bg-slate-900 text-white ring-2 ring-slate-700'
                  : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
              }`}
            >
              <Building2 className="h-4 w-4" /> All Departments ({rosterData?.summary?.total_employees || 0})
            </button>

            {(rosterData?.departments || []).map(dept => {
              const isActive = selectedDeptKey === dept.department_key;
              const isFullyApproved = dept.total_employees > 0 && dept.approval_status === 'approved';
              const hasPending = dept.pending_count > 0;

              return (
                <button
                  key={dept.department_key}
                  onClick={() => { setSelectedDeptKey(dept.department_key); setSelectedDesignation('all'); }}
                  className={`px-3.5 py-2 rounded-xl font-semibold flex items-center gap-2 whitespace-nowrap transition-all shadow-2xs ${
                    isActive
                      ? 'bg-emerald-600 text-white font-bold ring-2 ring-emerald-400'
                      : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  {renderDeptIcon(dept.department_key, "h-4 w-4")}
                  <span>{dept.department_name}</span>
                  <span className={`px-1.5 py-0.2 rounded-full text-[10px] font-mono ${
                    isActive ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-600'
                  }`}>
                    {dept.total_employees}
                  </span>
                  {hasPending && (
                    <span className="h-2 w-2 rounded-full bg-amber-400" title="Has pending approvals" />
                  )}
                  {isFullyApproved && (
                    <Check className="h-3 w-3 text-emerald-400" title="All approved" />
                  )}
                </button>
              );
            })}
          </div>

          {/* Active Department Overview & One-Click Department Approval Banner */}
          <Card className="border-slate-200 bg-white shadow-xs">
            <CardHeader className="pb-3 border-b border-slate-100">
              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <div className="p-2 rounded-xl bg-emerald-100 text-emerald-800">
                      {renderDeptIcon(selectedDeptKey, "h-5 w-5")}
                    </div>
                    <div>
                      <CardTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
                        {selectedDeptKey === 'all' ? 'All Company Scorecards' : `${activeDeptData?.department_name} Department`}
                        <Badge variant="outline" className="text-xs font-mono font-bold">
                          {selectedDeptKey === 'all' ? `${rosterData?.all_records?.length || 0} Staff` : `${activeDeptData?.total_employees || 0} Staff`}
                        </Badge>
                      </CardTitle>
                      <CardDescription className="text-xs text-slate-500">
                        {selectedDeptKey === 'all'
                          ? 'Review, calibrate KPI actuals, and approve scorecards across all departments and designations.'
                          : `Department Performance: Avg Score ${activeDeptData?.average_total_score}/100 • Avg Day Factor ${activeDeptData?.average_day_factor}`}
                      </CardDescription>
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    onClick={() => handleBulkApproveDepartment(selectedDeptKey)}
                    disabled={bulkApprovingDept || (selectedDeptKey !== 'all' && activeDeptData?.pending_count === 0)}
                    className="h-8 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-xs"
                    data-testid="approve-dept-btn"
                  >
                    <CheckCheck className={`h-3.5 w-3.5 mr-1.5 ${bulkApprovingDept ? 'animate-spin' : ''}`} />
                    {bulkApprovingDept
                      ? 'Approving...'
                      : selectedDeptKey === 'all'
                      ? '✓ Approve All 9 Departments'
                      : `✓ Approve Entire ${activeDeptData?.department_name}`}
                  </Button>
                </div>
              </div>
            </CardHeader>

            {/* Filter Toolbar: Designation, Search, Status */}
            <div className="p-3 bg-slate-50/70 border-b border-slate-100 flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                {/* Search */}
                <input
                  type="text"
                  placeholder="Search employee or ID..."
                  value={searchRosterTerm}
                  onChange={e => setSearchRosterTerm(e.target.value)}
                  className="h-8 px-2.5 text-xs border border-slate-300 rounded-lg w-44 bg-white focus:outline-none focus:ring-1 focus:ring-emerald-500"
                />

                {/* Designation / Grade Filter */}
                <div className="flex items-center gap-1.5">
                  <span className="text-slate-500 font-semibold">Designation:</span>
                  <select
                    value={selectedDesignation}
                    onChange={e => setSelectedDesignation(e.target.value)}
                    className="h-8 px-2 text-xs border border-slate-300 rounded-lg bg-white font-medium text-slate-800"
                  >
                    <option value="all">All Designations ({availableDesignations.length})</option>
                    {availableDesignations.map(des => (
                      <option key={des} value={des}>{des}</option>
                    ))}
                  </select>
                </div>

                {/* Status Filter */}
                <div className="flex items-center gap-1.5">
                  <span className="text-slate-500 font-semibold">Status:</span>
                  <select
                    value={approvalStatusFilter}
                    onChange={e => setApprovalStatusFilter(e.target.value)}
                    className="h-8 px-2 text-xs border border-slate-300 rounded-lg bg-white font-medium text-slate-800"
                  >
                    <option value="all">All Status</option>
                    <option value="pending">Pending Only</option>
                    <option value="approved">Approved Only</option>
                  </select>
                </div>
              </div>

              <div className="text-[11px] text-slate-500 font-mono">
                Showing <strong>{filteredRosterEmployees.length}</strong> employees
              </div>
            </div>

            {/* Roster Table */}
            <CardContent className="p-0 overflow-x-auto">
              <table className="w-full text-xs text-left border-collapse">
                <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 text-[11px] uppercase tracking-wider">
                  <tr>
                    <th className="p-3 w-8">
                      <input
                        type="checkbox"
                        checked={filteredRosterEmployees.length > 0 && selectedEmpIds.length === filteredRosterEmployees.length}
                        onChange={(e) => {
                          if (e.target.checked) setSelectedEmpIds(filteredRosterEmployees.map(x => x.user_id));
                          else setSelectedEmpIds([]);
                        }}
                        className="rounded border-slate-300"
                      />
                    </th>
                    <th className="p-3">Employee & ID</th>
                    <th className="p-3">Department & Designation</th>
                    <th className="p-3 text-center">Grade</th>
                    <th className="p-3 text-center">Role KPIs (50 Pts)</th>
                    <th className="p-3 text-center">Common KPIs (50 Pts)</th>
                    <th className="p-3 text-center">Total Score (/100)</th>
                    <th className="p-3 text-center">Multiplier</th>
                    <th className="p-3 text-center">Day Factor</th>
                    <th className="p-3 text-center">Approval Status</th>
                    <th className="p-3 text-center">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rosterLoading ? (
                    <tr>
                      <td colSpan={11} className="p-12 text-center text-slate-400">
                        <RefreshCw className="h-6 w-6 animate-spin mx-auto mb-2 text-emerald-600" />
                        Evaluating department scorecards...
                      </td>
                    </tr>
                  ) : filteredRosterEmployees.length === 0 ? (
                    <tr>
                      <td colSpan={11} className="p-12 text-center text-slate-400">
                        No employees match the selected department, designation, or filter.
                      </td>
                    </tr>
                  ) : (
                    filteredRosterEmployees.map(emp => {
                      const isChecked = selectedEmpIds.includes(emp.user_id);
                      return (
                        <tr
                          key={emp.user_id}
                          className={`hover:bg-slate-50/70 transition-colors ${isChecked ? 'bg-emerald-50/30' : ''}`}
                        >
                          <td className="p-3">
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={() => handleToggleSelectEmp(emp.user_id)}
                              className="rounded border-slate-300"
                            />
                          </td>
                          <td className="p-3">
                            <div className="font-bold text-slate-900 flex items-center gap-1.5">
                              {emp.name}
                            </div>
                            <div className="text-[10px] text-slate-400 font-mono">{emp.employee_id}</div>
                          </td>
                          <td className="p-3">
                            <div className="font-semibold text-slate-700 flex items-center gap-1">
                              {renderDeptIcon(emp.department_key, "h-3.5 w-3.5")}
                              {emp.department}
                            </div>
                            <div className="text-[11px] text-slate-500 font-medium">{emp.designation}</div>
                          </td>
                          <td className="p-3 text-center">
                            <Badge
                              variant="outline"
                              className={`text-[10px] font-mono ${
                                emp.level_code === 'Not Eligible'
                                  ? 'bg-rose-50 text-rose-700 border-rose-200'
                                  : 'bg-white'
                              }`}
                            >
                              {emp.level_code}
                            </Badge>
                          </td>
                          <td className="p-3 text-center">
                            <span className="font-bold font-mono text-slate-800">{emp.role_kpis_score}</span>
                            <span className="text-[10px] text-slate-400 font-mono"> / 50</span>
                          </td>
                          <td className="p-3 text-center">
                            <span className="font-bold font-mono text-slate-800">{emp.common_kpis_score}</span>
                            <span className="text-[10px] text-slate-400 font-mono"> / 50</span>
                          </td>
                          <td className="p-3 text-center">
                            <div className="font-black font-mono text-emerald-800 text-sm">{emp.total_score}</div>
                            <Badge className="bg-emerald-100 text-emerald-800 border-none text-[9px] font-bold">
                              Grade {emp.performance_grade}
                            </Badge>
                          </td>
                          <td className="p-3 text-center font-mono font-semibold text-teal-800">
                            {emp.pool_multiplier}x
                          </td>
                          <td className="p-3 text-center font-mono text-slate-700">
                            {emp.eligible_day_factor}
                          </td>
                          <td className="p-3 text-center">
                            {emp.is_approved ? (
                              <div className="space-y-0.5">
                                <Badge className="bg-emerald-100 text-emerald-900 border-emerald-300 text-[10px] font-bold">
                                  ✓ Approved
                                </Badge>
                                {emp.approved_by && (
                                  <div className="text-[9px] text-slate-400 truncate max-w-[100px] mx-auto">
                                    by {emp.approved_by}
                                  </div>
                                )}
                              </div>
                            ) : (
                              <Badge className="bg-amber-100 text-amber-900 border-amber-300 text-[10px] font-bold">
                                ⏳ Pending Review
                              </Badge>
                            )}
                          </td>
                          <td className="p-3 text-center">
                            <div className="flex items-center justify-center gap-1.5">
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => handleInspectEmployee(emp.user_id)}
                                className="h-7 px-2 text-[11px] text-emerald-800 border-emerald-300 hover:bg-emerald-50 font-semibold"
                                title="Inspect detailed scorecard"
                              >
                                Inspect
                              </Button>

                              {!emp.is_approved ? (
                                <Button
                                  size="sm"
                                  onClick={(e) => handleApproveEmployee(emp.user_id, e)}
                                  disabled={approvingUserId === emp.user_id}
                                  className="h-7 px-2 text-[11px] bg-emerald-600 hover:bg-emerald-700 text-white font-semibold shadow-2xs"
                                  title="Approve employee scorecard"
                                >
                                  {approvingUserId === emp.user_id ? '...' : 'Approve'}
                                </Button>
                              ) : (
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={(e) => handleApproveEmployee(emp.user_id, e)}
                                  className="h-7 px-2 text-[10px] text-slate-500 hover:text-slate-800"
                                  title="Re-approve / update notes"
                                >
                                  Re-stamp
                                </Button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </CardContent>
          </Card>
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════
          MODE 2: INDIVIDUAL SCORECARD DRILL-DOWN (OR REGULAR EMPLOYEE VIEW)
         ══════════════════════════════════════════════════════════════ */}
      {(adminMode === 'drilldown' || !isAdminOrHr) && (
        <div className="space-y-6">
          {/* Admin Back Bar */}
          {isAdminOrHr && (
            <div className="flex items-center justify-between p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-xs">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setAdminMode('approval_hub')}
                className="h-7 text-xs text-emerald-900 hover:bg-emerald-100 font-bold"
              >
                ← Back to Department & Designation Approval Hub
              </Button>

              <div className="flex items-center gap-2">
                <span className="text-slate-600 font-medium">Viewing details for:</span>
                <select
                  value={selectedUserId || currentUser.id || ''}
                  onChange={e => {
                    setSelectedUserId(e.target.value);
                    setSelectedDeptOverride('');
                  }}
                  className="h-7 px-2 text-xs font-bold border border-emerald-300 rounded-md bg-white text-emerald-950"
                >
                  {availableEmployees.map(emp => (
                    <option key={emp.id} value={emp.id}>
                      {emp.name} ({emp.employee_id || 'EMP'} — {emp.department})
                    </option>
                  ))}
                </select>

                <Button
                  size="sm"
                  onClick={(e) => handleApproveEmployee(selectedUserId || currentUser.id, e)}
                  disabled={approvingUserId === (selectedUserId || currentUser.id)}
                  className="h-7 text-xs bg-emerald-700 hover:bg-emerald-800 text-white font-bold"
                >
                  ✓ Approve Scorecard
                </Button>
              </div>
            </div>
          )}

          {/* ── PERIOD BANNER & EMPLOYEE SUMMARY ── */}
          {employee && (
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between px-1 py-1 gap-2">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-full bg-emerald-100 text-emerald-800 font-bold flex items-center justify-center text-sm shadow-xs border border-emerald-200">
                  {employee.name ? employee.name.charAt(0).toUpperCase() : 'U'}
                </div>
                <div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <h2 className="text-base font-bold text-slate-900">{employee.name}</h2>
                    <Badge variant="outline" className="text-[11px] font-mono bg-slate-50 text-slate-600 border-slate-200">
                      {employee.employee_id}
                    </Badge>
                    <Badge className="text-[11px] bg-emerald-50 text-emerald-700 border border-emerald-200 hover:bg-emerald-50 flex items-center gap-1">
                      {renderDeptIcon(employee.department_key || 'sales', 'h-3 w-3')}
                      {employee.department}
                    </Badge>
                    <Badge className="text-[11px] bg-slate-100 text-slate-700 border border-slate-200 hover:bg-slate-100">
                      📅 {employee?.saturday_policy_label || dayFactorCard?.components?.saturday_policy_label || 'Alternate Saturdays Off'}
                    </Badge>
                  </div>
                  <p className="text-xs text-slate-500">
                    {employee.designation} • Days on Rolls: <span className="font-semibold text-slate-700">{employee.days_on_rolls} days</span>
                    {employee.date_of_joining && ` (Joined: ${employee.date_of_joining})`}
                  </p>
                </div>
              </div>

              <div className="text-left sm:text-right bg-slate-100 sm:bg-transparent p-2 sm:p-0 rounded-lg">
                <div className="text-xs font-semibold text-slate-800">{periodMeta?.label}</div>
                <div className="text-[11px] text-slate-500 font-mono">{periodMeta?.sub_label} • {periodMeta?.total_calendar_days} Total Days</div>
              </div>
            </div>
          )}

          {loading ? (
            <div className="py-20 text-center text-slate-400 flex flex-col items-center justify-center gap-3">
              <RefreshCw className="h-6 w-6 animate-spin text-emerald-600" />
              <p className="text-sm">Calculating Score Card and Day Factor across period...</p>
            </div>
          ) : !data ? (
            <div className="py-12 text-center text-slate-500 bg-white rounded-xl border border-slate-200 p-8">
              <AlertCircle className="h-8 w-8 text-amber-500 mx-auto mb-2" />
              <p className="font-medium">No performance record found for this period.</p>
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
              {/* ══════════════════════════════════════════════════════════════
                  CARD 1: PERFORMANCE SCORE CARD (ANNEXURE 2: 50 ROLE + 50 COMMON = 100 PTS)
                 ══════════════════════════════════════════════════════════════ */}
              <Card className="border-slate-200 shadow-sm hover:shadow-md transition-shadow bg-white overflow-hidden" data-testid="score-card">
                <div className="h-2 bg-gradient-to-r from-emerald-500 via-teal-500 to-blue-600" />
                <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/60">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <div className="p-2 rounded-lg bg-emerald-100 text-emerald-800">
                          {renderDeptIcon(scoreCard?.department_key, "h-5 w-5")}
                        </div>
                        <div>
                          <div className="flex items-center gap-2">
                            <CardTitle className="text-lg font-bold text-slate-900">Performance Score Card</CardTitle>
                            <Badge variant="outline" className="text-[10px] uppercase font-bold tracking-wider bg-white text-emerald-700 border-emerald-300">
                              Annexure 2
                            </Badge>
                          </div>
                          <CardDescription className="text-xs text-slate-500">
                            {scoreCard?.department_name} Department Scorecard (100 Points Total)
                          </CardDescription>
                        </div>
                      </div>
                    </div>

                    {/* Overall Score Badge */}
                    <div className="flex sm:flex-col items-center sm:items-end justify-between gap-1">
                      <div className="inline-flex items-baseline gap-1 bg-emerald-50 border border-emerald-300 px-3 py-1.5 rounded-xl shadow-xs">
                        <span className="text-2xl font-black text-emerald-700 tracking-tight font-mono">
                          {scoreCard?.overall_score}
                        </span>
                        <span className="text-xs font-semibold text-emerald-600 font-mono">/ 100</span>
                      </div>
                      <div className="flex items-center gap-1.5 mt-0.5">
                        <Badge className="text-[10px] font-bold bg-emerald-600 text-white hover:bg-emerald-600 shadow-xs">
                          Grade {scoreCard?.grade}: {scoreCard?.grade_label}
                        </Badge>
                        <Badge className="text-[10px] font-mono bg-teal-50 text-teal-800 border border-teal-300">
                          {scoreCard?.pool_multiplier ? `${scoreCard.pool_multiplier * 100}% Pool Multiplier` : '100% Multiplier'}
                        </Badge>
                      </div>
                    </div>
                  </div>

                  {/* Department Template (Switcher for Admin/HR only; locked badge for employees) */}
                  <div className="pt-2 mt-2 border-t border-slate-200/60 flex items-center justify-between text-xs">
                    <div className="flex items-center gap-2">
                      <Layers className="h-3.5 w-3.5 text-slate-400" />
                      <span className="text-slate-500 font-medium">Department Role Template:</span>
                      {isAdminOrHr ? (
                        <select
                          value={selectedDeptOverride || scoreCard?.department_key || 'sales'}
                          onChange={e => setSelectedDeptOverride(e.target.value)}
                          className="h-7 text-xs font-semibold border border-slate-200 rounded bg-white text-slate-800 px-2"
                        >
                          <option value="sales">Sales (20-10-10-10)</option>
                          <option value="case_management">Case Management (15-15-10-10)</option>
                          <option value="operations">Operations (15-15-10-10)</option>
                          <option value="marketing">Marketing (15-15-10-10)</option>
                          <option value="it">IT (15-15-10-10)</option>
                          <option value="accounts">Accounts (15-15-10-10)</option>
                          <option value="hr">HR (15-15-10-10)</option>
                          <option value="trainers">Trainers (20-10-10-10)</option>
                          <option value="front_office">Front Office (20-10-10-10)</option>
                        </select>
                      ) : (
                        <Badge variant="outline" className="h-6 text-xs font-semibold bg-slate-50 text-slate-800 border-slate-200">
                          {scoreCard?.department_name || scoreCard?.department || 'Assigned Role'}
                        </Badge>
                      )}
                    </div>

                    <div className="text-[11px] text-slate-500 font-mono">
                      Role: <strong className="text-emerald-700">{scoreCard?.role_kpis_score}/50</strong> + Common: <strong className="text-blue-700">{scoreCard?.common_kpis_score}/50</strong>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="p-4 sm:p-5 space-y-5">
                  {/* SECTION 1: ROLE KPIS (50 POINTS) */}
                  <div className="space-y-3">
                    <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                      <div className="flex items-center gap-2">
                        <Target className="h-4 w-4 text-emerald-600" />
                        <div>
                          <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                            ROLE KPIS – {scoreCard?.department_name?.toUpperCase()}
                          </h4>
                          <p className="text-[11px] text-slate-500">
                            Department activities & production deliverables
                          </p>
                        </div>
                      </div>

                      <div className="flex items-center gap-2">
                        {isAdminOrHr && (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={handleOpenEditKpis}
                            className="h-7 text-xs font-medium text-emerald-800 border-emerald-300 hover:bg-emerald-50 px-2"
                            title="Edit actual achievements and targets"
                          >
                            ✏️ Test / Edit KPI Actuals
                          </Button>
                        )}
                        <Badge variant="outline" className="font-mono text-xs font-bold bg-slate-900 text-white border-slate-900">
                          Subtotal: {scoreCard?.role_kpis_score} / 50.0 Pts
                        </Badge>
                      </div>
                    </div>

                    {/* Role KPI Metric Cards */}
                    <div className="grid grid-cols-1 gap-2.5">
                      {(scoreCard?.role_kpis || []).map(kpi => (
                        <div
                          key={kpi.key}
                          className="p-3 rounded-xl border border-slate-100 bg-slate-50/70 hover:bg-slate-50 transition-colors space-y-1.5"
                        >
                          <div className="flex items-center justify-between text-xs">
                            <span className="font-bold text-slate-800 flex items-center gap-1.5">
                              {kpi.label}
                              <Badge variant="outline" className="text-[10px] font-mono text-slate-500 bg-white">
                                Max {kpi.max_points} pts
                              </Badge>
                              <Badge className={`text-[9px] uppercase font-mono border-none ${kpi.type === 'higher' ? 'bg-emerald-100 text-emerald-800' : 'bg-blue-100 text-blue-800'}`}>
                                {kpi.type === 'higher' ? 'Higher is Better' : 'Lower is Better'}
                              </Badge>
                            </span>
                            <div className="text-right">
                              <span className="font-bold text-slate-900 font-mono text-sm">
                                {kpi.points_awarded} / {kpi.max_points} pts
                              </span>
                              <div className="text-[10px] text-slate-500 font-mono">
                                ({kpi.achievement_pct}% achieved)
                              </div>
                            </div>
                          </div>

                          <p className="text-[11px] text-slate-500 leading-snug">
                            {kpi.description}
                          </p>

                          <Progress value={Math.min(100, kpi.achievement_pct)} className="h-1.5 bg-slate-200" />

                          <div className="flex items-center justify-between text-[11px] text-slate-500 font-mono pt-0.5">
                            <span>Actual: <strong className="text-slate-800">{kpi.actual} {kpi.unit}</strong></span>
                            <span>Target: <strong className="text-slate-800">{kpi.target} {kpi.unit}</strong></span>
                          </div>

                          {kpi.activity_source && (
                            <div className="text-[10px] text-emerald-700/90 font-medium flex items-center gap-1">
                              <Sparkles className="h-2.5 w-2.5" /> Source: {kpi.activity_source}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* SECTION 2: COMMON KPIS (50 POINTS ACROSS EVERY DEPARTMENT) */}
                  <div className="space-y-3 pt-3 border-t border-slate-200">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <Scale className="h-4 w-4 text-blue-600" />
                        <div>
                          <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                            COMMON KPIS – ALL DEPARTMENTS
                          </h4>
                          <p className="text-[11px] text-slate-500">
                            Quality & Compliance (20) • One-LEAMSS Teamwork (15) • Discipline & Learning (15)
                          </p>
                        </div>
                      </div>

                      <Badge variant="outline" className="font-mono text-xs font-bold bg-blue-50 text-blue-800 border-blue-300">
                        Subtotal: {scoreCard?.common_kpis_score} / 50.0 Pts
                      </Badge>
                    </div>

                    {/* Common KPI Blocks */}
                    <div className="space-y-2.5">
                      {(scoreCard?.common_kpis || []).map(block => (
                        <div
                          key={block.block_id}
                          className="p-3 rounded-xl border border-blue-100 bg-blue-50/30 space-y-2"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-bold text-xs text-blue-950 flex items-center gap-1.5">
                              {block.block_id === 'quality_and_compliance' && <ShieldCheck className="h-3.5 w-3.5 text-blue-600" />}
                              {block.block_id === 'one_leamss_teamwork' && <Users className="h-3.5 w-3.5 text-indigo-600" />}
                              {block.block_id === 'discipline_and_learning' && <Award className="h-3.5 w-3.5 text-teal-600" />}
                              {block.name}
                            </span>
                            <Badge className="bg-blue-600 text-white font-mono text-[10px]">
                              {block.points_awarded} / {block.max_points} Pts
                            </Badge>
                          </div>

                          <div className="space-y-1.5">
                            {(block.metrics || []).map(m => (
                              <div key={m.key} className="bg-white p-2.5 rounded-lg border border-slate-200 space-y-1">
                                <div className="flex items-center justify-between text-xs">
                                  <span className="font-medium text-slate-800">{m.label}</span>
                                  <span className="font-mono font-bold text-slate-900">
                                    {m.points_awarded} / {m.max_points} pts
                                  </span>
                                </div>
                                <p className="text-[11px] text-slate-500 leading-snug">{m.description}</p>
                                <Progress value={m.achievement_pct} className="h-1 bg-slate-100" />
                                <div className="flex items-center justify-between text-[10px] text-slate-400 font-mono">
                                  <span>Activity: {m.activity_source}</span>
                                  <span>{m.achievement_pct}% score</span>
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </CardContent>
              </Card>

              {/* ══════════════════════════════════════════════════════════════
                  CARD 2: ELIGIBLE DAY FACTOR CARD (ATTENDANCE & LEGAL LEAVE SAFE)
                 ══════════════════════════════════════════════════════════════ */}
              <Card className="border-slate-200 shadow-sm hover:shadow-md transition-shadow bg-white overflow-hidden" data-testid="day-factor-card">
                <div className={`h-2 bg-gradient-to-r ${dfTierMeta.gradient}`} />
                <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/60">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <div className="p-2 rounded-lg bg-emerald-100 text-emerald-800">
                          <Scale className="h-5 w-5" />
                        </div>
                        <div>
                          <CardTitle className="text-lg font-bold text-slate-900">Eligible Day Factor Card</CardTitle>
                          <CardDescription className="text-xs text-slate-500">
                            Attendance & legal rights pool share factor
                          </CardDescription>
                        </div>
                      </div>
                    </div>

                    {/* Day Factor Badge */}
                    <div className="flex sm:flex-col items-center sm:items-end justify-between gap-1">
                      <div className="inline-flex items-baseline gap-1 bg-emerald-50 border border-emerald-300 px-3 py-1.5 rounded-xl shadow-xs">
                        <span className="text-2xl font-black text-rose-700 tracking-tight font-mono">
                          {dayFactorCard?.day_factor}
                        </span>
                        <span className="text-xs font-semibold text-rose-600 font-mono">
                          ({((dayFactorCard?.day_factor || 0) * 100).toFixed(1)}%)
                        </span>
                      </div>
                      <Badge className={`text-[10px] font-bold ${dfTierMeta.badgeClass} shadow-xs`}>
                        Pro-Rated Pool Share: {((dayFactorCard?.day_factor || 0) * 100).toFixed(1)}%
                      </Badge>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="p-4 sm:p-5 space-y-5">
                  {/* Official Formula Box */}
                  <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-1 text-xs">
                    <div className="text-[11px] font-bold text-slate-700 flex items-center gap-1.5">
                      <Info className="h-3.5 w-3.5 text-blue-600" /> Official Day Factor Formula:
                    </div>
                    <p className="font-mono text-[11px] text-slate-800 bg-white p-2 rounded border border-slate-200">
                      Day Factor = (Days on Rolls - Unauthorized Absence - Suspension - 0.5×Half Days) ÷ Total Days in Period
                    </p>
                  </div>

                  {/* Legal Rights Protection Banner */}
                  <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl space-y-1 text-xs">
                    <div className="font-bold text-emerald-900 flex items-center gap-1.5">
                      <ShieldCheck className="h-4 w-4 text-emerald-600" /> Legal Rights Protection Policy
                    </div>
                    <p className="text-[11px] text-emerald-800 leading-relaxed">
                      Approved paid leaves, annual leaves, statutory holidays, maternity leaves, medical leave supported by certificate, and leaves for POSH / legal proceedings count as eligible days. Nobody loses pool share for using a legal right.
                    </p>
                  </div>

                  {/* Mid-Period Joining Pro-Rata Notice if applicable */}
                  {dayFactorCard?.components?.is_pro_rated_joining && (
                    <div className="p-3 bg-amber-50 border border-amber-200 rounded-xl space-y-1 text-xs text-amber-900">
                      <div className="font-bold flex items-center gap-1.5 text-amber-900">
                        <AlertTriangle className="h-4 w-4 text-amber-600" /> Mid-Period Joining Pro-Rata Notice
                      </div>
                      <p className="text-[11px] text-amber-800">
                        Employee joined on {employee.date_of_joining} ({dayFactorCard.components.days_on_rolls} days on rolls out of {dayFactorCard.components.total_days_in_period} calendar days in {periodMeta.label}). Tenure attendance reliability is {dayFactorCard.components.tenure_attendance_reliability_pct}%, while overall quarter pool share is pro-rated to {((dayFactorCard.day_factor || 0) * 100).toFixed(1)}%.
                      </p>
                      <div className="flex items-center gap-2 font-mono text-[11px] pt-1">
                        <span>Tenure Attendance: <strong>{dayFactorCard.components.tenure_attendance_reliability_pct}%</strong></span>
                        <span>•</span>
                        <span>Quarter Pool Share: <strong>{((dayFactorCard.day_factor || 0) * 100).toFixed(1)}%</strong></span>
                      </div>
                    </div>
                  )}

                  {/* Period Stats Grid */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center text-xs">
                    <div className="p-2.5 bg-slate-50 rounded-lg border border-slate-200">
                      <div className="text-[10px] text-slate-500 uppercase">Period Days</div>
                      <div className="text-base font-bold text-slate-900 font-mono">
                        {dayFactorCard?.components?.total_days_in_period}
                      </div>
                      <div className="text-[9px] text-slate-400">Total in quarter</div>
                    </div>
                    <div className="p-2.5 bg-slate-50 rounded-lg border border-slate-200">
                      <div className="text-[10px] text-slate-500 uppercase">On Rolls</div>
                      <div className="text-base font-bold text-slate-900 font-mono">
                        {dayFactorCard?.components?.days_on_rolls}
                      </div>
                      <div className="text-[9px] text-slate-400">Tenure days</div>
                    </div>
                    <div className="p-2.5 bg-emerald-50 rounded-lg border border-emerald-200">
                      <div className="text-[10px] text-emerald-700 uppercase font-bold">Eligible (To Date)</div>
                      <div className="text-base font-bold text-emerald-800 font-mono">
                        {dayFactorCard?.components?.effective_eligible_days_to_date}
                      </div>
                      <div className="text-[9px] text-emerald-600">Full & legal days</div>
                    </div>
                    <div className="p-2.5 bg-teal-50 rounded-lg border border-teal-200">
                      <div className="text-[10px] text-teal-700 uppercase font-bold">Projected Total</div>
                      <div className="text-base font-bold text-teal-800 font-mono">
                        {dayFactorCard?.components?.projected_eligible_days_full_period}
                      </div>
                      <div className="text-[9px] text-teal-600">Full period target</div>
                    </div>
                  </div>

                  {/* Legal Leave Credits (Zero Pool Penalty) */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
                      <span className="flex items-center gap-1">
                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                        Eligible Day Credits (No Pool Loss):
                      </span>
                      <span className="font-mono text-emerald-700">
                        {dayFactorCard?.components?.legal_leave_credit_days || 0} credit days
                      </span>
                    </div>

                    <div className="grid grid-cols-2 gap-2 text-[11px]">
                      <div className="p-2 rounded bg-slate-50 border border-slate-200 flex items-center justify-between">
                        <span className="flex items-center gap-1 text-slate-700">
                          <Baby className="h-3 w-3 text-pink-600" /> Maternity Leave
                        </span>
                        <span className="font-mono font-bold">{dayFactorCard?.components?.maternity_leave_days || 0}</span>
                      </div>
                      <div className="p-2 rounded bg-slate-50 border border-slate-200 flex items-center justify-between">
                        <span className="flex items-center gap-1 text-slate-700">
                          <ShieldCheck className="h-3 w-3 text-purple-600" /> POSH & Legal
                        </span>
                        <span className="font-mono font-bold">{dayFactorCard?.components?.posh_legal_leave_days || 0}</span>
                      </div>
                      <div className="p-2 rounded bg-slate-50 border border-slate-200 flex items-center justify-between">
                        <span className="flex items-center gap-1 text-slate-700">
                          <HeartPulse className="h-3 w-3 text-red-600" /> Certified Medical
                        </span>
                        <span className="font-mono font-bold">{dayFactorCard?.components?.medical_certified_leave_days || 0}</span>
                      </div>
                      <div className="p-2 rounded bg-slate-50 border border-slate-200 flex items-center justify-between">
                        <span className="flex items-center gap-1 text-slate-700">
                          <Calendar className="h-3 w-3 text-emerald-600" /> Annual & Paid Leave
                        </span>
                        <span className="font-mono font-bold">{dayFactorCard?.components?.annual_and_paid_leave_days || 0}</span>
                      </div>
                    </div>
                  </div>

                  {/* Authorized Deductions (Unexcused Absence) */}
                  <div className="space-y-2 pt-2 border-t border-slate-100">
                    <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
                      <span className="flex items-center gap-1 text-rose-700">
                        <XCircle className="h-3.5 w-3.5 text-rose-600" />
                        Pool Factor Reductions (Unexcused Absences):
                      </span>
                      <span className="font-mono text-rose-700 font-bold">
                        -{dayFactorCard?.components?.unauthorized_absence_days || 0} days
                      </span>
                    </div>

                    <div className="grid grid-cols-3 gap-2 text-center text-xs">
                      <div className="p-2 bg-rose-50/60 rounded border border-rose-200">
                        <div className="text-[10px] text-rose-700">Unexcused Absence</div>
                        <div className="text-sm font-bold font-mono text-rose-900">
                          {dayFactorCard?.components?.unauthorized_absence_days || 0}
                        </div>
                      </div>
                      <div className="p-2 bg-amber-50/60 rounded border border-amber-200">
                        <div className="text-[10px] text-amber-700">Half-Day Factor</div>
                        <div className="text-sm font-bold font-mono text-amber-900">
                          {dayFactorCard?.components?.half_day_deduction || 0}
                        </div>
                      </div>
                      <div className="p-2 bg-slate-50 rounded border border-slate-200">
                        <div className="text-[10px] text-slate-600">Disciplinary Susp.</div>
                        <div className="text-sm font-bold font-mono text-slate-800">
                          {dayFactorCard?.components?.suspension_days || 0}
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* View Detailed Attendance Log Button */}
                  <div className="pt-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setShowAuditModal(true)}
                      className="w-full text-xs font-semibold text-slate-700 border-slate-300 hover:bg-slate-50 h-8"
                    >
                      <Clock className="h-3.5 w-3.5 mr-1.5 text-emerald-600" />
                      View Day-By-Day Attendance & Leave Proof Audits ({data?.audits?.length || 0} Days)
                    </Button>
                  </div>
                </CardContent>
              </Card>
            </div>
          )}

          {/* Auto-Calculated Role Incentive Card (Zero Manual Entry, Separate from Salary & Growth Pool) */}
          {roleIncentive && (
            <Card className="border-emerald-200 bg-gradient-to-r from-emerald-50/60 via-white to-teal-50/40 shadow-sm mt-4">
              <CardHeader className="pb-2">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                  <div>
                    <CardTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
                      <span>Auto-Calculated Role Incentive (₹)</span>
                      <Badge
                        variant="outline"
                        className={
                          roleIncentive.e1_eligibility?.eligible
                            ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                            : 'bg-amber-50 text-amber-700 border-amber-200'
                        }
                      >
                        {roleIncentive.e1_eligibility?.eligible
                          ? 'E1 Gate Met'
                          : `Needs >= 60.0 pts (Current: ${roleIncentive.scorecard_points})`}
                      </Badge>
                    </CardTitle>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {roleIncentive.release_channel}
                    </p>
                  </div>
                  <div className="text-right">
                    <div className="text-2xl font-extrabold text-emerald-700 font-mono">
                      ₹{Number(roleIncentive.total_role_incentive_inr || 0).toLocaleString()}
                    </div>
                    <div className="text-[11px] text-slate-500">System-calculated from CRM</div>
                  </div>
                </div>
              </CardHeader>
              {roleIncentive.department === 'marketing' && roleIncentive.calculation && (
                <CardContent className="pt-2">
                  <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs">
                    {[
                      { label: 'Qualified Leads (SQL)', val: roleIncentive.calculation.qualified_lead_incentive },
                      { label: '2% NRR Attribution', val: roleIncentive.calculation.revenue_attribution_share },
                      { label: 'CAC Gainshare (10%)', val: roleIncentive.calculation.cost_efficiency_gainshare },
                      { label: 'Organic Growth Bonus', val: roleIncentive.calculation.organic_growth_bonus },
                      { label: 'Event / Webinar', val: roleIncentive.calculation.event_webinar_bonus },
                    ].map((row) => (
                      <div key={row.label} className="p-2.5 rounded-lg bg-white border border-slate-200">
                        <div className="text-[10px] text-slate-500 font-medium">{row.label}</div>
                        <div className="text-sm font-bold text-slate-900 font-mono mt-0.5">
                          ₹{Number(row.val || 0).toLocaleString()}
                        </div>
                      </div>
                    ))}
                  </div>
                </CardContent>
              )}
            </Card>
          )}
        </div>
      )}

      {/* ── MODAL: DAY-BY-DAY ATTENDANCE & LEAVE AUDIT TRAIL ── */}
      {showAuditModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[85vh] flex flex-col shadow-2xl border border-slate-200 animate-in fade-in zoom-in-95">
            <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h3 className="font-bold text-slate-900 text-base flex items-center gap-2">
                  <ShieldCheck className="h-5 w-5 text-emerald-600" />
                  Day-By-Day Eligible Day Factor Audit Trail
                </h3>
                <p className="text-xs text-slate-500">
                  {employee?.name} ({employee?.employee_id}) • {periodMeta?.label}
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setShowAuditModal(false)}
                className="h-8 w-8 p-0 rounded-full"
              >
                ✕
              </Button>
            </div>

            {/* Filter Chips */}
            <div className="px-6 py-2.5 bg-slate-50 border-b border-slate-100 flex items-center gap-2 overflow-x-auto text-xs">
              <span className="text-slate-500 font-semibold">Filter:</span>
              {[
                { id: 'all', label: `All Days (${data?.audits?.length || 0})` },
                { id: 'legal', label: 'Legal Rights Protection' },
                { id: 'half_day', label: 'Half Days (0.5)' },
                { id: 'deductions', label: 'Pool Reductions' },
              ].map(f => (
                <button
                  key={f.id}
                  onClick={() => setAuditFilter(f.id)}
                  className={`px-2.5 py-1 rounded-md text-xs font-medium transition-all ${
                    auditFilter === f.id
                      ? 'bg-emerald-600 text-white font-semibold shadow-xs'
                      : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-100'
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>

            {/* Audit Rows */}
            <div className="p-6 overflow-y-auto space-y-2 text-xs divide-y divide-slate-100">
              {filteredAudits.length === 0 ? (
                <div className="py-12 text-center text-slate-400">
                  No audit entries found matching this filter.
                </div>
              ) : (
                filteredAudits.map(item => (
                  <div key={item.date} className="pt-2 flex items-center justify-between gap-3">
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-bold text-slate-900">{item.date}</span>
                        <span className="text-slate-400 font-mono text-[11px]">{item.day_name}</span>
                        {item.legal_right && (
                          <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 text-[10px] font-semibold">
                            🛡️ Legal Right Protected
                          </Badge>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-600">{item.description}</p>
                    </div>

                    <div className="text-right shrink-0">
                      <span className={`font-mono font-bold text-xs ${item.eligible_credit === 1.0 ? 'text-emerald-700' : item.eligible_credit === 0.5 ? 'text-amber-700' : 'text-rose-700'}`}>
                        +{item.eligible_credit} Credit
                      </span>
                    </div>
                  </div>
                ))
              )}
            </div>

            <div className="px-6 py-3 border-t border-slate-100 bg-slate-50 flex items-center justify-between text-xs text-slate-500">
              <span>Verified against Biometric logs, approved leaves, and company holidays.</span>
              <Button size="sm" onClick={() => setShowAuditModal(false)}>
                Close
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL: SUPERVISOR KPI ACTUALS OVERRIDE ── */}
      {showEditKpiModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-xl w-full max-h-[85vh] flex flex-col shadow-2xl border border-slate-200 animate-in fade-in zoom-in-95">
            <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h3 className="font-bold text-slate-900 text-base flex items-center gap-2">
                  ✏️ Supervisor KPI Actuals Calibration
                </h3>
                <p className="text-xs text-slate-500">
                  {employee?.name} ({scoreCard?.department_name} • {periodMeta?.label})
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setShowEditKpiModal(false)}
                className="h-8 w-8 p-0 rounded-full"
              >
                ✕
              </Button>
            </div>

            <div className="p-6 overflow-y-auto space-y-4 text-xs">
              <div className="p-3 bg-amber-50 border border-amber-200 rounded-xl text-amber-900 text-[11px] leading-relaxed">
                <strong>Quarterly Calibration:</strong> Enter official evaluated deliverables and metrics for this employee. Score will instantly recalculate and sync with the Growth Pool Contribution formula.
              </div>

              {Object.entries(editKpiForm).map(([kKey, kData]) => (
                <div key={kKey} className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-2">
                  <div className="flex items-center justify-between font-bold text-slate-800 text-xs">
                    <span>{kData.label}</span>
                    <Badge variant="outline" className="font-mono text-[10px] bg-white">
                      Max {kData.max_points} pts
                    </Badge>
                  </div>
                  <p className="text-[11px] text-slate-500">{kData.description}</p>

                  <div className="grid grid-cols-2 gap-3 pt-1">
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                        Target ({kData.unit})
                      </label>
                      <input
                        type="number"
                        step="any"
                        value={kData.target}
                        onChange={e => setEditKpiForm({
                          ...editKpiForm,
                          [kKey]: { ...kData, target: e.target.value }
                        })}
                        className="w-full h-8 px-2.5 text-xs font-mono font-semibold border border-slate-300 rounded-lg bg-white text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500"
                      />
                    </div>

                    <div>
                      <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                        Actual Achieved ({kData.unit})
                      </label>
                      <input
                        type="number"
                        step="any"
                        value={kData.actual}
                        onChange={e => setEditKpiForm({
                          ...editKpiForm,
                          [kKey]: { ...kData, actual: e.target.value }
                        })}
                        className="w-full h-8 px-2.5 text-xs font-mono font-semibold border border-slate-300 rounded-lg bg-white text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500"
                      />
                    </div>
                  </div>
                </div>
              ))}
            </div>

            <div className="px-6 py-3 border-t border-slate-100 bg-slate-50 flex items-center justify-between gap-3 text-xs">
              <Button
                variant="outline"
                size="sm"
                onClick={handleResetKpiOverrides}
                disabled={savingKpis}
                className="text-slate-600 hover:text-slate-900 border-slate-300"
              >
                Reset to Template Defaults
              </Button>

              <div className="flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setShowEditKpiModal(false)}
                  disabled={savingKpis}
                >
                  Cancel
                </Button>
                <Button
                  size="sm"
                  onClick={handleSaveKpiOverrides}
                  disabled={savingKpis}
                  className="bg-emerald-600 text-white hover:bg-emerald-700 font-semibold shadow-xs"
                >
                  {savingKpis ? 'Recalculating...' : 'Save & Recalculate Score'}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
