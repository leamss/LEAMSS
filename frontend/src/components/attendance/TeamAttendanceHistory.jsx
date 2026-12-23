import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  Users, Calendar, Clock, MapPin, ExternalLink, Globe, Shield,
  Search, Filter, RotateCcw, AlertTriangle, CheckCircle2,
  ChevronRight, ArrowUpRight, User, Building2, Briefcase, Eye,
  X, Check, AlertCircle, Loader2, Sparkles, Navigation, Building,
  Laptop, MessageSquare, Utensils, Coffee, PhoneCall, BookOpen, History
} from 'lucide-react';
import { getOfficeDistanceStatus, LEAMSS_OFFICE } from '../../utils/officeLocation';
import ActivityAuditModal from './ActivityAuditModal';
import AttendanceExcelExportBar from './AttendanceExcelExportBar';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const getTodayStr = () => {
  const d = new Date();
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
};

const getYesterdayStr = () => {
  const d = new Date();
  d.setDate(d.getDate() - 1);
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
};

const fmtTimeDisplay = (isoOrTime) => {
  if (!isoOrTime) return '—';
  if (isoOrTime.length === 5 && isoOrTime.includes(':')) {
    // HH:MM format
    const [h, m] = isoOrTime.split(':').map(Number);
    const d = new Date();
    d.setHours(h, m, 0, 0);
    return d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: true });
  }
  try {
    let s = String(isoOrTime);
    if (s.includes('+00:00')) s = s.replace('+00:00', '+05:30');
    else if (s.endsWith('Z')) s = s.replace(/Z$/, '+05:30');
    const d = new Date(s);
    if (isNaN(d.getTime())) return isoOrTime;
    return d.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: true, timeZone: 'Asia/Kolkata' });
  } catch (e) {
    return isoOrTime;
  }
};

const fmtAgeMinutes = (mins) => {
  if (mins == null || isNaN(mins) || mins < 0) return '';
  if (mins < 1) return 'Just now';
  if (mins < 60) return `${mins}m ago`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m > 0 ? `${h}h ${m}m ago` : `${h}h ago`;
};

const getLivePingMeta = (lp, rec, nowMs) => {
  if (!lp) return null;
  let ageMinutes = lp.age_minutes ?? null;
  if (lp.captured_at) {
    try {
      let s = String(lp.captured_at);
      if (s.includes('+00:00')) s = s.replace('+00:00', '+05:30');
      else if (s.endsWith('Z')) s = s.replace(/Z$/, '+05:30');
      const d = new Date(s);
      if (!isNaN(d.getTime())) {
        ageMinutes = Math.max(0, Math.floor((nowMs - d.getTime()) / 60000));
      }
    } catch (_) {}
  }
  const freshness =
    ageMinutes == null ? 'unknown' : ageMinutes <= 5 ? 'live' : ageMinutes <= 15 ? 'recent' : 'stale';
  const ipChanged = Boolean(
    lp.ip_changed ||
      (lp.ip_address && rec?.punch_in_ip && rec.punch_in_ip !== '—' && lp.ip_address !== rec.punch_in_ip)
  );
  const deviceChanged = Boolean(lp.device_changed);
  return {
    ageMinutes,
    ageLabel: fmtAgeMinutes(ageMinutes),
    freshness,
    ipChanged,
    deviceChanged,
  };
};

