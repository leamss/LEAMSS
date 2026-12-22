import React, { useEffect, useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter,
} from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  Wallet, Receipt, CheckCircle2, Download, FileText, Users, Sliders, Eye, RefreshCw, Plus, Trash2,
  Home, Award, Scale, Target, BarChart3, CheckSquare, Clock, ShieldCheck, Settings as SettingsIcon,
  ArrowLeft, Calendar, Lock, AlertTriangle, PlayCircle,
} from 'lucide-react';
import DashboardShell from '@/components/DashboardShell';
import SalarySlipModal, { downloadAuthenticatedPayslipPdf } from '@/components/payroll/SalarySlipModal';
import PayrollPeriodCalendar from '@/components/payroll/PayrollPeriodCalendar';
import { StatutoryComplianceTab, Policy8ManagementTab } from '@/components/payroll/PayrollSettingsAndPolicy';
import {
  PayrollWorkflowTab,
  SalaryRevisionsTab,
  SalaryAdvancesTab,
  BenefitsAndTaxTab,
  ReportsAndAuditTab,
} from '@/components/payroll/PayrollOperationsTabs';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const STATUS_BG = {
  draft: 'bg-slate-100 text-slate-700',
  generated: 'bg-amber-100 text-amber-800',
  approved: 'bg-sky-100 text-sky-700',
  paid: 'bg-emerald-100 text-emerald-700',
};

const ADMIN_TABS = [
  { id: 'overview', label: '1. Monthly Payroll' },
  { id: 'salaries', label: '2. Employee Salaries & Promotions' },
  { id: 'workflow', label: '3. Approval Pipeline' },
  { id: 'advances_benefits', label: '4. Advances & Benefits' },
  { id: 'statutory_policy', label: '5. Govt Rules & Policy 8' },
  { id: 'reports', label: '6. Reports & Audit' },
];

const fmtINR = (n) => Number(n || 0).toLocaleString('en-IN');
const fmtDept = (s) => (s ? String(s).replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase()) : 'Unassigned');

