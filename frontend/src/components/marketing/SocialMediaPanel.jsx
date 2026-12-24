import React, { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  Share2, Plus, Search, ExternalLink, Edit2, Trash2, TrendingUp,
  Award, Users, History, BarChart3, CheckCircle2, Clock, Loader2, X, Globe,
  Calendar, ThumbsUp, AlertTriangle,
} from 'lucide-react';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const DEFAULT_PLATFORMS = [
  'Instagram', 'Facebook', 'LinkedIn', 'YouTube', 'X (Twitter)',
  'Threads', 'Pinterest', 'Google Business Profile', 'WhatsApp Channel', 'Other',
];

const DEFAULT_ACTIVITIES = [
  'Reel / Short Video', 'Feed Post / Carousel', 'Story', 'Video Upload',
  'Article / Newsletter', 'Comment / DM Engagement', 'Live Session',
  'Ad Creative', 'Profile / Bio Optimization', 'Other',
];

const PLATFORM_COLORS = {
  Instagram: 'bg-pink-50 text-pink-700 border-pink-200',
  Facebook: 'bg-blue-50 text-blue-700 border-blue-200',
  LinkedIn: 'bg-sky-50 text-sky-700 border-sky-200',
  YouTube: 'bg-red-50 text-red-700 border-red-200',
  'X (Twitter)': 'bg-slate-100 text-slate-800 border-slate-300',
  Threads: 'bg-zinc-100 text-zinc-800 border-zinc-300',
  Pinterest: 'bg-rose-50 text-rose-700 border-rose-200',
  'Google Business Profile': 'bg-emerald-50 text-emerald-700 border-emerald-200',
  'WhatsApp Channel': 'bg-green-50 text-green-700 border-green-200',
  Other: 'bg-slate-50 text-slate-700 border-slate-200',
};

const todayStr = () => new Date().toISOString().slice(0, 10);
const currentMonthStr = () => new Date().toISOString().slice(0, 7);
const currentYearStr = () => new Date().toISOString().slice(0, 4);

