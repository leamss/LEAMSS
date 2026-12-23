import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  Building2, TrendingUp, Sparkles, Clock, Users, CheckCircle2,
  AlertTriangle, RotateCcw, MessageSquare, Coffee, PhoneCall,
  Award, ShieldCheck, Check, BarChart3, PieChart, Layers,
  Trophy, Zap, ArrowLeft, Briefcase, GraduationCap, Lightbulb,
} from 'lucide-react';
import AttendanceExcelExportBar from './AttendanceExcelExportBar';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const DEPT_COLORS = {
  sales: 'border-l-emerald-500',
  operations: 'border-l-blue-500',
  marketing: 'border-l-orange-500',
  hr: 'border-l-pink-500',
  it: 'border-l-cyan-500',
  accounts: 'border-l-teal-500',
  compliance: 'border-l-rose-500',
  admin: 'border-l-violet-500',
  general: 'border-l-slate-400',
};

const DEPT_DISPLAY_NAMES = {
  hr: 'Human Resources',
  it: 'IT & Systems',
  admin: 'Administration',
  sales: 'Sales',
  operations: 'Operations',
  marketing: 'Marketing',
  accounts: 'Accounts & Finance',
  compliance: 'Compliance & Legal',
  education: 'Education',
  general: 'General',
};

const formatDeptName = (name) => {
  if (!name) return 'General';
  const key = String(name).trim().toLowerCase();
  return DEPT_DISPLAY_NAMES[key] || name;
};

const cleanMarkdown = (text) => {
  if (!text) return '';
  return String(text).replace(/\*\*(.*?)\*\*/g, '$1');
};

