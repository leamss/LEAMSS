import { useState, useEffect, useCallback, Fragment } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { toast } from 'sonner';
import PolicyV11Hub from '@/components/growth_pool/PolicyV11Hub';
import {
  TrendingUp, Award, Clock, Calendar, ShieldCheck, Scale, CheckCircle2,
  AlertTriangle, HeartPulse, Baby, FileText, Sparkles, ChevronRight,
  Info, Users, RefreshCw, UserCheck, Check, AlertCircle, XCircle,
  HelpCircle, ChevronDown, ChevronUp, Layers, Compass, Briefcase,
  Cpu, Receipt, BookOpen, Target, CheckCheck, Link2, Download,
  Percent, ArrowRight, ShieldAlert, Sliders, FileSpreadsheet, Printer, ArrowLeft, Lock, User, History, Calculator, Plus, Trash2
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const DEFAULT_LEVEL_FACTORS = [
  { level_code: 'L1', level_name: 'Intern, trainee (if eligible), associate, executive', level_factor: 1.00, is_eligible: true, match_keywords: ['intern', 'trainee', 'associate', 'executive'] },
  { level_code: 'L2', level_name: 'Senior executive, senior counsellor, senior developer, senior accountant', level_factor: 1.25, is_eligible: true, match_keywords: ['senior', 'sr.', 'sr'] },
  { level_code: 'L3', level_name: 'Lead, manager, team leader, department head', level_factor: 1.50, is_eligible: true, match_keywords: ['lead', 'leader', 'manager', 'team leader', 'team lead', 'department head', 'head'] },
  { level_code: 'Not Eligible', level_name: 'Director / Owner', level_factor: 0.00, is_eligible: false, match_keywords: ['director', 'owner', 'admin_owner', 'founder', 'partner', 'vp', 'admin'] },
];

const DEFAULT_VALUE_FACTOR_WEIGHTS = { F1: 0.30, F2: 0.25, F3: 0.15, F4: 0.15, F5: 0.15 };

const DEFAULT_SCORECARD_STRUCTURE = [
  { key: 'role_kpis', name: 'Role KPIs', weight: 50, examples: 'Department-specific KPIs in Part E' },
  { key: 'quality_and_compliance', name: 'Quality and Compliance', weight: 20, examples: 'Error rate, client complaints, policy breaches, data handling' },
  { key: 'one_leamss_teamwork', name: 'One-LEAMSS Teamwork', weight: 15, examples: 'Peer feedback from at least two other departments, handovers, helping others' },
  { key: 'discipline_and_learning', name: 'Discipline and Learning', weight: 15, examples: 'Attendance excluding approved and statutory leave, portal and CRM hygiene, training completed' },
];

const DEFAULT_PERFORMANCE_MULTIPLIERS = [
  { grade: 'A+', min_score: 95, max_score: 100, multiplier: 1.30, equal_share_eligible: true, label: 'Outstanding Performance (95 to 100)' },
  { grade: 'A', min_score: 85, max_score: 94.99, multiplier: 1.20, equal_share_eligible: true, label: 'Exceeds Expectations (85 to 94)' },
  { grade: 'B', min_score: 70, max_score: 84.99, multiplier: 1.00, equal_share_eligible: true, label: 'Meets Expectations (70 to 84)' },
  { grade: 'C', min_score: 0, max_score: 69.99, multiplier: 0.00, equal_share_eligible: false, label: 'Below Threshold (< 70: Ineligible)' },
];

function computeKpiMetricScore(kpiType, maxPoints, targetVal, actualVal) {
  const type = String(kpiType || 'higher').toLowerCase();
  const maxPts = Number(maxPoints) || 0;
  const target = Number(targetVal) || 0;
  const actual = Number(actualVal) || 0;

  if (type === 'bool' || type === 'boolean' || type === 'yes_no') {
    return actual ? maxPts : 0;
  }
  if (type === 'higher') {
    if (target <= 0) return actual > 0 ? maxPts : 0;
    const achieve = actual / target;
    if (achieve < 0.5) return 0;
    return Math.round(maxPts * Math.min(1, achieve) * 10) / 10;
  }
  if (type === 'lower') {
    if (actual <= target || actual <= 0) return maxPts;
    const achieve = target / actual;
    if (achieve < 0.5) return 0;
    return Math.round(maxPts * Math.min(1, achieve) * 10) / 10;
  }
  return 0;
}

function resolvePerfSlab(score, slabs) {
  const list = [...(slabs?.length ? slabs : DEFAULT_PERFORMANCE_MULTIPLIERS)].sort(
    (a, b) => Number(b.min_score || 0) - Number(a.min_score || 0)
  );
  const s = Number(score) || 0;
  for (const slab of list) {
    const minS = Number(slab.min_score ?? 0);
    const maxS = Number(slab.max_score ?? 100);
    if ((s >= minS && s <= maxS) || (s >= minS && s < maxS + 1 && maxS < 100 && Number.isInteger(maxS))) {
      return {
        grade: slab.grade || 'B',
        multiplier: Number(slab.multiplier ?? 1.0),
        equal_share_eligible: Boolean(slab.equal_share_eligible ?? Number(slab.multiplier ?? 0) > 0),
      };
    }
  }
  if (s >= 95) return { grade: 'A+', multiplier: 1.3, equal_share_eligible: true };
  if (s >= 85) return { grade: 'A', multiplier: 1.2, equal_share_eligible: true };
  if (s >= 70) return { grade: 'B', multiplier: 1.0, equal_share_eligible: true };
  return { grade: 'C', multiplier: 0.0, equal_share_eligible: false };
}

export default function GrowthPoolIncentives({ adminView = true }) {
  const navigate = useNavigate();

  // Current User & Strict Role Permission Check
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
  const isHrHead = userRole === 'hr_head' || userRbacRole === 'hr_head';
  const isFinance = (
    ['accounts_head', 'accounts_executive', 'accounts', 'accountant', 'finance', 'finance_head', 'finance_manager', 'finance_executive'].includes(userRole)
    || ['accounts_head', 'accounts_executive', 'accounts', 'accountant', 'finance', 'finance_head', 'finance_manager', 'finance_executive'].includes(userRbacRole)
    || perms.includes('incentive.payout.any')
    || perms.includes('payroll.manage')
  );
  const isAdminOrHr = isAdmin || isHrHead || perms.includes('system.view.all') || perms.includes('compensation.manage');
  const hasGovernanceAccess = isAdminOrHr || isFinance;

  // View state: 'admin' (Overall + All Employees) or 'personal' (My Personal Incentive)
  const [viewMode, setViewMode] = useState(hasGovernanceAccess ? 'admin' : 'personal');
  const [activeTab, setActiveTab] = useState('dashboard'); // 'dashboard' | 'calculator' | 'reports' | 'policy' | 'statement'
  const [loading, setLoading] = useState(true);
  const [calculating, setCalculating] = useState(false);

  // Growth pool state
  const [pools, setPools] = useState([]);
  const [selectedPoolId, setSelectedPoolId] = useState('');
  const [poolDetail, setPoolDetail] = useState(null);
  const [calculationData, setCalculationData] = useState(null);
  const [myIncentiveData, setMyIncentiveData] = useState(null);

  // Policy configuration state
  const [policyConfig, setPolicyConfig] = useState(null);

  // Filters & search for all-employees table
  const [searchTerm, setSearchTerm] = useState('');
  const [departmentFilter, setDepartmentFilter] = useState('all');

  // Math modal
  const [selectedEmpMath, setSelectedEmpMath] = useState(null);

  // KPI Calculator & Actuals Calibration modal
  const [showKpiModal, setShowKpiModal] = useState(false);
  const [kpiModalLoading, setKpiModalLoading] = useState(false);
  const [kpiModalSaving, setKpiModalSaving] = useState(false);
  const [kpiSelectedEmpId, setKpiSelectedEmpId] = useState('');
  const [kpiOverviewData, setKpiOverviewData] = useState(null);
  const [kpiForm, setKpiForm] = useState({});
  const [commonKpiForm, setCommonKpiForm] = useState([]);
  const [kpiNotes, setKpiNotes] = useState('');

  // Statement preview
  const [statementData, setStatementData] = useState(null);
  const [statementEmpId, setStatementEmpId] = useState('');

  // Assessment edit form
  const [editingRoleKey, setEditingRoleKey] = useState(null);
  const [roleFactors, setRoleFactors] = useState({ F1: 3, F2: 3, F3: 3, F4: 3, F5: 3 });

  // Editable Policy Rules States
  const [editingWeights, setEditingWeights] = useState(false);
  const [weightsForm, setWeightsForm] = useState(DEFAULT_VALUE_FACTOR_WEIGHTS);
  const [weightPctStrings, setWeightPctStrings] = useState({ F1: '30', F2: '25', F3: '15', F4: '15', F5: '15' });

  const [editingLevels, setEditingLevels] = useState(false);
  const [levelsForm, setLevelsForm] = useState([]);
  const [showAddLevel, setShowAddLevel] = useState(false);
  const [addingLevel, setAddingLevel] = useState(false);
  const [addLevelForm, setAddLevelForm] = useState({
    level_code: '',
    level_name: '',
    level_factor: '1.75',
    is_eligible: true,
    match_keywords: '',
    description: '',
  });

  const [editingScorecard, setEditingScorecard] = useState(false);
  const [structureForm, setStructureForm] = useState([]);
  const [slabsForm, setSlabsForm] = useState([]);

  const [editingSplit, setEditingSplit] = useState(false);
  const [splitForm, setSplitForm] = useState({
    equal_share_split: 30,
    contribution_share_split: 70,
    min_eligible_days_factor: 50,
    require_probation_completed: false,
    exclude_suspended_employees: true,
  });

  const [editingPoolAmount, setEditingPoolAmount] = useState(false);
  const [poolAmountInput, setPoolAmountInput] = useState('');

  // Audit & Change History state
  const [auditLogs, setAuditLogs] = useState([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditCategoryFilter, setAuditCategoryFilter] = useState('all');
  const [auditSearch, setAuditSearch] = useState('');
  const [expandedAuditId, setExpandedAuditId] = useState(null);

  // 1. Load Policy Configuration
  const loadPolicyConfig = useCallback(async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.get(`${API}/growth-pool/policy-config`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setPolicyConfig(res.data);
    } catch (err) {
      console.error('Failed to load policy config', err);
    }
  }, []);

  // 2. Load Pools List
  const loadPools = useCallback(async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.get(`${API}/growth-pool/pools`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      const pList = res.data.pools || [];
      setPools(pList);
      if (pList.length > 0 && !selectedPoolId) {
        setSelectedPoolId(pList[0].id);
      }
    } catch (err) {
      console.error('Failed to load growth pools', err);
    }
  }, [selectedPoolId]);

  // 3. Load Selected Pool Detail & Calculation
  const loadPoolDetail = useCallback(async (pId) => {
    if (!pId) return;
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.get(`${API}/growth-pool/pools/${pId}`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setPoolDetail(res.data.pool);
      setCalculationData(res.data.calculation);

      // Default statement employee
      if (res.data.calculation?.employees?.length > 0 && !statementEmpId) {
        const myMatch = res.data.calculation.employees.find(e =>
          e.employee_id === currentUser.id ||
          (e.email && currentUser.email && e.email.toLowerCase() === currentUser.email.toLowerCase())
        );
        const empToSelect = myMatch?.employee_id || res.data.calculation.employees[0].employee_id;
        setStatementEmpId(empToSelect);
      }
    } catch (err) {
      console.error('Failed to load pool detail', err);
    } finally {
      setLoading(false);
    }
  }, [statementEmpId, currentUser.id, currentUser.email]);

  // 4. Load My Personal Incentive Record
  const loadMyIncentive = useCallback(async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.get(`${API}/growth-pool/my-incentive`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      if (res.data?.my_incentive) {
        setMyIncentiveData(res.data.my_incentive);
      }
    } catch (err) {
      console.error('Failed to load personal incentive', err);
    }
  }, []);

  // 5. Load Audit & Change History (Admin, HR Head, & Finance)
  const loadAuditHistory = useCallback(async () => {
    if (!hasGovernanceAccess) return;
    setAuditLoading(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.get(`${API}/growth-pool/audit-history?limit=200`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setAuditLogs(res.data?.logs || []);
    } catch (err) {
      console.error('Failed to load audit history', err);
    } finally {
      setAuditLoading(false);
    }
  }, [hasGovernanceAccess]);

  useEffect(() => {
    if (hasGovernanceAccess) {
      loadPolicyConfig();
      loadAuditHistory();
    }
    loadPools();
    loadMyIncentive();
  }, [hasGovernanceAccess, loadPolicyConfig, loadAuditHistory, loadPools, loadMyIncentive]);

  useEffect(() => {
    if (selectedPoolId) {
      loadPoolDetail(selectedPoolId);
    }
  }, [selectedPoolId, loadPoolDetail]);

  const refreshPoolViews = async () => {
    await Promise.all([
      selectedPoolId ? loadPoolDetail(selectedPoolId) : Promise.resolve(),
      loadPools(),
      loadPolicyConfig(),
      loadMyIncentive(),
      loadAuditHistory(),
    ]);
  };

  // Execute Calculation (Admin & HR Head only)
  const handleCalculate = async () => {
    if (!selectedPoolId) return;
    setCalculating(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/growth-pool/pools/${selectedPoolId}/calculate`, {}, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message || 'Incentive calculation completed successfully!');
      await refreshPoolViews();
    } catch (err) {
      console.error(err);
      toast.error(err.response?.data?.detail || 'Calculation failed');
    } finally {
      setCalculating(false);
    }
  };

  // Workflow Transition (Admin & HR Head only)
  const handleTransitionWorkflow = async (targetStatus) => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/growth-pool/pools/${selectedPoolId}/transition`, {
        target_status: targetStatus,
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message);
      await loadPoolDetail(selectedPoolId);
      await loadAuditHistory();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Transition failed');
    }
  };

  // Export Finance CSV (Admin & HR Head only)
  const handleExportFinance = () => {
    const token = localStorage.getItem('token');
    window.open(`${API}/growth-pool/pools/${selectedPoolId}/export-finance?token=${token}`, '_blank');
    toast.success('Finance payroll CSV report downloaded!');
  };

  // Load Statement for an Employee
  const handleOpenStatement = async (empId) => {
    setStatementEmpId(empId);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.get(`${API}/growth-pool/pools/${selectedPoolId}/statement/${empId}`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setStatementData(res.data);
      if (hasGovernanceAccess && viewMode === 'admin') {
        setActiveTab('statement');
      }
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load statement');
    }
  };

  // Open KPI Calculator & Edit Actuals Modal
  const openKpiCalculator = async (empId) => {
    const targetId = empId || calculationData?.employees?.[0]?.employee_id;
    if (!targetId) {
      toast.error('No active employees found to calculate KPIs.');
      return;
    }
    setKpiSelectedEmpId(targetId);
    setShowKpiModal(true);
    setKpiModalLoading(true);
    try {
      const token = localStorage.getItem('token');
      const year = poolDetail?.financial_year || 2026;
      const quarter = poolDetail?.quarter || 4;
      const res = await axios.get(`${API}/performance/overview`, {
        params: { period: 'quarterly', year, quarter, user_id: targetId },
        headers: { Authorization: `Bearer ${token}` },
      });
      setKpiOverviewData(res.data);
      const initial = {};
      (res.data?.score_card?.role_kpis || []).forEach(k => {
        initial[k.key] = {
          label: k.label,
          max_points: k.max_points,
          type: k.type,
          unit: k.unit,
          description: k.description,
          target: k.target,
          actual: k.actual,
        };
      });
      setKpiForm(initial);
      setCommonKpiForm(
        (res.data?.score_card?.common_kpis || []).map(block => ({
          block_id: block.block_id,
          name: block.name,
          max_points: block.max_points,
          metrics: (block.metrics || []).map(m => ({
            key: m.key,
            label: m.label,
            max_points: m.max_points,
            points_awarded: m.points_awarded,
            description: m.description,
            is_linked_to_day_factor: m.is_linked_to_day_factor,
            is_linked_to_punctuality: m.is_linked_to_punctuality,
          })),
        }))
      );
      setKpiNotes('');
    } catch (err) {
      console.error(err);
      toast.error(err.response?.data?.detail || 'Failed to load employee KPI scorecard');
    } finally {
      setKpiModalLoading(false);
    }
  };

  const handleSaveKpiActuals = async () => {
    if (!kpiSelectedEmpId) return;
    setKpiModalSaving(true);
    try {
      const token = localStorage.getItem('token');
      const roleKpisPayload = {};
      Object.entries(kpiForm).forEach(([k, v]) => {
        roleKpisPayload[k] = {
          target: Number(v.target),
          actual: Number(v.actual),
        };
      });
      const commonKpisPayload = {};
      commonKpiForm.forEach(block => {
        (block.metrics || []).forEach(m => {
          const val = Math.max(0, Math.min(Number(m.max_points) || 0, Number(m.points_awarded) || 0));
          commonKpisPayload[m.key] = Math.round(val * 100) / 100;
        });
      });
      const periodKey = kpiOverviewData?.period?.period_key || `${poolDetail?.financial_year || 2026}-Q${poolDetail?.quarter || 4}`;
      const res = await axios.post(`${API}/performance/scorecard/override`, {
        user_id: kpiSelectedEmpId,
        period: periodKey,
        role_kpis: roleKpisPayload,
        common_kpis: commonKpisPayload,
        notes: kpiNotes || 'KPI calibrated via Growth Pool KPI Calculator',
      }, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(res.data?.message || 'KPI actuals saved and Growth Pool recalculated!');
      await refreshPoolViews();
      await openKpiCalculator(kpiSelectedEmpId);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save KPI actuals');
    } finally {
      setKpiModalSaving(false);
    }
  };

  const handleResetKpiActuals = async () => {
    if (!kpiSelectedEmpId) return;
    setKpiModalSaving(true);
    try {
      const token = localStorage.getItem('token');
      const periodKey = kpiOverviewData?.period?.period_key || `${poolDetail?.financial_year || 2026}-Q${poolDetail?.quarter || 4}`;
      const res = await axios.post(`${API}/performance/scorecard/override`, {
        user_id: kpiSelectedEmpId,
        period: periodKey,
        role_kpis: {},
        notes: 'Reset KPI actuals to department template defaults',
      }, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(res.data?.message || 'KPI reset to template defaults and pool recalculated!');
      await refreshPoolViews();
      await openKpiCalculator(kpiSelectedEmpId);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to reset KPI actuals');
    } finally {
      setKpiModalSaving(false);
    }
  };

  // Automatically fetch personal statement when in personal view
  useEffect(() => {
    if ((viewMode === 'personal' || !hasGovernanceAccess) && selectedPoolId && !statementData) {
      const targetId = myIncentiveData?.employee_id || currentUser.id;
      if (targetId) {
        handleOpenStatement(targetId);
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [viewMode, hasGovernanceAccess, selectedPoolId, myIncentiveData, currentUser.id]);

  // Save Role Assessment (F1..F5)
  const handleSaveAssessment = async (roleKey) => {
    const payloadFactors = {};
    for (const f of ['F1', 'F2', 'F3', 'F4', 'F5']) {
      const n = Number(roleFactors[f]);
      if (!Number.isFinite(n) || n < 1 || n > 5) {
        toast.error(`${f} score must be between 1 and 5`);
        return;
      }
      payloadFactors[f] = n;
    }
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/growth-pool/policy-config/rcw`, {
        role_key: roleKey,
        ...payloadFactors,
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message);
      setEditingRoleKey(null);
      await refreshPoolViews();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save role assessment');
    }
  };

  // One-Click Approve All Proposed Pending Calibrations
  const handleApproveAllPending = async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/growth-pool/policy-config/approve-all-pending`, {}, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message);
      await refreshPoolViews();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Approval failed');
    }
  };

  const openWeightsEditor = (baseWeights) => {
    const w = baseWeights || policyConfig?.value_factor_weights || DEFAULT_VALUE_FACTOR_WEIGHTS;
    setWeightsForm(w);
    const strs = {};
    ['F1', 'F2', 'F3', 'F4', 'F5'].forEach(k => {
      const p = Math.round(Number(w[k] || 0) * 10000) / 100;
      strs[k] = Number.isInteger(p) ? String(p) : String(p);
    });
    setWeightPctStrings(strs);
    setEditingWeights(true);
  };

  // Auto-rebalance F1..F5 weights proportionally so total is always 100% (1.00)
  const handleWeightPctChange = (changedKey, rawInput) => {
    const keys = ['F1', 'F2', 'F3', 'F4', 'F5'];
    const rawStr = String(rawInput ?? '');
    if (rawStr === '') {
      setWeightPctStrings(prev => ({ ...prev, [changedKey]: '' }));
      return;
    }

    const parsed = Number(rawStr);
    if (!Number.isFinite(parsed)) return;

    const clampedPct = Math.max(0, Math.min(100, parsed));
    const currentPcts = Object.fromEntries(keys.map(k => [k, Number(weightsForm[k] || 0) * 100]));
    const otherKeys = keys.filter(k => k !== changedKey);
    const remainingPct = Math.max(0, 100 - clampedPct);
    const otherSum = otherKeys.reduce((acc, k) => acc + currentPcts[k], 0);

    const nextPcts = { [changedKey]: Math.round(clampedPct * 100) / 100 };
    if (otherSum > 0) {
      let running = nextPcts[changedKey];
      otherKeys.forEach((k, idx) => {
        if (idx === otherKeys.length - 1) {
          nextPcts[k] = Math.max(0, Math.round((100 - running) * 100) / 100);
        } else {
          const scaled = Math.round(((currentPcts[k] / otherSum) * remainingPct) * 100) / 100;
          nextPcts[k] = scaled;
          running += scaled;
        }
      });
    } else {
      const equalShare = Math.round((remainingPct / otherKeys.length) * 100) / 100;
      let running = nextPcts[changedKey];
      otherKeys.forEach((k, idx) => {
        if (idx === otherKeys.length - 1) {
          nextPcts[k] = Math.max(0, Math.round((100 - running) * 100) / 100);
        } else {
          nextPcts[k] = equalShare;
          running += equalShare;
        }
      });
    }

    const nextDecimals = Object.fromEntries(keys.map(k => [k, Math.round((nextPcts[k] / 100) * 10000) / 10000]));
    setWeightsForm(nextDecimals);
    const nextStrings = { ...weightPctStrings, [changedKey]: clampedPct !== parsed ? String(clampedPct) : rawStr };
    otherKeys.forEach(k => {
      nextStrings[k] = Number.isInteger(nextPcts[k]) ? String(nextPcts[k]) : String(nextPcts[k]);
    });
    setWeightPctStrings(nextStrings);
  };

  // Auto-rebalance Scorecard Structure weights (4 blocks summing to 100)
  const handleStructureWeightChange = (changedIdx, rawVal) => {
    const parsed = Math.max(0, Math.min(100, Number.isFinite(Number(rawVal)) ? Number(rawVal) : 0));
    const otherIndices = structureForm.map((_, i) => i).filter(i => i !== changedIdx);
    const remaining = Math.max(0, 100 - parsed);
    const otherSum = otherIndices.reduce((acc, i) => acc + Number(structureForm[i].weight || 0), 0);

    const next = structureForm.map(b => ({ ...b }));
    next[changedIdx].weight = Math.round(parsed * 10) / 10;

    if (otherSum > 0) {
      let running = next[changedIdx].weight;
      otherIndices.forEach((i, pos) => {
        if (pos === otherIndices.length - 1) {
          next[i].weight = Math.max(0, Math.round((100 - running) * 10) / 10);
        } else {
          const scaled = Math.round(((Number(structureForm[i].weight || 0) / otherSum) * remaining) * 10) / 10;
          next[i].weight = scaled;
          running += scaled;
        }
      });
    } else if (otherIndices.length > 0) {
      const eq = Math.round((remaining / otherIndices.length) * 10) / 10;
      let running = next[changedIdx].weight;
      otherIndices.forEach((i, pos) => {
        if (pos === otherIndices.length - 1) {
          next[i].weight = Math.max(0, Math.round((100 - running) * 10) / 10);
        } else {
          next[i].weight = eq;
          running += eq;
        }
      });
    }
    setStructureForm(next);
  };

  // Save Value Factor Weights (F1..F5)
  const handleSaveValueWeights = async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.put(`${API}/growth-pool/policy-config/value-weights`, weightsForm, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message);
      setEditingWeights(false);
      await refreshPoolViews();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update value weights');
    }
  };

  // Save Level Factor Rules (L1/L2/L3/Not Eligible + custom levels)
  const handleSaveLevelFactors = async () => {
    try {
      const token = localStorage.getItem('token');
      const payload = levelsForm.map(lf => ({
        ...lf,
        level_factor: lf.is_eligible ? Number(lf.level_factor || 0) : 0,
        match_keywords: Array.isArray(lf.match_keywords)
          ? lf.match_keywords
          : String(lf.keywordsText || '').split(',').map(s => s.trim()).filter(Boolean),
      }));
      const res = await axios.put(`${API}/growth-pool/policy-config/level-factors`, { level_factors: payload }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message);
      setEditingLevels(false);
      await refreshPoolViews();
      window.dispatchEvent(new Event('growth_pool_levels_updated'));
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save level factor rules');
    }
  };

  // Add a brand-new Growth Pool Level (syncs to Employee Roles & Employee Assignment dropdowns)
  const handleCreateLevel = async (e) => {
    if (e) e.preventDefault();
    const code = String(addLevelForm.level_code || '').trim();
    const name = String(addLevelForm.level_name || '').trim();
    if (!code) {
      toast.error('Please enter a Level Code (e.g. L4, M1, Specialist)');
      return;
    }
    if (!name) {
      toast.error('Please enter Typical Titles / Level Name');
      return;
    }
    const factorNum = addLevelForm.is_eligible ? Number(addLevelForm.level_factor || 0) : 0;
    if (addLevelForm.is_eligible && (isNaN(factorNum) || factorNum <= 0)) {
      toast.error('Eligible level factor must be greater than 0 (e.g. 1.75)');
      return;
    }
    setAddingLevel(true);
    try {
      const token = localStorage.getItem('token');
      const keywords = String(addLevelForm.match_keywords || '')
        .split(',')
        .map(s => s.trim())
        .filter(Boolean);
      const res = await axios.post(`${API}/growth-pool/policy-config/level-factors`, {
        level_code: code,
        level_name: name,
        level_factor: factorNum,
        is_eligible: Boolean(addLevelForm.is_eligible),
        match_keywords: keywords,
        description: String(addLevelForm.description || '').trim(),
      }, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(res.data?.message || `Level '${code}' created and synced with Employee Roles!`);
      setAddLevelForm({
        level_code: '',
        level_name: '',
        level_factor: '1.75',
        is_eligible: true,
        match_keywords: '',
        description: '',
      });
      setShowAddLevel(false);
      await refreshPoolViews();
      window.dispatchEvent(new Event('growth_pool_levels_updated'));
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to add level');
    } finally {
      setAddingLevel(false);
    }
  };

  const handleDeleteCustomLevel = async (levelCode) => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.delete(`${API}/growth-pool/policy-config/level-factors/${encodeURIComponent(levelCode)}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(res.data?.message || `Level '${levelCode}' deleted`);
      await refreshPoolViews();
      window.dispatchEvent(new Event('growth_pool_levels_updated'));
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Cannot delete level');
    }
  };

  // Save Scorecard Structure + Performance Multiplier Slabs
  const handleSaveScorecardRules = async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.put(`${API}/growth-pool/policy-config/scorecard-rules`, {
        scorecard_structure: structureForm.map(b => ({ ...b, weight: Number(b.weight) })),
        performance_multiplier_slabs: slabsForm.map(s => ({
          ...s,
          min_score: Number(s.min_score),
          max_score: Number(s.max_score),
          multiplier: Number(s.multiplier),
          equal_share_eligible: Boolean(s.equal_share_eligible),
        })),
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message);
      setEditingScorecard(false);
      await refreshPoolViews();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save scorecard rules');
    }
  };

  // Save Pool Split & Eligibility Rules
  const handleSaveEligibilitySplit = async () => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.put(`${API}/growth-pool/policy-config/eligibility-split`, {
        equal_share_split: Number(splitForm.equal_share_split) / 100,
        contribution_share_split: Number(splitForm.contribution_share_split) / 100,
        min_eligible_days_factor: Number(splitForm.min_eligible_days_factor) / 100,
        require_probation_completed: Boolean(splitForm.require_probation_completed),
        exclude_suspended_employees: Boolean(splitForm.exclude_suspended_employees),
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message);
      setEditingSplit(false);
      await refreshPoolViews();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save split & eligibility rules');
    }
  };

  // Override Single Employee Level Grade (Auto / L1 / L2 / L3 / Not Eligible)
  const handleOverrideEmployeeLevel = async (employeeId, newGrade) => {
    try {
      const token = localStorage.getItem('token');
      const res = await axios.put(`${API}/growth-pool/employees/${employeeId}/level`, {
        level_grade: newGrade === 'AUTO' ? null : newGrade,
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data.message);
      await refreshPoolViews();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update employee level');
    }
  };

  // Update Pool Budget Amount (Manual mode)
  const handleSavePoolAmount = async () => {
    const amt = Number(poolAmountInput);
    if (!amt || amt <= 0) {
      toast.error('Please enter a valid positive pool amount');
      return;
    }
    try {
      const token = localStorage.getItem('token');
      await axios.put(`${API}/growth-pool/pools/${selectedPoolId}`, {
        total_pool_amount: amt,
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success('Pool amount updated and recalculated.');
      setEditingPoolAmount(false);
      await refreshPoolViews();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update pool amount');
    }
  };

  // Resolve current employee's record
  const myRecord = myIncentiveData || (calculationData?.employees || []).find(e =>
    e.employee_id === currentUser.id ||
    (e.email && currentUser.email && e.email.toLowerCase() === currentUser.email.toLowerCase())
  ) || null;

  // Filter company employees (Admin view)
  const filteredEmployees = (calculationData?.employees || []).filter(e => {
    const matchSearch = !searchTerm || e.name?.toLowerCase().includes(searchTerm.toLowerCase()) || e.employee_id?.toLowerCase().includes(searchTerm.toLowerCase());
    const matchDept = departmentFilter === 'all' || e.department_key === departmentFilter;
    return matchSearch && matchDept;
  });

  return (
    <div className="space-y-6 max-w-7xl mx-auto" data-testid="growth-pool-container">
      {/* ── TOP HERO HEADER & SCOPE BAR ── */}
      <div className="bg-white border border-slate-200 rounded-2xl p-5 shadow-xs flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <div className="p-2 rounded-xl bg-emerald-100 text-emerald-800">
              <Scale className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-xl font-black text-slate-900 tracking-tight flex items-center gap-2 flex-wrap">
                LEAMSS Shared Success Incentive & Growth Pool
                <Badge className="bg-emerald-600 text-white font-mono text-xs">30:70 John Lewis Model</Badge>
                {isAdminOrHr ? (
                  <Badge className="bg-slate-900 text-white text-xs font-semibold">Admin & HR Head Access</Badge>
                ) : isFinance ? (
                  <Badge className="bg-teal-900 text-white text-xs font-semibold">Finance Governance Access</Badge>
                ) : (
                  <Badge variant="outline" className="text-slate-600 text-xs">Employee View</Badge>
                )}
              </h1>
              <p className="text-xs text-slate-500 mt-0.5">
                Divided strictly into <strong>30% Equal Share</strong> (pro-rated by Eligible Days) + <strong>70% Contribution Share</strong> (pro-rated by Contribution Points).
              </p>
            </div>
          </div>
        </div>

        {/* Top Control Actions */}
        <div className="flex flex-wrap items-center gap-2.5">
          {/* Pool Selector */}
          <select
            value={selectedPoolId}
            onChange={e => setSelectedPoolId(e.target.value)}
            className="h-9 px-3 text-xs font-bold border border-slate-300 rounded-lg bg-white text-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500 shadow-2xs"
            data-testid="pool-select"
          >
            {pools.map(p => (
              <option key={p.id} value={p.id}>
                {p.title} (₹{(p.total_pool_amount ?? 0).toLocaleString()})
              </option>
            ))}
          </select>

          {/* Governance Action Buttons */}
          {hasGovernanceAccess && (
            <>
              {isAdminOrHr && (
                <>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => openKpiCalculator()}
                    disabled={!calculationData?.employees?.length}
                    className="h-9 text-xs font-semibold border-blue-300 text-blue-800 bg-blue-50/70 hover:bg-blue-100"
                    data-testid="open-kpi-calculator-btn"
                  >
                    <Calculator className="h-3.5 w-3.5 mr-1.5 text-blue-700" />
                    KPI Calculator
                  </Button>
                  <Button
                    size="sm"
                    onClick={handleCalculate}
                    disabled={calculating}
                    className="h-9 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-xs"
                    data-testid="calculate-pool-btn"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${calculating ? 'animate-spin' : ''}`} />
                    {calculating ? 'Calculating...' : 'Run / Recalculate Pool'}
                  </Button>
                </>
              )}

              {calculationData && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleExportFinance}
                  className="h-9 text-xs font-semibold text-slate-700 border-slate-300 hover:bg-slate-50"
                  title="Download consolidated Excel/CSV for Finance"
                >
                  <FileSpreadsheet className="h-4 w-4 mr-1.5 text-emerald-600" /> Export Finance CSV
                </Button>
              )}

              {/* View Switcher for Governance Users: Master Console vs Personal Statement */}
              <div className="flex items-center rounded-lg border border-slate-300 p-0.5 bg-slate-50">
                <button
                  type="button"
                  onClick={() => setViewMode('admin')}
                  className={`px-2.5 py-1 text-xs font-bold rounded-md transition-all ${viewMode === 'admin' ? 'bg-white text-emerald-800 shadow-2xs' : 'text-slate-500 hover:text-slate-800'}`}
                >
                  Overall & All Employees
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode('personal')}
                  className={`px-2.5 py-1 text-xs font-bold rounded-md transition-all ${viewMode === 'personal' ? 'bg-white text-emerald-800 shadow-2xs' : 'text-slate-500 hover:text-slate-800'}`}
                >
                  My Incentive
                </button>
              </div>
            </>
          )}

          <Button
            variant="ghost"
            size="sm"
            onClick={() => navigate('/portal/performance')}
            className="h-9 text-xs text-slate-600"
          >
            <ArrowLeft className="h-3.5 w-3.5 mr-1" /> Performance
          </Button>
        </div>
      </div>

      {/* ── NON-ADMIN RESTRICTION NOTICE ── */}
      {!hasGovernanceAccess && (
        <div className="p-3.5 bg-blue-50/80 border border-blue-200 rounded-xl flex items-center gap-2.5 text-xs text-blue-900 shadow-2xs">
          <ShieldCheck className="h-4 w-4 text-blue-700 shrink-0" />
          <div>
            <strong>Confidential Employee Statement:</strong> Displaying your personal Shared Success Incentive calculated under the 30:70 John Lewis Partnership Model. Company-wide pool administration and policy matrix calibrations are restricted to Admin, HR Head & Finance.
          </div>
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════
          VIEW MODE 1: ADMIN, HR HEAD & FINANCE MASTER CONSOLE
          (Overall Metrics, 11-Step Workflow, All Employees Ledger, Reports, Policy)
         ══════════════════════════════════════════════════════════════ */}
      {hasGovernanceAccess && viewMode === 'admin' && (
        <div className="space-y-6">
          {/* PENDING ROLE ASSESSMENT BANNER IF ANY */}
          {isAdminOrHr && policyConfig?.has_pending_assessments && (
            <div className="p-4 bg-amber-50 border border-amber-300 rounded-2xl flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs text-amber-900 shadow-xs animate-in fade-in">
              <div className="flex items-start gap-2.5">
                <AlertTriangle className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
                <div>
                  <p className="font-bold text-amber-900 text-sm">
                    4 Role Families Pending Initial Policy Assessment
                  </p>
                  <p className="text-amber-800 text-[11px] mt-0.5">
                    The initial matrix left <strong>Accounts, HR, Trainers, and Front Office</strong> unassessed. Complete the 5-factor evaluation or approve the proposed calibrations before final payout approval.
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <Button
                  size="sm"
                  onClick={() => setActiveTab('policy')}
                  variant="outline"
                  className="h-8 text-xs font-semibold border-amber-400 text-amber-900 hover:bg-amber-100"
                >
                  Inspect Matrix
                </Button>
                <Button
                  size="sm"
                  onClick={handleApproveAllPending}
                  className="h-8 bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold shadow-xs"
                >
                  One-Click Approve Proposed Calibrations
                </Button>
              </div>
            </div>
          )}

          {/* ADMIN NAVIGATION TABS */}
          <div className="border-b border-slate-200 flex items-center gap-1 text-xs font-semibold overflow-x-auto">
            {[
              { id: 'dashboard', label: 'Overall Dashboard & 11-Step Governance', icon: Award },
              { id: 'calculator', label: 'Employee-Wise Calculations (All Staff)', icon: Users },
              { id: 'reports', label: 'Department Reports', icon: Layers },
              { id: 'policy', label: 'Policy Configuration & RCW Matrix', icon: Sliders },
              { id: 'policy_v11', label: 'Policy v1.1 (Parts E–J & Annexures)', icon: BookOpen },
              { id: 'audit', label: `Audit & History (${auditLogs.length})`, icon: History },
              { id: 'statement', label: 'Individual PDF Statement', icon: FileText },
            ].map(tab => {
              const Icon = tab.icon;
              return (
                <button
                  key={tab.id}
                  onClick={() => {
                    setActiveTab(tab.id);
                    if (tab.id === 'audit') loadAuditHistory();
                  }}
                  className={`px-4 py-2.5 border-b-2 flex items-center gap-2 transition-all whitespace-nowrap ${
                    activeTab === tab.id
                      ? 'border-emerald-600 text-emerald-700 font-bold bg-white'
                      : 'border-transparent text-slate-500 hover:text-slate-900 hover:border-slate-300'
                  }`}
                  data-testid={`tab-${tab.id}`}
                >
                  <Icon className="h-4 w-4" /> {tab.label}
                  {tab.id === 'policy' && policyConfig?.has_pending_assessments && (
                    <span className="h-2 w-2 rounded-full bg-amber-500 animate-pulse" />
                  )}
                </button>
              );
            })}
          </div>

          {/* ──────────────────────────────────────────────────────────
              TAB 1: OVERALL DASHBOARD & 11-STEP GOVERNANCE
             ────────────────────────────────────────────────────────── */}
          {activeTab === 'dashboard' && (
            <div className="space-y-6">
              {/* Read-Only Company NRR / Policy v1.1 Summary Strip (configured via Sidebar -> Company Target & NRR) */}
              {(poolDetail?.pool_budget_mode === 'nrr_surplus' || poolDetail?.pool_budget_mode === 'policy_v1_1') && (() => {
                const nrr = poolDetail?.nrr_summary || {};
                const pc = nrr.policy_c || poolDetail?.policy_c;
                const isPolicyV11 = poolDetail?.pool_budget_mode === 'policy_v1_1' && pc;
                const targetNrr = Number(nrr.company_target_nrr ?? poolDetail?.company_target_nrr ?? 0);
                const actualNrr = Number(nrr.actual_nrr ?? poolDetail?.effective_actual_nrr ?? 0);
                const totalRevenue = Number(nrr.total_revenue ?? nrr.gross_collections ?? 0);
                const totalExpenses = Number(nrr.total_expenses ?? poolDetail?.total_expenses ?? 0);
                const gateMet = isPolicyV11 ? Number(pc.distributable_profit || 0) > 0 : Boolean(nrr.nrr_gate_met);
                return (
                  <Card className={`shadow-xs border ${gateMet ? 'border-emerald-200 bg-emerald-50/40' : 'border-amber-200 bg-amber-50/40'}`}>
                    <CardContent className="p-3.5 flex flex-wrap items-center justify-between gap-3 text-xs">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Target className="h-4 w-4 text-emerald-700" />
                        <span className="font-bold text-slate-900">
                          {isPolicyV11 ? 'Policy v1.1 (C2–C5 Profit Pool)' : 'NRR Surplus Auto-Pool'}
                        </span>
                        <Badge className={`text-[10px] ${gateMet ? 'bg-emerald-600 text-white' : 'bg-amber-600 text-white'}`}>
                          {isPolicyV11
                            ? (gateMet ? `${pc.funding_rate_pct}% DP${pc.accelerator_active ? ' (110% Accel)' : ''}` : 'DP <= 0 (LCF)')
                            : (gateMet ? 'Target Surpassed' : 'Gated (Below Target)')}
                        </Badge>
                      </div>
                      {isPolicyV11 ? (
                        <div className="flex flex-wrap items-center gap-4 font-mono text-[11px] text-slate-700">
                          <span>NRR: <strong>₹{Number(pc.nrr || 0).toLocaleString()}</strong></span>
                          <span>COP: <strong>₹{Number(pc.core_operating_profit || 0).toLocaleString()}</strong></span>
                          <span>DP: <strong className="text-teal-800">₹{Number(pc.distributable_profit || 0).toLocaleString()}</strong></span>
                          <span>Care Fund: <strong>₹{Number(pc.total_care_fund || 0).toLocaleString()}</strong></span>
                        </div>
                      ) : (
                        <div className="flex flex-wrap items-center gap-4 font-mono text-[11px] text-slate-700">
                          <span>Target: <strong>₹{targetNrr.toLocaleString()}</strong></span>
                          <span>Revenue: <strong>₹{totalRevenue.toLocaleString()}</strong></span>
                          <span>Expenses: <strong>−₹{totalExpenses.toLocaleString()}</strong></span>
                          <span>Achieved (Net): <strong className="text-teal-800">₹{actualNrr.toLocaleString()}</strong></span>
                        </div>
                      )}
                    </CardContent>
                  </Card>
                );
              })()}

              {/* Hero Pool Metric Cards */}
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                {/* Total Pool */}
                <Card className="border-slate-200 bg-white shadow-xs">
                  <CardContent className="p-4 space-y-1">
                    <div className="flex items-center justify-between text-xs text-slate-500">
                      <span className="font-semibold uppercase tracking-wider">Total Growth Pool</span>
                      {(poolDetail?.pool_budget_mode === 'nrr_surplus' || poolDetail?.pool_budget_mode === 'policy_v1_1') ? (
                        <Badge variant="outline" className="text-[9px] border-emerald-300 text-emerald-700">
                          {poolDetail?.pool_budget_mode === 'policy_v1_1' ? 'Policy v1.1 Auto' : 'NRR Auto-Pool'}
                        </Badge>
                      ) : isAdminOrHr && (
                        <button
                          onClick={() => {
                            setPoolAmountInput(String(poolDetail?.total_pool_amount ?? 1000000));
                            setEditingPoolAmount(!editingPoolAmount);
                          }}
                          className="text-[10px] font-semibold text-emerald-700 hover:underline"
                        >
                          {editingPoolAmount ? 'Cancel' : 'Edit Pool'}
                        </button>
                      )}
                    </div>
                    {editingPoolAmount ? (
                      <div className="flex items-center gap-1.5 pt-1">
                        <input
                          type="number"
                          value={poolAmountInput}
                          onChange={e => setPoolAmountInput(e.target.value)}
                          className="h-8 w-full px-2 text-sm font-mono font-bold border border-slate-300 rounded"
                        />
                        <Button size="sm" onClick={handleSavePoolAmount} className="h-8 px-2.5 text-xs bg-emerald-600 text-white">
                          Save
                        </Button>
                      </div>
                    ) : (
                      <div className="text-2xl font-black text-slate-900 font-mono">
                        ₹{(poolDetail?.total_pool_amount ?? 0).toLocaleString()}
                      </div>
                    )}
                    <div className="text-[11px] text-slate-500 font-medium">
                      {poolDetail?.period_label || 'Q4 2026'} Company Allocation
                    </div>
                  </CardContent>
                </Card>

                {/* Equal Share Pool (30%) */}
                <Card className="border-slate-200 bg-blue-50/50 shadow-xs">
                  <CardContent className="p-4 space-y-1">
                    <div className="flex items-center justify-between text-xs text-blue-700">
                      <span className="font-semibold uppercase tracking-wider">
                        Equal Share ({Math.round((policyConfig?.equal_share_split ?? 0.30) * 100)}%)
                      </span>
                      <Badge className="bg-blue-600 text-white font-mono text-[10px]">John Lewis Model</Badge>
                    </div>
                    <div className="text-2xl font-black text-blue-900 font-mono">
                      ₹{(poolDetail?.equal_share_pool ?? 0).toLocaleString()}
                    </div>
                    <div className="text-[11px] text-blue-700/80">
                      Pro-rated by <strong>Eligible Days Factor</strong>
                    </div>
                  </CardContent>
                </Card>

                {/* Contribution Share Pool (70%) */}
                <Card className="border-slate-200 bg-teal-50/50 shadow-xs">
                  <CardContent className="p-4 space-y-1">
                    <div className="flex items-center justify-between text-xs text-teal-700">
                      <span className="font-semibold uppercase tracking-wider">
                        Contribution Share ({Math.round((policyConfig?.contribution_share_split ?? 0.70) * 100)}%)
                      </span>
                      <Badge className="bg-teal-600 text-white font-mono text-[10px]">Impact Weighted</Badge>
                    </div>
                    <div className="text-2xl font-black text-teal-900 font-mono">
                      ₹{(poolDetail?.contribution_share_pool ?? 0).toLocaleString()}
                    </div>
                    <div className="text-[11px] text-teal-700/80">
                      Pro-rated by <strong>Contribution Points</strong>
                    </div>
                  </CardContent>
                </Card>

                {/* Total Distributed & Remaining */}
                <Card className="border-slate-200 bg-emerald-50/60 shadow-xs">
                  <CardContent className="p-4 space-y-1">
                    <div className="flex items-center justify-between text-xs text-emerald-800">
                      <span className="font-semibold uppercase tracking-wider">Total Distributed</span>
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    </div>
                    <div className="text-2xl font-black text-emerald-900 font-mono">
                      ₹{calculationData?.total_distributed?.toLocaleString() || '0.00'}
                    </div>
                    <div className="text-[11px] text-emerald-700 flex items-center justify-between font-mono">
                      <span>Remaining: ₹{calculationData?.remaining_pool?.toLocaleString() || '0'}</span>
                      <span className="font-bold">{calculationData?.eligible_employees || 0} Eligible</span>
                    </div>
                  </CardContent>
                </Card>
              </div>

              {/* 11-Step Approval Workflow Bar */}
              {(() => {
                const workflowOrder = [
                  'draft',
                  'kpi_assessment',
                  'calculated',
                  'hr_reviewed',
                  'finance_verified',
                  'approved',
                  'paid',
                ];
                const rawStatus = poolDetail?.status || 'draft';
                const currentStatus = rawStatus === 'admin_signed_off' ? 'calculated' : rawStatus;
                const isHrReviewed = [
                  'hr_reviewed',
                  'finance_verified',
                  'approved',
                  'paid',
                ].includes(currentStatus);
                const isMgmtApproved = ['approved', 'paid'].includes(currentStatus);

                const isPureHr = isHrHead && !isAdmin;
                const isPureFinance = isFinance && !isAdmin;

                const allSteps = [
                  { id: 'draft', label: '1. Pool Created', icon: Target },
                  { id: 'kpi_assessment', label: '2. KPI Assessments', icon: Award },
                  { id: 'calculated', label: '3. Calculations', icon: Scale },
                  { id: 'hr_reviewed', label: '4. HR Review', icon: ShieldCheck },
                  { id: 'finance_verified', label: '5. Finance Verify', icon: Receipt },
                  { id: 'approved', label: '6. Mgmt Approval', icon: CheckCircle2 },
                  { id: 'paid', label: '7. Paid Out', icon: Sparkles },
                ];
                const visibleSteps = allSteps.filter(step => {
                  if (isPureHr && ['finance_verified', 'approved', 'paid'].includes(step.id)) {
                    return false;
                  }
                  if (step.id === 'finance_verified' && isPureFinance && !isHrReviewed) {
                    return false;
                  }
                  if (step.id === 'paid' && isPureFinance && !isMgmtApproved) {
                    return false;
                  }
                  return true;
                });

                const nextPendingMap = {
                  draft: 'draft',
                  kpi_assessment: 'kpi_assessment',
                  calculated: 'hr_reviewed',
                  hr_reviewed: 'finance_verified',
                  finance_verified: 'approved',
                  approved: 'paid',
                  paid: null,
                };
                const activePendingStepId = nextPendingMap[currentStatus] ?? null;
                const activePendingStep = visibleSteps.find(s => s.id === activePendingStepId);
                const currentIdx = workflowOrder.indexOf(currentStatus);
                const gridColsClass =
                  visibleSteps.length === 7
                    ? 'lg:grid-cols-7'
                    : visibleSteps.length === 6
                    ? 'lg:grid-cols-6'
                    : visibleSteps.length === 5
                    ? 'lg:grid-cols-5'
                    : 'lg:grid-cols-4';

                return (
                  <Card className="border-slate-200 bg-white shadow-xs">
                    <CardHeader className="pb-3 border-b border-slate-100">
                      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                        <div>
                          <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                            <CheckCheck className="h-4 w-4 text-emerald-600" /> 11-Step Governance & Approval Workflow
                          </CardTitle>
                          <CardDescription className="text-xs text-slate-500">
                            Completed: <strong className="text-slate-800">{poolDetail?.status_label || 'Draft Created'}</strong>
                            {activePendingStep && (
                              <span className="ml-2 text-slate-400">
                                • Active Step: <strong className="text-emerald-700">{activePendingStep.label}</strong>
                              </span>
                            )}
                          </CardDescription>
                        </div>

                        <div className="flex items-center gap-2">
                          {currentStatus === 'draft' && isAdminOrHr && (
                            <Button size="sm" onClick={() => handleTransitionWorkflow('kpi_assessment')} className="h-8 text-xs bg-emerald-600 text-white">
                              Open KPI Assessments →
                            </Button>
                          )}
                          {currentStatus === 'calculated' && (isAdmin || isHrHead) && (
                            <Button
                              size="sm"
                              onClick={() => handleTransitionWorkflow('hr_reviewed')}
                              className="h-8 text-xs bg-blue-600 hover:bg-blue-700 text-white"
                              data-testid="signoff-hr-review-btn"
                            >
                              Verify & Sign-Off HR Review →
                            </Button>
                          )}
                          {currentStatus === 'calculated' && !isAdmin && !isHrHead && (
                            <Badge
                              variant="outline"
                              className="h-8 px-3 text-xs text-amber-800 bg-amber-50 border-amber-300 flex items-center gap-1.5"
                              data-testid="awaiting-hr-review-badge"
                            >
                              <Lock className="h-3.5 w-3.5" /> Awaiting HR Review
                            </Badge>
                          )}
                          {currentStatus === 'hr_reviewed' && (isAdmin || isFinance) && (
                            <Button
                              size="sm"
                              onClick={() => handleTransitionWorkflow('finance_verified')}
                              className="h-8 text-xs bg-amber-600 hover:bg-amber-700 text-white"
                              data-testid="verify-finance-btn"
                            >
                              Verify Finance Payout →
                            </Button>
                          )}
                          {currentStatus === 'hr_reviewed' && isPureHr && (
                            <Badge
                              variant="outline"
                              className="h-8 px-3 text-xs text-emerald-800 bg-emerald-50 border-emerald-300 flex items-center gap-1.5"
                              data-testid="hr-verification-complete-badge"
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" /> HR Verification Complete
                            </Badge>
                          )}
                          {currentStatus === 'hr_reviewed' && !isAdmin && !isFinance && !isPureHr && (
                            <Badge
                              variant="outline"
                              className="h-8 px-3 text-xs text-amber-800 bg-amber-50 border-amber-300 flex items-center gap-1.5"
                              data-testid="awaiting-finance-verify-badge"
                            >
                              <Lock className="h-3.5 w-3.5" /> Awaiting Finance Verification
                            </Badge>
                          )}
                          {currentStatus === 'finance_verified' && isAdmin && (
                            <Button
                              size="sm"
                              onClick={() => handleTransitionWorkflow('approved')}
                              className="h-8 text-xs bg-emerald-700 hover:bg-emerald-800 text-white font-bold"
                              data-testid="grant-mgmt-approval-btn"
                            >
                              Grant Management Final Approval ✓
                            </Button>
                          )}
                          {currentStatus === 'finance_verified' && !isAdmin && (
                            <Badge
                              variant="outline"
                              className="h-8 px-3 text-xs text-amber-800 bg-amber-50 border-amber-300 flex items-center gap-1.5"
                              data-testid="awaiting-mgmt-approval-badge"
                            >
                              <Lock className="h-3.5 w-3.5" /> Awaiting Management Approval
                            </Badge>
                          )}
                          {currentStatus === 'approved' && (isAdmin || isFinance) && (
                            <Button
                              size="sm"
                              onClick={() => handleTransitionWorkflow('paid')}
                              className="h-8 text-xs bg-teal-800 hover:bg-teal-900 text-white font-bold"
                              data-testid="disburse-paid-btn"
                            >
                              Disburse & Mark Paid Out 💰
                            </Button>
                          )}
                          {currentStatus === 'approved' && !isAdmin && !isFinance && (
                            <Badge
                              variant="outline"
                              className="h-8 px-3 text-xs text-amber-800 bg-amber-50 border-amber-300 flex items-center gap-1.5"
                              data-testid="awaiting-finance-payout-badge"
                            >
                              <Lock className="h-3.5 w-3.5" /> Awaiting Finance Payout
                            </Badge>
                          )}
                        </div>
                      </div>
                    </CardHeader>
                    <CardContent className="p-4">
                      <div className={`grid grid-cols-2 sm:grid-cols-4 ${gridColsClass} gap-2 text-xs`}>
                        {visibleSteps.map(step => {
                          const Icon = step.icon;
                          const stepIdx = workflowOrder.indexOf(step.id);
                          const isActive = activePendingStepId === step.id;
                          const isDone = currentStatus === 'paid'
                            ? true
                            : !isActive && currentIdx !== -1 && stepIdx !== -1 && currentIdx >= stepIdx;

                          return (
                            <div
                              key={step.id}
                              data-testid={`workflow-step-${step.id}`}
                              className={`p-2.5 rounded-xl border text-center transition-all ${
                                isActive
                                  ? 'bg-blue-50 border-blue-400 font-bold text-blue-900 ring-2 ring-blue-300'
                                  : isDone
                                  ? 'bg-emerald-50/70 border-emerald-200 text-emerald-900'
                                  : 'bg-white border-slate-100 text-slate-400 opacity-60'
                              }`}
                            >
                              <Icon className={`h-4 w-4 mx-auto mb-1 ${isActive ? 'text-blue-700' : isDone ? 'text-emerald-600' : 'text-slate-400'}`} />
                              <div className="text-[11px] font-semibold truncate">{step.label}</div>
                              <div className={`text-[9px] mt-0.5 font-medium ${isActive ? 'text-blue-700' : isDone ? 'text-emerald-700' : 'text-slate-400'}`}>
                                {isActive ? 'Pending Action' : isDone ? '✓ Done' : 'Upcoming'}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </CardContent>
                  </Card>
                );
              })()}

              {/* Department Distribution Chart & Top Contributors */}
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                {/* Department Breakdown */}
                <Card className="lg:col-span-2 border-slate-200 bg-white shadow-xs">
                  <CardHeader className="pb-3 border-b border-slate-100">
                    <CardTitle className="text-sm font-bold text-slate-900 flex items-center justify-between">
                      <span>Departmental Growth Pool Allocation</span>
                      <Badge variant="outline" className="text-[10px] font-mono">9 Official Departments</Badge>
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="p-4 space-y-3">
                    {(calculationData?.department_reports || []).map(dept => (
                      <div key={dept.department_key} className="space-y-1 text-xs">
                        <div className="flex items-center justify-between">
                          <span className="font-semibold text-slate-800">{dept.department_name}</span>
                          <div className="font-mono text-slate-700 font-bold">
                            ₹{dept.total_payout.toLocaleString()} <span className="text-slate-400 font-normal">({dept.pool_share_percent}%)</span>
                          </div>
                        </div>
                        <Progress value={dept.pool_share_percent} className="h-2 bg-slate-100" />
                        <div className="flex items-center justify-between text-[10px] text-slate-400 font-mono">
                          <span>{dept.eligible_employees} of {dept.total_employees} eligible</span>
                          <span>Avg KPI: {dept.average_kpi_score}/100</span>
                        </div>
                      </div>
                    ))}
                  </CardContent>
                </Card>

                {/* Top Contributors Leaderboard */}
                <Card className="border-slate-200 bg-white shadow-xs">
                  <CardHeader className="pb-3 border-b border-slate-100">
                    <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                      <Sparkles className="h-4 w-4 text-amber-500" /> Top Incentive Earners
                    </CardTitle>
                    <CardDescription className="text-xs text-slate-500">
                      Driven by Contribution Points (RCW × Level × Multiplier × Day Factor)
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="p-4 space-y-2.5">
                    {(calculationData?.employees || []).slice(0, 5).map((e, idx) => (
                      <div key={e.employee_id} className="p-2.5 rounded-xl border border-slate-100 bg-slate-50 flex items-center justify-between text-xs">
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-1.5">
                            <span className="w-5 h-5 rounded-full bg-emerald-100 text-emerald-800 font-bold text-[10px] flex items-center justify-center">
                              {idx + 1}
                            </span>
                            <span className="font-bold text-slate-900">{e.name}</span>
                          </div>
                          <div className="text-[10px] text-slate-500">
                            {e.department} • Grade {e.performance_grade} ({e.quarterly_kpi_score} pts)
                          </div>
                        </div>
                        <div className="text-right">
                          <div className="font-mono font-bold text-emerald-700">
                            ₹{e.final_incentive_amount.toLocaleString()}
                          </div>
                          <div className="text-[10px] font-mono text-slate-400">
                            {e.contribution_points} CP
                          </div>
                        </div>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              </div>
            </div>
          )}

          {/* ──────────────────────────────────────────────────────────
              TAB 2: EMPLOYEE-WISE INCENTIVE CALCULATIONS (ALL EMPLOYEES)
             ────────────────────────────────────────────────────────── */}
          {activeTab === 'calculator' && (
            <Card className="border-slate-200 bg-white shadow-xs">
              <CardHeader className="pb-3 border-b border-slate-100">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                  <div>
                    <CardTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
                      <Users className="h-5 w-5 text-emerald-600" /> Company-Wide Employee Incentive Ledger
                    </CardTitle>
                    <CardDescription className="text-xs text-slate-500">
                      Full employee-wise calculation breakdown: Equal Share (30%) + Contribution Share (70%) = Total Incentive
                    </CardDescription>
                  </div>

                  {/* Search and Filters */}
                  <div className="flex flex-wrap items-center gap-2">
                    <input
                      type="text"
                      placeholder="Search employee..."
                      value={searchTerm}
                      onChange={e => setSearchTerm(e.target.value)}
                      className="h-8 px-2.5 text-xs border border-slate-300 rounded-lg w-44 focus:outline-none focus:ring-1 focus:ring-emerald-500"
                    />

                    <select
                      value={departmentFilter}
                      onChange={e => setDepartmentFilter(e.target.value)}
                      className="h-8 px-2 text-xs border border-slate-300 rounded-lg bg-white font-medium"
                    >
                      <option value="all">All Departments</option>
                      <option value="sales">Sales</option>
                      <option value="case_management">Case Management</option>
                      <option value="operations">Operations</option>
                      <option value="marketing">Marketing</option>
                      <option value="it">IT</option>
                      <option value="accounts">Accounts</option>
                      <option value="hr">HR</option>
                      <option value="trainers">Trainers</option>
                      <option value="front_office">Front Office</option>
                    </select>
                  </div>
                </div>
              </CardHeader>

              <CardContent className="p-0 overflow-x-auto">
                <table className="w-full text-xs text-left border-collapse">
                  <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 text-[11px] uppercase tracking-wider">
                    <tr>
                      <th className="p-3">Employee</th>
                      <th className="p-3">Dept & Role</th>
                      <th className="p-3">Grade</th>
                      <th className="p-3 text-center">Score (/100)</th>
                      <th className="p-3 text-center">RCW</th>
                      <th className="p-3 text-center">Level</th>
                      <th className="p-3 text-center">Multiplier</th>
                      <th className="p-3 text-center">Day Factor</th>
                      <th className="p-3 text-right">Contrib Pts</th>
                      <th className="p-3 text-right">Equal Share (30%)</th>
                      <th className="p-3 text-right">Contrib Share (70%)</th>
                      <th className="p-3 text-right">Final Incentive</th>
                      <th className="p-3 text-center">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredEmployees.length === 0 ? (
                      <tr>
                        <td colSpan={13} className="p-8 text-center text-slate-400">
                          No employees match your search or filter.
                        </td>
                      </tr>
                    ) : (
                      filteredEmployees.map(emp => (
                        <tr key={emp.employee_id} className={`hover:bg-slate-50/70 transition-colors ${!emp.is_eligible ? 'bg-rose-50/30 text-slate-400' : ''}`}>
                          <td className="p-3">
                            <div className="font-bold text-slate-900">{emp.name}</div>
                            <div className="text-[10px] text-slate-400 font-mono">{emp.employee_id}</div>
                          </td>
                          <td className="p-3">
                            <div className="font-semibold text-slate-700">{emp.department}</div>
                            <div className="text-[10px] text-slate-400">{emp.designation}</div>
                          </td>
                          <td className="p-3">
                            {isAdminOrHr ? (
                              <select
                                value={emp.has_explicit_level ? emp.level_code : 'AUTO'}
                                onChange={e => handleOverrideEmployeeLevel(emp.employee_id, e.target.value)}
                                title="Change level grade or leave Auto (by position)"
                                className={`h-7 px-1.5 text-[11px] font-mono font-bold border rounded-md ${
                                  emp.level_code === 'Not Eligible'
                                    ? 'bg-rose-50 text-rose-700 border-rose-200'
                                    : 'bg-white text-slate-800 border-slate-300'
                                }`}
                              >
                                <option value="AUTO">Auto ({emp.level_code})</option>
                                {(policyConfig?.level_factors || DEFAULT_LEVEL_FACTORS).map(lf => (
                                  <option key={lf.level_code} value={lf.level_code}>
                                    {lf.level_code}
                                  </option>
                                ))}
                              </select>
                            ) : (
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
                            )}
                          </td>
                          <td className="p-3 text-center">
                            <span className="font-bold font-mono text-slate-800">{emp.quarterly_kpi_score}</span>
                            <div className="text-[10px] text-emerald-700 font-semibold">Grade {emp.performance_grade}</div>
                          </td>
                          <td className="p-3 text-center font-mono font-semibold text-slate-700">
                            {emp.rcw}
                            {emp.role_points ? <div className="text-[10px] text-slate-400">RP {emp.role_points}</div> : null}
                          </td>
                          <td className="p-3 text-center font-mono text-slate-600">{emp.level_factor}</td>
                          <td className="p-3 text-center font-mono text-slate-600">{emp.performance_multiplier}x</td>
                          <td className="p-3 text-center font-mono text-slate-600">{emp.eligible_days_factor}</td>
                          <td className="p-3 text-right font-mono font-bold text-teal-800">{emp.contribution_points}</td>
                          <td className="p-3 text-right font-mono text-blue-800">₹{emp.equal_share_amount?.toLocaleString()}</td>
                          <td className="p-3 text-right font-mono text-teal-800">₹{emp.contribution_share_amount?.toLocaleString()}</td>
                          <td className="p-3 text-right font-mono font-black text-emerald-700 text-sm">
                            ₹{emp.final_incentive_amount?.toLocaleString()}
                            {emp.final_incentive_amount > 0 && (
                              <div className="text-[9px] font-normal text-slate-500">
                                80%: ₹{Math.round(emp.final_incentive_amount * 0.8).toLocaleString()} · Res: ₹{Math.round(emp.final_incentive_amount * 0.2).toLocaleString()}
                              </div>
                            )}
                          </td>
                          <td className="p-3 text-center">
                            <div className="flex items-center justify-center gap-1.5">
                              {isAdminOrHr && (
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  onClick={() => openKpiCalculator(emp.employee_id)}
                                  className="h-7 px-2 text-[11px] text-blue-700 hover:bg-blue-50"
                                  title="Calculate & edit quarterly KPI actuals"
                                  data-testid={`kpi-calc-btn-${emp.employee_id}`}
                                >
                                  🧮 KPI
                                </Button>
                              )}
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => setSelectedEmpMath(emp)}
                                className="h-7 px-2 text-[11px] text-emerald-700 hover:bg-emerald-50"
                                title="View exact mathematical derivation"
                              >
                                📐 Math
                              </Button>
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => handleOpenStatement(emp.employee_id)}
                                className="h-7 px-2 text-[11px] text-slate-600 hover:bg-slate-50"
                                title="View statement"
                              >
                                Statement
                              </Button>
                            </div>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}

          {/* ──────────────────────────────────────────────────────────
              TAB 3: DEPARTMENT-WISE REPORTS
             ────────────────────────────────────────────────────────── */}
          {activeTab === 'reports' && (
            <div className="space-y-4">
              <Card className="border-slate-200 bg-white shadow-xs">
                <CardHeader className="pb-3 border-b border-slate-100">
                  <CardTitle className="text-base font-bold text-slate-900 flex items-center justify-between">
                    <span>9 Department Performance & Payout Summary</span>
                    <span className="text-xs text-slate-500 font-mono">Total Distributed: ₹{calculationData?.total_distributed?.toLocaleString()}</span>
                  </CardTitle>
                </CardHeader>
                <CardContent className="p-0 overflow-x-auto">
                  <table className="w-full text-xs text-left border-collapse">
                    <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 text-[11px] uppercase tracking-wider">
                      <tr>
                        <th className="p-3">Department</th>
                        <th className="p-3 text-center">Staff Count</th>
                        <th className="p-3 text-center">Avg KPI Score</th>
                        <th className="p-3 text-right">Sum Contribution Points</th>
                        <th className="p-3 text-right">Total Equal Share</th>
                        <th className="p-3 text-right">Total Contribution Share</th>
                        <th className="p-3 text-right">Total Payout</th>
                        <th className="p-3 text-center">% of Pool</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {(calculationData?.department_reports || []).map(d => (
                        <tr key={d.department_key} className="hover:bg-slate-50">
                          <td className="p-3 font-bold text-slate-900">{d.department_name}</td>
                          <td className="p-3 text-center">{d.eligible_employees} of {d.total_employees}</td>
                          <td className="p-3 text-center font-mono font-bold text-slate-700">{d.average_kpi_score} / 100</td>
                          <td className="p-3 text-right font-mono">{d.sum_contribution_points} CP</td>
                          <td className="p-3 text-right font-mono text-blue-700">₹{d.total_equal_share.toLocaleString()}</td>
                          <td className="p-3 text-right font-mono text-teal-700">₹{d.total_contribution_share.toLocaleString()}</td>
                          <td className="p-3 text-right font-mono font-black text-emerald-800">₹{d.total_payout.toLocaleString()}</td>
                          <td className="p-3 text-center">
                            <Badge className="bg-emerald-50 text-emerald-800 border-emerald-200 font-mono text-xs">
                              {d.pool_share_percent}%
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </CardContent>
              </Card>
            </div>
          )}

          {/* ──────────────────────────────────────────────────────────
              TAB 4: POLICY CONFIGURATION & RCW ASSESSMENT MATRIX
             ────────────────────────────────────────────────────────── */}
          {activeTab === 'policy' && (
            <div className="space-y-6">
              {/* Section 0: Pool Split & Eligibility Rules */}
              <Card className="border-slate-200 bg-white shadow-xs">
                <CardHeader className="pb-3 border-b border-slate-100">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                    <div>
                      <CardTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
                        <Scale className="h-5 w-5 text-blue-600" /> Pool Split & Eligibility Rules
                      </CardTitle>
                      <CardDescription className="text-xs text-slate-500">
                        Configure Equal Share vs Contribution Share pool split, minimum attendance day factor, and trainee probation gate.
                      </CardDescription>
                    </div>
                    {isAdminOrHr && (
                      <div className="flex items-center gap-2">
                        {editingSplit ? (
                          <>
                            <Button size="sm" onClick={handleSaveEligibilitySplit} className="h-8 bg-emerald-600 text-white text-xs font-semibold">
                              Save & Recalculate
                            </Button>
                            <Button variant="ghost" size="sm" onClick={() => setEditingSplit(false)} className="h-8 text-xs">
                              Cancel
                            </Button>
                          </>
                        ) : (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => {
                              const er = policyConfig?.eligibility_rules || {};
                              setSplitForm({
                                equal_share_split: Math.round((policyConfig?.equal_share_split ?? 0.30) * 100),
                                contribution_share_split: Math.round((policyConfig?.contribution_share_split ?? 0.70) * 100),
                                min_eligible_days_factor: Math.round((er.min_eligible_days_factor ?? 0.50) * 100),
                                require_probation_completed: Boolean(er.require_probation_completed),
                                exclude_suspended_employees: er.exclude_suspended_employees !== false,
                              });
                              setEditingSplit(true);
                            }}
                            className="h-8 text-xs font-semibold"
                          >
                            Edit Split & Eligibility
                          </Button>
                        )}
                      </div>
                    )}
                  </div>
                </CardHeader>
                <CardContent className="p-4">
                  {editingSplit ? (
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 text-xs">
                      <label className="space-y-1">
                        <span className="font-semibold text-slate-600">Equal Share (%)</span>
                        <input
                          type="number"
                          min="0"
                          max="100"
                          value={splitForm.equal_share_split}
                          onChange={e => {
                            const eq = Number(e.target.value);
                            setSplitForm({ ...splitForm, equal_share_split: eq, contribution_share_split: 100 - eq });
                          }}
                          className="w-full h-8 px-2 font-mono font-bold border border-slate-300 rounded"
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="font-semibold text-slate-600">Contribution Share (%)</span>
                        <input
                          type="number"
                          min="0"
                          max="100"
                          value={splitForm.contribution_share_split}
                          onChange={e => {
                            const ct = Number(e.target.value);
                            setSplitForm({ ...splitForm, contribution_share_split: ct, equal_share_split: 100 - ct });
                          }}
                          className="w-full h-8 px-2 font-mono font-bold border border-slate-300 rounded"
                        />
                      </label>
                      <label className="space-y-1">
                        <span className="font-semibold text-slate-600">Min Day Factor (%)</span>
                        <input
                          type="number"
                          min="0"
                          max="100"
                          value={splitForm.min_eligible_days_factor}
                          onChange={e => setSplitForm({ ...splitForm, min_eligible_days_factor: Number(e.target.value) })}
                          className="w-full h-8 px-2 font-mono font-bold border border-slate-300 rounded"
                        />
                      </label>
                      <label className="flex items-center gap-2 pt-5 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={splitForm.require_probation_completed}
                          onChange={e => setSplitForm({ ...splitForm, require_probation_completed: e.target.checked })}
                        />
                        <span className="font-semibold text-slate-700">Exclude Trainees / Probation</span>
                      </label>
                      <label className="flex items-center gap-2 pt-5 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={splitForm.exclude_suspended_employees}
                          onChange={e => setSplitForm({ ...splitForm, exclude_suspended_employees: e.target.checked })}
                        />
                        <span className="font-semibold text-slate-700">Exclude Suspended Staff</span>
                      </label>
                    </div>
                  ) : (
                    <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs">
                      <div className="p-2.5 rounded-lg bg-blue-50 border border-blue-100">
                        <div className="text-[10px] uppercase font-semibold text-blue-700">Equal Share</div>
                        <div className="text-lg font-black font-mono text-blue-900">{Math.round((policyConfig?.equal_share_split ?? 0.30) * 100)}%</div>
                      </div>
                      <div className="p-2.5 rounded-lg bg-teal-50 border border-teal-100">
                        <div className="text-[10px] uppercase font-semibold text-teal-700">Contribution Share</div>
                        <div className="text-lg font-black font-mono text-teal-900">{Math.round((policyConfig?.contribution_share_split ?? 0.70) * 100)}%</div>
                      </div>
                      <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                        <div className="text-[10px] uppercase font-semibold text-slate-500">Min Day Factor</div>
                        <div className="text-lg font-black font-mono text-slate-900">{Math.round((policyConfig?.eligibility_rules?.min_eligible_days_factor ?? 0.50) * 100)}%</div>
                      </div>
                      <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                        <div className="text-[10px] uppercase font-semibold text-slate-500">Trainee Probation Gate</div>
                        <div className="text-sm font-bold text-slate-900 mt-0.5">
                          {policyConfig?.eligibility_rules?.require_probation_completed ? 'Probation Required' : 'Eligible (Pro-Rated)'}
                        </div>
                      </div>
                      <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                        <div className="text-[10px] uppercase font-semibold text-slate-500">Suspended Rule</div>
                        <div className="text-sm font-bold text-slate-900 mt-0.5">
                          {policyConfig?.eligibility_rules?.exclude_suspended_employees !== false ? 'Excluded (₹0)' : 'Allowed'}
                        </div>
                      </div>
                    </div>
                  )}
                </CardContent>
              </Card>

              {/* Section 1: Role Contribution Assessment Matrix (RCW) + Value Weights */}
              <Card className="border-slate-200 bg-white shadow-xs">
                <CardHeader className="pb-3 border-b border-slate-100">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                    <div>
                      <CardTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
                        <Sliders className="h-5 w-5 text-emerald-600" /> 1. Role Family – Weighted Score and RCW
                      </CardTitle>
                      <CardDescription className="text-xs text-slate-500">
                        RCW Formula: <strong className="font-mono text-slate-700">RCW = 0.4 + (0.2 × Weighted Score)</strong>. Edit F1–F5 scores or factor weights anytime.
                      </CardDescription>
                    </div>

                    {isAdminOrHr && (
                      <div className="flex items-center gap-2 flex-wrap">
                        {editingWeights ? (
                          <>
                            <Button size="sm" onClick={handleSaveValueWeights} className="h-8 bg-emerald-600 text-white text-xs font-semibold">
                              Save Factor Weights
                            </Button>
                            <Button variant="ghost" size="sm" onClick={() => setEditingWeights(false)} className="h-8 text-xs">
                              Cancel
                            </Button>
                          </>
                        ) : (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => openWeightsEditor()}
                            className="h-8 text-xs font-semibold"
                          >
                            Edit Factor Weights
                          </Button>
                        )}
                        {policyConfig?.has_pending_assessments && (
                          <Button
                            size="sm"
                            onClick={handleApproveAllPending}
                            className="h-8 bg-emerald-600 text-white text-xs font-semibold"
                          >
                            Approve All Proposed Calibrations
                          </Button>
                        )}
                      </div>
                    )}
                  </div>

                  {editingWeights && (
                    <div className="mt-3 p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-2">
                      <div className="flex items-center justify-between text-[11px] text-slate-600">
                        <span>
                          Drag any slider or enter a share (%) — the other factor percentages automatically adjust to keep the total at <strong>100% (1.00)</strong>.
                        </span>
                        <button
                          type="button"
                          onClick={() => openWeightsEditor(DEFAULT_VALUE_FACTOR_WEIGHTS)}
                          className="text-emerald-700 font-semibold hover:underline"
                        >
                          Reset Default (30/25/15/15/15)
                        </button>
                      </div>
                      <div className="grid grid-cols-2 sm:grid-cols-6 gap-3 text-xs items-end">
                        {['F1', 'F2', 'F3', 'F4', 'F5'].map(fk => {
                          const pctVal = Math.round(Number(weightsForm[fk] || 0) * 10000) / 100;
                          const displayStr = weightPctStrings[fk] !== undefined ? weightPctStrings[fk] : String(pctVal);
                          return (
                            <label key={fk} className="space-y-1">
                              <span className="font-semibold text-slate-600 flex items-center justify-between">
                                <span>{fk} Share (%)</span>
                                <span className="text-[10px] font-mono text-slate-400">{Number(weightsForm[fk] || 0).toFixed(2)}</span>
                              </span>
                              <div className="relative">
                                <input
                                  type="number"
                                  step="1"
                                  min="0"
                                  max="100"
                                  value={displayStr}
                                  onChange={e => handleWeightPctChange(fk, e.target.value)}
                                  onBlur={() => {
                                    if (weightPctStrings[fk] === '') handleWeightPctChange(fk, '0');
                                  }}
                                  className="w-full h-8 px-2 pr-6 font-mono font-bold border border-slate-300 rounded bg-white"
                                />
                                <span className="absolute right-2 top-1.5 text-[11px] text-slate-400 font-mono">%</span>
                              </div>
                              <input
                                type="range"
                                min="0"
                                max="100"
                                step="1"
                                value={pctVal}
                                onChange={e => handleWeightPctChange(fk, e.target.value)}
                                className="w-full accent-emerald-600 h-1.5 cursor-pointer"
                              />
                            </label>
                          );
                        })}
                        <div className="text-right font-mono font-bold text-emerald-700 pb-2">
                          <div>Total: {(((weightsForm.F1 || 0) + (weightsForm.F2 || 0) + (weightsForm.F3 || 0) + (weightsForm.F4 || 0) + (weightsForm.F5 || 0)) * 100).toFixed(0)}%</div>
                          <div className="text-[10px] text-slate-500">({((weightsForm.F1 || 0) + (weightsForm.F2 || 0) + (weightsForm.F3 || 0) + (weightsForm.F4 || 0) + (weightsForm.F5 || 0)).toFixed(2)})</div>
                        </div>
                      </div>
                    </div>
                  )}
                </CardHeader>

                <CardContent className="p-0 overflow-x-auto">
                  {(() => {
                    const activeWeights = editingWeights ? weightsForm : (policyConfig?.value_factor_weights || DEFAULT_VALUE_FACTOR_WEIGHTS);
                    const fmtPct = (w) => {
                      const p = Math.round(Number(w || 0) * 10000) / 100;
                      return Number.isInteger(p) ? `${p}%` : `${p.toFixed(1)}%`;
                    };
                    return (
                      <table className="w-full text-xs text-left border-collapse">
                        <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 text-[11px] uppercase tracking-wider">
                          <tr>
                            <th className="p-3">Role Family</th>
                            {['F1', 'F2', 'F3', 'F4', 'F5'].map(fk => (
                              <th key={fk} className="p-3 text-center">
                                {isAdminOrHr ? (
                                  <button
                                    type="button"
                                    onClick={() => openWeightsEditor()}
                                    title="Click to adjust F1–F5 column percentage weights (auto-balances to 100%)"
                                    className="inline-flex items-center gap-1 hover:text-emerald-700 underline decoration-dotted underline-offset-2"
                                  >
                                    {fk} ({fmtPct(activeWeights[fk])})
                                  </button>
                                ) : (
                                  <span>{fk} ({fmtPct(activeWeights[fk])})</span>
                                )}
                              </th>
                            ))}
                            <th className="p-3 text-center">Weighted Score</th>
                            <th className="p-3 text-center font-bold">RCW</th>
                            <th className="p-3 text-center">Status</th>
                            <th className="p-3 text-center">Action</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {Object.entries(policyConfig?.rcw_matrix || {}).map(([rKey, rData]) => {
                            const isPending = !rData.is_assessed || rData.rcw === null;
                            const isEditing = editingRoleKey === rKey;
                            const liveWs =
                              (Number(roleFactors.F1 || 0) * activeWeights.F1) +
                              (Number(roleFactors.F2 || 0) * activeWeights.F2) +
                              (Number(roleFactors.F3 || 0) * activeWeights.F3) +
                              (Number(roleFactors.F4 || 0) * activeWeights.F4) +
                              (Number(roleFactors.F5 || 0) * activeWeights.F5);
                            const previewWs = rData.F1 !== null && rData.F1 !== undefined
                              ? (rData.F1 * activeWeights.F1) +
                                (rData.F2 * activeWeights.F2) +
                                (rData.F3 * activeWeights.F3) +
                                (rData.F4 * activeWeights.F4) +
                                (rData.F5 * activeWeights.F5)
                              : rData.weighted_score;
                            const previewRcw = previewWs !== null && previewWs !== undefined ? (0.4 + 0.2 * previewWs) : rData.rcw;

                            return (
                              <tr key={rKey} className={`hover:bg-slate-50 transition-colors ${isPending ? 'bg-amber-50/40' : ''}`}>
                                <td className="p-3">
                                  <div className="font-bold text-slate-900">{rData.name}</div>
                                  <div className="text-[10px] text-slate-400">{rData.roles_included}</div>
                                </td>

                                {isEditing ? (
                                  <>
                                    {['F1', 'F2', 'F3', 'F4', 'F5'].map(f => (
                                      <td key={f} className="p-2 text-center">
                                        <select
                                          value={Number(roleFactors[f]) || 1}
                                          onChange={e => setRoleFactors({ ...roleFactors, [f]: Number(e.target.value) })}
                                          className="w-14 h-7 text-center font-mono font-bold border border-slate-300 rounded bg-white"
                                        >
                                          {[1, 2, 3, 4, 5].map(val => (
                                            <option key={val} value={val}>{val}</option>
                                          ))}
                                        </select>
                                      </td>
                                    ))}
                                    <td className="p-3 text-center font-mono font-bold text-slate-500">
                                      {liveWs.toFixed(2)}
                                    </td>
                                    <td className="p-3 text-center font-mono font-black text-emerald-700">
                                      {(0.4 + 0.2 * liveWs).toFixed(2)}
                                    </td>
                                    <td className="p-3 text-center">
                                      <Badge className="bg-amber-100 text-amber-800 text-[10px]">Editing</Badge>
                                    </td>
                                    <td className="p-3 text-center">
                                      <div className="flex items-center justify-center gap-1">
                                        <Button size="sm" onClick={() => handleSaveAssessment(rKey)} className="h-7 px-2 text-xs bg-emerald-600 text-white">Save</Button>
                                        <Button variant="ghost" size="sm" onClick={() => setEditingRoleKey(null)} className="h-7 px-2 text-xs">✕</Button>
                                      </div>
                                    </td>
                                  </>
                                ) : (
                                  <>
                                    <td className="p-3 text-center font-mono">{rData.F1 ?? '—'}</td>
                                    <td className="p-3 text-center font-mono">{rData.F2 ?? '—'}</td>
                                    <td className="p-3 text-center font-mono">{rData.F3 ?? '—'}</td>
                                    <td className="p-3 text-center font-mono">{rData.F4 ?? '—'}</td>
                                    <td className="p-3 text-center font-mono">{rData.F5 ?? '—'}</td>
                                    <td className="p-3 text-center font-mono font-semibold text-slate-700">
                                      {previewWs !== null && previewWs !== undefined ? Number(previewWs).toFixed(2) : '—'}
                                    </td>
                                    <td className="p-3 text-center font-mono font-black text-emerald-800 text-sm">
                                      {previewRcw !== null && previewRcw !== undefined ? Number(previewRcw).toFixed(2) : '—'}
                                    </td>
                                    <td className="p-3 text-center">
                                      <Badge className={`text-[10px] ${rData.is_assessed ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-900 border-amber-300'}`}>
                                        {rData.assessment_status || 'PENDING'}
                                      </Badge>
                                    </td>
                                    <td className="p-3 text-center">
                                      <Button
                                        variant="outline"
                                        size="sm"
                                        onClick={() => {
                                          setEditingRoleKey(rKey);
                                          const proposed = policyConfig?.proposed_assessments?.[rKey] || { F1: 3, F2: 3, F3: 3, F4: 3, F5: 3 };
                                          setRoleFactors({
                                            F1: rData.F1 || proposed.F1,
                                            F2: rData.F2 || proposed.F2,
                                            F3: rData.F3 || proposed.F3,
                                            F4: rData.F4 || proposed.F4,
                                            F5: rData.F5 || proposed.F5,
                                          });
                                        }}
                                        className="h-7 px-2 text-xs text-slate-700"
                                      >
                                        {isPending ? 'Assess & Calibrate' : 'Edit'}
                                      </Button>
                                    </td>
                                  </>
                                )}
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    );
                  })()}
                </CardContent>
              </Card>

              {/* Section 2: D4. Level Factor Rules (Editable) */}
              <Card className="border-slate-200 bg-white shadow-xs">
                <CardHeader className="pb-3 border-b border-slate-100">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                    <div>
                      <CardTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
                        <Layers className="h-5 w-5 text-emerald-600" /> D4. Level Factor (Position Hierarchy & Multipliers)
                      </CardTitle>
                      <CardDescription className="text-xs text-slate-500">
                        Auto-allotted by employee designation/role (or overridden per employee in the Ledger). Admin can edit factors, titles, keywords, and eligibility.
                      </CardDescription>
                    </div>
                    {isAdminOrHr && (
                      <div className="flex items-center gap-2 flex-wrap">
                        {editingLevels ? (
                          <>
                            <Button size="sm" onClick={handleSaveLevelFactors} className="h-8 bg-emerald-600 text-white text-xs font-semibold">
                              Save Level Rules
                            </Button>
                            <Button variant="ghost" size="sm" onClick={() => setEditingLevels(false)} className="h-8 text-xs">
                              Cancel
                            </Button>
                          </>
                        ) : (
                          <>
                            <Button
                              size="sm"
                              onClick={() => setShowAddLevel(!showAddLevel)}
                              className="h-8 bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold"
                              data-testid="add-growth-level-btn"
                            >
                              <Plus className="h-3.5 w-3.5 mr-1" /> Add Level
                            </Button>
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => {
                                setShowAddLevel(false);
                                const current = (policyConfig?.level_factors || DEFAULT_LEVEL_FACTORS).map(lf => ({
                                  ...lf,
                                  is_eligible: lf.is_eligible !== undefined ? lf.is_eligible : lf.level_code !== 'Not Eligible',
                                  keywordsText: Array.isArray(lf.match_keywords) ? lf.match_keywords.join(', ') : '',
                                }));
                                setLevelsForm(current);
                                setEditingLevels(true);
                              }}
                              className="h-8 text-xs font-semibold"
                              data-testid="edit-growth-levels-btn"
                            >
                              Edit Level Rules
                            </Button>
                          </>
                        )}
                      </div>
                    )}
                  </div>
                </CardHeader>
                {showAddLevel && isAdminOrHr && (
                  <form
                    onSubmit={handleCreateLevel}
                    className="p-4 bg-teal-50/70 border-b border-teal-200 space-y-3 text-xs"
                    data-testid="add-growth-level-form"
                  >
                    <div className="flex items-center justify-between">
                      <div>
                        <p className="font-bold text-teal-950 text-xs">Add New Growth Pool Level (Auto-syncs to Employee Roles & Profiles)</p>
                        <p className="text-[11px] text-teal-800">Configure the level code, typical titles, factor multiplier, auto-match keywords, and pool eligibility.</p>
                      </div>
                      <Button type="button" variant="ghost" size="sm" onClick={() => setShowAddLevel(false)} className="h-7 text-xs">
                        Close
                      </Button>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">Level Code *</label>
                        <input
                          type="text"
                          value={addLevelForm.level_code}
                          onChange={e => setAddLevelForm({ ...addLevelForm, level_code: e.target.value })}
                          placeholder="e.g. L4, M1, Lead+"
                          className="w-full h-8 px-2.5 border border-slate-300 rounded bg-white font-mono font-bold text-slate-900"
                          data-testid="new-level-code-input"
                          required
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">Typical Titles / Level Name *</label>
                        <input
                          type="text"
                          value={addLevelForm.level_name}
                          onChange={e => setAddLevelForm({ ...addLevelForm, level_name: e.target.value })}
                          placeholder="e.g. AVP, Senior Manager, Principal"
                          className="w-full h-8 px-2.5 border border-slate-300 rounded bg-white text-slate-900"
                          data-testid="new-level-name-input"
                          required
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">Level Factor Multiplier</label>
                        <input
                          type="number"
                          step="0.05"
                          min="0"
                          disabled={!addLevelForm.is_eligible}
                          value={addLevelForm.is_eligible ? addLevelForm.level_factor : 0}
                          onChange={e => setAddLevelForm({ ...addLevelForm, level_factor: e.target.value })}
                          className="w-full h-8 px-2.5 border border-slate-300 rounded bg-white font-mono font-bold text-slate-900 disabled:bg-slate-100"
                          data-testid="new-level-factor-input"
                        />
                      </div>
                      <div className="flex flex-col justify-end">
                        <label className="flex items-center gap-2 h-8 px-2.5 bg-white border border-slate-300 rounded cursor-pointer font-semibold text-slate-700">
                          <input
                            type="checkbox"
                            checked={Boolean(addLevelForm.is_eligible)}
                            onChange={e => setAddLevelForm({ ...addLevelForm, is_eligible: e.target.checked })}
                            data-testid="new-level-eligible-checkbox"
                          />
                          Eligible for Growth Pool
                        </label>
                      </div>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">Position Match Keywords (comma-separated)</label>
                        <input
                          type="text"
                          value={addLevelForm.match_keywords}
                          onChange={e => setAddLevelForm({ ...addLevelForm, match_keywords: e.target.value })}
                          placeholder="e.g. principal, avp, senior manager"
                          className="w-full h-8 px-2.5 border border-slate-300 rounded bg-white font-mono text-slate-900"
                          data-testid="new-level-keywords-input"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-slate-700 mb-1">Description / Notes (optional)</label>
                        <input
                          type="text"
                          value={addLevelForm.description}
                          onChange={e => setAddLevelForm({ ...addLevelForm, description: e.target.value })}
                          placeholder="Optional policy notes for this level"
                          className="w-full h-8 px-2.5 border border-slate-300 rounded bg-white text-slate-900"
                          data-testid="new-level-description-input"
                        />
                      </div>
                    </div>
                    <div className="flex justify-end gap-2 pt-1">
                      <Button type="button" variant="ghost" size="sm" onClick={() => setShowAddLevel(false)} className="h-8 text-xs">
                        Cancel
                      </Button>
                      <Button type="submit" size="sm" disabled={addingLevel} className="h-8 bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold" data-testid="save-new-level-btn">
                        {addingLevel ? 'Creating...' : 'Save & Sync Level'}
                      </Button>
                    </div>
                  </form>
                )}
                <CardContent className="p-0 overflow-x-auto">
                  <table className="w-full text-xs text-left border-collapse">
                    <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 text-[11px] uppercase tracking-wider">
                      <tr>
                        <th className="p-3">Level</th>
                        <th className="p-3">Typical Titles</th>
                        <th className="p-3">Position Match Keywords</th>
                        <th className="p-3 text-center">Eligible</th>
                        <th className="p-3 text-right">Level Factor</th>
                        {isAdminOrHr && <th className="p-3 text-right">Actions</th>}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {editingLevels ? (
                        levelsForm.map((lf, idx) => (
                          <tr key={lf.level_code} className="bg-amber-50/20">
                            <td className="p-2.5 font-bold font-mono text-slate-900 whitespace-nowrap">{lf.level_code}</td>
                            <td className="p-2.5">
                              <input
                                type="text"
                                value={lf.level_name}
                                onChange={e => {
                                  const next = [...levelsForm];
                                  next[idx] = { ...lf, level_name: e.target.value };
                                  setLevelsForm(next);
                                }}
                                className="w-full h-8 px-2 text-xs border border-slate-300 rounded bg-white"
                              />
                            </td>
                            <td className="p-2.5">
                              <input
                                type="text"
                                value={lf.keywordsText || ''}
                                onChange={e => {
                                  const next = [...levelsForm];
                                  next[idx] = { ...lf, keywordsText: e.target.value, match_keywords: undefined };
                                  setLevelsForm(next);
                                }}
                                placeholder="comma-separated keywords"
                                className="w-full h-8 px-2 text-xs font-mono border border-slate-300 rounded bg-white"
                              />
                            </td>
                            <td className="p-2.5 text-center">
                              <input
                                type="checkbox"
                                checked={Boolean(lf.is_eligible)}
                                onChange={e => {
                                  const next = [...levelsForm];
                                  next[idx] = { ...lf, is_eligible: e.target.checked };
                                  setLevelsForm(next);
                                }}
                              />
                            </td>
                            <td className="p-2.5 text-right">
                              <input
                                type="number"
                                step="0.05"
                                min="0"
                                disabled={!lf.is_eligible}
                                value={lf.is_eligible ? lf.level_factor : 0}
                                onChange={e => {
                                  const next = [...levelsForm];
                                  next[idx] = { ...lf, level_factor: Number(e.target.value) };
                                  setLevelsForm(next);
                                }}
                                className="w-20 h-8 px-2 text-right font-mono font-bold border border-slate-300 rounded bg-white disabled:bg-slate-100"
                              />
                            </td>
                            {isAdminOrHr && (
                              <td className="p-2.5 text-right">
                                {!['l1', 'l2', 'l3', 'not eligible'].includes(String(lf.level_code || '').toLowerCase()) ? (
                                  <button
                                    type="button"
                                    onClick={() => handleDeleteCustomLevel(lf.level_code)}
                                    className="text-rose-600 hover:text-rose-800 p-1 rounded hover:bg-rose-50"
                                    title={`Delete custom level ${lf.level_code}`}
                                  >
                                    <Trash2 className="h-3.5 w-3.5" />
                                  </button>
                                ) : (
                                  <span className="text-[10px] text-slate-400">Core</span>
                                )}
                              </td>
                            )}
                          </tr>
                        ))
                      ) : (
                        (policyConfig?.level_factors || DEFAULT_LEVEL_FACTORS).map(lf => {
                          const isElig = lf.is_eligible !== undefined ? lf.is_eligible : lf.level_code !== 'Not Eligible';
                          const isCustom = !['l1', 'l2', 'l3', 'not eligible'].includes(String(lf.level_code || '').toLowerCase());
                          return (
                            <tr key={lf.level_code} className={!isElig ? 'bg-rose-50/40' : ''}>
                              <td className={`p-3 font-bold font-mono whitespace-nowrap ${!isElig ? 'text-rose-700' : 'text-slate-900'}`}>
                                {lf.level_code === 'Not Eligible' ? 'Director / Owner' : lf.level_code}
                              </td>
                              <td className="p-3 text-slate-700">
                                <div>{lf.level_name}</div>
                                {lf.description && <div className="text-[10px] text-slate-400">{lf.description}</div>}
                              </td>
                              <td className="p-3 text-[11px] font-mono text-slate-500">
                                {(lf.match_keywords || []).join(', ') || '—'}
                              </td>
                              <td className="p-3 text-center">
                                <Badge className={`text-[10px] ${isElig ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-800'}`}>
                                  {isElig ? 'Yes' : 'Not Eligible'}
                                </Badge>
                              </td>
                              <td className={`p-3 text-right font-mono font-bold ${!isElig ? 'text-rose-700' : 'text-emerald-700'}`}>
                                {!isElig || Number(lf.level_factor) === 0 ? 'Not applicable' : Number(lf.level_factor).toFixed(2)}
                              </td>
                              {isAdminOrHr && (
                                <td className="p-3 text-right">
                                  {isCustom ? (
                                    <button
                                      type="button"
                                      onClick={() => handleDeleteCustomLevel(lf.level_code)}
                                      className="text-rose-600 hover:text-rose-800 p-1 rounded hover:bg-rose-50"
                                      title={`Delete custom level ${lf.level_code}`}
                                      data-testid={`delete-level-${lf.level_code}`}
                                    >
                                      <Trash2 className="h-3.5 w-3.5" />
                                    </button>
                                  ) : (
                                    <span className="text-[10px] text-slate-400">Core</span>
                                  )}
                                </td>
                              )}
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </CardContent>
              </Card>

              {/* Section 3: D5. Scorecard Structure & Performance Multiplier Slabs (Editable) */}
              <Card className="border-slate-200 bg-white shadow-xs">
                <CardHeader className="pb-3 border-b border-slate-100">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                    <div>
                      <CardTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
                        <Award className="h-5 w-5 text-emerald-600" /> D5. Scorecard Structure & Performance Multiplier Slabs
                      </CardTitle>
                      <CardDescription className="text-xs text-slate-500">
                        Quarterly scorecard blocks (must total 100 points) and score-to-multiplier & Equal Share eligibility mapping.
                      </CardDescription>
                    </div>
                    {isAdminOrHr && (
                      <div className="flex items-center gap-2">
                        {editingScorecard ? (
                          <>
                            <Button size="sm" onClick={handleSaveScorecardRules} className="h-8 bg-emerald-600 text-white text-xs font-semibold">
                              Save Scorecard Rules
                            </Button>
                            <Button variant="ghost" size="sm" onClick={() => setEditingScorecard(false)} className="h-8 text-xs">
                              Cancel
                            </Button>
                          </>
                        ) : (
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => {
                              setStructureForm((policyConfig?.scorecard_structure || DEFAULT_SCORECARD_STRUCTURE).map(b => ({ ...b })));
                              setSlabsForm((policyConfig?.performance_multiplier_slabs || DEFAULT_PERFORMANCE_MULTIPLIERS).map(s => ({
                                ...s,
                                equal_share_eligible: s.equal_share_eligible !== undefined ? s.equal_share_eligible : s.multiplier > 0,
                              })));
                              setEditingScorecard(true);
                            }}
                            className="h-8 text-xs font-semibold"
                          >
                            Edit Scorecard & Slabs
                          </Button>
                        )}
                      </div>
                    )}
                  </div>
                </CardHeader>

                <CardContent className="p-4 grid grid-cols-1 lg:grid-cols-2 gap-6">
                  {/* Scorecard Structure (100 Points) */}
                  <div className="border border-slate-200 rounded-xl overflow-hidden">
                    <div className="bg-slate-50 px-3 py-2 border-b border-slate-200 flex items-center justify-between">
                      <span className="text-xs font-bold text-slate-800">Scorecard Structure (Total = 100)</span>
                      {editingScorecard && (
                        <span className={`text-[11px] font-mono font-bold ${
                          Math.abs(structureForm.reduce((acc, b) => acc + Number(b.weight || 0), 0) - 100) < 0.01
                            ? 'text-emerald-700'
                            : 'text-rose-600'
                        }`}>
                          Sum: {structureForm.reduce((acc, b) => acc + Number(b.weight || 0), 0)} / 100
                        </span>
                      )}
                    </div>
                    <table className="w-full text-xs text-left border-collapse">
                      <thead className="bg-slate-50/70 border-b border-slate-200 font-semibold text-slate-600 text-[11px]">
                        <tr>
                          <th className="p-2.5">Scorecard Block</th>
                          <th className="p-2.5 text-center">Weight</th>
                          <th className="p-2.5">Examples</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(editingScorecard ? structureForm : (policyConfig?.scorecard_structure || DEFAULT_SCORECARD_STRUCTURE)).map((b, idx) => (
                          <tr key={b.key}>
                            <td className="p-2.5 font-semibold text-slate-800">{b.name}</td>
                            <td className="p-2.5 text-center font-mono font-bold text-emerald-700">
                              {editingScorecard ? (
                                <input
                                  type="number"
                                  min="0"
                                  max="100"
                                  value={b.weight}
                                  onChange={e => handleStructureWeightChange(idx, e.target.value)}
                                  className="w-16 h-7 text-center font-mono font-bold border border-slate-300 rounded"
                                />
                              ) : (
                                b.weight
                              )}
                            </td>
                            <td className="p-2.5 text-[11px] text-slate-500">
                              {editingScorecard ? (
                                <input
                                  type="text"
                                  value={b.examples || ''}
                                  onChange={e => {
                                    const next = [...structureForm];
                                    next[idx] = { ...b, examples: e.target.value };
                                    setStructureForm(next);
                                  }}
                                  className="w-full h-7 px-2 text-[11px] border border-slate-300 rounded"
                                />
                              ) : (
                                b.examples
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {/* Performance Multiplier Slabs */}
                  <div className="border border-slate-200 rounded-xl overflow-hidden">
                    <div className="bg-slate-50 px-3 py-2 border-b border-slate-200 flex items-center justify-between">
                      <span className="text-xs font-bold text-slate-800">Quarterly Score & Performance Multiplier</span>
                      {editingScorecard && (
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setSlabsForm([...slabsForm, { grade: 'New', min_score: 0, max_score: 69, multiplier: 0, equal_share_eligible: false, label: 'Custom Band' }])}
                          className="h-6 px-2 text-[10px]"
                        >
                          + Add Slab
                        </Button>
                      )}
                    </div>
                    <table className="w-full text-xs text-left border-collapse">
                      <thead className="bg-slate-50/70 border-b border-slate-200 font-semibold text-slate-600 text-[11px]">
                        <tr>
                          <th className="p-2.5">Grade</th>
                          <th className="p-2.5">Quarterly Score</th>
                          <th className="p-2.5 text-center">Multiplier</th>
                          <th className="p-2.5 text-center">Equal Share</th>
                          {editingScorecard && <th className="p-2.5 text-center">Del</th>}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {(editingScorecard ? slabsForm : (policyConfig?.performance_multiplier_slabs || DEFAULT_PERFORMANCE_MULTIPLIERS)).map((s, idx) => {
                          const eqOk = s.equal_share_eligible !== undefined ? s.equal_share_eligible : s.multiplier > 0;
                          return (
                            <tr key={`${s.grade}-${idx}`} className={Number(s.multiplier) === 0 ? 'bg-rose-50/30' : ''}>
                              <td className="p-2.5 font-bold font-mono">
                                {editingScorecard ? (
                                  <input
                                    type="text"
                                    value={s.grade}
                                    onChange={e => {
                                      const next = [...slabsForm];
                                      next[idx] = { ...s, grade: e.target.value };
                                      setSlabsForm(next);
                                    }}
                                    className="w-12 h-7 px-1 text-center font-mono font-bold border border-slate-300 rounded"
                                  />
                                ) : (
                                  s.grade
                                )}
                              </td>
                              <td className="p-2.5 text-slate-700">
                                {editingScorecard ? (
                                  <div className="flex items-center gap-1">
                                    <input
                                      type="number"
                                      min="0"
                                      max="100"
                                      value={s.min_score}
                                      onChange={e => {
                                        const next = [...slabsForm];
                                        next[idx] = { ...s, min_score: Number(e.target.value) };
                                        setSlabsForm(next);
                                      }}
                                      className="w-14 h-7 px-1 text-center font-mono border border-slate-300 rounded"
                                    />
                                    <span>–</span>
                                    <input
                                      type="number"
                                      min="0"
                                      max="100"
                                      step="0.01"
                                      value={s.max_score}
                                      onChange={e => {
                                        const next = [...slabsForm];
                                        next[idx] = { ...s, max_score: Number(e.target.value) };
                                        setSlabsForm(next);
                                      }}
                                      className="w-16 h-7 px-1 text-center font-mono border border-slate-300 rounded"
                                    />
                                  </div>
                                ) : (
                                  `${s.min_score} to ${Math.floor(s.max_score)}`
                                )}
                              </td>
                              <td className="p-2.5 text-center font-mono font-bold text-emerald-700">
                                {editingScorecard ? (
                                  <input
                                    type="number"
                                    step="0.05"
                                    min="0"
                                    value={s.multiplier}
                                    onChange={e => {
                                      const next = [...slabsForm];
                                      next[idx] = { ...s, multiplier: Number(e.target.value) };
                                      setSlabsForm(next);
                                    }}
                                    className="w-16 h-7 px-1 text-center font-mono font-bold border border-slate-300 rounded"
                                  />
                                ) : (
                                  `${Number(s.multiplier).toFixed(2)}`
                                )}
                              </td>
                              <td className="p-2.5 text-center">
                                {editingScorecard ? (
                                  <input
                                    type="checkbox"
                                    checked={Boolean(eqOk)}
                                    onChange={e => {
                                      const next = [...slabsForm];
                                      next[idx] = { ...s, equal_share_eligible: e.target.checked };
                                      setSlabsForm(next);
                                    }}
                                  />
                                ) : (
                                  <Badge className={`text-[10px] ${eqOk ? 'bg-emerald-100 text-emerald-800' : 'bg-rose-100 text-rose-800'}`}>
                                    {eqOk ? 'Yes' : 'No'}
                                  </Badge>
                                )}
                              </td>
                              {editingScorecard && (
                                <td className="p-2.5 text-center">
                                  <button
                                    onClick={() => setSlabsForm(slabsForm.filter((_, i) => i !== idx))}
                                    className="text-rose-600 hover:text-rose-800 font-bold"
                                  >
                                    ✕
                                  </button>
                                </td>
                              )}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </CardContent>
              </Card>
            </div>
          )}

          {/* ──────────────────────────────────────────────────────────
              TAB 6: AUDIT & CHANGE HISTORY (DATE, DAY & TIME IST)
             ────────────────────────────────────────────────────────── */}
          {activeTab === 'audit' && (
            <div className="space-y-6">
              <Card className="border-slate-200 bg-white shadow-xs">
                <CardHeader className="pb-3 border-b border-slate-100">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                    <div>
                      <CardTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
                        <History className="h-5 w-5 text-emerald-600" /> Growth Pool Policy, Calculation & Override Audit History
                      </CardTitle>
                      <CardDescription className="text-xs text-slate-500">
                        Complete immutable trail of all rule edits, factor weights, level overrides, pool calculations, and workflow approvals with exact Date, Day, and Time (IST).
                      </CardDescription>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        type="text"
                        placeholder="Search user or change..."
                        value={auditSearch}
                        onChange={e => setAuditSearch(e.target.value)}
                        className="h-8 px-2.5 text-xs border border-slate-300 rounded-lg w-48 focus:outline-none focus:ring-1 focus:ring-emerald-500"
                      />
                      <select
                        value={auditCategoryFilter}
                        onChange={e => setAuditCategoryFilter(e.target.value)}
                        className="h-8 px-2 text-xs border border-slate-300 rounded-lg bg-white font-medium"
                      >
                        <option value="all">All Categories</option>
                        <option value="RCW Matrix">RCW Matrix</option>
                        <option value="Factor Weights">Factor Weights</option>
                        <option value="Level Factors">Level Factors</option>
                        <option value="Scorecard & Slabs">Scorecard & Slabs</option>
                        <option value="Split & Eligibility">Split & Eligibility</option>
                        <option value="Employee Level">Employee Level</option>
                        <option value="Company NRR Target">Company NRR Target</option>
                        <option value="Quarterly Expenses">Quarterly Expenses</option>
                        <option value="Pool Budget">Pool Budget</option>
                        <option value="Calculation">Calculation</option>
                        <option value="Workflow">Workflow</option>
                      </select>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={loadAuditHistory}
                        disabled={auditLoading}
                        className="h-8 text-xs font-semibold"
                      >
                        <RefreshCw className={`h-3.5 w-3.5 mr-1 ${auditLoading ? 'animate-spin' : ''}`} /> Refresh
                      </Button>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="p-0 overflow-x-auto">
                  {(() => {
                    const filteredLogs = auditLogs.filter(log => {
                      const matchCat = auditCategoryFilter === 'all' || log.category === auditCategoryFilter;
                      const q = auditSearch.trim().toLowerCase();
                      const matchSearch = !q ||
                        (log.summary || '').toLowerCase().includes(q) ||
                        (log.user_name || '').toLowerCase().includes(q) ||
                        (log.category || '').toLowerCase().includes(q) ||
                        (log.date || '').toLowerCase().includes(q) ||
                        (log.day_of_week || '').toLowerCase().includes(q);
                      return matchCat && matchSearch;
                    });

                    return (
                      <table className="w-full text-xs text-left border-collapse">
                        <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 text-[11px] uppercase tracking-wider">
                          <tr>
                            <th className="p-3">Date</th>
                            <th className="p-3">Day</th>
                            <th className="p-3">Time (IST)</th>
                            <th className="p-3">Category</th>
                            <th className="p-3">Changed By</th>
                            <th className="p-3">Change Summary</th>
                            <th className="p-3 text-center">Details</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {filteredLogs.length === 0 ? (
                            <tr>
                              <td colSpan={7} className="p-8 text-center text-slate-400">
                                {auditLoading ? 'Loading audit history...' : 'No audit entries match the current filter.'}
                              </td>
                            </tr>
                          ) : (
                            filteredLogs.map((log, idx) => {
                              const rowKey = log.id || `${log.timestamp}-${idx}`;
                              const isExpanded = expandedAuditId === rowKey;
                              return (
                                <Fragment key={rowKey}>
                                  <tr className="hover:bg-slate-50/80 transition-colors">
                                    <td className="p-3 font-mono font-semibold text-slate-800 whitespace-nowrap">
                                      {log.date || '—'}
                                    </td>
                                    <td className="p-3 text-slate-700 font-medium whitespace-nowrap">
                                      {log.day_of_week || '—'}
                                    </td>
                                    <td className="p-3 font-mono text-slate-600 whitespace-nowrap">
                                      {log.time_ist || '—'}
                                    </td>
                                    <td className="p-3 whitespace-nowrap">
                                      <Badge variant="outline" className="text-[10px] font-semibold bg-slate-50 text-slate-800">
                                        {log.category || log.action}
                                      </Badge>
                                    </td>
                                    <td className="p-3 whitespace-nowrap">
                                      <div className="font-semibold text-slate-900">{log.user_name || 'System'}</div>
                                      {log.user_role && (
                                        <div className="text-[10px] text-slate-400 font-mono">{log.user_role}</div>
                                      )}
                                    </td>
                                    <td className="p-3 text-slate-700">
                                      <div className="font-medium">{log.summary}</div>
                                      {log.pool_id && (
                                        <div className="text-[10px] text-slate-400 font-mono">Pool: {log.pool_id}</div>
                                      )}
                                    </td>
                                    <td className="p-3 text-center whitespace-nowrap">
                                      <Button
                                        variant="ghost"
                                        size="sm"
                                        onClick={() => setExpandedAuditId(isExpanded ? null : rowKey)}
                                        className="h-7 px-2 text-[11px] text-emerald-700 hover:bg-emerald-50"
                                      >
                                        {isExpanded ? 'Hide' : 'View'}
                                      </Button>
                                    </td>
                                  </tr>
                                  {isExpanded && (
                                    <tr className="bg-slate-50">
                                      <td colSpan={7} className="p-3 border-t border-slate-200">
                                        <div className="text-[11px] text-slate-500 mb-1 font-semibold">
                                          Full Audit Payload ({log.formatted_datetime || log.timestamp})
                                        </div>
                                        <pre className="p-2.5 rounded-lg bg-white border border-slate-200 text-[11px] font-mono text-slate-700 overflow-x-auto max-h-60">
                                          {JSON.stringify(log.details && Object.keys(log.details).length > 0 ? log.details : log, null, 2)}
                                        </pre>
                                      </td>
                                    </tr>
                                  )}
                                </Fragment>
                              );
                            })
                          )}
                        </tbody>
                      </table>
                    );
                  })()}
                </CardContent>
              </Card>

              {/* Selected Pool Workflow History */}
              <Card className="border-slate-200 bg-white shadow-xs">
                <CardHeader className="pb-3 border-b border-slate-100">
                  <CardTitle className="text-sm font-bold text-slate-900 flex items-center gap-2">
                    <Clock className="h-4 w-4 text-blue-600" /> Pool Workflow Timeline — {poolDetail?.title || selectedPoolId}
                  </CardTitle>
                </CardHeader>
                <CardContent className="p-0 overflow-x-auto">
                  <table className="w-full text-xs text-left border-collapse">
                    <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 text-[11px] uppercase tracking-wider">
                      <tr>
                        <th className="p-3">Date</th>
                        <th className="p-3">Day</th>
                        <th className="p-3">Time (IST)</th>
                        <th className="p-3">Stage</th>
                        <th className="p-3">Actor</th>
                        <th className="p-3">Note</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {[...(poolDetail?.workflow_history || [])].reverse().map((wf, idx) => (
                        <tr key={`${wf.timestamp}-${idx}`} className="hover:bg-slate-50">
                          <td className="p-3 font-mono font-semibold text-slate-800 whitespace-nowrap">{wf.date || '—'}</td>
                          <td className="p-3 text-slate-700 whitespace-nowrap">{wf.day_of_week || '—'}</td>
                          <td className="p-3 font-mono text-slate-600 whitespace-nowrap">{wf.time_ist || '—'}</td>
                          <td className="p-3 whitespace-nowrap">
                            <Badge className="bg-emerald-50 text-emerald-800 border-emerald-200 text-[10px]">
                              {wf.status_label || wf.status}
                            </Badge>
                          </td>
                          <td className="p-3 font-medium text-slate-800 whitespace-nowrap">{wf.user_name || 'System'}</td>
                          <td className="p-3 text-slate-600">{wf.note}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </CardContent>
              </Card>
            </div>
          )}

          {activeTab === 'policy_v11' && <PolicyV11Hub />}

          {/* ──────────────────────────────────────────────────────────
              TAB 5: INDIVIDUAL EMPLOYEE STATEMENT (PDF/PRINT VIEW)
             ────────────────────────────────────────────────────────── */}
          {activeTab === 'statement' && (
            <div className="space-y-4 max-w-4xl mx-auto">
              {/* Employee Selector for Statement */}
              <div className="bg-white p-3 rounded-xl border border-slate-200 flex items-center justify-between gap-3 text-xs">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-slate-700">Select Employee for Statement:</span>
                  <select
                    value={statementEmpId}
                    onChange={e => handleOpenStatement(e.target.value)}
                    className="h-8 px-2.5 text-xs font-medium border border-slate-300 rounded-md bg-white text-slate-800"
                  >
                    {(calculationData?.employees || []).map(emp => (
                      <option key={emp.employee_id} value={emp.employee_id}>
                        {emp.name} ({emp.employee_id} — {emp.department})
                      </option>
                    ))}
                  </select>
                </div>

                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => window.print()}
                  className="h-8 text-xs font-medium text-slate-700 border-slate-300 hover:bg-slate-50"
                >
                  <Printer className="h-4 w-4 mr-1.5 text-emerald-600" /> Print / Save PDF
                </Button>
              </div>

              {statementData ? (
                <Card className="border-slate-300 bg-white shadow-md p-8 space-y-6 print:border-none print:shadow-none print:p-0">
                  {/* Statement Header */}
                  <div className="border-b-2 border-slate-900 pb-4 flex items-center justify-between">
                    <div>
                      <h2 className="text-2xl font-black text-slate-900 tracking-tight">LEAMSS</h2>
                      <p className="text-xs uppercase font-bold tracking-widest text-slate-500">Shared Success Incentive Statement</p>
                    </div>
                    <div className="text-right">
                      <div className="text-sm font-bold text-slate-900">{statementData.pool_title}</div>
                      <div className="text-xs text-slate-500 font-mono">{statementData.period_label}</div>
                      <Badge className="bg-emerald-100 text-emerald-900 border-emerald-300 text-[10px] mt-1 font-bold">
                        Official Incentive Disbursement
                      </Badge>
                    </div>
                  </div>

                  {/* Employee Information */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 p-4 bg-slate-50 rounded-xl border border-slate-200 text-xs">
                    <div>
                      <div className="text-slate-400 font-medium">Employee Name:</div>
                      <div className="font-bold text-slate-900 text-sm">{statementData.employee?.name}</div>
                    </div>
                    <div>
                      <div className="text-slate-400 font-medium">Employee ID:</div>
                      <div className="font-bold text-slate-900 font-mono">{statementData.employee?.employee_id}</div>
                    </div>
                    <div>
                      <div className="text-slate-400 font-medium">Department:</div>
                      <div className="font-bold text-slate-900">{statementData.employee?.department}</div>
                    </div>
                    <div>
                      <div className="text-slate-400 font-medium">Designation / Grade:</div>
                      <div className="font-bold text-slate-900">{statementData.employee?.designation} ({statementData.employee?.level_code})</div>
                    </div>
                  </div>

                  {/* Four Factor Multipliers Breakdown */}
                  <div className="space-y-3">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-700">1. Contribution Point Components</h4>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs text-center font-mono">
                      <div className="p-3 bg-white rounded-lg border border-slate-200">
                        <div className="text-[10px] text-slate-400">Role Weight (RCW)</div>
                        <div className="text-base font-bold text-slate-900">{statementData.employee?.rcw}</div>
                        <div className="text-[9px] text-slate-400">5-Value Factor</div>
                      </div>
                      <div className="p-3 bg-white rounded-lg border border-slate-200">
                        <div className="text-[10px] text-slate-400">Level Factor</div>
                        <div className="text-base font-bold text-slate-900">{statementData.employee?.level_factor}</div>
                        <div className="text-[9px] text-slate-400">Grade: {statementData.employee?.level_code}</div>
                      </div>
                      <div className="p-3 bg-white rounded-lg border border-slate-200">
                        <div className="text-[10px] text-slate-400">Multiplier</div>
                        <div className="text-base font-bold text-slate-900">{statementData.employee?.performance_multiplier}x</div>
                        <div className="text-[9px] text-slate-400">Score: {statementData.employee?.quarterly_kpi_score}/100</div>
                      </div>
                      <div className="p-3 bg-white rounded-lg border border-slate-200">
                        <div className="text-[10px] text-slate-400">Eligible Days Factor</div>
                        <div className="text-base font-bold text-slate-900">{statementData.employee?.eligible_days_factor}</div>
                        <div className="text-[9px] text-slate-400">Legal Leave Safe</div>
                      </div>
                    </div>
                    <div className="p-2.5 bg-teal-50 border border-teal-200 rounded-lg text-xs font-mono text-teal-900">
                      {statementData.calculation_steps?.contribution_points_formula}
                    </div>
                  </div>

                  {/* Two-Part Incentive Payout */}
                  <div className="space-y-3">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-slate-700">2. Payout Calculation Breakdown</h4>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
                      {/* Equal Share 30% */}
                      <div className="p-4 bg-blue-50/70 border border-blue-200 rounded-xl space-y-2">
                        <div className="flex items-center justify-between font-bold text-blue-900">
                          <span>Equal Share (30% Pool)</span>
                          <span className="font-mono text-base">₹{statementData.employee?.equal_share_amount?.toLocaleString()}</span>
                        </div>
                        <p className="text-[11px] text-blue-800 leading-relaxed font-mono">
                          {statementData.calculation_steps?.equal_share_formula}
                        </p>
                      </div>

                      {/* Contribution Share 70% */}
                      <div className="p-4 bg-teal-50/70 border border-teal-200 rounded-xl space-y-2">
                        <div className="flex items-center justify-between font-bold text-teal-900">
                          <span>Contribution Share (70% Pool)</span>
                          <span className="font-mono text-base">₹{statementData.employee?.contribution_share_amount?.toLocaleString()}</span>
                        </div>
                        <p className="text-[11px] text-teal-800 leading-relaxed font-mono">
                          {statementData.calculation_steps?.contribution_share_formula}
                        </p>
                      </div>
                    </div>
                  </div>

                  {/* Final Payout Hero */}
                  <div className="p-5 bg-gradient-to-r from-emerald-50 via-teal-50 to-emerald-100 rounded-2xl border-2 border-emerald-300 flex items-center justify-between">
                    <div>
                      <div className="text-xs uppercase font-bold text-emerald-800 tracking-wider">Total Incentive Payable</div>
                      <p className="text-[11px] text-emerald-700 font-mono mt-0.5">
                        {statementData.calculation_steps?.final_formula}
                      </p>
                    </div>
                    <div className="text-right">
                      <div className="text-3xl font-black text-emerald-900 font-mono tracking-tight">
                        ₹{statementData.employee?.final_incentive_amount?.toLocaleString()}
                      </div>
                      <div className="text-[10px] text-emerald-700 font-bold uppercase mt-0.5">Disbursement Approved</div>
                    </div>
                  </div>

                  {/* Footer Signatures */}
                  <div className="pt-8 border-t border-slate-200 grid grid-cols-3 gap-4 text-center text-xs text-slate-500">
                    <div>
                      <div className="h-8 border-b border-slate-300 mb-1" />
                      <span className="font-semibold text-slate-700">HR Head Verification</span>
                    </div>
                    <div>
                      <div className="h-8 border-b border-slate-300 mb-1" />
                      <span className="font-semibold text-slate-700">Finance & Accounts Audit</span>
                    </div>
                    <div>
                      <div className="h-8 border-b border-slate-300 mb-1" />
                      <span className="font-semibold text-slate-700">Managing Director Approval</span>
                    </div>
                  </div>
                </Card>
              ) : (
                <div className="p-12 text-center text-slate-400 bg-white rounded-xl border border-slate-200">
                  Select an employee to view their incentive statement.
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════
          VIEW MODE 2: DEDICATED PERSONAL INCENTIVE VIEW
          (For Regular Employees OR Governance user viewing own statement)
         ══════════════════════════════════════════════════════════════ */}
      {(!hasGovernanceAccess || viewMode === 'personal') && (
        <div className="space-y-6">
          {/* Top Switcher Banner for Governance user in preview */}
          {hasGovernanceAccess && (
            <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl flex items-center justify-between text-xs text-emerald-900 shadow-2xs">
              <span className="font-medium">
                Viewing personal incentive breakdown for <strong>{currentUser.name}</strong>.
              </span>
              <Button
                size="sm"
                variant="outline"
                onClick={() => setViewMode('admin')}
                className="h-7 text-xs border-emerald-400 text-emerald-900 hover:bg-emerald-100"
              >
                ← Return to Overall & All Employees Master Console
              </Button>
            </div>
          )}

          {myRecord ? (
            <>
              {/* Company NRR Target Gate Banner (Employee Read-Only View) */}
              {poolDetail?.pool_budget_mode === 'nrr_surplus' && (() => {
                const nrr = poolDetail?.nrr_summary || {};
                const tgt = Number(nrr.company_target_nrr ?? 0);
                const act = Number(nrr.actual_nrr ?? 0);
                const pct = Number(nrr.nrr_achievement_pct ?? 0);
                const met = Boolean(nrr.nrr_gate_met);
                return (
                  <Card className={`border ${met ? 'border-emerald-200 bg-emerald-50/60' : 'border-amber-200 bg-amber-50/60'} shadow-xs`}>
                    <CardContent className="p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                      <div className="space-y-1">
                        <div className="flex items-center gap-2 text-xs font-bold text-slate-900">
                          <Target className="h-4 w-4 text-emerald-700" />
                          <span>Quarterly Company NRR Target: ₹{tgt.toLocaleString()}</span>
                          <Badge className={`text-[10px] ${met ? 'bg-emerald-600 text-white' : 'bg-amber-600 text-white'}`}>
                            {met ? 'Target Surpassed' : 'In Progress'}
                          </Badge>
                        </div>
                        <div className="text-[11px] text-slate-600 font-mono">
                          Actual NRR: ₹{act.toLocaleString()} ({pct.toFixed(1)}%) • Growth Pool: ₹{(poolDetail?.total_pool_amount ?? 0).toLocaleString()} ({nrr.nrr_pool_share_pct ?? 10}% of surplus)
                        </div>
                      </div>
                      {tgt > 0 && (
                        <div className="w-full sm:w-48">
                          <Progress value={Math.min(100, pct)} className="h-2" />
                        </div>
                      )}
                    </CardContent>
                  </Card>
                );
              })()}

              {/* Personal Hero Payout Card */}
              <div className="bg-gradient-to-br from-emerald-600 via-teal-700 to-emerald-800 text-white rounded-2xl p-6 sm:p-8 shadow-md relative overflow-hidden">
                <div className="absolute right-0 top-0 translate-x-12 -translate-y-8 w-64 h-64 bg-white/10 rounded-full blur-2xl pointer-events-none" />
                <div className="relative z-10 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-6">
                  <div className="space-y-2">
                    <div className="flex items-center gap-2">
                      <Badge className="bg-white/20 text-white border-none text-xs backdrop-blur-xs font-mono">
                        {poolDetail?.period_label || 'Q4 2026'}
                      </Badge>
                      <Badge className="bg-emerald-400 text-emerald-950 font-bold text-xs">
                        Eligible Employee
                      </Badge>
                    </div>
                    <h2 className="text-lg sm:text-xl font-medium text-emerald-100">
                      Your Shared Success Incentive Payout
                    </h2>
                    <div className="text-4xl sm:text-5xl font-black font-mono tracking-tight text-white">
                      ₹{myRecord.final_incentive_amount?.toLocaleString() || '0'}
                    </div>
                    <p className="text-xs text-emerald-100/80 max-w-lg leading-relaxed">
                      Calculated under the LEAMSS Shared Success Incentive Policy using the John Lewis Partnership 30:70 split formula.
                    </p>
                  </div>

                  <div className="bg-white/10 backdrop-blur-md rounded-xl p-4 border border-white/20 text-xs space-y-2 min-w-[220px]">
                    <div className="text-emerald-200 text-[11px] font-semibold uppercase tracking-wider">
                      Employee Information
                    </div>
                    <div className="font-bold text-sm text-white">{myRecord.name}</div>
                    <div className="text-emerald-100 text-xs font-mono">{myRecord.employee_id} • {myRecord.department}</div>
                    <div className="text-emerald-200 text-[11px]">
                      Grade: <span className="font-bold text-white">{myRecord.level_code}</span> ({myRecord.designation})
                    </div>
                    <div className="pt-1 border-t border-white/10 flex items-center justify-between text-[11px]">
                      <span>Quarterly KPI Score:</span>
                      <span className="font-bold font-mono text-white">{myRecord.quarterly_kpi_score}/100</span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Two-Part Distribution Breakdown: Equal Share (30%) + Contribution Share (70%) */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {/* 1. Equal Share (30%) */}
                <Card className="border-blue-200 bg-blue-50/50 shadow-xs">
                  <CardHeader className="pb-3 border-b border-blue-100">
                    <div className="flex items-center justify-between">
                      <CardTitle className="text-sm font-bold text-blue-950 flex items-center gap-2">
                        <Scale className="h-4 w-4 text-blue-600" /> 1. Equal Share (30% Pool)
                      </CardTitle>
                      <Badge className="bg-blue-600 text-white font-mono text-[10px]">John Lewis Model</Badge>
                    </div>
                    <CardDescription className="text-xs text-blue-800">
                      Shared equally among all employees, pro-rated strictly by your Eligible Days Factor.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="p-4 space-y-3">
                    <div className="text-3xl font-black text-blue-950 font-mono">
                      ₹{myRecord.equal_share_amount?.toLocaleString() || '0'}
                    </div>

                    <div className="p-3 bg-white rounded-xl border border-blue-200 text-xs font-mono space-y-1">
                      <div className="text-slate-500 text-[10px] uppercase font-semibold">Formula Applied</div>
                      <div className="text-blue-900 text-[11px] font-bold">
                        (30% × Total Pool) × (Your Day Factor / Sum of All Day Factors)
                      </div>
                      <div className="text-slate-600 text-[11px]">
                        ₹{poolDetail?.equal_share_pool?.toLocaleString() || '3,00,000'} × ({myRecord.eligible_days_factor} / {calculationData?.sum_eligible_days_factors || myRecord.eligible_days_factor})
                      </div>
                    </div>

                    <div className="text-[11px] text-blue-900 flex items-center gap-1.5">
                      <CheckCircle2 className="h-3.5 w-3.5 text-blue-600 shrink-0" />
                      <span>100% Legal Leave Safe: Approved leaves receive full credit with zero penalty.</span>
                    </div>
                  </CardContent>
                </Card>

                {/* 2. Contribution Share (70%) */}
                <Card className="border-teal-200 bg-teal-50/50 shadow-xs">
                  <CardHeader className="pb-3 border-b border-teal-100">
                    <div className="flex items-center justify-between">
                      <CardTitle className="text-sm font-bold text-teal-950 flex items-center gap-2">
                        <Award className="h-4 w-4 text-teal-600" /> 2. Contribution Share (70% Pool)
                      </CardTitle>
                      <Badge className="bg-teal-600 text-white font-mono text-[10px]">Impact Weighted</Badge>
                    </div>
                    <CardDescription className="text-xs text-teal-800">
                      Pro-rated in proportion to your Contribution Points (RCW × Level × Multiplier × Days).
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="p-4 space-y-3">
                    <div className="text-3xl font-black text-teal-950 font-mono">
                      ₹{myRecord.contribution_share_amount?.toLocaleString() || '0'}
                    </div>

                    <div className="p-3 bg-white rounded-xl border border-teal-200 text-xs font-mono space-y-1">
                      <div className="text-slate-500 text-[10px] uppercase font-semibold">Formula Applied</div>
                      <div className="text-teal-900 text-[11px] font-bold">
                        (70% × Total Pool) × (Your Contribution Points / Sum of All Contribution Points)
                      </div>
                      <div className="text-slate-600 text-[11px]">
                        ₹{poolDetail?.contribution_share_pool?.toLocaleString() || '7,00,000'} × ({myRecord.contribution_points} / {calculationData?.sum_contribution_points || myRecord.contribution_points})
                      </div>
                    </div>

                    <div className="text-[11px] text-teal-900 flex items-center gap-1.5">
                      <Sparkles className="h-3.5 w-3.5 text-teal-600 shrink-0" />
                      <span>Recognizes role responsibility, quarterly scorecard achievement, and seniority.</span>
                    </div>
                  </CardContent>
                </Card>
              </div>

              {/* Four Value Multiplier Factors */}
              <Card className="border-slate-200 bg-white shadow-xs">
                <CardHeader className="pb-3 border-b border-slate-100">
                  <CardTitle className="text-sm font-bold text-slate-900 flex items-center justify-between">
                    <span>Your Contribution Point Multiplier Factors</span>
                    <Badge variant="outline" className="font-mono text-xs text-emerald-800 bg-emerald-50">
                      Total CP: {myRecord.contribution_points} Points
                    </Badge>
                  </CardTitle>
                  <CardDescription className="text-xs text-slate-500">
                    Formula: Contribution Points = RCW × Level Factor × Performance Multiplier × Eligible Days Factor
                  </CardDescription>
                </CardHeader>
                <CardContent className="p-4">
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-center">
                    {/* RCW */}
                    <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-1">
                      <div className="text-[10px] text-slate-500 uppercase font-semibold">1. Role Weight (RCW)</div>
                      <div className="text-2xl font-black text-slate-900 font-mono">{myRecord.rcw}</div>
                      <div className="text-[10px] text-slate-500">{myRecord.department}</div>
                      <div className="text-[9px] text-slate-400">5-Value Factor Model</div>
                    </div>

                    {/* Level Factor */}
                    <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-1">
                      <div className="text-[10px] text-slate-500 uppercase font-semibold">2. Level Factor</div>
                      <div className="text-2xl font-black text-slate-900 font-mono">{myRecord.level_factor}</div>
                      <div className="text-[10px] text-slate-500">Grade: {myRecord.level_code}</div>
                      <div className="text-[9px] text-slate-400">Seniority Alignment</div>
                    </div>

                    {/* Multiplier */}
                    <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-1">
                      <div className="text-[10px] text-slate-500 uppercase font-semibold">3. Multiplier</div>
                      <div className="text-2xl font-black text-slate-900 font-mono">{myRecord.performance_multiplier}x</div>
                      <div className="text-[10px] text-slate-500">Grade {myRecord.performance_grade}</div>
                      <div className="text-[9px] text-slate-400">Score: {myRecord.quarterly_kpi_score}/100</div>
                    </div>

                    {/* Eligible Days Factor */}
                    <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-1">
                      <div className="text-[10px] text-slate-500 uppercase font-semibold">4. Days Factor</div>
                      <div className="text-2xl font-black text-slate-900 font-mono">{myRecord.eligible_days_factor}</div>
                      <div className="text-[10px] text-slate-500">Day Factor Credit</div>
                      <div className="text-[9px] text-emerald-600 font-medium">100% Leave Protected</div>
                    </div>
                  </div>

                  <div className="mt-4 p-3 bg-teal-50 border border-teal-200 rounded-xl text-center text-xs font-mono text-teal-900">
                    Points = {myRecord.role_points || Math.round((myRecord.rcw || 0) * (myRecord.level_factor || 0) * 100 / 5) * 5} (Role Points) × {myRecord.performance_multiplier} (Multiplier) × {myRecord.eligible_days_factor} (Days) = <strong>{myRecord.contribution_points} Points</strong>
                  </div>
                </CardContent>
              </Card>

              {/* Printable Official Statement Document */}
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                    <FileText className="h-4 w-4 text-emerald-600" /> Official Incentive Statement Document
                  </h3>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => window.print()}
                    className="h-8 text-xs font-medium text-slate-700 border-slate-300 hover:bg-slate-50"
                  >
                    <Printer className="h-3.5 w-3.5 mr-1.5 text-emerald-600" /> Print / Save Statement PDF
                  </Button>
                </div>

                {statementData && (
                  <Card className="border-slate-300 bg-white shadow-md p-6 sm:p-8 space-y-6 print:border-none print:shadow-none print:p-0">
                    <div className="border-b-2 border-slate-900 pb-4 flex items-center justify-between">
                      <div>
                        <h2 className="text-2xl font-black text-slate-900 tracking-tight">LEAMSS</h2>
                        <p className="text-xs uppercase font-bold tracking-widest text-slate-500">Shared Success Incentive Statement</p>
                      </div>
                      <div className="text-right">
                        <div className="text-sm font-bold text-slate-900">{statementData.pool_title}</div>
                        <div className="text-xs text-slate-500 font-mono">{statementData.period_label}</div>
                        <Badge className="bg-emerald-100 text-emerald-900 border-emerald-300 text-[10px] mt-1 font-bold">
                          Official Disbursement Record
                        </Badge>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 p-4 bg-slate-50 rounded-xl border border-slate-200 text-xs">
                      <div>
                        <div className="text-slate-400 font-medium">Employee Name:</div>
                        <div className="font-bold text-slate-900 text-sm">{statementData.employee?.name}</div>
                      </div>
                      <div>
                        <div className="text-slate-400 font-medium">Employee ID:</div>
                        <div className="font-bold text-slate-900 font-mono">{statementData.employee?.employee_id}</div>
                      </div>
                      <div>
                        <div className="text-slate-400 font-medium">Department:</div>
                        <div className="font-bold text-slate-900">{statementData.employee?.department}</div>
                      </div>
                      <div>
                        <div className="text-slate-400 font-medium">Designation / Grade:</div>
                        <div className="font-bold text-slate-900">{statementData.employee?.designation} ({statementData.employee?.level_code})</div>
                      </div>
                    </div>

                    <div className="p-4 bg-gradient-to-r from-emerald-50 to-teal-50 rounded-xl border border-emerald-200 flex items-center justify-between">
                      <div>
                        <div className="text-xs uppercase font-bold text-emerald-900">Total Net Incentive Payable</div>
                        <div className="text-[11px] text-emerald-700 font-mono mt-0.5">
                          {statementData.calculation_steps?.final_formula}
                        </div>
                      </div>
                      <div className="text-3xl font-black text-emerald-950 font-mono">
                        ₹{statementData.employee?.final_incentive_amount?.toLocaleString()}
                      </div>
                    </div>

                    <div className="pt-6 border-t border-slate-200 grid grid-cols-3 gap-4 text-center text-xs text-slate-500">
                      <div>
                        <div className="h-8 border-b border-slate-300 mb-1" />
                        <span className="font-semibold text-slate-700">HR Head Verification</span>
                      </div>
                      <div>
                        <div className="h-8 border-b border-slate-300 mb-1" />
                        <span className="font-semibold text-slate-700">Finance & Accounts Audit</span>
                      </div>
                      <div>
                        <div className="h-8 border-b border-slate-300 mb-1" />
                        <span className="font-semibold text-slate-700">Managing Director Approval</span>
                      </div>
                    </div>
                  </Card>
                )}
              </div>
            </>
          ) : (
            <Card className="border-slate-200 bg-white p-12 text-center shadow-xs">
              <Scale className="h-10 w-10 text-emerald-600 mx-auto mb-3" />
              <h3 className="font-bold text-slate-900 text-base">Incentive Calculation in Progress</h3>
              <p className="text-xs text-slate-500 max-w-md mx-auto mt-1">
                The quarterly Growth Pool is currently being reviewed by the Incentive Council and HR Head. Once calculations are completed, your statement will appear here.
              </p>
            </Card>
          )}
        </div>
      )}

      {/* ── MODAL: STEP-BY-STEP MATHEMATICAL BREAKDOWN ── */}
      {selectedEmpMath && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-xl w-full max-h-[85vh] flex flex-col shadow-2xl border border-slate-200 animate-in fade-in zoom-in-95">
            <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between">
              <div>
                <h3 className="font-bold text-slate-900 text-base flex items-center gap-2">
                  📐 Mathematical Calculation Derivation
                </h3>
                <p className="text-xs text-slate-500">
                  {selectedEmpMath.name} ({selectedEmpMath.department} — {selectedEmpMath.designation})
                </p>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setSelectedEmpMath(null)} className="h-8 w-8 p-0 rounded-full">
                ✕
              </Button>
            </div>

            <div className="p-6 space-y-4 text-xs overflow-y-auto">
              {/* Step 1: Contribution Points */}
              <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-1.5 font-mono">
                <div className="font-bold text-slate-800 text-xs">Step 1: Contribution Points Formula</div>
                <div className="text-[11px] text-slate-600 bg-white p-2 rounded border border-slate-200">
                  CP = RCW × Level Factor × Performance Multiplier × Eligible Days Factor
                </div>
                <div className="text-emerald-800 font-bold text-[11px]">
                  CP = {selectedEmpMath.rcw} × {selectedEmpMath.level_factor} × {selectedEmpMath.performance_multiplier} × {selectedEmpMath.eligible_days_factor} = {selectedEmpMath.contribution_points} Points
                </div>
              </div>

              {/* Step 2: Equal Share */}
              <div className="p-3.5 bg-blue-50/70 rounded-xl border border-blue-200 space-y-1.5 font-mono">
                <div className="font-bold text-blue-900 text-xs">Step 2: Equal Share (30% Pool)</div>
                <div className="text-[11px] text-blue-800 bg-white p-2 rounded border border-blue-200">
                  Equal Share = (30% × Pool) × (Employee Day Factor / Sum of All Day Factors)
                </div>
                <div className="text-blue-900 font-bold text-[11px]">
                  ₹{calculationData?.equal_share_pool?.toLocaleString()} × ({selectedEmpMath.eligible_days_factor} / {calculationData?.sum_eligible_days_factors}) = ₹{selectedEmpMath.equal_share_amount?.toLocaleString()}
                </div>
              </div>

              {/* Step 3: Contribution Share */}
              <div className="p-3.5 bg-teal-50/70 rounded-xl border border-teal-200 space-y-1.5 font-mono">
                <div className="font-bold text-teal-900 text-xs">Step 3: Contribution Share (70% Pool)</div>
                <div className="text-[11px] text-teal-800 bg-white p-2 rounded border border-teal-200">
                  Contribution Share = (70% × Pool) × (Employee CP / Sum of All CP)
                </div>
                <div className="text-teal-900 font-bold text-[11px]">
                  ₹{calculationData?.contribution_share_pool?.toLocaleString()} × ({selectedEmpMath.contribution_points} / {calculationData?.sum_contribution_points}) = ₹{selectedEmpMath.contribution_share_amount?.toLocaleString()}
                </div>
              </div>

              {/* Step 4: Final Total */}
              <div className="p-4 bg-emerald-100/70 rounded-xl border border-emerald-300 font-mono text-center space-y-1">
                <div className="text-[11px] text-emerald-800 font-bold">Step 4: Total Final Incentive</div>
                <div className="text-lg font-black text-emerald-950">
                  ₹{selectedEmpMath.equal_share_amount?.toLocaleString()} (Equal) + ₹{selectedEmpMath.contribution_share_amount?.toLocaleString()} (Contrib) = ₹{selectedEmpMath.final_incentive_amount?.toLocaleString()}
                </div>
              </div>
            </div>

            <div className="px-6 py-3 border-t border-slate-100 bg-slate-50 flex items-center justify-end">
              <Button size="sm" onClick={() => setSelectedEmpMath(null)}>
                Close
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ── MODAL: KPI CALCULATOR & EDIT ACTUALS ── */}
      {showKpiModal && (() => {
        const selectedPoolEmp = (calculationData?.employees || []).find(e => e.employee_id === kpiSelectedEmpId);
        const rawRolePts = Object.values(kpiForm).reduce(
          (acc, k) => acc + computeKpiMetricScore(k.type, k.max_points, k.target, k.actual),
          0
        );
        const roleMaxWeight = Number(kpiOverviewData?.score_card?.role_kpis_max ?? 50);
        const liveRolePts = Math.round(Math.min(roleMaxWeight, (Math.min(50, rawRolePts) / 50) * roleMaxWeight) * 10) / 10;
        const commonMax = Number(kpiOverviewData?.score_card?.common_kpis_max ?? 50);
        const rawCommonPts = commonKpiForm.reduce(
          (bAcc, block) => bAcc + (block.metrics || []).reduce(
            (mAcc, m) => mAcc + Math.max(0, Math.min(Number(m.max_points) || 0, Number(m.points_awarded) || 0)),
            0
          ),
          0
        );
        const commonPts = commonKpiForm.length > 0
          ? Math.round(Math.min(commonMax, rawCommonPts) * 10) / 10
          : Number(kpiOverviewData?.score_card?.common_kpis_points ?? 0);
        const liveTotalScore = Math.max(0, Math.min(100, Math.round((liveRolePts + commonPts) * 10) / 10));
        const liveSlab = resolvePerfSlab(liveTotalScore, policyConfig?.performance_multiplier_slabs);
        const liveCp = selectedPoolEmp
          ? Math.round(
              Number(selectedPoolEmp.rcw || 0) *
              Number(selectedPoolEmp.level_factor || 0) *
              liveSlab.multiplier *
              Number(selectedPoolEmp.eligible_days_factor || 0) * 10000
            ) / 10000
          : 0;

        return (
          <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4" data-testid="kpi-calculator-modal">
            <div className="bg-white rounded-2xl max-w-2xl w-full max-h-[90vh] flex flex-col shadow-2xl border border-slate-200 animate-in fade-in zoom-in-95">
              <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between gap-3">
                <div>
                  <h3 className="font-bold text-slate-900 text-base flex items-center gap-2">
                    <Calculator className="h-4 w-4 text-blue-600" /> Quarterly KPI Calculator & Calibration
                  </h3>
                  <p className="text-xs text-slate-500">
                    {kpiOverviewData?.period?.label || poolDetail?.period_label || 'Q4 2026'} • Role KPIs ({roleMaxWeight} pts) + Common KPIs ({commonMax} pts)
                  </p>
                </div>
                <Button variant="ghost" size="sm" onClick={() => setShowKpiModal(false)} className="h-8 w-8 p-0 rounded-full">
                  ✕
                </Button>
              </div>

              <div className="p-6 overflow-y-auto space-y-4 text-xs">
                {/* Employee Selector */}
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 bg-slate-50 rounded-xl border border-slate-200">
                  <div className="space-y-0.5">
                    <div className="text-[11px] font-semibold text-slate-500 uppercase">Select Employee</div>
                    <div className="text-xs font-bold text-slate-800">
                      {kpiOverviewData?.employee?.department || selectedPoolEmp?.department || 'Department'} • {selectedPoolEmp?.designation || 'Team Member'}
                    </div>
                  </div>
                  <select
                    value={kpiSelectedEmpId}
                    onChange={e => openKpiCalculator(e.target.value)}
                    disabled={kpiModalLoading || kpiModalSaving}
                    className="h-8 px-2.5 text-xs font-semibold border border-slate-300 rounded-lg bg-white text-slate-800 min-w-[220px]"
                    data-testid="kpi-emp-select"
                  >
                    {(calculationData?.employees || []).map(emp => (
                      <option key={emp.employee_id} value={emp.employee_id}>
                        {emp.name} ({emp.department} • {emp.quarterly_kpi_score}/100)
                      </option>
                    ))}
                  </select>
                </div>

                {kpiModalLoading ? (
                  <div className="py-10 text-center text-slate-500">Loading employee scorecard & KPI metrics...</div>
                ) : (
                  <>
                    {/* Live Score & Growth Pool Impact Preview */}
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                      <div className="p-3 rounded-xl border border-blue-200 bg-blue-50/70">
                        <div className="text-[10px] font-semibold text-blue-700 uppercase">Role KPIs</div>
                        <div className="text-lg font-black font-mono text-blue-950">
                          {liveRolePts}<span className="text-xs font-normal text-blue-700">/{roleMaxWeight}</span>
                        </div>
                      </div>
                      <div className="p-3 rounded-xl border border-slate-200 bg-slate-50">
                        <div className="text-[10px] font-semibold text-slate-500 uppercase">Common KPIs</div>
                        <div className="text-lg font-black font-mono text-slate-800">
                          {commonPts}<span className="text-xs font-normal text-slate-500">/{commonMax}</span>
                        </div>
                      </div>
                      <div className="p-3 rounded-xl border border-emerald-200 bg-emerald-50">
                        <div className="text-[10px] font-semibold text-emerald-700 uppercase">Total KPI Score</div>
                        <div className="text-lg font-black font-mono text-emerald-900">
                          {liveTotalScore}<span className="text-xs font-normal text-emerald-700">/100</span>
                        </div>
                      </div>
                      <div className="p-3 rounded-xl border border-teal-200 bg-teal-50">
                        <div className="text-[10px] font-semibold text-teal-700 uppercase">Grade & Multiplier</div>
                        <div className="text-lg font-black font-mono text-teal-950">
                          {liveSlab.grade} <span className="text-xs font-bold">({liveSlab.multiplier}x)</span>
                        </div>
                        <div className="text-[10px] font-mono text-teal-700">Est. CP: {liveCp}</div>
                      </div>
                    </div>

                    {/* Editable Role KPIs */}
                    <div className="space-y-2.5">
                      <div className="font-bold text-slate-800 text-xs flex items-center justify-between">
                        <span>1. Role KPIs (Editable Actuals & Targets)</span>
                        <span className="text-[11px] font-normal text-slate-500">50% achievement gate applies</span>
                      </div>
                      {Object.entries(kpiForm).map(([kKey, kData]) => {
                        const metricPts = computeKpiMetricScore(kData.type, kData.max_points, kData.target, kData.actual);
                        return (
                          <div key={kKey} className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-2">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-bold text-slate-800">{kData.label}</span>
                              <div className="flex items-center gap-1.5">
                                <Badge variant="outline" className="font-mono text-[10px] bg-white">
                                  {kData.type === 'lower' ? 'Lower is better' : kData.type === 'bool' ? 'Yes/No' : 'Higher is better'}
                                </Badge>
                                <Badge className="font-mono text-[10px] bg-emerald-100 text-emerald-900 border-emerald-200">
                                  {metricPts} / {kData.max_points} pts
                                </Badge>
                              </div>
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
                                  onChange={e => setKpiForm(prev => ({
                                    ...prev,
                                    [kKey]: { ...prev[kKey], target: e.target.value },
                                  }))}
                                  className="w-full h-8 px-2.5 text-xs font-mono font-semibold border border-slate-300 rounded-lg bg-white text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-500"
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
                                  onChange={e => setKpiForm(prev => ({
                                    ...prev,
                                    [kKey]: { ...prev[kKey], actual: e.target.value },
                                  }))}
                                  className="w-full h-8 px-2.5 text-xs font-mono font-semibold border border-slate-300 rounded-lg bg-white text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-500"
                                />
                              </div>
                            </div>
                          </div>
                        );
                      })}
                    </div>

                    {/* Common KPIs Editable Breakdown (50 pts) */}
                    {commonKpiForm.length > 0 && (
                      <div className="space-y-2.5">
                        <div className="font-bold text-slate-800 text-xs flex items-center justify-between">
                          <span>2. Common KPIs (Editable — All 50 Points)</span>
                          <span className="text-[11px] font-normal text-slate-500">Quality, Teamwork & Discipline</span>
                        </div>
                        <div className="space-y-2.5">
                          {commonKpiForm.map((block, bIdx) => {
                            const blockPts = Math.round(
                              (block.metrics || []).reduce(
                                (acc, m) => acc + Math.max(0, Math.min(Number(m.max_points) || 0, Number(m.points_awarded) || 0)),
                                0
                              ) * 10
                            ) / 10;
                            return (
                              <div key={block.block_id} className="p-3.5 rounded-xl border border-slate-200 bg-slate-50 space-y-2.5">
                                <div className="flex items-center justify-between">
                                  <span className="font-bold text-slate-800 text-xs">{block.name}</span>
                                  <Badge className="font-mono text-[10px] bg-teal-100 text-teal-900 border-teal-200">
                                    {blockPts} / {block.max_points} pts
                                  </Badge>
                                </div>
                                <div className="space-y-2">
                                  {(block.metrics || []).map((m, mIdx) => {
                                    const clampedPts = Math.max(0, Math.min(Number(m.max_points) || 0, Number(m.points_awarded) || 0));
                                    const achPct = m.max_points > 0 ? Math.round((clampedPts / m.max_points) * 1000) / 10 : 0;
                                    return (
                                      <div key={m.key} className="p-2.5 rounded-lg border border-slate-200 bg-white flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                                        <div className="space-y-0.5 flex-1">
                                          <div className="flex items-center gap-1.5 flex-wrap">
                                            <span className="font-semibold text-slate-800 text-[11px]">{m.label}</span>
                                            {(m.is_linked_to_day_factor || m.is_linked_to_punctuality) && (
                                              <Badge variant="outline" className="text-[9px] font-mono text-blue-700 border-blue-200 bg-blue-50">
                                                Auto-linked (editable)
                                              </Badge>
                                            )}
                                          </div>
                                          <p className="text-[10px] text-slate-500">{m.description}</p>
                                        </div>
                                        <div className="flex items-center gap-2 shrink-0">
                                          <input
                                            type="number"
                                            min="0"
                                            max={m.max_points}
                                            step="0.1"
                                            value={m.points_awarded}
                                            onChange={e => {
                                              const val = e.target.value;
                                              setCommonKpiForm(prev => prev.map((blk, bi) => (
                                                bi !== bIdx ? blk : {
                                                  ...blk,
                                                  metrics: blk.metrics.map((met, mi) => (
                                                    mi !== mIdx ? met : { ...met, points_awarded: val }
                                                  )),
                                                }
                                              )));
                                            }}
                                            className="w-20 h-8 px-2 text-xs font-mono font-semibold border border-slate-300 rounded-lg bg-white text-slate-800 text-right focus:outline-none focus:ring-2 focus:ring-blue-500"
                                            data-testid={`common-kpi-input-${m.key}`}
                                          />
                                          <span className="text-[11px] font-mono text-slate-500 whitespace-nowrap">
                                            / {m.max_points} pts ({achPct}%)
                                          </span>
                                        </div>
                                      </div>
                                    );
                                  })}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    {/* Calibration Notes */}
                    <div>
                      <label className="block text-[11px] font-semibold text-slate-600 mb-1">
                        Calibration Note (Optional)
                      </label>
                      <input
                        type="text"
                        placeholder="e.g., Q4 verified deliverables from CRM & attendance"
                        value={kpiNotes}
                        onChange={e => setKpiNotes(e.target.value)}
                        className="w-full h-8 px-2.5 text-xs border border-slate-300 rounded-lg bg-white text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-500"
                      />
                    </div>
                  </>
                )}
              </div>

              <div className="px-6 py-3 border-t border-slate-100 bg-slate-50 flex flex-wrap items-center justify-between gap-2 text-xs">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleResetKpiActuals}
                  disabled={kpiModalLoading || kpiModalSaving}
                  className="text-slate-600 hover:text-slate-900 border-slate-300"
                >
                  Reset to Template Defaults
                </Button>
                <div className="flex items-center gap-2">
                  <Button variant="ghost" size="sm" onClick={() => setShowKpiModal(false)} disabled={kpiModalSaving}>
                    Close
                  </Button>
                  <Button
                    size="sm"
                    onClick={handleSaveKpiActuals}
                    disabled={kpiModalLoading || kpiModalSaving}
                    className="bg-emerald-600 text-white hover:bg-emerald-700 font-semibold shadow-xs"
                    data-testid="save-kpi-actuals-btn"
                  >
                    {kpiModalSaving ? 'Saving & Recalculating...' : 'Save KPIs & Recalculate Pool'}
                  </Button>
                </div>
              </div>
            </div>
          </div>
        );
      })()}

    </div>
  );
}