export default function SocialMediaPanel() {
  const navigate = useNavigate();
  const token = localStorage.getItem('token');
  const auth = { headers: { Authorization: `Bearer ${token}` } };

  const [subTab, setSubTab] = useState('logs'); // logs | timeline | platforms | tracker | audit
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  const [platforms, setPlatforms] = useState(DEFAULT_PLATFORMS);
  const [activityTypes, setActivityTypes] = useState(DEFAULT_ACTIVITIES);
  const [employees, setEmployees] = useState([]);
  const [isLeader, setIsLeader] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);

  const [logs, setLogs] = useState([]);
  const [totals, setTotals] = useState({ total: 0, published: 0, approved: 0, pending: 0, needs_revision: 0, reach: 0, engagement: 0, leads: 0 });
  const [platformStats, setPlatformStats] = useState([]);
  const [employeeSummary, setEmployeeSummary] = useState([]);
  const [dayStats, setDayStats] = useState([]);
  const [monthStats, setMonthStats] = useState([]);
  const [yearStats, setYearStats] = useState([]);
  const [auditRows, setAuditRows] = useState([]);
  const [kpiSummary, setKpiSummary] = useState(null);

  // Period & Filters
  const [periodMode, setPeriodMode] = useState('month'); // day | month | year | all
  const [filterDate, setFilterDate] = useState(todayStr());
  const [filterMonth, setFilterMonth] = useState(currentMonthStr());
  const [filterYear, setFilterYear] = useState(currentYearStr());
  const [search, setSearch] = useState('');
  const [filterPlatform, setFilterPlatform] = useState('all');
  const [filterEmployee, setFilterEmployee] = useState('all');
  const [filterStatus, setFilterStatus] = useState('all');
  const [filterReview, setFilterReview] = useState('all');

  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState({
    platform: 'Instagram',
    activity_type: 'Reel / Short Video',
    title: '',
    description: '',
    post_url: '',
    activity_date: todayStr(),
    status: 'published',
    reach: 0,
    likes: 0,
    comments: 0,
    shares: 0,
    leads_generated: 0,
    employee_id: '',
  });

  const loadMeta = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/social-media/meta`, auth);
      if (data.platforms?.length) setPlatforms(data.platforms);
      if (data.activity_types?.length) setActivityTypes(data.activity_types);
      setEmployees(data.employees || []);
      setIsLeader(Boolean(data.is_leader));
      setIsAdmin(Boolean(data.is_admin));
    } catch {
      // keep defaults
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      params.set('period_mode', periodMode);
      if (periodMode === 'day' && filterDate) params.set('date', filterDate);
      if (periodMode === 'month' && filterMonth) params.set('month', filterMonth);
      if (periodMode === 'year' && filterYear) params.set('year', filterYear);
      if (filterPlatform !== 'all') params.set('platform', filterPlatform);
      if (filterEmployee !== 'all') params.set('employee_id', filterEmployee);
      if (filterStatus !== 'all') params.set('status', filterStatus);
      if (filterReview !== 'all') params.set('review_status', filterReview);
      if (search.trim()) params.set('search', search.trim());

      const kpiParams = filterEmployee !== 'all' ? `?employee_id=${encodeURIComponent(filterEmployee)}` : '';
      const [logsRes, kpiRes, auditRes] = await Promise.all([
        axios.get(`${API}/social-media/logs?${params.toString()}`, auth),
        axios.get(`${API}/social-media/kpi-summary${kpiParams}`, auth),
        axios.get(`${API}/social-media/audit?limit=100`, auth),
      ]);
      setLogs(logsRes.data?.logs || []);
      setTotals(logsRes.data?.totals || { total: 0, published: 0, approved: 0, pending: 0, needs_revision: 0, reach: 0, engagement: 0, leads: 0 });
      setPlatformStats(logsRes.data?.platform_stats || []);
      setEmployeeSummary(logsRes.data?.employee_summary || []);
      setDayStats(logsRes.data?.day_stats || []);
      setMonthStats(logsRes.data?.month_stats || []);
      setYearStats(logsRes.data?.year_stats || []);
      setKpiSummary(kpiRes.data || null);
      setAuditRows(auditRes.data?.audit || []);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to load social media logs');
    } finally {
      setLoading(false);
    }
  }, [periodMode, filterDate, filterMonth, filterYear, filterPlatform, filterEmployee, filterStatus, filterReview, search]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const openCreate = () => {
    setEditingId(null);
    setForm({
      platform: 'Instagram',
      activity_type: 'Reel / Short Video',
      title: '',
      description: '',
      post_url: '',
      activity_date: periodMode === 'day' && filterDate ? filterDate : todayStr(),
      status: 'published',
      reach: 0,
      likes: 0,
      comments: 0,
      shares: 0,
      leads_generated: 0,
      employee_id: '',
    });
    setModalOpen(true);
  };

  const openEdit = (row) => {
    setEditingId(row.id);
    setForm({
      platform: row.platform || 'Instagram',
      activity_type: row.activity_type || 'Feed Post / Carousel',
      title: row.title || '',
      description: row.description || '',
      post_url: row.post_url || '',
      activity_date: row.activity_date || todayStr(),
      status: row.status || 'published',
      reach: row.reach || 0,
      likes: row.likes || 0,
      comments: row.comments || 0,
      shares: row.shares || 0,
      leads_generated: row.leads_generated || 0,
      employee_id: row.employee_id || '',
    });
    setModalOpen(true);
  };

  const handleSave = async () => {
    if (!form.title.trim()) {
      toast.error('Please enter a title / summary of the social media work');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        ...form,
        reach: Number(form.reach || 0),
        likes: Number(form.likes || 0),
        comments: Number(form.comments || 0),
        shares: Number(form.shares || 0),
        leads_generated: Number(form.leads_generated || 0),
        employee_id: form.employee_id || null,
      };
      if (editingId) {
        await axios.put(`${API}/social-media/logs/${editingId}`, payload, auth);
        toast.success('Social media work updated & KPI recalculated');
      } else {
        await axios.post(`${API}/social-media/logs`, payload, auth);
        toast.success('Social media work logged & KPI recalculated');
      }
      setModalOpen(false);
      await loadData();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to save social media log');
    } finally {
      setSaving(false);
    }
  };

  const handleReview = async (logId, reviewStatus) => {
    let note = '';
    if (reviewStatus === 'needs_revision') {
      note = window.prompt('Suggest change / revision note for employee:', '') || '';
      if (!note.trim()) return;
    } else if (reviewStatus === 'rejected') {
      note = window.prompt('Reason for rejection:', '') || '';
      if (!note.trim()) return;
    }
    try {
      await axios.post(`${API}/social-media/logs/${logId}/review`, {
        review_status: reviewStatus,
        review_note: note,
      }, auth);
      toast.success(
        reviewStatus === 'approved'
          ? 'Work approved!'
          : reviewStatus === 'rejected'
          ? 'Work rejected'
          : 'Change suggested to employee'
      );
      await loadData();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to review log');
    }
  };

  const handleDelete = async (id) => {
    if (!window.confirm('Delete this social media work log?')) return;
    try {
      await axios.delete(`${API}/social-media/logs/${id}`, auth);
      toast.success('Log deleted');
      await loadData();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to delete log');
    }
  };

  const orgKpi = kpiSummary?.organic_kpi;
  const orgPts = Number(orgKpi?.points_earned ?? 0);
  const orgMax = Number(orgKpi?.max_points ?? 10);
  const orgPct = orgMax > 0 ? Math.min(100, Math.round((orgPts / orgMax) * 100)) : 0;

  const errKpi = kpiSummary?.error_free_kpi;
  const errPts = Number(errKpi?.points_awarded ?? 0);
  const errMax = Number(errKpi?.max_points ?? 10);

  return (
    <div className="space-y-5">
      {/* Header + Live Role KPI Connection Card */}
      <Card className="p-5 border-slate-200 bg-white space-y-4">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-xl bg-[#2a777a]/10 text-[#2a777a] flex items-center justify-center shrink-0">
              <Share2 className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-lg font-bold text-slate-900">Social Media Management</h2>
                <Badge className="bg-emerald-50 text-emerald-700 border-emerald-200">
                  Connected to Performance Scorecard KPIs
                </Badge>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                Track &amp; review daily, monthly, yearly, and platform-wise social media work. Published social work and leamss.com blogs automatically score Marketing Role KPIs.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0 flex-wrap">
            <Button variant="outline" size="sm" onClick={() => navigate('/portal/performance')}>
              <Award className="h-4 w-4 mr-1.5 text-[#2a777a]" /> View Performance Card
            </Button>
            <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" size="sm" onClick={openCreate}>
              <Plus className="h-4 w-4 mr-1.5" /> Log Social Media Work
            </Button>
          </div>
        </div>

        {/* KPI Contribution Strip */}
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3 pt-2 border-t border-slate-100">
          <div className="p-3 rounded-xl bg-teal-50/60 border border-teal-200/80 md:col-span-2">
            <div className="flex items-center justify-between text-xs font-semibold text-teal-900">
              <span className="flex items-center gap-1.5">
                <TrendingUp className="h-4 w-4 text-[#2a777a]" />
                Role KPI: {orgKpi?.label || 'Organic growth'} ({kpiSummary?.employee_name || 'Current User'})
              </span>
              <span>{orgPts.toFixed(1)} / {orgMax} pts ({orgPct}%)</span>
            </div>
            <div className="w-full h-2 bg-teal-100 rounded-full overflow-hidden mt-2">
              <div className="h-full bg-[#2a777a] transition-all" style={{ width: `${orgPct}%` }} />
            </div>
            <div className="text-[11px] text-teal-800 mt-1.5 flex items-center justify-between">
              <span>Actual: <strong>{orgKpi?.actual ?? 0}</strong> / Target: <strong>{orgKpi?.target ?? 25}</strong></span>
              <span>Total Marketing Role KPIs: <strong>{Number(kpiSummary?.role_kpis_points ?? 0).toFixed(1)} / 50 pts</strong></span>
            </div>
          </div>

          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-between">
            <div>
              <div className="text-[11px] font-medium text-slate-500 flex items-center gap-1">
                <Globe className="h-3.5 w-3.5 text-[#2a777a]" /> Website Blogs (Published)
              </div>
              <div className="text-xl font-bold text-slate-900 mt-0.5">{kpiSummary?.published_website_blogs ?? 0}</div>
            </div>
            <Badge variant="outline" className="text-[10px]">+Organic KPI</Badge>
          </div>

          <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 flex items-center justify-between">
            <div>
              <div className="text-[11px] font-medium text-slate-500 flex items-center gap-1">
                <Share2 className="h-3.5 w-3.5 text-pink-600" /> Social Work &amp; Leads
              </div>
              <div className="text-xl font-bold text-slate-900 mt-0.5">
                {kpiSummary?.published_social_logs ?? 0}
                <span className="text-xs font-normal text-slate-500 ml-1.5">
                  ({kpiSummary?.social_leads_generated ?? 0} leads)
                </span>
              </div>
            </div>
            <Badge variant="outline" className="text-[10px]">+Organic &amp; SQL</Badge>
          </div>
        </div>
      </Card>

      {/* Period Filter & Summary Bar (Day-wise / Monthly / Yearly / All) */}
      <Card className="p-4 border-slate-200 bg-white space-y-3">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-3">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="text-xs font-semibold text-slate-600 mr-1 flex items-center gap-1">
              <Calendar className="h-3.5 w-3.5 text-[#2a777a]" /> Period:
            </span>
            {[
              { id: 'day', label: 'Day-wise' },
              { id: 'month', label: 'Monthly' },
              { id: 'year', label: 'Yearly' },
              { id: 'all', label: 'All Time' },
            ].map((m) => (
              <Button
                key={m.id}
                size="sm"
                variant={periodMode === m.id ? 'default' : 'outline'}
                className={periodMode === m.id ? 'bg-[#2a777a] hover:bg-[#1d5658] text-white h-8 text-xs' : 'h-8 text-xs'}
                onClick={() => setPeriodMode(m.id)}
              >
                {m.label}
              </Button>
            ))}

            {periodMode === 'day' && (
              <Input
                type="date"
                value={filterDate}
                onChange={(e) => setFilterDate(e.target.value)}
                className="w-40 h-8 text-xs ml-1"
              />
            )}
            {periodMode === 'month' && (
              <Input
                type="month"
                value={filterMonth}
                onChange={(e) => setFilterMonth(e.target.value)}
                className="w-40 h-8 text-xs ml-1"
              />
            )}
            {periodMode === 'year' && (
              <Select value={filterYear} onValueChange={setFilterYear}>
                <SelectTrigger className="w-28 h-8 text-xs ml-1"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {['2024', '2025', '2026', '2027'].map((y) => (
                    <SelectItem key={y} value={y}>{y}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            )}
          </div>

          <div className="flex items-center gap-2 flex-wrap text-xs">
            <Badge variant="outline">Total: <strong className="ml-1">{totals.total}</strong></Badge>
            <Badge className="bg-emerald-50 text-emerald-700 border-emerald-200">Approved: <strong className="ml-1">{totals.approved}</strong></Badge>
            <Badge className="bg-amber-50 text-amber-700 border-amber-200">Pending Review: <strong className="ml-1">{totals.pending}</strong></Badge>
            <Badge variant="outline">Reach: <strong className="ml-1">{totals.reach}</strong></Badge>
            <Badge variant="outline">Eng: <strong className="ml-1">{totals.engagement}</strong></Badge>
            <Badge variant="outline">Leads: <strong className="ml-1 text-[#2a777a]">{totals.leads}</strong></Badge>
          </div>
        </div>
      </Card>

      {/* Sub-tabs */}
      <div className="flex items-center gap-2 flex-wrap">
        {[
          { id: 'logs', label: `Work Logs (${logs.length})`, icon: Share2 },
          { id: 'timeline', label: `Day / Month / Year (${dayStats.length}d • ${monthStats.length}m)`, icon: Calendar },
          { id: 'platforms', label: `Platform Breakdown (${platformStats.length})`, icon: BarChart3 },
          ...(isLeader ? [{ id: 'tracker', label: `Employee Tracker (${employeeSummary.length})`, icon: Users }] : []),
          { id: 'audit', label: `Audit Log (${auditRows.length})`, icon: History },
        ].map((t) => (
          <Button
            key={t.id}
            size="sm"
            variant={subTab === t.id ? 'default' : 'outline'}
            className={subTab === t.id ? 'bg-slate-900 text-white' : 'bg-white text-slate-700'}
            onClick={() => setSubTab(t.id)}
          >
            <t.icon className="h-3.5 w-3.5 mr-1.5" />
            {t.label}
          </Button>
        ))}
      </div>

      {/* Work Logs Tab */}
      {subTab === 'logs' && (
        <Card className="p-4 border-slate-200 bg-white space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-5 gap-3">
            <div className="relative md:col-span-2">
              <Search className="h-4 w-4 text-slate-400 absolute left-3 top-2.5" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search platform, title, description, employee..."
                className="pl-9"
              />
            </div>

            <Select value={filterPlatform} onValueChange={setFilterPlatform}>
              <SelectTrigger><SelectValue placeholder="All Platforms" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Platforms</SelectItem>
                {platforms.map((p) => (
                  <SelectItem key={p} value={p}>{p}</SelectItem>
                ))}
              </SelectContent>
            </Select>

            <Select value={filterReview} onValueChange={setFilterReview}>
              <SelectTrigger><SelectValue placeholder="All Reviews" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Review Status</SelectItem>
                <SelectItem value="pending">Pending Review</SelectItem>
                <SelectItem value="approved">Approved</SelectItem>
                <SelectItem value="needs_revision">Needs Revision</SelectItem>
                <SelectItem value="rejected">Rejected</SelectItem>
              </SelectContent>
            </Select>

            <div className="flex gap-2">
              <Select value={filterStatus} onValueChange={setFilterStatus}>
                <SelectTrigger><SelectValue placeholder="All Status" /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All Status</SelectItem>
                  <SelectItem value="published">Published</SelectItem>
                  <SelectItem value="scheduled">Scheduled</SelectItem>
                  <SelectItem value="in_progress">In Progress</SelectItem>
                  <SelectItem value="draft">Draft</SelectItem>
                </SelectContent>
              </Select>

              {isLeader && (
                <Select value={filterEmployee} onValueChange={setFilterEmployee}>
                  <SelectTrigger><SelectValue placeholder="All Employees" /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All Employees</SelectItem>
                    {employees.map((e) => (
                      <SelectItem key={e.id} value={e.id}>{e.name || e.email}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
          </div>

          {loading ? (
            <div className="py-12 text-center text-slate-500 text-sm flex items-center justify-center gap-2">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading social media work logs...
            </div>
          ) : logs.length === 0 ? (
            <div className="py-12 text-center text-slate-500 text-sm">
              No social media work logged for this period. Click <strong>"Log Social Media Work"</strong> to record activity.
            </div>
          ) : (
            <div className="space-y-2.5">
              {logs.map((row) => {
                const rev = row.review_status || 'pending';
                return (
                  <div
                    key={row.id}
                    className="p-3.5 rounded-xl border border-slate-200 hover:border-slate-300 bg-slate-50/40 flex flex-col md:flex-row md:items-center md:justify-between gap-3"
                  >
                    <div className="space-y-1 min-w-0">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Badge className={PLATFORM_COLORS[row.platform] || PLATFORM_COLORS.Other}>
                          {row.platform}
                        </Badge>
                        <Badge variant="outline" className="text-[11px]">{row.activity_type}</Badge>
                        <Badge
                          className={
                            row.status === 'published'
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                              : 'bg-amber-50 text-amber-700 border-amber-200'
                          }
                        >
                          {row.status === 'published' ? <CheckCircle2 className="h-3 w-3 mr-1" /> : <Clock className="h-3 w-3 mr-1" />}
                          {row.status}
                        </Badge>
                        <Badge
                          className={
                            rev === 'approved'
                              ? 'bg-teal-50 text-teal-700 border-teal-200'
                              : rev === 'rejected'
                              ? 'bg-red-100 text-red-800 border-red-300'
                              : rev === 'needs_revision'
                              ? 'bg-rose-50 text-rose-700 border-rose-200'
                              : 'bg-slate-100 text-slate-600 border-slate-200'
                          }
                        >
                          {rev === 'approved'
                            ? `Approved${row.reviewed_by_name ? ` by ${row.reviewed_by_name}` : ''}`
                            : rev === 'rejected'
                            ? 'Rejected'
                            : rev === 'needs_revision'
                            ? 'Change Suggested'
                            : row.requires_admin_approval
                            ? 'Pending Admin Approval'
                            : 'Pending Review'}
                        </Badge>
                        {Number(row.revision_count || 0) > 0 && (
                          <Badge variant="outline" className="text-[10px] text-amber-700 border-amber-300">
                            Changes: {row.revision_count}
                          </Badge>
                        )}
                        <span className="text-xs text-slate-400">{row.activity_date}</span>
                      </div>
                      <div className="font-semibold text-sm text-slate-900">{row.title}</div>
                      {row.description && (
                        <p className="text-xs text-slate-600 line-clamp-2">{row.description}</p>
                      )}
                      {row.review_note && (
                        <p className="text-xs text-rose-600 font-medium">Review note: {row.review_note}</p>
                      )}
                      <div className="flex items-center gap-4 text-[11px] text-slate-500 flex-wrap pt-0.5">
                        <span>By: <strong className="text-slate-700">{row.employee_name}</strong></span>
                        <span>Reach: <strong>{row.reach || 0}</strong></span>
                        <span>Likes: <strong>{row.likes || 0}</strong></span>
                        <span>Comments: <strong>{row.comments || 0}</strong></span>
                        <span>Shares: <strong>{row.shares || 0}</strong></span>
                        <span>Leads: <strong className="text-[#2a777a]">{row.leads_generated || 0}</strong></span>
                        {row.post_url && (
                          <a
                            href={row.post_url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-[#2a777a] hover:underline inline-flex items-center gap-1 font-medium"
                          >
                            View Post <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                      <Button variant="outline" size="sm" onClick={() => openEdit(row)}>
                        <Edit2 className="h-3.5 w-3.5" />
                      </Button>
                      <Button variant="outline" size="sm" className="text-rose-600 hover:bg-rose-50" onClick={() => handleDelete(row.id)}>
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      )}

      {/* Day / Month / Year Breakdown Tab */}
      {subTab === 'timeline' && (
        <div className="space-y-4">
          {/* Yearly Summary */}
          <Card className="p-4 border-slate-200 bg-white space-y-3">
            <h3 className="font-semibold text-sm text-slate-900">Yearly Summary</h3>
            {yearStats.length === 0 ? (
              <div className="text-xs text-slate-500 py-4">No yearly records in this filter.</div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                {yearStats.map((ys) => (
                  <div
                    key={ys.year}
                    onClick={() => { setPeriodMode('year'); setFilterYear(ys.year); setSubTab('logs'); }}
                    className="p-3.5 rounded-xl border border-slate-200 hover:border-[#2a777a] cursor-pointer bg-slate-50/50 space-y-1.5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-base text-slate-900">{ys.year}</span>
                      <Badge className="bg-emerald-50 text-emerald-700 border-emerald-200">{ys.approved} approved</Badge>
                    </div>
                    <div className="text-xs text-slate-600">
                      Published: <strong>{ys.published}</strong> / {ys.total} • Platforms: <strong>{ys.platforms.length}</strong>
                    </div>
                    <div className="text-xs text-slate-500">
                      Reach: <strong>{ys.reach}</strong> • Eng: <strong>{ys.engagement}</strong> • Leads: <strong className="text-[#2a777a]">{ys.leads}</strong>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* Monthly Breakdown */}
          <Card className="p-4 border-slate-200 bg-white space-y-3">
            <h3 className="font-semibold text-sm text-slate-900">Monthly Breakdown (click a month to view logs)</h3>
            {monthStats.length === 0 ? (
              <div className="text-xs text-slate-500 py-4">No monthly records in this filter.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-slate-500 border-b border-slate-200">
                      <th className="py-2 pr-3">Month</th>
                      <th className="py-2 pr-3">Platforms</th>
                      <th className="py-2 pr-3">Published / Total</th>
                      <th className="py-2 pr-3">Approved / Pending</th>
                      <th className="py-2 pr-3">Reach</th>
                      <th className="py-2 pr-3">Engagement</th>
                      <th className="py-2">Leads</th>
                    </tr>
                  </thead>
                  <tbody>
                    {monthStats.map((ms) => (
                      <tr
                        key={ms.month}
                        onClick={() => { setPeriodMode('month'); setFilterMonth(ms.month); setSubTab('logs'); }}
                        className="border-b border-slate-100 hover:bg-slate-50 cursor-pointer"
                      >
                        <td className="py-2.5 pr-3 font-medium text-slate-900">{ms.month_label}</td>
                        <td className="py-2.5 pr-3 text-xs text-slate-600">{ms.platforms.join(', ')}</td>
                        <td className="py-2.5 pr-3 font-semibold">{ms.published} / {ms.total}</td>
                        <td className="py-2.5 pr-3 text-xs">
                          <span className="text-emerald-700 font-semibold">{ms.approved}</span> / <span className="text-amber-700">{ms.pending}</span>
                        </td>
                        <td className="py-2.5 pr-3">{ms.reach}</td>
                        <td className="py-2.5 pr-3">{ms.engagement}</td>
                        <td className="py-2.5 font-semibold text-[#2a777a]">{ms.leads}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {/* Day-wise Breakdown */}
          <Card className="p-4 border-slate-200 bg-white space-y-3">
            <h3 className="font-semibold text-sm text-slate-900">Day-wise Breakdown (click a day to view logs)</h3>
            {dayStats.length === 0 ? (
              <div className="text-xs text-slate-500 py-4">No day-wise records in this filter.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-slate-500 border-b border-slate-200">
                      <th className="py-2 pr-3">Date &amp; Day</th>
                      <th className="py-2 pr-3">Platforms</th>
                      <th className="py-2 pr-3">Published / Total</th>
                      <th className="py-2 pr-3">Approved / Pending</th>
                      <th className="py-2 pr-3">Reach</th>
                      <th className="py-2 pr-3">Engagement</th>
                      <th className="py-2">Leads</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dayStats.map((ds) => (
                      <tr
                        key={ds.date}
                        onClick={() => { setPeriodMode('day'); setFilterDate(ds.date); setSubTab('logs'); }}
                        className="border-b border-slate-100 hover:bg-slate-50 cursor-pointer"
                      >
                        <td className="py-2.5 pr-3 font-medium text-slate-900">
                          {ds.date} <span className="text-xs text-slate-400">({ds.day_name})</span>
                        </td>
                        <td className="py-2.5 pr-3 text-xs text-slate-600">{ds.platforms.join(', ')}</td>
                        <td className="py-2.5 pr-3 font-semibold">{ds.published} / {ds.total}</td>
                        <td className="py-2.5 pr-3 text-xs">
                          <span className="text-emerald-700 font-semibold">{ds.approved}</span> / <span className="text-amber-700">{ds.pending}</span>
                        </td>
                        <td className="py-2.5 pr-3">{ds.reach}</td>
                        <td className="py-2.5 pr-3">{ds.engagement}</td>
                        <td className="py-2.5 font-semibold text-[#2a777a]">{ds.leads}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* Platform Breakdown */}
      {subTab === 'platforms' && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {platformStats.length === 0 ? (
            <Card className="p-8 text-center text-sm text-slate-500 md:col-span-3">No platform data for this period.</Card>
          ) : (
            platformStats.map((ps) => (
              <Card
                key={ps.platform}
                onClick={() => { setFilterPlatform(ps.platform); setSubTab('logs'); }}
                className="p-4 border-slate-200 hover:border-[#2a777a] cursor-pointer space-y-2"
              >
                <div className="flex items-center justify-between">
                  <Badge className={PLATFORM_COLORS[ps.platform] || PLATFORM_COLORS.Other}>{ps.platform}</Badge>
                  <span className="text-xs font-semibold text-slate-600">
                    {ps.published}/{ps.total} pub ({ps.share_pct}%)
                  </span>
                </div>
                <div className="text-[11px] text-slate-500">
                  Approved: <strong className="text-emerald-700">{ps.approved}</strong> • Pending: <strong className="text-amber-700">{ps.pending}</strong>
                </div>
                <div className="grid grid-cols-3 gap-2 pt-2 text-center border-t border-slate-100">
                  <div>
                    <div className="text-[11px] text-slate-500">Reach</div>
                    <div className="font-bold text-slate-900">{ps.reach}</div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500">Engagement</div>
                    <div className="font-bold text-slate-900">{ps.engagement}</div>
                  </div>
                  <div>
                    <div className="text-[11px] text-slate-500">Leads</div>
                    <div className="font-bold text-[#2a777a]">{ps.leads}</div>
                  </div>
                </div>
              </Card>
            ))
          )}
        </div>
      )}

      {/* Employee Tracker */}
      {subTab === 'tracker' && (
        <Card className="p-4 border-slate-200 bg-white">
          {employeeSummary.length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-500">No employee social media activity recorded for this period.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs text-slate-500 border-b border-slate-200">
                    <th className="py-2 pr-3">Employee</th>
                    <th className="py-2 pr-3">Platforms</th>
                    <th className="py-2 pr-3">Published / Total</th>
                    <th className="py-2 pr-3">Approved / Pending</th>
                    <th className="py-2 pr-3">Reach</th>
                    <th className="py-2 pr-3">Engagement</th>
                    <th className="py-2">Leads</th>
                  </tr>
                </thead>
                <tbody>
                  {employeeSummary.map((es) => (
                    <tr key={es.employee_id} className="border-b border-slate-100">
                      <td className="py-2.5 pr-3 font-medium text-slate-900">{es.employee_name}</td>
                      <td className="py-2.5 pr-3 text-xs text-slate-600">{(es.platforms || []).join(', ')}</td>
                      <td className="py-2.5 pr-3 font-semibold">{es.published_logs} / {es.total_logs}</td>
                      <td className="py-2.5 pr-3 text-xs">
                        <span className="text-emerald-700 font-semibold">{es.approved_logs}</span> / <span className="text-amber-700">{es.pending_logs}</span>
                      </td>
                      <td className="py-2.5 pr-3">{es.reach}</td>
                      <td className="py-2.5 pr-3">{es.engagement}</td>
                      <td className="py-2.5 font-semibold text-[#2a777a]">{es.leads}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {/* Audit Log */}
      {subTab === 'audit' && (
        <Card className="p-4 border-slate-200 bg-white">
          {auditRows.length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-500">No audit entries yet.</div>
          ) : (
            <div className="space-y-2">
              {auditRows.map((a) => (
                <div key={a.id} className="p-2.5 rounded-lg border border-slate-100 bg-slate-50/50 flex items-center justify-between text-xs">
                  <div>
                    <span className="font-semibold text-slate-900">{a.actor_name}</span>{' '}
                    <span className="text-slate-600">{a.action}</span>{' '}
                    <span className="font-medium text-slate-800">"{a.title}"</span>{' '}
                    <span className="text-slate-500">({a.details})</span>
                  </div>
                  <div className="text-slate-400 shrink-0 ml-3">
                    {a.date} ({a.day}) • {a.time}
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* Add / Edit Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <Card className="w-full max-w-xl bg-white p-5 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="font-bold text-slate-900">
                {editingId ? 'Edit Social Media Work' : 'Log Social Media Work'}
              </h3>
              <button onClick={() => setModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <Label>Social Media Platform *</Label>
                <Select value={form.platform} onValueChange={(v) => setForm({ ...form, platform: v })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {platforms.map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>

              <div>
                <Label>What Did You Do? (Activity Type) *</Label>
                <Select value={form.activity_type} onValueChange={(v) => setForm({ ...form, activity_type: v })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {activityTypes.map((a) => <SelectItem key={a} value={a}>{a}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div>
              <Label>Work Title / Summary *</Label>
              <Input
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                placeholder="e.g., Published Australia Subclass 189 Reel & replied to 12 DMs"
              />
            </div>

            <div>
              <Label>Detailed Notes / Caption / Work Done</Label>
              <textarea
                rows={3}
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
                placeholder="Describe what was posted, updated, or engaged on this platform..."
                className="w-full rounded-md border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#2a777a]"
              />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div className="md:col-span-2">
                <Label>Post / Proof URL</Label>
                <Input
                  value={form.post_url}
                  onChange={(e) => setForm({ ...form, post_url: e.target.value })}
                  placeholder="https://www.instagram.com/reel/..."
                />
              </div>
              <div>
                <Label>Date</Label>
                <Input
                  type="date"
                  value={form.activity_date}
                  onChange={(e) => setForm({ ...form, activity_date: e.target.value })}
                />
              </div>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-5 gap-2">
              <div>
                <Label className="text-xs">Reach / Views</Label>
                <Input type="number" min={0} value={form.reach} onChange={(e) => setForm({ ...form, reach: e.target.value })} />
              </div>
              <div>
                <Label className="text-xs">Likes</Label>
                <Input type="number" min={0} value={form.likes} onChange={(e) => setForm({ ...form, likes: e.target.value })} />
              </div>
              <div>
                <Label className="text-xs">Comments</Label>
                <Input type="number" min={0} value={form.comments} onChange={(e) => setForm({ ...form, comments: e.target.value })} />
              </div>
              <div>
                <Label className="text-xs">Shares</Label>
                <Input type="number" min={0} value={form.shares} onChange={(e) => setForm({ ...form, shares: e.target.value })} />
              </div>
              <div>
                <Label className="text-xs">Leads / DMs</Label>
                <Input type="number" min={0} value={form.leads_generated} onChange={(e) => setForm({ ...form, leads_generated: e.target.value })} />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <Label>Status</Label>
                <Select value={form.status} onValueChange={(v) => setForm({ ...form, status: v })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="published">Published (Counts toward KPI)</SelectItem>
                    <SelectItem value="scheduled">Scheduled</SelectItem>
                    <SelectItem value="in_progress">In Progress</SelectItem>
                    <SelectItem value="draft">Draft</SelectItem>
                  </SelectContent>
                </Select>
              </div>

              {isLeader && (
                <div>
                  <Label>Employee</Label>
                  <Select value={form.employee_id || 'self'} onValueChange={(v) => setForm({ ...form, employee_id: v === 'self' ? '' : v })}>
                    <SelectTrigger><SelectValue placeholder="Current User" /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="self">Current User (Me)</SelectItem>
                      {employees.map((e) => (
                        <SelectItem key={e.id} value={e.id}>{e.name || e.email}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <Button variant="outline" onClick={() => setModalOpen(false)}>Cancel</Button>
              <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" onClick={handleSave} disabled={saving}>
                {saving && <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />}
                {editingId ? 'Update Work Log' : 'Save & Update KPI'}
              </Button>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