export default function TeamAttendanceHistory() {
  const [targetDate, setTargetDate] = useState(getTodayStr());
  const [department, setDepartment] = useState('all');
  const [employeeFilter, setEmployeeFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [searchQuery, setSearchQuery] = useState('');

  const [data, setData] = useState(null);
  const [pendingRegs, setPendingRegs] = useState([]);
  const [regBusyId, setRegBusyId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [autoLive, setAutoLive] = useState(true);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [selectedAuditLog, setSelectedAuditLog] = useState(null);
  const [selectedEmployeeForActivityAudit, setSelectedEmployeeForActivityAudit] = useState(null);
  const [accessError, setAccessError] = useState(null);

  // HR / Manager direct offline activity adjustment (single or bulk Wi-Fi outage)
  const [showAdjustModal, setShowAdjustModal] = useState(false);
  const [adjustUserIds, setAdjustUserIds] = useState([]);
  const [adjustDate, setAdjustDate] = useState(targetDate);
  const [adjustActivity, setAdjustActivity] = useState('personal_work');
  const [adjustStart, setAdjustStart] = useState('');
  const [adjustEnd, setAdjustEnd] = useState('');
  const [adjustReason, setAdjustReason] = useState('');
  const [adjustSubmitting, setAdjustSubmitting] = useState(false);

  const openAdjustModal = (rec = null) => {
    setAdjustDate(rec?.date || targetDate);
    setAdjustUserIds(rec?.user_id ? [rec.user_id] : []);
    setAdjustActivity('personal_work');
    setAdjustStart('');
    setAdjustEnd('');
    setAdjustReason('');
    setShowAdjustModal(true);
  };

  const handleSaveOfflineAdjustment = async () => {
    if (!adjustUserIds.length) {
      toast.error('Please select at least one employee');
      return;
    }
    if (!adjustStart || !adjustEnd || adjustStart >= adjustEnd) {
      toast.error('End time must be after start time');
      return;
    }
    if (adjustReason.trim().length < 5) {
      toast.error('Reason must be at least 5 characters');
      return;
    }
    setAdjustSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/attendance/activity/admin-adjust`,
        {
          user_ids: adjustUserIds,
          date: adjustDate,
          activity: adjustActivity,
          start_time: adjustStart,
          end_time: adjustEnd,
          reason: adjustReason.trim(),
        },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(`✅ Recorded offline status for ${r.data.updated_count} employee${r.data.updated_count > 1 ? 's' : ''}`);
      if (r.data.skipped_count > 0) {
        toast.info(`Skipped ${r.data.skipped_count} employee(s) who had not punched in on ${adjustDate}.`);
      }
      setShowAdjustModal(false);
      fetchHistory(true);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to record offline status');
    } finally {
      setAdjustSubmitting(false);
    }
  };

  const fetchHistory = useCallback(async (isSilent = false) => {
    if (!isSilent) setLoading(true);
    else setRefreshing(true);
    setAccessError(null);

    try {
      const token = localStorage.getItem('token');
      const params = new URLSearchParams();
      if (targetDate) params.append('target_date', targetDate);
      if (department && department !== 'all') params.append('department', department);
      if (employeeFilter && employeeFilter !== 'all') params.append('employee_id', employeeFilter);
      if (statusFilter && statusFilter !== 'all') params.append('status', statusFilter);

      const [r, rInbox] = await Promise.all([
        axios.get(`${API}/attendance/team-history?${params.toString()}`, {
          headers: { Authorization: `Bearer ${token}` }
        }),
        axios.get(`${API}/attendance/regularizations/inbox?status=pending`, {
          headers: { Authorization: `Bearer ${token}` }
        }).catch(() => ({ data: [] })),
      ]);
      setData(r.data);
      setPendingRegs(Array.isArray(rInbox.data) ? rInbox.data : []);
    } catch (e) {
      if (e.response?.status === 403) {
        setAccessError(e.response?.data?.detail || 'Access restricted: Only HR Head and Admin can view this.');
      } else {
        toast.error('Failed to load team attendance records');
      }
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [targetDate, department, employeeFilter, statusFilter]);

  const handleRegDecision = async (regId, decision) => {
    setRegBusyId(regId);
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/attendance/regularizations/${regId}/decide`,
        { decision, note: decision === 'approved' ? 'Approved via Attendance Audit' : 'Rejected via Attendance Audit' },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(`Regularization ${decision}`);
      fetchHistory(true);
    } catch (e) {
      toast.error(e.response?.data?.detail || `Failed to mark ${decision}`);
    } finally {
      setRegBusyId(null);
    }
  };

  useEffect(() => {
    fetchHistory();
  }, [fetchHistory]);

  // Keep live age labels ticking every 15s
  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 15000);
    return () => clearInterval(t);
  }, []);

  // Auto-refresh today's live attendance every 30s + when tab regains focus
  useEffect(() => {
    const viewingToday = targetDate === getTodayStr();
    if (!viewingToday || !autoLive) return undefined;

    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') {
        fetchHistory(true);
      }
    }, 30000);

    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        fetchHistory(true);
      }
    };
    document.addEventListener('visibilitychange', onVisible);

    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [targetDate, autoLive, fetchHistory]);

  const records = (data?.records || []).filter((r) => {
    if (!searchQuery.trim()) return true;
    const q = searchQuery.toLowerCase();
    return (
      (r.employee_name || '').toLowerCase().includes(q) ||
      (r.employee_id || '').toLowerCase().includes(q) ||
      (r.email || '').toLowerCase().includes(q) ||
      (r.department || '').toLowerCase().includes(q) ||
      (r.punch_in_location || '').toLowerCase().includes(q) ||
      (r.punch_in_ip || '').toLowerCase().includes(q)
    );
  });

  const summary = data?.summary || {
    total_records: 0,
    present: 0,
    late: 0,
    short_hours: 0,
    in_progress: 0,
    completed: 0,
    not_punched: 0,
  };

  if (accessError) {
    return (
      <Card className="p-8 text-center space-y-3 bg-white border border-slate-200 rounded-2xl shadow-xs" data-testid="access-restricted-card">
        <div className="w-12 h-12 rounded-full bg-rose-100 flex items-center justify-center text-rose-600 mx-auto">
          <Shield className="h-6 w-6" />
        </div>
        <h3 className="text-base font-bold text-slate-900">Access Restricted</h3>
        <p className="text-xs text-slate-500 max-w-md mx-auto">
          {accessError}
        </p>
      </Card>
    );
  }

  const isToday = targetDate === getTodayStr();

  const modalAuditOfficeDist = selectedAuditLog ? (
    getOfficeDistanceStatus(
      selectedAuditLog.punch_in_lat,
      selectedAuditLog.punch_in_lng,
      data?.office_info,
      { ip: selectedAuditLog.punch_in_ip, accuracy: selectedAuditLog.punch_in_accuracy }
    ) || (selectedAuditLog.punch_in_distance_label ? {
      label: selectedAuditLog.punch_in_distance_label,
      isAtOffice: selectedAuditLog.punch_in_is_at_office,
      meters: selectedAuditLog.punch_in_distance_meters,
    } : null)
  ) : null;

  return (
    <div className="space-y-6" data-testid="team-attendance-history-view">
      {/* ── TOP HEADER & ACCESS BADGE ── */}
      <div className="bg-white p-5 rounded-2xl border border-slate-200/90 shadow-xs flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5 flex-wrap">
            <div className="w-10 h-10 rounded-xl bg-emerald-100 flex items-center justify-center text-emerald-700 shadow-xs">
              <Users className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-bold text-slate-900">
                  {data?.can_view_all ? 'Organization Attendance & Punch History' : 'Team Attendance & Punch History'}
                </h2>
                <Badge className={data?.can_view_all ? 'bg-purple-100 text-purple-800 hover:bg-purple-100 border border-purple-200' : 'bg-emerald-100 text-emerald-800 hover:bg-emerald-100 border border-emerald-200'}>
                  {data?.can_view_all ? 'Admin & HR Oversight' : 'Reporting Manager View'}
                </Badge>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                {data?.can_view_all
                  ? 'Real-time company-wide punch-in logs, completed hours, street-level GPS locations, and IP addresses.'
                  : `Viewing attendance records for your direct reports (${data?.total_team_members || 0} team members).`}
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isToday && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setAutoLive((v) => !v)}
              className={`text-xs h-9 flex items-center gap-1.5 ${
                autoLive
                  ? 'bg-emerald-50 border-emerald-300 text-emerald-800 hover:bg-emerald-100'
                  : 'bg-white border-slate-300 text-slate-600'
              }`}
              title="Automatically poll live employee GPS every 30 seconds"
              data-testid="toggle-auto-live-btn"
            >
              <span className={`w-2 h-2 rounded-full ${autoLive ? 'bg-emerald-500 animate-pulse' : 'bg-slate-400'}`} />
              {autoLive ? 'Auto-Live (30s)' : 'Auto-Live Paused'}
            </Button>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={() => fetchHistory(true)}
            disabled={refreshing}
            className="text-xs h-9 bg-white hover:bg-slate-50 border-slate-300 text-slate-700 flex items-center gap-1.5"
            data-testid="refresh-team-attendance-btn"
          >
            <RotateCcw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin text-emerald-600' : ''}`} />
            {refreshing ? 'Updating...' : 'Refresh Logs'}
          </Button>
        </div>
      </div>

      {/* ── KPI STAT SUMMARY CARDS ── */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
        <Card className="p-3.5 bg-white border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold text-slate-500 uppercase">Total Logged</span>
            <Users className="h-4 w-4 text-slate-400" />
          </div>
          <p className="text-2xl font-bold text-slate-900 mt-1 tabular-nums">{summary.total_records}</p>
          <p className="text-[10px] text-slate-400 mt-0.5">Records found</p>
        </Card>

        <Card className="p-3.5 bg-white border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold text-slate-500 uppercase">On Time</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
          </div>
          <p className="text-2xl font-bold text-emerald-600 mt-1 tabular-nums">{summary.present}</p>
          <p className="text-[10px] text-slate-400 mt-0.5">Punched on time</p>
        </Card>

        <Card className="p-3.5 bg-white border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold text-slate-500 uppercase">Late Arrivals</span>
            <AlertTriangle className="h-4 w-4 text-amber-600" />
          </div>
          <p className="text-2xl font-bold text-amber-600 mt-1 tabular-nums">{summary.late}</p>
          <p className="text-[10px] text-slate-400 mt-0.5">&gt;15 min grace</p>
        </Card>

        <Card className="p-3.5 bg-white border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold text-slate-500 uppercase">Completed</span>
            <Check className="h-4 w-4 text-blue-600" />
          </div>
          <p className="text-2xl font-bold text-blue-600 mt-1 tabular-nums">{summary.completed}</p>
          <p className="text-[10px] text-slate-400 mt-0.5">Punched out</p>
        </Card>

        <Card className="p-3.5 bg-white border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold text-slate-500 uppercase">In Progress</span>
            <Clock className="h-4 w-4 text-emerald-500" />
          </div>
          <p className="text-2xl font-bold text-emerald-700 mt-1 tabular-nums">{summary.in_progress}</p>
          <p className="text-[10px] text-slate-400 mt-0.5">Currently working</p>
        </Card>

        <Card className="p-3.5 bg-white border border-slate-200 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold text-slate-500 uppercase">Pending Punch</span>
            <AlertCircle className="h-4 w-4 text-rose-500" />
          </div>
          <p className="text-2xl font-bold text-rose-600 mt-1 tabular-nums">{summary.not_punched}</p>
          <p className="text-[10px] text-slate-400 mt-0.5">Not punched today</p>
        </Card>
      </div>

      {/* ── FILTERS BAR ── */}
      <Card className="p-4 bg-white border border-slate-200 shadow-xs space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 flex-wrap">
            {/* Date input */}
            <div className="flex items-center gap-1.5 bg-slate-50 px-2.5 py-1.5 rounded-lg border border-slate-200">
              <Calendar className="h-4 w-4 text-slate-500" />
              <input
                type="date"
                value={targetDate}
                onChange={(e) => setTargetDate(e.target.value)}
                className="bg-transparent text-xs font-medium text-slate-800 outline-none"
                data-testid="attendance-date-picker"
              />
            </div>

            <Button
              size="sm"
              variant={isToday ? 'default' : 'outline'}
              className={`h-8 text-xs ${isToday ? 'bg-emerald-600 text-white' : 'bg-white'}`}
              onClick={() => setTargetDate(getTodayStr())}
            >
              Today
            </Button>

            <Button
              size="sm"
              variant="outline"
              className="h-8 text-xs bg-white text-slate-700"
              onClick={() => setTargetDate(getYesterdayStr())}
            >
              Yesterday
            </Button>

            {/* Department dropdown (for Admin / HR) */}
            {data?.can_view_all && data?.departments?.length > 0 && (
              <div className="flex items-center gap-1 bg-slate-50 px-2.5 py-1.5 rounded-lg border border-slate-200">
                <Building2 className="h-3.5 w-3.5 text-slate-400" />
                <select
                  value={department}
                  onChange={(e) => setDepartment(e.target.value)}
                  className="bg-transparent text-xs font-medium text-slate-800 outline-none uppercase"
                  data-testid="attendance-department-filter"
                >
                  <option value="all">All Departments</option>
                  {data.departments.map((d) => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
              </div>
            )}

            {/* Employee dropdown */}
            {data?.employees_filter?.length > 0 && (
              <div className="flex items-center gap-1 bg-slate-50 px-2.5 py-1.5 rounded-lg border border-slate-200">
                <User className="h-3.5 w-3.5 text-slate-400" />
                <select
                  value={employeeFilter}
                  onChange={(e) => setEmployeeFilter(e.target.value)}
                  className="bg-transparent text-xs font-medium text-slate-800 outline-none max-w-[170px] truncate"
                  data-testid="attendance-employee-filter"
                >
                  <option value="all">All Employees</option>
                  {data.employees_filter.map((emp) => (
                    <option key={emp.id} value={emp.id}>
                      {emp.name} ({emp.employee_id || emp.department})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {/* Status dropdown */}
            <div className="flex items-center gap-1 bg-slate-50 px-2.5 py-1.5 rounded-lg border border-slate-200">
              <Filter className="h-3.5 w-3.5 text-slate-400" />
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="bg-transparent text-xs font-medium text-slate-800 outline-none"
                data-testid="attendance-status-filter"
              >
                <option value="all">All Statuses</option>
                <option value="completed">Completed Shift</option>
                <option value="complete">Full Day (Complete)</option>
                <option value="half_day">Half Day (0.5d)</option>
                <option value="in_progress">In Progress</option>
                <option value="short_hours">Short Hours</option>
              </select>
            </div>
          </div>

          {/* Search bar */}
          <div className="flex items-center gap-2 flex-1 sm:flex-initial min-w-[200px]">
            <div className="relative w-full">
              <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                placeholder="Search name, ID, IP, location..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full text-xs pl-8 pr-3 py-1.5 bg-slate-50 border border-slate-200 rounded-lg text-slate-800 focus:outline-emerald-500"
                data-testid="attendance-search-input"
              />
            </div>
          </div>
        </div>
        <div className="mt-3 pt-3 border-t border-slate-100">
          <AttendanceExcelExportBar
            defaultDepartment={department}
            departmentsList={data?.departments || null}
          />
        </div>
      </Card>

      {/* ── NOT PUNCHED IN TODAY ALERT SECTION ── */}
      {isToday && data?.not_punched_members?.length > 0 && (
        <Card className="p-4 bg-gradient-to-r from-rose-50/70 to-white border border-rose-200 shadow-xs">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-2.5">
              <AlertCircle className="h-4 w-4 text-rose-600 mt-0.5 flex-shrink-0" />
              <div>
                <p className="text-xs font-bold text-rose-900">
                  {data.not_punched_members.length} Employee{data.not_punched_members.length > 1 ? 's' : ''} have not punched in today yet
                </p>
                <div className="flex flex-wrap gap-2 mt-2">
                  {data.not_punched_members.map((np) => (
                    <Badge key={np.user_id} variant="outline" className="bg-white border-rose-200 text-rose-900 text-xs py-1 px-2.5 flex items-center gap-1.5">
                      <span className="w-1.5 h-1.5 rounded-full bg-rose-500" />
                      <span className="font-semibold">{np.name}</span>
                      <span className="text-[10px] text-slate-400">({np.employee_id})</span>
                      <span className="text-[10px] text-slate-500 uppercase">{np.department}</span>
                      <span className="text-[10px] text-slate-400">· Mgr: {np.manager_name}</span>
                    </Badge>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </Card>
      )}

      {/* ── PENDING REGULARIZATION APPROVALS (AUTO OUT REAL TIME / TECH ERROR) ── */}
      {pendingRegs.length > 0 && (
        <Card className="p-4 bg-gradient-to-r from-amber-50/80 to-white border border-amber-300 shadow-xs space-y-2.5" data-testid="pending-regularizations-card">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <span className="text-xs font-bold text-amber-950 flex items-center gap-1.5">
              <AlertTriangle className="h-4 w-4 text-amber-600" />
              Pending Regularization Requests ({pendingRegs.length}) — Real Punch-Out / Technical Errors
            </span>
          </div>
          <div className="space-y-2">
            {pendingRegs.map((rg) => (
              <div key={rg.id} className="bg-white p-3 rounded-xl border border-amber-200 flex items-center justify-between flex-wrap gap-3 text-xs">
                <div className="space-y-0.5 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-bold text-slate-900">{rg.user_name}</span>
                    {rg.employee_id && <Badge variant="outline" className="text-[10px] font-mono">{rg.employee_id}</Badge>}
                    <Badge className="bg-amber-100 text-amber-900 border-amber-300 text-[10px] uppercase">{String(rg.request_type || '').replace(/_/g, ' ')}</Badge>
                    <span className="font-mono font-semibold text-slate-700">{rg.date}</span>
                  </div>
                  <p className="text-[11px] text-slate-600">
                    {rg.was_auto_punched_out && (
                      <span className="text-amber-800 font-medium mr-2">Auto Out was {fmtTimeDisplay(rg.system_punch_out_at) || '11:00 pm'}</span>
                    )}
                    {rg.request_type === 'activity_correction' && (
                      <span className="font-mono font-semibold text-rose-800 mr-2">
                        Status: {rg.activity_label || rg.activity} ({rg.activity_start_time} – {rg.activity_end_time})
                      </span>
                    )}
                    {rg.correct_punch_in && <span className="font-mono font-semibold text-purple-800 mr-2">Requested Real In: {rg.correct_punch_in}</span>}
                    {rg.correct_punch_out && <span className="font-mono font-semibold text-sky-800 mr-2">Requested Real Out: {rg.correct_punch_out}</span>}
                    <span>· Reason: {rg.reason}</span>
                  </p>
                </div>
                <div className="flex items-center gap-1.5 flex-shrink-0">
                  <Button
                    size="sm"
                    disabled={regBusyId === rg.id}
                    onClick={() => handleRegDecision(rg.id, 'approved')}
                    className="h-7 px-2.5 text-[11px] bg-emerald-600 hover:bg-emerald-700 text-white"
                  >
                    <Check className="h-3 w-3 mr-1" /> Approve
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={regBusyId === rg.id}
                    onClick={() => handleRegDecision(rg.id, 'rejected')}
                    className="h-7 px-2.5 text-[11px] border-rose-300 text-rose-700 hover:bg-rose-50"
                  >
                    <X className="h-3 w-3 mr-1" /> Reject
                  </Button>
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* ── DETAILED ATTENDANCE PUNCH RECORDS TABLE ── */}
      <Card className="bg-white border border-slate-200 shadow-xs overflow-hidden">
        <div className="p-4 border-b border-slate-100 flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-emerald-600" />
            <h3 className="font-bold text-sm text-slate-900">
              Punch In & Work Hours History ({records.length} Record{records.length !== 1 ? 's' : ''})
            </h3>
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => openAdjustModal(null)}
              className="h-7 text-[11px] border-rose-300 bg-rose-50 hover:bg-rose-100 text-rose-900 font-semibold"
              title="Record missed status (e.g., Personal Work or Wi-Fi outage) without disrupting active punch-ins"
              data-testid="record-offline-status-btn"
            >
              <Clock className="h-3 w-3 mr-1" /> Record Offline Status
            </Button>
            <span className="text-xs text-slate-500">
              Date: <strong>{targetDate}</strong>
            </span>
          </div>
        </div>

        {loading ? (
          <div className="p-12 flex flex-col items-center justify-center text-slate-400 space-y-3">
            <Loader2 className="h-6 w-6 animate-spin text-emerald-600" />
            <p className="text-xs">Loading attendance history & GPS locations...</p>
          </div>
        ) : records.length === 0 ? (
          <div className="p-12 text-center text-slate-400">
            <Users className="h-8 w-8 mx-auto text-slate-300 mb-2" />
            <p className="text-sm font-semibold text-slate-700">No attendance punch records found</p>
            <p className="text-xs text-slate-400 mt-1">Try selecting another date or adjusting your filters.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left" data-testid="team-attendance-table">
              <thead className="bg-slate-50 text-slate-600 uppercase tracking-wider text-[11px] border-b border-slate-200/80">
                <tr>
                  <th className="py-3 px-3.5">Employee</th>
                  <th className="py-3 px-3">Date & Shift</th>
                  <th className="py-3 px-3">Punch In</th>
                  <th className="py-3 px-3">Punch Out</th>
                  <th className="py-3 px-3">Work Hours</th>
                  <th className="py-3 px-3">Live Status</th>
                  <th className="py-3 px-3 min-w-[210px]">Performance Rate & Time Stats</th>
                  <th className="py-3 px-3 min-w-[235px]">Locations (In · Live · Out)</th>
                  <th className="py-3 px-3">IP Address</th>
                  <th className="py-3 px-3 text-right">Audit</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-slate-700">
                {records.map((rec) => {
                  const hasInCoords = rec.punch_in_lat && rec.punch_in_lng;
                  const mapsUrl = rec.punch_in_maps_url || (hasInCoords ? `https://www.google.com/maps?q=${rec.punch_in_lat},${rec.punch_in_lng}` : null);
                  const isComplete = rec.status === 'completed';
                  const isInProgress = rec.status === 'in_progress';

                  return (
                    <tr key={rec.id} className="hover:bg-slate-50/70 transition-colors">
                      {/* Employee Column */}
                      <td className="py-3 px-3.5">
                        <div className="flex items-center gap-2.5">
                          <div className="w-8 h-8 rounded-full bg-slate-100 flex items-center justify-center font-bold text-slate-700 text-xs flex-shrink-0 border border-slate-200">
                            {rec.employee_name?.charAt(0) || 'E'}
                          </div>
                          <div>
                            <p className="font-semibold text-slate-900 text-xs flex items-center gap-1.5">
                              {rec.employee_name}
                              <span className="font-mono text-[10px] bg-slate-100 text-slate-600 px-1.5 py-0.2 rounded font-normal">
                                {rec.employee_id}
                              </span>
                            </p>
                            <p className="text-[11px] text-slate-400">
                              {rec.designation} · <span className="uppercase text-slate-600 font-medium">{rec.department}</span>
                            </p>
                            <p className="text-[10px] text-slate-400">
                              Mgr: <span className="text-slate-600">{rec.manager_name}</span>
                            </p>
                          </div>
                        </div>
                      </td>

                      {/* Date & Shift Column */}
                      <td className="py-3 px-3">
                        <p className="font-medium text-slate-800">{rec.date}</p>
                        <p className="text-[11px] text-slate-500 font-mono">
                          {rec.shift_start} — {rec.shift_end}
                        </p>
                        <Badge variant="outline" className="text-[10px] uppercase mt-0.5 bg-white">
                          {rec.work_mode || 'office'}
                        </Badge>
                      </td>

                      {/* Punch In Column */}
                      <td className="py-3 px-3">
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="font-bold text-slate-900 text-xs font-mono">
                              {fmtTimeDisplay(rec.punch_in_at || rec.punch_in_time)}
                            </span>
                            {rec.is_late && (
                              <Badge className="bg-amber-100 text-amber-800 text-[10px] px-1 py-0 border-amber-300">
                                +{rec.late_by_minutes}m late
                              </Badge>
                            )}
                            {rec.punch_in_regularized && (
                              <Badge className="bg-purple-100 text-purple-900 text-[10px] px-1 py-0 border-purple-300" title={rec.regularization_reason || 'Tech error / regularized Punch-In'}>
                                Tech Error · Regularized
                              </Badge>
                            )}
                          </div>
                          {rec.punch_in_regularized && (
                            <div className="text-[10px] text-purple-700 font-medium">
                              Orig In: {rec.original_punch_in_at ? fmtTimeDisplay(rec.original_punch_in_at) : 'Not recorded'}
                            </div>
                          )}
                        </div>
                      </td>

                      {/* Punch Out Column */}
                      <td className="py-3 px-3">
                        {rec.punch_out_at ? (
                          <div className="space-y-0.5">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="font-bold text-slate-900 text-xs font-mono">
                                {fmtTimeDisplay(rec.punch_out_at || rec.punch_out_time)}
                              </span>
                              {rec.auto_punched_out && (
                                <Badge className="bg-amber-100 text-amber-900 border border-amber-300 text-[10px] px-1.5 py-0" title={rec.auto_punch_out_reason || 'Auto punched out at 11:00 PM IST'}>
                                  Auto Punch-Out
                                </Badge>
                              )}
                              {rec.punch_out_regularized && (
                                <Badge className="bg-sky-100 text-sky-900 border border-sky-300 text-[10px] px-1.5 py-0" title={rec.regularization_reason || 'Approved real punch-out time'}>
                                  Real Out (Regularized)
                                </Badge>
                              )}
                            </div>
                            {rec.auto_punched_out && (
                              <div className="text-[10px] text-amber-800 font-medium">
                                Calc: {rec.calculated_until_at ? `Shift End (${fmtTimeDisplay(rec.calculated_until_at)})` : 'Capped at Shift End'}
                              </div>
                            )}
                            {rec.punch_out_regularized && rec.original_auto_punched_out && (
                              <div className="text-[10px] text-sky-700 font-medium">
                                Auto was {fmtTimeDisplay(rec.original_punch_out_at) || '11:00 pm'}
                              </div>
                            )}
                          </div>
                        ) : isInProgress ? (
                          <Badge className="bg-emerald-50 text-emerald-700 border border-emerald-300 text-[10px] flex items-center gap-1 w-fit">
                            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse" />
                            In Progress
                          </Badge>
                        ) : (
                          <span className="text-slate-400 italic">—</span>
                        )}
                      </td>

                      {/* Work Hours Completed Column */}
                      <td className="py-3 px-3">
                        <div>
                          <p className="font-bold text-slate-900 font-mono text-xs">
                            {rec.work_hours_str}
                          </p>
                          {(rec.status === 'half_day' || rec.is_half_day) ? (
                            <Badge className="bg-orange-100 text-orange-800 text-[10px] mt-0.5 border border-orange-300">
                              Half Day (0.5d)
                            </Badge>
                          ) : rec.short_hours ? (
                            <Badge className="bg-rose-100 text-rose-800 text-[10px] mt-0.5 border-rose-300">
                              Short Hours (&lt;5h)
                            </Badge>
                          ) : null}
                          {rec.re_punch_count > 0 && (
                            <Badge className="bg-sky-100 text-sky-800 text-[10px] mt-0.5 ml-1 border border-sky-300">
                              {rec.re_punch_count + 1} Sessions
                            </Badge>
                          )}
                          {rec.is_overtime && rec.overtime_minutes > 0 && (
                            <Badge className="bg-indigo-100 text-indigo-800 text-[10px] mt-0.5 border-indigo-300">
                              +{rec.overtime_str} OT
                            </Badge>
                          )}
                          {(isComplete || rec.status === 'complete') && !rec.short_hours && !rec.is_half_day && !rec.is_overtime && (
                            <span className="text-[10px] text-emerald-700 font-medium">✓ 9h Target Met</span>
                          )}
                        </div>
                      </td>

                      {/* Live Status Column */}
                      <td className="py-3 px-3 min-w-[130px]">
                        {(() => {
                          const actMeta = rec.current_activity_meta || {};
                          const isWorking = rec.current_activity === 'working';
                          const isMeeting = rec.current_activity === 'meeting';
                          const isBreak = rec.current_activity === 'break' || rec.current_activity === 'long_break';
                          const isPersonal = rec.current_activity === 'personal_work';
                          const isDiscussion = rec.current_activity === 'discussion';

                          return (
                            <div className="space-y-1">
                              <Badge className={`text-[10px] font-semibold flex items-center gap-1 w-fit border ${
                                isWorking ? 'bg-emerald-50 text-emerald-800 border-emerald-300' :
                                isMeeting ? 'bg-blue-50 text-blue-800 border-blue-300' :
                                isDiscussion ? 'bg-indigo-50 text-indigo-800 border-indigo-300' :
                                isPersonal ? 'bg-rose-50 text-rose-800 border-rose-300' :
                                isBreak ? 'bg-amber-50 text-amber-800 border-amber-300' :
                                'bg-slate-50 text-slate-700 border-slate-300'
                              }`}>
                                {isWorking ? <Laptop className="h-2.5 w-2.5 text-emerald-600" /> :
                                 isMeeting ? <Users className="h-2.5 w-2.5 text-blue-600" /> :
                                 isDiscussion ? <MessageSquare className="h-2.5 w-2.5 text-indigo-600" /> :
                                 isPersonal ? <User className="h-2.5 w-2.5 text-rose-600" /> :
                                 isBreak ? <Coffee className="h-2.5 w-2.5 text-amber-600" /> :
                                 <Clock className="h-2.5 w-2.5 text-slate-500" />}
                                <span>{actMeta.label || (rec.status === 'in_progress' ? 'Desk Work' : 'Punched Out')}</span>
                              </Badge>

                              {rec.current_activity_started_at && isInProgress && (
                                <p className="text-[10px] text-slate-400 font-mono">
                                  Since {fmtTimeDisplay(rec.current_activity_started_at)}
                                </p>
                              )}
                              {rec.current_activity_notes && (
                                <p className="text-[10px] text-slate-500 italic truncate max-w-[130px]" title={rec.current_activity_notes}>
                                  "{rec.current_activity_notes}"
                                </p>
                              )}
                            </div>
                          );
                        })()}
                      </td>

                      {/* Performance Rate & Time Stats Column */}
                      <td className="py-3 px-3 min-w-[210px]">
                        {(() => {
                          const ai = rec.ai_efficiency;
                          const stats = rec.time_stats || ai?.time_stats;
                          const actFmt = rec.activity_summary?.formatted || {};
                          const perfRate = rec.performance_rate || ai?.performance_rate || (ai?.is_good ? 'good' : 'fair');
                          const score = ai?.score || (perfRate === 'good' ? 92 : 75);
                          const showSugg = rec.show_suggestions || ai?.show_suggestions;
                          const hasSuggestions = showSugg && (ai?.focus_more?.length > 0 || ai?.do_less?.length > 0);

                          return (
                            <div className="space-y-1.5">
                              {/* Performance Rate Badge */}
                              <div className="flex items-center gap-1.5 flex-wrap">
                                <Badge className={`text-[10px] font-bold px-1.5 py-0.2 border ${
                                  perfRate === 'good' ? 'bg-emerald-600 text-white border-emerald-700' :
                                  perfRate === 'fair' ? 'bg-sky-600 text-white border-sky-700' :
                                  perfRate === 'needs_improvement' ? 'bg-amber-600 text-white border-amber-700' :
                                  'bg-rose-600 text-white border-rose-700'
                                }`}>
                                  {perfRate === 'good' ? `🌟 Good (${score})` :
                                   perfRate === 'fair' ? `⚖️ Fair (${score})` :
                                   perfRate === 'needs_improvement' ? `⚠️ Needs Improvement (${score})` :
                                   `🚨 Poor (${score})`}
                                </Badge>
                              </div>

                              {/* Time Stats Breakdown Mini Bar */}
                              {stats ? (
                                <div className="space-y-1">
                                  <div className="h-1.5 w-full rounded-full bg-slate-100 overflow-hidden flex shadow-2xs">
                                    {stats.working_percentage > 0 && <div style={{ width: `${stats.working_percentage}%` }} className="bg-emerald-500 h-full" title={`Desk: ${stats.working_percentage}%`} />}
                                    {stats.meeting_percentage > 0 && <div style={{ width: `${stats.meeting_percentage}%` }} className="bg-blue-500 h-full" title={`Meeting: ${stats.meeting_percentage}%`} />}
                                    {stats.discussion_percentage > 0 && <div style={{ width: `${stats.discussion_percentage}%` }} className="bg-indigo-500 h-full" title={`Discussion: ${stats.discussion_percentage}%`} />}
                                    {stats.break_percentage > 0 && <div style={{ width: `${stats.break_percentage}%` }} className="bg-amber-400 h-full" title={`Breaks: ${stats.break_percentage}%`} />}
                                    {stats.personal_work_percentage > 0 && <div style={{ width: `${stats.personal_work_percentage}%` }} className="bg-rose-500 h-full" title={`Personal Work: ${stats.personal_work_percentage}%`} />}
                                  </div>
                                  <div className="flex items-center gap-1 text-[10px] font-mono text-slate-500 flex-wrap">
                                    <span>💼 {stats.working_formatted || actFmt.working || '0m'} ({stats.working_percentage}%)</span>
                                    {stats.meeting_percentage > 0 && <span>· 👥 {stats.meeting_formatted}</span>}
                                    {stats.break_percentage > 0 && <span>· ☕ {stats.break_formatted}</span>}
                                    {(stats.personal_work_minutes > 0 || (actFmt.personal_work && actFmt.personal_work !== '0m')) && (
                                      <span className="text-rose-700 font-semibold">· 👤 {stats.personal_work_formatted || actFmt.personal_work}</span>
                                    )}
                                  </div>
                                </div>
                              ) : (
                                <div className="flex items-center gap-1 text-[10px] font-mono text-slate-500 flex-wrap">
                                  {actFmt.working && <span>💼 {actFmt.working}</span>}
                                  {actFmt.meeting && actFmt.meeting !== '0m' && <span>· 👥 {actFmt.meeting}</span>}
                                  {actFmt.total_break && actFmt.total_break !== '0m' && <span>· ☕ {actFmt.total_break}</span>}
                                  {actFmt.personal_work && actFmt.personal_work !== '0m' && <span className="text-rose-700 font-semibold">· 👤 {actFmt.personal_work}</span>}
                                </div>
                              )}

                              {/* Suggestions indicator: only shown if suggestions are needed! */}
                              {hasSuggestions ? (
                                <button
                                  onClick={() => setSelectedEmployeeForActivityAudit({
                                    userId: rec.user_id,
                                    userName: rec.employee_name,
                                    employeeId: rec.employee_id,
                                    department: rec.department,
                                    date: rec.date || targetDate,
                                  })}
                                  className="text-[10px] text-amber-800 bg-amber-50 hover:bg-amber-100 border border-amber-300 px-1.5 py-0.5 rounded flex items-center gap-1 font-medium cursor-pointer transition-colors"
                                  title="Click to view focus recommendations and adjustment suggestions"
                                >
                                  <Sparkles className="h-2.5 w-2.5 text-amber-600" />
                                  <span>Focus suggestions available</span>
                                </button>
                              ) : (
                                <span className="text-[10px] text-emerald-700 font-medium flex items-center gap-1">
                                  <Check className="h-3 w-3 text-emerald-600" />
                                  <span>Balanced (No suggestions needed)</span>
                                </span>
                              )}
                            </div>
                          );
                        })()}
                      </td>

                      {/* Punch-In Place (GPS) Column */}
                      <td className="py-3 px-3 max-w-[260px]">
                        {rec.punch_in_location || hasInCoords ? (() => {
                          const officeDist = getOfficeDistanceStatus(
                            rec.punch_in_lat,
                            rec.punch_in_lng,
                            data?.office_info,
                            { ip: rec.punch_in_ip, accuracy: rec.punch_in_accuracy }
                          ) ||
                            (rec.punch_in_distance_label ? {
                              label: rec.punch_in_distance_label,
                              isAtOffice: rec.punch_in_is_at_office
                            } : null);

                          return (
                            <div className="space-y-1">
                              <div className="flex items-start gap-1">
                                <MapPin className="h-3.5 w-3.5 text-rose-500 flex-shrink-0 mt-0.5" />
                                <p className="text-slate-800 text-xs font-medium line-clamp-2 leading-snug">
                                  {officeDist?.isAtOffice
                                    ? 'Ladhani Education & Migration Services (Thane HQ)'
                                    : (rec.punch_in_location || `${Number(rec.punch_in_lat).toFixed(4)}, ${Number(rec.punch_in_lng).toFixed(4)}`)}
                                </p>
                              </div>

                              {/* Office Distance Badge */}
                              {officeDist && (
                                <div className="pt-0.5">
                                  <Badge
                                    variant="outline"
                                    className={`text-[10px] font-semibold px-1.5 py-0.5 flex items-center gap-1 w-fit ${
                                      officeDist.isAtOffice
                                        ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
                                        : 'bg-amber-50 text-amber-800 border-amber-300'
                                    }`}
                                    title={`Office: ${data?.office_info?.name || 'LEAMSS Thane HQ'}\n${data?.office_info?.address || ''}`}
                                  >
                                    <Building className="h-2.5 w-2.5 text-emerald-600" />
                                    <span>{officeDist.isAtOffice ? '🟢 At Office' : `📍 ${officeDist.label}`}</span>
                                  </Badge>
                                </div>
                              )}

                              <div className="flex items-center gap-2 text-[10px]">
                                {rec.punch_in_accuracy ? (
                                  <span className="text-emerald-700 bg-emerald-50 px-1.5 py-0.5 rounded font-mono font-medium border border-emerald-200">
                                    ±{rec.punch_in_accuracy}m GPS
                                  </span>
                                ) : null}
                                {mapsUrl && (
                                  <a
                                    href={mapsUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="text-blue-600 hover:text-blue-800 font-medium underline flex items-center gap-0.5"
                                    title="View pinpoint punch-in location on Google Maps"
                                  >
                                    <ExternalLink className="h-2.5 w-2.5" /> In Map
                                  </a>
                                )}
                              </div>

                              {isInProgress && rec.last_location_ping && (() => {
                                const lp = rec.last_location_ping;
                                const meta = getLivePingMeta(lp, rec, nowMs);
                                const distMeters = lp.distance_meters !== null && lp.distance_meters !== undefined ? Number(lp.distance_meters) : null;
                                const liveAtOffice = Boolean(lp.is_at_office) && (distMeters === null || distMeters <= 3000);
                                const rawLivePlace = lp.raw_location_label || (
                                  lp.location_label && !String(lp.location_label).startsWith('Ladhani Education')
                                    ? lp.location_label
                                    : null
                                );
                                const livePlace = liveAtOffice
                                  ? (distMeters !== null && distMeters > 350 && rawLivePlace ? rawLivePlace : 'Thane HQ')
                                  : (rawLivePlace || lp.location_label || (lp.latitude && lp.longitude ? `${Number(lp.latitude).toFixed(4)}, ${Number(lp.longitude).toFixed(4)}` : 'Tracked'));
                                const liveMap = lp.maps_url || (lp.latitude && lp.longitude ? `https://www.google.com/maps?q=${lp.latitude},${lp.longitude}` : null);
                                const badgeTone =
                                  meta?.freshness === 'live'
                                    ? 'text-sky-800 bg-sky-50 border-sky-200'
                                    : meta?.freshness === 'recent'
                                    ? 'text-amber-800 bg-amber-50 border-amber-200'
                                    : 'text-rose-800 bg-rose-50 border-rose-200';
                                const dotTone =
                                  meta?.freshness === 'live'
                                    ? 'bg-emerald-500 animate-pulse'
                                    : meta?.freshness === 'recent'
                                    ? 'bg-amber-500'
                                    : 'bg-rose-500';
                                const statusTitle =
                                  meta?.freshness === 'live'
                                    ? 'Live'
                                    : meta?.freshness === 'recent'
                                    ? 'Last Ping'
                                    : 'Stale';
                                return (
                                  <div className="mt-1.5 pt-1.5 border-t border-slate-100 space-y-0.5" data-testid={`live-location-${rec.id}`}>
                                    <div className="flex items-center gap-1.5 flex-wrap">
                                      <span
                                        className={`inline-flex items-center gap-1 text-[10px] font-semibold border px-1.5 py-0.2 rounded ${badgeTone}`}
                                        title={
                                          meta?.freshness === 'stale'
                                            ? `No live ping received in ${meta?.ageLabel || '15+ min'} (portal tab closed or GPS off)`
                                            : `Last GPS ping: ${lp.readable_time || ''} (${meta?.ageLabel || ''})`
                                        }
                                      >
                                        <span className={`w-1.5 h-1.5 rounded-full ${dotTone}`} />
                                        {statusTitle}{lp.readable_time ? ` · ${lp.readable_time}` : ''}
                                        {meta?.ageLabel ? ` (${meta.ageLabel})` : ''}
                                      </span>
                                      <span className="text-[11px] font-medium text-slate-700 truncate max-w-[155px]" title={rawLivePlace || lp.location_label || livePlace}>
                                        {livePlace}
                                      </span>
                                    </div>
                                    <div className="flex items-center gap-1.5 text-[10px] flex-wrap">
                                      {lp.distance_label && (
                                        <span className={`px-1 rounded font-semibold ${liveAtOffice ? 'text-emerald-700 bg-emerald-50' : 'text-amber-700 bg-amber-50'}`}>
                                          {liveAtOffice ? '🟢 At Office' : lp.distance_label}
                                        </span>
                                      )}
                                      {lp.accuracy ? (
                                        <span className="text-slate-600 bg-slate-100 px-1 rounded font-mono">
                                          ±{lp.accuracy}m
                                        </span>
                                      ) : null}
                                      {(meta?.ipChanged || meta?.deviceChanged) && (
                                        <span
                                          className="px-1 rounded font-semibold text-rose-700 bg-rose-50 border border-rose-200"
                                          title={`Ping IP: ${lp.ip_address || '—'} (Punch-In IP: ${rec.punch_in_ip || '—'})${lp.device_label ? ` · ${lp.device_label}` : ''}`}
                                        >
                                          ⚠ {meta.deviceChanged ? 'Different Device' : 'Different IP'}
                                        </span>
                                      )}
                                      {liveMap && (
                                        <a href={liveMap} target="_blank" rel="noopener noreferrer" className="text-blue-600 underline flex items-center gap-0.5">
                                          <ExternalLink className="h-2.5 w-2.5" /> Live Map
                                        </a>
                                      )}
                                    </div>
                                  </div>
                                );
                              })()}

                              {(rec.punch_out_location || (rec.punch_out_lat && rec.punch_out_lng)) && (() => {
                                const outDist = getOfficeDistanceStatus(rec.punch_out_lat, rec.punch_out_lng, data?.office_info, { ip: rec.punch_out_ip, accuracy: rec.punch_out_accuracy }) ||
                                  (rec.punch_out_distance_label ? {
                                    label: rec.punch_out_distance_label,
                                    isAtOffice: rec.punch_out_is_at_office
                                  } : null);
                                const outMap = rec.punch_out_maps_url || ((rec.punch_out_lat && rec.punch_out_lng) ? `https://www.google.com/maps?q=${rec.punch_out_lat},${rec.punch_out_lng}` : null);
                                return (
                                  <div className="mt-1.5 pt-1.5 border-t border-slate-100 space-y-0.5" data-testid={`out-location-${rec.id}`}>
                                    <div className="flex items-start gap-1">
                                      <MapPin className="h-3 w-3 text-indigo-500 flex-shrink-0 mt-0.5" />
                                      <p className="text-slate-700 text-[11px] font-medium line-clamp-1 leading-snug">
                                        Out: {outDist?.isAtOffice ? 'Thane HQ' : (rec.punch_out_location || `${Number(rec.punch_out_lat).toFixed(4)}, ${Number(rec.punch_out_lng).toFixed(4)}`)}
                                      </p>
                                    </div>
                                    <div className="flex items-center gap-1.5 text-[10px] flex-wrap">
                                      {outDist && (
                                        <span className={`px-1 rounded font-semibold ${outDist.isAtOffice ? 'text-emerald-700 bg-emerald-50' : 'text-amber-700 bg-amber-50'}`}>
                                          {outDist.isAtOffice ? '🟢 At Office' : outDist.label}
                                        </span>
                                      )}
                                      {outMap && (
                                        <a href={outMap} target="_blank" rel="noopener noreferrer" className="text-blue-600 underline flex items-center gap-0.5">
                                          <ExternalLink className="h-2.5 w-2.5" /> Out Map
                                        </a>
                                      )}
                                    </div>
                                  </div>
                                );
                              })()}
                            </div>
                          );
                        })() : (
                          <span className="text-slate-400 italic">No GPS recorded</span>
                        )}
                      </td>

                      {/* IP Address Column */}
                      <td className="py-3 px-3">
                        <div className="space-y-0.5">
                          <div className="flex items-center gap-1 font-mono text-[11px] text-slate-800">
                            <Globe className="h-3 w-3 text-slate-400" />
                            <span>{rec.punch_in_ip || '—'}</span>
                          </div>
                          {rec.last_location_ping?.ip_address &&
                            rec.last_location_ping.ip_address !== rec.punch_in_ip && (
                              <p className="text-[10px] font-mono text-rose-600 font-semibold">
                                Live: {rec.last_location_ping.ip_address}
                              </p>
                            )}
                          {rec.punch_out_ip && rec.punch_out_ip !== rec.punch_in_ip && (
                            <p className="text-[10px] font-mono text-slate-400">
                              Out: {rec.punch_out_ip}
                            </p>
                          )}
                        </div>
                      </td>

                      {/* Action Button Column */}
                      <td className="py-3 px-3 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => openAdjustModal(rec)}
                            className="h-7 text-[11px] text-rose-800 hover:text-rose-900 bg-rose-50 hover:bg-rose-100 border-rose-300 px-2"
                            title="Record missed status (e.g. Personal Work during Wi-Fi outage)"
                            data-testid={`offline-status-btn-${rec.id}`}
                          >
                            <Clock className="h-3 w-3 mr-1 text-rose-600" /> Adjust
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setSelectedEmployeeForActivityAudit({
                              userId: rec.user_id,
                              userName: rec.employee_name,
                              employeeId: rec.employee_id,
                              department: rec.department,
                              date: rec.date || targetDate,
                            })}
                            className="h-7 text-[11px] text-emerald-800 hover:text-emerald-900 bg-emerald-50 hover:bg-emerald-100 border-emerald-300 px-2"
                            title="View Activity Audit Trail & AI Efficiency Advisor"
                            data-testid={`activity-ai-btn-${rec.id}`}
                          >
                            <Sparkles className="h-3 w-3 mr-1 text-emerald-600" /> Activity & AI
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setSelectedAuditLog(rec)}
                            className="h-7 text-xs text-slate-600 hover:text-emerald-700 hover:bg-emerald-50 px-2"
                            title="Open detailed punch audit record"
                            data-testid={`view-audit-btn-${rec.id}`}
                          >
                            <Eye className="h-3.5 w-3.5 mr-1" /> View
                          </Button>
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

      {/* ── AUDIT DETAIL MODAL ── */}
      {selectedAuditLog && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setSelectedAuditLog(null)}>
          <Card className="max-w-xl w-full p-6 bg-white space-y-5 shadow-2xl rounded-2xl" onClick={(e) => e.stopPropagation()} data-testid="attendance-audit-modal">
            <div className="flex items-start justify-between border-b border-slate-100 pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="text-base font-bold text-slate-900">Attendance Punch Audit Details</h3>
                  <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300">
                    {selectedAuditLog.status}
                  </Badge>
                </div>
                <p className="text-xs text-slate-500 mt-0.5">
                  Full GPS coordinates, network verification, and duration audit.
                </p>
              </div>
              <Button
                size="sm"
                variant="ghost"
                className="h-8 w-8 p-0 text-slate-400 hover:text-slate-600 rounded-full"
                onClick={() => setSelectedAuditLog(null)}
              >
                <X className="h-4 w-4" />
              </Button>
            </div>

            {/* Employee Header */}
            <div className="bg-slate-50 p-3.5 rounded-xl border border-slate-200/80 flex items-center justify-between flex-wrap gap-2">
              <div>
                <p className="font-bold text-sm text-slate-900">{selectedAuditLog.employee_name}</p>
                <p className="text-xs text-slate-500">
                  ID: <span className="font-mono text-slate-800 font-semibold">{selectedAuditLog.employee_id}</span> · {selectedAuditLog.designation} ({selectedAuditLog.department?.toUpperCase()})
                </p>
              </div>
              <div className="text-right">
                <span className="text-[11px] text-slate-500">Reporting Manager</span>
                <p className="font-semibold text-xs text-slate-800">{selectedAuditLog.manager_name}</p>
              </div>
            </div>

            {/* Timings & Duration Grid */}
            <div className="grid grid-cols-3 gap-3 text-center">
              <div className="bg-emerald-50/60 p-3 rounded-xl border border-emerald-200">
                <p className="text-[11px] text-emerald-800 font-medium">Punch In Time</p>
                <p className="text-base font-bold text-emerald-900 font-mono mt-0.5">
                  {fmtTimeDisplay(selectedAuditLog.punch_in_at)}
                </p>
                {selectedAuditLog.is_late && (
                  <Badge className="bg-amber-100 text-amber-900 text-[10px] mt-1">
                    Late +{selectedAuditLog.late_by_minutes}m
                  </Badge>
                )}
              </div>

              <div className="bg-blue-50/60 p-3 rounded-xl border border-blue-200">
                <p className="text-[11px] text-blue-800 font-medium">Punch Out Time</p>
                <p className="text-base font-bold text-blue-900 font-mono mt-0.5">
                  {selectedAuditLog.punch_out_at ? fmtTimeDisplay(selectedAuditLog.punch_out_at) : 'In Progress'}
                </p>
              </div>

              <div className="bg-purple-50/60 p-3 rounded-xl border border-purple-200">
                <p className="text-[11px] text-purple-800 font-medium">Work Completed</p>
                <p className="text-base font-bold text-purple-900 font-mono mt-0.5">
                  {selectedAuditLog.work_hours_str}
                </p>
                <p className="text-[10px] text-purple-700 mt-0.5">Target: 8h incl. lunch</p>
                {selectedAuditLog.is_overtime && selectedAuditLog.overtime_minutes > 0 && (
                  <Badge className="bg-indigo-100 text-indigo-800 border border-indigo-300 text-[10px] mt-1">
                    +{selectedAuditLog.overtime_str} Overtime
                  </Badge>
                )}
              </div>
            </div>

            {/* Auto Punch-Out & Regularization Audit */}
            {(selectedAuditLog.auto_punched_out || selectedAuditLog.original_auto_punched_out || selectedAuditLog.punch_in_regularized || selectedAuditLog.punch_out_regularized || (selectedAuditLog.regularization_history || []).length > 0) && (
              <div className="p-3.5 bg-amber-50/80 rounded-xl border border-amber-200 space-y-2 text-xs" data-testid="audit-modal-auto-reg-card">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <span className="font-bold text-amber-950 flex items-center gap-1.5">
                    <AlertTriangle className="h-4 w-4 text-amber-600" />
                    Auto Punch-Out & Regularization Audit Log
                  </span>
                  {selectedAuditLog.calculated_time_rule && (
                    <Badge variant="outline" className="text-[10px] bg-white border-amber-300 text-amber-900 font-mono">
                      Rule: {selectedAuditLog.calculated_time_rule}
                    </Badge>
                  )}
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px]">
                  <div className="bg-white/90 p-2 rounded-lg border border-amber-100">
                    <span className="text-slate-500 font-medium">System Original Punch-In / Out</span>
                    <p className="font-mono font-semibold text-slate-800 mt-0.5">
                      In: {selectedAuditLog.original_punch_in_at ? fmtTimeDisplay(selectedAuditLog.original_punch_in_at) : (selectedAuditLog.punch_in_regularized ? 'Missing / System Error' : fmtTimeDisplay(selectedAuditLog.punch_in_at))}
                      {' · '}
                      Out: {selectedAuditLog.original_punch_out_at ? `${fmtTimeDisplay(selectedAuditLog.original_punch_out_at)}${selectedAuditLog.original_auto_punched_out ? ' (Auto 11 PM)' : ''}` : (selectedAuditLog.punch_out_at ? fmtTimeDisplay(selectedAuditLog.punch_out_at) : '—')}
                    </p>
                  </div>
                  <div className="bg-white/90 p-2 rounded-lg border border-amber-100">
                    <span className="text-slate-500 font-medium">Hours Calculated Until / Regularized Real Time</span>
                    <p className="font-mono font-semibold text-slate-800 mt-0.5">
                      {selectedAuditLog.calculated_until_at
                        ? `Calc Until: ${fmtTimeDisplay(selectedAuditLog.calculated_until_at)} (${selectedAuditLog.work_hours_str})`
                        : `Active Total: ${selectedAuditLog.work_hours_str}`}
                    </p>
                  </div>
                </div>

                {(selectedAuditLog.punch_in_regularized || selectedAuditLog.punch_out_regularized) && (
                  <div className="bg-sky-50/90 p-2.5 rounded-lg border border-sky-200 text-[11px] space-y-1">
                    <div className="font-semibold text-sky-950 flex items-center justify-between flex-wrap gap-1">
                      <span>Regularization Approved ({selectedAuditLog.regularization_type || 'correction'})</span>
                      {selectedAuditLog.regularized_by_name && (
                        <span className="text-sky-700 font-normal">By {selectedAuditLog.regularized_by_name}</span>
                      )}
                    </div>
                    {selectedAuditLog.regularization_reason && (
                      <p className="text-slate-700">Reason: {selectedAuditLog.regularization_reason}</p>
                    )}
                  </div>
                )}

                {selectedAuditLog.auto_punch_out_reason && (
                  <p className="text-[11px] text-amber-900">
                    <strong>Note:</strong> {selectedAuditLog.auto_punch_out_reason}
                  </p>
                )}

                {(selectedAuditLog.regularization_history || []).length > 0 && (
                  <div className="space-y-1 pt-1">
                    <span className="text-[10px] font-semibold uppercase text-amber-800">Audit Trail History</span>
                    {selectedAuditLog.regularization_history.map((h, i) => (
                      <div key={i} className="bg-white px-2.5 py-1.5 rounded border border-amber-100 text-[11px] flex items-center justify-between gap-2 flex-wrap">
                        <span>
                          <strong>{h.request_type}</strong> · In: <span className="font-mono">{(h.approved_punch_in_at || h.new_punch_in_at) ? fmtTimeDisplay(h.approved_punch_in_at || h.new_punch_in_at) : 'unchanged'}</span> · Out: <span className="font-mono">{(h.approved_punch_out_at || h.new_punch_out_at) ? fmtTimeDisplay(h.approved_punch_out_at || h.new_punch_out_at) : 'unchanged'}</span>
                        </span>
                        <span className="text-slate-500 text-[10px]">{h.approved_by_name} · {(h.approved_at || '').slice(0, 16).replace('T', ' ')}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* GPS & Location Audit */}
            <div className="space-y-3">
              <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
                <Navigation className="h-3.5 w-3.5 text-rose-500" /> Punch Location & GPS Verification
              </h4>

              {/* Office Proximity & Geofence Card */}
              {modalAuditOfficeDist && (
                <div className="p-3.5 bg-indigo-50/70 rounded-xl border border-indigo-200/80 space-y-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-indigo-950 flex items-center gap-1.5">
                      <Building className="h-4 w-4 text-indigo-600" />
                      Office Proximity & Geofence Verification
                    </span>
                    {modalAuditOfficeDist.isAtOffice ? (
                      <Badge className="bg-emerald-600 text-white font-medium text-[10px]">
                        ✓ Inside Office Premises
                      </Badge>
                    ) : (
                      <Badge className="bg-amber-100 text-amber-800 border-amber-300 font-medium text-[10px]">
                        Outside Office Boundary
                      </Badge>
                    )}
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-indigo-950 pt-1">
                    <div>
                      <span className="text-indigo-600/90 text-[11px] font-medium">Target Office:</span>
                      <p className="font-semibold text-slate-900 mt-0.5">
                        {data?.office_info?.name || 'Ladhani Education & Migration Services (Thane HQ)'}
                      </p>
                      <p className="text-[11px] text-slate-500 mt-0.5">
                        {data?.office_info?.address || 'Office No. 10, Laxmi Chambers, Shivaji Path Cross Rd, Opposite D-Mart Ready, Londhe Compound, Naupada, Maidan, Thane West - 400602'}
                      </p>
                    </div>

                    <div className="space-y-1">
                      <span className="text-indigo-600/90 text-[11px] font-medium">Distance from Office:</span>
                      <p className="text-sm font-bold text-slate-900 font-mono flex items-center gap-1">
                        {modalAuditOfficeDist.isAtOffice ? '🟢 At Office (Verified In Premises)' : `📍 ${modalAuditOfficeDist.label}`}
                      </p>
                      <p className="text-[10px] text-slate-500">
                        Office coordinates: {data?.office_info?.latitude || 19.189210}, {data?.office_info?.longitude || 72.975428} (Radius: {data?.office_info?.radius_meters || 250}m)
                      </p>
                    </div>
                  </div>
                </div>
              )}

              <div className="p-3.5 bg-slate-50 rounded-xl border border-slate-200 space-y-2 text-xs">
                <div>
                  <span className="text-slate-500 font-medium">Punch-In Place:</span>
                  <p className="font-semibold text-slate-900 mt-0.5">
                    {modalAuditOfficeDist?.isAtOffice
                      ? 'Ladhani Education & Migration Services (Thane HQ)'
                      : (selectedAuditLog.punch_in_location || '—')}
                  </p>
                  {modalAuditOfficeDist?.isAtOffice && selectedAuditLog.punch_in_location && (
                    <p className="text-[11px] text-slate-500 mt-0.5 font-normal">
                      Reverse geocoded: {selectedAuditLog.punch_in_location}
                    </p>
                  )}
                </div>

                {selectedAuditLog.punch_in_lat && selectedAuditLog.punch_in_lng && (
                  <div className="flex items-center justify-between flex-wrap gap-2 pt-2 border-t border-slate-200/80">
                    <div>
                      <span className="text-slate-500">GPS Coordinates:</span>
                      <p className="font-mono font-medium text-slate-800">
                        {selectedAuditLog.punch_in_lat.toFixed(6)}, {selectedAuditLog.punch_in_lng.toFixed(6)}
                        {selectedAuditLog.punch_in_accuracy ? ` (±${selectedAuditLog.punch_in_accuracy}m accuracy)` : ''}
                      </p>
                    </div>

                    <a
                      href={selectedAuditLog.punch_in_maps_url || `https://www.google.com/maps?q=${selectedAuditLog.punch_in_lat},${selectedAuditLog.punch_in_lng}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg text-xs font-medium transition-colors"
                    >
                      <MapPin className="h-3.5 w-3.5" /> Open Google Maps Pin
                    </a>
                  </div>
                )}
              </div>

              {(selectedAuditLog.mid_shift_locations || []).length > 0 && (
                <div className="p-3.5 bg-sky-50/70 rounded-xl border border-sky-200 space-y-2 text-xs">
                  <span className="text-sky-900 font-semibold flex items-center justify-between">
                    <span>Live Location History ({selectedAuditLog.mid_shift_locations.length})</span>
                  </span>
                  <div className="space-y-1.5 max-h-40 overflow-y-auto pr-1">
                    {selectedAuditLog.mid_shift_locations.map((cp, idx) => (
                      <div key={cp.id || idx} className="bg-white p-2 rounded-lg border border-sky-100 flex items-center justify-between gap-2">
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span className="font-mono font-bold text-slate-800">{cp.readable_time || (cp.captured_at || '').slice(11, 16)}</span>
                            <Badge variant="outline" className="text-[9px] uppercase px-1 py-0">{cp.source || 'periodic'}</Badge>
                            {cp.distance_label && (
                              <span className={`text-[10px] font-semibold ${cp.is_at_office ? 'text-emerald-700' : 'text-amber-700'}`}>
                                {cp.is_at_office ? '🟢 At Office' : cp.distance_label}
                              </span>
                            )}
                            {cp.accuracy ? (
                              <span className="text-[10px] font-mono text-slate-500">±{cp.accuracy}m</span>
                            ) : null}
                            {(cp.ip_changed || cp.device_changed) && (
                              <span className="text-[10px] font-semibold text-rose-700 bg-rose-50 px-1 rounded">
                                ⚠ {cp.device_changed ? 'Different Device' : 'Different IP'}
                              </span>
                            )}
                          </div>
                          <p className="text-slate-600 truncate mt-0.5">{cp.location_label || (cp.latitude ? `${Number(cp.latitude).toFixed(5)}, ${Number(cp.longitude).toFixed(5)}` : '—')}</p>
                          {(cp.ip_address || cp.device_label) && (
                            <p className="text-[10px] font-mono text-slate-400 mt-0.5">
                              {cp.ip_address ? `IP: ${cp.ip_address}` : ''}{cp.ip_address && cp.device_label ? ' · ' : ''}{cp.device_label || ''}
                            </p>
                          )}
                        </div>
                        {cp.maps_url && (
                          <a href={cp.maps_url} target="_blank" rel="noopener noreferrer" className="text-blue-600 underline text-[11px] flex-shrink-0 flex items-center gap-0.5">
                            <ExternalLink className="h-3 w-3" /> Map
                          </a>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {(selectedAuditLog.punch_out_location || selectedAuditLog.punch_out_lat) && (() => {
                const modalOutDist = getOfficeDistanceStatus(
                  selectedAuditLog.punch_out_lat,
                  selectedAuditLog.punch_out_lng,
                  data?.office_info,
                  { ip: selectedAuditLog.punch_out_ip, accuracy: selectedAuditLog.punch_out_accuracy }
                ) || (selectedAuditLog.punch_out_distance_label ? {
                  label: selectedAuditLog.punch_out_distance_label,
                  isAtOffice: selectedAuditLog.punch_out_is_at_office,
                } : null);
                return (
                  <div className="p-3.5 bg-indigo-50/40 rounded-xl border border-indigo-200 space-y-2 text-xs">
                    <div className="flex items-start justify-between gap-2 flex-wrap">
                      <div>
                        <span className="text-indigo-700 font-medium">Punch-Out Place:</span>
                        <p className="font-semibold text-slate-900 mt-0.5">
                          {modalOutDist?.isAtOffice
                            ? 'Ladhani Education & Migration Services (Thane HQ)'
                            : (selectedAuditLog.punch_out_location || `${Number(selectedAuditLog.punch_out_lat).toFixed(5)}, ${Number(selectedAuditLog.punch_out_lng).toFixed(5)}`)}
                        </p>
                        {modalOutDist?.isAtOffice && selectedAuditLog.punch_out_location && (
                          <p className="text-[11px] text-slate-500 mt-0.5 font-normal">
                            Reverse geocoded: {selectedAuditLog.punch_out_location}
                          </p>
                        )}
                      </div>
                      {modalOutDist && (
                        <Badge
                          variant="outline"
                          className={`text-[10px] font-semibold px-2 py-0.5 ${
                            modalOutDist.isAtOffice
                              ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
                              : 'bg-amber-50 text-amber-800 border-amber-300'
                          }`}
                        >
                          {modalOutDist.isAtOffice ? '🟢 At Office' : `📍 ${modalOutDist.label}`}
                        </Badge>
                      )}
                    </div>
                    {selectedAuditLog.punch_out_lat && selectedAuditLog.punch_out_lng && (
                      <div className="flex items-center justify-between flex-wrap gap-2 pt-2 border-t border-indigo-200/80">
                        <div>
                          <span className="text-slate-500">Punch-Out GPS Coordinates:</span>
                          <p className="font-mono font-medium text-slate-800">
                            {Number(selectedAuditLog.punch_out_lat).toFixed(6)}, {Number(selectedAuditLog.punch_out_lng).toFixed(6)}
                            {selectedAuditLog.punch_out_accuracy ? ` (±${selectedAuditLog.punch_out_accuracy}m accuracy)` : ''}
                          </p>
                        </div>
                        <a
                          href={selectedAuditLog.punch_out_maps_url || `https://www.google.com/maps?q=${selectedAuditLog.punch_out_lat},${selectedAuditLog.punch_out_lng}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-xs font-medium transition-colors"
                        >
                          <MapPin className="h-3.5 w-3.5" /> Open Punch-Out Map Pin
                        </a>
                      </div>
                    )}
                  </div>
                );
              })()}
            </div>

            {/* Network & IP Audit */}
            <div className="space-y-2">
              <h4 className="text-xs font-bold text-slate-900 uppercase tracking-wider flex items-center gap-1.5">
                <Globe className="h-3.5 w-3.5 text-blue-500" /> Network IP & Device Audit
              </h4>
              <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 grid grid-cols-2 gap-3 text-xs">
                <div>
                  <span className="text-slate-500">Punch-In IP Address:</span>
                  <p className="font-mono font-bold text-slate-900 mt-0.5">{selectedAuditLog.punch_in_ip || '—'}</p>
                </div>
                <div>
                  <span className="text-slate-500">Punch-Out IP Address:</span>
                  <p className="font-mono font-bold text-slate-900 mt-0.5">{selectedAuditLog.punch_out_ip || '—'}</p>
                </div>
              </div>
            </div>

            <div className="pt-2 border-t border-slate-100 flex justify-end">
              <Button size="sm" variant="outline" onClick={() => setSelectedAuditLog(null)}>
                Close Audit View
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* ── ACTIVITY AUDIT & AI ADVISOR MODAL ── */}
      {selectedEmployeeForActivityAudit && (
        <ActivityAuditModal
          isOpen={Boolean(selectedEmployeeForActivityAudit)}
          onClose={() => setSelectedEmployeeForActivityAudit(null)}
          userId={selectedEmployeeForActivityAudit.userId}
          userName={selectedEmployeeForActivityAudit.userName}
          employeeId={selectedEmployeeForActivityAudit.employeeId}
          department={selectedEmployeeForActivityAudit.department}
          initialDate={selectedEmployeeForActivityAudit.date}
        />
      )}

      {/* ── HR / MANAGER OFFLINE STATUS ADJUSTMENT MODAL ── */}
      {showAdjustModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setShowAdjustModal(false)}>
          <Card className="max-w-lg w-full p-5 bg-white space-y-4 shadow-2xl rounded-2xl" onClick={(e) => e.stopPropagation()} data-testid="hr-offline-adjust-modal">
            <div className="flex items-start justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
                  <Clock className="h-4 w-4 text-rose-600" /> Record Offline Status / Activity Adjustment
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Safely inserts a missed status block (e.g., Personal Work during Wi-Fi outage) without disrupting live punched-in sessions.
                </p>
              </div>
              <button type="button" onClick={() => setShowAdjustModal(false)} className="text-slate-400 hover:text-slate-600 text-sm">✕</button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="font-semibold text-slate-700 uppercase">Employees ({adjustUserIds.length} selected)</label>
                  <button
                    type="button"
                    onClick={() => {
                      const allPunchedIds = records.map((r) => r.user_id).filter(Boolean);
                      setAdjustUserIds(adjustUserIds.length === allPunchedIds.length ? [] : allPunchedIds);
                    }}
                    className="text-[11px] font-semibold text-emerald-700 hover:underline"
                  >
                    {adjustUserIds.length === records.length && records.length > 0 ? 'Clear all' : `Select all punched-in (${records.length})`}
                  </button>
                </div>
                <div className="max-h-36 overflow-y-auto border border-slate-200 rounded-lg p-2 space-y-1 bg-slate-50">
                  {records.length === 0 ? (
                    <p className="text-slate-400 italic p-1">No punched-in records loaded for {adjustDate}.</p>
                  ) : (
                    records.map((r) => {
                      const checked = adjustUserIds.includes(r.user_id);
                      return (
                        <label key={r.user_id} className="flex items-center gap-2 px-2 py-1 rounded hover:bg-white cursor-pointer">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() =>
                              setAdjustUserIds((prev) =>
                                checked ? prev.filter((id) => id !== r.user_id) : [...prev, r.user_id]
                              )
                            }
                          />
                          <span className="font-medium text-slate-800">{r.employee_name}</span>
                          <span className="text-slate-400 font-mono text-[10px]">{r.employee_id}</span>
                        </label>
                      );
                    })
                  )}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="font-semibold text-slate-700 uppercase">Date</label>
                  <input
                    type="date"
                    value={adjustDate}
                    max={getTodayStr()}
                    onChange={(e) => setAdjustDate(e.target.value)}
                    className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                  />
                </div>
                <div>
                  <label className="font-semibold text-slate-700 uppercase">Status / Activity</label>
                  <select
                    value={adjustActivity}
                    onChange={(e) => setAdjustActivity(e.target.value)}
                    className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white"
                  >
                    <option value="personal_work">Personal Work (Non-Working)</option>
                    <option value="break">Tea / Short Break</option>
                    <option value="long_break">Lunch / Long Break</option>
                    <option value="meeting">In Meeting</option>
                    <option value="discussion">Discussion / Collab</option>
                    <option value="client_call">Client Call / Consultation</option>
                    <option value="training">Training / Learning</option>
                    <option value="working">Desk Work / General</option>
                    <option value="other">Other Work</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="font-semibold text-slate-700 uppercase">From Time *</label>
                  <input
                    type="time"
                    value={adjustStart}
                    onChange={(e) => setAdjustStart(e.target.value)}
                    className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                  />
                </div>
                <div>
                  <label className="font-semibold text-slate-700 uppercase">To Time *</label>
                  <input
                    type="time"
                    value={adjustEnd}
                    onChange={(e) => setAdjustEnd(e.target.value)}
                    className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                  />
                </div>
              </div>

              <div>
                <label className="font-semibold text-slate-700 uppercase">Reason / Audit Note *</label>
                <textarea
                  value={adjustReason}
                  onChange={(e) => setAdjustReason(e.target.value)}
                  rows={2}
                  placeholder="e.g., Office Wi-Fi down; employee stepped out for personal work 10:30–11:15"
                  className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                />
              </div>

              <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
                <Button type="button" variant="outline" size="sm" onClick={() => setShowAdjustModal(false)}>Cancel</Button>
                <Button
                  type="button"
                  size="sm"
                  onClick={handleSaveOfflineAdjustment}
                  disabled={adjustSubmitting || !adjustUserIds.length || !adjustStart || !adjustEnd || adjustReason.trim().length < 5}
                  className="bg-rose-600 hover:bg-rose-700 text-white"
                >
                  {adjustSubmitting ? 'Recording...' : 'Record Offline Status'}
                </Button>
              </div>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
