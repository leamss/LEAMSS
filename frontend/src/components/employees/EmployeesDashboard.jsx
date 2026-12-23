import { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
  Users, UserCheck, Coffee, UserPlus, TrendingUp, Building2, Network, Plus, ArrowRight,
  Clock, CheckSquare, Receipt, Wallet, TicketCheck, AlertTriangle, ShieldCheck, BarChart3,
  Calendar, Settings, Scale, History, RefreshCw, Briefcase, Home, Laptop, UserX, ExternalLink,
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const formatLabel = (val) => {
  if (!val || val === 'unassigned') return 'Unassigned';
  return String(val)
    .replace(/[_-]+/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
};

const formatDateShort = (val) => {
  if (!val) return '';
  const d = new Date(val);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
};

const StatCard = ({ icon: Icon, label, value, sub, color, accent, onClick, testid }) => (
  <Card
    onClick={onClick}
    className={`p-5 border-l-4 ${color} hover:shadow-md transition-all ${onClick ? 'cursor-pointer hover:-translate-y-0.5' : ''}`}
    data-testid={testid}
  >
    <div className="flex items-start justify-between gap-3">
      <div className="min-w-0">
        <p className="text-xs uppercase tracking-wider text-slate-500 font-medium">{label}</p>
        <p className={`text-3xl font-bold mt-1.5 tabular-nums ${accent}`}>{value}</p>
        {sub && <p className="text-xs text-slate-500 mt-1.5 truncate">{sub}</p>}
      </div>
      <div className="p-3 rounded-xl bg-slate-50 flex-shrink-0">
        <Icon className={`h-6 w-6 ${accent}`} />
      </div>
    </div>
  </Card>
);

const DeptBar = ({ name, count, total, color, onClick }) => {
  const pct = total > 0 ? Math.round((count / total) * 100) : 0;
  return (
    <button
      type="button"
      onClick={onClick}
      className="w-full text-left space-y-1.5 group rounded-lg p-1.5 -mx-1.5 hover:bg-slate-50 transition-colors"
    >
      <div className="flex justify-between items-center text-sm">
        <span className="font-medium text-slate-700 group-hover:text-teal-700 transition-colors flex items-center gap-1.5">
          {name}
          <ArrowRight className="h-3 w-3 opacity-0 group-hover:opacity-100 transition-opacity text-teal-600" />
        </span>
        <span className="text-slate-500 text-xs tabular-nums">
          {count} {count === 1 ? 'person' : 'people'} ({pct}%)
        </span>
      </div>
      <div className="h-2.5 bg-slate-100 rounded-full overflow-hidden">
        <div
          className="h-full rounded-full transition-all duration-700"
          style={{ width: `${pct}%`, background: color || '#0891b2' }}
        />
      </div>
    </button>
  );
};

const DEPT_COLORS = {
  admin: '#7c3aed',
  sales: '#16a34a',
  marketing: '#ea580c',
  operations: '#0891b2',
  hr: '#db2777',
  accounts: '#0d9488',
  it: '#475569',
  compliance: '#b91c1c',
  education: '#2563eb',
  unassigned: '#94a3b8',
};

export default function EmployeesDashboard({ onNavigate }) {
  const navigate = useNavigate();
  const [stats, setStats] = useState(null);
  const [recent, setRecent] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const token = localStorage.getItem('token');

  const load = useCallback(async (isRefresh = false) => {
    if (isRefresh) setRefreshing(true);
    try {
      const [s, r] = await Promise.all([
        axios.get(`${API}/employees/stats`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/employees/recent?limit=6`, { headers: { Authorization: `Bearer ${token}` } }),
      ]);
      setStats(s.data);
      setRecent(r.data);
    } catch (e) {
      console.error('Failed to load dashboard:', e);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [token]);

  useEffect(() => {
    load();
  }, [load]);

  if (loading) {
    return (
      <div className="space-y-6 p-6">
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          {[1, 2, 3, 4].map(i => <Card key={i} className="p-5 h-28 animate-pulse bg-slate-50" />)}
        </div>
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <Card className="p-6 h-64 lg:col-span-2 animate-pulse bg-slate-50" />
          <Card className="p-6 h-64 animate-pulse bg-slate-50" />
        </div>
      </div>
    );
  }

  if (!stats) return <Card className="p-6 m-6">No data available</Card>;

  const activeDeptsCount = (stats.department_breakdown || []).filter(
    (d) => d.department && d.department !== 'unassigned'
  ).length;
  const todayAtt = stats.today_attendance || {};
  const approvals = stats.pending_approvals || {};
  const punchedToday = (todayAtt.present || 0) + (todayAtt.late || 0);
  const totalPendingActions =
    (approvals.leaves || 0) +
    (approvals.regularizations || 0) +
    (approvals.reimbursements || 0) +
    (approvals.draft_payslips || 0) +
    (approvals.open_tickets || 0);

  const monthName = new Date().toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
  const todayLabel = new Date().toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });

  const actionItems = [
    {
      label: 'Leave Requests',
      count: approvals.leaves || 0,
      icon: Coffee,
      tone: 'amber',
      onClick: () => navigate('/portal/leave-approvals'),
    },
    {
      label: 'Regularizations',
      count: approvals.regularizations || 0,
      icon: Clock,
      tone: 'sky',
      onClick: () => navigate('/admin/workforce-report'),
    },
    {
      label: 'Reimbursements',
      count: approvals.reimbursements || 0,
      icon: Receipt,
      tone: 'orange',
      onClick: () => navigate('/admin/reimbursements/all'),
    },
    {
      label: 'Draft Payslips',
      count: approvals.draft_payslips || 0,
      icon: Wallet,
      tone: 'teal',
      onClick: () => navigate('/admin/payroll'),
    },
    {
      label: 'Open Tickets',
      count: approvals.open_tickets || 0,
      icon: TicketCheck,
      tone: 'rose',
      onClick: () => navigate('/admin/tickets'),
    },
    {
      label: 'Unassigned Dept',
      count: stats.unassigned_department_count || 0,
      icon: AlertTriangle,
      tone: 'slate',
      onClick: () => onNavigate('emp-list', { department: 'unassigned' }),
    },
  ];

  const toneClasses = {
    amber: 'bg-amber-50 border-amber-200 text-amber-800 hover:bg-amber-100/70',
    sky: 'bg-sky-50 border-sky-200 text-sky-800 hover:bg-sky-100/70',
    orange: 'bg-orange-50 border-orange-200 text-orange-800 hover:bg-orange-100/70',
    teal: 'bg-teal-50 border-teal-200 text-teal-800 hover:bg-teal-100/70',
    rose: 'bg-rose-50 border-rose-200 text-rose-800 hover:bg-rose-100/70',
    slate: 'bg-slate-100 border-slate-300 text-slate-800 hover:bg-slate-200/70',
  };

  const adminModules = [
    { label: 'HR Analytics', desc: 'Attrition, leave & KPIs', icon: BarChart3, route: '/admin/hr/analytics', color: 'text-teal-700 bg-teal-50' },
    { label: 'Leave Approvals', desc: 'Approve or reject requests', icon: CheckSquare, route: '/portal/leave-approvals', color: 'text-amber-700 bg-amber-50' },
    { label: 'Attendance Report', desc: 'Daily punch-in & late marks', icon: Clock, route: '/admin/workforce-report', color: 'text-sky-700 bg-sky-50' },
    { label: 'Payroll Admin', desc: 'Salary structures & payslips', icon: Wallet, route: '/admin/payroll', color: 'text-emerald-700 bg-emerald-50' },
    { label: 'Reimbursements', desc: 'Review employee claims', icon: Receipt, route: '/admin/reimbursements/all', color: 'text-orange-700 bg-orange-50' },
    { label: 'RBAC & Permissions', desc: 'Manage 9 packs & access', icon: ShieldCheck, route: '/admin/rbac', color: 'text-violet-700 bg-violet-50' },
    { label: 'Attendance Rules', desc: 'Shifts, grace & geo-fence', icon: Settings, route: '/admin/hr/settings', color: 'text-slate-700 bg-slate-100' },
    { label: 'Holiday Calendar', desc: 'Public & optional holidays', icon: Calendar, route: '/admin/hr/holidays', color: 'text-pink-700 bg-pink-50' },
    { label: 'Growth Pool (30:70)', desc: 'Quarterly incentive matrix', icon: Scale, route: '/admin/growth-pool', color: 'text-indigo-700 bg-indigo-50' },
    { label: 'Employee Tasks', desc: 'Cross-team task board', icon: Briefcase, route: '/admin/employee-tasks', color: 'text-cyan-700 bg-cyan-50' },
    { label: 'HR Audit Log', desc: 'Policy & role change trail', icon: History, route: '/admin/hr/audit', color: 'text-rose-700 bg-rose-50' },
    { label: 'Main Admin CRM', desc: 'Cases, sales & pre-assessments', icon: Home, route: '/admin', color: 'text-teal-800 bg-teal-100/70' },
  ];

  const attendanceSegments = [
    { key: 'present', label: 'On Time', value: todayAtt.present || 0, icon: UserCheck, color: 'bg-emerald-500', pill: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
    { key: 'late', label: 'Late', value: todayAtt.late || 0, icon: Clock, color: 'bg-amber-500', pill: 'bg-amber-50 text-amber-700 border-amber-200' },
    { key: 'wfh', label: 'WFH', value: todayAtt.wfh || 0, icon: Laptop, color: 'bg-sky-500', pill: 'bg-sky-50 text-sky-700 border-sky-200' },
    { key: 'on_leave', label: 'On Leave', value: todayAtt.on_leave || 0, icon: Coffee, color: 'bg-violet-500', pill: 'bg-violet-50 text-violet-700 border-violet-200' },
    { key: 'not_punched_in', label: 'Not Punched', value: todayAtt.not_punched_in || 0, icon: UserX, color: 'bg-slate-300', pill: 'bg-slate-50 text-slate-600 border-slate-200' },
  ];
  const attDenominator = Math.max(todayAtt.total_active || stats.active || 1, 1);

  return (
    <div className="space-y-6 p-6" data-testid="employees-dashboard">
      {/* Header */}
      <div className="flex items-start justify-between flex-wrap gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <h1 className="text-3xl font-bold text-slate-900">Admin Workforce Dashboard</h1>
            <Badge className="bg-teal-50 text-teal-700 border border-teal-200 font-medium">
              Admin Console
            </Badge>
          </div>
          <p className="text-slate-500 mt-1 text-sm">
            {todayLabel} · {stats.total} internal staff across {activeDeptsCount} active departments
            {totalPendingActions > 0 ? ` · ${totalPendingActions} pending items` : ''}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            onClick={() => load(true)}
            variant="outline"
            size="sm"
            disabled={refreshing}
            data-testid="refresh-dashboard-btn"
          >
            <RefreshCw className={`h-4 w-4 mr-1.5 ${refreshing ? 'animate-spin' : ''}`} /> Refresh
          </Button>
          <Button onClick={() => navigate('/admin')} variant="outline" size="sm" data-testid="quick-main-admin-btn">
            <ExternalLink className="h-4 w-4 mr-1.5" /> Main Admin CRM
          </Button>
          <Button onClick={() => onNavigate('emp-departments')} variant="outline" size="sm" data-testid="quick-departments-btn">
            <Building2 className="h-4 w-4 mr-1.5" /> Departments
          </Button>
          <Button onClick={() => onNavigate('emp-org-chart')} variant="outline" size="sm" data-testid="quick-org-btn">
            <Network className="h-4 w-4 mr-1.5" /> Org Chart
          </Button>
          <Button onClick={() => onNavigate('emp-add')} size="sm" className="bg-teal-700 hover:bg-teal-800 text-white" data-testid="quick-add-employee-btn">
            <Plus className="h-4 w-4 mr-1.5" /> Add Employee
          </Button>
        </div>
      </div>

      {/* Stat cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          icon={Users}
          label="Total Employees"
          value={stats.total}
          sub={`${stats.active} active · ${(stats.inactive || 0) + (stats.terminated || 0)} inactive`}
          color="border-l-leamss-teal-500"
          accent="text-leamss-teal-600"
          onClick={() => onNavigate('emp-list')}
          testid="stat-total"
        />
        <StatCard
          icon={UserCheck}
          label="Active Workforce"
          value={stats.active}
          sub={`${punchedToday} punched in today (${todayAtt.wfh || 0} WFH)`}
          color="border-l-emerald-500"
          accent="text-emerald-600"
          onClick={() => onNavigate('emp-list', { status: 'active' })}
          testid="stat-active"
        />
        <StatCard
          icon={Coffee}
          label="On Leave Today"
          value={todayAtt.on_leave ?? stats.on_leave ?? 0}
          sub={`${approvals.leaves || 0} pending leave requests`}
          color="border-l-amber-500"
          accent="text-amber-600"
          onClick={() => navigate('/portal/leave-approvals')}
          testid="stat-onleave"
        />
        <StatCard
          icon={UserPlus}
          label="New This Month"
          value={stats.new_this_month}
          sub={`Joined in ${monthName}`}
          color="border-l-leamss-red-500"
          accent="text-leamss-red-600"
          onClick={() => onNavigate('emp-list')}
          testid="stat-new"
        />
      </div>

      {/* Admin Action Queue */}
      <Card className="p-4" data-testid="admin-action-queue">
        <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
          <h2 className="text-sm font-semibold text-slate-800 uppercase tracking-wider flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-teal-700" /> Admin Action Center
          </h2>
          <span className="text-xs text-slate-500">Click any item to review or resolve</span>
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
          {actionItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.label}
                type="button"
                onClick={item.onClick}
                className={`flex items-center justify-between p-3 rounded-xl border text-left transition-all ${toneClasses[item.tone]}`}
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <Icon className="h-3.5 w-3.5 flex-shrink-0" />
                    <span className="text-xs font-medium truncate">{item.label}</span>
                  </div>
                  <p className="text-xl font-bold mt-1 tabular-nums">{item.count}</p>
                </div>
                <ArrowRight className="h-3.5 w-3.5 opacity-60 flex-shrink-0" />
              </button>
            );
          })}
        </div>
      </Card>

      {/* Main Analytics Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          {/* Today's Attendance Snapshot */}
          <Card className="p-6" data-testid="today-attendance-card">
            <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
              <div>
                <h3 className="text-lg font-semibold text-slate-900 flex items-center gap-2">
                  <Clock className="h-5 w-5 text-teal-700" /> Today&apos;s Attendance Overview
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Live status across {todayAtt.total_active || stats.active} active employees ({todayAtt.date || 'Today'})
                </p>
              </div>
              <button
                onClick={() => navigate('/admin/workforce-report')}
                className="text-xs text-teal-700 hover:underline flex items-center gap-1 font-medium"
              >
                Full Report <ArrowRight className="h-3 w-3" />
              </button>
            </div>

            {/* Segmented bar */}
            <div className="h-3 bg-slate-100 rounded-full overflow-hidden flex mb-4">
              {attendanceSegments
                .filter((s) => s.key !== 'wfh' && s.value > 0)
                .map((s) => (
                  <div
                    key={s.key}
                    className={`${s.color} h-full transition-all duration-500`}
                    style={{ width: `${(s.value / attDenominator) * 100}%` }}
                    title={`${s.label}: ${s.value}`}
                  />
                ))}
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2.5">
              {attendanceSegments.map((s) => {
                const Icon = s.icon;
                return (
                  <div key={s.key} className={`p-3 rounded-lg border ${s.pill}`}>
                    <div className="flex items-center gap-1.5 text-xs font-medium">
                      <Icon className="h-3.5 w-3.5" />
                      <span>{s.label}</span>
                    </div>
                    <p className="text-2xl font-bold mt-1 tabular-nums">{s.value}</p>
                  </div>
                );
              })}
            </div>
          </Card>

          {/* Department breakdown */}
          <Card className="p-6" data-testid="department-breakdown-card">
            <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
              <div>
                <h3 className="text-lg font-semibold text-slate-900 flex items-center gap-2">
                  <TrendingUp className="h-5 w-5 text-teal-700" /> Department Breakdown
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Click any department to filter employees
                  {stats.unassigned_department_count > 0 && ` · ${stats.unassigned_department_count} unassigned`}
                </p>
              </div>
              <button onClick={() => onNavigate('emp-departments')} className="text-xs text-teal-700 hover:underline flex items-center gap-1 font-medium">
                Manage departments <ArrowRight className="h-3 w-3" />
              </button>
            </div>
            {stats.department_breakdown.length === 0 ? (
              <p className="text-slate-500 text-sm">No departments populated yet</p>
            ) : (
              <div className="space-y-3">
                {stats.department_breakdown.map(d => {
                  const key = d.department || 'unassigned';
                  return (
                    <DeptBar
                      key={key}
                      name={d.department_name || formatLabel(key)}
                      count={d.count}
                      total={stats.total}
                      color={DEPT_COLORS[key.toLowerCase()] || '#64748b'}
                      onClick={() => onNavigate('emp-list', { department: key })}
                    />
                  );
                })}
              </div>
            )}
          </Card>
        </div>

        {/* Right column: Role Breakdown + Recently Joined */}
        <div className="space-y-6">
          {/* Role distribution */}
          <Card className="p-6" data-testid="role-breakdown-card">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-slate-900 flex items-center gap-2">
                <Briefcase className="h-5 w-5 text-teal-700" /> Role Distribution
              </h3>
              <button onClick={() => navigate('/admin/rbac')} className="text-xs text-teal-700 hover:underline flex items-center gap-1 font-medium">
                RBAC <ArrowRight className="h-3 w-3" />
              </button>
            </div>
            {(stats.role_breakdown || []).length === 0 ? (
              <p className="text-slate-500 text-sm">No roles assigned yet</p>
            ) : (
              <div className="space-y-2">
                {stats.role_breakdown.slice(0, 7).map((r) => (
                  <button
                    key={r.role || 'unassigned'}
                    type="button"
                    onClick={() => onNavigate('emp-list', { role: r.role || 'unassigned' })}
                    className="w-full flex items-center justify-between px-3 py-2 rounded-lg bg-slate-50 hover:bg-teal-50/70 transition-colors text-sm"
                  >
                    <span className="font-medium text-slate-700 truncate">{formatLabel(r.role)}</span>
                    <Badge variant="outline" className="bg-white tabular-nums">{r.count}</Badge>
                  </button>
                ))}
              </div>
            )}
          </Card>

          {/* Recent joiners */}
          <Card className="p-6" data-testid="recent-joiners-card">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-slate-900 flex items-center gap-2">
                <UserPlus className="h-5 w-5 text-teal-700" /> Recently Joined
              </h3>
              <button onClick={() => onNavigate('emp-list')} className="text-xs text-teal-700 hover:underline flex items-center gap-1 font-medium">
                Directory <ArrowRight className="h-3 w-3" />
              </button>
            </div>
            {recent.length === 0 ? (
              <p className="text-slate-500 text-sm">No recent joiners</p>
            ) : (
              <div className="space-y-2.5">
                {recent.map(u => (
                  <div
                    key={u.id}
                    className="flex items-center gap-3 p-2 hover:bg-slate-50 rounded-lg cursor-pointer transition-colors"
                    onClick={() => onNavigate('emp-list', { employeeId: u.id })}
                    data-testid={`recent-emp-${u.id}`}
                  >
                    <div className="w-10 h-10 rounded-full bg-gradient-to-br from-teal-500 to-leamss-teal-600 flex items-center justify-center text-white font-semibold text-sm flex-shrink-0">
                      {(u.name || '?').charAt(0).toUpperCase()}
                    </div>
                    <div className="flex-1 min-w-0">
                      <p className="font-medium text-slate-800 text-sm truncate">{u.name}</p>
                      <p className="text-xs text-slate-500 truncate">
                        {u.designation || formatLabel(u.rbac_role)} · {formatLabel(u.department)}
                      </p>
                      {(u.date_of_joining || u.created_at) && (
                        <p className="text-[11px] text-slate-400">
                          Joined {formatDateShort(u.date_of_joining || u.created_at)}
                        </p>
                      )}
                    </div>
                    <Badge variant="outline" className="text-xs font-mono flex-shrink-0">{u.employee_id || '—'}</Badge>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      </div>

      {/* Admin Controls & HR Suite */}
      <Card className="p-6" data-testid="admin-modules-grid">
        <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
          <div>
            <h3 className="text-lg font-semibold text-slate-900">Admin & HR Controls</h3>
            <p className="text-xs text-slate-500">Direct access to HR governance, payroll, attendance, and CRM administration</p>
          </div>
          {stats.missing_manager_count > 0 && (
            <button
              type="button"
              onClick={() => onNavigate('emp-org-chart')}
              className="text-xs text-amber-700 bg-amber-50 border border-amber-200 px-2.5 py-1 rounded-full hover:bg-amber-100 transition-colors"
            >
              {stats.missing_manager_count} employees without reporting manager → View Org Chart
            </button>
          )}
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
          {adminModules.map((mod) => {
            const Icon = mod.icon;
            return (
              <button
                key={mod.label}
                type="button"
                onClick={() => navigate(mod.route)}
                className="group flex items-start gap-3 p-3.5 rounded-xl border border-slate-200 hover:border-teal-400 hover:shadow-sm bg-white text-left transition-all"
              >
                <div className={`p-2 rounded-lg flex-shrink-0 ${mod.color}`}>
                  <Icon className="h-4 w-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-1">
                    <p className="text-sm font-semibold text-slate-800 group-hover:text-teal-700 truncate">{mod.label}</p>
                    <ArrowRight className="h-3.5 w-3.5 text-slate-300 group-hover:text-teal-600 flex-shrink-0" />
                  </div>
                  <p className="text-xs text-slate-500 truncate mt-0.5">{mod.desc}</p>
                </div>
              </button>
            );
          })}
        </div>
      </Card>
    </div>
  );
}
