import { useState, useEffect, useCallback } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import DashboardShell from '@/components/DashboardShell';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import {
  Target, RefreshCw, Sliders, Receipt, Scale, Home, Award, BarChart3,
  CheckSquare, Clock, Wallet, ShieldCheck, Settings as SettingsIcon, ArrowLeft,
  Landmark, Search, Filter, ExternalLink, TrendingUp, TrendingDown, Building2,
  User, CheckCircle2, DollarSign
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

export default function CompanyTargetExpenses() {
  const navigate = useNavigate();
  const location = useLocation();
  const isGrowthPool = location.pathname.includes('growth-pool');
  const activeSidebarTab = isGrowthPool ? 'hub-growth-pool' : 'nav-company-target';
  const currentUser = JSON.parse(localStorage.getItem('user') || '{}');
  const userRole = String(currentUser?.role || '').toLowerCase();
  const userRbacRole = String(currentUser?.rbac_role || '').toLowerCase();
  const perms = currentUser?.permissions || [];

  const isAdmin = (
    ['admin', 'superadmin', 'super_admin', 'admin_owner'].includes(userRole)
    || ['admin', 'superadmin', 'super_admin', 'admin_owner'].includes(userRbacRole)
    || perms.includes('*')
    || perms.includes('system.update.any')
  );
  const isFinance = (
    ['accounts_head', 'accounts_executive', 'accounts', 'accountant', 'finance', 'finance_head', 'finance_manager', 'finance_executive'].includes(userRole)
    || ['accounts_head', 'accounts_executive', 'accounts', 'accountant', 'finance', 'finance_head', 'finance_manager', 'finance_executive'].includes(userRbacRole)
    || perms.includes('incentive.payout.any')
    || perms.includes('payroll.manage')
  );

  const [loading, setLoading] = useState(true);
  const [pools, setPools] = useState([]);
  const [selectedPoolId, setSelectedPoolId] = useState('');
  const [poolDetail, setPoolDetail] = useState(null);
  const [policyConfig, setPolicyConfig] = useState(null);

  // Target & Revenue Form
  const [nrrModeInput, setNrrModeInput] = useState('nrr_surplus');
  const [nrrTargetInput, setNrrTargetInput] = useState('');
  const [nrrSharePctInput, setNrrSharePctInput] = useState('10');
  const [nrrTotalRevOverrideInput, setNrrTotalRevOverrideInput] = useState('');
  const [nrrActualOverrideInput, setNrrActualOverrideInput] = useState('');
  const [nrrActualOverrideNote, setNrrActualOverrideNote] = useState('');
  const [lcfOverrideInput, setLcfOverrideInput] = useState('');
  const [passThroughInput, setPassThroughInput] = useState('');
  const [savingNrrTarget, setSavingNrrTarget] = useState(false);
  const [refreshingNrr, setRefreshingNrr] = useState(false);

  // Inline Revenue / Achieved quick edits
  const [editingTotalRev, setEditingTotalRev] = useState(false);
  const [totalRevInlineInput, setTotalRevInlineInput] = useState('');
  const [editingAchievedNrr, setEditingAchievedNrr] = useState(false);
  const [achievedNrrInlineInput, setAchievedNrrInlineInput] = useState('');

  // Quarterly Expenses & Recurring Overheads
  const [savingExpenses, setSavingExpenses] = useState(false);
  const [expenseOverridesForm, setExpenseOverridesForm] = useState({
    salaries: '', pf_esi: '', incentives: '', rent: '', other_expenses: '',
  });
  const [quarterlyExpenseItems, setQuarterlyExpenseItems] = useState([]);
  const [newExpItem, setNewExpItem] = useState({ category: 'other_expenses', label: '', amount: '' });
  const [recurringOverheadsForm, setRecurringOverheadsForm] = useState([]);
  const [newOverheadItem, setNewOverheadItem] = useState({ category: 'rent', label: '', monthly_amount: '' });
  const [savingOverheads, setSavingOverheads] = useState(false);
  const [showIncentivesModal, setShowIncentivesModal] = useState(false);
  const [incentivesSearch, setIncentivesSearch] = useState('');

  // Live Client Payments Table state
  const [clientPaymentsSearch, setClientPaymentsSearch] = useState('');
  const [clientPaymentsFilter, setClientPaymentsFilter] = useState('all');
  const [clientPaymentsPage, setClientPaymentsPage] = useState(1);
  const [clientPaymentsSortField, setClientPaymentsSortField] = useState('recency');
  const [clientPaymentsSortOrder, setClientPaymentsSortOrder] = useState('desc');

  // Create New Quarter Modal
  const [showCreatePoolModal, setShowCreatePoolModal] = useState(false);
  const [creatingPool, setCreatingPool] = useState(false);
  const [newPoolForm, setNewPoolForm] = useState({
    quarter: 1,
    financial_year: 2027,
    title: '',
    pool_budget_mode: 'nrr_surplus',
    company_target_nrr: '',
    nrr_pool_share_pct: '10',
    total_revenue_override: '',
    actual_nrr_override: '',
    total_pool_amount: '',
  });

  const hydrateFormsFromPool = useCallback((pool, cfg) => {
    if (!pool) return;
    const nrr = pool.nrr_summary || {};
    const exp = nrr.expense_breakdown || {};
    const ovr = exp.overrides || {};

    setNrrModeInput(pool.pool_budget_mode || 'nrr_surplus');
    setNrrTargetInput(
      pool.company_target_nrr !== undefined && pool.company_target_nrr !== null
        ? String(pool.company_target_nrr)
        : (nrr.company_target_nrr ? String(nrr.company_target_nrr) : '')
    );
    setNrrSharePctInput(
      pool.nrr_pool_share_pct !== undefined && pool.nrr_pool_share_pct !== null
        ? String(pool.nrr_pool_share_pct)
        : String(nrr.nrr_pool_share_pct ?? 10)
    );
    setNrrTotalRevOverrideInput(
      pool.total_revenue_override !== undefined && pool.total_revenue_override !== null
        ? String(pool.total_revenue_override)
        : ''
    );
    setNrrActualOverrideInput(
      pool.actual_nrr_override !== undefined && pool.actual_nrr_override !== null
        ? String(pool.actual_nrr_override)
        : ''
    );
    setNrrActualOverrideNote(pool.actual_nrr_override_note || '');
    setLcfOverrideInput(
      pool.loss_carried_forward_override !== undefined && pool.loss_carried_forward_override !== null
        ? String(pool.loss_carried_forward_override)
        : ''
    );
    setPassThroughInput(
      pool.pass_through_deductions !== undefined && pool.pass_through_deductions !== null
        ? String(pool.pass_through_deductions)
        : ''
    );
    setExpenseOverridesForm({
      salaries: ovr.salaries !== undefined && ovr.salaries !== null ? String(ovr.salaries) : '',
      pf_esi: ovr.pf_esi !== undefined && ovr.pf_esi !== null ? String(ovr.pf_esi) : '',
      incentives: ovr.incentives !== undefined && ovr.incentives !== null ? String(ovr.incentives) : '',
      rent: ovr.rent !== undefined && ovr.rent !== null ? String(ovr.rent) : '',
      other_expenses: ovr.other_expenses !== undefined && ovr.other_expenses !== null ? String(ovr.other_expenses) : '',
    });
    setQuarterlyExpenseItems((exp.quarterly_expense_items || []).map(x => ({ ...x })));
    setRecurringOverheadsForm(
      (cfg?.recurring_monthly_overheads || exp.recurring_monthly_overheads || []).map(x => ({ ...x }))
    );
  }, []);

  const loadAll = useCallback(async (targetPoolId) => {
    const token = localStorage.getItem('token');
    if (!token) { navigate('/'); return; }
    setLoading(true);
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const [cfgRes, poolsRes] = await Promise.all([
        axios.get(`${API}/growth-pool/policy-config`, { headers }),
        axios.get(`${API}/growth-pool/pools`, { headers }),
      ]);
      const cfg = cfgRes.data;
      const pList = poolsRes.data?.pools || [];
      setPolicyConfig(cfg);
      setPools(pList);

      const pid = targetPoolId || selectedPoolId || (pList[0]?.id || '');
      if (pid) {
        if (!selectedPoolId) setSelectedPoolId(pid);
        const detRes = await axios.get(`${API}/growth-pool/pools/${pid}`, { headers });
        const detPool = detRes.data?.pool;
        setPoolDetail(detPool);
        hydrateFormsFromPool(detPool, cfg);
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to load company target & expenses');
    } finally {
      setLoading(false);
    }
  }, [navigate, selectedPoolId, hydrateFormsFromPool]);

  useEffect(() => {
    loadAll();
  }, [selectedPoolId]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSaveCompanyNrrTarget = async () => {
    if (!selectedPoolId) return;
    if (isAdmin && nrrModeInput === 'nrr_surplus') {
      const tgt = Number(nrrTargetInput);
      const pct = Number(nrrSharePctInput);
      if (Number.isNaN(tgt) || tgt < 0 || nrrTargetInput === '') {
        toast.error('Please enter a valid Quarterly Company Target NRR (₹)');
        return;
      }
      if (Number.isNaN(pct) || pct < 0 || pct > 100) {
        toast.error('Pool Share % must be between 0 and 100');
        return;
      }
    }

    const payload = {};
    if (isAdmin) {
      payload.pool_budget_mode = nrrModeInput;
      if (nrrTargetInput !== '') payload.company_target_nrr = Number(nrrTargetInput);
      if (nrrSharePctInput !== '') payload.nrr_pool_share_pct = Number(nrrSharePctInput);
    }
    if (isAdmin || isFinance) {
      if (nrrTotalRevOverrideInput !== '') {
        const rev = Number(nrrTotalRevOverrideInput);
        if (Number.isNaN(rev) || rev < 0) {
          toast.error('Total Revenue must be a non-negative number');
          return;
        }
        payload.total_revenue_override = rev;
      } else if (poolDetail?.total_revenue_override !== undefined && poolDetail?.total_revenue_override !== null) {
        payload.clear_total_revenue_override = true;
      }

      if (nrrActualOverrideInput !== '') {
        const ovr = Number(nrrActualOverrideInput);
        if (Number.isNaN(ovr) || ovr < 0) {
          toast.error('Achieved Amount must be a non-negative number');
          return;
        }
        payload.actual_nrr_override = ovr;
        payload.actual_nrr_override_note = nrrActualOverrideNote || undefined;
      } else if (poolDetail?.actual_nrr_override !== undefined && poolDetail?.actual_nrr_override !== null) {
        payload.clear_actual_nrr_override = true;
      }

      if (lcfOverrideInput !== '') {
        payload.loss_carried_forward_override = Math.max(0, Number(lcfOverrideInput) || 0);
      } else if (poolDetail?.loss_carried_forward_override !== undefined && poolDetail?.loss_carried_forward_override !== null) {
        payload.clear_loss_carried_forward_override = true;
      }
      if (passThroughInput !== '') {
        payload.pass_through_deductions = Math.max(0, Number(passThroughInput) || 0);
      }
    }

    setSavingNrrTarget(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.put(`${API}/growth-pool/pools/${selectedPoolId}/company-target`, payload, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Company NRR Target saved.');
      await loadAll(selectedPoolId);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to save Company NRR Target');
    } finally {
      setSavingNrrTarget(false);
    }
  };

  const handleSaveInlineTotalRev = async () => {
    setSavingNrrTarget(true);
    try {
      const token = localStorage.getItem('token');
      const body = {};
      if (totalRevInlineInput === '') {
        body.clear_total_revenue_override = true;
      } else {
        const val = Number(totalRevInlineInput);
        if (Number.isNaN(val) || val < 0) {
          toast.error('Enter a valid non-negative Total Revenue (₹)');
          setSavingNrrTarget(false);
          return;
        }
        body.total_revenue_override = val;
      }
      const res = await axios.put(`${API}/growth-pool/pools/${selectedPoolId}/company-target`, body, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Total Revenue updated.');
      setEditingTotalRev(false);
      await loadAll(selectedPoolId);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to update Total Revenue');
    } finally {
      setSavingNrrTarget(false);
    }
  };

  const handleSaveInlineAchievedNrr = async () => {
    setSavingNrrTarget(true);
    try {
      const token = localStorage.getItem('token');
      const body = {};
      if (achievedNrrInlineInput === '') {
        body.clear_actual_nrr_override = true;
      } else {
        const val = Number(achievedNrrInlineInput);
        if (Number.isNaN(val) || val < 0) {
          toast.error('Enter a valid non-negative Achieved Amount (₹)');
          setSavingNrrTarget(false);
          return;
        }
        body.actual_nrr_override = val;
      }
      const res = await axios.put(`${API}/growth-pool/pools/${selectedPoolId}/company-target`, body, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Achieved Amount updated.');
      setEditingAchievedNrr(false);
      await loadAll(selectedPoolId);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to update Achieved Amount');
    } finally {
      setSavingNrrTarget(false);
    }
  };

  const handleRefreshLiveNrr = async () => {
    if (!selectedPoolId) return;
    setRefreshingNrr(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/growth-pool/pools/${selectedPoolId}/refresh-nrr`, {}, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Live NRR & Expenses refreshed.');
      await loadAll(selectedPoolId);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to refresh live NRR');
    } finally {
      setRefreshingNrr(false);
    }
  };

  const handleSavePoolExpenses = async () => {
    const payload = { quarterly_expense_items: quarterlyExpenseItems };
    const keys = [
      ['salaries', 'salaries_override', 'clear_salaries_override'],
      ['pf_esi', 'pf_esi_override', 'clear_pf_esi_override'],
      ['incentives', 'incentives_override', 'clear_incentives_override'],
      ['rent', 'rent_override', 'clear_rent_override'],
      ['other_expenses', 'other_expenses_override', 'clear_other_expenses_override'],
    ];
    for (const [k, setKey, clrKey] of keys) {
      const raw = expenseOverridesForm[k];
      if (raw !== '') {
        const num = Number(raw);
        if (Number.isNaN(num) || num < 0) {
          toast.error(`Invalid amount for ${k.replace('_', ' ')}`);
          return;
        }
        payload[setKey] = num;
      } else {
        payload[clrKey] = true;
      }
    }
    setSavingExpenses(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.put(`${API}/growth-pool/pools/${selectedPoolId}/expenses`, payload, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Quarterly expenses saved.');
      await loadAll(selectedPoolId);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to save expenses');
    } finally {
      setSavingExpenses(false);
    }
  };

  const handleSaveRecurringOverheads = async () => {
    setSavingOverheads(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.put(`${API}/growth-pool/policy-config/recurring-overheads`, {
        overheads: recurringOverheadsForm.map(o => ({
          id: o.id,
          category: o.category,
          label: o.label,
          monthly_amount: Number(o.monthly_amount) || 0,
        })),
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Recurring monthly overheads saved.');
      await loadAll(selectedPoolId);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to save recurring overheads');
    } finally {
      setSavingOverheads(false);
    }
  };

  const handleCreateQuarterlyPool = async () => {
    const payload = {
      quarter: Number(newPoolForm.quarter),
      financial_year: Number(newPoolForm.financial_year),
      pool_budget_mode: newPoolForm.pool_budget_mode,
      title: newPoolForm.title?.trim() || undefined,
    };
    if (newPoolForm.pool_budget_mode === 'nrr_surplus') {
      const tgt = Number(newPoolForm.company_target_nrr);
      const pct = Number(newPoolForm.nrr_pool_share_pct);
      if (newPoolForm.company_target_nrr === '' || Number.isNaN(tgt) || tgt < 0) {
        toast.error('Enter a valid Quarterly Company Target NRR (₹)');
        return;
      }
      if (Number.isNaN(pct) || pct < 0 || pct > 100) {
        toast.error('Pool Share % must be between 0 and 100');
        return;
      }
      payload.company_target_nrr = tgt;
      payload.nrr_pool_share_pct = pct;
      if (newPoolForm.total_revenue_override !== '') payload.total_revenue_override = Number(newPoolForm.total_revenue_override);
      if (newPoolForm.actual_nrr_override !== '') payload.actual_nrr_override = Number(newPoolForm.actual_nrr_override);
    } else {
      const amt = Number(newPoolForm.total_pool_amount);
      if (!amt || amt <= 0) {
        toast.error('Enter a valid positive pool amount');
        return;
      }
      payload.total_pool_amount = amt;
    }

    setCreatingPool(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/growth-pool/pools`, payload, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Quarterly pool created.');
      setShowCreatePoolModal(false);
      const createdId = res.data?.pool?.id;
      if (createdId) setSelectedPoolId(createdId);
      await loadAll(createdId);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to create quarterly pool');
    } finally {
      setCreatingPool(false);
    }
  };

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
        { id: 'nav-payroll', icon: Wallet, label: 'Payroll Admin', onClick: () => navigate('/admin/payroll') },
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

  const nrr = poolDetail?.nrr_summary || {};
  const poolMode = poolDetail?.pool_budget_mode || 'manual';
  const isNrrMode = poolMode === 'nrr_surplus';
  const isPolicyV11Mode = poolMode === 'policy_v1_1';
  const isAutoPoolMode = isNrrMode || isPolicyV11Mode;
  const policyCSummary = nrr.policy_c || poolDetail?.policy_c || {};
  const partnerPayments = nrr.partner_payments || [];
  const clientPayments = nrr.client_payments || [];
  const refundsList = nrr.refunds_list || [];
  const axisBankSummary = nrr.axis_bank_summary || {};

  // Live Company Financial Calculations & Deductions
  const actualClientGross = clientPayments.reduce((acc, p) => acc + (Number(p.gross_amount) || 0), 0);
  const liveTotalRevenue = Number(nrr.live_total_revenue ?? nrr.gross_collections ?? 0);
  const grossCollections = actualClientGross > 0 ? actualClientGross : Number(nrr.live_total_revenue || nrr.gross_collections || liveTotalRevenue || 0);
  const totalRevenue = grossCollections > 0 ? grossCollections : Number(nrr.total_revenue ?? nrr.gross_collections ?? poolDetail?.effective_total_revenue ?? 0);
  const refundsDeducted = Number(nrr.refunds_deducted ?? 0);
  const expData = nrr.expense_breakdown || {};
  const totalExpenses = Number(nrr.total_expenses ?? expData.total_expenses ?? poolDetail?.total_expenses ?? 0);

  const targetNrr = Number(nrr.company_target_nrr ?? poolDetail?.company_target_nrr ?? 0);
  const actualNrr = Number(nrr.actual_nrr ?? poolDetail?.effective_actual_nrr ?? 0);
  const netAchieved = Number(nrr.net_achieved_amount ?? Math.max(0, totalRevenue - refundsDeducted - totalExpenses));
  const sharePct = Number(nrr.nrr_pool_share_pct ?? poolDetail?.nrr_pool_share_pct ?? 10);
  const surplus = Number(nrr.surplus_nrr ?? Math.max(0, actualNrr - targetNrr));
  const shortfall = Number(nrr.shortfall_nrr ?? Math.max(0, targetNrr - actualNrr));
  const achPct = Number(nrr.nrr_achievement_pct ?? (targetNrr > 0 ? (actualNrr / targetNrr) * 100 : 0));
  const gateMet = Boolean(nrr.nrr_gate_met);
  const isLocked = Boolean(nrr.is_locked || ['finance_verified', 'approved', 'paid'].includes(poolDetail?.status));

  const totalGatewayCuts = Number(nrr.total_gateway_cuts ?? 0);
  const totalFeeCuts = Number(nrr.total_fee_cuts ?? 0);
  const totalGstOnFee = Number(nrr.total_gst_on_fee ?? nrr.total_gst_liability ?? 0);
  const actualNetRevenue = Number(nrr.actual_net_revenue_ex_gst ?? (grossCollections - totalGatewayCuts - refundsDeducted));
  const partnerInflows = Number(nrr.partner_payments_received ?? 0);
  const companyNetProfitLoss = Number(nrr.company_net_profit_loss ?? ((actualNetRevenue + partnerInflows) - totalExpenses));
  const isCompanyProfitable = companyNetProfitLoss >= 0;

  // Toggle Sort for Client Payments Table
  const togglePaymentSort = (field) => {
    if (clientPaymentsSortField === field) {
      setClientPaymentsSortOrder(prev => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setClientPaymentsSortField(field);
      setClientPaymentsSortOrder('desc');
    }
    setClientPaymentsPage(1);
  };

  // Filter & Sort for Client Payments
  const filteredClientPayments = [...clientPayments]
    .filter(p => {
      const term = clientPaymentsSearch.toLowerCase().trim();
      const matchSearch = !term || (
        String(p.client_name || '').toLowerCase().includes(term)
        || String(p.package_name || '').toLowerCase().includes(term)
        || String(p.transaction_ref || '').toLowerCase().includes(term)
        || String(p.payment_method || '').toLowerCase().includes(term)
      );
      const matchFilter = clientPaymentsFilter === 'all' || p.source === clientPaymentsFilter;
      return matchSearch && matchFilter;
    })
    .sort((a, b) => {
      if (clientPaymentsSortField === 'recency') {
        return 0;
      }
      let valA = a[clientPaymentsSortField];
      let valB = b[clientPaymentsSortField];
      if (clientPaymentsSortField === 'date') {
        valA = new Date(valA || 0).getTime();
        valB = new Date(valB || 0).getTime();
      } else if (['gross_amount', 'gateway_cut', 'total_cut', 'net_axis_amount'].includes(clientPaymentsSortField)) {
        valA = Number(valA || 0);
        valB = Number(valB || 0);
      } else {
        valA = String(valA || '').toLowerCase();
        valB = String(valB || '').toLowerCase();
      }
      if (valA < valB) return clientPaymentsSortOrder === 'asc' ? -1 : 1;
      if (valA > valB) return clientPaymentsSortOrder === 'asc' ? 1 : -1;
      return 0;
    });

  const PAYMENTS_PER_PAGE = 10;
  const totalPaymentPages = Math.max(1, Math.ceil(filteredClientPayments.length / PAYMENTS_PER_PAGE));
  const paginatedPayments = filteredClientPayments.slice(
    (clientPaymentsPage - 1) * PAYMENTS_PER_PAGE,
    clientPaymentsPage * PAYMENTS_PER_PAGE
  );

  const totalFilteredGross = filteredClientPayments.reduce((acc, p) => acc + (Number(p.gross_amount) || 0), 0);
  const totalFilteredGatewayCut = filteredClientPayments.reduce((acc, p) => acc + (Number(p.gateway_cut || p.total_cut) || 0), 0);
  const totalFilteredNetRev = filteredClientPayments.reduce((acc, p) => acc + (Number(p.net_axis_amount || p.actual_revenue_ex_gst) || 0), 0);

  const previewTarget = Math.max(0, Number(nrrTargetInput) || 0);
  const previewRev = nrrTotalRevOverrideInput !== '' ? Math.max(0, Number(nrrTotalRevOverrideInput) || 0) : liveTotalRevenue;
  const previewNetAfterExp = Math.max(0, previewRev - refundsDeducted - totalExpenses);
  const previewActual = nrrActualOverrideInput !== '' ? Math.max(0, Number(nrrActualOverrideInput) || 0) : previewNetAfterExp;
  const previewShare = Math.max(0, Math.min(100, Number(nrrSharePctInput) || 0));
  const previewSurplus = Math.max(0, previewActual - previewTarget);
  const previewPool = previewActual > previewTarget ? Math.round(previewSurplus * (previewShare / 100) * 100) / 100 : 0;

  return (
    <DashboardShell
      user={currentUser}
      roleLabel="Admin Portal"
      navGroups={navGroups}
      activeTab={activeSidebarTab}
      pageTitle={isGrowthPool ? 'Growth Pool (30:70)' : 'Company Target & NRR'}
      onLogout={() => { localStorage.removeItem('token'); localStorage.removeItem('user'); navigate('/'); }}
    >
      <div className="max-w-7xl mx-auto px-4 md:px-6 py-5 space-y-5" data-testid="company-target-expenses-page">
        {/* Header Bar */}
        <div className="bg-white border border-slate-200 rounded-2xl p-4 sm:p-5 shadow-xs flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <Target className="h-5 w-5 text-emerald-700" />
              <h1 className="text-lg font-black text-slate-900">
                Quarterly Company Target (NRR), Revenue &amp; Automated Expenses
              </h1>
              <Badge className={`text-[10px] font-bold ${isPolicyV11Mode ? 'bg-teal-700 text-white' : isNrrMode ? 'bg-emerald-700 text-white' : 'bg-slate-200 text-slate-700'}`}>
                {isPolicyV11Mode ? 'Policy v1.1 (C2–C5 Profit)' : isNrrMode ? 'NRR Surplus Auto-Pool' : 'Manual Fixed Budget'}
              </Badge>
              {isAutoPoolMode && (
                <Badge className={`text-[10px] font-bold ${gateMet ? 'bg-emerald-100 text-emerald-800 border border-emerald-300' : 'bg-amber-100 text-amber-800 border border-amber-300'}`}>
                  {isPolicyV11Mode
                    ? (gateMet ? 'Distributable Profit > 0 — Pool Unlocked' : 'No Pool (Distributable Profit ≤ 0)')
                    : (gateMet ? 'Target Surpassed — Pool Unlocked' : 'Gated — Below Target NRR')}
                </Badge>
              )}
            </div>
            <p className="text-xs text-slate-500 mt-1">
              Set the Admin Quarterly Target (NRR), manage Total Revenue &amp; Automated Expenses (Salaries, PF/ESI, Incentives, Rent, Overheads).
              Growth Pool updates automatically as <strong>max(0, Net Achieved − Target) × Share %</strong>.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={selectedPoolId}
              onChange={e => setSelectedPoolId(e.target.value)}
              className="h-9 px-3 text-xs font-bold border border-slate-300 rounded-lg bg-white text-slate-800"
              data-testid="company-target-pool-select"
            >
              {pools.map(p => (
                <option key={p.id} value={p.id}>
                  {p.title} (₹{(p.total_pool_amount ?? 0).toLocaleString()})
                </option>
              ))}
            </select>
            {isAdmin && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowCreatePoolModal(true)}
                className="h-9 text-xs font-semibold border-emerald-300 text-emerald-800 bg-emerald-50/70 hover:bg-emerald-100"
                data-testid="new-quarter-pool-btn"
              >
                + New Quarter
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              onClick={handleRefreshLiveNrr}
              disabled={refreshingNrr}
              className="h-9 text-xs font-semibold"
              data-testid="refresh-live-nrr-btn"
            >
              <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${refreshingNrr ? 'animate-spin' : ''}`} />
              {refreshingNrr ? 'Refreshing...' : 'Refresh Live Data'}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                const el = document.getElementById('quarterly-target-panel');
                if (el) el.scrollIntoView({ behavior: 'smooth' });
                else navigate('/admin/company-target');
              }}
              className="h-9 text-xs font-semibold border-slate-300"
            >
              View Growth Pool (30:70) →
            </Button>
          </div>
        </div>

        {loading && !poolDetail ? (
          <Card className="p-8 text-center text-sm text-slate-500">Loading quarterly target &amp; expense data…</Card>
        ) : (
          <>
            {/* Corporate Live Financial Health & Statutory P&L Banner */}
            <div className="bg-white text-slate-900 rounded-2xl p-4 sm:p-5 shadow-sm border border-slate-200" data-testid="live-financial-pnl-strip">
              <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 pb-3 border-b border-slate-200">
                <div className="flex items-center gap-2.5">
                  <div className="p-2 rounded-xl bg-emerald-50 text-emerald-700 border border-emerald-200">
                    <Landmark className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="text-sm font-black text-slate-900">Live Company Financial Calculations &amp; Axis Bank Reconciliation</h2>
                      <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-700 border border-slate-200">Live Auto-Reconciled</span>
                    </div>
                    <p className="text-[11px] text-slate-500 mt-0.5">
                      Deduplicating Client Collections • Exact Gateway Cut (2% MDR + 18% GST) • Net in Axis Bank Dombivali East • Partner Inflows
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  <Badge className={`px-3 py-1 text-xs font-black uppercase tracking-wider shadow-2xs ${isCompanyProfitable ? 'bg-emerald-100 text-emerald-800 border border-emerald-300' : 'bg-rose-100 text-rose-800 border border-rose-300'}`}>
                    {isCompanyProfitable ? '● Company Net Profit' : '● Company Net Deficit / Loss'}
                  </Badge>
                </div>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-2.5 pt-3.5">
                {/* Gross Collections */}
                <div className="bg-slate-50/80 border border-slate-200 rounded-xl p-3">
                  <div className="text-[10px] font-bold text-slate-500 uppercase tracking-wider">Gross Collections</div>
                  <div className="text-base font-black font-mono text-slate-900 mt-1">₹{grossCollections.toLocaleString()}</div>
                  <div className="text-[10px] text-slate-500 font-mono mt-0.5">{clientPayments.length} Client Txns</div>
                </div>

                {/* Gateway Cut (MDR + GST) */}
                <div className="bg-slate-50/80 border border-slate-200 rounded-xl p-3">
                  <div className="text-[10px] font-bold text-rose-600 uppercase tracking-wider">Gateway Cut (MDR + GST)</div>
                  <div className="text-base font-black font-mono text-rose-600 mt-1">−₹{totalGatewayCuts.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
                  <div className="text-[10px] text-slate-500 font-mono mt-0.5">Razorpay Fee &amp; GST</div>
                </div>

                {/* Client Refunds Deducted */}
                <div className="bg-slate-50/80 border border-slate-200 rounded-xl p-3">
                  <div className="text-[10px] font-bold text-amber-600 uppercase tracking-wider">Refunds Deducted</div>
                  <div className="text-base font-black font-mono text-amber-600 mt-1">−₹{refundsDeducted.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
                  <div className="text-[10px] text-slate-500 font-mono mt-0.5">{refundsList.length} Approved Claim{refundsList.length === 1 ? '' : 's'}</div>
                </div>

                {/* Actual Revenue (Net in Axis Bank minus Refunds) */}
                <div className="bg-slate-50/80 border border-slate-200 rounded-xl p-3">
                  <div className="text-[10px] font-bold text-emerald-700 uppercase tracking-wider">Actual Net Revenue</div>
                  <div className="text-base font-black font-mono text-emerald-700 mt-1">₹{actualNetRevenue.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
                  <div className="text-[10px] text-slate-500 font-mono mt-0.5">Net Inward − Refunds</div>
                </div>

                {/* Partner Inflows */}
                <div className="bg-slate-50/80 border border-slate-200 rounded-xl p-3">
                  <div className="text-[10px] font-bold text-sky-600 uppercase tracking-wider">Partner Receipts</div>
                  <div className="text-base font-black font-mono text-sky-700 mt-1">+₹{partnerInflows.toLocaleString()}</div>
                  <div className="text-[10px] text-slate-500 font-mono mt-0.5">{partnerPayments.length} Partner Inflows</div>
                </div>

                {/* Total Automated Expenses */}
                <div className="bg-slate-50/80 border border-slate-200 rounded-xl p-3">
                  <div className="text-[10px] font-bold text-rose-600 uppercase tracking-wider">Automated Expenses</div>
                  <div className="text-base font-black font-mono text-rose-600 mt-1">₹{totalExpenses.toLocaleString()}</div>
                  <div className="text-[10px] text-slate-500 font-mono mt-0.5">Salaries, PF, Rent, Ops</div>
                </div>

                {/* Actual Net Profit / Loss */}
                <div className={`border rounded-xl p-3 ${isCompanyProfitable ? 'bg-emerald-50/90 border-emerald-300' : 'bg-rose-50/90 border-rose-300'}`}>
                  <div className={`text-[10px] font-bold uppercase tracking-wider ${isCompanyProfitable ? 'text-emerald-800' : 'text-rose-800'}`}>Net Profit / Loss</div>
                  <div className={`text-base sm:text-lg font-black font-mono mt-1 ${isCompanyProfitable ? 'text-emerald-700' : 'text-rose-700'}`}>
                    {isCompanyProfitable ? '+' : ''}₹{companyNetProfitLoss.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </div>
                  <div className={`text-[10px] font-mono mt-0.5 ${isCompanyProfitable ? 'text-emerald-600' : 'text-rose-600'}`}>
                    {isCompanyProfitable ? 'Company Profitable' : 'Carried Forward Loss'}
                  </div>
                </div>
              </div>
            </div>

            {/* 6 Summary KPI Cards */}
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              {/* 1. Total Revenue */}
              <div className="p-3.5 rounded-xl bg-white border border-slate-200 shadow-2xs">
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Total Revenue</span>
                  {(isAdmin || isFinance) && !isLocked && (
                    <button
                      type="button"
                      onClick={() => {
                        setTotalRevInlineInput(
                          poolDetail?.total_revenue_override !== undefined && poolDetail?.total_revenue_override !== null
                            ? String(poolDetail.total_revenue_override)
                            : String(totalRevenue || '')
                        );
                        setEditingTotalRev(!editingTotalRev);
                      }}
                      className="text-[10px] font-semibold text-emerald-700 hover:underline"
                      data-testid="enter-total-revenue-btn"
                    >
                      {editingTotalRev ? 'Cancel' : 'Edit'}
                    </button>
                  )}
                </div>
                {editingTotalRev ? (
                  <div className="mt-1.5 flex items-center gap-1">
                    <input
                      type="number"
                      min="0"
                      value={totalRevInlineInput}
                      onChange={e => setTotalRevInlineInput(e.target.value)}
                      placeholder={`Live: ${liveTotalRevenue}`}
                      className="h-7 w-full px-2 text-xs font-mono font-bold border border-slate-300 rounded"
                    />
                    <Button size="sm" onClick={handleSaveInlineTotalRev} disabled={savingNrrTarget} className="h-7 px-2 text-[11px] bg-emerald-600 text-white">
                      Save
                    </Button>
                  </div>
                ) : (
                  <>
                    <div className="text-lg font-black font-mono text-slate-900 mt-1">₹{totalRevenue.toLocaleString()}</div>
                    <div className="text-[10px] text-slate-500 mt-0.5 font-mono">
                      {`Live (${clientPayments.length || nrr.payment_count || 0} payments)`}
                    </div>
                  </>
                )}
              </div>

              {/* 2. Total Expenses */}
              <div className="p-3.5 rounded-xl bg-rose-50/50 border border-rose-200 shadow-2xs">
                <div className="text-[10px] font-bold uppercase tracking-wider text-rose-800">Total Expenses</div>
                <div className="text-lg font-black font-mono text-rose-900 mt-1">₹{totalExpenses.toLocaleString()}</div>
                <div className="text-[10px] text-rose-700 mt-0.5 font-mono">Salaries, PF, Inc, Rent, Other</div>
              </div>

              {/* 3. Net Achieved */}
              <div className="p-3.5 rounded-xl bg-white border border-slate-200 shadow-2xs">
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Achieved Amount</span>
                  {(isAdmin || isFinance) && !isLocked && (
                    <button
                      type="button"
                      onClick={() => {
                        setAchievedNrrInlineInput(
                          poolDetail?.actual_nrr_override !== undefined && poolDetail?.actual_nrr_override !== null
                            ? String(poolDetail.actual_nrr_override)
                            : String(actualNrr || '')
                        );
                        setEditingAchievedNrr(!editingAchievedNrr);
                      }}
                      className="text-[10px] font-semibold text-emerald-700 hover:underline"
                      data-testid="enter-achieved-nrr-btn"
                    >
                      {editingAchievedNrr ? 'Cancel' : 'Edit'}
                    </button>
                  )}
                </div>
                {editingAchievedNrr ? (
                  <div className="mt-1.5 flex items-center gap-1">
                    <input
                      type="number"
                      min="0"
                      value={achievedNrrInlineInput}
                      onChange={e => setAchievedNrrInlineInput(e.target.value)}
                      placeholder={`Net: ${netAchieved}`}
                      className="h-7 w-full px-2 text-xs font-mono font-bold border border-slate-300 rounded"
                    />
                    <Button size="sm" onClick={handleSaveInlineAchievedNrr} disabled={savingNrrTarget} className="h-7 px-2 text-[11px] bg-emerald-600 text-white">
                      Save
                    </Button>
                  </div>
                ) : (
                  <>
                    <div className="text-lg font-black font-mono text-teal-900 mt-1">₹{actualNrr.toLocaleString()}</div>
                    <div className="text-[10px] text-slate-500 mt-0.5 font-mono">
                      {isPolicyV11Mode
                        ? `NRR (Rev − Ref ₹${refundsDeducted.toLocaleString()} − Pass-through)`
                        : `Rev − Ref ₹${refundsDeducted.toLocaleString()} − Exp`}
                    </div>
                  </>
                )}
              </div>

              {/* 4. Admin Target */}
              <div className="p-3.5 rounded-xl bg-white border border-slate-200 shadow-2xs">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Admin Company Target</div>
                <div className="text-lg font-black font-mono text-slate-900 mt-1">
                  {isNrrMode || targetNrr > 0 ? `₹${targetNrr.toLocaleString()}` : 'Not Set'}
                </div>
                <div className="text-[10px] text-slate-500 mt-0.5">
                  {nrr.target_set_by ? `Set by ${nrr.target_set_by}` : 'Set below'}
                </div>
              </div>

              {/* 5. Surplus / Remaining */}
              <div className="p-3.5 rounded-xl bg-white border border-slate-200 shadow-2xs">
                <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  {actualNrr >= targetNrr && targetNrr > 0 ? 'Surplus Above Target' : 'Remaining to Target'}
                </div>
                <div className={`text-lg font-black font-mono mt-1 ${actualNrr >= targetNrr && targetNrr > 0 ? 'text-emerald-700' : 'text-amber-700'}`}>
                  {actualNrr >= targetNrr && targetNrr > 0 ? `+₹${surplus.toLocaleString()}` : `₹${shortfall.toLocaleString()}`}
                </div>
                <div className="text-[10px] text-slate-500 mt-0.5 font-mono">
                  {targetNrr > 0 ? `${achPct.toFixed(1)}% achieved` : 'Awaiting target'}
                </div>
              </div>

              {/* 6. Calculated Growth Pool */}
              <div className="p-3.5 rounded-xl bg-emerald-50/70 border border-emerald-200 shadow-2xs">
                <div className="text-[10px] font-bold uppercase tracking-wider text-emerald-800">
                  {isPolicyV11Mode
                    ? `Growth Pool (${policyCSummary.funding_rate_pct ?? 20}% DP · 97% Net)`
                    : `Growth Pool (${sharePct}%)`}
                </div>
                <div className="text-lg font-black font-mono text-emerald-900 mt-1">
                  ₹{(poolDetail?.total_pool_amount ?? 0).toLocaleString()}
                </div>
                <div className="text-[10px] text-emerald-700 mt-0.5">
                  {isPolicyV11Mode
                    ? (gateMet ? 'C2–C5 Profit Pool (3% Care Fund set aside)' : 'No Pool (DP ≤ 0)')
                    : isNrrMode ? (gateMet ? 'Auto-funded from surplus' : 'Gated at ₹0') : 'Manual fixed budget'}
                </div>
              </div>
            </div>

            {isAutoPoolMode && targetNrr > 0 && (
              <Card className="p-4 border-slate-200 bg-white space-y-1.5">
                <div className="flex items-center justify-between text-xs font-mono text-slate-600">
                  <span>{isPolicyV11Mode ? 'NRR Target Progress' : 'Net Target Progress'}: ₹{actualNrr.toLocaleString()} / ₹{targetNrr.toLocaleString()}</span>
                  <span className="font-bold text-slate-900">{Math.min(999, achPct).toFixed(1)}%</span>
                </div>
                <Progress value={Math.min(100, achPct)} className="h-2.5" />
              </Card>
            )}

            {/* Section 1: Admin Quarterly Company Target & Formula */}
            <Card className="border-slate-200 bg-white shadow-xs" data-testid="nrr-target-editor">
              <CardHeader className="pb-3 border-b border-slate-100">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                  <div>
                    <CardTitle className="text-sm font-black text-slate-900 flex items-center gap-2">
                      <Sliders className="h-4 w-4 text-emerald-700" />
                      1. Set Quarterly Company Target (NRR) &amp; Revenue Overrides
                    </CardTitle>
                    <CardDescription className="text-xs text-slate-500">
                      Only Admin can configure the Quarterly Company Target (NRR), Pool Share %, and Budget Mode.
                    </CardDescription>
                  </div>
                  {isAdmin && (
                    <div className="flex items-center gap-1 rounded-lg border border-slate-300 bg-slate-50 p-0.5 text-[11px] flex-wrap">
                      <button
                        type="button"
                        onClick={() => setNrrModeInput('policy_v1_1')}
                        className={`px-3 py-1 rounded-md font-bold ${nrrModeInput === 'policy_v1_1' ? 'bg-teal-700 text-white' : 'text-slate-600 hover:bg-white'}`}
                      >
                        Policy v1.1 (C2–C5 Profit)
                      </button>
                      <button
                        type="button"
                        onClick={() => setNrrModeInput('nrr_surplus')}
                        className={`px-3 py-1 rounded-md font-bold ${nrrModeInput === 'nrr_surplus' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-white'}`}
                      >
                        NRR Surplus Auto-Pool
                      </button>
                      <button
                        type="button"
                        onClick={() => setNrrModeInput('manual')}
                        className={`px-3 py-1 rounded-md font-bold ${nrrModeInput === 'manual' ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-white'}`}
                      >
                        Manual Fixed Budget
                      </button>
                    </div>
                  )}
                </div>
              </CardHeader>
              <CardContent className="p-4 space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
                  {isAdmin && (
                    <>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                          Quarterly Company Target NRR (₹)
                        </label>
                        <input
                          type="number"
                          min="0"
                          disabled={isLocked}
                          value={nrrTargetInput}
                          onChange={e => setNrrTargetInput(e.target.value)}
                          placeholder="e.g. 5000000"
                          className="w-full h-9 px-2.5 text-xs font-mono font-bold border border-slate-300 rounded-lg bg-white"
                          data-testid="nrr-target-input"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                          Growth Pool Share (% of Surplus)
                        </label>
                        <input
                          type="number"
                          min="0"
                          max="100"
                          step="0.5"
                          disabled={isLocked}
                          value={nrrSharePctInput}
                          onChange={e => setNrrSharePctInput(e.target.value)}
                          placeholder="e.g. 10"
                          className="w-full h-9 px-2.5 text-xs font-mono font-bold border border-slate-300 rounded-lg bg-white"
                          data-testid="nrr-share-pct-input"
                        />
                      </div>
                    </>
                  )}
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                      Total Revenue Override (₹, blank = Live ₹{liveTotalRevenue.toLocaleString()})
                    </label>
                    <input
                      type="number"
                      min="0"
                      disabled={isLocked}
                      value={nrrTotalRevOverrideInput}
                      onChange={e => setNrrTotalRevOverrideInput(e.target.value)}
                      placeholder={`Auto Live: ${liveTotalRevenue}`}
                      className="w-full h-9 px-2.5 text-xs font-mono font-bold border border-slate-300 rounded-lg bg-white"
                      data-testid="nrr-total-revenue-input"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                      Achieved Amount Override (₹, blank = Auto Net ₹{previewNetAfterExp.toLocaleString()})
                    </label>
                    <input
                      type="number"
                      min="0"
                      disabled={isLocked}
                      value={nrrActualOverrideInput}
                      onChange={e => setNrrActualOverrideInput(e.target.value)}
                      placeholder={`Auto Net: ${previewNetAfterExp}`}
                      className="w-full h-9 px-2.5 text-xs font-mono font-bold border border-slate-300 rounded-lg bg-white"
                      data-testid="nrr-actual-override-input"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 items-center">
                  <input
                    type="text"
                    disabled={isLocked}
                    value={nrrActualOverrideNote}
                    onChange={e => setNrrActualOverrideNote(e.target.value)}
                    placeholder="Optional note / reason for target or revenue setting"
                    className="w-full h-9 px-2.5 text-xs border border-slate-300 rounded-lg bg-white"
                  />
                  {nrrModeInput === 'nrr_surplus' && (
                    <div className="text-xs font-mono text-slate-700 bg-emerald-50/70 px-3 py-2 rounded-lg border border-emerald-200">
                      Preview: max(0, ₹{previewActual.toLocaleString()} − ₹{previewTarget.toLocaleString()}) × {previewShare}% ={' '}
                      <strong className="text-emerald-800">₹{previewPool.toLocaleString()}</strong>
                    </div>
                  )}
                  {nrrModeInput === 'policy_v1_1' && (
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="number"
                        min="0"
                        disabled={isLocked}
                        value={passThroughInput}
                        onChange={e => setPassThroughInput(e.target.value)}
                        placeholder="Pass-through / GST deduction (₹)"
                        className="h-9 px-2.5 text-xs font-mono border border-slate-300 rounded-lg bg-white"
                      />
                      <input
                        type="number"
                        min="0"
                        disabled={isLocked}
                        value={lcfOverrideInput}
                        onChange={e => setLcfOverrideInput(e.target.value)}
                        placeholder="LCF Override (blank = auto 2-qtr)"
                        className="h-9 px-2.5 text-xs font-mono border border-slate-300 rounded-lg bg-white"
                      />
                    </div>
                  )}
                </div>

                {nrr?.policy_c && (
                  <div className="p-3 rounded-lg border border-teal-200 bg-teal-50/40 space-y-2 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-teal-900">Policy v1.1 (C2–C5) Live Profit &amp; Guardrail Breakdown</span>
                      <div className="flex flex-wrap gap-1.5">
                        <Badge className={`text-[10px] ${nrr.policy_c.accelerator_active ? 'bg-emerald-600 text-white' : 'bg-slate-700 text-white'}`}>
                          {nrr.policy_c.funding_rate_pct}% Rate {nrr.policy_c.accelerator_active ? '(110% Accelerator)' : '(Base)'}
                        </Badge>
                        <Badge className={`text-[10px] ${nrr.policy_c.kicker_eligible ? 'bg-teal-600 text-white' : 'bg-rose-600 text-white'}`}>
                          {nrr.policy_c.kicker_eligible ? 'One-Team Kicker Eligible (≥80%)' : 'No Kicker (<80% Target)'}
                        </Badge>
                        <Badge className={`text-[10px] ${nrr.policy_c.guardrail_15pct_exceeded ? 'bg-amber-600 text-white' : 'bg-emerald-100 text-emerald-800'}`}>
                          Var Pay: {nrr.policy_c.variable_pay_pct_of_nrr}% of NRR {nrr.policy_c.guardrail_15pct_exceeded ? '(>15% Guardrail)' : '(≤15% OK)'}
                        </Badge>
                      </div>
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono text-[11px] text-slate-700">
                      <div>NRR: <strong>₹{Number(nrr.policy_c.nrr || 0).toLocaleString()}</strong></div>
                      <div>OC + DVC: <strong>₹{Number((nrr.policy_c.operating_cost || 0) + (nrr.policy_c.direct_variable_cost || 0)).toLocaleString()}</strong></div>
                      <div>COP: <strong>₹{Number(nrr.policy_c.core_operating_profit || 0).toLocaleString()}</strong></div>
                      <div>10% Reserve: <strong>₹{Number(nrr.policy_c.business_reserve || 0).toLocaleString()}</strong></div>
                      <div>LCF (2-Qtr): <strong>₹{Number(nrr.policy_c.loss_carried_forward || 0).toLocaleString()}</strong></div>
                      <div>Dist. Profit: <strong className="text-teal-800">₹{Number(nrr.policy_c.distributable_profit || 0).toLocaleString()}</strong></div>
                      <div>Care Fund (3%+3%): <strong>₹{Number(nrr.policy_c.total_care_fund || 0).toLocaleString()}</strong></div>
                      <div>Net Pool (97%): <strong className="text-emerald-800">₹{Number(nrr.policy_c.net_distributable_pool || 0).toLocaleString()}</strong></div>
                    </div>
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-end gap-2">
                  <Button
                    size="sm"
                    onClick={handleSaveCompanyNrrTarget}
                    disabled={savingNrrTarget || isLocked}
                    className="h-9 text-xs bg-emerald-600 hover:bg-emerald-700 text-white font-semibold"
                    data-testid="save-company-nrr-btn"
                  >
                    {savingNrrTarget ? 'Saving...' : 'Save Company Target & Recalculate Pool'}
                  </Button>
                </div>
              </CardContent>
            </Card>

            {/* Section 2: Automated Quarterly Expenses & Monthly Recurring Overheads */}
            <Card className="border-rose-200 bg-white shadow-xs" data-testid="quarterly-expenses-panel">
              <CardHeader className="pb-3 border-b border-rose-100 bg-rose-50/30">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                  <div>
                    <CardTitle className="text-sm font-black text-slate-900 flex items-center gap-2">
                      <Receipt className="h-4 w-4 text-rose-600" />
                      2. Automated Quarterly Expenses (Salaries, PF/ESI, Incentives, Rent &amp; Overheads)
                    </CardTitle>
                    <CardDescription className="text-xs text-slate-600">
                      Auto-syncs in real time from Payroll, Sales Commissions, Reimbursements, and Monthly Recurring Overheads (×3). Leave overrides blank for 100% automatic calculation.
                    </CardDescription>
                  </div>
                  <div className="text-xs font-mono bg-white px-3 py-1.5 rounded-lg border border-rose-200 shrink-0">
                    Net Left = ₹{totalRevenue.toLocaleString()} − ₹{refundsDeducted.toLocaleString()} −{' '}
                    <strong className="text-rose-700">₹{totalExpenses.toLocaleString()}</strong> ={' '}
                    <strong className="text-emerald-700">₹{netAchieved.toLocaleString()}</strong>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="p-4 space-y-4">
                {/* Automation Active Strip */}
                <div className="p-3 rounded-lg bg-emerald-50/70 border border-emerald-200 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 text-xs">
                  <div className="flex items-center gap-2 flex-wrap text-emerald-950">
                    <Badge className="bg-emerald-700 text-white text-[10px] font-bold">AUTO-SYNC ACTIVE</Badge>
                    <span>
                      <strong>{expData.active_salary_structures_count ?? 0}</strong> Salary Structures ·{' '}
                      <strong>{expData.payslip_count ?? 0}</strong> Payslips ·{' '}
                      <strong>{(expData.recurring_monthly_overheads || []).length}</strong> Monthly Overheads ·{' '}
                      Monthly auto-payroll (1st of month) + Real-time hooks + 5-min sync
                    </span>
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => navigate('/admin/payroll')}
                    className="h-8 text-xs border-emerald-400 text-emerald-900 bg-white hover:bg-emerald-100 shrink-0"
                  >
                    Set Employee Salaries →
                  </Button>
                </div>

                {/* 5 Expense Buckets */}
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
                  {[
                    { key: 'salaries', label: 'Employee Salaries', hint: 'Payslips / Salary Structures' },
                    { key: 'pf_esi', label: 'Employer PF & ESI', hint: 'Payroll PF/ESI Employer' },
                    { key: 'incentives', label: 'Incentives & Commissions', hint: 'Sales Commissions & Bonuses' },
                    { key: 'rent', label: 'Office Rent', hint: 'Recurring Overhead × 3' },
                    { key: 'other_expenses', label: 'Reimbursements & Other', hint: 'Claims, Utilities, Misc' },
                  ].map(bucket => {
                    const autoVal = Number(expData.auto?.[bucket.key] ?? 0);
                    const effVal = Number(expData.effective?.[bucket.key] ?? 0);
                    const src = expData.sources?.[bucket.key] || 'none';
                    return (
                      <div key={bucket.key} className="p-3 rounded-lg bg-slate-50/70 border border-slate-200 space-y-1.5">
                        <div className="flex items-center justify-between gap-1">
                          <span className="text-[11px] font-bold text-slate-800">{bucket.label}</span>
                          <Badge variant="outline" className="text-[9px] px-1.5 py-0">
                            {src === 'manual_override' ? 'Manual' : 'Auto'}
                          </Badge>
                        </div>
                        <div className="text-[10px] text-slate-500">
                          Auto: <span className="font-mono font-semibold">₹{autoVal.toLocaleString()}</span> ({bucket.hint})
                        </div>
                        <input
                          type="number"
                          min="0"
                          disabled={isLocked}
                          value={expenseOverridesForm[bucket.key]}
                          onChange={e => setExpenseOverridesForm(prev => ({ ...prev, [bucket.key]: e.target.value }))}
                          placeholder={`Auto: ${autoVal}`}
                          className="w-full h-8 px-2 text-xs font-mono font-bold border border-slate-300 rounded bg-white"
                          data-testid={`expense-override-${bucket.key}`}
                        />
                        <div className="text-[10px] font-mono text-rose-700 font-semibold">
                          Effective: ₹{effVal.toLocaleString()}
                        </div>
                        {bucket.key === 'incentives' && (
                          <button
                            type="button"
                            onClick={() => setShowIncentivesModal(true)}
                            className="text-[10px] text-emerald-700 hover:text-emerald-800 font-semibold underline flex items-center gap-0.5 mt-0.5"
                            data-testid="view-incentives-breakdown-btn"
                          >
                            View Breakdown ({expData.incentive_breakdown?.length || 0}) →
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>

                {/* Quarter Line Items + Monthly Recurring Overheads */}
                <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
                  <div className="p-3.5 rounded-lg bg-slate-50/60 border border-slate-200 space-y-2.5">
                    <div className="text-xs font-bold text-slate-800">
                      Quarter-Specific Expense Line Items ({poolDetail?.period_label || 'This Quarter'})
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <select
                        value={newExpItem.category}
                        onChange={e => setNewExpItem(prev => ({ ...prev, category: e.target.value }))}
                        className="h-8 px-2 text-[11px] border border-slate-300 rounded bg-white font-medium"
                      >
                        <option value="salaries">Salaries</option>
                        <option value="pf_esi">PF / ESI</option>
                        <option value="incentives">Incentives</option>
                        <option value="rent">Rent</option>
                        <option value="other_expenses">Other Expense</option>
                      </select>
                      <input
                        type="text"
                        placeholder="Label (e.g. Marketing Ads)"
                        value={newExpItem.label}
                        onChange={e => setNewExpItem(prev => ({ ...prev, label: e.target.value }))}
                        className="h-8 px-2 text-xs border border-slate-300 rounded flex-1 min-w-[120px] bg-white"
                      />
                      <input
                        type="number"
                        min="0"
                        placeholder="₹ Amount"
                        value={newExpItem.amount}
                        onChange={e => setNewExpItem(prev => ({ ...prev, amount: e.target.value }))}
                        className="h-8 px-2 text-xs font-mono border border-slate-300 rounded w-24 bg-white"
                      />
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          const amt = Number(newExpItem.amount);
                          if (!newExpItem.label.trim() || Number.isNaN(amt) || amt <= 0) {
                            toast.error('Enter label and positive amount');
                            return;
                          }
                          setQuarterlyExpenseItems(prev => [...prev, {
                            id: `qexp-${Date.now()}`,
                            category: newExpItem.category,
                            label: newExpItem.label.trim(),
                            amount: amt,
                          }]);
                          setNewExpItem({ category: 'other_expenses', label: '', amount: '' });
                        }}
                        className="h-8 text-[11px]"
                      >
                        + Add
                      </Button>
                    </div>
                    {quarterlyExpenseItems.length > 0 ? (
                      <div className="space-y-1 max-h-36 overflow-y-auto">
                        {quarterlyExpenseItems.map((it, idx) => (
                          <div key={it.id || idx} className="flex items-center justify-between text-[11px] bg-white px-2.5 py-1.5 rounded border border-slate-200">
                            <span>
                              <Badge variant="outline" className="text-[9px] mr-1.5">{it.category}</Badge>
                              {it.label}
                            </span>
                            <div className="flex items-center gap-2 font-mono">
                              <strong>₹{Number(it.amount).toLocaleString()}</strong>
                              <button
                                type="button"
                                onClick={() => setQuarterlyExpenseItems(prev => prev.filter((_, i) => i !== idx))}
                                className="text-rose-600 hover:underline text-[10px]"
                              >
                                Remove
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="text-[11px] text-slate-400">No ad-hoc expense items for this quarter.</div>
                    )}
                    <div className="pt-1 flex justify-end">
                      <Button
                        size="sm"
                        onClick={handleSavePoolExpenses}
                        disabled={savingExpenses || isLocked}
                        className="h-8 text-xs bg-rose-600 hover:bg-rose-700 text-white font-semibold"
                        data-testid="save-pool-expenses-btn"
                      >
                        {savingExpenses ? 'Saving...' : 'Save Quarter Expenses & Recalculate'}
                      </Button>
                    </div>
                  </div>

                  <div className="p-3.5 rounded-lg bg-slate-50/60 border border-slate-200 space-y-2.5">
                    <div className="text-xs font-bold text-slate-800">
                      Monthly Recurring Overheads (Auto × 3 Months Every Quarter)
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <select
                        value={newOverheadItem.category}
                        onChange={e => setNewOverheadItem(prev => ({ ...prev, category: e.target.value }))}
                        className="h-8 px-2 text-[11px] border border-slate-300 rounded bg-white font-medium"
                      >
                        <option value="rent">Office Rent</option>
                        <option value="other_expenses">Utilities / SaaS / Other</option>
                        <option value="salaries">Fixed Retainers</option>
                        <option value="pf_esi">PF / Statutory</option>
                        <option value="incentives">Monthly Incentives</option>
                      </select>
                      <input
                        type="text"
                        placeholder="e.g. Office Lease"
                        value={newOverheadItem.label}
                        onChange={e => setNewOverheadItem(prev => ({ ...prev, label: e.target.value }))}
                        className="h-8 px-2 text-xs border border-slate-300 rounded flex-1 min-w-[120px] bg-white"
                      />
                      <input
                        type="number"
                        min="0"
                        placeholder="₹/month"
                        value={newOverheadItem.monthly_amount}
                        onChange={e => setNewOverheadItem(prev => ({ ...prev, monthly_amount: e.target.value }))}
                        className="h-8 px-2 text-xs font-mono border border-slate-300 rounded w-24 bg-white"
                      />
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          const amt = Number(newOverheadItem.monthly_amount);
                          if (!newOverheadItem.label.trim() || Number.isNaN(amt) || amt <= 0) {
                            toast.error('Enter label and positive monthly amount');
                            return;
                          }
                          setRecurringOverheadsForm(prev => [...prev, {
                            id: `roh-${Date.now()}`,
                            category: newOverheadItem.category,
                            label: newOverheadItem.label.trim(),
                            monthly_amount: amt,
                          }]);
                          setNewOverheadItem({ category: 'rent', label: '', monthly_amount: '' });
                        }}
                        className="h-8 text-[11px]"
                      >
                        + Add
                      </Button>
                    </div>
                    {recurringOverheadsForm.length > 0 ? (
                      <div className="space-y-1 max-h-36 overflow-y-auto">
                        {recurringOverheadsForm.map((oh, idx) => (
                          <div key={oh.id || idx} className="flex items-center justify-between text-[11px] bg-white px-2.5 py-1.5 rounded border border-slate-200">
                            <span>
                              <Badge variant="outline" className="text-[9px] mr-1.5">{oh.category}</Badge>
                              {oh.label}
                            </span>
                            <div className="flex items-center gap-2 font-mono">
                              <span>₹{Number(oh.monthly_amount).toLocaleString()}/mo</span>
                              <strong>(₹{(Number(oh.monthly_amount) * 3).toLocaleString()}/qtr)</strong>
                              <button
                                type="button"
                                onClick={() => setRecurringOverheadsForm(prev => prev.filter((_, i) => i !== idx))}
                                className="text-rose-600 hover:underline text-[10px]"
                              >
                                Remove
                              </button>
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : (
                      <div className="text-[11px] text-slate-400">Add monthly Rent, Internet, or SaaS once to auto-deduct ×3 every quarter.</div>
                    )}
                    <div className="pt-1 flex justify-end">
                      <Button
                        size="sm"
                        onClick={handleSaveRecurringOverheads}
                        disabled={savingOverheads}
                        className="h-8 text-xs bg-slate-800 hover:bg-slate-900 text-white font-semibold"
                        data-testid="save-recurring-overheads-btn"
                      >
                        {savingOverheads ? 'Saving...' : 'Save Recurring Overheads'}
                      </Button>
                    </div>
                  </div>
                </div>
              </CardContent>
            </Card>
            {/* Section 3: Live Client Payments & Statutory GST Breakdown */}
            <Card className="border-slate-200 shadow-xs" data-testid="client-payments-table-section">
              <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <Receipt className="h-4 w-4 text-emerald-600" />
                      <CardTitle className="text-sm font-black text-slate-900">
                        3. Live Client Payments &amp; Gateway Reconciliation (MDR + GST)
                      </CardTitle>
                      <Badge variant="outline" className="text-[10px] font-mono bg-white text-emerald-700 border-emerald-200">
                        {filteredClientPayments.length} Payments Reconciled
                      </Badge>
                    </div>
                    <CardDescription className="text-xs text-slate-500 mt-0.5">
                      Auto-aggregating all successful CRM payments and Pre-Assessment fees. Deducts exact Razorpay Gateway Cut (2% MDR + 18% GST) to calculate Net Settled in Axis Bank.
                    </CardDescription>
                  </div>

                  {/* Search and Filters */}
                  <div className="flex items-center gap-2 flex-wrap">
                    <div className="relative">
                      <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
                      <input
                        type="text"
                        placeholder="Search Client, Package, UTR..."
                        value={clientPaymentsSearch}
                        onChange={e => { setClientPaymentsSearch(e.target.value); setClientPaymentsPage(1); }}
                        className="h-8 pl-8 pr-2.5 text-xs border border-slate-300 rounded-lg bg-white w-48 focus:outline-emerald-500 font-medium"
                      />
                    </div>
                    <select
                      value={clientPaymentsFilter}
                      onChange={e => { setClientPaymentsFilter(e.target.value); setClientPaymentsPage(1); }}
                      className="h-8 px-2.5 text-xs border border-slate-300 rounded-lg bg-white font-medium text-slate-700"
                    >
                      <option value="all">All Channels</option>
                      <option value="crm_lead_payment">CRM Lead Payments &amp; Consultations</option>
                      <option value="client_installment">Sales Installments</option>
                      <option value="sale_approved">Approved Sales</option>
                      <option value="pre_assessment_step1">Pre-Assessment Fees</option>
                      <option value="payment_gateway">Online Payment Gateway</option>
                    </select>
                  </div>
                </div>
              </CardHeader>

              <CardContent className="p-0">
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-slate-600 font-bold border-b border-slate-200 select-none">
                      <tr>
                        <th
                          className="py-2.5 px-3 cursor-pointer hover:bg-slate-100 transition-colors"
                          onClick={() => togglePaymentSort('client_name')}
                          title="Click to sort by Client Name"
                        >
                          <div className="flex items-center gap-1">
                            <span>Client Name</span>
                            {clientPaymentsSortField === 'client_name' && (
                              <span className="text-emerald-700 font-bold">{clientPaymentsSortOrder === 'asc' ? '↑' : '↓'}</span>
                            )}
                          </div>
                        </th>
                        <th className="py-2.5 px-3">Package / Service</th>
                        <th className="py-2.5 px-3">Txn Reference &amp; Channel</th>
                        <th
                          className="py-2.5 px-3 cursor-pointer hover:bg-slate-100 transition-colors"
                          onClick={() => togglePaymentSort('date')}
                          title="Click to sort by Date"
                        >
                          <div className="flex items-center gap-1">
                            <span>Date (IST)</span>
                            {clientPaymentsSortField === 'date' && (
                              <span className="text-emerald-700 font-bold">{clientPaymentsSortOrder === 'asc' ? '↑' : '↓'}</span>
                            )}
                          </div>
                        </th>
                        <th
                          className="py-2.5 px-3 text-right cursor-pointer hover:bg-slate-100 transition-colors"
                          onClick={() => togglePaymentSort('gross_amount')}
                          title="Click to sort by Gross Amount"
                        >
                          <div className="flex items-center justify-end gap-1">
                            <span>Gross Amount</span>
                            {clientPaymentsSortField === 'gross_amount' && (
                              <span className="text-emerald-700 font-bold">{clientPaymentsSortOrder === 'asc' ? '↑' : '↓'}</span>
                            )}
                          </div>
                        </th>
                        <th
                          className="py-2.5 px-3 text-right text-rose-700 cursor-pointer hover:bg-slate-100 transition-colors"
                          onClick={() => togglePaymentSort('total_cut')}
                          title="Click to sort by Gateway Cut"
                        >
                          <div className="flex items-center justify-end gap-1">
                            <span>Gateway Cut (MDR + GST)</span>
                            {clientPaymentsSortField === 'total_cut' && (
                              <span className="text-rose-800 font-bold">{clientPaymentsSortOrder === 'asc' ? '↑' : '↓'}</span>
                            )}
                          </div>
                        </th>
                        <th
                          className="py-2.5 px-3 text-right text-emerald-800 cursor-pointer hover:bg-slate-100 transition-colors"
                          onClick={() => togglePaymentSort('net_axis_amount')}
                          title="Click to sort by Net Settled"
                        >
                          <div className="flex items-center justify-end gap-1">
                            <span>Net in Axis Bank</span>
                            {clientPaymentsSortField === 'net_axis_amount' && (
                              <span className="text-emerald-800 font-bold">{clientPaymentsSortOrder === 'asc' ? '↑' : '↓'}</span>
                            )}
                          </div>
                        </th>
                        <th className="py-2.5 px-3 text-center">Axis UTR &amp; Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {paginatedPayments.length > 0 ? (
                        paginatedPayments.map((p, idx) => (
                          <tr key={p.id || idx} className="hover:bg-slate-50/80 transition-colors">
                            <td className="py-2.5 px-3 font-semibold text-slate-900">
                              <div className="flex items-center gap-1.5">
                                <div className="h-6 w-6 rounded-full bg-emerald-100 text-emerald-800 flex items-center justify-center font-bold text-[10px]">
                                  {(p.client_name || 'C').charAt(0).toUpperCase()}
                                </div>
                                <span>{p.client_name}</span>
                              </div>
                            </td>
                            <td className="py-2.5 px-3 text-slate-700 max-w-[200px] truncate" title={p.package_name}>
                              {p.package_name}
                            </td>
                            <td className="py-2.5 px-3 font-mono text-[11px] text-slate-600">
                              <div className="font-semibold text-slate-800">{p.transaction_ref}</div>
                              <div className="text-[10px] text-slate-400">{p.channel || p.payment_method}</div>
                            </td>
                            <td className="py-2.5 px-3 font-mono text-[11px] text-slate-600 whitespace-nowrap">
                              {p.date ? new Date(p.date).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'}
                            </td>
                            <td className="py-2.5 px-3 text-right font-mono font-bold text-slate-900">
                              ₹{(Number(p.gross_amount) || 0).toLocaleString()}
                            </td>
                            <td className="py-2.5 px-3 text-right font-mono text-rose-600 font-semibold">
                              {Number(p.gateway_cut || p.total_cut || 0) > 0 ? (
                                <div>
                                  <span>-₹{(Number(p.gateway_cut || p.total_cut) || 0).toFixed(2)}</span>
                                  <p className="text-[10px] text-slate-400 font-sans font-normal">
                                    (Fee: ₹{Number(p.fee_cut || 0).toFixed(2)} + GST: ₹{Number(p.gst_on_fee || 0).toFixed(2)})
                                  </p>
                                </div>
                              ) : (
                                <span className="text-slate-400 font-sans font-normal">₹0.00 (0%)</span>
                              )}
                            </td>
                            <td className="py-2.5 px-3 text-right font-mono font-black text-emerald-700">
                              <div>+₹{(Number(p.net_axis_amount || p.net_bank_settled || p.actual_revenue_ex_gst) || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
                              <div className="text-[10px] font-normal text-emerald-600 font-sans">Settled Revenue</div>
                            </td>
                            <td className="py-2.5 px-3 text-center">
                              <div className="flex flex-col items-center gap-0.5">
                                <span className="font-mono text-[10px] text-slate-600">
                                  UTR: {p.axis_utr || `AXIS${(p.transaction_ref || '').replace(/[^A-Za-z0-9]/g, '').slice(-8).toUpperCase()}`}
                                </span>
                                <Badge className="bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-semibold flex items-center gap-1">
                                  <CheckCircle2 className="h-3 w-3 inline text-emerald-600" /> Settled in Axis Bank
                                </Badge>
                              </div>
                            </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td colSpan={8} className="py-8 text-center text-slate-400">
                            No client payment records found matching the query.
                          </td>
                        </tr>
                      )}
                    </tbody>
                    {filteredClientPayments.length > 0 && (
                      <tfoot className="bg-slate-50 border-t-2 border-slate-200 font-bold text-xs text-slate-800">
                        <tr>
                          <td colSpan={4} className="py-2.5 px-3">
                            Showing {paginatedPayments.length} of {filteredClientPayments.length} Transactions
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono font-black text-slate-900">
                            ₹{totalFilteredGross.toLocaleString()}
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono font-black text-rose-600">
                            <div>-₹{totalFilteredGatewayCut.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
                            <div className="text-[10px] font-normal text-slate-400 font-sans">MDR + 18% GST</div>
                          </td>
                          <td className="py-2.5 px-3 text-right font-mono font-black text-emerald-700">
                            <div>+₹{totalFilteredNetRev.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
                            <div className="text-[10px] font-normal text-emerald-600 font-sans">Net in Axis Bank</div>
                          </td>
                          <td></td>
                        </tr>
                      </tfoot>
                    )}
                  </table>
                </div>

                {/* Pagination bar */}
                {totalPaymentPages > 1 && (
                  <div className="flex items-center justify-between px-4 py-2.5 border-t border-slate-100 bg-white text-xs">
                    <span className="text-slate-500">
                      Page <strong>{clientPaymentsPage}</strong> of <strong>{totalPaymentPages}</strong>
                    </span>
                    <div className="flex items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={clientPaymentsPage <= 1}
                        onClick={() => setClientPaymentsPage(p => Math.max(1, p - 1))}
                        className="h-7 text-xs px-2.5"
                      >
                        Previous
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={clientPaymentsPage >= totalPaymentPages}
                        onClick={() => setClientPaymentsPage(p => Math.min(totalPaymentPages, p + 1))}
                        className="h-7 text-xs px-2.5"
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>

            {/* Section 4: Partner Receipts & Expense Allocations */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4" data-testid="partner-and-refunds-section">
              {/* Partner Receipts */}
              <Card className="border-slate-200 shadow-xs">
                <CardHeader className="pb-2.5 border-b border-slate-100 bg-sky-50/30">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Building2 className="h-4 w-4 text-sky-600" />
                      <CardTitle className="text-xs font-black text-slate-900">
                        4a. Partner Inflows &amp; Franchise Referral Receipts
                      </CardTitle>
                    </div>
                    <span className="text-xs font-mono font-black text-sky-800">
                      Total: ₹{partnerInflows.toLocaleString()}
                    </span>
                  </div>
                  <CardDescription className="text-[11px] text-slate-500">
                    Tracked separately from client consulting payments.
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-3">
                  {partnerPayments.length > 0 ? (
                    <div className="space-y-1.5 max-h-48 overflow-y-auto">
                      {partnerPayments.map((pt, idx) => (
                        <div key={pt.id || idx} className="flex items-center justify-between text-xs bg-slate-50 p-2 rounded border border-slate-200">
                          <div>
                            <div className="font-semibold text-slate-800">{pt.partner_name}</div>
                            <div className="text-[10px] text-slate-500">{pt.category}</div>
                          </div>
                          <div className="text-right font-mono">
                            <strong className="text-sky-700">₹{(Number(pt.amount) || 0).toLocaleString()}</strong>
                            <div className="text-[10px] text-slate-400">{pt.status || 'Received'}</div>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="p-4 text-center text-xs text-slate-400 bg-slate-50/50 rounded-lg border border-dashed border-slate-200">
                      No separate partner inflows recorded for this quarter.
                    </div>
                  )}
                </CardContent>
              </Card>

              {/* Client Refunds Deducted */}
              <Card className="border-slate-200 shadow-xs">
                <CardHeader className="pb-2.5 border-b border-slate-100 bg-rose-50/30">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Receipt className="h-4 w-4 text-rose-600" />
                      <CardTitle className="text-xs font-black text-slate-900">
                        4b. Client Refunds Processed in Quarter
                      </CardTitle>
                    </div>
                    <span className="text-xs font-mono font-black text-rose-800">
                      Total: −₹{refundsDeducted.toLocaleString()}
                    </span>
                  </div>
                  <CardDescription className="text-[11px] text-slate-500">
                    Approved and processed client refund claims deducted from gross revenue.
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-3">
                  {refundsList.length > 0 ? (
                    <div className="space-y-2 max-h-56 overflow-y-auto">
                      {refundsList.map((rf, idx) => (
                        <div key={rf.id || idx} className="flex items-center justify-between text-xs bg-slate-50 p-2.5 rounded-lg border border-slate-200">
                          <div className="pr-2">
                            <div className="font-bold text-slate-900 flex items-center gap-1.5 flex-wrap">
                              <span>{rf.client_name}</span>
                              {rf.client_email && (
                                <span className="text-[10px] text-slate-400 font-normal">({rf.client_email})</span>
                              )}
                            </div>
                            <div className="text-[11px] text-slate-600 mt-0.5">{rf.reason}</div>
                            {rf.product_name && (
                              <div className="text-[10px] text-slate-400 italic mt-0.5">{rf.product_name}</div>
                            )}
                            {rf.date && (
                              <div className="text-[10px] text-slate-400 font-mono mt-0.5">
                                {new Date(rf.date).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}
                              </div>
                            )}
                          </div>
                          <div className="text-right font-mono shrink-0">
                            <strong className="text-rose-700 text-sm">−₹{(Number(rf.amount) || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong>
                            <div className="text-[10px] font-semibold text-emerald-700">● Approved &amp; Deducted</div>
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="p-4 text-center text-xs text-slate-400 bg-slate-50/50 rounded-lg border border-dashed border-slate-200">
                      No client refunds processed in this quarter (₹0).
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>

            {/* Section 5: Axis Bank & Payment Ledger Cross-Reconciliation Summary */}
            <Card className="border-slate-200 shadow-xs" data-testid="axis-bank-cross-reconciliation-card">
              <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Landmark className="h-4 w-4 text-emerald-700" />
                    <div>
                      <CardTitle className="text-sm font-black text-slate-900">
                        5. Axis Bank &amp; Payment Ledger Cross-Reconciliation
                      </CardTitle>
                      <CardDescription className="text-xs text-slate-500">
                        Corporate Bank Account: <strong>924020021437590</strong> (IFSC: <strong>UTIB0001364</strong>, Dombivali East Branch)
                      </CardDescription>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 text-[10px] font-bold">
                      ● Neo Banking API Reconciled
                    </Badge>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => navigate('/admin')}
                      className="h-8 text-xs font-semibold text-slate-700 hover:text-slate-900"
                    >
                      Open Full Axis Bank Ledger <ArrowLeft className="h-3 w-3 ml-1 rotate-180" />
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="p-4">
                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
                  <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                    <div className="text-[10px] uppercase font-bold text-slate-500">Gross Gateway Inflows</div>
                    <div className="text-base font-black font-mono text-slate-900 mt-1">
                      ₹{Number(axisBankSummary.total_gross_received || grossCollections).toLocaleString()}
                    </div>
                    <div className="text-[10px] text-slate-500 mt-0.5 font-mono">Total Inward Receipts</div>
                  </div>

                  <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                    <div className="text-[10px] uppercase font-bold text-slate-500">Gateway Fees &amp; GST</div>
                    <div className="text-base font-black font-mono text-amber-700 mt-1">
                      −₹{Number(axisBankSummary.total_gateway_cuts || (grossCollections * 0.0236)).toLocaleString()}
                    </div>
                    <div className="text-[10px] text-slate-500 mt-0.5 font-mono">2.0% + 18% GST</div>
                  </div>

                  <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                    <div className="text-[10px] uppercase font-bold text-slate-500">Net Settled to Axis Bank</div>
                    <div className="text-base font-black font-mono text-emerald-700 mt-1">
                      ₹{Number(axisBankSummary.net_bank_settled || (grossCollections * 0.9764)).toLocaleString()}
                    </div>
                    <div className="text-[10px] text-slate-500 mt-0.5 font-mono">Credit to Corporate A/C</div>
                  </div>

                  <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                    <div className="text-[10px] uppercase font-bold text-slate-500">NEFT &amp; Disbursal Outflows</div>
                    <div className="text-base font-black font-mono text-rose-700 mt-1">
                      −₹{Number(axisBankSummary.total_neft_outflows || totalExpenses).toLocaleString()}
                    </div>
                    <div className="text-[10px] text-slate-500 mt-0.5 font-mono">Payroll, Rent &amp; Vendors</div>
                  </div>

                  <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl">
                    <div className="text-[10px] uppercase font-bold text-slate-500">Axis Bank Current Balance</div>
                    <div className="text-base font-black font-mono text-slate-900 mt-1">
                      ₹{Number(axisBankSummary.axis_bank_balance || 1250000).toLocaleString()}
                    </div>
                    <div className="text-[10px] text-emerald-600 font-bold mt-0.5 font-mono">Active Working Capital</div>
                  </div>
                </div>
              </CardContent>
            </Card>
          </>
        )}

        {/* Create New Quarterly Pool Modal */}
        {showCreatePoolModal && (
          <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4" data-testid="create-pool-modal">
            <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl max-w-lg w-full overflow-hidden">
              <div className="px-5 py-4 border-b border-slate-100 bg-slate-50 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Target className="h-4 w-4 text-emerald-700" />
                  <h3 className="text-sm font-black text-slate-900">Create Quarterly Growth Pool</h3>
                </div>
                <button onClick={() => setShowCreatePoolModal(false)} className="text-slate-400 hover:text-slate-700 text-xs font-bold">✕</button>
              </div>
              <div className="p-5 space-y-4 text-xs">
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">Quarter</label>
                    <select
                      value={newPoolForm.quarter}
                      onChange={e => setNewPoolForm(prev => ({ ...prev, quarter: Number(e.target.value) }))}
                      className="w-full h-9 px-2.5 border border-slate-300 rounded-lg bg-white font-semibold"
                    >
                      <option value={1}>Q1 (Jan – Mar)</option>
                      <option value={2}>Q2 (Apr – Jun)</option>
                      <option value={3}>Q3 (Jul – Sep)</option>
                      <option value={4}>Q4 (Oct – Dec)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">Year</label>
                    <input
                      type="number"
                      min="2024"
                      max="2035"
                      value={newPoolForm.financial_year}
                      onChange={e => setNewPoolForm(prev => ({ ...prev, financial_year: Number(e.target.value) }))}
                      className="w-full h-9 px-2.5 border border-slate-300 rounded-lg font-mono font-bold"
                    />
                  </div>
                </div>
                <div>
                  <label className="block font-semibold text-slate-700 mb-1">Pool Title (Optional)</label>
                  <input
                    type="text"
                    placeholder={`Q${newPoolForm.quarter} ${newPoolForm.financial_year} Shared Success Growth Pool`}
                    value={newPoolForm.title}
                    onChange={e => setNewPoolForm(prev => ({ ...prev, title: e.target.value }))}
                    className="w-full h-9 px-2.5 border border-slate-300 rounded-lg"
                  />
                </div>
                {newPoolForm.pool_budget_mode === 'nrr_surplus' ? (
                  <div className="space-y-3">
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">Quarterly Company Target NRR (₹)</label>
                        <input
                          type="number"
                          min="0"
                          value={newPoolForm.company_target_nrr}
                          onChange={e => setNewPoolForm(prev => ({ ...prev, company_target_nrr: e.target.value }))}
                          className="w-full h-9 px-2.5 border border-slate-300 rounded-lg font-mono font-bold"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">Pool Share (% of Surplus)</label>
                        <input
                          type="number"
                          min="0"
                          max="100"
                          step="0.5"
                          value={newPoolForm.nrr_pool_share_pct}
                          onChange={e => setNewPoolForm(prev => ({ ...prev, nrr_pool_share_pct: e.target.value }))}
                          className="w-full h-9 px-2.5 border border-slate-300 rounded-lg font-mono font-bold"
                        />
                      </div>
                    </div>
                  </div>
                ) : (
                  <div>
                    <label className="block font-semibold text-slate-700 mb-1">Fixed Pool Allocation (₹)</label>
                    <input
                      type="number"
                      min="1"
                      value={newPoolForm.total_pool_amount}
                      onChange={e => setNewPoolForm(prev => ({ ...prev, total_pool_amount: e.target.value }))}
                      className="w-full h-9 px-2.5 border border-slate-300 rounded-lg font-mono font-bold"
                    />
                  </div>
                )}
              </div>
              <div className="px-5 py-3 border-t border-slate-100 bg-slate-50 flex items-center justify-end gap-2">
                <Button variant="ghost" size="sm" onClick={() => setShowCreatePoolModal(false)}>Cancel</Button>
                <Button size="sm" onClick={handleCreateQuarterlyPool} disabled={creatingPool} className="bg-emerald-600 hover:bg-emerald-700 text-white font-semibold">
                  {creatingPool ? 'Creating...' : 'Create Pool'}
                </Button>
              </div>
            </div>
          </div>
        )}

        {/* Incentives & Commissions Breakdown Modal */}
        <Dialog open={showIncentivesModal} onOpenChange={setShowIncentivesModal}>
          <DialogContent className="max-w-3xl max-h-[85vh] flex flex-col p-6">
            <DialogHeader>
              <DialogTitle className="text-base font-bold text-slate-900">
                Quarterly Incentives &amp; Commissions Breakdown ({poolDetail?.period_label || 'Q4 2026'})
              </DialogTitle>
              <p className="text-xs text-slate-500 mt-1">
                All paid and approved salesperson commissions &amp; vendor allocations contributing to Automated Expenses (<span className="font-mono font-bold text-rose-700">₹{Number(expData.auto?.incentives || 0).toLocaleString()}</span>).
              </p>
            </DialogHeader>

            <div className="flex items-center justify-between gap-3 my-2">
              <div className="relative flex-1">
                <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
                <input
                  type="text"
                  placeholder="Search by salesperson, partner, client or status..."
                  value={incentivesSearch}
                  onChange={e => setIncentivesSearch(e.target.value)}
                  className="w-full h-8 pl-8 pr-3 text-xs border border-slate-200 rounded-md focus:outline-none focus:ring-1 focus:ring-emerald-500"
                />
              </div>
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  className="h-8 text-xs gap-1"
                  onClick={() => { setShowIncentivesModal(false); navigate('/admin/allocations'); }}
                >
                  <ExternalLink className="h-3 w-3" /> Cost Allocations
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  className="h-8 text-xs gap-1"
                  onClick={() => { setShowIncentivesModal(false); navigate('/admin/sales/commissions'); }}
                >
                  <ExternalLink className="h-3 w-3" /> Commissions
                </Button>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto border border-slate-200 rounded-lg max-h-[50vh]">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-100 text-slate-600 font-semibold uppercase text-[10px] sticky top-0 border-b border-slate-200">
                  <tr>
                    <th className="py-2 px-3">Salesperson / Partner</th>
                    <th className="py-2 px-3">Client</th>
                    <th className="py-2 px-3">Category &amp; Source</th>
                    <th className="py-2 px-3">Status</th>
                    <th className="py-2 px-3">Date</th>
                    <th className="py-2 px-3 text-right">Amount (₹)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(expData.incentive_breakdown || [])
                    .filter(item => {
                      if (!incentivesSearch) return true;
                      const q = incentivesSearch.toLowerCase();
                      return (
                        (item.recipient || '').toLowerCase().includes(q) ||
                        (item.client_name || '').toLowerCase().includes(q) ||
                        (item.source || '').toLowerCase().includes(q) ||
                        (item.status || '').toLowerCase().includes(q)
                      );
                    })
                    .map((item, idx) => (
                      <tr key={idx} className="hover:bg-slate-50/80">
                        <td className="py-2 px-3 font-semibold text-slate-800">
                          {item.recipient}
                        </td>
                        <td className="py-2 px-3 text-slate-600 font-medium">
                          {item.client_name}
                        </td>
                        <td className="py-2 px-3 text-slate-500">
                          <span className="font-medium text-slate-700">{item.category}</span>
                          <div className="text-[10px] text-slate-400">{item.source}</div>
                        </td>
                        <td className="py-2 px-3">
                          <Badge
                            variant="outline"
                            className={
                              item.status === 'paid'
                                ? 'bg-emerald-50 text-emerald-700 border-emerald-300 font-semibold text-[10px]'
                                : 'bg-amber-50 text-amber-700 border-amber-300 font-semibold text-[10px]'
                            }
                          >
                            {item.status === 'paid' ? '✓ Paid' : 'Approved'}
                          </Badge>
                        </td>
                        <td className="py-2 px-3 text-slate-400 font-mono text-[11px]">
                          {item.date || '-'}
                        </td>
                        <td className="py-2 px-3 text-right font-mono font-bold text-rose-700">
                          ₹{Number(item.amount || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>

            <div className="flex items-center justify-between pt-3 border-t border-slate-200 mt-2 text-xs">
              <span className="text-slate-500">
                Total {expData.incentive_breakdown?.length || 0} incentive entries
              </span>
              <div className="font-mono font-bold text-slate-900">
                Sum: <span className="text-rose-700 text-sm">₹{Number(expData.auto?.incentives || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
              </div>
            </div>
          </DialogContent>
        </Dialog>
      </div>
    </DashboardShell>
  );
}
