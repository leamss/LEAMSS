import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import { recordPortalLogout } from '../utils/authLogout';
import {
  LogOut, User, KeyRound, Bell, Calendar, CheckSquare, Sparkles,
  Building2, Briefcase, Shield, TrendingUp, Megaphone, Users, Receipt,
  Server, ScrollText, ChevronRight, Clock, Database, QrCode, Smartphone,
  Copy, Check, Lock, Unlock, AlertCircle, Loader2, ShieldCheck, RefreshCw, Scale
} from 'lucide-react';
import PunchWidget from '@/components/attendance/PunchWidget';
import TeamAttendanceHistory from '@/components/attendance/TeamAttendanceHistory';
import CompanyAttendanceReport from '@/components/attendance/CompanyAttendanceReport';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const DEPT_THEMES = {
  admin:       { color: '#7c3aed', tint: 'bg-leamss-red-50',   text: 'text-leamss-red-700',  icon: Shield },
  sales:       { color: '#16a34a', tint: 'bg-emerald-50',  text: 'text-emerald-700', icon: TrendingUp },
  marketing:   { color: '#ea580c', tint: 'bg-orange-50',   text: 'text-orange-700',  icon: Megaphone },
  operations:  { color: '#0891b2', tint: 'bg-cyan-50',     text: 'text-cyan-700',    icon: Briefcase },
  hr:          { color: '#db2777', tint: 'bg-pink-50',     text: 'text-pink-700',    icon: Users },
  accounts:    { color: '#0d9488', tint: 'bg-teal-50',     text: 'text-teal-700',    icon: Receipt },
  it:          { color: '#475569', tint: 'bg-slate-50',    text: 'text-slate-700',   icon: Server },
  compliance:  { color: '#b91c1c', tint: 'bg-rose-50',     text: 'text-rose-700',    icon: ScrollText },
};

// Maps a ui_module key to a friendly label + icon.
const MODULE_META = {
  // Self-service (everyone)
  attendance_self:      { label: 'My Attendance',       icon: Clock },
  leave_self:           { label: 'My Leave',            icon: Calendar },
  profile_self:         { label: 'My Profile',          icon: User },
  notifications:        { label: 'Notifications',       icon: Bell },
  my_tasks:             { label: 'My Tasks',            icon: CheckSquare },
  // Sales
  sales_dashboard:      { label: 'Sales Dashboard',     icon: TrendingUp },
  pa_pipeline_own:      { label: 'My PA Pipeline',      icon: Briefcase },
  my_crm:               { label: 'My CRM',              icon: Database },
  pa_pipeline_team:     { label: 'Team PA Pipeline',    icon: Briefcase },
  pa_pipeline_all:      { label: 'All PA Pipeline',     icon: Briefcase },
  lead_pool:            { label: 'Lead Pool',           icon: Sparkles },
  my_targets:           { label: 'My Targets',          icon: TrendingUp },
  team_targets:         { label: 'Team Targets',        icon: TrendingUp },
  my_incentives:        { label: 'My Incentives',       icon: Sparkles },
  team_incentives:      { label: 'Team Incentives',     icon: Sparkles },
  my_commissions:       { label: 'My Commissions',      icon: Receipt },
  team_commissions:     { label: 'Team Commissions',    icon: Receipt },
  call_log:             { label: 'Call Log',            icon: Bell },
  call_logs:            { label: 'Team Call Logs',      icon: Bell },
  leaderboard:          { label: 'Leaderboard',         icon: TrendingUp },
  discount_inbox:       { label: 'Discount Approvals',  icon: CheckSquare },
  sales_analytics:      { label: 'Sales Analytics',     icon: TrendingUp },
  team_management:      { label: 'Team Management',     icon: Users },
  // Marketing
  marketing_dashboard:  { label: 'Marketing Dashboard', icon: Megaphone },
  campaigns_all:        { label: 'All Campaigns',       icon: Megaphone },
  my_campaigns:         { label: 'My Campaigns',        icon: Megaphone },
  content_library:      { label: 'Content Library',     icon: ScrollText },
  content_calendar:     { label: 'Content Calendar',    icon: Calendar },
  email_campaigns_all:  { label: 'Email Campaigns',     icon: Bell },
  email_drafts:         { label: 'Email Drafts',        icon: Bell },
  public_pages:         { label: 'Public Pages',        icon: ScrollText },
  public_pages_view:    { label: 'Public Pages',        icon: ScrollText },
  lead_analytics:       { label: 'Lead Analytics',      icon: TrendingUp },
  // Operations
  ops_dashboard:        { label: 'Operations Home',     icon: Briefcase },
  pa_l2_approval:       { label: 'PA L2 Approvals',     icon: CheckSquare },
  cases_all:            { label: 'All Cases',           icon: Briefcase },
  my_cases:             { label: 'My Cases',            icon: Briefcase },
  doc_verification_queue:{ label: 'Doc Verification',   icon: ScrollText },
  ocr_review:           { label: 'OCR Review',          icon: ScrollText },
  cm_workload:          { label: 'CM Workload',         icon: Users },
  cm_dashboard:         { label: 'Case Manager Home',   icon: Briefcase },
  support_tickets:      { label: 'Support Tickets',     icon: Bell },
  // HR
  hr_dashboard:         { label: 'HR Dashboard',        icon: Users },
  employee_directory:   { label: 'Employee Directory',  icon: Users },
  attendance_admin:     { label: 'Attendance Admin',    icon: Clock },
  attendance_view:      { label: 'Attendance',          icon: Clock },
  leave_admin:          { label: 'Leave Approvals & Admin', icon: CheckSquare },
  leave_approvals:      { label: 'Leave Approvals',     icon: CheckSquare },
  payroll:              { label: 'Payroll',             icon: Receipt },
  onboarding:           { label: 'Onboarding',          icon: User },
  offboarding:          { label: 'Offboarding',         icon: User },
  performance_cycles:   { label: 'Performance Reviews', icon: TrendingUp },
  growth_pool:          { label: 'Growth Pool (30:70)', icon: Scale },
  training_mgmt:        { label: 'Training',            icon: Sparkles },
  // Accounts
  accounts_dashboard:   { label: 'Accounts Home',       icon: Receipt },
  invoices_all:         { label: 'All Invoices',        icon: Receipt },
  invoices_process:     { label: 'Invoice Processing',  icon: Receipt },
  refunds:              { label: 'Refunds',             icon: Receipt },
  commissions:          { label: 'Commissions',         icon: Receipt },
  commissions_view:     { label: 'Commissions',         icon: Receipt },
  gst:                  { label: 'GST',                 icon: Receipt },
  gst_view:             { label: 'GST',                 icon: Receipt },
  vendors:              { label: 'Vendors',             icon: Briefcase },
  vendors_view:         { label: 'Vendors',             icon: Briefcase },
  expenses:             { label: 'Expenses',            icon: Receipt },
  expenses_view:        { label: 'Expenses',            icon: Receipt },
  revenue_pnl:          { label: 'Revenue & P&L',       icon: TrendingUp },
  // IT
  it_dashboard:         { label: 'IT Dashboard',        icon: Server },
  user_access:          { label: 'User Access',         icon: User },
  system_config:        { label: 'System Config',       icon: Server },
  api_keys:             { label: 'API Keys',            icon: KeyRound },
  backups:              { label: 'Backups',             icon: Server },
  assets:               { label: 'Assets',              icon: Briefcase },
  support_tickets_admin:{ label: 'Support Admin',       icon: Bell },
  security_logs:        { label: 'Security Logs',       icon: Shield },
  // Compliance
  legal_archive:        { label: 'Legal Archive',       icon: ScrollText },
  audit_log:            { label: 'Audit Logs',          icon: ScrollText },
  compliance_reports:   { label: 'Compliance Reports',  icon: ScrollText },
  activity_log:         { label: 'Activity Log',        icon: ScrollText },
  case_manager_portal:  { label: 'Case Manager Portal', icon: Briefcase },
};

