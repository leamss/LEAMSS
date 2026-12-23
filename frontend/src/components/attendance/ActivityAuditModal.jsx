import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  Clock, Calendar, User, Shield, CheckCircle2, AlertTriangle,
  RotateCcw, Sparkles, X, Globe, History, Check, ArrowRight,
  TrendingUp, MessageSquare, Users, Coffee, Utensils, Laptop,
  PhoneCall, BookOpen, Loader2, Award, LogIn, LogOut
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const ACTIVITY_ICONS = {
  working: Laptop,
  meeting: Users,
  discussion: MessageSquare,
  client_call: PhoneCall,
  break: Coffee,
  long_break: Utensils,
  training: BookOpen,
  personal_work: User,
  other: Clock,
  login: LogIn,
  logout: LogOut,
  punched_out: Clock,
};

const ACTIVITY_COLORS = {
  working: 'bg-emerald-50 text-emerald-800 border-emerald-300',
  meeting: 'bg-blue-50 text-blue-800 border-blue-300',
  discussion: 'bg-indigo-50 text-indigo-800 border-indigo-300',
  client_call: 'bg-amber-50 text-amber-800 border-amber-300',
  break: 'bg-slate-100 text-slate-700 border-slate-300',
  long_break: 'bg-orange-50 text-orange-800 border-orange-300',
  training: 'bg-cyan-50 text-cyan-800 border-cyan-300',
  personal_work: 'bg-rose-50 text-rose-800 border-rose-300',
  other: 'bg-purple-50 text-purple-800 border-purple-300',
  login: 'bg-sky-50 text-sky-800 border-sky-300',
  logout: 'bg-slate-100 text-slate-700 border-slate-300',
  punched_out: 'bg-slate-100 text-slate-500 border-slate-200',
};

