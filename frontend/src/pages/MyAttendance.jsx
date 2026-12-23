// Attendance Portal with Punch Tracking, Shift Preference, and Activity Oversight
import { useState, useEffect, useCallback } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  ArrowLeft, ChevronLeft, ChevronRight, Clock, TrendingDown,
  Calendar as CalendarIcon, AlertTriangle, FileText, Check, Users, ShieldCheck, X,
  MapPin, Globe, ExternalLink, Shield, Info, CheckCircle2, Navigation, Building, Award, TrendingUp, Scale, Building2
} from 'lucide-react';
import { getOfficeDistanceStatus, LEAMSS_OFFICE } from '../utils/officeLocation';
import PunchWidget from '@/components/attendance/PunchWidget';
import TeamAttendanceHistory from '@/components/attendance/TeamAttendanceHistory';
import PerformanceCards from '@/components/performance/PerformanceCards';
import CompanyAttendanceReport from '@/components/attendance/CompanyAttendanceReport';
import Policy6EmployeeHub from '@/components/attendance/Policy6EmployeeHub';
import Policy6AdminManagerHub from '@/components/attendance/Policy6AdminManagerHub';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const STATUS_COLORS = {
  present: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  late: 'bg-amber-100 text-amber-800 border-amber-300',
  wfh: 'bg-sky-100 text-sky-800 border-sky-300',
  incomplete: 'bg-purple-100 text-purple-900 border-purple-300',
  absent: 'bg-rose-100 text-rose-800 border-rose-300',
  leave: 'bg-leamss-teal-100 text-leamss-teal-800 border-leamss-teal-300',
  holiday: 'bg-emerald-50 text-emerald-900 border-emerald-300 ring-1 ring-emerald-200',
  weekly_off: 'bg-emerald-50/70 text-emerald-800 border-emerald-200 ring-1 ring-emerald-100',
  lwp: 'bg-rose-200 text-rose-900 border-rose-400',
  future: 'bg-slate-50 text-slate-400 border-slate-200',
  half_day: 'bg-orange-100 text-orange-800 border-orange-300',
};

