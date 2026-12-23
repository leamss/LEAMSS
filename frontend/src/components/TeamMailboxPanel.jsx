import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import {
  Mail,
  Inbox,
  Search,
  RefreshCw,
  CheckCircle2,
  Clock,
  UserPlus,
  AlertTriangle,
  Sliders,
  Plus,
  Trash2,
  Bell,
  ArrowRight,
  Shield,
  Sparkles,
  FileWarning,
  ExternalLink,
  ArrowRightLeft,
  Copy
} from 'lucide-react';
import MailboxMigrationRegister from '@/components/MailboxMigrationRegister';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const CATEGORIES = ['all', 'invitation', 'roi_outcome', 'rfi', 'login_code', 'receipt', 'expiry', 'correspondence'];
const STATUSES = ['all', 'new', 'in_progress', 'done'];

export default function TeamMailboxPanel({ cases = [], onSelectCase }) {
  const [activeTab, setActiveTab] = useState('my_today');
  const [loading, setLoading] = useState(false);
  const [teamAccessDenied, setTeamAccessDenied] = useState(false);

  // Team Mailbox state
  const [teamEmails, setTeamEmails] = useState([]);
  const [teamStats, setTeamStats] = useState({ total: 0, unread_count: 0, triage_count: 0, status_counts: {} });
  const [filters, setFilters] = useState({ status: 'all', category: 'all', assigned_to: 'all', search: '', unread_only: false });
  const [staffList, setStaffList] = useState([]);

  // Triage state
  const [triageEmails, setTriageEmails] = useState([]);
  const [triageModalOpen, setTriageModalOpen] = useState(false);
  const [selectedTriageEmail, setSelectedTriageEmail] = useState(null);
  const [triageTargetCaseId, setTriageTargetCaseId] = useState('');
  const [triageNotes, setTriageNotes] = useState('');
  const [triageSubmitting, setTriageSubmitting] = useState(false);

  // Assign modal state
  const [assignModalOpen, setAssignModalOpen] = useState(false);
  const [selectedAssignEmail, setSelectedAssignEmail] = useState(null);
  const [assignTargetUserId, setAssignTargetUserId] = useState('');

  // My Today state
  const [myToday, setMyToday] = useState({ alerts: [], unread_alerts: 0, tasks: [], pending_tasks: 0 });

  // Recognition Rules state
  const [rules, setRules] = useState([]);
  const [rulesCountryFilter, setRulesCountryFilter] = useState('ALL');
  const [newRuleModalOpen, setNewRuleModalOpen] = useState(false);
  const [newRuleForm, setNewRuleForm] = useState({
    country: 'AU',
    name: '',
    category: 'invitation',
    sender_patterns: '',
    subject_patterns: '',
    body_keywords: '',
    priority: 20,
  });

  // Client Mailboxes Directory state (Admin & Case Head only)
  const [directory, setDirectory] = useState({
    total_count: 0,
    active_count: 0,
    suspended_count: 0,
    webmail_ready_count: 0,
    mailboxes: [],
  });
  const [directorySearch, setDirectorySearch] = useState('');

  const currentUser = (() => {
    try {
      return JSON.parse(localStorage.getItem('user') || '{}');
    } catch {
      return {};
    }
  })();
  const userRole = (currentUser?.rbac_role || currentUser?.role || '').toLowerCase();
  const isAdmin = ['admin', 'admin_owner', 'super_admin', 'director'].includes(userRole);
  const isCaseHeadOrAdmin = isAdmin || ['case_head', 'case_manager_lead', 'operations_head'].includes(userRole);

  const getHeaders = () => ({
    headers: { Authorization: `Bearer ${localStorage.getItem('token')}` },
  });

  useEffect(() => {
    if (isCaseHeadOrAdmin) {
      setActiveTab('team');
    } else {
      setActiveTab('my_today');
    }
  }, [isCaseHeadOrAdmin]);

  const loadMyToday = useCallback(async () => {
    try {
      const res = await axios.get(`${API}/case-mailbox/my-today`, getHeaders());
      setMyToday(res.data || { alerts: [], unread_alerts: 0, tasks: [], pending_tasks: 0 });
    } catch (err) {
      console.error('Failed to load My Today mailbox alerts:', err);
    }
  }, []);

  const loadMailboxDirectory = useCallback(async () => {
    if (!isCaseHeadOrAdmin) return;
    try {
      const res = await axios.get(`${API}/case-mailbox/directory`, getHeaders());
      if (res.data) {
        setDirectory(res.data);
      }
    } catch (err) {
      console.error('Failed to load client mailbox directory:', err);
    }
  }, [isCaseHeadOrAdmin]);

  const loadTeamMailbox = useCallback(async () => {
    setLoading(true);
    try {
      const params = {};
      if (filters.status !== 'all') params.status = filters.status;
      if (filters.category !== 'all') params.category = filters.category;
      if (filters.assigned_to !== 'all') params.assigned_to = filters.assigned_to;
      if (filters.search.trim()) params.search = filters.search.trim();
      if (filters.unread_only) params.unread_only = true;

      const [tmRes, trRes, usersRes, rulesRes] = await Promise.all([
        axios.get(`${API}/team-mailbox`, { ...getHeaders(), params }),
        axios.get(`${API}/team-mailbox/triage`, getHeaders()).catch(() => ({ data: { triage_emails: [] } })),
        axios.get(`${API}/users`, getHeaders()).catch(() => ({ data: [] })),
        axios.get(`${API}/case-mailbox/recognition-rules`, getHeaders()).catch(() => ({ data: { rules: [] } })),
      ]);

      setTeamAccessDenied(false);
      setTeamEmails(tmRes.data?.emails || []);
      setTeamStats({
        total: tmRes.data?.total || 0,
        unread_count: tmRes.data?.unread_count || 0,
        triage_count: tmRes.data?.triage_count || 0,
        status_counts: tmRes.data?.status_counts || {},
      });
      setTriageEmails(trRes.data?.triage_emails || []);
      if (Array.isArray(usersRes.data)) {
        setStaffList(usersRes.data.filter((u) => u.role !== 'client'));
      }
      setRules(rulesRes.data?.rules || []);
    } catch (err) {
      if (err.response?.status === 403) {
        setTeamAccessDenied(true);
      } else {
        toast.error(err.response?.data?.detail || 'Failed to load Team Mailbox');
      }
    } finally {
      setLoading(false);
    }
  }, [filters]);

  useEffect(() => {
    loadMyToday();
    if (isCaseHeadOrAdmin) {
      loadTeamMailbox();
      loadMailboxDirectory();
    }
  }, [loadMyToday, loadTeamMailbox, loadMailboxDirectory, isCaseHeadOrAdmin]);

  const handleAssignEmail = async () => {
    if (!selectedAssignEmail || !assignTargetUserId) return;
    try {
      await axios.post(
        `${API}/team-mailbox/${selectedAssignEmail.id}/assign`,
        { assigned_to: assignTargetUserId },
        getHeaders()
      );
      toast.success('Email assigned to team member');
      setAssignModalOpen(false);
      setSelectedAssignEmail(null);
      setAssignTargetUserId('');
      loadTeamMailbox();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to assign email');
    }
  };

  const handleUpdateStatus = async (emailId, newStatus) => {
    try {
      await axios.post(`${API}/team-mailbox/${emailId}/status`, { status: newStatus }, getHeaders());
      toast.success(`Email marked as ${newStatus.replace('_', ' ')}`);
      loadTeamMailbox();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update status');
    }
  };

  const handleMatchTriage = async (e) => {
    e.preventDefault();
    if (!selectedTriageEmail || !triageTargetCaseId) {
      toast.error('Please select a target case');
      return;
    }
    setTriageSubmitting(true);
    try {
      await axios.post(
        `${API}/team-mailbox/triage/${selectedTriageEmail.id}/match`,
        { case_id: triageTargetCaseId, notes: triageNotes },
        getHeaders()
      );
      toast.success('Email manually filed to case and logged in audit trail!');
      setTriageModalOpen(false);
      setSelectedTriageEmail(null);
      setTriageTargetCaseId('');
      setTriageNotes('');
      loadTeamMailbox();
      loadMyToday();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to file email to case');
    } finally {
      setTriageSubmitting(false);
    }
  };

  const handleCreateRule = async (e) => {
    e.preventDefault();
    try {
      await axios.post(
        `${API}/case-mailbox/recognition-rules`,
        {
          country: newRuleForm.country.trim().toUpperCase(),
          name: newRuleForm.name.trim(),
          category: newRuleForm.category,
          sender_patterns: newRuleForm.sender_patterns.split(',').map((s) => s.trim()).filter(Boolean),
          subject_patterns: newRuleForm.subject_patterns.split(',').map((s) => s.trim()).filter(Boolean),
          body_keywords: newRuleForm.body_keywords.split(',').map((s) => s.trim()).filter(Boolean),
          priority: Number(newRuleForm.priority) || 20,
          is_active: true,
        },
        getHeaders()
      );
      toast.success('Recognition rule created!');
      setNewRuleModalOpen(false);
      setNewRuleForm({ country: 'AU', name: '', category: 'invitation', sender_patterns: '', subject_patterns: '', body_keywords: '', priority: 20 });
      loadTeamMailbox();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create recognition rule (Admin only)');
    }
  };

  const handleDeleteRule = async (ruleId) => {
    try {
      await axios.delete(`${API}/case-mailbox/recognition-rules/${ruleId}`, getHeaders());
      toast.success('Recognition rule deleted');
      loadTeamMailbox();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to delete rule');
    }
  };

  const categoryBadgeColor = (cat) => {
    if (cat === 'invitation') return 'bg-emerald-100 text-emerald-800';
    if (cat === 'roi_outcome') return 'bg-teal-100 text-teal-800';
    if (cat === 'login_code') return 'bg-amber-100 text-amber-800';
    if (cat === 'rfi') return 'bg-rose-100 text-rose-800';
    if (cat === 'receipt') return 'bg-blue-100 text-blue-800';
    if (cat === 'expiry') return 'bg-orange-100 text-orange-800';
    return 'bg-slate-100 text-slate-700';
  };

  return (
    <div className="space-y-5" data-testid="team-mailbox-panel">
      {/* Header & Tab Switcher */}
      <Card className="p-5 border-l-4 border-l-[#1F4D44]">
        <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
          <div>
            <h3 className="text-lg font-bold text-slate-900 flex items-center gap-2">
              <Mail className="h-5 w-5 text-[#1F4D44]" />
              <span>Case Mailbox Operations — My Today, Team Mailbox & Triage</span>
            </h3>
            <p className="text-xs text-slate-600 mt-0.5">
              Centralized government email triage, automated recognition alerts, and Case Head / Admin supervision.
            </p>
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <Button
              size="sm"
              variant={activeTab === 'my_today' ? 'default' : 'outline'}
              className={activeTab === 'my_today' ? 'bg-[#1F4D44] text-white' : ''}
              onClick={() => setActiveTab('my_today')}
            >
              <Bell className="h-3.5 w-3.5 mr-1.5" />
              My Today ({myToday.unread_alerts || 0})
            </Button>
            <Button
              size="sm"
              variant={activeTab === 'team' ? 'default' : 'outline'}
              className={activeTab === 'team' ? 'bg-[#1F4D44] text-white' : ''}
              onClick={() => { setActiveTab('team'); loadTeamMailbox(); }}
            >
              <Inbox className="h-3.5 w-3.5 mr-1.5" />
              Team Mailbox ({teamStats.unread_count || 0} unread)
            </Button>
            <Button
              size="sm"
              variant={activeTab === 'triage' ? 'default' : 'outline'}
              className={activeTab === 'triage' ? 'bg-amber-700 text-white hover:bg-amber-800' : ''}
              onClick={() => { setActiveTab('triage'); loadTeamMailbox(); }}
            >
              <FileWarning className="h-3.5 w-3.5 mr-1.5" />
              Triage Queue ({triageEmails.length})
            </Button>
            <Button
              size="sm"
              variant={activeTab === 'rules' ? 'default' : 'outline'}
              className={activeTab === 'rules' ? 'bg-[#1F4D44] text-white' : ''}
              onClick={() => { setActiveTab('rules'); loadTeamMailbox(); }}
            >
              <Sliders className="h-3.5 w-3.5 mr-1.5" />
              Recognition Rules ({rules.length})
            </Button>
            {isCaseHeadOrAdmin && (
              <Button
                size="sm"
                variant={activeTab === 'directory' ? 'default' : 'outline'}
                className={activeTab === 'directory' ? 'bg-blue-700 text-white hover:bg-blue-800' : 'border-blue-300 text-blue-800 hover:bg-blue-50'}
                onClick={() => { setActiveTab('directory'); loadMailboxDirectory(); }}
              >
                <Mail className="h-3.5 w-3.5 mr-1.5" />
                Client Mailboxes ({directory.total_count || 0})
              </Button>
            )}
            <Button
              size="sm"
              variant={activeTab === 'migration' ? 'default' : 'outline'}
              className={activeTab === 'migration' ? 'bg-teal-700 text-white hover:bg-teal-800' : ''}
              onClick={() => setActiveTab('migration')}
            >
              <ArrowRightLeft className="h-3.5 w-3.5 mr-1.5" />
              Migration Register
            </Button>
          </div>
        </div>
      </Card>

      {/* TAB 1: MY TODAY ALERTS & AUTO-CREATED MAILBOX TASKS */}
      {activeTab === 'my_today' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <Card className="p-5">
            <div className="flex items-center justify-between mb-3">
              <h4 className="font-bold text-sm text-slate-900 flex items-center gap-2">
                <Bell className="h-4 w-4 text-emerald-700" />
                <span>My Today — Case Mailbox Alerts</span>
              </h4>
              <Button size="sm" variant="ghost" className="h-7 px-2" onClick={loadMyToday}>
                <RefreshCw className="h-3.5 w-3.5" />
              </Button>
            </div>
            {myToday.alerts.length === 0 ? (
              <div className="text-center py-8 bg-slate-50 rounded border border-dashed text-xs text-slate-500">
                No new government email alerts on your My Today board.
              </div>
            ) : (
              <div className="space-y-2 max-h-[420px] overflow-y-auto">
                {myToday.alerts.map((al) => (
                  <div key={al.id} className="p-3 rounded-lg border border-slate-200 hover:bg-slate-50 flex items-center justify-between gap-3 text-xs">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 mb-0.5">
                        <Badge className={`text-[10px] uppercase ${categoryBadgeColor(al.category)}`}>
                          {(al.category || 'mail').replace('_', ' ')}
                        </Badge>
                        <span className="font-semibold text-slate-900 truncate">{al.title}</span>
                      </div>
                      <p className="text-slate-600">{al.message}</p>
                      <span className="text-[10px] text-slate-400">
                        {al.created_at ? new Date(al.created_at).toLocaleString() : ''}
                      </span>
                    </div>
                    {al.case_id && onSelectCase && (
                      <Button size="sm" variant="outline" className="h-7 text-xs shrink-0" onClick={() => onSelectCase(al.case_id)}>
                        Open Case <ArrowRight className="h-3 w-3 ml-1" />
                      </Button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>

          <Card className="p-5">
            <div className="flex items-center justify-between mb-3">
              <h4 className="font-bold text-sm text-slate-900 flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-amber-600" />
                <span>Auto-Created Mailbox Tasks ({myToday.pending_tasks || 0} pending)</span>
              </h4>
            </div>
            {myToday.tasks.length === 0 ? (
              <div className="text-center py-8 bg-slate-50 rounded border border-dashed text-xs text-slate-500">
                Recognized Invitations, ROIs, RFIs, and Expiry notices automatically generate action tasks here.
              </div>
            ) : (
              <div className="space-y-2 max-h-[420px] overflow-y-auto">
                {myToday.tasks.map((t) => (
                  <div key={t.id} className="p-3 rounded-lg border border-slate-200 hover:bg-slate-50 flex items-center justify-between gap-3 text-xs">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 mb-0.5">
                        <Badge className={t.priority === 'urgent' ? 'bg-rose-100 text-rose-800 text-[10px]' : 'bg-amber-100 text-amber-800 text-[10px]'}>
                          {t.priority}
                        </Badge>
                        <span className="font-semibold text-slate-900 truncate">{t.title}</span>
                      </div>
                      <p className="text-slate-600 text-[11px]">{t.description}</p>
                      <span className="text-[10px] text-slate-400">
                        Case: <strong>{t.case_number || t.case_id}</strong> &bull; Due: {t.due_date ? t.due_date.slice(0, 10) : '—'}
                      </span>
                    </div>
                    {t.case_id && onSelectCase && (
                      <Button size="sm" variant="outline" className="h-7 text-xs shrink-0" onClick={() => onSelectCase(t.case_id)}>
                        Open <ExternalLink className="h-3 w-3 ml-1" />
                      </Button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}

      {/* ACCESS GUARD FOR TEAM MAILBOX / TRIAGE / RULES */}
      {activeTab !== 'my_today' && (teamAccessDenied || !isCaseHeadOrAdmin) && (
        <Card className="p-8 text-center border-amber-200 bg-amber-50/40">
          <Shield className="h-10 w-10 text-amber-700 mx-auto mb-2" />
          <h4 className="font-bold text-slate-900 text-sm">Case Head or Admin Access Required</h4>
          <p className="text-xs text-slate-600 max-w-md mx-auto mt-1">
            Per Module M Section 7.6 governance, the global Team Mailbox, Triage Queue, and Recognition Rules are restricted to Case Head and Admin roles. Use the <strong>My Today</strong> tab above or open any assigned case&apos;s <strong>Case Mailbox &amp; Codes</strong> tab.
          </p>
        </Card>
      )}

      {/* TAB 2: TEAM MAILBOX (CASE HEAD / ADMIN) */}
      {activeTab === 'team' && !teamAccessDenied && isCaseHeadOrAdmin && (
        <div className="space-y-4">
          {/* KPI Summary Strip */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Card className="p-3.5">
              <p className="text-[11px] text-slate-500">Unread Emails</p>
              <p className="text-xl font-bold text-emerald-700">{teamStats.unread_count || 0}</p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] text-slate-500">New / Pending</p>
              <p className="text-xl font-bold text-amber-700">{teamStats.status_counts?.new || 0}</p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] text-slate-500">In Progress</p>
              <p className="text-xl font-bold text-blue-700">{teamStats.status_counts?.in_progress || 0}</p>
            </Card>
            <Card className="p-3.5">
              <p className="text-[11px] text-slate-500">Triage Queue</p>
              <p className="text-xl font-bold text-rose-700">{teamStats.triage_count || 0}</p>
            </Card>
          </div>

          {/* Filters */}
          <Card className="p-4">
            <div className="flex flex-wrap items-center gap-2 mb-4">
              <div className="relative flex-1 min-w-[200px]">
                <Input
                  placeholder="Search subject or sender..."
                  value={filters.search}
                  onChange={(e) => setFilters((p) => ({ ...p, search: e.target.value }))}
                  className="h-8 text-xs pl-7"
                />
                <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2 top-2.5" />
              </div>

              <Select value={filters.status} onValueChange={(v) => setFilters((p) => ({ ...p, status: v }))}>
                <SelectTrigger className="w-32 h-8 text-xs">
                  <SelectValue placeholder="Status" />
                </SelectTrigger>
                <SelectContent>
                  {STATUSES.map((s) => (
                    <SelectItem key={s} value={s} className="text-xs capitalize">{s.replace('_', ' ')}</SelectItem>
                  ))}
                </SelectContent>
              </Select>

              <Select value={filters.category} onValueChange={(v) => setFilters((p) => ({ ...p, category: v }))}>
                <SelectTrigger className="w-36 h-8 text-xs">
                  <SelectValue placeholder="Category" />
                </SelectTrigger>
                <SelectContent>
                  {CATEGORIES.map((c) => (
                    <SelectItem key={c} value={c} className="text-xs capitalize">{c.replace('_', ' ')}</SelectItem>
                  ))}
                </SelectContent>
              </Select>

              <Button
                size="sm"
                variant={filters.unread_only ? 'default' : 'outline'}
                className={`h-8 text-xs ${filters.unread_only ? 'bg-emerald-700 text-white' : ''}`}
                onClick={() => setFilters((p) => ({ ...p, unread_only: !p.unread_only }))}
              >
                Unread Only
              </Button>

              <Button size="sm" variant="outline" className="h-8 text-xs" onClick={loadTeamMailbox} disabled={loading}>
                <RefreshCw className={`h-3.5 w-3.5 mr-1 ${loading ? 'animate-spin' : ''}`} /> Refresh
              </Button>
            </div>

            {teamEmails.length === 0 ? (
              <div className="text-center py-10 bg-slate-50 rounded border border-dashed text-xs text-slate-500">
                No emails match your Team Mailbox filters.
              </div>
            ) : (
              <div className="divide-y divide-slate-100 rounded border border-slate-200 overflow-hidden">
                {teamEmails.map((em) => (
                  <div key={em.id} className="p-3 hover:bg-slate-50 flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs">
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Badge variant="outline" className="font-mono text-[10px] bg-slate-50">
                          {em.case_number || em.case_id}
                        </Badge>
                        <span className="font-semibold text-slate-900">{em.client_name}</span>
                        <Badge className={`text-[10px] uppercase ${categoryBadgeColor(em.category)}`}>
                          {em.category?.replace('_', ' ')}
                        </Badge>
                        <Badge variant="outline" className={`text-[10px] capitalize ${
                          em.status === 'done' ? 'border-emerald-300 text-emerald-700 bg-emerald-50' :
                          em.status === 'in_progress' ? 'border-blue-300 text-blue-700 bg-blue-50' :
                          'border-amber-300 text-amber-800 bg-amber-50'
                        }`}>
                          {em.status?.replace('_', ' ')}
                        </Badge>
                        {em.assigned_to_name && (
                          <span className="text-[11px] text-slate-500">Assigned: <strong>{em.assigned_to_name}</strong></span>
                        )}
                      </div>
                      <p className="font-medium text-slate-800 truncate">{em.subject}</p>
                      <p className="text-[11px] text-slate-500">
                        From: {em.from} &bull; {em.received_at ? new Date(em.received_at).toLocaleString() : ''}
                      </p>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                      <Button
                        size="sm"
                        variant="outline"
                        className="h-7 text-[11px]"
                        onClick={() => { setSelectedAssignEmail(em); setAssignTargetUserId(em.assigned_to || ''); setAssignModalOpen(true); }}
                      >
                        <UserPlus className="h-3 w-3 mr-1" /> Assign
                      </Button>
                      {em.status !== 'done' ? (
                        <Button
                          size="sm"
                          className="h-7 text-[11px] bg-emerald-700 hover:bg-emerald-800 text-white"
                          onClick={() => handleUpdateStatus(em.id, 'done')}
                        >
                          <CheckCircle2 className="h-3 w-3 mr-1" /> Mark Done
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="outline"
                          className="h-7 text-[11px]"
                          onClick={() => handleUpdateStatus(em.id, 'in_progress')}
                        >
                          Reopen
                        </Button>
                      )}
                      {em.case_id && onSelectCase && (
                        <Button size="sm" variant="ghost" className="h-7 text-[11px]" onClick={() => onSelectCase(em.case_id)}>
                          Case <ArrowRight className="h-3 w-3 ml-1" />
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}

      {/* TAB 3: TRIAGE QUEUE (UNMATCHED EMAILS) */}
      {activeTab === 'triage' && !teamAccessDenied && isCaseHeadOrAdmin && (
        <Card className="p-5">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h4 className="font-bold text-sm text-slate-900 flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                <span>Unmatched Inbound Emails — Triage Queue</span>
              </h4>
              <p className="text-xs text-slate-500">
                Emails that could not be matched automatically by address, reference number, or forwarding header wait here for manual filing (audit logged).
              </p>
            </div>
            <Button size="sm" variant="outline" className="h-8 text-xs" onClick={loadTeamMailbox}>
              <RefreshCw className="h-3.5 w-3.5 mr-1" /> Refresh
            </Button>
          </div>

          {triageEmails.length === 0 ? (
            <div className="text-center py-10 bg-emerald-50/40 rounded border border-dashed border-emerald-200 text-xs text-emerald-800">
              Triage Queue is clear! All inbound emails are matched to cases.
            </div>
          ) : (
            <div className="divide-y divide-slate-100 rounded border border-slate-200">
              {triageEmails.map((em) => (
                <div key={em.id} className="p-3.5 flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs">
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <Badge className="bg-rose-100 text-rose-800 text-[10px]">Unmatched</Badge>
                      <Badge className={`text-[10px] uppercase ${categoryBadgeColor(em.category)}`}>
                        {em.category?.replace('_', ' ')}
                      </Badge>
                      <span className="font-semibold text-slate-900">{em.from}</span>
                    </div>
                    <p className="font-medium text-slate-800">{em.subject}</p>
                    <div className="text-[11px] text-slate-500 flex items-center gap-3">
                      <span>To: {(em.to || []).join(', ')}</span>
                      <span>Received: {em.received_at ? new Date(em.received_at).toLocaleString() : '—'}</span>
                    </div>
                  </div>
                  <Button
                    size="sm"
                    className="bg-[#1F4D44] hover:bg-[#163832] text-white text-xs shrink-0"
                    onClick={() => { setSelectedTriageEmail(em); setTriageModalOpen(true); }}
                  >
                    File to Case
                  </Button>
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {/* TAB 4: ADMIN-CONFIGURABLE RECOGNITION RULES PER COUNTRY */}
      {activeTab === 'rules' && !teamAccessDenied && isCaseHeadOrAdmin && (
        <Card className="p-5">
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3 mb-4">
            <div>
              <h4 className="font-bold text-sm text-slate-900 flex items-center gap-2">
                <Sliders className="h-4 w-4 text-[#1F4D44]" />
                <span>Per-Country Email Recognition Rules</span>
              </h4>
              <p className="text-xs text-slate-500">
                Sender &amp; subject patterns configured per country. Recognized emails create timeline events, tasks, and My Today alerts automatically.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Select value={rulesCountryFilter} onValueChange={setRulesCountryFilter}>
                <SelectTrigger className="w-28 h-8 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="ALL" className="text-xs">All Countries</SelectItem>
                  <SelectItem value="AU" className="text-xs">AU</SelectItem>
                  <SelectItem value="CA" className="text-xs">CA</SelectItem>
                  <SelectItem value="GLOBAL" className="text-xs">GLOBAL</SelectItem>
                </SelectContent>
              </Select>
              {isAdmin && (
                <Button size="sm" className="bg-[#1F4D44] hover:bg-[#163832] text-white text-xs h-8" onClick={() => setNewRuleModalOpen(true)}>
                  <Plus className="h-3.5 w-3.5 mr-1" /> Add Rule
                </Button>
              )}
            </div>
          </div>

          <div className="divide-y divide-slate-100 rounded border border-slate-200">
            {rules
              .filter((r) => rulesCountryFilter === 'ALL' || r.country === rulesCountryFilter)
              .map((rule) => (
                <div key={rule.id} className="p-3 flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <Badge variant="outline" className="font-mono text-[10px] font-bold">{rule.country}</Badge>
                      <Badge className={`text-[10px] uppercase ${categoryBadgeColor(rule.category)}`}>
                        {rule.category?.replace('_', ' ')}
                      </Badge>
                      <span className="font-semibold text-slate-900">{rule.name}</span>
                      <span className="text-[10px] text-slate-400">Priority {rule.priority}</span>
                    </div>
                    <div className="text-[11px] text-slate-600">
                      <span>Senders: <code>{(rule.sender_patterns || []).join(', ') || '*'}</code></span>
                      <span className="mx-2">&bull;</span>
                      <span>Subjects: <code>{(rule.subject_patterns || []).join(', ') || '—'}</code></span>
                    </div>
                  </div>
                  {isAdmin && (
                    <Button size="sm" variant="ghost" className="text-rose-600 hover:text-rose-800 h-7 px-2" onClick={() => handleDeleteRule(rule.id)}>
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  )}
                </div>
              ))}
          </div>
        </Card>
      )}

      {/* TAB: CLIENT MAILBOXES DIRECTORY (ADMIN & CASE HEAD ONLY) */}
      {activeTab === 'directory' && isCaseHeadOrAdmin && (
        <Card className="p-5 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h4 className="font-bold text-sm text-slate-900 flex items-center gap-2">
                <Mail className="h-4 w-4 text-blue-700" />
                <span>All Created Client Case Mailboxes Directory</span>
              </h4>
              <p className="text-xs text-slate-500 mt-0.5">
                Live count &amp; list of every client email ID allocated on LEAMSS (stored in Vault; never listed on AWS SES Identities).
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <Input
                  placeholder="Search client, email, case..."
                  value={directorySearch}
                  onChange={(e) => setDirectorySearch(e.target.value)}
                  className="h-8 pl-8 text-xs w-56"
                />
              </div>
              <Button size="sm" variant="outline" className="h-8 text-xs" onClick={loadMailboxDirectory}>
                <RefreshCw className="h-3.5 w-3.5 mr-1" /> Refresh
              </Button>
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div className="p-3 rounded-lg border bg-blue-50/70 border-blue-200">
              <div className="text-[11px] text-blue-800 font-medium">Total Created Mailboxes</div>
              <div className="text-2xl font-bold text-blue-950">{directory.total_count || 0}</div>
            </div>
            <div className="p-3 rounded-lg border bg-emerald-50/70 border-emerald-200">
              <div className="text-[11px] text-emerald-800 font-medium">Active Mailboxes</div>
              <div className="text-2xl font-bold text-emerald-950">{directory.active_count || 0}</div>
            </div>
            <div className="p-3 rounded-lg border bg-indigo-50/70 border-indigo-200">
              <div className="text-[11px] text-indigo-800 font-medium">/webmail Login Ready</div>
              <div className="text-2xl font-bold text-indigo-950">{directory.webmail_ready_count || 0}</div>
            </div>
            <div className="p-3 rounded-lg border bg-slate-50 border-slate-200">
              <div className="text-[11px] text-slate-600 font-medium">Suspended</div>
              <div className="text-2xl font-bold text-slate-900">{directory.suspended_count || 0}</div>
            </div>
          </div>

          {(() => {
            const q = directorySearch.trim().toLowerCase();
            const filtered = (directory.mailboxes || []).filter((mb) => {
              if (!q) return true;
              return (
                (mb.address || '').toLowerCase().includes(q) ||
                (mb.client_name || '').toLowerCase().includes(q) ||
                (mb.case_number || '').toLowerCase().includes(q) ||
                (mb.forward_to_emails || []).join(',').toLowerCase().includes(q)
              );
            });
            if (filtered.length === 0) {
              return (
                <div className="text-center py-8 bg-slate-50 rounded border border-dashed text-xs text-slate-500">
                  No client mailboxes match your filter.
                </div>
              );
            }
            return (
              <div className="overflow-x-auto border rounded-lg">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 border-b text-slate-600">
                    <tr>
                      <th className="py-2.5 px-3 font-semibold">Case #</th>
                      <th className="py-2.5 px-3 font-semibold">Client Name</th>
                      <th className="py-2.5 px-3 font-semibold">Client Case Email ID</th>
                      <th className="py-2.5 px-3 font-semibold">Forwarded To Case Managers</th>
                      <th className="py-2.5 px-3 font-semibold">Status</th>
                      <th className="py-2.5 px-3 font-semibold text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filtered.map((mb) => (
                      <tr key={mb.id} className="hover:bg-slate-50/70">
                        <td className="py-2.5 px-3 font-mono text-slate-700">{mb.case_number}</td>
                        <td className="py-2.5 px-3 font-medium text-slate-900">{mb.client_name}</td>
                        <td className="py-2.5 px-3">
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono font-semibold text-blue-900">{mb.address}</span>
                            <button
                              type="button"
                              onClick={() => {
                                navigator.clipboard.writeText(mb.address || '');
                                toast.success(`Copied ${mb.address}`);
                              }}
                              className="text-slate-400 hover:text-slate-700"
                              title="Copy email"
                            >
                              <Copy className="h-3 w-3" />
                            </button>
                          </div>
                        </td>
                        <td className="py-2.5 px-3">
                          {(mb.forward_to_emails || []).length > 0 ? (
                            <div className="flex flex-wrap gap-1">
                              {mb.forward_to_emails.map((fe) => (
                                <span key={fe} className="px-1.5 py-0.5 rounded bg-emerald-50 border border-emerald-200 text-emerald-800 font-mono text-[10px]">
                                  {fe}
                                </span>
                              ))}
                            </div>
                          ) : (
                            <span className="text-slate-400">None assigned</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3">
                          <div className="flex items-center gap-1">
                            <Badge className={mb.status === 'active' ? 'bg-emerald-600 text-white text-[10px]' : 'bg-slate-200 text-slate-700 text-[10px]'}>
                              {mb.status}
                            </Badge>
                            {mb.has_mailbox_password && (
                              <Badge variant="outline" className="border-blue-300 text-blue-800 bg-blue-50 text-[10px]">
                                /webmail
                              </Badge>
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-right">
                          <div className="flex items-center justify-end gap-1.5">
                            <a
                              href={`/webmail?email=${encodeURIComponent(mb.address || '')}`}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center gap-1 px-2 py-1 rounded border border-blue-300 text-blue-800 hover:bg-blue-50 text-[11px] font-medium"
                            >
                              <ExternalLink className="h-3 w-3" /> Webmail
                            </a>
                            {mb.case_id && onSelectCase && (
                              <Button size="sm" variant="outline" className="h-7 text-[11px]" onClick={() => onSelectCase(mb.case_id)}>
                                Open Case
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })()}
        </Card>
      )}

      {/* TAB 5: MAILBOX MIGRATION REGISTER (SECTION 7.8 / PROMPT 4E) */}
      {activeTab === 'migration' && !teamAccessDenied && isCaseHeadOrAdmin && (
        <MailboxMigrationRegister cases={cases} />
      )}

      {/* MODAL: ASSIGN TEAM MAILBOX EMAIL */}
      <Dialog open={assignModalOpen} onOpenChange={setAssignModalOpen}>
        <DialogContent className="max-w-sm">
          <DialogHeader>
            <DialogTitle className="text-sm">Assign Email to Team Member</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 text-xs mt-2">
            <p className="text-slate-600 truncate"><strong>Email:</strong> {selectedAssignEmail?.subject}</p>
            <div>
              <Label className="text-xs">Select Staff Member</Label>
              <Select value={assignTargetUserId} onValueChange={setAssignTargetUserId}>
                <SelectTrigger className="mt-1 text-xs">
                  <SelectValue placeholder="Choose person..." />
                </SelectTrigger>
                <SelectContent>
                  {staffList.map((u) => (
                    <SelectItem key={u.id} value={u.id} className="text-xs">
                      {u.full_name || u.name || u.email} ({u.role})
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <DialogFooter>
              <Button variant="outline" size="sm" onClick={() => setAssignModalOpen(false)}>Cancel</Button>
              <Button size="sm" className="bg-[#1F4D44] text-white" onClick={handleAssignEmail} disabled={!assignTargetUserId}>
                Confirm Assignment
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>

      {/* MODAL: MANUAL TRIAGE FILING TO CASE */}
      <Dialog open={triageModalOpen} onOpenChange={setTriageModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm">File Unmatched Email to Case</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleMatchTriage} className="space-y-3 text-xs mt-2">
            <div className="p-2.5 rounded bg-slate-50 border text-[11px]">
              <p className="font-semibold text-slate-900">{selectedTriageEmail?.subject}</p>
              <p className="text-slate-500">From: {selectedTriageEmail?.from}</p>
            </div>
            <div>
              <Label className="text-xs">Target Case</Label>
              <Select value={triageTargetCaseId} onValueChange={setTriageTargetCaseId}>
                <SelectTrigger className="mt-1 text-xs">
                  <SelectValue placeholder="Select a case..." />
                </SelectTrigger>
                <SelectContent>
                  {cases.map((c) => (
                    <SelectItem key={c.id} value={c.id} className="text-xs">
                      {c.case_id || c.id} — {c.client_name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Audit Notes (optional)</Label>
              <Input
                placeholder="Reason for manual filing..."
                value={triageNotes}
                onChange={(e) => setTriageNotes(e.target.value)}
                className="mt-1 text-xs"
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" size="sm" onClick={() => setTriageModalOpen(false)}>Cancel</Button>
              <Button type="submit" size="sm" className="bg-[#1F4D44] text-white" disabled={triageSubmitting}>
                {triageSubmitting ? 'Filing...' : 'Confirm & File to Case'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: ADD ADMIN RECOGNITION RULE */}
      <Dialog open={newRuleModalOpen} onOpenChange={setNewRuleModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm">Add Country Email Recognition Rule</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreateRule} className="space-y-3 text-xs mt-2">
            <div className="grid grid-cols-2 gap-2">
              <div>
                <Label className="text-xs">Country Code</Label>
                <Input
                  required
                  placeholder="AU, CA, UK, GLOBAL"
                  value={newRuleForm.country}
                  onChange={(e) => setNewRuleForm((p) => ({ ...p, country: e.target.value }))}
                  className="mt-1 text-xs"
                />
              </div>
              <div>
                <Label className="text-xs">Category Label</Label>
                <Select value={newRuleForm.category} onValueChange={(v) => setNewRuleForm((p) => ({ ...p, category: v }))}>
                  <SelectTrigger className="mt-1 text-xs"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {CATEGORIES.filter((c) => c !== 'all').map((c) => (
                      <SelectItem key={c} value={c} className="text-xs capitalize">{c.replace('_', ' ')}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div>
              <Label className="text-xs">Rule Name</Label>
              <Input
                required
                placeholder="e.g., UK – Home Office Biometrics Invitation"
                value={newRuleForm.name}
                onChange={(e) => setNewRuleForm((p) => ({ ...p, name: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>
            <div>
              <Label className="text-xs">Sender Patterns (comma-separated)</Label>
              <Input
                placeholder="homeoffice.gov.uk, gov.uk"
                value={newRuleForm.sender_patterns}
                onChange={(e) => setNewRuleForm((p) => ({ ...p, sender_patterns: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>
            <div>
              <Label className="text-xs">Subject Patterns (comma-separated)</Label>
              <Input
                required
                placeholder="biometric enrolment, invitation"
                value={newRuleForm.subject_patterns}
                onChange={(e) => setNewRuleForm((p) => ({ ...p, subject_patterns: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" size="sm" onClick={() => setNewRuleModalOpen(false)}>Cancel</Button>
              <Button type="submit" size="sm" className="bg-[#1F4D44] text-white">Save Rule</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