export default function ActivityAuditModal({
  isOpen,
  onClose,
  userId,
  userName,
  employeeId,
  department,
  initialDate,
  readOnly = false,
}) {
  const [targetDate, setTargetDate] = useState(initialDate || new Date().toISOString().slice(0, 10));
  const [auditLogs, setAuditLogs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [aiInsights, setAiInsights] = useState(null);
  const [generatingAi, setGeneratingAi] = useState(false);
  const [activeTab, setActiveTab] = useState('audit_logs'); // 'audit_logs' | 'ai_insights'

  const fetchAuditLogs = useCallback(async () => {
    if (!isOpen) return;
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const params = new URLSearchParams();
      if (targetDate) params.append('target_date', targetDate);
      if (userId) params.append('user_id', userId);

      const r = await axios.get(`${API}/attendance/activity/audit-logs?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setAuditLogs(r.data?.logs || []);
    } catch (e) {
      toast.error('Failed to load activity audit records');
    } finally {
      setLoading(false);
    }
  }, [isOpen, targetDate, userId]);

  const fetchAiInsights = useCallback(async (forceRefresh = false) => {
    if (!isOpen) return;
    setGeneratingAi(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/attendance/activity/ai-insights`,
        { user_id: userId, date: targetDate },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      setAiInsights(r.data?.insights || null);
      if (forceRefresh) {
        toast.success('✨ AI Efficiency insights updated!');
      }
    } catch (e) {
      if (forceRefresh) {
        toast.error(e.response?.data?.detail || 'Failed to generate AI insights');
      }
    } finally {
      setGeneratingAi(false);
    }
  }, [isOpen, targetDate, userId]);

  useEffect(() => {
    if (isOpen) {
      fetchAuditLogs();
      fetchAiInsights(false);
    }
  }, [isOpen, fetchAuditLogs, fetchAiInsights]);

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs animate-in fade-in duration-150">
      <Card className="w-full max-w-4xl max-h-[90vh] bg-white shadow-2xl rounded-2xl flex flex-col overflow-hidden border-slate-200">
        {/* Header */}
        <div className="px-6 py-4.5 bg-gradient-to-r from-slate-900 via-slate-800 to-slate-900 text-white flex items-center justify-between border-b border-slate-700">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-emerald-500/20 border border-emerald-400/30 flex items-center justify-center text-emerald-400">
              <History className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold text-white tracking-tight">
                  Activity Audit & AI Efficiency Advisor
                </h2>
                <Badge className="bg-emerald-500/20 text-emerald-300 border border-emerald-400/30 text-[10px]">
                  Real-time Log
                </Badge>
              </div>
              <p className="text-xs text-slate-300 mt-0.5">
                {userName || 'Employee'} {employeeId ? `(${employeeId})` : ''} · <span className="uppercase">{department || 'General'}</span>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1.5 bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700">
              <Calendar className="h-3.5 w-3.5 text-slate-400" />
              <input
                type="date"
                value={targetDate}
                onChange={(e) => setTargetDate(e.target.value)}
                className="bg-transparent text-xs text-white outline-none"
              />
            </div>
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition-colors"
            >
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Tab Switcher */}
        <div className="px-6 py-2.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant={activeTab === 'audit_logs' ? 'default' : 'ghost'}
              onClick={() => setActiveTab('audit_logs')}
              className={`h-8 text-xs font-semibold ${activeTab === 'audit_logs' ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-200'}`}
            >
              <History className="h-3.5 w-3.5 mr-1.5" /> Activity Audit Trail ({auditLogs.length})
            </Button>
            <Button
              size="sm"
              variant={activeTab === 'ai_insights' ? 'default' : 'ghost'}
              onClick={() => setActiveTab('ai_insights')}
              className={`h-8 text-xs font-semibold ${activeTab === 'ai_insights' ? 'bg-emerald-600 text-white' : 'text-slate-600 hover:bg-slate-200'}`}
            >
              <Sparkles className="h-3.5 w-3.5 mr-1.5" /> AI Efficiency Advisor
              {aiInsights && (
                <span className="ml-1 px-1.5 py-0.2 rounded-full bg-white/20 text-[10px] font-bold">
                  {aiInsights.score}/100
                </span>
              )}
            </Button>
          </div>

          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              fetchAuditLogs();
              fetchAiInsights(true);
            }}
            disabled={loading || generatingAi}
            className="h-8 text-xs bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
          >
            <RotateCcw className={`h-3 w-3 mr-1 ${(loading || generatingAi) ? 'animate-spin text-emerald-600' : ''}`} />
            Refresh
          </Button>
        </div>

        {/* Body Content */}
        <div className="p-6 overflow-y-auto space-y-4 flex-1">
          {/* ── TAB 1: AUDIT LOGS ── */}
          {activeTab === 'audit_logs' && (
            <>
              {loading ? (
                <div className="p-12 flex flex-col items-center justify-center text-slate-400 space-y-2">
                  <Loader2 className="h-6 w-6 animate-spin text-emerald-600" />
                  <p className="text-xs">Fetching exact activity timestamps & audit records...</p>
                </div>
              ) : auditLogs.length === 0 ? (
                <div className="p-10 text-center text-slate-400 border-2 border-dashed border-slate-200 rounded-xl">
                  <Clock className="h-8 w-8 mx-auto text-slate-300 mb-2" />
                  <p className="text-sm font-semibold text-slate-700">No activity logs recorded for {targetDate}</p>
                  <p className="text-xs text-slate-400 mt-1">
                    Activity changes (meetings, breaks, discussions) made after punching in will appear here with exact timestamps.
                  </p>
                </div>
              ) : (
                <div className="space-y-3">
                  {/* Quick Activity Totals Bar */}
                  {(() => {
                    const totals = auditLogs.reduce((acc, l) => {
                      if (l.previous_activity && l.previous_duration_minutes) {
                        acc[l.previous_activity] = (acc[l.previous_activity] || 0) + l.previous_duration_minutes;
                      }
                      return acc;
                    }, {});

                    const fmt = (m) => {
                      if (!m) return '0m';
                      const h = Math.floor(m / 60);
                      const rem = m % 60;
                      return h > 0 ? `${h}h ${rem}m` : `${rem}m`;
                    };

                    const totalMins = Object.values(totals).reduce((a, b) => a + b, 0);
                    const loginCount = auditLogs.filter((l) => l.action === 'login').length;
                    const logoutCount = auditLogs.filter((l) => l.action === 'logout').length;

                    return (
                      <div className="flex items-center gap-2 flex-wrap bg-slate-50 p-2.5 rounded-xl border border-slate-200/80 text-xs">
                        <span className="font-bold text-slate-700">Audit Totals:</span>
                        {loginCount > 0 && (
                          <Badge variant="outline" className="bg-sky-50 text-sky-800 border-sky-300 font-mono">
                            🔑 Logins: {loginCount}
                          </Badge>
                        )}
                        {logoutCount > 0 && (
                          <Badge variant="outline" className="bg-slate-100 text-slate-700 border-slate-300 font-mono">
                            🚪 Logouts: {logoutCount}
                          </Badge>
                        )}
                        {totals.working > 0 && (
                          <Badge variant="outline" className="bg-emerald-50 text-emerald-800 border-emerald-300 font-mono">
                            💼 Desk: {fmt(totals.working)}
                          </Badge>
                        )}
                        {totals.meeting > 0 && (
                          <Badge variant="outline" className="bg-blue-50 text-blue-800 border-blue-300 font-mono">
                            👥 Meeting: {fmt(totals.meeting)}
                          </Badge>
                        )}
                        {totals.discussion > 0 && (
                          <Badge variant="outline" className="bg-indigo-50 text-indigo-800 border-indigo-300 font-mono">
                            💬 Discussion: {fmt(totals.discussion)}
                          </Badge>
                        )}
                        {totals.break > 0 && (
                          <Badge variant="outline" className="bg-slate-100 text-slate-700 border-slate-300 font-mono">
                            ☕ Short Break: {fmt(totals.break)}
                          </Badge>
                        )}
                        {totals.long_break > 0 && (
                          <Badge variant="outline" className="bg-orange-50 text-orange-800 border-orange-300 font-mono">
                            🍽️ Lunch: {fmt(totals.long_break)}
                          </Badge>
                        )}
                        {totals.client_call > 0 && (
                          <Badge variant="outline" className="bg-amber-50 text-amber-800 border-amber-300 font-mono">
                            📞 Calls: {fmt(totals.client_call)}
                          </Badge>
                        )}
                        {totals.personal_work > 0 && (
                          <Badge variant="outline" className="bg-rose-50 text-rose-800 border-rose-300 font-mono">
                            👤 Personal Work: {fmt(totals.personal_work)}
                          </Badge>
                        )}
                        {totalMins > 0 && (
                          <span className="text-[11px] text-slate-500 font-mono ml-auto">
                            Total Tracked: <strong>{fmt(totalMins)}</strong>
                          </span>
                        )}
                      </div>
                    );
                  })()}

                  <div className="overflow-x-auto border border-slate-200 rounded-xl shadow-xs">
                    <table className="w-full text-xs text-left">
                      <thead className="bg-slate-50 text-slate-600 uppercase tracking-wider text-[11px] border-b border-slate-200">
                        <tr>
                          <th className="py-2.5 px-3">Date & Time</th>
                          <th className="py-2.5 px-3">Action</th>
                          <th className="py-2.5 px-3">Previous Status</th>
                          <th className="py-2.5 px-3">New Status</th>
                          <th className="py-2.5 px-3">Duration</th>
                          <th className="py-2.5 px-3">Notes</th>
                          <th className="py-2.5 px-3">Source & IP</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 text-slate-700">
                        {auditLogs.map((log) => {
                          const Icon = ACTIVITY_ICONS[log.new_activity] || Clock;
                          const colorCls = ACTIVITY_COLORS[log.new_activity] || 'bg-slate-100 text-slate-700';

                          return (
                            <tr key={log.id} className="hover:bg-slate-50/80 transition-colors">
                              <td className="py-2.5 px-3 whitespace-nowrap">
                                <p className="font-bold text-slate-900 font-mono text-xs">
                                  {log.readable_time || log.timestamp?.slice(11, 16)}
                                </p>
                                <p className="text-[10px] text-slate-400">
                                  {log.date}
                                </p>
                              </td>

                              <td className="py-2.5 px-3 whitespace-nowrap">
                                <Badge variant="outline" className="text-[10px] uppercase font-semibold">
                                  {log.action === 'punch_in'
                                    ? '🟢 Punch In'
                                    : log.action === 'punch_out'
                                    ? '🔴 Punch Out'
                                    : log.action === 'auto_punch_out'
                                    ? '⏰ Auto Punch Out'
                                    : log.action === 'login'
                                    ? '🔑 Login'
                                    : log.action === 'logout'
                                    ? '🚪 Logout'
                                    : '🔄 Status Switch'}
                                </Badge>
                              </td>

                              <td className="py-2.5 px-3">
                                {log.previous_activity ? (
                                  <span className="text-[11px] text-slate-500 font-medium">
                                    {log.previous_activity_label || log.previous_activity}
                                  </span>
                                ) : (
                                  <span className="text-slate-300 italic">—</span>
                                )}
                              </td>

                              <td className="py-2.5 px-3 whitespace-nowrap">
                                <Badge className={`text-[11px] font-semibold flex items-center gap-1 w-fit border ${colorCls}`}>
                                  <Icon className="h-3 w-3" />
                                  {log.new_activity_label || log.new_activity}
                                </Badge>
                              </td>

                              <td className="py-2.5 px-3 font-mono font-medium">
                                {log.previous_duration_str || (log.previous_duration_minutes ? `${log.previous_duration_minutes}m` : '—')}
                              </td>

                              <td className="py-2.5 px-3 max-w-[200px] truncate text-slate-600">
                                {log.notes || <span className="text-slate-300 italic">No notes</span>}
                              </td>

                              <td className="py-2.5 px-3 text-[11px] font-mono text-slate-500 whitespace-nowrap">
                                {log.ip_address || '—'}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          )}

          {/* ── TAB 2: AI EFFICIENCY ADVISOR ── */}
          {activeTab === 'ai_insights' && (
            <div className="space-y-4">
              {generatingAi ? (
                <div className="p-12 flex flex-col items-center justify-center text-slate-400 space-y-3">
                  <Sparkles className="h-8 w-8 animate-pulse text-emerald-600" />
                  <p className="text-sm font-semibold text-slate-700">Analyzing time distribution & work patterns...</p>
                  <p className="text-xs text-slate-400">Evaluating focus time, meetings ratio, and break intervals</p>
                </div>
              ) : aiInsights ? (
                <div className="space-y-4">
                  {/* Headline Banner */}
                  <Card className={`p-5 border-l-4 ${aiInsights.is_good ? 'border-l-emerald-500 bg-gradient-to-r from-emerald-50/60 to-white' : 'border-l-amber-500 bg-gradient-to-r from-amber-50/60 to-white'}`}>
                    <div className="flex items-start justify-between flex-wrap gap-3">
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          {aiInsights.performance_rate ? (
                            <Badge className={`font-bold text-xs px-2.5 py-0.5 border ${
                              aiInsights.performance_rate === 'good' ? 'bg-emerald-600 text-white border-emerald-700' :
                              aiInsights.performance_rate === 'fair' ? 'bg-sky-600 text-white border-sky-700' :
                              aiInsights.performance_rate === 'needs_improvement' ? 'bg-amber-600 text-white border-amber-700' :
                              'bg-rose-600 text-white border-rose-700'
                            }`}>
                              {aiInsights.performance_rate === 'good' ? `🌟 Performance Rate: Good (${aiInsights.score}/100)` :
                               aiInsights.performance_rate === 'fair' ? `⚖️ Performance Rate: Fair (${aiInsights.score}/100)` :
                               aiInsights.performance_rate === 'needs_improvement' ? `⚠️ Performance Rate: Needs Improvement (${aiInsights.score}/100)` :
                               `🚨 Performance Rate: Poor (${aiInsights.score}/100)`}
                            </Badge>
                          ) : (
                            <Badge className={aiInsights.is_good ? 'bg-emerald-600 text-white font-bold' : 'bg-amber-600 text-white font-bold'}>
                              Score: {aiInsights.score}/100
                            </Badge>
                          )}
                          <Badge variant="outline" className="text-xs font-semibold capitalize border-slate-300">
                            {aiInsights.status?.replace('_', ' ')}
                          </Badge>
                        </div>
                        <h3 className="text-lg font-bold text-slate-900 mt-2">
                          {aiInsights.headline}
                        </h3>
                        <p className="text-xs text-slate-600 mt-1 max-w-2xl leading-relaxed">
                          {aiInsights.summary}
                        </p>
                      </div>

                      <div className="text-right">
                        <Button
                          size="sm"
                          onClick={() => fetchAiInsights(true)}
                          className="bg-emerald-600 hover:bg-emerald-700 text-xs text-white"
                        >
                          <Sparkles className="h-3 w-3 mr-1" /> Re-run AI Analysis
                        </Button>
                        <p className="text-[10px] text-slate-400 mt-1">
                          Model: {aiInsights.model || 'rule_engine'}
                        </p>
                      </div>
                    </div>
                  </Card>

                  {/* Time Distribution Stats Bar */}
                  {aiInsights.time_stats && (
                    <Card className="p-3 bg-white border border-slate-200 space-y-2">
                      <div className="flex items-center justify-between text-xs text-slate-600">
                        <span className="font-semibold flex items-center gap-1.5">
                          <Clock className="h-3.5 w-3.5 text-slate-500" /> Time Distribution Stats:
                        </span>
                        <span className="font-mono text-slate-500">
                          Productive: <strong>{aiInsights.time_stats.productive_formatted}</strong> · Total Active: <strong>{aiInsights.time_stats.total_active_formatted}</strong>
                        </span>
                      </div>
                      <div className="h-2.5 w-full rounded-full bg-slate-100 overflow-hidden flex shadow-inner">
                        {aiInsights.time_stats.working_percentage > 0 && (
                          <div style={{ width: `${aiInsights.time_stats.working_percentage}%` }} className="bg-emerald-500 h-full transition-all" title={`Desk Work: ${aiInsights.time_stats.working_percentage}% (${aiInsights.time_stats.working_formatted})`} />
                        )}
                        {aiInsights.time_stats.meeting_percentage > 0 && (
                          <div style={{ width: `${aiInsights.time_stats.meeting_percentage}%` }} className="bg-blue-500 h-full transition-all" title={`In Meeting: ${aiInsights.time_stats.meeting_percentage}% (${aiInsights.time_stats.meeting_formatted})`} />
                        )}
                        {aiInsights.time_stats.discussion_percentage > 0 && (
                          <div style={{ width: `${aiInsights.time_stats.discussion_percentage}%` }} className="bg-indigo-500 h-full transition-all" title={`Discussion: ${aiInsights.time_stats.discussion_percentage}% (${aiInsights.time_stats.discussion_formatted})`} />
                        )}
                        {aiInsights.time_stats.break_percentage > 0 && (
                          <div style={{ width: `${aiInsights.time_stats.break_percentage}%` }} className="bg-amber-400 h-full transition-all" title={`Breaks: ${aiInsights.time_stats.break_percentage}% (${aiInsights.time_stats.break_formatted})`} />
                        )}
                      </div>
                      <div className="flex items-center gap-3 flex-wrap text-[11px] text-slate-600 font-mono">
                        <span className="flex items-center gap-1">
                          <span className="w-2 h-2 rounded-full bg-emerald-500 inline-block" /> Desk: <strong>{aiInsights.time_stats.working_percentage}%</strong> ({aiInsights.time_stats.working_formatted})
                        </span>
                        <span className="flex items-center gap-1">
                          <span className="w-2 h-2 rounded-full bg-blue-500 inline-block" /> Meeting: <strong>{aiInsights.time_stats.meeting_percentage}%</strong> ({aiInsights.time_stats.meeting_formatted})
                        </span>
                        <span className="flex items-center gap-1">
                          <span className="w-2 h-2 rounded-full bg-indigo-500 inline-block" /> Discussion: <strong>{aiInsights.time_stats.discussion_percentage}%</strong> ({aiInsights.time_stats.discussion_formatted})
                        </span>
                        <span className="flex items-center gap-1">
                          <span className="w-2 h-2 rounded-full bg-amber-400 inline-block" /> Breaks: <strong>{aiInsights.time_stats.break_percentage}%</strong> ({aiInsights.time_stats.break_formatted})
                        </span>
                      </div>
                    </Card>
                  )}

                  {/* Suggestions Grid: Only shown if suggestions are needed! */}
                  {aiInsights.show_suggestions && (aiInsights.focus_more?.length > 0 || aiInsights.do_less?.length > 0) ? (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      {/* Focus More */}
                      {aiInsights.focus_more?.length > 0 && (
                        <Card className="p-4 bg-emerald-50/40 border border-emerald-200">
                          <div className="flex items-center gap-2 mb-3">
                            <div className="w-7 h-7 rounded-lg bg-emerald-100 flex items-center justify-center text-emerald-700 font-bold">
                              ✨
                            </div>
                            <h4 className="text-xs font-bold text-emerald-950 uppercase tracking-wide">
                              What To Focus More On
                            </h4>
                          </div>
                          <ul className="space-y-2 text-xs text-emerald-900">
                            {aiInsights.focus_more.map((item, idx) => (
                              <li key={idx} className="flex items-start gap-2 bg-white/70 p-2.5 rounded-lg border border-emerald-100 shadow-2xs">
                                <CheckCircle2 className="h-4 w-4 text-emerald-600 flex-shrink-0 mt-0.5" />
                                <span>{item}</span>
                              </li>
                            ))}
                          </ul>
                        </Card>
                      )}

                      {/* Do Less */}
                      {aiInsights.do_less?.length > 0 && (
                        <Card className="p-4 bg-amber-50/40 border border-amber-200">
                          <div className="flex items-center gap-2 mb-3">
                            <div className="w-7 h-7 rounded-lg bg-amber-100 flex items-center justify-center text-amber-700 font-bold">
                              ⚡
                            </div>
                            <h4 className="text-xs font-bold text-amber-950 uppercase tracking-wide">
                              What To Do Less Of / Reduce
                            </h4>
                          </div>
                          <ul className="space-y-2 text-xs text-amber-900">
                            {aiInsights.do_less.map((item, idx) => (
                              <li key={idx} className="flex items-start gap-2 bg-white/70 p-2.5 rounded-lg border border-amber-100 shadow-2xs">
                                <AlertTriangle className="h-4 w-4 text-amber-600 flex-shrink-0 mt-0.5" />
                                <span>{item}</span>
                              </li>
                            ))}
                          </ul>
                        </Card>
                      )}
                    </div>
                  ) : (
                    <Card className="p-4 bg-emerald-50/70 border border-emerald-200 rounded-xl flex items-center gap-3">
                      <div className="w-10 h-10 rounded-full bg-emerald-100 flex items-center justify-center text-emerald-600 flex-shrink-0">
                        <CheckCircle2 className="h-6 w-6" />
                      </div>
                      <div>
                        <h4 className="text-sm font-bold text-emerald-950">🌟 Everything is Good! Balanced Work Allocation</h4>
                        <p className="text-xs text-emerald-800 mt-0.5">
                          Overall performance rate is Good. No adjustment suggestions needed at this time.
                        </p>
                      </div>
                    </Card>
                  )}
                </div>
              ) : (
                <div className="p-10 text-center text-slate-400 border-2 border-dashed border-slate-200 rounded-xl">
                  <Sparkles className="h-8 w-8 mx-auto text-emerald-400 mb-2" />
                  <p className="text-sm font-semibold text-slate-700">No AI insights generated yet for {targetDate}</p>
                  <p className="text-xs text-slate-400 mt-1 mb-4">
                    Click below to generate personalized efficiency advice and focus priorities.
                  </p>
                  <Button
                    onClick={() => fetchAiInsights(true)}
                    className="bg-emerald-600 hover:bg-emerald-700 text-xs text-white"
                  >
                    <Sparkles className="h-3.5 w-3.5 mr-1.5" /> Generate AI Efficiency Insights
                  </Button>
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-6 py-3 bg-slate-50 border-t border-slate-200 flex items-center justify-between text-xs text-slate-500">
          <span>Date: <strong>{targetDate}</strong> · Audit logged in real-time</span>
          <Button size="sm" variant="outline" onClick={onClose} className="h-8 text-xs bg-white">
            Close
          </Button>
        </div>
      </Card>
    </div>
  );
}