export default function PayrollAdminHub() {
  const navigate = useNavigate();
  const [me, setMe] = useState(null);
  const [activeSubTab, setActiveSubTab] = useState('overview');
  const [statutoryView, setStatutoryView] = useState('statutory'); // statutory | policy8
  const [dashboard, setDashboard] = useState(null);
  const [payslips, setPayslips] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [salaryStructures, setSalaryStructures] = useState([]);
  const [loading, setLoading] = useState(true);

  // Filters
  const [filterPeriod, setFilterPeriod] = useState('');
  const [filterYear, setFilterYear] = useState('all');
  const [filterDepartment, setFilterDepartment] = useState('all');
  const [filterDesignation, setFilterDesignation] = useState('all');
  const [filterEmployee, setFilterEmployee] = useState('all');
  const [filterStatus, setFilterStatus] = useState('all');
  const [breakdownMode, setBreakdownMode] = useState('both'); // both | dept | desig

  // Bulk Generate / View / Adjustment Modals
  const [genOpen, setGenOpen] = useState(false);
  const [genPeriod, setGenPeriod] = useState(new Date().toISOString().slice(0, 7));
  const [genSelectedIds, setGenSelectedIds] = useState(new Set());
  const [generating, setGenerating] = useState(false);
  const [viewSlipId, setViewSlipId] = useState(null);

  const [adjOpen, setAdjOpen] = useState(false);
  const [adjPayslip, setAdjPayslip] = useState(null);
  const [adjForm, setAdjForm] = useState({ adjustment_type: 'adjustment', direction: 'credit', component: 'Arrears / Correction', amount_inr: '0', reason: '' });

  // Salary Structure Viewer / Initial Setup Modal
  const [salDialogOpen, setSalDialogOpen] = useState(false);
  const [salEmp, setSalEmp] = useState(null);
  const [salLockedExisting, setSalLockedExisting] = useState(false);
  const [showCustomOverride, setShowCustomOverride] = useState(false);
  const [promoEmpId, setPromoEmpId] = useState(null);
  const [savingSal, setSavingSal] = useState(false);
  const [targetGrossInput, setTargetGrossInput] = useState('');
  const [serverPreview, setServerPreview] = useState(null);
  const [salForm, setSalForm] = useState({
    effective_from: new Date().toISOString().slice(0, 10),
    basic: '25000',
    da: '0',
    retaining_allowance: '0',
    hra: '10000',
    conveyance: '1600',
    medical_allowance: '1250',
    special_allowance: '5000',
    lta: '0',
    other_allowances: '0',
    overtime: '0',
    statutory_mode: 'govt_auto',
    pf_eligible: true,
    pf_employee_pct: '12',
    pf_employer_pct: '12',
    pf_wage_cap: true,
    esi_eligible: true,
    esi_employee_pct: '0.75',
    esi_employer_pct: '3.25',
    pt_mode: 'auto_slab',
    professional_tax_inr: '200',
    tds_mode: 'auto',
    tax_regime: 'new',
    tds_inr: '0',
    custom_deductions: [],
  });

  const token = localStorage.getItem('token');
  const auth = { headers: { Authorization: `Bearer ${token}` } };

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams();
      if (filterPeriod) qs.set('period', filterPeriod);
      else if (filterYear !== 'all') qs.set('year', filterYear);
      if (filterDepartment !== 'all') qs.set('department', filterDepartment);
      if (filterDesignation !== 'all') qs.set('designation', filterDesignation);
      if (filterEmployee !== 'all') qs.set('employee_id', filterEmployee);

      const [m, dash, e, st] = await Promise.all([
        axios.get(`${API}/auth/me`, auth),
        axios.get(`${API}/payroll/dashboard?${qs.toString()}`, auth),
        axios.get(`${API}/employees?limit=200`, auth),
        axios.get(`${API}/salary-structures`, auth).catch(() => ({ data: [] })),
      ]);
      setMe(m.data);
      setDashboard(dash.data);
      let items = dash.data?.payslip_rows_preview || [];
      if (filterStatus !== 'all') items = items.filter(x => x.status === filterStatus);
      setPayslips(items);
      setEmployees(Array.isArray(e.data) ? e.data : e.data?.items || []);
      setSalaryStructures(Array.isArray(st.data) ? st.data : []);
    } catch (err) {
      if (err?.response?.status === 401) navigate('/');
    } finally { setLoading(false); }
  }, [filterPeriod, filterYear, filterDepartment, filterDesignation, filterEmployee, filterStatus, navigate]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (!token) { navigate('/'); return; } loadAll(); }, [token, navigate, loadAll]);

  // Backend calculation preview inside Salary Structure dialog
  useEffect(() => {
    if (!salDialogOpen) return;
    const t = setTimeout(async () => {
      try {
        const { data } = await axios.post(`${API}/salary-structures/calculate-ctc`, {
          components: {
            basic: Number(salForm.basic) || 0,
            da: Number(salForm.da) || 0,
            retaining_allowance: Number(salForm.retaining_allowance) || 0,
            hra: Number(salForm.hra) || 0,
            conveyance: Number(salForm.conveyance) || 0,
            medical_allowance: Number(salForm.medical_allowance) || 0,
            special_allowance: Number(salForm.special_allowance) || 0,
            lta: Number(salForm.lta) || 0,
            other_allowances: Number(salForm.other_allowances) || 0,
            overtime: Number(salForm.overtime) || 0,
            custom: [],
          },
          deductions: {
            statutory_mode: salForm.statutory_mode || 'govt_auto',
            pf_eligible: Boolean(salForm.pf_eligible),
            pf_employee_pct: Number(salForm.pf_employee_pct) || 12,
            pf_employer_pct: Number(salForm.pf_employer_pct) || 12,
            pf_wage_cap: Boolean(salForm.pf_wage_cap),
            esi_eligible: Boolean(salForm.esi_eligible),
            esi_employee_pct: Number(salForm.esi_employee_pct) || 0.75,
            esi_employer_pct: Number(salForm.esi_employer_pct) || 3.25,
            pt_mode: salForm.pt_mode || 'auto_slab',
            professional_tax_inr: Number(salForm.professional_tax_inr) || 0,
            tds_mode: salForm.tds_mode || 'auto',
            tax_regime: salForm.tax_regime || 'new',
            tds_inr: Number(salForm.tds_inr) || 0,
            custom_deductions: (salForm.custom_deductions || [])
              .filter(c => (c.name || '').trim() && Number(c.amount) > 0)
              .map(c => ({ name: c.name.trim(), amount: Math.round(Number(c.amount)) })),
          },
          tax_regime: salForm.tax_regime || 'new',
        }, auth);
        setServerPreview(data);
      } catch (e) {}
    }, 180);
    return () => clearTimeout(t);
  }, [salDialogOpen, salForm]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggleEmpForGen = (id) => {
    const s = new Set(genSelectedIds);
    if (s.has(id)) s.delete(id);
    else s.add(id);
    setGenSelectedIds(s);
  };

  const handleBulkGenerate = async () => {
    if (!genPeriod || genSelectedIds.size === 0) {
      toast.error('Select a month and at least one employee');
      return;
    }
    setGenerating(true);
    try {
      const { data } = await axios.post(`${API}/payslips/generate`, {
        employee_ids: [...genSelectedIds],
        period: genPeriod,
      }, auth);
      toast.success(`Generated ${data?.count ?? data?.created?.length ?? 0} payslips for ${genPeriod}`);
      setGenOpen(false);
      setGenSelectedIds(new Set());
      await loadAll();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Generation failed');
    } finally { setGenerating(false); }
  };

  const openSalaryModal = (emp) => {
    const eid = emp.id || emp.user_id;
    const existing = salaryStructures.find(s => s.employee_id === eid);
    const comp = existing?.components || {};
    const ded = existing?.deductions || {};
    setSalEmp(emp);
    setSalLockedExisting(Boolean(existing));
    setShowCustomOverride(false);
    setTargetGrossInput('');
    setServerPreview(null);
    setSalForm({
      effective_from: existing?.effective_from || new Date().toISOString().slice(0, 10),
      basic: String(comp.basic ?? 25000),
      da: String(comp.da ?? 0),
      retaining_allowance: String(comp.retaining_allowance ?? 0),
      hra: String(comp.hra ?? 10000),
      conveyance: String(comp.conveyance ?? 1600),
      medical_allowance: String(comp.medical_allowance ?? 1250),
      special_allowance: String(comp.special_allowance ?? 5000),
      lta: String(comp.lta ?? 0),
      other_allowances: String(comp.other_allowances ?? 0),
      overtime: String(comp.overtime ?? 0),
      statutory_mode: ded.statutory_mode || 'govt_auto',
      pf_eligible: ded.pf_eligible !== false,
      pf_employee_pct: String(ded.pf_employee_pct ?? 12),
      pf_employer_pct: String(ded.pf_employer_pct ?? 12),
      pf_wage_cap: ded.pf_wage_cap !== false,
      esi_eligible: ded.esi_eligible !== false,
      esi_employee_pct: String(ded.esi_employee_pct ?? 0.75),
      esi_employer_pct: String(ded.esi_employer_pct ?? 3.25),
      pt_mode: ded.pt_mode || 'auto_slab',
      professional_tax_inr: String(ded.professional_tax_inr ?? 200),
      tds_mode: ded.tds_mode || 'auto',
      tax_regime: ded.tax_regime || 'new',
      tds_inr: String(ded.tds_inr ?? 0),
      custom_deductions: Array.isArray(ded.custom_deductions) ? ded.custom_deductions.map(c => ({ name: c.name || '', amount: String(c.amount ?? 0) })) : [],
    });
    setSalDialogOpen(true);
  };

  const openPromotionForEmp = (emp) => {
    const rawId = emp?.id || emp?.user_id;
    const matched = employees.find(e => (e.id || e.user_id) === rawId || e.employee_id === rawId);
    if (!matched) {
      toast.error('This payslip is for a removed/sample employee ID. Please pick an active employee in Employee Salaries & Promotions.');
      setActiveSubTab('salaries');
      return;
    }
    const eid = matched.id || matched.user_id;
    setSalDialogOpen(false);
    setPromoEmpId(eid);
    setActiveSubTab('salaries');
  };

  const applyTargetGrossSplit = () => {
    const total = Math.max(0, Math.round(Number(targetGrossInput) || 0));
    if (!total) { toast.error('Enter a monthly gross amount to split'); return; }
    const basic = Math.round(total * 0.50);
    const hra = Math.round(basic * 0.40);
    const conveyance = total >= 15000 ? 1600 : 0;
    const medical = total >= 15000 ? 1250 : 0;
    const special = Math.max(0, total - basic - hra - conveyance - medical);
    setSalForm(f => ({
      ...f,
      basic: String(basic), da: '0', retaining_allowance: '0',
      hra: String(hra), conveyance: String(conveyance), medical_allowance: String(medical),
      special_allowance: String(special), lta: '0', other_allowances: '0',
    }));
  };

  const handleSaveSalaryStructure = async () => {
    if (!salEmp) return;
    const eid = salEmp.id || salEmp.user_id;
    setSavingSal(true);
    try {
      await axios.post(`${API}/employees/${eid}/salary-structure`, {
        effective_from: salForm.effective_from || new Date().toISOString().slice(0, 10),
        components: {
          basic: Number(salForm.basic) || 0, da: Number(salForm.da) || 0,
          retaining_allowance: Number(salForm.retaining_allowance) || 0, hra: Number(salForm.hra) || 0,
          conveyance: Number(salForm.conveyance) || 0, medical_allowance: Number(salForm.medical_allowance) || 0,
          special_allowance: Number(salForm.special_allowance) || 0, lta: Number(salForm.lta) || 0,
          other_allowances: Number(salForm.other_allowances) || 0, overtime: Number(salForm.overtime) || 0, custom: [],
        },
        deductions: {
          statutory_mode: salForm.statutory_mode || 'govt_auto',
          pf_eligible: Boolean(salForm.pf_eligible),
          pf_employee_pct: Number(salForm.pf_employee_pct) || 12,
          pf_employer_pct: Number(salForm.pf_employer_pct) || 12,
          pf_wage_cap: Boolean(salForm.pf_wage_cap),
          esi_eligible: Boolean(salForm.esi_eligible),
          esi_employee_pct: Number(salForm.esi_employee_pct) || 0.75,
          esi_employer_pct: Number(salForm.esi_employer_pct) || 3.25,
          pt_mode: salForm.pt_mode || 'auto_slab',
          professional_tax_inr: Number(salForm.professional_tax_inr) || 0,
          tds_mode: salForm.tds_mode || 'auto',
          tax_regime: salForm.tax_regime || 'new',
          tds_inr: Number(salForm.tds_inr) || 0,
          custom_deductions: (salForm.custom_deductions || [])
            .filter(c => (c.name || '').trim() && Number(c.amount) > 0)
            .map(c => ({ name: c.name.trim(), amount: Math.round(Number(c.amount)) })),
        },
      }, auth);
      toast.success(`Saved initial salary structure for ${salEmp.name || salEmp.email}`);
      setSalDialogOpen(false);
      await loadAll();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to save salary structure');
    } finally { setSavingSal(false); }
  };

  const handleRecalculate = async (id) => {
    try {
      await axios.post(`${API}/payslips/${id}/recalculate`, {}, auth);
      toast.success('Payslip recalculated');
      await loadAll();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Recalculate failed'); }
  };

  const handleApprove = async (id) => {
    try {
      await axios.patch(`${API}/payslips/${id}/approve`, {}, auth);
      toast.success('Payslip approved');
      await loadAll();
    } catch (err) { toast.error('Approve failed'); }
  };

  const handleMarkPaid = async (id) => {
    const ref = window.prompt('Enter Bank UTR / Payment Reference:');
    if (!ref) return;
    try {
      await axios.patch(`${API}/payslips/${id}/mark-paid`, { payment_reference: ref }, auth);
      toast.success('Marked as paid');
      await loadAll();
    } catch (err) { toast.error('Mark-paid failed'); }
  };

  const handleSubmitAdjustment = async () => {
    if (!adjPayslip) return;
    try {
      await axios.post(`${API}/payroll/payslips/${adjPayslip.id}/adjustment`, {
        ...adjForm, amount_inr: Number(adjForm.amount_inr) || 0,
      }, auth);
      toast.success('Adjustment logged to audit trail');
      setAdjOpen(false);
      await loadAll();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Failed'); }
  };

  const downloadPdf = async (id, period) => {
    try {
      await downloadAuthenticatedPayslipPdf(id, period);
      toast.success('Salary slip PDF downloaded');
    } catch (err) { toast.error(err.message || 'Failed to download PDF'); }
  };

  const empInfoFor = (p) => {
    const found = employees.find(x => (x.id || x.user_id) === p.employee_id) || {};
    return {
      name: p.employee_name || found.name || found.email || p.employee_id?.slice(0, 8),
      department: p.department && p.department !== '—' ? p.department : found.department,
      designation: p.designation && p.designation !== '—' ? p.designation : found.designation,
      employee_code: found.employee_id || p.employee_id,
    };
  };

  const clearFilters = () => {
    setFilterPeriod('');
    setFilterYear('all');
    setFilterDepartment('all');
    setFilterDesignation('all');
    setFilterEmployee('all');
    setFilterStatus('all');
  };

  const hasActiveFilter = Boolean(
    filterPeriod || filterYear !== 'all' || filterDepartment !== 'all'
    || filterDesignation !== 'all' || filterEmployee !== 'all' || filterStatus !== 'all'
  );

  if (!me) return null;

  const totalGross = dashboard?.total_monthly_gross_inr ?? payslips.reduce((s, p) => s + (p.gross_inr || 0), 0);
  const totalNet = dashboard?.total_net_payable_inr ?? payslips.reduce((s, p) => s + (p.net_pay_inr || 0), 0);
  const totalDed = payslips.reduce((s, p) => s + (p.total_deductions_inr || 0), 0);
  const paidCount = dashboard?.payroll_paid ?? payslips.filter(p => p.status === 'paid').length;
  const pendingCount = dashboard?.payroll_pending_approval ?? (payslips.length - paidCount);

  const navGroups = [
    {
      groupLabel: 'Portal Hub',
      defaultOpen: true,
      items: [
        { id: 'hub-home', icon: Home, label: 'Hub Home', onClick: () => navigate('/admin/employees') },
        { id: 'hub-performance', icon: Award, label: 'Performance Scorecard', onClick: () => navigate('/portal/performance') },
        { id: 'hub-growth-pool', icon: Scale, label: 'Growth Pool (30:70)', onClick: () => navigate('/portal/growth-pool') },
      ],
    },
    {
      groupLabel: 'Admin & HR',
      defaultOpen: true,
      items: [
        { id: 'nav-company-target', icon: Target, label: 'Company Target & NRR', onClick: () => navigate('/admin/company-target') },
        { id: 'nav-hr-analytics', icon: BarChart3, label: 'HR Analytics', onClick: () => navigate('/admin/hr/analytics') },
        { id: 'nav-leave-approvals', icon: CheckSquare, label: 'Leave Approvals', onClick: () => navigate('/portal/leave-approvals') },
        { id: 'nav-attendance-report', icon: Clock, label: 'Attendance Report', onClick: () => navigate('/admin/workforce-report') },
        { id: 'nav-payroll', icon: Wallet, label: 'Payroll & Benefits', onClick: () => {} },
        { id: 'nav-reimbursements', icon: Receipt, label: 'Reimbursements', onClick: () => navigate('/admin/reimbursements/all') },
        { id: 'nav-rbac', icon: ShieldCheck, label: 'RBAC & Access', onClick: () => navigate('/admin/rbac') },
        { id: 'nav-hr', icon: SettingsIcon, label: 'HR Settings', onClick: () => navigate('/admin/hr/settings') },
      ],
    },
    {
      groupLabel: 'Back to Main',
      defaultOpen: true,
      items: [
        { id: 'back-admin', icon: ArrowLeft, label: 'Admin CRM Dashboard', onClick: () => navigate('/admin') },
      ],
    },
  ];

  return (
    <DashboardShell
      user={me}
      roleLabel="Admin & HR"
      navGroups={navGroups}
      activeTab="nav-payroll"
      onLogout={() => { localStorage.removeItem('token'); navigate('/'); }}
      pageTitle="Payroll, Salary & Benefits"
    >
      <div className="max-w-7xl mx-auto px-4 md:px-6 py-5 space-y-5" data-testid="payroll-admin-hub">
        {/* Clean Page Header */}
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-900 flex items-center gap-2">
              <Wallet className="h-5 w-5 text-leamss-teal-700" /> Payroll &amp; Salary Management
            </h1>
            <p className="text-xs text-slate-500 mt-0.5 flex items-center gap-1.5 flex-wrap">
              <Calendar className="h-3.5 w-3.5 text-leamss-teal-600" />
              Next Payday: <strong className="text-slate-700">{dashboard?.upcoming_payroll?.target_pay_date || '1st working day'}</strong>
              <span>
                · Statutory Rules:{' '}
                {dashboard?.active_statutory_config
                  ? `${dashboard.active_statutory_config.pf?.enabled === false ? 'EPF Off' : `EPF ${dashboard.active_statutory_config.pf?.employee_pct ?? 12}%`} · ${dashboard.active_statutory_config.esi?.enabled === false ? 'ESI Off' : `ESI ≤₹${Math.round((dashboard.active_statutory_config.esi?.gross_ceiling_inr ?? 21000) / 1000)}k`} · ${dashboard.active_statutory_config.professional_tax?.enabled === false ? 'PT Off' : `${dashboard.active_statutory_config.professional_tax?.state || 'Maharashtra'} PT`} · TDS (Effective ${dashboard.active_statutory_config.effective_from || 'Active'})`
                  : 'EPF 12% · ESI ≤₹21k · Maharashtra PT · TDS'}
              </span>
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <Button
              variant="outline"
              onClick={() => setActiveSubTab(activeSubTab === 'salaries' ? 'overview' : 'salaries')}
              className="border-slate-300 text-slate-700"
              data-testid="payroll-salary-structures-btn"
            >
              <Users className="h-4 w-4 mr-1.5" />
              Employee Salaries ({salaryStructures.length}/{employees.length})
            </Button>
            <Button
              onClick={() => setGenOpen(true)}
              className="bg-leamss-teal-700 hover:bg-leamss-teal-800 text-white"
              data-testid="payroll-bulk-generate-btn"
            >
              <Receipt className="h-4 w-4 mr-1.5" /> Generate Monthly Payslips
            </Button>
          </div>
        </div>

        {/* Simple 6-Tab Navigation */}
        <div className="flex flex-wrap gap-1.5 border-b border-slate-200 pb-2.5">
          {ADMIN_TABS.map(t => (
            <button
              key={t.id}
              onClick={() => setActiveSubTab(t.id)}
              data-testid={`payroll-tab-${t.id}`}
              className={`px-3.5 py-2 rounded-lg text-xs font-semibold transition-all ${
                activeSubTab === t.id
                  ? 'bg-leamss-teal-700 text-white shadow-sm'
                  : 'bg-white border border-slate-200 text-slate-600 hover:bg-slate-50'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {/* TAB 1: MONTHLY PAYROLL OVERVIEW */}
        {activeSubTab === 'overview' && (
          <div className="space-y-4">
            {/* 4 Clean Summary KPIs */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <Card className="p-4 bg-white border-slate-200">
                <div className="text-xs font-medium text-slate-500">Employees &amp; Payslips</div>
                <div className="text-2xl font-bold text-slate-900 mt-1" data-testid="payroll-kpi-total">{payslips.length}</div>
                <div className="text-xs text-slate-500 mt-1">
                  {dashboard?.total_employees_on_payroll ?? salaryStructures.length} active salaries ·{' '}
                  <span className="text-emerald-700 font-medium" data-testid="payroll-kpi-paid">{paidCount} paid</span> ·{' '}
                  <span className="text-amber-700 font-medium" data-testid="payroll-kpi-pending">{pendingCount} pending</span>
                </div>
              </Card>
              <Card className="p-4 bg-white border-slate-200">
                <div className="text-xs font-medium text-slate-500">Total Gross Pay</div>
                <div className="text-2xl font-bold text-slate-900 mt-1 font-mono">₹{fmtINR(totalGross)}</div>
                <div className="text-xs text-slate-500 mt-1">
                  Employer PF/ESI: ₹{fmtINR(dashboard?.total_employer_statutory_inr)}
                </div>
              </Card>
              <Card className="p-4 bg-white border-slate-200">
                <div className="text-xs font-medium text-slate-500">Total Deductions</div>
                <div className="text-2xl font-bold text-rose-700 mt-1 font-mono">- ₹{fmtINR(totalDed)}</div>
                <div className="text-xs text-slate-500 mt-1">
                  Govt Statutory (PF/ESI/PT/TDS): ₹{fmtINR(dashboard?.total_statutory_deductions_inr)}
                </div>
              </Card>
              <Card className="p-4 bg-emerald-50/70 border-emerald-200">
                <div className="text-xs font-medium text-emerald-800">Net Salary Payable (Take-Home)</div>
                <div className="text-2xl font-bold text-emerald-900 mt-1 font-mono" data-testid="payroll-kpi-net">₹{fmtINR(totalNet)}</div>
                <div className="text-xs text-emerald-700 mt-1 capitalize flex items-center justify-between">
                  <span>Status: {String(dashboard?.payment_status || 'ready').replace(/_/g, ' ')}</span>
                  <button onClick={() => setActiveSubTab('workflow')} className="underline font-semibold flex items-center gap-0.5">
                    <PlayCircle className="h-3 w-3" /> Approval Flow
                  </button>
                </div>
              </Card>
            </div>

            {/* Department-Wise & Designation-Wise Payroll Summary */}
            <Card className="p-4 space-y-3" data-testid="payroll-dept-desig-breakdown">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div>
                  <h2 className="text-sm font-bold text-slate-900">Department &amp; Designation Payroll Summary</h2>
                  <p className="text-xs text-slate-500">Click any Department or Designation row to filter the payslips table below.</p>
                </div>
                <div className="flex items-center gap-1.5">
                  {[['both', 'Show Both'], ['dept', 'By Department'], ['desig', 'By Designation']].map(([k, lbl]) => (
                    <button
                      key={k}
                      onClick={() => setBreakdownMode(k)}
                      className={`px-2.5 py-1 rounded text-xs font-medium border ${
                        breakdownMode === k ? 'bg-slate-900 text-white border-slate-900' : 'bg-white text-slate-600 border-slate-200'
                      }`}
                    >
                      {lbl}
                    </button>
                  ))}
                </div>
              </div>

              <div className={`grid gap-4 ${breakdownMode === 'both' ? 'grid-cols-1 lg:grid-cols-2' : 'grid-cols-1'}`}>
                {(breakdownMode === 'both' || breakdownMode === 'dept') && (
                  <div className="border border-slate-200 rounded-lg overflow-hidden">
                    <div className="bg-slate-50 px-3 py-2 border-b border-slate-200 flex items-center justify-between">
                      <span className="text-xs font-bold text-slate-700">Department-Wise Payroll</span>
                      {filterDepartment !== 'all' && (
                        <button onClick={() => setFilterDepartment('all')} className="text-[11px] text-leamss-teal-700 underline">Show All</button>
                      )}
                    </div>
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="bg-white border-b text-slate-500 text-left">
                          <th className="p-2.5">Department</th><th className="p-2.5">Staff</th><th className="p-2.5 text-right">Gross</th><th className="p-2.5 text-right">Deductions</th><th className="p-2.5 text-right">Net Pay</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(dashboard?.department_summary || []).length === 0 ? (
                          <tr><td colSpan={5} className="p-4 text-center text-slate-400">No department data</td></tr>
                        ) : dashboard.department_summary.map(row => (
                          <tr
                            key={row.key}
                            onClick={() => row.key !== 'Unassigned' && setFilterDepartment(filterDepartment === row.key ? 'all' : row.key)}
                            className={`cursor-pointer hover:bg-teal-50/60 ${filterDepartment === row.key ? 'bg-teal-50 font-semibold' : ''}`}
                          >
                            <td className="p-2.5">{fmtDept(row.label)}</td>
                            <td className="p-2.5">{row.headcount}</td>
                            <td className="p-2.5 text-right font-mono">₹{fmtINR(row.gross_inr)}</td>
                            <td className="p-2.5 text-right font-mono text-rose-700">₹{fmtINR(row.deductions_inr)}</td>
                            <td className="p-2.5 text-right font-mono font-semibold text-emerald-700">₹{fmtINR(row.net_pay_inr)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {(breakdownMode === 'both' || breakdownMode === 'desig') && (
                  <div className="border border-slate-200 rounded-lg overflow-hidden">
                    <div className="bg-slate-50 px-3 py-2 border-b border-slate-200 flex items-center justify-between">
                      <span className="text-xs font-bold text-slate-700">Designation-Wise Payroll</span>
                      {filterDesignation !== 'all' && (
                        <button onClick={() => setFilterDesignation('all')} className="text-[11px] text-leamss-teal-700 underline">Show All</button>
                      )}
                    </div>
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="bg-white border-b text-slate-500 text-left">
                          <th className="p-2.5">Designation</th><th className="p-2.5">Staff</th><th className="p-2.5 text-right">Gross</th><th className="p-2.5 text-right">Deductions</th><th className="p-2.5 text-right">Net Pay</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(dashboard?.designation_summary || []).length === 0 ? (
                          <tr><td colSpan={5} className="p-4 text-center text-slate-400">No designation data</td></tr>
                        ) : dashboard.designation_summary.map(row => (
                          <tr
                            key={row.key}
                            onClick={() => row.key !== 'Unassigned' && setFilterDesignation(filterDesignation === row.key ? 'all' : row.key)}
                            className={`cursor-pointer hover:bg-sky-50/60 ${filterDesignation === row.key ? 'bg-sky-50 font-semibold' : ''}`}
                          >
                            <td className="p-2.5">{row.label}</td>
                            <td className="p-2.5">{row.headcount}</td>
                            <td className="p-2.5 text-right font-mono">₹{fmtINR(row.gross_inr)}</td>
                            <td className="p-2.5 text-right font-mono text-rose-700">₹{fmtINR(row.deductions_inr)}</td>
                            <td className="p-2.5 text-right font-mono font-semibold text-emerald-700">₹{fmtINR(row.net_pay_inr)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </Card>

            {/* Clean Filters */}
            <Card className="p-3 flex items-center gap-2.5 flex-wrap">
              <span className="text-xs font-semibold text-slate-600 mr-1">Filters:</span>
              <PayrollPeriodCalendar
                period={filterPeriod}
                year={filterYear}
                onPeriodChange={setFilterPeriod}
                onYearChange={setFilterYear}
                testId="payroll-filter-period"
              />
              <Select value={filterDepartment} onValueChange={setFilterDepartment}>
                <SelectTrigger className="w-36 h-8 text-xs"><SelectValue placeholder="Department" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All Departments</SelectItem>
                  {(dashboard?.filter_options?.departments || []).map(d => (
                    <SelectItem key={d} value={d}>{fmtDept(d)}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select value={filterDesignation} onValueChange={setFilterDesignation}>
                <SelectTrigger className="w-36 h-8 text-xs"><SelectValue placeholder="Designation" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All Designations</SelectItem>
                  {(dashboard?.filter_options?.designations || []).map(d => (
                    <SelectItem key={d} value={d}>{d}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select value={filterEmployee} onValueChange={setFilterEmployee}>
                <SelectTrigger className="w-40 h-8 text-xs"><SelectValue placeholder="Employee" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All Employees</SelectItem>
                  {employees.map(e => (
                    <SelectItem key={e.id || e.user_id} value={e.id || e.user_id}>{e.name || e.email}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select value={filterStatus} onValueChange={setFilterStatus}>
                <SelectTrigger className="w-28 h-8 text-xs" data-testid="payroll-filter-status"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All Status</SelectItem>
                  <SelectItem value="draft">Draft</SelectItem>
                  <SelectItem value="generated">Generated</SelectItem>
                  <SelectItem value="approved">Approved</SelectItem>
                  <SelectItem value="paid">Paid</SelectItem>
                </SelectContent>
              </Select>
              {hasActiveFilter && (
                <Button variant="ghost" size="sm" onClick={clearFilters} className="h-8 text-xs text-slate-600">Reset</Button>
              )}
              <Button variant="outline" size="sm" onClick={loadAll} className="h-8 text-xs ml-auto" data-testid="payroll-refresh-btn">Refresh</Button>
            </Card>

            {/* Clean Structured Payslips Data Table */}
            <Card className="overflow-hidden border-slate-200" data-testid="payroll-list">
              <div className="px-4 py-3 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900">Employee Monthly Payslips ({payslips.length})</h3>
                <span className="text-xs text-slate-500">Formula: Gross Earnings − Govt &amp; Approved Deductions = Net Salary</span>
              </div>
              {loading ? (
                <div className="p-8 text-center text-sm text-slate-500">Loading payslips…</div>
              ) : payslips.length === 0 ? (
                <div className="p-10 text-center text-slate-400 text-sm">
                  No payslips match the current filters. Click <strong>Generate Monthly Payslips</strong> to calculate salaries.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="bg-slate-50/70 border-b border-slate-200 text-slate-600 text-left">
                        <th className="p-3">Employee &amp; Role</th>
                        <th className="p-3">Period</th>
                        <th className="p-3 text-right">Gross Pay</th>
                        <th className="p-3">Deductions Breakdown</th>
                        <th className="p-3 text-right">Net Pay</th>
                        <th className="p-3">Status</th>
                        <th className="p-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 bg-white">
                      {payslips.map(p => {
                        const ei = empInfoFor(p);
                        const d = p.deductions || {};
                        const dedParts = [
                          (d.pf_employee || 0) > 0 && `PF ₹${fmtINR(d.pf_employee)}`,
                          (d.esi_employee || 0) > 0 && `ESI ₹${fmtINR(d.esi_employee)}`,
                          (d.professional_tax || 0) > 0 && `PT ₹${fmtINR(d.professional_tax)}`,
                          (d.tds || 0) > 0 && `TDS ₹${fmtINR(d.tds)}`,
                          (d.lwp_deduction || 0) > 0 && `LWP ₹${fmtINR(d.lwp_deduction)}`,
                          (d.advance_recovery || 0) > 0 && `Adv ₹${fmtINR(d.advance_recovery)}`,
                        ].filter(Boolean);
                        return (
                          <tr key={p.id} className="hover:bg-slate-50/70" data-testid={`payroll-row-${p.id}`}>
                            <td className="p-3">
                              <div className="font-semibold text-slate-900">{ei.name}</div>
                              <div className="text-[11px] text-slate-500 mt-0.5">
                                {fmtDept(ei.department)} · {ei.designation || 'Staff'}
                              </div>
                            </td>
                            <td className="p-3 whitespace-nowrap">
                              <div className="font-medium text-slate-800">{p.period}</div>
                              <div className="text-[10px] text-slate-400">
                                {p.paid_days ?? p.attendance_summary?.working_days ?? 30} paid days
                              </div>
                            </td>
                            <td className="p-3 text-right font-mono font-medium text-slate-800 whitespace-nowrap">
                              ₹{fmtINR(p.gross_inr)}
                            </td>
                            <td className="p-3">
                              <div className="font-mono font-medium text-rose-700">- ₹{fmtINR(p.total_deductions_inr)}</div>
                              <div className="text-[10px] text-slate-500">{dedParts.length ? dedParts.join(' · ') : 'None'}</div>
                            </td>
                            <td className="p-3 text-right font-mono font-bold text-emerald-700 whitespace-nowrap">
                              ₹{fmtINR(p.net_pay_inr)}
                            </td>
                            <td className="p-3 whitespace-nowrap">
                              <Badge className={`${STATUS_BG[p.status] || 'bg-slate-100 text-slate-700'} text-[10px]`}>{p.status}</Badge>
                              {p.is_locked && (
                                <div className="text-[10px] text-slate-500 flex items-center gap-0.5 mt-0.5">
                                  <Lock className="h-2.5 w-2.5" /> Locked
                                </div>
                              )}
                            </td>
                            <td className="p-3 text-right whitespace-nowrap">
                              <div className="flex justify-end gap-1 flex-wrap">
                                <Button size="sm" variant="outline" className="h-7 text-[11px]" onClick={() => setViewSlipId(p.id)} data-testid={`payroll-view-${p.id}`}>
                                  <Eye className="h-3 w-3 mr-1" /> Slip
                                </Button>
                                <Button size="sm" variant="outline" className="h-7 text-[11px]" onClick={() => downloadPdf(p.id, p.period)} data-testid={`payroll-pdf-${p.id}`}>
                                  <Download className="h-3 w-3 mr-1" /> PDF
                                </Button>
                                {!p.is_locked && (p.status === 'draft' || p.status === 'generated') && (
                                  <>
                                    <Button size="sm" variant="outline" className="h-7 text-[11px]" onClick={() => handleRecalculate(p.id)} data-testid={`payroll-recalc-${p.id}`}>
                                      <RefreshCw className="h-3 w-3" />
                                    </Button>
                                    <Button size="sm" variant="outline" className="h-7 text-[11px] text-emerald-700 border-emerald-200" onClick={() => handleApprove(p.id)} data-testid={`payroll-approve-${p.id}`}>
                                      Approve
                                    </Button>
                                  </>
                                )}
                                {p.status === 'approved' && (
                                  <Button size="sm" onClick={() => handleMarkPaid(p.id)} className="h-7 text-[11px] bg-emerald-600 hover:bg-emerald-700 text-white" data-testid={`payroll-mark-paid-${p.id}`}>
                                    Mark Paid
                                  </Button>
                                )}
                                {(p.is_locked || p.status === 'paid') && (
                                  <Button size="sm" variant="outline" className="h-7 text-[11px]" onClick={() => { setAdjPayslip(p); setAdjForm({ adjustment_type: 'adjustment', direction: 'credit', component: 'Arrears / Correction', amount_inr: '0', reason: '' }); setAdjOpen(true); }} data-testid={`payroll-adjust-${p.id}`}>
                                    Adjust
                                  </Button>
                                )}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        )}

        {/* TAB 2: EMPLOYEE SALARIES (LOCKED FROM CREATION) & PROMOTIONS */}
        {activeSubTab === 'salaries' && (
          <div className="space-y-4">
            <Card className="p-4 border-slate-200 space-y-3" data-testid="salary-structures-panel">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div>
                  <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
                    <Sliders className="h-4 w-4 text-leamss-teal-700" /> Employee Salary Structures ({salaryStructures.length}/{employees.length})
                  </h2>
                  <p className="text-xs text-slate-500">
                    Initial salary is decided during Employee Creation with predefined Government PF/ESI/PT/TDS rules. Changes require an approved Promotion / Revision below.
                  </p>
                </div>
              </div>
              <div className="overflow-x-auto border rounded-lg">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="bg-slate-50 border-b text-slate-600 text-left">
                      <th className="p-2.5">Employee</th>
                      <th className="p-2.5">Department &amp; Designation</th>
                      <th className="p-2.5 text-right">Monthly Gross</th>
                      <th className="p-2.5 text-right">Govt Deductions</th>
                      <th className="p-2.5 text-right">Net In-Hand</th>
                      <th className="p-2.5">Policy 8.2 Wage</th>
                      <th className="p-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {employees.map(emp => {
                      const eid = emp.id || emp.user_id;
                      const st = salaryStructures.find(s => s.employee_id === eid);
                      const w50 = st?.wage_code_50_check;
                      return (
                        <tr key={eid} className="hover:bg-slate-50/70">
                          <td className="p-2.5 font-semibold text-slate-900">{emp.name || emp.email}</td>
                          <td className="p-2.5 text-slate-600">{fmtDept(emp.department)} · {emp.designation || 'Staff'}</td>
                          <td className="p-2.5 text-right font-mono">{st ? `₹${fmtINR(st.gross_monthly_inr)}` : '—'}</td>
                          <td className="p-2.5 text-right font-mono text-rose-700">{st ? `- ₹${fmtINR(st.total_deductions_monthly_inr)}` : '—'}</td>
                          <td className="p-2.5 text-right font-mono font-bold text-emerald-700">
                            {st ? `₹${fmtINR(st.net_in_hand_monthly_inr ?? st.gross_monthly_inr)}` : <span className="text-amber-700 font-normal">Not Set</span>}
                          </td>
                          <td className="p-2.5">
                            {w50 ? (
                              <Badge className={w50.compliant ? 'bg-emerald-100 text-emerald-800 text-[10px]' : 'bg-amber-100 text-amber-800 text-[10px]'}>
                                {w50.core_wage_pct}% {w50.compliant ? 'OK' : 'Add-back'}
                              </Badge>
                            ) : '—'}
                          </td>
                          <td className="p-2.5 text-right">
                            <div className="flex justify-end gap-1.5">
                              <Button size="sm" variant="outline" onClick={() => openSalaryModal(emp)} className="h-7 text-[11px]" data-testid={`set-salary-${eid}`}>
                                {st ? <><Lock className="h-3 w-3 mr-1" /> View</> : 'Set Initial'}
                              </Button>
                              {st && (
                                <Button size="sm" variant="outline" onClick={() => openPromotionForEmp(emp)} className="h-7 text-[11px] text-leamss-teal-700 border-leamss-teal-200" data-testid={`promote-salary-${eid}`}>
                                  Edit Allowances / Promote
                                </Button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Card>

            <SalaryRevisionsTab auth={auth} employees={employees} structures={salaryStructures} preselectEmployeeId={promoEmpId} onClearPreselect={() => setPromoEmpId(null)} onRefreshParent={loadAll} />
          </div>
        )}

        {/* TAB 3: PAYROLL WORKFLOW RUN */}
        {activeSubTab === 'workflow' && <PayrollWorkflowTab auth={auth} selectedPeriod={filterPeriod} onRefreshParent={loadAll} />}

        {/* TAB 4: ADVANCES & BENEFITS */}
        {activeSubTab === 'advances_benefits' && (
          <div className="space-y-4">
            <SalaryAdvancesTab auth={auth} />
            <BenefitsAndTaxTab auth={auth} />
          </div>
        )}

        {/* TAB 5: GOVT RULES & POLICY 8 */}
        {activeSubTab === 'statutory_policy' && (
          <div className="space-y-4">
            <div className="flex gap-2">
              <Button size="sm" variant={statutoryView === 'statutory' ? 'default' : 'outline'} onClick={() => setStatutoryView('statutory')} className={statutoryView === 'statutory' ? 'bg-leamss-teal-700 text-white' : ''}>
                Government Statutory Rules, Gratuity &amp; Bonus
              </Button>
              <Button size="sm" variant={statutoryView === 'policy8' ? 'default' : 'outline'} onClick={() => setStatutoryView('policy8')} className={statutoryView === 'policy8' ? 'bg-leamss-teal-700 text-white' : ''}>
                Policy 8 Governance (Sections 8.1 – 8.6)
              </Button>
            </div>
            {statutoryView === 'statutory' ? <StatutoryComplianceTab auth={auth} onConfigUpdated={loadAll} /> : <Policy8ManagementTab auth={auth} />}
          </div>
        )}

        {/* TAB 6: REPORTS & AUDIT */}
        {activeSubTab === 'reports' && <ReportsAndAuditTab auth={auth} selectedPeriod={filterPeriod} />}
      </div>

      {/* Bulk Generate Dialog */}
      <Dialog open={genOpen} onOpenChange={setGenOpen}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto" data-testid="payroll-gen-dialog">
          <DialogHeader><DialogTitle>Generate Monthly Payslips</DialogTitle></DialogHeader>
          <div className="space-y-3">
            <div>
              <label className="text-xs text-slate-600 font-semibold block mb-1">Payroll Month</label>
              <PayrollPeriodCalendar
                period={genPeriod}
                onPeriodChange={setGenPeriod}
                allowAll={false}
                testId="payroll-gen-period"
              />
            </div>
            <div>
              <label className="text-xs text-slate-600 font-semibold mb-1 block">
                Employees ({genSelectedIds.size} selected)
                <button
                  onClick={() => {
                    if (genSelectedIds.size === employees.length) setGenSelectedIds(new Set());
                    else setGenSelectedIds(new Set(employees.map(e => e.id || e.user_id)));
                  }}
                  className="ml-2 text-leamss-teal-600 text-[10px] underline"
                  data-testid="payroll-gen-toggle-all"
                >
                  {genSelectedIds.size === employees.length ? 'Deselect All' : 'Select All'}
                </button>
              </label>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-1 max-h-60 overflow-y-auto border border-slate-200 rounded p-2">
                {employees.map(e => {
                  const eid = e.id || e.user_id;
                  return (
                    <label key={eid} className="flex items-center gap-2 text-xs p-1 hover:bg-slate-50">
                      <input type="checkbox" checked={genSelectedIds.has(eid)} onChange={() => toggleEmpForGen(eid)} data-testid={`payroll-gen-emp-${eid}`} />
                      <span className="font-medium">{e.name || e.email}</span>
                      <span className="text-slate-400 text-[10px]">{fmtDept(e.department)}</span>
                    </label>
                  );
                })}
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setGenOpen(false)}>Cancel</Button>
            <Button onClick={handleBulkGenerate} disabled={generating || !genPeriod || genSelectedIds.size === 0} className="bg-leamss-teal-700 hover:bg-leamss-teal-800 text-white" data-testid="payroll-gen-submit">
              {generating ? 'Generating…' : `Generate ${genSelectedIds.size} Payslips`}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Locked Payslip Adjustment / Reversal Dialog */}
      <Dialog open={adjOpen} onOpenChange={setAdjOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle>Authorised Payroll Adjustment / Reversal ({adjPayslip?.period})</DialogTitle></DialogHeader>
          <div className="space-y-3 text-xs">
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="font-semibold block mb-1">Type</label>
                <Select value={adjForm.adjustment_type} onValueChange={v => setAdjForm({ ...adjForm, adjustment_type: v })}>
                  <SelectTrigger className="h-9 text-xs"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="adjustment">Adjustment</SelectItem>
                    <SelectItem value="reversal">Reversal</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div>
                <label className="font-semibold block mb-1">Direction</label>
                <Select value={adjForm.direction} onValueChange={v => setAdjForm({ ...adjForm, direction: v })}>
                  <SelectTrigger className="h-9 text-xs"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="credit">Credit (+ Payable)</SelectItem>
                    <SelectItem value="debit">Debit (- Recovery)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div><label className="font-semibold block mb-1">Component</label><Input value={adjForm.component} onChange={e => setAdjForm({ ...adjForm, component: e.target.value })} /></div>
            <div><label className="font-semibold block mb-1">Amount (₹)</label><Input type="number" value={adjForm.amount_inr} onChange={e => setAdjForm({ ...adjForm, amount_inr: e.target.value })} /></div>
            <div><label className="font-semibold block mb-1">Authorised Audit Reason</label><Input value={adjForm.reason} onChange={e => setAdjForm({ ...adjForm, reason: e.target.value })} placeholder="Mandatory explanation for audit trail" /></div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setAdjOpen(false)}>Cancel</Button>
            <Button onClick={handleSubmitAdjustment} className="bg-slate-900 text-white">Record Adjustment</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* View (Locked) / Set Initial Employee Salary Structure Dialog */}
      <Dialog open={salDialogOpen} onOpenChange={setSalDialogOpen}>
        <DialogContent className="max-w-2xl max-h-[90vh] overflow-y-auto" data-testid="salary-structure-dialog">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              {salLockedExisting && <Lock className="h-4 w-4 text-slate-600" />}
              {salLockedExisting ? 'Salary Details (Locked)' : 'Set Initial Salary'} — {salEmp?.name || salEmp?.email}
            </DialogTitle>
          </DialogHeader>
          {(() => {
            const p = serverPreview || {};
            const w50 = p.wage_code_50_check || { compliant: true, core_wage_pct: 50, excess_allowance_inr: 0 };
            const pol = p.statutory_rules_applied || {};
            return (
              <div className="space-y-4 text-xs">
                {salLockedExisting && (
                  <div className="p-3 rounded-lg bg-slate-100 border border-slate-300 text-slate-800 flex items-center justify-between gap-2">
                    <span>
                      <Lock className="h-3.5 w-3.5 inline mr-1.5 text-slate-700" />
                      <strong>Salary Locked:</strong> Decided on onboarding. Need to change/remove HRA (Rent), allowances, or promote? Use Edit Allowances / Promote.
                    </span>
                    <Button size="sm" onClick={() => openPromotionForEmp(salEmp)} className="h-7 text-[11px] bg-leamss-teal-700 text-white shrink-0">
                      Edit Allowances / Promote
                    </Button>
                  </div>
                )}

                {/* Clear Gross - Deductions = Net Take-Home Equation */}
                <div className="p-3.5 rounded-xl bg-slate-900 text-white space-y-2">
                  <div className="flex items-center justify-between flex-wrap gap-2 font-mono">
                    <div>
                      <div className="text-[10px] text-slate-400">Monthly Gross</div>
                      <div className="text-base font-bold text-white">₹{fmtINR(p.gross_monthly_inr)}</div>
                    </div>
                    <span className="text-slate-400 text-lg">−</span>
                    <div>
                      <div className="text-[10px] text-rose-300">Govt Deductions</div>
                      <div className="text-base font-bold text-rose-300">₹{fmtINR(p.total_deductions_monthly_inr)}</div>
                    </div>
                    <span className="text-slate-400 text-lg">=</span>
                    <div>
                      <div className="text-[10px] text-emerald-300">Net Take-Home / Mo</div>
                      <div className="text-lg font-bold text-emerald-300">₹{fmtINR(p.net_in_hand_monthly_inr)}</div>
                    </div>
                    <div className="border-l border-slate-700 pl-3">
                      <div className="text-[10px] text-sky-300">Annual CTC</div>
                      <div className="text-sm font-bold text-sky-200">₹{fmtINR(p.ctc_annual_inr)}</div>
                    </div>
                  </div>
                </div>

                {/* Policy 8.2 Check */}
                <div className={`p-2.5 rounded-lg border flex items-center gap-2 ${w50.compliant ? 'bg-emerald-50 border-emerald-200 text-emerald-900' : 'bg-amber-50 border-amber-200 text-amber-900'}`}>
                  {!w50.compliant && <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />}
                  <span>
                    <strong>50% Wage Code Check (Policy 8.2):</strong> Core Pay (Basic + DA + Retaining) is <strong>{w50.core_wage_pct}%</strong> of Gross.
                    {!w50.compliant && ` Excess allowance (₹${fmtINR(w50.excess_allowance_inr)}) added to PF/Gratuity calculation base.`}
                  </span>
                </div>

                {!salLockedExisting && (
                  <div className="flex items-center gap-2 p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                    <span className="font-semibold text-slate-800 whitespace-nowrap">Quick Split Gross (50% Rule):</span>
                    <Input type="number" placeholder="e.g. 50000" value={targetGrossInput} onChange={e => setTargetGrossInput(e.target.value)} className="h-7 w-32 bg-white" />
                    <Button type="button" size="sm" variant="outline" onClick={applyTargetGrossSplit} className="h-7 text-[11px]">Auto-Split</Button>
                  </div>
                )}

                <div>
                  <h4 className="font-bold text-slate-800 mb-2 uppercase tracking-wide text-[11px]">1. Monthly Earnings (₹)</h4>
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                    {[
                      ['basic', 'Basic Salary'], ['da', 'Dearness Allowance (DA)'], ['retaining_allowance', 'Retaining Allowance'],
                      ['hra', 'HRA'], ['conveyance', 'Conveyance'], ['medical_allowance', 'Medical Allowance'],
                      ['special_allowance', 'Special Allowance'], ['lta', 'LTA'], ['other_allowances', 'Other Allowances'],
                    ].map(([k, lbl]) => (
                      <div key={k}>
                        <label className="font-semibold text-slate-600 block mb-1">{lbl}</label>
                        <Input type="number" disabled={salLockedExisting} value={salForm[k]} onChange={e => setSalForm(f => ({ ...f, [k]: e.target.value }))} />
                      </div>
                    ))}
                  </div>
                </div>

                <div className="border-t border-slate-200 pt-3 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h4 className="font-bold text-slate-800 uppercase tracking-wide text-[11px]">2. Government Statutory Deductions (Predefined)</h4>
                    {!salLockedExisting && (
                      <button type="button" onClick={() => setShowCustomOverride(v => !v)} className="text-[11px] font-semibold text-leamss-teal-700 hover:underline">
                        {showCustomOverride ? 'Hide Override' : 'Special Exception Override'}
                      </button>
                    )}
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <div className="p-2.5 rounded-lg bg-emerald-50/70 border border-emerald-200">
                      <div className="flex justify-between font-bold text-emerald-900"><span>PF (EPFO 12% + 12%)</span><span>₹{fmtINR(p.pf_employee_monthly_inr)}/mo</span></div>
                      <div className="text-[11px] text-emerald-800 mt-0.5">{pol.pf_reason || 'EPF Capped at ₹15,000 basic'} · Employer ₹{fmtINR(p.pf_employer_monthly_inr)}</div>
                    </div>
                    <div className="p-2.5 rounded-lg bg-sky-50/70 border border-sky-200">
                      <div className="flex justify-between font-bold text-sky-900"><span>ESI (0.75% Emp / 3.25% Empr)</span><span>₹{fmtINR(p.esi_employee_monthly_inr)}/mo</span></div>
                      <div className="text-[11px] text-sky-800 mt-0.5">{pol.esi_reason || 'Applicable only when Gross ≤ ₹21,000'}</div>
                    </div>
                    <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="flex justify-between font-bold text-slate-800"><span>Maharashtra Professional Tax</span><span>₹{p.professional_tax_inr ?? 200}/mo</span></div>
                      <div className="text-[11px] text-slate-600 mt-0.5">₹0 (≤₹7.5k) · ₹175 (≤₹10k) · ₹200/mo (&gt;₹10k, ₹300 Feb)</div>
                    </div>
                    <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="flex justify-between font-bold text-slate-800"><span>Income Tax / TDS</span><span>₹{fmtINR(p.tds_monthly_inr)}/mo</span></div>
                      <div className="text-[11px] text-slate-600 mt-0.5">Auto New Regime FY 2025-26 (0 tax up to ₹12.75L/yr)</div>
                    </div>
                  </div>

                  {!salLockedExisting && showCustomOverride && (
                    <div className="p-3 rounded-lg bg-amber-50/50 border border-amber-200 space-y-2">
                      <div className="flex items-center gap-3 text-[11px] flex-wrap">
                        <label className="flex items-center gap-1 cursor-pointer">
                          <input type="checkbox" checked={Boolean(salForm.pf_wage_cap)} onChange={e => setSalForm(f => ({ ...f, pf_wage_cap: e.target.checked }))} /> Cap PF Wage at ₹15,000
                        </label>
                        {!p.pf_mandatory && (
                          <label className="flex items-center gap-1 cursor-pointer">
                            <input type="checkbox" checked={Boolean(salForm.pf_eligible)} onChange={e => setSalForm(f => ({ ...f, pf_eligible: e.target.checked }))} /> PF Applicable (&gt;₹15k wage)
                          </label>
                        )}
                      </div>
                      <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                        <div>
                          <label className="font-semibold text-slate-600 block mb-1">TDS Mode</label>
                          <Select value={`${salForm.tds_mode}:${salForm.tax_regime}`} onValueChange={v => { const [m, r] = v.split(':'); setSalForm(f => ({ ...f, tds_mode: m, tax_regime: r })); }}>
                            <SelectTrigger className="h-8 text-xs bg-white"><SelectValue /></SelectTrigger>
                            <SelectContent>
                              <SelectItem value="auto:new">Govt Auto (New Regime)</SelectItem>
                              <SelectItem value="auto:old">Govt Auto (Old Regime)</SelectItem>
                              <SelectItem value="manual:new">Manual Override</SelectItem>
                            </SelectContent>
                          </Select>
                        </div>
                        {salForm.tds_mode === 'manual' && (
                          <div>
                            <label className="font-semibold text-slate-600 block mb-1">Manual TDS (₹)</label>
                            <Input type="number" className="h-8 bg-white" value={salForm.tds_inr} onChange={e => setSalForm(f => ({ ...f, tds_inr: e.target.value }))} data-testid="salary-tds-input" />
                          </div>
                        )}
                      </div>
                    </div>
                  )}

                  {!salLockedExisting && (
                    <div className="pt-1 space-y-1.5">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold text-slate-700">Other Authorised Deductions</span>
                        <Button type="button" size="sm" variant="outline" className="h-6 text-[11px]" onClick={() => setSalForm(f => ({ ...f, custom_deductions: [...(f.custom_deductions || []), { name: '', amount: '0' }] }))}>
                          <Plus className="h-3 w-3 mr-1" /> Add
                        </Button>
                      </div>
                      {(salForm.custom_deductions || []).map((c, idx) => (
                        <div key={idx} className="flex items-center gap-2">
                          <Input placeholder="Deduction label" value={c.name} onChange={e => setSalForm(f => ({ ...f, custom_deductions: f.custom_deductions.map((item, i) => i === idx ? { ...item, name: e.target.value } : item) }))} className="h-8 flex-1" />
                          <Input type="number" placeholder="₹/mo" value={c.amount} onChange={e => setSalForm(f => ({ ...f, custom_deductions: f.custom_deductions.map((item, i) => i === idx ? { ...item, amount: e.target.value } : item) }))} className="h-8 w-28" />
                          <Button type="button" size="sm" variant="ghost" className="h-8 px-2 text-rose-600" onClick={() => setSalForm(f => ({ ...f, custom_deductions: f.custom_deductions.filter((_, i) => i !== idx) }))}><Trash2 className="h-3.5 w-3.5" /></Button>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="w-48">
                    <label className="font-semibold text-slate-600 block mb-1">Effective From</label>
                    <Input type="date" disabled={salLockedExisting} value={salForm.effective_from} onChange={e => setSalForm(f => ({ ...f, effective_from: e.target.value }))} />
                  </div>
                </div>
              </div>
            );
          })()}
          <DialogFooter>
            <Button variant="outline" onClick={() => setSalDialogOpen(false)}>Close</Button>
            {salLockedExisting ? (
              <Button onClick={() => openPromotionForEmp(salEmp)} className="bg-leamss-teal-700 hover:bg-leamss-teal-800 text-white" data-testid="promote-from-modal-btn">
                Edit Allowances / Promote
              </Button>
            ) : (
              <Button onClick={handleSaveSalaryStructure} disabled={savingSal} className="bg-emerald-600 hover:bg-emerald-700 text-white" data-testid="save-salary-structure-btn">
                {savingSal ? 'Saving…' : 'Save Initial Salary'}
              </Button>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <SalarySlipModal
        payslipId={viewSlipId}
        open={Boolean(viewSlipId)}
        onOpenChange={(v) => { if (!v) setViewSlipId(null); }}
        onEditAllowances={(empId) => {
          const matched = employees.find(e => (e.id || e.user_id) === empId || e.employee_id === empId);
          setViewSlipId(null);
          if (!matched) {
            toast.error('This payslip is for an archived/sample employee ID. Pick an active employee below to edit allowances.');
            setActiveSubTab('salaries');
            return;
          }
          openPromotionForEmp(matched);
        }}
      />
    </DashboardShell>
  );
}