export default function CompanyAttendanceReport({ standalone = false }) {
  const navigate = useNavigate();
  const [timeframe, setTimeframe] = useState('weekly');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [department, setDepartment] = useState('all');

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const fetchReport = useCallback(async (isSilent = false) => {
    if (!isSilent) setLoading(true);
    else setRefreshing(true);

    try {
      const token = localStorage.getItem('token');
      const params = new URLSearchParams();
      params.append('timeframe', timeframe);
      if (department && department !== 'all') params.append('department', department);
      if (timeframe === 'custom') {
        if (startDate) params.append('start_date', startDate);
        if (endDate) params.append('end_date', endDate);
      }

      const res = await axios.get(`${API}/attendance/analytics/company-report?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setData(res.data);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to load company attendance report');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [timeframe, department, startDate, endDate]);

  useEffect(() => {
    fetchReport();
  }, [fetchReport]);

  const companyStats = data?.company_stats || {};
  const businessAi = data?.business_ai || {};
  const deptStats = data?.department_stats || [];
  const deptComparison = data?.department_comparison || {};
  const dailyTrends = data?.daily_trends || [];

  const perfBadge = {
    good: { cls: 'bg-emerald-600 text-white border-emerald-700', label: `Good (${businessAi.score ?? 0}/100)` },
    fair: { cls: 'bg-sky-600 text-white border-sky-700', label: `Fair (${businessAi.score ?? 0}/100)` },
    needs_improvement: { cls: 'bg-amber-600 text-white border-amber-700', label: `Needs Improvement (${businessAi.score ?? 0}/100)` },
    poor: { cls: 'bg-rose-600 text-white border-rose-700', label: `Poor (${businessAi.score ?? 0}/100)` },
  }[businessAi.performance_rate] || { cls: 'bg-slate-700 text-white border-slate-800', label: `Score (${businessAi.score ?? 0}/100)` };

  const content = (
    <div className="space-y-5" data-testid="company-attendance-report-container">
      {/* ── TOP CONTROLS & TIMEFRAME SELECTOR ── */}
      <Card className="p-4 md:p-5 bg-white border border-slate-200 shadow-sm rounded-2xl">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="flex items-center gap-3.5">
            <div className="w-11 h-11 rounded-xl bg-gradient-to-br from-teal-600 to-emerald-600 text-white flex items-center justify-center shadow-sm flex-shrink-0">
              <Building2 className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-lg font-bold text-slate-900">
                  Company Workforce Report & Business AI
                </h2>
                <Badge className="bg-emerald-50 text-emerald-700 border border-emerald-200 text-[11px] font-semibold">
                  Executive Analytics
                </Badge>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                {data?.date_range_label || 'Comprehensive workforce performance & department insights'}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <div className="flex items-center bg-slate-100 p-1 rounded-xl border border-slate-200">
              {[
                { key: 'weekly', label: 'Weekly', testid: 'timeframe-weekly-btn' },
                { key: 'monthly', label: 'Monthly', testid: 'timeframe-monthly-btn' },
                { key: 'quarterly', label: 'Quarterly', testid: 'timeframe-quarterly-btn' },
                { key: 'yearly', label: 'Yearly', testid: 'timeframe-yearly-btn' },
                { key: 'custom', label: 'Custom', testid: 'timeframe-custom-btn' },
              ].map((tf) => (
                <button
                  key={tf.key}
                  onClick={() => setTimeframe(tf.key)}
                  className={`px-3 py-1.5 text-xs font-semibold rounded-lg transition-all cursor-pointer ${
                    timeframe === tf.key
                      ? 'bg-white text-slate-900 shadow-sm'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                  data-testid={tf.testid}
                >
                  {tf.label}
                </button>
              ))}
            </div>

            <select
              value={department}
              onChange={(e) => setDepartment(e.target.value)}
              className="text-xs h-9 px-3 bg-white border border-slate-200 rounded-xl text-slate-700 font-medium focus:ring-2 focus:ring-teal-500 focus:outline-none"
              data-testid="report-department-select"
            >
              <option value="all">All Departments</option>
              <option value="sales">Sales</option>
              <option value="operations">Operations</option>
              <option value="marketing">Marketing</option>
              <option value="hr">Human Resources</option>
              <option value="it">IT & Systems</option>
              <option value="accounts">Accounts & Finance</option>
              <option value="compliance">Compliance</option>
              <option value="admin">Administration</option>
            </select>

            <Button
              variant="outline"
              size="sm"
              onClick={() => fetchReport(true)}
              disabled={refreshing || loading}
              className="h-9 px-3 text-xs bg-white text-slate-700 hover:bg-slate-50 border-slate-200"
              data-testid="refresh-report-btn"
            >
              <RotateCcw className={`h-3.5 w-3.5 mr-1.5 ${refreshing ? 'animate-spin text-teal-600' : ''}`} />
              {refreshing ? 'Updating...' : 'Refresh'}
            </Button>
          </div>
        </div>

        {timeframe === 'custom' && (
          <div className="mt-3 pt-3 border-t border-slate-100 flex items-center gap-3 flex-wrap text-xs">
            <span className="font-semibold text-slate-700">Custom Date Span:</span>
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="h-8 px-2.5 rounded-lg border border-slate-200 bg-white text-slate-800 text-xs"
            />
            <span className="text-slate-400">to</span>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="h-8 px-2.5 rounded-lg border border-slate-200 bg-white text-slate-800 text-xs"
            />
            <Button
              size="sm"
              onClick={() => fetchReport(false)}
              className="h-8 px-3 text-xs bg-teal-600 hover:bg-teal-700 text-white"
            >
              Apply Filter
            </Button>
          </div>
        )}

        <div className="mt-3 pt-3 border-t border-slate-100">
          <AttendanceExcelExportBar
            defaultDepartment={department}
            defaultPeriod={timeframe}
          />
        </div>
      </Card>

      {loading && !data ? (
        <div className="space-y-4">
          <Card className="p-6 h-40 animate-pulse bg-white border border-slate-200 rounded-2xl" />
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3.5">
            {[1, 2, 3, 4].map((i) => (
              <Card key={i} className="p-4 h-24 animate-pulse bg-white border border-slate-200 rounded-xl" />
            ))}
          </div>
          <Card className="p-6 h-56 animate-pulse bg-white border border-slate-200 rounded-2xl" />
        </div>
      ) : (
        <>
          {/* ── EXECUTIVE BUSINESS AI BANNER ── */}
          {data && (
            <Card
              className={`p-5 md:p-6 border shadow-sm rounded-2xl ${
                businessAi.is_appreciated
                  ? 'bg-gradient-to-br from-emerald-50/70 via-white to-teal-50/40 border-emerald-200'
                  : 'bg-gradient-to-br from-amber-50/70 via-white to-orange-50/40 border-amber-200'
              }`}
              data-testid="company-business-ai-banner"
            >
              <div className="flex items-start justify-between flex-wrap gap-4">
                <div className="flex items-start gap-3.5">
                  <div className={`w-11 h-11 rounded-xl flex items-center justify-center flex-shrink-0 shadow-sm ${
                    businessAi.is_appreciated ? 'bg-emerald-600 text-white' : 'bg-amber-600 text-white'
                  }`}>
                    <Sparkles className="h-5 w-5" />
                  </div>
                  <div className="space-y-1.5">
                    <div className="flex items-center gap-2 flex-wrap">
                      <h3 className="text-base font-bold text-slate-900">
                        {cleanMarkdown(businessAi.headline) || 'Company Workforce Business AI Evaluation'}
                      </h3>
                      <Badge className={`font-semibold text-xs px-2.5 py-0.5 border ${perfBadge.cls}`}>
                        {perfBadge.label}
                      </Badge>
                    </div>
                    <p className="text-xs md:text-[13px] text-slate-600 leading-relaxed max-w-4xl">
                      {cleanMarkdown(businessAi.summary)}
                    </p>
                  </div>
                </div>

                <Badge variant="outline" className="text-xs bg-white border-slate-200 font-mono text-slate-600">
                  {data.date_range_label}
                </Badge>
              </div>

              {businessAi.is_appreciated && businessAi.key_strengths?.length > 0 && (
                <div className="mt-4 pt-4 border-t border-emerald-200/70">
                  <p className="text-[11px] font-bold text-emerald-900 uppercase tracking-wider flex items-center gap-1.5 mb-2.5">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                    Organizational Highlights & Core Strengths
                  </p>
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
                    {businessAi.key_strengths.map((strength, idx) => (
                      <div key={idx} className="bg-white p-3 rounded-xl border border-emerald-200/80 flex items-start gap-2">
                        <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 mt-1.5 flex-shrink-0" />
                        <span className="text-xs font-medium text-slate-700 leading-snug">{strength}</span>
                      </div>
                    ))}
                  </div>
                  <div className="mt-3 px-3 py-2 bg-emerald-100/60 rounded-xl border border-emerald-200/80 text-xs text-emerald-900 flex items-center gap-2">
                    <Check className="h-4 w-4 text-emerald-600 flex-shrink-0" />
                    <span>
                      <strong>Executive Note:</strong> Time allocation and department discipline are balanced. No corrective business adjustments needed.
                    </span>
                  </div>
                </div>
              )}

              {businessAi.show_suggestions && (businessAi.focus_more?.length > 0 || businessAi.do_less?.length > 0) && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4 pt-4 border-t border-amber-200/70">
                  {businessAi.focus_more?.length > 0 && (
                    <div className="bg-emerald-50/70 p-4 rounded-xl border border-emerald-200 space-y-2">
                      <p className="text-xs font-bold text-emerald-950 uppercase tracking-wide flex items-center gap-1.5">
                        <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                        Strategic Focus Priorities (Do More)
                      </p>
                      <ul className="space-y-1.5 text-xs text-emerald-950">
                        {businessAi.focus_more.map((item, idx) => (
                          <li key={idx} className="flex items-start gap-2 bg-white p-2 rounded-lg border border-emerald-100">
                            <span className="text-emerald-600 font-bold">•</span>
                            <span>{item}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}

                  {businessAi.do_less?.length > 0 && (
                    <div className="bg-amber-50/70 p-4 rounded-xl border border-amber-200 space-y-2">
                      <p className="text-xs font-bold text-amber-950 uppercase tracking-wide flex items-center gap-1.5">
                        <AlertTriangle className="h-4 w-4 text-amber-600" />
                        Habits & Bottlenecks To Reduce (Do Less)
                      </p>
                      <ul className="space-y-1.5 text-xs text-amber-950">
                        {businessAi.do_less.map((item, idx) => (
                          <li key={idx} className="flex items-start gap-2 bg-white p-2 rounded-lg border border-amber-100">
                            <span className="text-amber-600 font-bold">•</span>
                            <span>{item}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </Card>
          )}

          {/* ── COMPANY HIGH-LEVEL KPI METRICS CARDS ── */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <Card className="p-4 bg-white border border-slate-200 border-l-4 border-l-emerald-500 shadow-sm rounded-xl">
              <div className="flex items-center justify-between text-slate-500">
                <span className="text-[11px] font-semibold uppercase tracking-wider">Total Work Logged</span>
                <div className="p-1.5 rounded-lg bg-emerald-50"><Clock className="h-4 w-4 text-emerald-600" /></div>
              </div>
              <p className="text-2xl font-bold text-slate-900 mt-1.5 tabular-nums">
                {companyStats.total_logged_hours || 0}h
              </p>
              <p className="text-xs text-slate-500 mt-1">
                Avg: <strong className="text-slate-700">{companyStats.avg_daily_hours_per_employee || 0}h</strong> / employee / day
              </p>
            </Card>

            <Card className="p-4 bg-white border border-slate-200 border-l-4 border-l-teal-500 shadow-sm rounded-xl">
              <div className="flex items-center justify-between text-slate-500">
                <span className="text-[11px] font-semibold uppercase tracking-wider">Productive Ratio</span>
                <div className="p-1.5 rounded-lg bg-teal-50"><Award className="h-4 w-4 text-teal-600" /></div>
              </div>
              <p className="text-2xl font-bold text-teal-700 mt-1.5 tabular-nums">
                {companyStats.productive_percentage || 0}%
              </p>
              <p className="text-xs text-slate-500 mt-1">
                <strong className="text-slate-700">{companyStats.total_productive_hours || 0}h</strong> productive work
              </p>
            </Card>

            <Card className="p-4 bg-white border border-slate-200 border-l-4 border-l-sky-500 shadow-sm rounded-xl">
              <div className="flex items-center justify-between text-slate-500">
                <span className="text-[11px] font-semibold uppercase tracking-wider">Workforce Turnout</span>
                <div className="p-1.5 rounded-lg bg-sky-50"><Users className="h-4 w-4 text-sky-600" /></div>
              </div>
              <p className="text-2xl font-bold text-sky-700 mt-1.5 tabular-nums">
                {companyStats.active_employees_count || 0} <span className="text-base font-medium text-slate-400">/ {companyStats.total_headcount || 0}</span>
              </p>
              <p className="text-xs text-slate-500 mt-1">
                <strong className="text-slate-700">{companyStats.present_count || 0}</strong> total punches recorded
              </p>
            </Card>

            <Card className="p-4 bg-white border border-slate-200 border-l-4 border-l-indigo-500 shadow-sm rounded-xl">
              <div className="flex items-center justify-between text-slate-500">
                <span className="text-[11px] font-semibold uppercase tracking-wider">On-Time Punctuality</span>
                <div className="p-1.5 rounded-lg bg-indigo-50"><ShieldCheck className="h-4 w-4 text-indigo-600" /></div>
              </div>
              <p className="text-2xl font-bold text-indigo-700 mt-1.5 tabular-nums">
                {companyStats.punctuality_rate || 0}%
              </p>
              <p className="text-xs text-slate-500 mt-1">
                Late: <strong className="text-slate-700">{companyStats.late_count || 0}</strong> · Short: <strong className="text-slate-700">{companyStats.short_hours_count || 0}</strong>
              </p>
            </Card>
          </div>

          {/* ── COMPANY TIME ALLOCATION BREAKDOWN BAR ── */}
          <Card className="p-5 bg-white border border-slate-200 shadow-sm rounded-2xl space-y-3.5">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <PieChart className="h-4 w-4 text-teal-600" />
                <h3 className="text-sm font-bold text-slate-900">
                  Company-Wide Time Allocation Breakdown ({data?.date_range_label})
                </h3>
              </div>
              <span className="text-xs text-slate-500 font-mono bg-slate-50 px-2.5 py-1 rounded-lg border border-slate-200">
                Total Logged: <strong className="text-slate-800">{companyStats.total_logged_minutes?.toLocaleString() || 0} mins</strong>
              </span>
            </div>

            <div className="h-3 w-full rounded-full bg-slate-100 overflow-hidden flex">
              {companyStats.working_percentage > 0 && (
                <div
                  style={{ width: `${companyStats.working_percentage}%` }}
                  className="bg-emerald-500 h-full transition-all"
                  title={`Desk Work: ${companyStats.working_percentage}% (${companyStats.working_hours}h)`}
                />
              )}
              {companyStats.meeting_percentage > 0 && (
                <div
                  style={{ width: `${companyStats.meeting_percentage}%` }}
                  className="bg-blue-500 h-full transition-all"
                  title={`Meetings: ${companyStats.meeting_percentage}% (${companyStats.meeting_hours}h)`}
                />
              )}
              {companyStats.discussion_percentage > 0 && (
                <div
                  style={{ width: `${companyStats.discussion_percentage}%` }}
                  className="bg-indigo-500 h-full transition-all"
                  title={`Discussions: ${companyStats.discussion_percentage}% (${companyStats.discussion_hours}h)`}
                />
              )}
              {companyStats.client_call_percentage > 0 && (
                <div
                  style={{ width: `${companyStats.client_call_percentage}%` }}
                  className="bg-amber-400 h-full transition-all"
                  title={`Client Calls: ${companyStats.client_call_percentage}% (${companyStats.client_call_hours}h)`}
                />
              )}
              {companyStats.break_percentage > 0 && (
                <div
                  style={{ width: `${companyStats.break_percentage}%` }}
                  className="bg-orange-400 h-full transition-all"
                  title={`Breaks: ${companyStats.break_percentage}% (${companyStats.break_hours}h)`}
                />
              )}
              {companyStats.training_percentage > 0 && (
                <div
                  style={{ width: `${companyStats.training_percentage}%` }}
                  className="bg-cyan-500 h-full transition-all"
                  title={`Training: ${companyStats.training_percentage}% (${companyStats.training_hours}h)`}
                />
              )}
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5 pt-1">
              {[
                { label: 'Desk Work', hours: companyStats.working_hours || 0, pct: companyStats.working_percentage || 0, dot: 'bg-emerald-500', icon: Briefcase },
                { label: 'Meetings', hours: companyStats.meeting_hours || 0, pct: companyStats.meeting_percentage || 0, dot: 'bg-blue-500', icon: Users },
                { label: 'Discussions', hours: companyStats.discussion_hours || 0, pct: companyStats.discussion_percentage || 0, dot: 'bg-indigo-500', icon: MessageSquare },
                { label: 'Client Calls', hours: companyStats.client_call_hours || 0, pct: companyStats.client_call_percentage || 0, dot: 'bg-amber-400', icon: PhoneCall },
                { label: 'Breaks / Lunch', hours: companyStats.break_hours || 0, pct: companyStats.break_percentage || 0, dot: 'bg-orange-400', icon: Coffee },
              ].map((seg) => {
                const SegIcon = seg.icon;
                return (
                  <div key={seg.label} className="flex items-center justify-between px-3 py-2 rounded-xl bg-slate-50 border border-slate-200/70 text-xs">
                    <span className="flex items-center gap-1.5 text-slate-600 font-medium">
                      <span className={`w-2 h-2 rounded-full ${seg.dot}`} />
                      <SegIcon className="h-3.5 w-3.5 text-slate-400" />
                      {seg.label}
                    </span>
                    <span className="font-mono font-semibold text-slate-800">
                      {seg.hours}h <span className="text-slate-400 font-normal">({seg.pct}%)</span>
                    </span>
                  </div>
                );
              })}
              {(companyStats.training_hours > 0 || companyStats.training_percentage > 0) && (
                <div className="flex items-center justify-between px-3 py-2 rounded-xl bg-slate-50 border border-slate-200/70 text-xs">
                  <span className="flex items-center gap-1.5 text-slate-600 font-medium">
                    <span className="w-2 h-2 rounded-full bg-cyan-500" />
                    <GraduationCap className="h-3.5 w-3.5 text-slate-400" />
                    Training
                  </span>
                  <span className="font-mono font-semibold text-slate-800">
                    {companyStats.training_hours || 0}h <span className="text-slate-400 font-normal">({companyStats.training_percentage || 0}%)</span>
                  </span>
                </div>
              )}
            </div>
          </Card>

          {/* ── DEPARTMENT COMPARATIVE BENCHMARKING & LEADERBOARD ── */}
          {deptComparison.ranked_departments?.length > 0 && (
            <Card className="p-5 md:p-6 bg-white border border-slate-200 shadow-sm rounded-2xl space-y-5" data-testid="department-comparison-card">
              <div className="flex items-start justify-between flex-wrap gap-3 pb-4 border-b border-slate-100">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-xl bg-amber-50 border border-amber-200 flex items-center justify-center text-amber-600 flex-shrink-0">
                    <Trophy className="h-5 w-5" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <h3 className="text-base font-bold text-slate-900">
                        Department Comparative Benchmarking & Ranking
                      </h3>
                      <Badge className="bg-amber-50 text-amber-800 border border-amber-200 text-[11px] font-semibold">
                        Relative Ranking
                      </Badge>
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Comparative performance evaluation showing which teams are leading and why
                    </p>
                  </div>
                </div>

                <Badge variant="outline" className="text-xs border-slate-200 bg-slate-50 text-slate-700 font-mono">
                  {deptComparison.ranked_departments.length} {deptComparison.ranked_departments.length === 1 ? 'Department' : 'Departments'} Benchmarked
                </Badge>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
                {/* #1 Top Performing Department Spotlight */}
                {deptComparison.top_performer && (
                  <div className="lg:col-span-1 bg-gradient-to-br from-emerald-50 via-teal-50/40 to-white p-5 rounded-xl border border-emerald-200 flex flex-col justify-between gap-4">
                    <div className="space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[11px] uppercase font-bold text-emerald-700 tracking-wider flex items-center gap-1.5">
                          <Trophy className="h-3.5 w-3.5 text-amber-500" /> Organization Leader
                        </span>
                        <Badge className="bg-amber-100 text-amber-900 border border-amber-300 text-[11px] font-bold">
                          #1 Rank
                        </Badge>
                      </div>

                      <div>
                        <h4 className="text-xl font-bold text-slate-900">
                          {formatDeptName(deptComparison.top_performer.department_name)}
                        </h4>
                        <div className="flex items-center gap-2 mt-1.5">
                          <span className="text-2xl font-bold font-mono text-emerald-700">
                            {deptComparison.top_performer.score}/100
                          </span>
                          <Badge className="bg-emerald-100 text-emerald-800 border border-emerald-300 text-[11px] font-semibold">
                            Peak Efficiency
                          </Badge>
                        </div>
                      </div>

                      <p className="text-xs text-slate-600 leading-relaxed">
                        {cleanMarkdown(deptComparison.top_performer.why_leading)}
                      </p>
                    </div>

                    <div className="pt-3 border-t border-emerald-200/80 grid grid-cols-3 gap-2 text-center">
                      <div className="bg-white p-2 rounded-lg border border-emerald-100">
                        <span className="text-[10px] text-slate-400 block uppercase font-medium">Focus</span>
                        <span className="text-sm font-bold font-mono text-emerald-700">{deptComparison.top_performer.working_percentage}%</span>
                      </div>
                      <div className="bg-white p-2 rounded-lg border border-emerald-100">
                        <span className="text-[10px] text-slate-400 block uppercase font-medium">Meetings</span>
                        <span className="text-sm font-bold font-mono text-sky-700">{deptComparison.top_performer.meeting_percentage}%</span>
                      </div>
                      <div className="bg-white p-2 rounded-lg border border-emerald-100">
                        <span className="text-[10px] text-slate-400 block uppercase font-medium">On-Time</span>
                        <span className="text-sm font-bold font-mono text-amber-700">{deptComparison.top_performer.punctuality_rate}%</span>
                      </div>
                    </div>
                  </div>
                )}

                {/* 4 Comparative Standout Cards */}
                <div className="lg:col-span-2 grid grid-cols-1 sm:grid-cols-2 gap-3.5">
                  {deptComparison.most_focused_dept && (
                    <div className="bg-slate-50/70 p-4 rounded-xl border border-slate-200 flex flex-col justify-between gap-2">
                      <div className="space-y-1">
                        <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-700 flex items-center gap-1.5">
                          <Zap className="h-3.5 w-3.5" /> Highest Deep-Focus Time
                        </span>
                        <p className="text-sm font-bold text-slate-900">
                          {formatDeptName(deptComparison.most_focused_dept.department_name)}
                        </p>
                      </div>
                      <div>
                        <p className="text-2xl font-bold font-mono text-emerald-600">
                          {deptComparison.most_focused_dept.working_percentage}%
                        </p>
                        <p className="text-xs text-slate-500 mt-0.5">
                          Leads company in uninterrupted desk execution
                        </p>
                      </div>
                    </div>
                  )}

                  {deptComparison.most_punctual_dept && (
                    <div className="bg-slate-50/70 p-4 rounded-xl border border-slate-200 flex flex-col justify-between gap-2">
                      <div className="space-y-1">
                        <span className="text-[11px] font-bold uppercase tracking-wider text-sky-700 flex items-center gap-1.5">
                          <Clock className="h-3.5 w-3.5" /> Best Shift Punctuality
                        </span>
                        <p className="text-sm font-bold text-slate-900">
                          {formatDeptName(deptComparison.most_punctual_dept.department_name)}
                        </p>
                      </div>
                      <div>
                        <p className="text-2xl font-bold font-mono text-sky-600">
                          {deptComparison.most_punctual_dept.punctuality_rate}%
                        </p>
                        <p className="text-xs text-slate-500 mt-0.5">
                          Lowest late arrivals and shift start discipline
                        </p>
                      </div>
                    </div>
                  )}

                  {deptComparison.most_meeting_heavy_dept && (
                    <div className="bg-slate-50/70 p-4 rounded-xl border border-slate-200 flex flex-col justify-between gap-2">
                      <div className="space-y-1">
                        <span className="text-[11px] font-bold uppercase tracking-wider text-indigo-700 flex items-center gap-1.5">
                          <Users className="h-3.5 w-3.5" /> Heaviest Meeting Load
                        </span>
                        <p className="text-sm font-bold text-slate-900">
                          {formatDeptName(deptComparison.most_meeting_heavy_dept.department_name)}
                        </p>
                      </div>
                      <div>
                        <p className="text-2xl font-bold font-mono text-indigo-600">
                          {deptComparison.most_meeting_heavy_dept.meeting_percentage}%
                        </p>
                        <p className="text-xs text-slate-500 mt-0.5">
                          Highest collaborative overhead across company
                        </p>
                      </div>
                    </div>
                  )}

                  {deptComparison.opportunity_dept ? (
                    <div className="bg-amber-50/60 p-4 rounded-xl border border-amber-200 flex flex-col justify-between gap-2">
                      <div className="space-y-1">
                        <span className="text-[11px] font-bold uppercase tracking-wider text-amber-700 flex items-center gap-1.5">
                          <TrendingUp className="h-3.5 w-3.5" /> Largest Optimization Gap
                        </span>
                        <p className="text-sm font-bold text-slate-900">
                          {formatDeptName(deptComparison.opportunity_dept.department_name)}
                        </p>
                      </div>
                      <div>
                        <p className="text-2xl font-bold font-mono text-amber-600">
                          {deptComparison.opportunity_dept.score}/100
                        </p>
                        <p className="text-xs text-slate-600 line-clamp-2 mt-0.5" title={deptComparison.opportunity_dept.why_lagging}>
                          {cleanMarkdown(deptComparison.opportunity_dept.why_lagging)}
                        </p>
                      </div>
                    </div>
                  ) : (
                    <div className="bg-emerald-50/60 p-4 rounded-xl border border-emerald-200 flex flex-col justify-between gap-2">
                      <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-700 flex items-center gap-1.5">
                        <CheckCircle2 className="h-3.5 w-3.5" /> Cross-Department Balance
                      </span>
                      <div>
                        <p className="text-sm font-bold text-slate-900">All departments performing on-par</p>
                        <p className="text-xs text-slate-500 mt-0.5">No critically lagging department detected</p>
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {/* Comparative Narrative */}
              <div className="bg-slate-50 p-4 rounded-xl border border-slate-200/80 space-y-2.5">
                <p className="text-xs md:text-[13px] text-slate-700 leading-relaxed">
                  {cleanMarkdown(deptComparison.comparative_summary)}
                </p>

                {deptComparison.cross_department_learnings?.length > 0 && (
                  <div className="pt-2.5 border-t border-slate-200/80">
                    <span className="text-[11px] font-bold text-slate-700 uppercase tracking-wider flex items-center gap-1.5 mb-2">
                      <Lightbulb className="h-3.5 w-3.5 text-amber-500" />
                      Cross-Department Takeaways
                    </span>
                    <ul className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs text-slate-600">
                      {deptComparison.cross_department_learnings.map((learning, lIdx) => (
                        <li key={lIdx} className="bg-white p-2.5 rounded-lg border border-slate-200 flex items-start gap-2">
                          <span className="text-teal-600 font-bold">•</span>
                          <span>{cleanMarkdown(learning)}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            </Card>
          )}

          {/* ── DEPARTMENT-WISE BREAKDOWN & STATS ── */}
          <Card className="bg-white border border-slate-200 shadow-sm rounded-2xl overflow-hidden" data-testid="department-stats-card">
            <div className="p-4 md:p-5 border-b border-slate-100 flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <Layers className="h-4 w-4 text-teal-600" />
                <h3 className="font-bold text-sm text-slate-900">
                  Department-Wise Workforce Stats & AI Insights ({deptStats.length} {deptStats.length === 1 ? 'Department' : 'Departments'})
                </h3>
              </div>
              <span className="text-xs text-slate-500">
                Appreciation when on-target · Actionable suggestions when optimization is needed
              </span>
            </div>

            {deptStats.length === 0 ? (
              <div className="p-10 text-center text-slate-400">
                <p className="text-sm">No department attendance records found for this period.</p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left" data-testid="department-stats-table">
                  <thead className="bg-slate-50 text-slate-600 uppercase tracking-wider text-[11px] border-b border-slate-200">
                    <tr>
                      <th className="py-3 px-3">Rank</th>
                      <th className="py-3 px-4">Department</th>
                      <th className="py-3 px-3">Headcount</th>
                      <th className="py-3 px-3">Total Work</th>
                      <th className="py-3 px-3">Time Allocation</th>
                      <th className="py-3 px-3">vs Company Avg</th>
                      <th className="py-3 px-3">Punctuality</th>
                      <th className="py-3 px-3">Performance</th>
                      <th className="py-3 px-4">Department AI Evaluation</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-slate-700">
                    {deptStats.map((dept) => {
                      const borderCls = DEPT_COLORS[dept.department] || 'border-l-slate-300';
                      const comp = dept.comparison || {};
                      const rateBadge = {
                        good: 'bg-emerald-600 text-white border-emerald-700',
                        fair: 'bg-sky-600 text-white border-sky-700',
                        needs_improvement: 'bg-amber-600 text-white border-amber-700',
                      }[dept.performance_rate] || 'bg-rose-600 text-white border-rose-700';

                      const rateLabel = {
                        good: `Good (${dept.score})`,
                        fair: `Fair (${dept.score})`,
                        needs_improvement: `Needs Adj (${dept.score})`,
                      }[dept.performance_rate] || `Poor (${dept.score})`;

                      return (
                        <tr key={dept.department} className={`hover:bg-slate-50/70 transition-colors border-l-4 ${borderCls}`}>
                          <td className="py-3.5 px-3">
                            <span className="font-bold text-xs px-2 py-1 rounded-md bg-slate-100 text-slate-800">
                              #{dept.rank || '-'}
                            </span>
                          </td>

                          <td className="py-3.5 px-4">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <p className="font-bold text-slate-900 text-xs">
                                {formatDeptName(dept.department_name || dept.department)}
                              </p>
                              {dept.is_top_performer && (
                                <Badge className="bg-amber-100 text-amber-800 border border-amber-300 text-[10px] font-bold px-1.5 py-0 gap-1">
                                  <Trophy className="h-2.5 w-2.5 text-amber-600" /> Leader
                                </Badge>
                              )}
                            </div>
                            <p className="text-[11px] text-slate-400 font-mono">
                              {dept.active_employees} active in period
                            </p>
                          </td>

                          <td className="py-3.5 px-3">
                            <span className="font-mono font-semibold text-slate-800 text-xs">{dept.headcount}</span>
                            <span className="text-[11px] text-slate-400 ml-1">staff</span>
                          </td>

                          <td className="py-3.5 px-3">
                            <p className="font-bold text-slate-900 font-mono text-xs">{dept.total_hours}h</p>
                            <p className="text-[11px] text-slate-500 font-mono">{dept.productive_hours}h prod</p>
                          </td>

                          <td className="py-3.5 px-3 min-w-[170px]">
                            <div className="space-y-1.5">
                              <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden flex">
                                {dept.working_percentage > 0 && <div style={{ width: `${dept.working_percentage}%` }} className="bg-emerald-500 h-full" title={`Desk: ${dept.working_percentage}%`} />}
                                {dept.meeting_percentage > 0 && <div style={{ width: `${dept.meeting_percentage}%` }} className="bg-blue-500 h-full" title={`Meeting: ${dept.meeting_percentage}%`} />}
                                {dept.discussion_percentage > 0 && <div style={{ width: `${dept.discussion_percentage}%` }} className="bg-indigo-500 h-full" title={`Discussion: ${dept.discussion_percentage}%`} />}
                                {dept.break_percentage > 0 && <div style={{ width: `${dept.break_percentage}%` }} className="bg-amber-400 h-full" title={`Breaks: ${dept.break_percentage}%`} />}
                              </div>
                              <div className="flex items-center gap-2 text-[11px] font-mono text-slate-500 flex-wrap">
                                <span>Desk {dept.working_percentage}%</span>
                                <span>·</span>
                                <span>Meet {dept.meeting_percentage}%</span>
                                <span>·</span>
                                <span>Break {dept.break_percentage}%</span>
                              </div>
                            </div>
                          </td>

                          <td className="py-3.5 px-3 whitespace-nowrap">
                            <div className="space-y-0.5">
                              <span className={`text-[11px] font-semibold px-2 py-0.5 rounded inline-block ${
                                comp.verdict_badge === 'emerald' ? 'bg-emerald-100 text-emerald-800' :
                                comp.verdict_badge === 'blue' ? 'bg-blue-100 text-blue-800' :
                                'bg-amber-100 text-amber-800'
                              }`}>
                                {comp.focus_diff_str || `${dept.working_percentage}% focus`}
                              </span>
                              <p className="text-[10px] text-slate-400">{comp.verdict || 'Tracked'}</p>
                            </div>
                          </td>

                          <td className="py-3.5 px-3">
                            <span className="font-mono font-semibold text-slate-800 text-xs">{dept.punctuality_rate}%</span>
                            {dept.late_count > 0 && (
                              <p className="text-[10px] text-amber-700">{dept.late_count} late</p>
                            )}
                          </td>

                          <td className="py-3.5 px-3">
                            <Badge className={`text-[11px] font-semibold px-2 py-0.5 border ${rateBadge}`}>
                              {rateLabel}
                            </Badge>
                          </td>

                          <td className="py-3.5 px-4 min-w-[280px]">
                            {dept.is_appreciated ? (
                              <div className="p-2.5 rounded-lg bg-emerald-50/80 border border-emerald-200 text-emerald-900 flex items-start gap-2">
                                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 mt-0.5 flex-shrink-0" />
                                <span className="text-xs leading-snug font-medium">
                                  {cleanMarkdown(dept.appreciation)}
                                </span>
                              </div>
                            ) : dept.show_suggestions && dept.suggestions?.length > 0 ? (
                              <div className="p-2.5 rounded-lg bg-amber-50/80 border border-amber-200 text-amber-900 space-y-1">
                                <p className="text-[10px] font-bold uppercase tracking-wider text-amber-900 flex items-center gap-1">
                                  <Sparkles className="h-3 w-3 text-amber-600" />
                                  AI Department Suggestion
                                </p>
                                <ul className="space-y-0.5 text-xs leading-snug">
                                  {dept.suggestions.map((sug, sIdx) => (
                                    <li key={sIdx} className="flex items-start gap-1.5">
                                      <span className="text-amber-600 font-bold">•</span>
                                      <span>{cleanMarkdown(sug)}</span>
                                    </li>
                                  ))}
                                </ul>
                              </div>
                            ) : (
                              <span className="text-xs text-slate-400 italic">No notes</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {/* ── DAILY TIMELINE TRENDS ── */}
          {dailyTrends.length > 0 && (
            <Card className="p-5 bg-white border border-slate-200 shadow-sm rounded-2xl space-y-3.5">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div className="flex items-center gap-2">
                  <BarChart3 className="h-4 w-4 text-teal-600" />
                  <h3 className="text-sm font-bold text-slate-900">
                    Timeline Progression & Daily Work Volume ({dailyTrends.length} Days)
                  </h3>
                </div>
                <span className="text-xs text-slate-500 font-mono">
                  Desk vs Meeting hours per day
                </span>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 md:grid-cols-7 gap-2.5 pt-1">
                {dailyTrends.map((d) => (
                  <div key={d.date} className="p-3 rounded-xl border border-slate-200 bg-slate-50/70 text-center space-y-1.5">
                    <p className="text-[11px] font-semibold text-slate-700">{d.day_label}</p>
                    <p className="text-base font-bold text-slate-900 font-mono">{d.total_hours}h</p>
                    <div className="flex items-center justify-center gap-1.5 text-[11px] font-mono text-slate-500">
                      <span className="text-emerald-700 font-medium">{d.working_hours}h desk</span>
                      <span>·</span>
                      <span className="text-sky-700 font-medium">{d.meeting_hours}h meet</span>
                    </div>
                    <div className="pt-1 border-t border-slate-200/80 text-[10px] text-slate-500">
                      <span>{d.punctuality_rate}% on-time</span>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </>
      )}
    </div>
  );

  if (!standalone) return content;

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="bg-white border-b border-slate-200 sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-4 md:px-6 py-3 flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-3">
            <Button variant="ghost" size="sm" onClick={() => navigate('/admin/employees?tab=emp-dashboard')} data-testid="workforce-report-back">
              <ArrowLeft className="h-4 w-4 mr-1.5" /> Workforce Dashboard
            </Button>
            <div className="h-4 w-px bg-slate-200 hidden sm:block" />
            <span className="text-sm font-semibold text-slate-700 hidden sm:inline">Company Workforce Report</span>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => navigate('/admin/hr/analytics')}>
              HR Analytics
            </Button>
            <Button variant="outline" size="sm" onClick={() => navigate('/admin/hr/settings')}>
              Attendance Rules
            </Button>
            <Button variant="outline" size="sm" onClick={() => navigate('/admin')}>
              Admin CRM
            </Button>
          </div>
        </div>
      </header>
      <main className="max-w-7xl mx-auto px-4 md:px-6 py-6">
        {content}
      </main>
    </div>
  );
}