export default function PortalWelcome() {
  const navigate = useNavigate();
  const [user, setUser] = useState(null);
  const [notifCount, setNotifCount] = useState(0);
  const [taskCount, setTaskCount] = useState(null);
  const [now, setNow] = useState(new Date());
  const [welcomeAttendanceTab, setWelcomeAttendanceTab] = useState('my_punch'); // 'my_punch' | 'team_records'

  // TOTP Authenticator State
  const [totpStatus, setTotpStatus] = useState(null); // { totp_configured, mfa_verified, is_shift_active, requires_punch_in, can_self_reset_mfa }
  const [totpSetupData, setTotpSetupData] = useState(null); // { secret, uri, qr_code, email }
  const [totpCode, setTotpCode] = useState('');
  const [totpSubmitting, setTotpSubmitting] = useState(false);
  const [totpError, setTotpError] = useState('');
  const [totpCopied, setTotpCopied] = useState(false);
  const [loadingSetup, setLoadingSetup] = useState(false);

  // Team / Employee MFA Management (Admin, HR Head, Reporting Manager)
  const [manageableMfa, setManageableMfa] = useState({ can_manage_any: false, scope: null, employees: [] });
  const [mfaSearch, setMfaSearch] = useState('');
  const [mfaActionBusyId, setMfaActionBusyId] = useState('');

  useEffect(() => {
    const token = localStorage.getItem('token');
    if (!token) { navigate('/'); return; }
    const auth = { headers: { Authorization: `Bearer ${token}` } };
    axios.get(`${API}/auth/me`, auth)
      .then(r => {
        setUser(r.data);
      })
      .catch(() => navigate('/'));

    axios.get(`${API}/notifications`, auth)
      .then(r => {
        const items = Array.isArray(r.data) ? r.data : (r.data?.items || []);
        setNotifCount(items.filter(n => !n.read).length);
      })
      .catch(() => setNotifCount(0));

    axios.get(`${API}/tasks?mode=me`, auth)
      .then(r => {
        const items = Array.isArray(r.data) ? r.data : (r.data?.items || []);
        setTaskCount(items.filter(t => t.status !== 'done' && t.status !== 'completed').length);
      })
      .catch(() => setTaskCount(0));

    // Check TOTP Authenticator Status & listen to Punch In/Out updates
    fetchTotpStatus();
    fetchManageableMfa();
    const onAttendanceUpdated = () => {
      fetchTotpStatus();
    };
    window.addEventListener('attendance_updated', onAttendanceUpdated);

    const t = setInterval(() => setNow(new Date()), 60000);
    return () => {
      clearInterval(t);
      window.removeEventListener('attendance_updated', onAttendanceUpdated);
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [navigate]);

  const fetchManageableMfa = async () => {
    try {
      const token = localStorage.getItem('token');
      if (!token) return;
      const res = await axios.get(`${API}/totp/manageable-employees`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setManageableMfa(res.data || { can_manage_any: false, employees: [] });
    } catch (_) {
      setManageableMfa({ can_manage_any: false, employees: [] });
    }
  };

  const handleManageEmployeeMfa = async (empId, action, mfaEnabledVal = null) => {
    setMfaActionBusyId(empId);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/totp/employee/${empId}/manage`, {
        action,
        mfa_enabled: mfaEnabledVal,
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'MFA setting updated');
      await fetchManageableMfa();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update employee MFA');
    } finally {
      setMfaActionBusyId('');
    }
  };

  const fetchTotpStatus = async () => {
    try {
      const token = localStorage.getItem('token');
      if (!token) return;
      const res = await axios.get(`${API}/totp/status`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setTotpStatus(res.data);
      const canPromptMfa = !res.data.requires_punch_in || res.data.is_shift_active;
      if (canPromptMfa && !res.data.mfa_verified && !res.data.totp_configured) {
        fetchTotpSetup();
      }
    } catch (err) {
      console.error('Failed to load TOTP status', err);
    }
  };

  const fetchTotpSetup = async (force = false) => {
    try {
      setLoadingSetup(true);
      setTotpError('');
      const token = localStorage.getItem('token');
      const res = await axios.get(`${API}/totp/setup${force ? '?force=true' : ''}`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setTotpSetupData(res.data);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to generate Authenticator QR code');
    } finally {
      setLoadingSetup(false);
    }
  };

  const handleVerifySetup = async (e) => {
    if (e) e.preventDefault();
    if (!totpCode || totpCode.trim().length !== 6) {
      setTotpError('Please enter a 6-digit verification code.');
      return;
    }
    setTotpSubmitting(true);
    setTotpError('');
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/totp/verify-setup`, {
        code: totpCode.trim(),
        secret: totpSetupData?.secret
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Authenticator verified! Your access is unlocked.');
      setTotpStatus(prev => ({ ...(prev || {}), totp_configured: true, mfa_verified: true }));
      setTotpCode('');
      fetchManageableMfa();
    } catch (err) {
      const msg = err.response?.data?.detail || 'Invalid verification code. Please check your app.';
      setTotpError(msg);
      toast.error(msg);
    } finally {
      setTotpSubmitting(false);
    }
  };

  const handleVerifyCode = async (e) => {
    if (e) e.preventDefault();
    if (!totpCode || totpCode.trim().length !== 6) {
      setTotpError('Please enter a 6-digit verification code.');
      return;
    }
    setTotpSubmitting(true);
    setTotpError('');
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/totp/verify`, {
        code: totpCode.trim()
      }, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success(res.data?.message || 'Authenticator verified! Workspace unlocked.');
      setTotpStatus(prev => ({ ...(prev || {}), mfa_verified: true, totp_configured: true }));
      setTotpCode('');
      fetchManageableMfa();
    } catch (err) {
      const msg = err.response?.data?.detail || 'Invalid verification code. Please check Authenticator.';
      setTotpError(msg);
      toast.error(msg);
    } finally {
      setTotpSubmitting(false);
    }
  };

  const handleResetTotp = async () => {
    if (!window.confirm('Reset your Authenticator pairing and generate a fresh QR code?')) return;
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/totp/reset`, {}, {
        headers: { Authorization: `Bearer ${token}` }
      });
      toast.success('Authenticator reset. Please scan the new QR code.');
      setTotpStatus({ totp_configured: false, mfa_verified: false });
      setTotpSetupData(res.data);
      setTotpCode('');
      setTotpError('');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to reset Authenticator');
    }
  };

  const handleCopySecret = () => {
    if (totpSetupData?.secret) {
      navigator.clipboard.writeText(totpSetupData.secret);
      setTotpCopied(true);
      toast.success('Secret key copied to clipboard!');
      setTimeout(() => setTotpCopied(false), 2500);
    }
  };

  const handleLogout = async () => {
    await recordPortalLogout('portal_welcome');
    localStorage.removeItem('token');
    localStorage.removeItem('user');
    navigate('/');
  };

  const userRoleForGate = String(user?.rbac_role || user?.role || '').toLowerCase();
  const isAdminExemptRole =
    ['admin', 'superadmin', 'super_admin', 'admin_owner'].includes(userRoleForGate) ||
    String(user?.email || '').toLowerCase() === 'admin@leamss.com';
  const requiresPunchIn = totpStatus
    ? Boolean(totpStatus.requires_punch_in)
    : Boolean(user?.user_type === 'internal' && !isAdminExemptRole);
  const isShiftActive = Boolean(totpStatus?.is_shift_active);
  const needsPunchIn = requiresPunchIn && !isShiftActive;
  const isAccessUnlocked = Boolean(totpStatus?.mfa_verified) && (!requiresPunchIn || isShiftActive);
  const needsMfaCard = !isAccessUnlocked && !needsPunchIn && Boolean(totpStatus);

  const handleModuleClick = (moduleKey) => {
    if (needsPunchIn) {
      toast.error('Please Punch In first, then enter your MFA Authenticator code to unlock access.');
      return;
    }
    if (!isAccessUnlocked) {
      toast.error('Security Verification: Enter your 6-digit MFA Authenticator code to unlock access.');
      return;
    }

    if (moduleKey === 'case_manager_portal') {
      navigate('/?portal=case-manager');
      return;
    }
    if (typeof moduleKey === 'string' && moduleKey.startsWith('/')) {
      navigate(moduleKey);
      return;
    }
    const routes = {
      pa_pipeline_own: '/sales/dashboard?tab=lead-pipeline',
      attendance_self: '/portal/attendance',
      attendance_view: '/portal/attendance',
      attendance_admin: '/portal/attendance',
      performance_cycles: '/portal/performance',
      performance_self: '/portal/performance',
      performance_reviews: '/portal/performance',
      growth_pool: '/portal/growth-pool',
      leave_self: '/portal/leaves',
      leave_approvals: '/portal/leave-approvals',
      leave_admin: '/portal/leave-approvals',
      profile_self: '/portal/my-profile',
      notifications: '/notifications',
      my_tasks: '/portal/my-tasks',
      support_tickets: '/portal/tickets',
      support_tickets_admin: '/portal/tickets',
      hr_dashboard: '/admin/employees',
      employee_directory: '/admin/employees?tab=all',
      payroll: '/admin/payroll',
      onboarding: '/portal/my-onboarding',
      sales_dashboard: '/sales/dashboard',
      my_targets: '/sales/my-targets',
      my_incentives: '/sales/my-commission',
      my_commissions: '/sales/my-commission',
      leaderboard: '/sales/leaderboard',
      my_crm: '/sales/my-crm',
      lead_pool: '/admin/marketing',
      marketing_dashboard: '/admin/marketing',
      campaigns_all: '/admin/marketing',
      my_campaigns: '/admin/marketing',
      content_library: '/portal/marketing/content-studio',
      public_pages: '/admin/public-pages',
      public_pages_view: '/admin/public-pages',
      ops_dashboard: '/case-manager',
      cases_all: '/admin/employees',
      my_cases: '/case-manager',
      cm_dashboard: '/case-manager',
      it_dashboard: '/portal/it/site-audit',
      accounts_dashboard: '/admin/payroll',
      commissions: '/admin/sales/commissions',
      commissions_view: '/admin/sales/commissions',
      audit_log: '/admin/hr/audit',
      activity_log: '/admin/activity',
    };
    const target = routes[moduleKey];
    if (target) { navigate(target); return; }
    toast.info(`Ye module abhi roadmap me hai — agle phase me aayega: "${MODULE_META[moduleKey]?.label || moduleKey}"`);
  };

  if (!user) {
    return <div className="flex items-center justify-center h-screen text-slate-500">Loading...</div>;
  }

  const rawModules = user.ui_modules || [];
  const userTypeLower = String(user.user_type || '').trim().toLowerCase();
  const deptLower = String(user.department || '').trim().toLowerCase();
  const roleLower = String(user.rbac_role || user.role || '').trim().toLowerCase();
  const desigLower = String(user.designation || '').trim().toLowerCase();
  const isExternalOrClient =
    userTypeLower === 'client' ||
    userTypeLower === 'external' ||
    roleLower === 'client' ||
    roleLower === 'partner';
  const isComplianceDept =
    !isExternalOrClient &&
    (
      deptLower === 'compliance' ||
      deptLower.includes('compliance') ||
      deptLower.includes('legal') ||
      roleLower.includes('compliance') ||
      roleLower.includes('legal') ||
      desigLower.includes('compliance') ||
      desigLower.includes('legal') ||
      (roleLower !== 'admin_owner' &&
        rawModules.some((m) => ['legal_archive', 'compliance_reports', 'case_manager_portal'].includes(String(m || '').toLowerCase())))
    );
  const theme = DEPT_THEMES[user.department] || (isComplianceDept ? DEPT_THEMES.compliance : DEPT_THEMES.it);
  const DeptIcon = theme.icon;
  const hasLeaveApprovalRight = (user.permissions || []).some(p => p.startsWith('leave.approve.')) ||
    ['admin_owner', 'admin', 'hr_head', 'hr_admin', 'sales_manager', 'sales_head', 'ops_head', 'case_manager_lead', 'marketing_head', 'accounts_head', 'it_head'].includes(user.rbac_role || user.role);
  const modules = [...rawModules];
  if (hasLeaveApprovalRight && !modules.includes('leave_approvals') && !modules.includes('leave_admin')) {
    modules.push('leave_approvals');
  }
  if (!modules.includes('growth_pool')) {
    modules.push('growth_pool');
  }
  if (isComplianceDept && !modules.includes('case_manager_portal')) {
    modules.push('case_manager_portal');
  }
  const displayModules = modules
    .filter((m) => m !== 'my_incentives' && m !== 'call_log' && (isComplianceDept || m !== 'case_manager_portal'))
    .concat(modules.includes('my_crm') ? [] : ['my_crm']);

  return (
    <div className="min-h-screen bg-slate-50" data-testid="portal-welcome">
      {/* Header */}
      <header className="bg-white border-b border-slate-200 px-6 py-3 flex items-center justify-between sticky top-0 z-10">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg flex items-center justify-center" style={{ background: theme.color }}>
            <DeptIcon className="h-5 w-5 text-white" />
          </div>
          <div>
            <h1 className="font-bold text-slate-900">LEAMSS Portal</h1>
            <p className="text-xs text-slate-500">{user.designation || user.rbac_role}</p>
          </div>
        </div>
        <div className="flex items-center gap-3">
          <Badge variant="outline" className="text-xs">{user.employee_id || user.partner_code || '—'}</Badge>
          <Button variant="outline" size="sm" onClick={() => navigate('/portal/my-profile')} data-testid="profile-btn">
            <User className="h-4 w-4 mr-1.5" /> Profile
          </Button>
          <Button variant="outline" size="sm" onClick={() => navigate('/portal/my-profile?tab=security')} data-testid="pwd-btn">
            <KeyRound className="h-4 w-4 mr-1.5" /> Password
          </Button>
          <Button variant="outline" size="sm" onClick={handleLogout} className="text-rose-600 hover:text-rose-700 hover:bg-rose-50" data-testid="logout-btn">
            <LogOut className="h-4 w-4 mr-1.5" /> Logout
          </Button>
        </div>
      </header>

      {/* Main Content */}
      <main className="max-w-7xl mx-auto px-6 py-8 space-y-6">
        {/* Welcome Banner */}
        <Card className="p-6 relative overflow-hidden" style={{ borderLeft: `4px solid ${theme.color}` }}>
          <div className="flex items-center justify-between">
            <div>
              <div className="flex items-center gap-3">
                <h2 className="text-2xl font-bold text-slate-900">
                  Welcome, {user.name ? user.name.split(' ')[0] : 'User'}!
                </h2>
                {isAccessUnlocked ? (
                  <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 flex items-center gap-1 text-xs">
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" /> {requiresPunchIn ? 'Punched In & MFA Verified' : 'Authenticator Verified'}
                  </Badge>
                ) : needsPunchIn ? (
                  <Badge className="bg-amber-100 text-amber-800 border-amber-300 flex items-center gap-1 text-xs animate-pulse" data-testid="punch-required-badge">
                    <Lock className="h-3.5 w-3.5 text-amber-600" /> Punch In Required First
                  </Badge>
                ) : (
                  <Badge className="bg-amber-100 text-amber-800 border-amber-300 flex items-center gap-1 text-xs animate-pulse" data-testid="mfa-required-badge">
                    <Lock className="h-3.5 w-3.5 text-amber-600" /> Enter MFA Code to Unlock
                  </Badge>
                )}
              </div>
              <div className="flex items-center gap-2 mt-2">
                <Badge style={{ background: theme.color, color: '#fff' }}>
                  {user.department ? user.department.toUpperCase() : 'LEAMSS'}
                </Badge>
                {user.designation && <span className="text-sm font-medium text-slate-700">{user.designation}</span>}
                <span className="text-slate-300">•</span>
                <span className="text-sm text-slate-600">{user.employee_id || user.partner_code || '—'}</span>
              </div>
            </div>
            <div className="text-right">
              <p className="text-xs text-slate-500 uppercase tracking-wider">{now.toLocaleDateString(undefined, { weekday: 'long' })}</p>
              <p className="text-2xl font-bold text-slate-900 tabular-nums">{now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })}</p>
              <p className="text-xs text-slate-500">{now.toLocaleDateString(undefined, { day: 'numeric', month: 'long', year: 'numeric' })}</p>
            </div>
          </div>
        </Card>

        {/* Attendance & Punch Section */}
        {user.user_type === 'internal' && (() => {
          const userRole = String(user?.role || '').toLowerCase();
          const userRbacRole = String(user?.rbac_role || '').toLowerCase();
          const perms = Array.isArray(user?.permissions) ? user.permissions : [];

          const isHrHeadOrAdmin = (
            userRole === 'admin' ||
            userRole === 'superadmin' ||
            userRole === 'hr_head' ||
            userRole === 'admin_owner' ||
            userRole === 'hr_admin' ||
            userRole === 'hr' ||
            userRbacRole === 'admin' ||
            userRbacRole === 'superadmin' ||
            userRbacRole === 'hr_head' ||
            userRbacRole === 'admin_owner' ||
            userRbacRole === 'hr_admin' ||
            userRbacRole === 'hr' ||
            perms.includes('system.view.all') ||
            perms.includes('attendance.view.all')
          );
          const isManagerOrLead = Boolean(user?.is_reporting_manager) || manageableMfa.can_manage_any || perms.includes('attendance.view.team') || perms.includes('attendance.view.dept');
          const canViewTeamAttendance = isHrHeadOrAdmin || isManagerOrLead;

          return (
            <div className="space-y-3">
              {(canViewTeamAttendance && isAccessUnlocked) && (
                <div className="flex items-center justify-between flex-wrap gap-2 bg-white p-2.5 rounded-xl border border-slate-200 shadow-2xs">
                  <div className="flex items-center gap-1.5 p-1 bg-slate-100 rounded-lg flex-wrap">
                    <button
                      onClick={() => setWelcomeAttendanceTab('my_punch')}
                      className={`px-3 py-1.5 text-xs font-semibold rounded-md transition-all flex items-center gap-1.5 cursor-pointer ${
                        welcomeAttendanceTab === 'my_punch'
                          ? 'bg-white text-slate-900 shadow-xs'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      <Clock className="h-3.5 w-3.5 text-emerald-600" />
                      My Punch Status
                    </button>
                    <button
                      onClick={() => setWelcomeAttendanceTab('team_records')}
                      className={`px-3 py-1.5 text-xs font-semibold rounded-md transition-all flex items-center gap-1.5 cursor-pointer ${
                        welcomeAttendanceTab === 'team_records'
                          ? 'bg-white text-slate-900 shadow-xs'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      <Users className="h-3.5 w-3.5 text-blue-600" />
                      Team Live Attendance & Time Stats
                      <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse ml-0.5" />
                    </button>
                    {isHrHeadOrAdmin && (
                      <button
                        onClick={() => setWelcomeAttendanceTab('company_report')}
                        className={`px-3 py-1.5 text-xs font-semibold rounded-md transition-all flex items-center gap-1.5 cursor-pointer ${
                          welcomeAttendanceTab === 'company_report'
                            ? 'bg-white text-slate-900 shadow-xs'
                            : 'text-slate-600 hover:text-slate-900'
                        }`}
                        data-testid="welcome-company-report-tab"
                      >
                        <Building2 className="h-3.5 w-3.5 text-indigo-600" />
                        Company Report & Business AI
                      </button>
                    )}
                    {manageableMfa.can_manage_any && (
                      <button
                        onClick={() => {
                          setWelcomeAttendanceTab('mfa_controls');
                          fetchManageableMfa();
                        }}
                        className={`px-3 py-1.5 text-xs font-semibold rounded-md transition-all flex items-center gap-1.5 cursor-pointer ${
                          welcomeAttendanceTab === 'mfa_controls'
                            ? 'bg-white text-slate-900 shadow-xs'
                            : 'text-slate-600 hover:text-slate-900'
                        }`}
                        data-testid="welcome-mfa-controls-tab"
                      >
                        <ShieldCheck className="h-3.5 w-3.5 text-teal-600" />
                        Employee MFA Controls ({manageableMfa.employees?.length || 0})
                      </button>
                    )}
                  </div>

                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => navigate('/my-attendance')}
                    className="h-8 text-xs text-slate-600 hover:text-emerald-700 hover:bg-emerald-50"
                  >
                    Attendance Portal <ChevronRight className="h-3.5 w-3.5 ml-1" />
                  </Button>
                </div>
              )}

              {welcomeAttendanceTab === 'my_punch' || !isAccessUnlocked ? (
                <PunchWidget />
              ) : welcomeAttendanceTab === 'team_records' ? (
                <TeamAttendanceHistory />
              ) : welcomeAttendanceTab === 'mfa_controls' ? (
                <Card className="p-5 bg-white border-slate-200 space-y-4" data-testid="team-mfa-controls-card">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-100 pb-3">
                    <div>
                      <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
                        <ShieldCheck className="h-4 w-4 text-teal-600" /> Manage Employee MFA &amp; Login Verification Codes
                      </h3>
                      <p className="text-xs text-slate-500">
                        Only HR Head, Admin, and each employee&apos;s Reporting Manager can view device login codes, reset Authenticator QR / device trust, or toggle MFA.
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        placeholder="Search employee..."
                        value={mfaSearch}
                        onChange={e => setMfaSearch(e.target.value)}
                        className="h-8 px-2.5 text-xs border border-slate-300 rounded-lg w-48"
                      />
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={fetchManageableMfa}
                        className="h-8 text-xs flex items-center gap-1"
                        data-testid="refresh-mfa-controls-btn"
                      >
                        <RefreshCw className="h-3 w-3" /> Refresh
                      </Button>
                    </div>
                  </div>
                  <div className="space-y-2.5 max-h-96 overflow-y-auto">
                    {(manageableMfa.employees || [])
                      .filter(emp => !mfaSearch || `${emp.name} ${emp.email} ${emp.employee_id || ''}`.toLowerCase().includes(mfaSearch.toLowerCase()))
                      .map(emp => (
                        <div key={emp.id} className="p-3.5 rounded-xl border border-slate-200 bg-slate-50 space-y-2.5 text-xs">
                          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                            <div>
                              <div className="font-bold text-slate-900">
                                {emp.name} <span className="font-mono text-[11px] text-slate-500">({emp.employee_id || emp.email})</span>
                              </div>
                              <div className="text-[11px] text-slate-500 mt-0.5">
                                {emp.department || '—'} • {emp.designation || emp.rbac_role} • MFA: <strong>{emp.mfa_enabled ? 'Enabled' : 'Disabled'}</strong> • QR: <strong>{emp.totp_configured ? 'Paired' : 'Not Paired'}</strong> • Trusted Devices: <strong>{emp.trusted_devices_count ?? 0}</strong>
                              </div>
                            </div>
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={mfaActionBusyId === emp.id}
                                onClick={() => handleManageEmployeeMfa(emp.id, 'toggle', !emp.mfa_enabled)}
                                className="h-7 text-[11px]"
                              >
                                {emp.mfa_enabled ? 'Disable MFA' : 'Enable MFA'}
                              </Button>
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={mfaActionBusyId === emp.id}
                                onClick={() => handleManageEmployeeMfa(emp.id, 'reset')}
                                className="h-7 text-[11px] text-amber-700 border-amber-300 hover:bg-amber-50"
                                data-testid={`reset-qr-${emp.id}`}
                              >
                                Reset QR
                              </Button>
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={mfaActionBusyId === emp.id}
                                onClick={() => handleManageEmployeeMfa(emp.id, 'reset_device')}
                                className="h-7 text-[11px] text-sky-700 border-sky-300 hover:bg-sky-50"
                                data-testid={`reset-device-${emp.id}`}
                              >
                                Reset Device
                              </Button>
                              <Button
                                size="sm"
                                variant="outline"
                                disabled={mfaActionBusyId === emp.id}
                                onClick={() => handleManageEmployeeMfa(emp.id, 'reset_all')}
                                className="h-7 text-[11px] text-rose-700 border-rose-300 hover:bg-rose-50"
                                data-testid={`reset-all-${emp.id}`}
                              >
                                Reset All MFA
                              </Button>
                            </div>
                          </div>

                          {emp.pending_login_mfa?.code && (
                            <div
                              className="p-2.5 rounded-lg bg-emerald-50 border border-emerald-300 flex items-center justify-between gap-3 flex-wrap"
                              data-testid={`pending-mfa-code-${emp.id}`}
                            >
                              <div className="text-[11px] text-emerald-900">
                                <span className="font-bold uppercase tracking-wide">Pending Login Verification Code</span>
                                <span className="text-emerald-800 ml-2">
                                  ({emp.pending_login_mfa.reason === 'first_time_login' ? 'First-time login' : 'New device'} • {emp.pending_login_mfa.device_name})
                                </span>
                              </div>
                              <div className="px-3 py-1 rounded bg-white border border-emerald-400 font-mono text-base font-extrabold tracking-[0.25em] text-emerald-800 select-all">
                                {emp.pending_login_mfa.code}
                              </div>
                            </div>
                          )}
                        </div>
                      ))}
                  </div>
                </Card>
              ) : (
                <CompanyAttendanceReport />
              )}
            </div>
          );
        })()}

        {/* ── GOOGLE / MICROSOFT AUTHENTICATOR SCANNER & VERIFICATION CARD (ONLY AFTER PUNCH IN) ── */}
        {needsMfaCard && (
          <Card className="p-6 md:p-8 bg-white border-2 border-teal-300 shadow-lg rounded-2xl space-y-6" data-testid="authenticator-scanner-card">
            {!totpStatus?.totp_configured ? (
              /* First-Time Setup Flow: Show QR Code Scanner */
              <div className="space-y-6">
                <div className="flex items-center justify-between pb-4 border-b border-slate-100 flex-wrap gap-3">
                  <div className="flex items-center gap-3">
                    <div className="w-12 h-12 rounded-xl bg-[#2a777a] flex items-center justify-center text-white shadow-md flex-shrink-0">
                      <QrCode className="h-6 w-6" />
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <h3 className="text-xl font-bold text-slate-900">Set Up Authenticator (QR Scanner)</h3>
                        <Badge className="bg-teal-100 text-teal-800 border-teal-200 text-xs font-semibold">
                          Google / Microsoft Authenticator
                        </Badge>
                      </div>
                      <p className="text-xs text-slate-500 mt-0.5">
                        Scan this QR code with <strong>Google Authenticator</strong> or <strong>Microsoft Authenticator</strong> on your phone to unlock your access.
                      </p>
                    </div>
                  </div>
                </div>

                {loadingSetup ? (
                  <div className="py-12 flex flex-col items-center justify-center text-slate-500 space-y-3">
                    <Loader2 className="h-8 w-8 animate-spin text-[#2a777a]" />
                    <p className="text-sm font-medium">Generating your Authenticator QR code...</p>
                  </div>
                ) : (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-8 items-center">
                    {/* QR Code Scanner Column */}
                    <div className="space-y-3 text-center md:text-left">
                      <div className="space-y-1">
                        <p className="text-xs font-bold uppercase tracking-wider text-[#2a777a]">
                          Step 1: Scan QR Code with Phone
                        </p>
                        <p className="text-xs text-slate-600">
                          Open <strong className="text-slate-800">Google Authenticator</strong> or <strong className="text-slate-800">Microsoft Authenticator</strong>, tap <strong className="text-slate-800">'+'</strong> &rarr; <strong className="text-slate-800">Scan QR Code</strong>:
                        </p>
                      </div>

                      <div className="p-3 bg-slate-50 border border-slate-200 rounded-xl inline-block mx-auto md:mx-0 shadow-inner">
                        {totpSetupData?.qr_code ? (
                          <img
                            src={totpSetupData.qr_code}
                            alt="Authenticator QR Code"
                            className="w-48 h-48 mx-auto rounded-lg bg-white p-2 border border-slate-200"
                            data-testid="totp-qr-code-img"
                          />
                        ) : (
                          <div className="w-48 h-48 flex flex-col items-center justify-center gap-2 text-slate-500 bg-white rounded-lg p-3">
                            <QrCode className="h-12 w-12 text-slate-400" />
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => fetchTotpSetup(true)}
                              className="text-xs h-7"
                            >
                              Generate QR Code
                            </Button>
                          </div>
                        )}
                        <p className="text-[11px] text-slate-500 mt-1.5 font-mono text-center">
                          Account: {user.email || 'LEAMSS User'}
                        </p>
                      </div>

                      <div className="bg-slate-50 p-2.5 rounded-lg border border-slate-200 text-left max-w-sm">
                        <div className="flex items-center justify-between text-xs text-slate-500 mb-1">
                          <span className="font-medium">Can't scan? Enter key manually:</span>
                          <button
                            type="button"
                            onClick={handleCopySecret}
                            className="text-[#2a777a] hover:underline font-semibold flex items-center gap-1 text-xs"
                            data-testid="copy-totp-secret-btn"
                          >
                            {totpCopied ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                            {totpCopied ? 'Copied' : 'Copy Key'}
                          </button>
                        </div>
                        <div className="font-mono text-xs font-bold text-slate-800 tracking-wider break-all bg-white p-1.5 rounded border border-slate-200 select-all">
                          {totpSetupData?.secret || '—'}
                        </div>
                      </div>
                    </div>

                    {/* Step 2: Verification Input Column */}
                    <div className="space-y-4 bg-slate-50/80 p-6 rounded-xl border border-slate-200">
                      <div>
                        <p className="text-xs font-bold uppercase tracking-wider text-[#2a777a]">
                          Step 2: Enter 6-Digit Authenticator Code
                        </p>
                        <p className="text-xs text-slate-600 mt-1">
                          Enter the 6-digit passcode generated by your Authenticator app for <strong>LEAMSS</strong>:
                        </p>
                      </div>

                      <form onSubmit={handleVerifySetup} className="space-y-4">
                        <div>
                          <input
                            type="text"
                            inputMode="numeric"
                            pattern="[0-9]*"
                            maxLength={6}
                            autoFocus
                            value={totpCode}
                            onChange={(e) => {
                              const val = e.target.value.replace(/\D/g, '').slice(0, 6);
                              setTotpCode(val);
                              setTotpError('');
                            }}
                            placeholder="000 000"
                            className="w-full text-center text-3xl font-mono font-bold tracking-[0.4em] py-3.5 px-4 bg-white border-2 border-teal-300 rounded-xl focus:border-[#2a777a] focus:outline-none transition-all shadow-inner"
                            data-testid="totp-setup-code-input"
                          />
                          {totpError && (
                            <p className="text-xs text-rose-600 text-center mt-2 flex items-center justify-center gap-1 font-medium">
                              <AlertCircle className="h-3.5 w-3.5" />
                              {totpError}
                            </p>
                          )}
                        </div>

                        <Button
                          type="submit"
                          disabled={totpSubmitting || totpCode.trim().length !== 6}
                          className="w-full bg-[#2a777a] hover:bg-[#236466] text-white font-semibold py-3 h-auto rounded-xl shadow-md transition-all flex items-center justify-center gap-2"
                          data-testid="verify-setup-btn"
                        >
                          {totpSubmitting ? (
                            <>
                              <Loader2 className="h-4 w-4 animate-spin" /> Verifying Code...
                            </>
                          ) : (
                            <>
                              <Unlock className="h-4 w-4" /> Verify Code &amp; Unlock My Access
                            </>
                          )}
                        </Button>

                        <p className="text-[11px] text-slate-500 text-center">
                          Need a fresh QR code?{' '}
                          <button
                            type="button"
                            onClick={() => fetchTotpSetup(true)}
                            className="text-[#2a777a] hover:underline font-medium"
                          >
                            Regenerate QR
                          </button>
                        </p>
                      </form>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              /* Daily / Return Session Verification */
              <div className="space-y-5 max-w-lg mx-auto text-center py-4">
                <div className="w-14 h-14 rounded-2xl bg-teal-100 flex items-center justify-center text-[#2a777a] mx-auto shadow-sm">
                  <Smartphone className="h-7 w-7" />
                </div>
                <div>
                  <h3 className="text-xl font-bold text-slate-900">Authenticator Code Required</h3>
                  <p className="text-xs text-slate-500 mt-1">
                    Open <strong>Google Authenticator</strong> or <strong>Microsoft Authenticator</strong> on your phone and enter your 6-digit passcode to unlock your access:
                  </p>
                </div>

                <form onSubmit={handleVerifyCode} className="space-y-4">
                  <div>
                    <input
                      type="text"
                      inputMode="numeric"
                      pattern="[0-9]*"
                      maxLength={6}
                      autoFocus
                      value={totpCode}
                      onChange={(e) => {
                        const val = e.target.value.replace(/\D/g, '').slice(0, 6);
                        setTotpCode(val);
                        setTotpError('');
                      }}
                      placeholder="000 000"
                      className="w-full text-center text-3xl font-mono font-bold tracking-[0.4em] py-3.5 px-4 bg-white border-2 border-teal-300 rounded-xl focus:border-[#2a777a] focus:outline-none transition-all shadow-inner"
                      data-testid="totp-verify-code-input"
                    />
                    {totpError && (
                      <p className="text-xs text-rose-600 text-center mt-2 flex items-center justify-center gap-1 font-medium">
                        <AlertCircle className="h-3.5 w-3.5" />
                        {totpError}
                      </p>
                    )}
                  </div>

                  <Button
                    type="submit"
                    disabled={totpSubmitting || totpCode.trim().length !== 6}
                    className="w-full bg-[#2a777a] hover:bg-[#236466] text-white font-semibold py-3 h-auto rounded-xl shadow-md transition-all flex items-center justify-center gap-2"
                    data-testid="verify-code-btn"
                  >
                    {totpSubmitting ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" /> Verifying...
                      </>
                    ) : (
                      <>
                        <Unlock className="h-4 w-4" /> Verify & Unlock My Access
                      </>
                    )}
                  </Button>

                  <div className="flex items-center justify-center gap-3 pt-2 flex-wrap">
                    {totpStatus?.can_self_reset_mfa ? (
                      <button
                        type="button"
                        onClick={handleResetTotp}
                        className="text-xs text-[#2a777a] hover:underline flex items-center gap-1"
                      >
                        <RefreshCw className="h-3 w-3" /> Re-scan QR Code
                      </button>
                    ) : (
                      <span className="text-[11px] text-slate-400">
                        Need MFA reset? Contact your Reporting Manager, HR Head, or Admin.
                      </span>
                    )}
                  </div>
                </form>
              </div>
            )}
          </Card>
        )}

        {/* Stats cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-5 gap-4">
          <button onClick={() => isAccessUnlocked && navigate('/portal/my-tasks')} className={`text-left transition-transform ${isAccessUnlocked ? 'hover:scale-[1.02]' : 'opacity-60 cursor-not-allowed'}`} data-testid="stat-tasks-link">
            <StatCard icon={CheckSquare} label="My Tasks" value={taskCount === null ? '—' : taskCount} hint={taskCount > 0 ? 'open tasks' : 'all done!'} color="text-leamss-teal-600" testid="stat-tasks" />
          </button>
          <button onClick={() => isAccessUnlocked && navigate('/notifications')} className={`text-left transition-transform ${isAccessUnlocked ? 'hover:scale-[1.02]' : 'opacity-60 cursor-not-allowed'}`} data-testid="stat-notifs-link">
            <StatCard icon={Bell} label="Notifications" value={notifCount} hint={notifCount > 0 ? 'unread' : 'all caught up'} color="text-amber-600" testid="stat-notifs" />
          </button>
          <button onClick={() => isAccessUnlocked && navigate('/portal/attendance')} className={`text-left transition-transform ${isAccessUnlocked ? 'hover:scale-[1.02]' : 'opacity-60 cursor-not-allowed'}`} data-testid="stat-attendance-link">
            <StatCard icon={Clock} label="Attendance" value="View" hint="Punch & monthly" color="text-emerald-600" testid="stat-attendance" />
          </button>
          <button onClick={() => isAccessUnlocked && navigate('/portal/performance')} className={`text-left transition-transform ${isAccessUnlocked ? 'hover:scale-[1.02]' : 'opacity-60 cursor-not-allowed'}`} data-testid="stat-performance-link">
            <StatCard icon={TrendingUp} label="Performance" value="Score" hint="KPIs & Day Factor" color="text-teal-600" testid="stat-performance" />
          </button>
          <StatCard icon={Sparkles} label="Modules" value={`${displayModules.length}`} hint={isAccessUnlocked ? "unlocked & ready" : "locked"} color="text-leamss-red-600" testid="stat-modules" />
        </div>

        {/* ── YOUR ACCESS ── */}
        <Card className="p-6 relative">
          <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
            <div>
              <h3 className="text-lg font-semibold text-slate-900 flex items-center gap-2">
                {isAccessUnlocked ? (
                  <Sparkles className={`h-5 w-5 ${theme.text}`} />
                ) : (
                  <Lock className="h-5 w-5 text-amber-600" />
                )}
                Your Access
              </h3>
              <p className="text-xs text-slate-500">
                {displayModules.length} module{displayModules.length === 1 ? '' : 's'} granted via your role
              </p>
            </div>
            {isAccessUnlocked && totpStatus?.can_self_reset_mfa && (
              <button
                type="button"
                onClick={handleResetTotp}
                className="text-xs text-slate-400 hover:text-[#2a777a] flex items-center gap-1 transition-colors"
                title="Scan new Authenticator QR code"
              >
                <RefreshCw className="h-3 w-3" /> Re-pair Authenticator QR
              </button>
            )}
          </div>

          {!isAccessUnlocked ? (
            /* LOCKED OVERLAY STATE */
            <div className="py-10 px-6 text-center bg-slate-50/90 border-2 border-dashed border-amber-300 rounded-xl space-y-3" data-testid="your-access-locked">
              <div className="w-12 h-12 rounded-full bg-amber-100 flex items-center justify-center text-amber-700 mx-auto shadow-xs">
                <Lock className="h-6 w-6" />
              </div>
              <div className="max-w-md mx-auto space-y-1">
                <p className="text-base font-bold text-slate-900">
                  {needsPunchIn ? 'Step 1: Punch In Required' : 'Step 2: MFA Auth Code Required'}
                </p>
                <p className="text-xs text-slate-600 leading-relaxed">
                  {needsPunchIn
                    ? 'Please Punch In above to start your shift first. After punching in, enter your MFA Authenticator code to unlock Your Access.'
                    : 'Your shift is active. Enter your 6-digit Google / Microsoft Authenticator passcode above to reveal and access your department modules.'}
                </p>
              </div>
            </div>
          ) : displayModules.length === 0 ? (
            <p className="text-slate-500 text-sm italic">No modules assigned yet. Contact your admin.</p>
          ) : (
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
              {displayModules
                .map((m) => {
                  let metaFromPath = null;
                  if (typeof m === 'string' && m.startsWith('/')) {
                    const last = m.split('/').filter(Boolean).pop() || m;
                    metaFromPath = {
                      label: last.replace(/[-_]/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
                      icon: ChevronRight,
                    };
                  }
                  const meta = MODULE_META[m] || metaFromPath || { label: m.replace(/_/g, ' '), icon: ChevronRight };
                  const Icon = meta.icon;
                  return (
                    <button
                      key={m}
                      onClick={() => handleModuleClick(m)}
                      className="p-4 bg-white border border-slate-200 rounded-lg hover:border-slate-400 hover:shadow-md transition-all text-left group"
                      data-testid={`module-${m}`}
                    >
                      <div className="flex items-center gap-3">
                        <div className="p-2 rounded-md" style={{ background: `${theme.color}15` }}>
                          <Icon className="h-4 w-4" style={{ color: theme.color }} />
                        </div>
                        <div className="flex-1 min-w-0">
                          <p className={`font-medium text-slate-800 text-sm capitalize truncate ${m === 'pa_pipeline_own' ? 'underline' : ''}`}>{meta.label}</p>
                          <p className="text-[10px] text-slate-400 truncate font-mono">{m}</p>
                        </div>
                        <ChevronRight className="h-4 w-4 text-slate-300 group-hover:text-slate-500 transition-colors flex-shrink-0" />
                      </div>
                    </button>
                  );
                })}
            </div>
          )}
        </Card>

        {/* Footer note */}
        <Card className="p-4 bg-slate-100 border-slate-200">
          <p className="text-xs text-slate-600 text-center">
            🚧 This is a placeholder dashboard. Your department-specific dashboard with full features will be built in upcoming phases.
          </p>
        </Card>
      </main>
    </div>
  );
}

const StatCard = ({ icon: Icon, label, value, hint, color, testid }) => (
  <Card className="p-4 hover:shadow-md transition-shadow" data-testid={testid}>
    <div className="flex items-start justify-between">
      <div>
        <p className="text-xs uppercase tracking-wider text-slate-500 font-medium">{label}</p>
        <p className={`text-2xl font-bold mt-1 ${color}`}>{value}</p>
        <p className="text-[10px] text-slate-400 mt-0.5">{hint}</p>
      </div>
      <Icon className={`h-5 w-5 ${color}`} />
    </div>
  </Card>
);