const DAY_LABELS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export default function MyAttendance() {
  const navigate = useNavigate();
  const location = useLocation();
  const now = new Date();
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [showRegularize, setShowRegularize] = useState(null);
  const [selectedDayDetail, setSelectedDayDetail] = useState(null);
  const [myRegularizations, setMyRegularizations] = useState([]);

  // Tab State
  const [activeTab, setActiveTab] = useState('my_attendance'); // 'my_attendance' | 'team_attendance'

  // Shift selection state
  const [shiftPref, setShiftPref] = useState(null);
  const [selectedShiftId, setSelectedShiftId] = useState('shift_standard');
  const [shiftNotes, setShiftNotes] = useState('');
  const [savingShift, setSavingShift] = useState(false);
  const [showShiftDialogue, setShowShiftDialogue] = useState(false);
  const [dialogueInitialized, setDialogueInitialized] = useState(false);

  // Team schedules state (for managers)
  const [teamSchedules, setTeamSchedules] = useState(null);

  const currentUser = JSON.parse(localStorage.getItem('user') || '{}');
  const userRole = String(currentUser.role || '').toLowerCase();
  const userRbacRole = String(currentUser.rbac_role || '').toLowerCase();
  const perms = Array.isArray(currentUser.permissions) ? currentUser.permissions : [];

  // Strictly Admin and HR Head have company-wide attendance oversight.
  // Reporting managers who actually have assigned subordinates can see their own team logs.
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
  const isReportingManager = Boolean(teamSchedules?.members && teamSchedules.members.length > 0) || Boolean(currentUser.is_reporting_manager);
  const canViewTeamAttendance = isHrHeadOrAdmin || isReportingManager;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const [rMonth, rShift, rTeam, rMyRegs] = await Promise.all([
        axios.get(`${API}/attendance/my-month?year=${year}&month=${month}`, {
          headers: { Authorization: `Bearer ${token}` },
        }),
        axios.get(`${API}/attendance/shifts/my-preference`, {
          headers: { Authorization: `Bearer ${token}` },
        }),
        axios.get(`${API}/attendance/shifts/team-schedules?week=next`, {
          headers: { Authorization: `Bearer ${token}` },
        }).catch(() => ({ data: { members: [] } })),
        axios.get(`${API}/attendance/regularizations/my`, {
          headers: { Authorization: `Bearer ${token}` },
        }).catch(() => ({ data: [] })),
      ]);
      setData(rMonth.data);
      setShiftPref(rShift.data);
      if (rShift.data?.next_week?.shift?.id) {
        setSelectedShiftId(rShift.data.next_week.shift.id);
      }
      setTeamSchedules(rTeam.data);
      setMyRegularizations(Array.isArray(rMyRegs.data) ? rMyRegs.data : []);
    } catch (e) {
      toast.error('Failed to load attendance');
    } finally {
      setLoading(false);
    }
  }, [year, month]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    const params = new URLSearchParams(location.search || '');
    const regDate = params.get('regularize');
    const regType = params.get('type');
    if (regDate) {
      setShowRegularize({
        open: true,
        date: /^\d{4}-\d{2}-\d{2}$/.test(regDate) ? regDate : undefined,
        requestType: regType || 'auto_punch_out_correction',
      });
    }
  }, [location.search]);

  // Synchronize with external shift updates (e.g. from PunchWidget)
  useEffect(() => {
    const handleShiftUpdated = () => {
      load();
    };
    window.addEventListener('shift_updated', handleShiftUpdated);
    return () => window.removeEventListener('shift_updated', handleShiftUpdated);
  }, [load]);

  useEffect(() => {
    if (!shiftPref || dialogueInitialized) return;
    const isMonday = Boolean(shiftPref?.is_monday) || new Date().getDay() === 1;
    const hasConfirmedOnServer = Boolean(shiftPref?.next_week?.has_selected);
    const weekStart = shiftPref?.next_week?.range?.start;
    const localConfirmed = weekStart ? localStorage.getItem(`shift_confirmed_${weekStart}`) === 'true' : false;
    const sessionDismissed = weekStart ? sessionStorage.getItem(`shift_prompt_dismissed_${weekStart}`) === 'true' : false;

    if (isMonday && !hasConfirmedOnServer && !localConfirmed && !sessionDismissed) {
      setShowShiftDialogue(true);
    } else {
      setShowShiftDialogue(false);
    }
    setDialogueInitialized(true);
  }, [shiftPref, dialogueInitialized]);

  const dismissShiftDialogue = () => {
    const weekStart = shiftPref?.next_week?.range?.start;
    if (weekStart) {
      sessionStorage.setItem(`shift_prompt_dismissed_${weekStart}`, 'true');
    }
    setShowShiftDialogue(false);
  };

  const prevMonth = () => {
    if (month === 1) { setMonth(12); setYear(year - 1); }
    else setMonth(month - 1);
  };
  const nextMonth = () => {
    if (month === 12) { setMonth(1); setYear(year + 1); }
    else setMonth(month + 1);
  };

  const handleSaveShiftPreference = async () => {
    setSavingShift(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/attendance/shifts/select`,
        { shift_id: selectedShiftId, target_week: 'next', notes: shiftNotes },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(r.data.message || 'Next week shift preference confirmed!');
      if (r.data.manager_notified) {
        toast.info(`📢 Reporting manager (${r.data.manager_notified.name}) has been notified.`);
      }

      const weekStart = shiftPref?.next_week?.range?.start;
      if (weekStart) {
        localStorage.setItem(`shift_confirmed_${weekStart}`, 'true');
        sessionStorage.removeItem(`shift_prompt_dismissed_${weekStart}`);
      }
      setShowShiftDialogue(false);

      await load();
      window.dispatchEvent(new Event('shift_updated'));
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to update shift');
    } finally {
      setSavingShift(false);
    }
  };

  if (loading) {
    return <div className="min-h-screen flex items-center justify-center text-slate-500">Loading attendance...</div>;
  }

  const counters = data?.counters || {};
  const lateMarks = data?.late_marks || {};
  const settings = data?.settings || {};

  // Build calendar grid — start with Monday
  const firstDay = data?.days?.[0];
  const startOffset = firstDay ? firstDay.day_of_week : 0; // Mon=0..Sun=6
  const grid = [];
  for (let i = 0; i < startOffset; i++) grid.push(null);
  (data?.days || []).forEach((d) => grid.push(d));

  const manager = shiftPref?.reporting_manager;
  const currentWeekShift = shiftPref?.current_week?.shift;
  const nextWeekShift = shiftPref?.next_week?.shift;

  return (
    <div className="min-h-screen bg-slate-50" data-testid="my-attendance-page">
      {/* ── TOP HEADER ── */}
      <header className="bg-white border-b border-slate-200 px-6 py-3 flex items-center justify-between sticky top-0 z-10">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="sm" onClick={() => navigate('/portal/welcome')} data-testid="back-btn">
            <ArrowLeft className="h-4 w-4 mr-1.5" /> Back
          </Button>
          <h1 className="font-bold text-slate-900 flex items-center gap-2">
            <CalendarIcon className="h-5 w-5 text-emerald-600" /> Attendance Portal & Punch Tracking
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setShowRegularize({ open: true })} data-testid="regularize-btn">
            <FileText className="h-4 w-4 mr-1.5" /> Request Regularization
          </Button>
        </div>
      </header>

      {/* ── ACCESS SCOPE & TABS BAR ── */}
      <div className="bg-white border-b border-slate-200 px-6 py-2.5">
        <div className="max-w-6xl mx-auto flex items-center justify-between flex-wrap gap-3">
          <div className="flex items-center gap-2 flex-wrap">
            <Button
              variant={activeTab === 'my_attendance' ? 'default' : 'ghost'}
              size="sm"
              onClick={() => setActiveTab('my_attendance')}
              className={`h-9 text-xs font-semibold rounded-lg ${activeTab === 'my_attendance' ? 'bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}`}
              data-testid="tab-my-attendance"
            >
              <Clock className="h-4 w-4 mr-1.5" /> My Attendance & Shift
            </Button>

            <Button
              variant={activeTab === 'performance' ? 'default' : 'ghost'}
              size="sm"
              onClick={() => setActiveTab('performance')}
              className={`h-9 text-xs font-semibold rounded-lg ${activeTab === 'performance' ? 'bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}`}
              data-testid="tab-performance"
            >
              <Award className="h-4 w-4 mr-1.5" /> Performance & Day Factor
            </Button>

            <Button
              variant="outline"
              size="sm"
              onClick={() => navigate('/portal/growth-pool')}
              className="h-9 text-xs font-semibold rounded-lg text-emerald-800 border-emerald-300 hover:bg-emerald-50 shadow-2xs"
              data-testid="tab-growth-pool"
            >
              <Scale className="h-4 w-4 mr-1.5 text-emerald-600" /> {isHrHeadOrAdmin ? 'Growth Pool Admin (30:70)' : 'My Incentive (30:70)'}
            </Button>

            {canViewTeamAttendance && (
              <Button
                variant={activeTab === 'team_attendance' ? 'default' : 'ghost'}
                size="sm"
                onClick={() => setActiveTab('team_attendance')}
                className={`h-9 text-xs font-semibold rounded-lg ${activeTab === 'team_attendance' ? 'bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}`}
                data-testid="tab-team-attendance"
              >
                <Users className="h-4 w-4 mr-1.5" />
                {isHrHeadOrAdmin
                  ? 'All Employees Attendance Logs'
                  : 'My Team Attendance Logs'}
              </Button>
            )}

            <Button
              variant={activeTab === 'policy6_requests' ? 'default' : 'ghost'}
              size="sm"
              onClick={() => setActiveTab('policy6_requests')}
              className={`h-9 text-xs font-semibold rounded-lg ${activeTab === 'policy6_requests' ? 'bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}`}
              data-testid="tab-policy6-requests"
            >
              <Clock className="h-4 w-4 mr-1.5" /> Overtime, WFH &amp; Flexi-Time
            </Button>

            {canViewTeamAttendance && (
              <Button
                variant={activeTab === 'policy6_admin' ? 'default' : 'ghost'}
                size="sm"
                onClick={() => setActiveTab('policy6_admin')}
                className={`h-9 text-xs font-semibold rounded-lg ${activeTab === 'policy6_admin' ? 'bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}`}
                data-testid="tab-policy6-admin"
              >
                <ShieldCheck className="h-4 w-4 mr-1.5" /> {isHrHeadOrAdmin ? 'Policy 6 HR Dashboard' : 'Team Approvals (Policy 6)'}
              </Button>
            )}

            {isHrHeadOrAdmin && (
              <Button
                variant={activeTab === 'company_report' ? 'default' : 'ghost'}
                size="sm"
                onClick={() => setActiveTab('company_report')}
                className={`h-9 text-xs font-semibold rounded-lg ${activeTab === 'company_report' ? 'bg-emerald-600 hover:bg-emerald-700 text-white shadow-xs' : 'text-slate-600 hover:bg-slate-100'}`}
                data-testid="tab-company-report"
              >
                <Building2 className="h-4 w-4 mr-1.5" /> Company Report & Business AI
              </Button>
            )}
          </div>

          <div className="flex items-center gap-2 text-xs text-slate-500">
            <span className="font-semibold text-slate-800">{currentUser.name || 'User'}</span>
            <span className="text-slate-300">|</span>
            <span className="font-mono text-[11px] bg-slate-100 px-1.5 py-0.5 rounded text-slate-600">{currentUser.employee_id || 'ID'}</span>
            <span className="uppercase text-[11px] font-medium text-slate-500">{currentUser.department || 'General'}</span>
          </div>
        </div>
      </div>

      <main className="max-w-6xl mx-auto p-6 space-y-5">
        {/* ── TAB 1: PERFORMANCE SCORE CARD & DAY FACTOR (EVERYONE) ── */}
        {activeTab === 'performance' && (
          <div className="py-2">
            <PerformanceCards />
          </div>
        )}

        {/* ── TAB 2: TEAM & EMPLOYEE ATTENDANCE (ADMIN / HR HEAD / REPORTING MANAGER) ── */}
        {activeTab === 'team_attendance' && canViewTeamAttendance && (
          <TeamAttendanceHistory />
        )}

        {/* ── TAB 3: COMPANY WORKFORCE REPORT & BUSINESS AI STATS (ADMIN & HR HEAD) ── */}
        {activeTab === 'company_report' && isHrHeadOrAdmin && (
          <CompanyAttendanceReport />
        )}

        {/* ── POLICY 6 EMPLOYEE SELF-SERVICE (OVERTIME, WFH, FLEXI-TIME, GRACE) ── */}
        {activeTab === 'policy6_requests' && (
          <Policy6EmployeeHub lateMarks={lateMarks} onUpdated={load} />
        )}

        {/* ── POLICY 6 HR / MANAGER HUB ── */}
        {activeTab === 'policy6_admin' && canViewTeamAttendance && (
          <Policy6AdminManagerHub isHrHeadOrAdmin={isHrHeadOrAdmin} />
        )}

        {/* ── TAB 4: PERSONAL ATTENDANCE & SHIFT SCHEDULE ── */}
        {activeTab === 'my_attendance' && (
          <>
            {/* Punch Widget */}
            <PunchWidget onOpenShiftSchedule={() => setShowShiftDialogue(true)} />

            {/* Confirmed Shift Summary Bar */}
            {!showShiftDialogue && (() => {
              const hasConfirmedNext = Boolean(shiftPref?.next_week?.has_selected);
              const isMonUnconfirmed = (Boolean(shiftPref?.is_monday) || new Date().getDay() === 1) && !hasConfirmedNext;
              return (
                <div
                  className={`p-4 rounded-xl border shadow-sm flex items-center justify-between flex-wrap gap-3 ${
                    isMonUnconfirmed ? 'bg-indigo-50/70 border-indigo-300' : 'bg-white border-slate-200'
                  }`}
                  data-testid="confirmed-shift-bar"
                >
                  <div className="flex items-center gap-3">
                    <div className={`w-10 h-10 rounded-full flex items-center justify-center flex-shrink-0 ${
                      isMonUnconfirmed ? 'bg-indigo-100 text-indigo-700' : 'bg-emerald-100 text-emerald-700'
                    }`}>
                      {isMonUnconfirmed ? <CalendarIcon className="h-5 w-5" /> : <Check className="h-5 w-5 stroke-[2.5]" />}
                    </div>
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-semibold text-slate-500 uppercase tracking-wide">
                          {isMonUnconfirmed ? 'Monday Reminder — Select Next Week Shift:' : hasConfirmedNext ? 'Next Week Work Shift Confirmed:' : 'Next Week Work Shift (Default):'}
                        </span>
                        <span className="font-bold text-sm text-slate-900">{nextWeekShift?.name || 'Standard Shift'}</span>
                        <Badge className="bg-emerald-600 text-white text-xs font-mono">
                          {nextWeekShift?.start_time || '10:00'} — {nextWeekShift?.end_time || '19:00'}
                        </Badge>
                        <Badge variant="outline" className="text-xs bg-amber-50 text-amber-800 border-amber-300 font-mono">
                          Grace Cutoff: {nextWeekShift?.grace_cutoff_time || (nextWeekShift?.start_time ? `${nextWeekShift.start_time} + 15m` : '10:15')}
                        </Badge>
                      </div>
                      <p className="text-xs text-slate-500 mt-1">
                        Schedule active for <strong>{shiftPref?.next_week?.range?.start}</strong> to <strong>{shiftPref?.next_week?.range?.end}</strong> · {nextWeekShift?.total_span_hours || 8} hours/day (48h/week, {nextWeekShift?.lunch_break_hours || 1}h lunch break included) · 3 late marks allowed per month.
                        {manager && <span> Reporting manager <strong>{manager.name}</strong> {hasConfirmedNext ? 'has received this update.' : 'will be notified on selection.'}</span>}
                      </p>
                    </div>
                  </div>

                  <Button
                    size="sm"
                    variant={isMonUnconfirmed ? 'default' : 'outline'}
                    className={isMonUnconfirmed
                      ? 'h-8 text-xs bg-indigo-600 hover:bg-indigo-700 text-white font-semibold flex items-center gap-1.5'
                      : 'h-8 text-xs bg-white hover:bg-slate-50 border-slate-300 text-slate-800 font-semibold flex items-center gap-1.5'}
                    onClick={() => setShowShiftDialogue(true)}
                    data-testid="reopen-shift-dialogue-btn"
                  >
                    <CalendarIcon className={`h-3.5 w-3.5 ${isMonUnconfirmed ? 'text-white' : 'text-leamss-teal-600'}`} />
                    {isMonUnconfirmed ? 'Select Next Week Shift' : 'Change Shift'}
                  </Button>
                </div>
              );
            })()}

            {/* Shift Selection Dialogue */}
            {showShiftDialogue && (
              <Card className="p-5 bg-white border-2 border-indigo-200/80 shadow-md relative" data-testid="shift-selection-card">
                <div className="flex items-start justify-between flex-wrap gap-4 border-b border-slate-100 pb-4">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                        <CalendarIcon className="h-4 w-4 text-leamss-teal-600" />
                        Weekly Shift Schedule
                      </span>
                      <Badge variant="outline" className="text-xs bg-indigo-50 text-indigo-700 border-indigo-200 font-medium">
                        Select for next week · Disappears automatically upon saving
                      </Badge>
                    </div>
                    <p className="text-xs text-slate-500 mt-1">
                      At the end of each week (or every Monday), select your preferred work shift for next week.
                      3 late marks allowed per month; arrivals beyond 3 are adjusted as 0.5 Casual Leave (or unpaid absence if no balance).
                      {manager ? (
                        <span> Your reporting manager <strong>{manager.name}</strong> will receive an instant notification.</span>
                      ) : (
                        <span> Your reporting manager will receive an instant notification.</span>
                      )}
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-7 w-7 p-0 text-slate-400 hover:text-slate-600 rounded-full"
                      onClick={dismissShiftDialogue}
                      title="Close dialogue"
                      data-testid="close-shift-dialogue-btn"
                    >
                      <X className="h-4 w-4" />
                    </Button>
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4">
                  {(shiftPref?.available_shifts && shiftPref.available_shifts.length > 0
                    ? shiftPref.available_shifts
                    : [
                        { id: 'shift_standard', name: 'Standard Shift', start_time: '10:00', end_time: '19:00', grace_cutoff_time: '10:15', late_threshold_minutes: 15, total_span_hours: 8.0, lunch_break_hours: 1.0 },
                        { id: 'shift_late', name: 'Second Shift', start_time: '11:00', end_time: '20:00', grace_cutoff_time: '11:15', late_threshold_minutes: 15, total_span_hours: 8.0, lunch_break_hours: 1.0 },
                      ]
                  ).map((s) => {
                    const isSelected = selectedShiftId === s.id;
                    const cutoff = s.grace_cutoff_time || `${s.start_time} + ${s.late_threshold_minutes || 15}m`;
                    const span = s.total_span_hours || 8.0;
                    const lunch = s.lunch_break_hours || 1.0;
                    return (
                      <div
                        key={s.id}
                        className={`p-4 rounded-xl border-2 cursor-pointer transition-all ${
                          isSelected
                            ? 'border-emerald-600 bg-emerald-50/50 shadow-sm'
                            : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50/50'
                        }`}
                        onClick={() => setSelectedShiftId(s.id)}
                        data-testid={`shift-option-${s.id}`}
                      >
                        <div className="flex items-center justify-between">
                          <div className="flex items-center gap-2">
                            <div className={`w-5 h-5 rounded-full border-2 flex items-center justify-center ${
                              isSelected ? 'border-emerald-600 bg-emerald-600 text-white' : 'border-slate-300'
                            }`}>
                              {isSelected && <Check className="h-3 w-3 stroke-[3]" />}
                            </div>
                            <h3 className="font-bold text-sm text-slate-900">{s.name}</h3>
                          </div>
                          <Badge className={`text-white text-xs font-mono ${isSelected ? 'bg-emerald-600' : 'bg-slate-700'}`}>
                            {s.start_time} — {s.end_time}
                          </Badge>
                        </div>
                        <div className="mt-2 text-xs text-slate-600 space-y-1">
                          <p>• <strong>{span} hours daily span ({lunch} hour lunch break included in {span} hours)</strong></p>
                          <p>• <strong>{s.late_threshold_minutes || 15} min grace:</strong> late mark applies strictly after <strong>{cutoff}</strong></p>
                          <p>• 3 late arrivals/month allowed; arrivals beyond 3 adjusted as 0.5 CL / unpaid absence</p>
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="mt-3">
                  <label className="text-xs font-semibold text-slate-700 uppercase">Optional Note for Reporting Manager</label>
                  <input
                    type="text"
                    value={shiftNotes}
                    onChange={(e) => setShiftNotes(e.target.value)}
                    placeholder="e.g. Project deliverable or commute schedule change"
                    className="w-full mt-1 px-3 py-1.5 border border-slate-200 rounded text-xs text-slate-800"
                  />
                </div>

                <div className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2 text-xs text-slate-600">
                    <ShieldCheck className="h-4 w-4 text-emerald-600" />
                    <span>
                      Selection applies for week: <strong>{shiftPref?.next_week?.range?.start}</strong> to <strong>{shiftPref?.next_week?.range?.end}</strong>.
                      {shiftPref?.next_week?.has_selected && (
                        <span className="text-emerald-700 ml-1 font-medium">Currently saved: {nextWeekShift?.name}.</span>
                      )}
                    </span>
                  </div>

                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      className="text-xs h-8 text-slate-600"
                      onClick={dismissShiftDialogue}
                    >
                      Cancel
                    </Button>
                    <Button
                      size="sm"
                      className="text-xs h-8 bg-emerald-600 hover:bg-emerald-700 font-semibold"
                      onClick={handleSaveShiftPreference}
                      disabled={savingShift}
                      data-testid="confirm-shift-btn"
                    >
                      {savingShift ? 'Saving...' : 'Confirm Next Week Shift'}
                    </Button>
                  </div>
                </div>
              </Card>
            )}

            {/* Top Stat Cards */}
            <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-3" data-testid="stat-cards">
              <StatCard label="Present (On Time)" value={counters.present || 0} color="text-emerald-600" icon={Clock} sublabel="Target 8h daily" />
              <StatCard label="Late Punches" value={counters.late || 0} color="text-amber-600" icon={TrendingDown} sublabel=">15m grace cutoff" />
              <StatCard label="Absent Days" value={counters.absent || 0} color="text-rose-600" icon={AlertTriangle} sublabel="Requires regularize" />
              <StatCard label="Half Day Deductions" value={counters.half_day || 0} color="text-orange-600" icon={Clock} sublabel="CL / LWP applied" />
              <StatCard label="Approved Leaves" value={counters.leave || 0} color="text-leamss-teal-600" icon={CalendarIcon} sublabel="Applied & granted" />
              <StatCard
                label="Paid Offs (Sat/Sun)"
                value={(counters.weekly_off || 0) + (counters.holiday || 0)}
                color="text-emerald-700"
                icon={ShieldCheck}
                sublabel="Monthly paid (no cut)"
              />
              <StatCard
                label="Monthly Overtime"
                value={counters.total_overtime_str || '0h 0m'}
                color="text-indigo-600"
                icon={TrendingUp}
                sublabel={`${counters.overtime_days || 0} day(s) >8h`}
              />
            </div>

            {/* Weekly 48h Hours & Overtime Summary */}
            {data?.current_week_summary && (() => {
              const wk = data.current_week_summary;
              const weeklyTarget = wk.weekly_target_hours || 48;
              return (
                <Card className="p-4 bg-white border border-slate-200 shadow-2xs" data-testid="weekly-hours-card">
                  <div className="flex flex-wrap items-center justify-between gap-3 mb-2">
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                          <Clock className="h-4 w-4 text-teal-600" />
                          Weekly Hours & Overtime Tracker ({wk.week_start} — {wk.week_end})
                        </h3>
                        <Badge variant="outline" className="text-[11px] bg-slate-50 text-slate-700 font-mono">
                          8h/day · {weeklyTarget}h/week standard
                        </Badge>
                      </div>
                      <p className="text-xs text-slate-500 mt-0.5">
                        Worked this week: <strong className="text-slate-900 font-mono">{wk.worked_str}</strong> / {weeklyTarget}h 0m
                        {' · '}
                        {wk.is_weekly_overtime ? (
                          <span className="text-indigo-700 font-semibold">Weekly Overtime: +{wk.weekly_overtime_str}</span>
                        ) : (
                          <span>Remaining for {weeklyTarget}h: <strong className="font-mono">{wk.remaining_str}</strong></span>
                        )}
                        {wk.daily_overtime_total_minutes > 0 && (
                          <span> · Daily OT sum: <strong className="text-violet-700 font-mono">+{wk.daily_overtime_total_str}</strong></span>
                        )}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {wk.is_weekly_overtime && (
                        <Badge className="bg-indigo-100 text-indigo-800 border border-indigo-300 text-xs">
                          +{wk.weekly_overtime_str} Weekly OT
                        </Badge>
                      )}
                      {wk.is_weekly_target_met && !wk.is_weekly_overtime && (
                        <Badge className="bg-emerald-100 text-emerald-800 border border-emerald-300 text-xs">
                          ✓ {weeklyTarget}h Weekly Target Met
                        </Badge>
                      )}
                    </div>
                  </div>
                  <div className="h-2 bg-slate-200 rounded-full overflow-hidden mb-3">
                    <div
                      className={`h-full transition-all ${wk.is_weekly_overtime ? 'bg-indigo-600' : wk.is_weekly_target_met ? 'bg-emerald-500' : 'bg-teal-600'}`}
                      style={{ width: `${Math.min(100, wk.progress_pct || 0)}%` }}
                    />
                  </div>
                  {Array.isArray(wk.day_breakdown) && wk.day_breakdown.length > 0 && (
                    <div className="grid grid-cols-7 gap-1.5">
                      {wk.day_breakdown.map((wd) => (
                        <div
                          key={wd.date}
                          className={`p-2 rounded-lg border text-center ${
                            wd.is_overtime
                              ? 'bg-indigo-50/70 border-indigo-200'
                              : wd.worked_minutes > 0
                              ? 'bg-emerald-50/50 border-emerald-200'
                              : 'bg-slate-50 border-slate-200'
                          }`}
                        >
                          <p className="text-[10px] font-bold text-slate-600 uppercase">{wd.day}</p>
                          <p className="text-xs font-bold font-mono text-slate-900 mt-0.5">
                            {wd.worked_minutes > 0 ? wd.worked_str : '—'}
                          </p>
                          {wd.is_overtime && (
                            <p className="text-[9px] font-semibold text-indigo-700 mt-0.5">+{wd.overtime_str} OT</p>
                          )}
                          {wd.short_hours && (
                            <p className="text-[9px] font-semibold text-rose-600 mt-0.5">Short</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              );
            })()}

            {/* Calendar card */}
            <Card className="p-5 bg-white border border-slate-200" data-testid="calendar-card">
              <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
                <div className="flex items-center gap-2">
                  <Button variant="outline" size="sm" onClick={prevMonth} data-testid="prev-month-btn">
                    <ChevronLeft className="h-4 w-4" />
                  </Button>
                  <h2 className="text-base font-bold text-slate-900 font-mono">
                    {new Date(year, month - 1, 1).toLocaleDateString('en-US', { month: 'long', year: 'numeric' })}
                  </h2>
                  <Button variant="outline" size="sm" onClick={nextMonth} data-testid="next-month-btn">
                    <ChevronRight className="h-4 w-4" />
                  </Button>
                </div>
                <span className="text-xs text-slate-400">
                  Tip: Click on any day with punch records to view GPS location, IP address, and exact timings.
                </span>
              </div>

              {/* Day headers */}
              <div className="grid grid-cols-7 gap-1.5 mb-2">
                {DAY_LABELS.map((d) => (
                  <div key={d} className={`text-center text-xs font-semibold uppercase tracking-wide py-1 ${
                    d === 'Sun' || d === 'Sat' ? 'text-emerald-700 bg-emerald-50/50 rounded' : 'text-slate-500'
                  }`}>
                    {d}
                  </div>
                ))}
              </div>

              {/* Days grid */}
              <div className="grid grid-cols-7 gap-1.5">
                {grid.map((day, idx) => {
                  if (!day) return <div key={`empty-${idx}`} />;
                  const color = STATUS_COLORS[day.status] || STATUS_COLORS.future;
                  return (
                    <button
                      key={day.date}
                      onClick={() => {
                        if (day.punch_in || day.punch_in_at) {
                          setSelectedDayDetail(day);
                        } else if (day.status === 'absent' || day.status === 'lwp') {
                          setShowRegularize({ open: true, date: day.date });
                        }
                      }}
                      className={`min-h-[72px] rounded-lg border p-1.5 text-left transition-all hover:shadow-sm ${color} ${day.is_future ? 'opacity-50' : 'cursor-pointer hover:ring-1 hover:ring-emerald-400'}`}
                      disabled={day.is_future}
                      data-testid={`day-${day.date}`}
                    >
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold">{day.day_of_month}</span>
                        {day.is_holiday && <span className="text-[10px]">🎉</span>}
                        {day.is_weekly_off && <span className="text-[9px] font-bold text-emerald-700">PAID</span>}
                      </div>

                      {day.status === 'late' && (
                        <p className="text-[9px] mt-0.5 font-medium">{day.punch_in} (+{day.late_by_minutes}m)</p>
                      )}
                      {day.status === 'present' && day.punch_in && (
                        <p className="text-[9px] mt-0.5">{day.punch_in}</p>
                      )}
                      {day.status === 'wfh' && (
                        <p className="text-[9px] mt-0.5 font-semibold text-sky-800">WFH {day.punch_in ? `· ${day.punch_in}` : ''}</p>
                      )}
                      {day.status === 'incomplete' && (
                        <p className="text-[9px] mt-0.5 font-bold text-purple-800">Missed Out</p>
                      )}
                      {day.status === 'half_day' && (
                        <p className="text-[9px] mt-0.5 font-bold text-orange-800">Half Day</p>
                      )}
                      {day.auto_punched_out && (
                        <p className="text-[8px] mt-0.5 font-bold text-amber-900 bg-amber-100/90 border border-amber-300 rounded px-1 w-fit">
                          Auto Out 11PM
                        </p>
                      )}
                      {day.punch_out_regularized && (
                        <p className="text-[8px] mt-0.5 font-bold text-sky-900 bg-sky-100 border border-sky-300 rounded px-1 w-fit">
                          Real Out Approved
                        </p>
                      )}
                      {day.punch_in_regularized && (
                        <p className="text-[8px] mt-0.5 font-bold text-purple-900 bg-purple-100 border border-purple-300 rounded px-1 w-fit">
                          In Regularized
                        </p>
                      )}
                      {day.is_overtime && day.overtime_minutes > 0 && (
                        <p className="text-[8px] mt-0.5 font-bold text-indigo-700">+{day.overtime_str} OT</p>
                      )}
                      {day.punch_in_location && (
                        <p className="text-[8px] text-slate-500 truncate flex items-center gap-0.5 mt-0.5">
                          <MapPin className="h-2 w-2 text-rose-500 flex-shrink-0" />
                          <span className="truncate">{day.punch_in_location}</span>
                        </p>
                      )}
                      {day.status === 'leave' && (
                        <p className="text-[9px] mt-0.5 truncate font-medium">{(day.leave_type || '').replace(/_/g, ' ').replace('leave', '').trim()}</p>
                      )}
                      {day.status === 'holiday' && (
                        <p className="text-[9px] mt-0.5 truncate font-medium" title={day.holiday_name}>{day.holiday_name} (Paid)</p>
                      )}
                      {day.status === 'lwp' && <p className="text-[9px] mt-0.5 font-bold text-rose-700">LWP</p>}
                      {day.status === 'weekly_off' && (
                        <p className="text-[9px] mt-0.5 text-emerald-800 font-medium">
                          {day.day_of_week === 6 ? 'Sun Off (Paid)' : 'Sat Off (Paid)'}
                        </p>
                      )}
                    </button>
                  );
                })}
              </div>

              {/* Legend */}
              <div className="flex flex-wrap gap-2.5 mt-4 pt-3 border-t border-slate-200 text-xs">
                {Object.entries({
                  present: 'Present',
                  late: 'Late Punch',
                  wfh: 'WFH',
                  half_day: 'Half Day',
                  incomplete: 'Missed Check-Out',
                  absent: 'Absent',
                  leave: 'On Leave',
                  lwp: 'LWP',
                  holiday: 'Holiday (Paid)',
                  weekly_off: 'Weekly Off (Paid — No Salary Cut)',
                }).map(([key, label]) => (
                  <div key={key} className="flex items-center gap-1.5">
                    <span className={`w-3.5 h-3.5 rounded border ${STATUS_COLORS[key]}`} />
                    <span className="text-slate-600">{label}</span>
                  </div>
                ))}
              </div>
            </Card>

            {/* My Regularization Requests History & How to Raise */}
            <Card className="p-4 bg-white border border-slate-200 space-y-3" data-testid="my-regularizations-card">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div>
                  <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                    <FileText className="h-4 w-4 text-amber-600" /> My Attendance Regularization Requests ({myRegularizations.length})
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Auto Punch-Out at 11:00 PM or technical Punch-In/Out issue? Raise your real time using <strong>Request Regularization</strong> above or click the date in the calendar.
                  </p>
                </div>
                <Button size="sm" variant="outline" className="border-amber-300 text-amber-900 hover:bg-amber-50" onClick={() => setShowRegularize({ open: true, requestType: 'auto_punch_out_correction' })}>
                  <FileText className="h-3.5 w-3.5 mr-1.5" /> Raise Real Punch Time
                </Button>
              </div>
              {myRegularizations.length > 0 && (
                <div className="divide-y divide-slate-100 border border-slate-100 rounded-lg overflow-hidden">
                  {myRegularizations.slice(0, 10).map((r) => (
                    <div key={r.id} className="px-3 py-2 text-xs flex items-center justify-between flex-wrap gap-2 bg-slate-50/40">
                      <div className="space-y-0.5">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-mono font-bold text-slate-900">{r.date}</span>
                          <Badge variant="outline" className="text-[10px] uppercase">{String(r.request_type || '').replace(/_/g, ' ')}</Badge>
                          {r.correct_punch_in && <span className="text-[11px] text-slate-600 font-mono">In: {r.correct_punch_in}</span>}
                          {r.correct_punch_out && <span className="text-[11px] text-slate-600 font-mono">Out: {r.correct_punch_out}</span>}
                        </div>
                        <p className="text-[11px] text-slate-600">{r.reason}</p>
                      </div>
                      <div className="text-right">
                        <Badge className={`text-[10px] uppercase ${
                          r.status === 'approved' ? 'bg-emerald-100 text-emerald-800 border-emerald-300' :
                          r.status === 'rejected' ? 'bg-rose-100 text-rose-800 border-rose-300' :
                          'bg-amber-100 text-amber-800 border-amber-300'
                        }`}>
                          {r.status}
                        </Badge>
                        {r.decided_by_name && <p className="text-[10px] text-slate-400 mt-0.5">By {r.decided_by_name}</p>}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            {/* Policy Summary card */}
            <Card className="p-4 bg-slate-100 border border-slate-200" data-testid="settings-card">
              <p className="text-xs text-slate-700 leading-relaxed">
                <strong>Company Attendance & Weekly Off Policy:</strong> Required daily duration is <strong>8 hours (1-hour lunch break is included in the 8 hours)</strong>; 48 hours per week on standard basis. Shifts available: Standard Shift (10:00 AM — 7:00 PM) and Second Shift (11:00 AM — 8:00 PM). <strong>Late mark grace is 15 minutes</strong> (late after 10:15 AM or 11:15 AM). <strong>3 late arrivals per month are OK (no penalty)</strong>; arrivals beyond 3 are <strong>adjusted as half day (0.5) of Casual Leave</strong>. Only if no leave balance is available is the time treated as <strong>unpaid absence (LWP)</strong>. Every week at the end, employees select their shift for next week, and reporting managers receive an automated notification. Department-wise Saturday off is decided by HR Head and Admin (HR Head changes require Admin approval), and all weekly Saturday and Sunday offs are monthly paid leaves (no salary cut).
              </p>
            </Card>
          </>
        )}
      </main>

      {/* ── DAY AUDIT DETAIL MODAL (FOR PERSONAL CALENDAR CLICK) ── */}
      {selectedDayDetail && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setSelectedDayDetail(null)}>
          <Card className="max-w-md w-full p-5 bg-white space-y-4 shadow-xl rounded-2xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="font-bold text-sm text-slate-900 flex items-center gap-1.5">
                  <Clock className="h-4 w-4 text-emerald-600" /> Day Attendance Audit: {selectedDayDetail.date}
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">Punch-in time, location, IP address, and completed work duration.</p>
              </div>
              <Button size="sm" variant="ghost" className="h-7 w-7 p-0 rounded-full" onClick={() => setSelectedDayDetail(null)}>
                <X className="h-4 w-4" />
              </Button>
            </div>

            <div className="grid grid-cols-2 gap-2 text-xs">
              <div className="bg-emerald-50 p-2.5 rounded-lg border border-emerald-200">
                <span className="text-emerald-700 font-medium">Punch In</span>
                <p className="text-base font-bold text-emerald-950 font-mono mt-0.5">{selectedDayDetail.punch_in || '—'}</p>
                {selectedDayDetail.late_by_minutes > 0 && (
                  <Badge className="bg-amber-100 text-amber-800 text-[10px] mt-1 border-amber-300">
                    +{selectedDayDetail.late_by_minutes}m Late
                  </Badge>
                )}
              </div>

              <div className="bg-blue-50 p-2.5 rounded-lg border border-blue-200">
                <span className="text-blue-700 font-medium">Punch Out</span>
                <p className="text-base font-bold text-blue-950 font-mono mt-0.5">{selectedDayDetail.punch_out || (selectedDayDetail.punch_in ? 'In Progress' : '—')}</p>
                {selectedDayDetail.total_minutes !== undefined && (
                  <p className="text-[10px] text-blue-700 mt-1 font-semibold">
                    Duration: {Math.floor(selectedDayDetail.total_minutes / 60)}h {selectedDayDetail.total_minutes % 60}m
                  </p>
                )}
                {selectedDayDetail.is_overtime && selectedDayDetail.overtime_minutes > 0 && (
                  <Badge className="bg-indigo-100 text-indigo-800 border border-indigo-300 text-[10px] mt-1">
                    +{selectedDayDetail.overtime_str} Overtime
                  </Badge>
                )}
              </div>
            </div>

            {/* Location & IP Details */}
            <div className="bg-slate-50 p-3 rounded-lg border border-slate-200 space-y-2 text-xs">
              <div>
                <span className="text-slate-500 font-medium flex items-center gap-1">
                  <MapPin className="h-3.5 w-3.5 text-rose-500" /> Punch-In Location:
                </span>
                <p className="font-semibold text-slate-800 mt-0.5">
                  {selectedDayDetail.punch_in_location || (selectedDayDetail.punch_in_lat ? `${selectedDayDetail.punch_in_lat}, ${selectedDayDetail.punch_in_lng}` : 'Office / Remote')}
                </p>
                {selectedDayDetail.punch_in_accuracy ? (
                  <p className="text-[10px] text-slate-400 font-mono">Accuracy: ±{selectedDayDetail.punch_in_accuracy}m</p>
                ) : null}
              </div>

              {selectedDayDetail.punch_in_maps_url && (
                <div className="pt-1">
                  <a
                    href={selectedDayDetail.punch_in_maps_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-blue-600 hover:text-blue-800 underline font-medium"
                  >
                    <ExternalLink className="h-3 w-3" /> View Punch-In Pin on Google Maps
                  </a>
                </div>
              )}

              {selectedDayDetail.punch_in_ip && (
                <div className="pt-2 border-t border-slate-200/80 flex items-center justify-between">
                  <span className="text-slate-500 flex items-center gap-1">
                    <Globe className="h-3 w-3 text-slate-400" /> Punch-In IP:
                  </span>
                  <span className="font-mono text-slate-800 font-medium">{selectedDayDetail.punch_in_ip}</span>
                </div>
              )}

              {/* Office Proximity */}
              {(() => {
                const dist = getOfficeDistanceStatus(
                  selectedDayDetail.punch_in_lat,
                  selectedDayDetail.punch_in_lng,
                  null,
                  { ip: selectedDayDetail.punch_in_ip, accuracy: selectedDayDetail.punch_in_accuracy }
                ) || (selectedDayDetail.punch_in_distance_label ? {
                  label: selectedDayDetail.punch_in_distance_label,
                  isAtOffice: selectedDayDetail.punch_in_is_at_office
                } : null);

                if (!dist) return null;

                return (
                  <div className="pt-2 border-t border-slate-200/80 flex items-center justify-between">
                    <span className="text-slate-500 flex items-center gap-1">
                      <Building className="h-3.5 w-3.5 text-indigo-600" /> Punch-In Proximity:
                    </span>
                    <Badge
                      variant="outline"
                      className={`text-[10px] font-semibold px-2 py-0.5 ${
                        dist.isAtOffice
                          ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
                          : 'bg-amber-50 text-amber-800 border-amber-300'
                      }`}
                      title="Ladhani Education & Migration Services (Thane HQ)"
                    >
                      {dist.isAtOffice ? '🟢 At Office' : `📍 ${dist.label}`}
                    </Badge>
                  </div>
                );
              })()}
            </div>

            {/* In-Between Shift Checkpoints */}
            {(selectedDayDetail.mid_shift_locations || []).length > 0 && (
              <div className="bg-sky-50/70 p-3 rounded-lg border border-sky-200 space-y-2 text-xs">
                <span className="text-sky-800 font-semibold flex items-center gap-1">
                  <MapPin className="h-3.5 w-3.5 text-sky-600" /> Live Location History ({selectedDayDetail.mid_shift_locations.length})
                </span>
                <div className="space-y-1.5 max-h-36 overflow-y-auto pr-1">
                  {selectedDayDetail.mid_shift_locations.map((cp, i) => (
                    <div key={cp.id || i} className="bg-white px-2.5 py-1.5 rounded border border-sky-100 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="font-semibold text-slate-800 flex items-center gap-1.5">
                          <span className="font-mono text-[11px]">{cp.readable_time || (cp.captured_at || '').slice(11, 16)}</span>
                          <span className="text-[10px] uppercase bg-slate-100 text-slate-600 px-1 rounded">{cp.source || 'periodic'}</span>
                          {cp.distance_label && (
                            <span className={`text-[10px] ${cp.is_at_office ? 'text-emerald-700' : 'text-amber-700'}`}>
                              {cp.is_at_office ? '🟢 At Office' : cp.distance_label}
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] text-slate-600 truncate">{cp.location_label || (cp.latitude ? `${Number(cp.latitude).toFixed(4)}, ${Number(cp.longitude).toFixed(4)}` : '—')}</p>
                      </div>
                      {cp.maps_url && (
                        <a href={cp.maps_url} target="_blank" rel="noopener noreferrer" className="text-[11px] text-blue-600 underline flex-shrink-0 flex items-center gap-0.5">
                          <ExternalLink className="h-3 w-3" /> Map
                        </a>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Punch-Out Location & IP Details */}
            {(selectedDayDetail.punch_out_location || selectedDayDetail.punch_out_lat || selectedDayDetail.punch_out_ip) && (
              <div className="bg-indigo-50/50 p-3 rounded-lg border border-indigo-200 space-y-2 text-xs">
                <div>
                  <span className="text-indigo-700 font-medium flex items-center gap-1">
                    <MapPin className="h-3.5 w-3.5 text-indigo-600" /> Punch-Out Location:
                  </span>
                  <p className="font-semibold text-slate-800 mt-0.5">
                    {selectedDayDetail.punch_out_location || (selectedDayDetail.punch_out_lat ? `${selectedDayDetail.punch_out_lat}, ${selectedDayDetail.punch_out_lng}` : '—')}
                  </p>
                  {selectedDayDetail.punch_out_accuracy ? (
                    <p className="text-[10px] text-slate-400 font-mono">Accuracy: ±{selectedDayDetail.punch_out_accuracy}m</p>
                  ) : null}
                </div>
                {selectedDayDetail.punch_out_maps_url && (
                  <div className="pt-1">
                    <a
                      href={selectedDayDetail.punch_out_maps_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs text-blue-600 hover:text-blue-800 underline font-medium"
                    >
                      <ExternalLink className="h-3 w-3" /> View Punch-Out Pin on Google Maps
                    </a>
                  </div>
                )}
                {selectedDayDetail.punch_out_ip && (
                  <div className="pt-2 border-t border-indigo-200/80 flex items-center justify-between">
                    <span className="text-slate-500 flex items-center gap-1">
                      <Globe className="h-3 w-3 text-slate-400" /> Punch-Out IP:
                    </span>
                    <span className="font-mono text-slate-800 font-medium">{selectedDayDetail.punch_out_ip}</span>
                  </div>
                )}
                {(() => {
                  const outDist = getOfficeDistanceStatus(
                    selectedDayDetail.punch_out_lat,
                    selectedDayDetail.punch_out_lng,
                    null,
                    { ip: selectedDayDetail.punch_out_ip, accuracy: selectedDayDetail.punch_out_accuracy }
                  ) || (selectedDayDetail.punch_out_distance_label ? {
                    label: selectedDayDetail.punch_out_distance_label,
                    isAtOffice: selectedDayDetail.punch_out_is_at_office
                  } : null);
                  if (!outDist) return null;
                  return (
                    <div className="pt-2 border-t border-indigo-200/80 flex items-center justify-between">
                      <span className="text-slate-500 flex items-center gap-1">
                        <Building className="h-3.5 w-3.5 text-indigo-600" /> Punch-Out Proximity:
                      </span>
                      <Badge
                        variant="outline"
                        className={`text-[10px] font-semibold px-2 py-0.5 ${
                          outDist.isAtOffice
                            ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
                            : 'bg-amber-50 text-amber-800 border-amber-300'
                        }`}
                      >
                        {outDist.isAtOffice ? '🟢 At Office' : `📍 ${outDist.label}`}
                      </Badge>
                    </div>
                  );
                })()}
              </div>
            )}

            {(selectedDayDetail.auto_punched_out || selectedDayDetail.punch_out_regularized || selectedDayDetail.punch_in_regularized) && (
              <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-xs space-y-1">
                {selectedDayDetail.auto_punched_out && (
                  <>
                    <div className="font-bold text-amber-950">Auto Punch-Out Recorded (11:00 PM)</div>
                    <p className="text-amber-900 text-[11px]">
                      {selectedDayDetail.auto_punch_out_reason || 'No manual punch-out or correction was submitted; work hours are capped at Shift End.'}
                    </p>
                  </>
                )}
                {selectedDayDetail.punch_out_regularized && (
                  <div className="text-sky-900 font-semibold">
                    Real Punch-Out Approved {selectedDayDetail.original_auto_punched_out ? '(Auto was 11:00 PM)' : ''}
                    {selectedDayDetail.regularized_by_name ? ` · By ${selectedDayDetail.regularized_by_name}` : ''}
                  </div>
                )}
                {selectedDayDetail.punch_in_regularized && (
                  <div className="text-purple-900 font-semibold">
                    Punch-In Regularized (Technical / System Error)
                    {selectedDayDetail.regularized_by_name ? ` · By ${selectedDayDetail.regularized_by_name}` : ''}
                  </div>
                )}
              </div>
            )}

            <div className="flex justify-between items-center gap-2 pt-1">
              <Button
                size="sm"
                variant="outline"
                className="border-amber-300 text-amber-900 hover:bg-amber-50"
                onClick={() => {
                  const dt = selectedDayDetail.date;
                  const regT = selectedDayDetail.auto_punched_out ? 'auto_punch_out_correction' : 'wrong_time';
                  setSelectedDayDetail(null);
                  setShowRegularize({ open: true, date: dt, requestType: regT });
                }}
              >
                <FileText className="h-3.5 w-3.5 mr-1" /> Fix / Regularize
              </Button>
              <Button size="sm" variant="outline" onClick={() => setSelectedDayDetail(null)}>Close</Button>
            </div>
          </Card>
        </div>
      )}

      {/* Regularize Modal */}
      {showRegularize?.open && (
        <RegularizeModal
          initialDate={showRegularize.date}
          initialType={showRegularize.requestType}
          onClose={() => setShowRegularize(null)}
          onSuccess={() => { setShowRegularize(null); load(); }}
        />
      )}
    </div>
  );
}

const StatCard = ({ label, value, color, icon: Icon, sublabel }) => (
  <Card className="p-3">
    <div className="flex items-start justify-between">
      <div>
        <p className="text-[10px] uppercase tracking-wide text-slate-500 font-semibold">{label}</p>
        <p className={`text-2xl font-bold tabular-nums ${color}`}>{value}</p>
        {sublabel && <p className="text-[10px] text-slate-400 mt-0.5">{sublabel}</p>}
      </div>
      <Icon className={`h-4 w-4 ${color}`} />
    </div>
  </Card>
);

const RegularizeModal = ({ initialDate, initialType, onClose, onSuccess }) => {
  const [date, setDate] = useState(initialDate || new Date().toISOString().slice(0, 10));
  const [reason, setReason] = useState('');
  const [requestType, setRequestType] = useState(initialType || 'missed_punch');
  const [punchIn, setPunchIn] = useState('');
  const [punchOut, setPunchOut] = useState('');
  const [activity, setActivity] = useState('personal_work');
  const [actStart, setActStart] = useState('');
  const [actEnd, setActEnd] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const showPunchInInput = ['missed_punch', 'wrong_time', 'system_error_punch_in', 'system_error'].includes(requestType);
  const showPunchOutInput = ['missed_punch', 'wrong_time', 'auto_punch_out_correction', 'system_error'].includes(requestType);

  const submit = async () => {
    if (reason.length < 10) {
      toast.error('Reason must be at least 10 characters');
      return;
    }
    if (requestType === 'auto_punch_out_correction' && !punchOut) {
      toast.error('Please enter your real Punch Out time');
      return;
    }
    if (requestType === 'system_error_punch_in' && !punchIn) {
      toast.error('Please enter your real Punch In time');
      return;
    }
    if (requestType === 'activity_correction') {
      if (!actStart || !actEnd) {
        toast.error('Please enter both From Time and To Time');
        return;
      }
      if (actStart >= actEnd) {
        toast.error('To Time must be after From Time');
        return;
      }
    }
    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/attendance/regularize`, {
        date,
        reason,
        request_type: requestType,
        correct_punch_in: showPunchInInput && punchIn ? punchIn : null,
        correct_punch_out: showPunchOutInput && punchOut ? punchOut : null,
        activity: requestType === 'activity_correction' ? activity : null,
        activity_start_time: requestType === 'activity_correction' ? actStart : null,
        activity_end_time: requestType === 'activity_correction' ? actEnd : null,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success('✅ Regularization submitted for manager / HR audit approval');
      onSuccess();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to submit');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <Card className="max-w-md w-full p-5 bg-white" onClick={(e) => e.stopPropagation()} data-testid="regularize-modal">
        <h2 className="text-lg font-bold text-slate-900 mb-3">Request Regularization</h2>
        <div className="space-y-3">
          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">Date</label>
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} max={new Date().toISOString().slice(0, 10)} className="w-full mt-1 px-3 py-2 border rounded text-sm" data-testid="reg-date" />
          </div>
          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">Type</label>
            <select value={requestType} onChange={(e) => setRequestType(e.target.value)} className="w-full mt-1 px-3 py-2 border rounded text-sm" data-testid="reg-type">
              <option value="activity_correction">Missed Status / Activity Update (e.g. Wi-Fi Down / Personal Work)</option>
              <option value="auto_punch_out_correction">Auto Punch-Out (11:00 PM) — Enter Real Out Time</option>
              <option value="system_error_punch_in">Technical / System Error on Punch In</option>
              <option value="system_error">Technical / System Error (In & Out)</option>
              <option value="missed_punch">Missed punch / Forgot to punch</option>
              <option value="wrong_time">Wrong punch time</option>
              <option value="lwp_dispute">LWP dispute (was on duty)</option>
            </select>
          </div>
          {requestType === 'activity_correction' && (
            <div className="space-y-2 bg-rose-50/60 border border-rose-200 rounded-lg p-3">
              <div>
                <label className="text-xs font-semibold text-slate-700 uppercase">Status / Activity *</label>
                <select value={activity} onChange={(e) => setActivity(e.target.value)} className="w-full mt-1 px-3 py-2 border rounded text-sm bg-white" data-testid="reg-activity">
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
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="text-xs font-semibold text-slate-700 uppercase">From Time *</label>
                  <input type="time" value={actStart} onChange={(e) => setActStart(e.target.value)} className="w-full mt-1 px-3 py-2 border rounded text-sm bg-white" data-testid="reg-act-start" />
                </div>
                <div>
                  <label className="text-xs font-semibold text-slate-700 uppercase">To Time *</label>
                  <input type="time" value={actEnd} onChange={(e) => setActEnd(e.target.value)} className="w-full mt-1 px-3 py-2 border rounded text-sm bg-white" data-testid="reg-act-end" />
                </div>
              </div>
            </div>
          )}
          {(showPunchInInput || showPunchOutInput) && (
            <div className="space-y-2">
              <div className={`grid ${showPunchInInput && showPunchOutInput ? 'grid-cols-2' : 'grid-cols-1'} gap-3`}>
                {showPunchInInput && (
                  <div>
                    <label className="text-xs font-semibold text-slate-700 uppercase">
                      {requestType === 'system_error_punch_in' ? 'Real Punch In *' : 'Punch In (leave blank if unchanged)'}
                    </label>
                    <input type="time" value={punchIn} onChange={(e) => setPunchIn(e.target.value)} className="w-full mt-1 px-3 py-2 border rounded text-sm" data-testid="reg-punch-in" />
                  </div>
                )}
                {showPunchOutInput && (
                  <div>
                    <label className="text-xs font-semibold text-slate-700 uppercase">
                      {requestType === 'auto_punch_out_correction' ? 'Real Punch Out *' : 'Punch Out (leave blank if unchanged)'}
                    </label>
                    <input type="time" value={punchOut} onChange={(e) => setPunchOut(e.target.value)} className="w-full mt-1 px-3 py-2 border rounded text-sm" data-testid="reg-punch-out" />
                  </div>
                )}
              </div>
              <p className="text-[11px] text-slate-500">
                Original system timestamps and auto punch-out logs are preserved permanently in the Admin/HR audit log.
              </p>
            </div>
          )}
          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">
              Reason <span className="text-slate-400">(min 10 chars)</span>
            </label>
            <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} className="w-full mt-1 px-3 py-2 border rounded text-sm" placeholder="Explain why this regularization is needed..." data-testid="reg-reason" />
            <p className="text-[10px] text-slate-400 mt-0.5">{reason.length}/10 chars</p>
          </div>
          <div className="flex gap-2 justify-end pt-2">
            <Button variant="outline" onClick={onClose} data-testid="reg-cancel">Cancel</Button>
            <Button onClick={submit} disabled={submitting || reason.length < 10} data-testid="reg-submit">
              {submitting ? 'Submitting...' : 'Submit Request'}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
};
