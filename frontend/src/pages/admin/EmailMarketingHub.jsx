import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import {
  Mail, Plus, Send, Trash2, Edit, Copy, Eye, BarChart3, Users,
  MousePointerClick, MailOpen, Ban, ArrowLeft, Search, Monitor,
  Smartphone, Sparkles, CheckCircle2, Clock, AlertTriangle, Loader2,
  FlaskConical, RefreshCw, Upload, Filter, Layers,
} from 'lucide-react';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const TEMPLATE_PRESETS = [
  {
    key: 'pr_update',
    label: 'Australia PR Pathway Update',
    subject: 'Important Australia PR Update for You, {{first_name}}',
    preheader: 'New state nomination quotas & priority occupations are open.',
    body: `Dear {{name}},

Great news for your Australian migration plans! Several Australian states have opened new nomination allocations for skilled professionals across IT, Engineering, Healthcare, and Trade occupations.

If you haven't completed your updated points & ANZSCO pre-assessment yet, now is the ideal time to lock in your strategy before the next invitation round.

Reply to this email or log in to your LEAMSS portal to book a 1-on-1 strategy session with our migration team.

Warm regards,
LEAMSS Migration Advisory`,
  },
  {
    key: 'special_offer',
    label: 'Limited-Time Fee Offer',
    subject: '{{first_name}}, Unlock Your Special LEAMSS Migration Offer',
    preheader: 'Limited promotional slots available this week.',
    body: `Hi {{first_name}},

We are offering a limited-time fee benefit on our End-to-End Australia PR & Skills Assessment packages for eligible profiles.

What's included:
• Complete ANZSCO & Skills Assessment documentation
• EOI & State Nomination strategy
• Dedicated Case Manager support

Book your consultation before slots close this Friday.

Best regards,
LEAMSS Team`,
  },
  {
    key: 'lead_followup',
    label: 'Lead Follow-Up & Free Check',
    subject: 'Quick follow-up on your migration enquiry, {{first_name}}',
    preheader: 'Get your complimentary eligibility score in 2 minutes.',
    body: `Hello {{name}},

Thank you for connecting with LEAMSS! We noticed you were exploring migration pathways and wanted to share a quick way to check your current eligibility score.

Our team can evaluate your qualifications, work experience, and English score to give you a clear roadmap.

Simply reply with your preferred time for a quick call, and our advisor will reach out.

Warm regards,
LEAMSS Advisory`,
  },
  {
    key: 'partner_newsletter',
    label: 'Partner Network Digest',
    subject: 'LEAMSS Partner Digest — Latest Commission & Policy Updates',
    preheader: 'New tools, faster pre-assessments, and partner incentives.',
    body: `Dear {{name}},

Thank you for being a valued LEAMSS Partner. Here are this month's highlights:

1. Faster Pre-Assessment turnaround for Subclass 189/190/491 profiles
2. Updated Occupation Master & State Nomination eligibility insights
3. Priority partner support desk for active referrals

Log in to your Partner Portal to submit new leads and track commissions in real time.

Best regards,
LEAMSS Partner Success Team`,
  },
];

const PLACEHOLDERS = [
  { token: '{{name}}', label: 'Full Name' },
  { token: '{{first_name}}', label: 'First Name' },
  { token: '{{email}}', label: 'Email' },
  { token: '{{unsubscribe_url}}', label: 'Unsubscribe Link' },
];

const EMPTY_FILTERS = {
  lead_status: 'all',
  source: 'all',
  category: 'all',
  country: 'all',
  navratri_status: 'all',
  pa_stage: 'all',
  case_status: 'all',
};

const BADGE_BORDER_MAP = {
  emerald: 'border-l-emerald-500',
  indigo: 'border-l-indigo-500',
  blue: 'border-l-blue-500',
  purple: 'border-l-purple-500',
  teal: 'border-l-teal-500',
  rose: 'border-l-rose-500',
  amber: 'border-l-amber-500',
  violet: 'border-l-violet-500',
  cyan: 'border-l-cyan-500',
  slate: 'border-l-slate-500',
};

const CRM_CATEGORY_FALLBACK = [
  { key: 'PR', label: 'PR (Permanent Residency)', description: '189/190/491, Express Entry, PNP', badge_color: 'emerald' },
  { key: 'TR', label: 'TR (Temporary Residency)', description: '482/485, work & temp visas', badge_color: 'indigo' },
  { key: 'Work', label: 'Work Visas', description: 'Employer-sponsored, Skilled Worker', badge_color: 'blue' },
  { key: 'Study', label: 'Study Visas', description: 'Subclass 500, Study Permit', badge_color: 'purple' },
  { key: 'Tourist', label: 'Tourist / Visitor', description: 'Subclass 600, Standard Visitor', badge_color: 'teal' },
  { key: 'Family', label: 'Family / Partner', description: 'Spouse, partner & parent visas', badge_color: 'rose' },
  { key: 'General', label: 'General Enquiries', description: 'Consultations & evaluations', badge_color: 'amber' },
  { key: 'Registered', label: 'Registered Users', description: 'Website signups & profile logins', badge_color: 'violet' },
  { key: 'Atlas', label: 'Migration Atlas', description: 'ANZSCO/NOC & points calculator', badge_color: 'cyan' },
];

const EMPTY_FORM = {
  id: null,
  name: '',
  from_name: 'LEAMSS',
  subject: '',
  preheader: '',
  body: '',
  target_audience: 'all',
  audience_filters: { ...EMPTY_FILTERS },
  custom_emails_text: '',
  scheduled_at: '',
};

const STATUS_STYLE = {
  draft: 'bg-slate-100 text-slate-700 border-slate-200',
  scheduled: 'bg-amber-50 text-amber-700 border-amber-200',
  sent: 'bg-emerald-50 text-emerald-700 border-emerald-200',
};

export default function EmailMarketingHub() {
  const navigate = useNavigate();
  const token = localStorage.getItem('token');
  const auth = useMemo(() => ({ headers: { Authorization: `Bearer ${token}` } }), [token]);

  const [tab, setTab] = useState('campaigns');
  const [loading, setLoading] = useState(true);
  const [campaigns, setCampaigns] = useState([]);
  const [stats, setStats] = useState({
    total_campaigns: 0,
    sent_campaigns: 0,
    draft_campaigns: 0,
    total_recipients: 0,
    total_opened: 0,
    total_clicked: 0,
    total_unsubscribed: 0,
    open_rate: 0,
    click_rate: 0,
    email_provider_configured: false,
  });
  const [unsubscribes, setUnsubscribes] = useState([]);
  const [segments, setSegments] = useState(null);
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');

  // Builder state
  const [form, setForm] = useState(EMPTY_FORM);
  const [previewMode, setPreviewMode] = useState('desktop');
  const [audiencePreview, setAudiencePreview] = useState({ count: 0, sample: [], unsubscribed_excluded: 0 });
  const [saving, setSaving] = useState(false);
  const [sendingId, setSendingId] = useState(null);

  // Modals
  const [testModal, setTestModal] = useState({ open: false, campaignId: null, email: '' });
  const [sendingTest, setSendingTest] = useState(false);
  const [analyticsModal, setAnalyticsModal] = useState({ open: false, campaign: null, loading: false });
  const [newUnsubEmail, setNewUnsubEmail] = useState('');
  const [newUnsubReason, setNewUnsubReason] = useState('');

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [campRes, statsRes, unsubRes, segRes] = await Promise.all([
        axios.get(`${API}/campaigns/`, auth),
        axios.get(`${API}/campaigns/stats/overview`, auth),
        axios.get(`${API}/campaigns/unsubscribes`, auth),
        axios.get(`${API}/campaigns/audience/segments`, auth).catch(() => ({ data: null })),
      ]);
      setCampaigns(Array.isArray(campRes.data) ? campRes.data : []);
      setStats(statsRes.data || {});
      setUnsubscribes(Array.isArray(unsubRes.data) ? unsubRes.data : []);
      if (segRes?.data) setSegments(segRes.data);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load email marketing data');
    } finally {
      setLoading(false);
    }
  }, [auth]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // Live audience preview when target_audience changes in builder
  useEffect(() => {
    if (tab !== 'builder') return;
    if (form.target_audience === 'custom') {
      const parsed = form.custom_emails_text
        .split(/[\n,;]+/)
        .map((s) => s.trim())
        .filter((s) => s.includes('@'));
      setAudiencePreview({
        count: parsed.length,
        unsubscribed_excluded: 0,
        sample: parsed.slice(0, 6).map((email) => ({ email, name: email.split('@')[0] })),
      });
      return;
    }
    let cancelled = false;
    const f = form.audience_filters || {};
    axios
      .get(`${API}/campaigns/audience/preview`, {
        ...auth,
        params: {
          target_audience: form.target_audience,
          lead_status: f.lead_status,
          source: f.source,
          category: f.category,
          country: f.country,
          navratri_status: f.navratri_status,
          pa_stage: f.pa_stage,
          case_status: f.case_status,
        },
      })
      .then((res) => {
        if (!cancelled) setAudiencePreview(res.data);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [tab, form.target_audience, form.audience_filters, form.custom_emails_text, auth]);

  const dynamicCategories = useMemo(() => {
    if (Array.isArray(segments?.lead_category_list) && segments.lead_category_list.length > 0) {
      return segments.lead_category_list;
    }
    return CRM_CATEGORY_FALLBACK.map((c) => ({
      ...c,
      count: segments?.lead_categories?.[c.key] ?? 0,
    }));
  }, [segments]);

  const filteredCampaigns = useMemo(() => {
    const q = search.trim().toLowerCase();
    return campaigns.filter((c) => {
      if (statusFilter !== 'all' && c.status !== statusFilter) return false;
      if (!q) return true;
      return (
        (c.name || '').toLowerCase().includes(q) ||
        (c.subject || '').toLowerCase().includes(q)
      );
    });
  }, [campaigns, search, statusFilter]);

  const openNewBuilder = (presetAudience = 'all', presetFilters = {}) => {
    setForm({
      ...EMPTY_FORM,
      target_audience: presetAudience,
      audience_filters: { ...EMPTY_FILTERS, ...presetFilters },
    });
    setTab('builder');
  };

  const openEditBuilder = (c) => {
    setForm({
      id: c.id,
      name: c.name || '',
      from_name: c.from_name || 'LEAMSS',
      subject: c.subject || '',
      preheader: c.preheader || '',
      body: c.body || '',
      target_audience: c.target_audience || 'all',
      audience_filters: { ...EMPTY_FILTERS, ...(c.audience_filters || {}) },
      custom_emails_text: Array.isArray(c.custom_emails)
        ? c.custom_emails.map((x) => (typeof x === 'string' ? x : x.email)).join('\n')
        : '',
      scheduled_at: c.scheduled_at ? c.scheduled_at.slice(0, 16) : '',
    });
    setTab('builder');
  };

  const handleCsvUpload = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result || '');
      const matches = text.match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/gi) || [];
      const unique = Array.from(new Set(matches.map((m) => m.trim())));
      if (unique.length === 0) {
        toast.error('No valid email addresses found in file');
        return;
      }
      setForm((prev) => ({
        ...prev,
        target_audience: 'custom',
        custom_emails_text: unique.join('\n'),
      }));
      toast.success(`Imported ${unique.length} unique emails from ${file.name}`);
    };
    reader.readAsText(file);
    e.target.value = '';
  };

  const applyPreset = (key) => {
    const preset = TEMPLATE_PRESETS.find((p) => p.key === key);
    if (!preset) return;
    setForm((prev) => ({
      ...prev,
      name: prev.name || preset.label,
      subject: preset.subject,
      preheader: preset.preheader,
      body: preset.body,
    }));
    toast.success(`Loaded "${preset.label}" template`);
  };

  const insertPlaceholder = (tokenStr) => {
    setForm((prev) => ({ ...prev, body: `${prev.body}${prev.body ? ' ' : ''}${tokenStr}` }));
  };

  const saveCampaign = async (andSend = false) => {
    if (!form.name.trim() || !form.subject.trim() || !form.body.trim()) {
      toast.error('Please enter Campaign Name, Subject, and Body');
      return;
    }
    setSaving(true);
    try {
      const customEmails =
        form.target_audience === 'custom'
          ? form.custom_emails_text
              .split(/[\n,;]+/)
              .map((s) => s.trim())
              .filter((s) => s.includes('@'))
          : [];

      const payload = {
        name: form.name.trim(),
        from_name: form.from_name.trim() || 'LEAMSS',
        subject: form.subject.trim(),
        preheader: form.preheader.trim(),
        body: form.body,
        target_audience: form.target_audience,
        audience_filters: form.audience_filters || {},
        custom_emails: customEmails,
        scheduled_at: form.scheduled_at ? new Date(form.scheduled_at).toISOString() : null,
      };

      let campaignId = form.id;
      if (campaignId) {
        await axios.put(`${API}/campaigns/${campaignId}`, payload, auth);
      } else {
        const res = await axios.post(`${API}/campaigns/`, payload, auth);
        campaignId = res.data.id;
      }

      if (andSend) {
        setSendingId(campaignId);
        const sendRes = await axios.post(`${API}/campaigns/${campaignId}/send`, {}, auth);
        toast.success(sendRes.data.message || 'Campaign sent!');
      } else {
        toast.success(form.id ? 'Campaign updated' : 'Campaign saved as draft');
      }

      setForm(EMPTY_FORM);
      setTab('campaigns');
      await loadAll();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save campaign');
    } finally {
      setSaving(false);
      setSendingId(null);
    }
  };

  const handleSendCampaign = async (c) => {
    if (!window.confirm(`Send "${c.name}" to ${c.target_audience} audience now?`)) return;
    setSendingId(c.id);
    try {
      const res = await axios.post(`${API}/campaigns/${c.id}/send`, {}, auth);
      toast.success(res.data.message || 'Campaign sent!');
      await loadAll();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to send campaign');
    } finally {
      setSendingId(null);
    }
  };

  const handleDuplicate = async (id) => {
    try {
      await axios.post(`${API}/campaigns/${id}/duplicate`, {}, auth);
      toast.success('Campaign duplicated');
      await loadAll();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Duplicate failed');
    }
  };

  const handleDelete = async (id) => {
    if (!window.confirm('Delete this campaign and its delivery logs?')) return;
    try {
      await axios.delete(`${API}/campaigns/${id}`, auth);
      toast.success('Campaign deleted');
      await loadAll();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Delete failed');
    }
  };

  const handleSendTest = async () => {
    if (!testModal.email.trim()) {
      toast.error('Enter a test email address');
      return;
    }
    setSendingTest(true);
    try {
      const res = await axios.post(
        `${API}/campaigns/${testModal.campaignId}/send-test`,
        { email: testModal.email.trim() },
        auth
      );
      toast.success(res.data.message || 'Test email sent');
      setTestModal({ open: false, campaignId: null, email: '' });
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to send test email');
    } finally {
      setSendingTest(false);
    }
  };

  const openAnalytics = async (c) => {
    setAnalyticsModal({ open: true, campaign: c, loading: true });
    try {
      const res = await axios.get(`${API}/campaigns/${c.id}`, auth);
      setAnalyticsModal({ open: true, campaign: res.data, loading: false });
    } catch {
      setAnalyticsModal({ open: true, campaign: c, loading: false });
    }
  };

  const handleAddUnsubscribe = async (e) => {
    e.preventDefault();
    if (!newUnsubEmail.trim()) return;
    try {
      await axios.post(
        `${API}/campaigns/unsubscribes`,
        { email: newUnsubEmail.trim(), reason: newUnsubReason.trim() || 'Admin suppression' },
        auth
      );
      toast.success('Email added to suppression list');
      setNewUnsubEmail('');
      setNewUnsubReason('');
      await loadAll();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to add email');
    }
  };

  const handleRemoveUnsubscribe = async (email) => {
    try {
      await axios.delete(`${API}/campaigns/unsubscribes/${encodeURIComponent(email)}`, auth);
      toast.success('Email re-subscribed');
      await loadAll();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to remove');
    }
  };

  // Render live preview with sample values
  const previewSubject = (form.subject || 'Your email subject line')
    .replace(/\{\{?name\}?\}/g, 'Aarav Sharma')
    .replace(/\{\{?first_name\}?\}/g, 'Aarav')
    .replace(/\{\{?email\}?\}/g, 'aarav@example.com');

  const previewBody = (form.body || 'Start typing your email message on the left to see a live branded preview...')
    .replace(/\{\{?name\}?\}/g, 'Aarav Sharma')
    .replace(/\{\{?first_name\}?\}/g, 'Aarav')
    .replace(/\{\{?email\}?\}/g, 'aarav@example.com')
    .replace(/\{\{?unsubscribe_url\}?\}/g, '#unsubscribe');

  return (
    <div className="min-h-screen bg-slate-50 p-4 md:p-6">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Top Bar */}
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-center gap-3">
            <Button variant="outline" size="sm" onClick={() => navigate('/admin')}>
              <ArrowLeft className="h-4 w-4 mr-1" /> Admin
            </Button>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-2xl font-bold text-slate-900">Email Marketing Studio</h1>
                <Badge
                  variant="outline"
                  className={
                    stats.email_provider_configured
                      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                      : 'bg-amber-50 text-amber-700 border-amber-200'
                  }
                >
                  {stats.email_provider_configured ? 'Live Delivery (Resend)' : 'Preview Mode (No RESEND_API_KEY)'}
                </Badge>
              </div>
              <p className="text-sm text-slate-500">
                Create segmented campaigns, personalize with variables, track opens &amp; clicks, and manage unsubscribes.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={loadAll} disabled={loading}>
              <RefreshCw className={`h-4 w-4 mr-1 ${loading ? 'animate-spin' : ''}`} /> Refresh
            </Button>
            <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" onClick={openNewBuilder}>
              <Plus className="h-4 w-4 mr-2" /> New Campaign
            </Button>
          </div>
        </div>

        {/* KPI Cards */}
        <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
          {[
            { label: 'Total Campaigns', value: stats.total_campaigns, icon: Mail, color: 'text-[#2a777a] bg-[#2a777a]/10' },
            { label: 'Sent', value: stats.sent_campaigns, icon: CheckCircle2, color: 'text-emerald-600 bg-emerald-50' },
            { label: 'Recipients', value: stats.total_recipients, icon: Users, color: 'text-blue-600 bg-blue-50' },
            { label: 'Open Rate', value: `${stats.open_rate ?? 0}%`, icon: MailOpen, color: 'text-indigo-600 bg-indigo-50' },
            { label: 'Click Rate', value: `${stats.click_rate ?? 0}%`, icon: MousePointerClick, color: 'text-orange-600 bg-orange-50' },
            { label: 'Unsubscribed', value: stats.total_unsubscribed, icon: Ban, color: 'text-rose-600 bg-rose-50' },
          ].map((k) => (
            <Card key={k.label} className="p-4 border-slate-200">
              <div className={`h-8 w-8 rounded-lg flex items-center justify-center ${k.color} mb-2`}>
                <k.icon className="h-4 w-4" />
              </div>
              <p className="text-xl font-bold text-slate-800 tabular-nums">{k.value}</p>
              <p className="text-xs text-slate-500">{k.label}</p>
            </Card>
          ))}
        </div>

        {/* Navigation Tabs */}
        <div className="flex items-center gap-2 border-b border-slate-200 pb-2 flex-wrap">
          {[
            { id: 'campaigns', label: 'Campaigns', icon: Mail },
            { id: 'builder', label: form.id ? 'Edit Campaign' : 'Campaign Builder', icon: Sparkles },
            { id: 'audiences', label: 'CRM Audiences', icon: Layers },
            { id: 'unsubscribes', label: `Suppression List (${unsubscribes.length})`, icon: Ban },
          ].map((t) => (
            <Button
              key={t.id}
              variant={tab === t.id ? 'default' : 'ghost'}
              size="sm"
              className={tab === t.id ? 'bg-[#2a777a] hover:bg-[#1d5658] text-white' : 'text-slate-600'}
              onClick={() => setTab(t.id)}
            >
              <t.icon className="h-4 w-4 mr-1.5" />
              {t.label}
            </Button>
          ))}
        </div>

        {/* TAB 1: CAMPAIGNS LIST */}
        {tab === 'campaigns' && (
          <div className="space-y-4">
            <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
              <div className="relative flex-1 max-w-md">
                <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <Input
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="Search campaigns by name or subject..."
                  className="pl-9 bg-white"
                />
              </div>
              <Select value={statusFilter} onValueChange={setStatusFilter}>
                <SelectTrigger className="w-44 bg-white">
                  <SelectValue placeholder="Filter status" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All Statuses</SelectItem>
                  <SelectItem value="draft">Draft</SelectItem>
                  <SelectItem value="scheduled">Scheduled</SelectItem>
                  <SelectItem value="sent">Sent</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {filteredCampaigns.length === 0 ? (
              <Card className="p-12 text-center border-dashed border-slate-300">
                <Mail className="h-10 w-10 text-slate-300 mx-auto mb-3" />
                <p className="font-semibold text-slate-700">No email campaigns found</p>
                <p className="text-sm text-slate-500 mt-1 mb-4">
                  Create your first segmented email campaign with live branded templates.
                </p>
                <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" onClick={openNewBuilder}>
                  <Plus className="h-4 w-4 mr-2" /> Create Campaign
                </Button>
              </Card>
            ) : (
              <div className="grid gap-3">
                {filteredCampaigns.map((c) => (
                  <Card key={c.id} className="p-4 border-slate-200 hover:shadow-sm transition-shadow">
                    <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
                      <div className="space-y-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <h3 className="font-semibold text-slate-900 truncate">{c.name || 'Untitled Campaign'}</h3>
                          <Badge variant="outline" className={STATUS_STYLE[c.status] || STATUS_STYLE.draft}>
                            {c.status}
                          </Badge>
                          <Badge variant="secondary" className="text-xs capitalize">
                            Audience: {c.target_audience}
                          </Badge>
                        </div>
                        <p className="text-sm text-slate-600 truncate">
                          <span className="text-slate-400">Subject:</span> {c.subject || '—'}
                        </p>
                        <div className="flex items-center gap-4 text-xs text-slate-500 pt-1">
                          <span>Sent: <strong className="text-slate-700">{c.sent_count || 0}</strong></span>
                          <span>Opened: <strong className="text-slate-700">{c.opened_count || 0}</strong></span>
                          <span>Clicked: <strong className="text-slate-700">{c.clicked_count || 0}</strong></span>
                          {c.sent_at && (
                            <span className="flex items-center gap-1">
                              <Clock className="h-3 w-3" /> {new Date(c.sent_at).toLocaleString()}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-2 flex-wrap shrink-0">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => setTestModal({ open: true, campaignId: c.id, email: '' })}
                          title="Send Test Email"
                        >
                          <FlaskConical className="h-3.5 w-3.5 mr-1" /> Test
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => handleDuplicate(c.id)} title="Duplicate">
                          <Copy className="h-3.5 w-3.5 mr-1" /> Clone
                        </Button>
                        {c.status !== 'sent' ? (
                          <>
                            <Button size="sm" variant="outline" onClick={() => openEditBuilder(c)}>
                              <Edit className="h-3.5 w-3.5 mr-1" /> Edit
                            </Button>
                            <Button
                              size="sm"
                              className="bg-[#2a777a] hover:bg-[#1d5658] text-white"
                              disabled={sendingId === c.id}
                              onClick={() => handleSendCampaign(c)}
                            >
                              {sendingId === c.id ? (
                                <Loader2 className="h-3.5 w-3.5 mr-1 animate-spin" />
                              ) : (
                                <Send className="h-3.5 w-3.5 mr-1" />
                              )}
                              Send
                            </Button>
                          </>
                        ) : (
                          <Button size="sm" variant="outline" onClick={() => openAnalytics(c)}>
                            <BarChart3 className="h-3.5 w-3.5 mr-1" /> Analytics
                          </Button>
                        )}
                        <Button
                          size="sm"
                          variant="ghost"
                          className="text-rose-600 hover:text-rose-700 hover:bg-rose-50"
                          onClick={() => handleDelete(c.id)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    </div>
                  </Card>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 2: CAMPAIGN BUILDER & LIVE PREVIEW */}
        {tab === 'builder' && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* Left: Form */}
            <Card className="lg:col-span-6 p-5 border-slate-200 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold text-slate-900">
                  {form.id ? 'Edit Email Campaign' : 'Compose Email Campaign'}
                </h2>
                <Select onValueChange={applyPreset}>
                  <SelectTrigger className="w-56 h-8 text-xs">
                    <SelectValue placeholder="Load LEAMSS Template..." />
                  </SelectTrigger>
                  <SelectContent>
                    {TEMPLATE_PRESETS.map((p) => (
                      <SelectItem key={p.key} value={p.key}>
                        {p.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <Label>Campaign Name *</Label>
                  <Input
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    placeholder="e.g., Dec 2026 Australia PR Update"
                  />
                </div>
                <div>
                  <Label>Sender Name</Label>
                  <Input
                    value={form.from_name}
                    onChange={(e) => setForm({ ...form, from_name: e.target.value })}
                    placeholder="LEAMSS"
                  />
                </div>
              </div>

              <div>
                <Label>Target Audience (CRM Segregated)</Label>
                <Select
                  value={form.target_audience}
                  onValueChange={(v) => setForm({ ...form, target_audience: v })}
                >
                  <SelectTrigger>
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="leads">CRM Enquiries / Leads</SelectItem>
                    <SelectItem value="navratri">Navratri Offer Enquiries</SelectItem>
                    <SelectItem value="pre_assessments">Pre-Assessments</SelectItem>
                    <SelectItem value="cases">Active &amp; All Cases</SelectItem>
                    <SelectItem value="clients">Clients Only</SelectItem>
                    <SelectItem value="partners">Partners Only</SelectItem>
                    <SelectItem value="all">All Active Users</SelectItem>
                    <SelectItem value="custom">Custom Email List / CSV</SelectItem>
                  </SelectContent>
                </Select>

                {/* Dynamic CRM Sub-Filters */}
                {(form.target_audience === 'leads' ||
                  form.target_audience === 'navratri' ||
                  form.target_audience === 'pre_assessments' ||
                  form.target_audience === 'cases') && (
                  <div className="mt-3 p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-2">
                    <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                      <Filter className="h-3.5 w-3.5 text-[#2a777a]" />
                      <span>Segment Filters</span>
                    </div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      {form.target_audience === 'leads' && (
                        <>
                          <Select
                            value={form.audience_filters?.category || 'all'}
                            onValueChange={(v) =>
                              setForm({ ...form, audience_filters: { ...form.audience_filters, category: v } })
                            }
                          >
                            <SelectTrigger className="h-8 text-xs bg-white">
                              <SelectValue placeholder="Visa Category" />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value="all">All CRM Categories</SelectItem>
                              {dynamicCategories.map((cat) => (
                                <SelectItem key={cat.key} value={cat.key}>
                                  {cat.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                          <Select
                            value={form.audience_filters?.lead_status || 'all'}
                            onValueChange={(v) =>
                              setForm({ ...form, audience_filters: { ...form.audience_filters, lead_status: v } })
                            }
                          >
                            <SelectTrigger className="h-8 text-xs bg-white">
                              <SelectValue placeholder="Lead Status" />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value="all">All Lead Statuses</SelectItem>
                              <SelectItem value="new">New</SelectItem>
                              <SelectItem value="contacted">Contacted</SelectItem>
                              <SelectItem value="qualified">Qualified</SelectItem>
                              <SelectItem value="converted">Converted</SelectItem>
                              <SelectItem value="lost">Lost</SelectItem>
                            </SelectContent>
                          </Select>
                          <Select
                            value={form.audience_filters?.source || 'all'}
                            onValueChange={(v) =>
                              setForm({ ...form, audience_filters: { ...form.audience_filters, source: v } })
                            }
                          >
                            <SelectTrigger className="h-8 text-xs bg-white">
                              <SelectValue placeholder="Enquiry Source" />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value="all">All Enquiry Sources</SelectItem>
                              <SelectItem value="website">Website</SelectItem>
                              <SelectItem value="whatsapp">WhatsApp</SelectItem>
                              <SelectItem value="google_ads">Google Ads</SelectItem>
                              <SelectItem value="facebook">Facebook</SelectItem>
                              <SelectItem value="instagram">Instagram</SelectItem>
                              <SelectItem value="referral">Referral</SelectItem>
                              <SelectItem value="walk_in">Walk-in</SelectItem>
                              <SelectItem value="manual">Manual</SelectItem>
                            </SelectContent>
                          </Select>
                        </>
                      )}

                      {form.target_audience === 'navratri' && (
                        <Select
                          value={form.audience_filters?.navratri_status || 'all'}
                          onValueChange={(v) =>
                            setForm({ ...form, audience_filters: { ...form.audience_filters, navratri_status: v } })
                          }
                        >
                          <SelectTrigger className="h-8 text-xs bg-white">
                            <SelectValue placeholder="Navratri Category" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="all">All Navratri Enquiries</SelectItem>
                            <SelectItem value="paid_resume_received">Paid &amp; Resume Received</SelectItem>
                            <SelectItem value="paid_resume_pending">Paid &amp; Resume Pending</SelectItem>
                            <SelectItem value="unpaid">Unpaid / Payment Pending</SelectItem>
                          </SelectContent>
                        </Select>
                      )}

                      {form.target_audience === 'pre_assessments' && (
                        <Select
                          value={form.audience_filters?.pa_stage || 'all'}
                          onValueChange={(v) =>
                            setForm({ ...form, audience_filters: { ...form.audience_filters, pa_stage: v } })
                          }
                        >
                          <SelectTrigger className="h-8 text-xs bg-white">
                            <SelectValue placeholder="PA Stage / Payment" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="all">All Pre-Assessments</SelectItem>
                            <SelectItem value="paid">Fee Paid</SelectItem>
                            <SelectItem value="unpaid">Fee Unpaid</SelectItem>
                            <SelectItem value="approved">Approved</SelectItem>
                            <SelectItem value="pending">Pending</SelectItem>
                          </SelectContent>
                        </Select>
                      )}

                      {form.target_audience === 'cases' && (
                        <Select
                          value={form.audience_filters?.case_status || 'all'}
                          onValueChange={(v) =>
                            setForm({ ...form, audience_filters: { ...form.audience_filters, case_status: v } })
                          }
                        >
                          <SelectTrigger className="h-8 text-xs bg-white">
                            <SelectValue placeholder="Case Status" />
                          </SelectTrigger>
                          <SelectContent>
                            <SelectItem value="all">All Cases</SelectItem>
                            <SelectItem value="active">Active</SelectItem>
                            <SelectItem value="pending">Pending</SelectItem>
                            <SelectItem value="completed">Completed</SelectItem>
                            <SelectItem value="on_hold">On Hold</SelectItem>
                          </SelectContent>
                        </Select>
                      )}

                      <Select
                        value={form.audience_filters?.country || 'all'}
                        onValueChange={(v) =>
                          setForm({ ...form, audience_filters: { ...form.audience_filters, country: v } })
                        }
                      >
                        <SelectTrigger className="h-8 text-xs bg-white">
                          <SelectValue placeholder="Country" />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectItem value="all">All Countries</SelectItem>
                          <SelectItem value="AU">Australia</SelectItem>
                          <SelectItem value="CA">Canada</SelectItem>
                          <SelectItem value="UK">United Kingdom</SelectItem>
                          <SelectItem value="DE">Germany</SelectItem>
                          <SelectItem value="US">United States</SelectItem>
                          <SelectItem value="NZ">New Zealand</SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                  </div>
                )}

                <div className="mt-2 space-y-1">
                  <div className="flex items-center gap-2 text-xs text-slate-500">
                    <Users className="h-3.5 w-3.5 text-[#2a777a]" />
                    <span>
                      Estimated recipients: <strong className="text-slate-800">{audiencePreview.count}</strong>
                    </span>
                    {audiencePreview.unsubscribed_excluded > 0 && (
                      <span className="text-amber-600">
                        ({audiencePreview.unsubscribed_excluded} unsubscribed excluded)
                      </span>
                    )}
                  </div>
                  {(audiencePreview.sample || []).length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {audiencePreview.sample.slice(0, 4).map((s) => (
                        <span
                          key={s.email}
                          className="text-[11px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-200"
                        >
                          {s.name ? `${s.name} (${s.email})` : s.email}
                        </span>
                      ))}
                      {audiencePreview.count > 4 && (
                        <span className="text-[11px] px-2 py-0.5 text-slate-400">
                          +{audiencePreview.count - 4} more
                        </span>
                      )}
                    </div>
                  )}
                </div>
              </div>

              {form.target_audience === 'custom' && (
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <Label>Custom Recipient Emails (comma or newline separated)</Label>
                    <label className="inline-flex items-center gap-1.5 text-xs font-medium text-[#2a777a] hover:underline cursor-pointer">
                      <Upload className="h-3.5 w-3.5" />
                      Upload CSV / TXT
                      <input type="file" accept=".csv,.txt" className="hidden" onChange={handleCsvUpload} />
                    </label>
                  </div>
                  <Textarea
                    rows={3}
                    value={form.custom_emails_text}
                    onChange={(e) => setForm({ ...form, custom_emails_text: e.target.value })}
                    placeholder="alice@example.com, bob@example.com"
                  />
                </div>
              )}

              <div>
                <Label>Subject Line *</Label>
                <Input
                  value={form.subject}
                  onChange={(e) => setForm({ ...form, subject: e.target.value })}
                  placeholder="e.g., {{first_name}}, your Australia PR update is here"
                />
              </div>

              <div>
                <Label>Preview Text (Preheader)</Label>
                <Input
                  value={form.preheader}
                  onChange={(e) => setForm({ ...form, preheader: e.target.value })}
                  placeholder="Short summary shown next to the subject in inbox..."
                />
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <Label>Email Body * (Plain text or HTML)</Label>
                  <div className="flex items-center gap-1 flex-wrap">
                    {PLACEHOLDERS.map((ph) => (
                      <button
                        key={ph.token}
                        type="button"
                        onClick={() => insertPlaceholder(ph.token)}
                        className="text-[11px] px-2 py-0.5 rounded bg-slate-100 hover:bg-[#2a777a]/10 text-slate-700 hover:text-[#2a777a] border border-slate-200 transition-colors"
                      >
                        +{ph.label}
                      </button>
                    ))}
                  </div>
                </div>
                <Textarea
                  rows={10}
                  value={form.body}
                  onChange={(e) => setForm({ ...form, body: e.target.value })}
                  placeholder="Write your email content here..."
                  className="font-sans text-sm"
                />
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
                <Button variant="outline" onClick={() => setTab('campaigns')}>
                  Cancel
                </Button>
                <Button variant="outline" onClick={() => saveCampaign(false)} disabled={saving}>
                  {saving ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : null}
                  Save Draft
                </Button>
                <Button
                  className="bg-[#2a777a] hover:bg-[#1d5658] text-white"
                  onClick={() => saveCampaign(true)}
                  disabled={saving}
                >
                  <Send className="h-4 w-4 mr-1.5" /> Save &amp; Send Now
                </Button>
              </div>
            </Card>

            {/* Right: Live Branded Preview */}
            <Card className="lg:col-span-6 p-5 border-slate-200 bg-slate-100/70 flex flex-col">
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center gap-2">
                  <Eye className="h-4 w-4 text-[#2a777a]" />
                  <span className="text-sm font-semibold text-slate-800">Live Branded Preview</span>
                </div>
                <div className="flex items-center gap-1 bg-white p-1 rounded-lg border border-slate-200">
                  <Button
                    size="sm"
                    variant={previewMode === 'desktop' ? 'default' : 'ghost'}
                    className={`h-7 px-2 ${previewMode === 'desktop' ? 'bg-[#2a777a] text-white' : ''}`}
                    onClick={() => setPreviewMode('desktop')}
                  >
                    <Monitor className="h-3.5 w-3.5" />
                  </Button>
                  <Button
                    size="sm"
                    variant={previewMode === 'mobile' ? 'default' : 'ghost'}
                    className={`h-7 px-2 ${previewMode === 'mobile' ? 'bg-[#2a777a] text-white' : ''}`}
                    onClick={() => setPreviewMode('mobile')}
                  >
                    <Smartphone className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </div>

              <div className="bg-white rounded-lg border border-slate-200 p-3 mb-3 text-xs space-y-1">
                <div><span className="text-slate-400">From:</span> <strong className="text-slate-700">{form.from_name || 'LEAMSS'} &lt;hello@leamss.com&gt;</strong></div>
                <div><span className="text-slate-400">Subject:</span> <strong className="text-slate-800">{previewSubject}</strong></div>
                {form.preheader && <div className="text-slate-400 truncate">{form.preheader}</div>}
              </div>

              <div className="flex-1 flex justify-center overflow-auto">
                <div
                  className={`bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden transition-all ${
                    previewMode === 'mobile' ? 'w-[340px]' : 'w-full'
                  }`}
                >
                  <div className="bg-gradient-to-r from-[#1d5658] to-[#2a777a] px-6 py-5 text-white">
                    <div className="text-lg font-bold tracking-wide">LEAMSS</div>
                    <div className="text-xs text-slate-200">Migration &amp; Global Mobility Advisory</div>
                  </div>
                  <div className="p-6 text-sm text-slate-700 whitespace-pre-wrap leading-relaxed">
                    {previewBody}
                  </div>
                  <div className="bg-slate-100 px-6 py-4 text-center border-t border-slate-200 text-xs text-slate-500">
                    <div>LEAMSS Advisory · app.leamss.com</div>
                    <div className="mt-1 text-slate-400">
                      Prefer not to receive marketing emails? <span className="text-[#2a777a] underline">Unsubscribe here</span>.
                    </div>
                  </div>
                </div>
              </div>
            </Card>
          </div>
        )}

        {/* TAB 3: CRM AUDIENCES */}
        {tab === 'audiences' && (
          <div className="space-y-6">
            <div>
              <h2 className="text-lg font-semibold text-slate-900">Segregated CRM Email Lists</h2>
              <p className="text-sm text-slate-500">
                Click any CRM segment below to launch a targeted email campaign with live deduplication and opt-out protection.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
              {[
                {
                  title: 'Navratri Offer — All',
                  count: segments?.navratri?.all ?? 0,
                  desc: 'All Navratri offer enquiries with email',
                  audience: 'navratri',
                  filters: { navratri_status: 'all' },
                  accent: 'border-l-4 border-l-orange-500',
                },
                {
                  title: 'Navratri — Paid + Resume',
                  count: segments?.navratri?.paid_resume_received ?? 0,
                  desc: 'Paid & resume uploaded (ready for report)',
                  audience: 'navratri',
                  filters: { navratri_status: 'paid_resume_received' },
                  accent: 'border-l-4 border-l-emerald-500',
                },
                {
                  title: 'Navratri — Paid (No Resume)',
                  count: segments?.navratri?.paid_resume_pending ?? 0,
                  desc: 'Paid, awaiting resume upload reminder',
                  audience: 'navratri',
                  filters: { navratri_status: 'paid_resume_pending' },
                  accent: 'border-l-4 border-l-amber-500',
                },
                {
                  title: 'Navratri — Unpaid',
                  count: segments?.navratri?.unpaid ?? 0,
                  desc: 'Unpaid / payment pending enquiries',
                  audience: 'navratri',
                  filters: { navratri_status: 'unpaid' },
                  accent: 'border-l-4 border-l-rose-500',
                },
                {
                  title: 'CRM Enquiries / Leads',
                  count: segments?.leads ?? 0,
                  desc: 'Filterable by status, source & country',
                  audience: 'leads',
                  filters: {},
                  accent: 'border-l-4 border-l-[#2a777a]',
                },
                {
                  title: 'Pre-Assessments',
                  count: segments?.pre_assessments ?? 0,
                  desc: 'Filterable by paid/unpaid, stage & country',
                  audience: 'pre_assessments',
                  filters: {},
                  accent: 'border-l-4 border-l-blue-500',
                },
                {
                  title: 'Active & All Cases',
                  count: segments?.cases ?? 0,
                  desc: 'Filterable by case status & country',
                  audience: 'cases',
                  filters: {},
                  accent: 'border-l-4 border-l-indigo-500',
                },
                {
                  title: 'Clients & Partners',
                  count: (segments?.clients ?? 0) + (segments?.partners ?? 0),
                  desc: `${segments?.clients ?? 0} Clients · ${segments?.partners ?? 0} Partners`,
                  audience: 'clients',
                  filters: {},
                  accent: 'border-l-4 border-l-slate-500',
                },
              ].map((seg) => (
                <Card key={seg.title} className={`p-4 border-slate-200 flex flex-col justify-between ${seg.accent}`}>
                  <div>
                    <p className="text-xs font-semibold text-slate-500 uppercase tracking-wide">{seg.title}</p>
                    <p className="text-3xl font-bold text-slate-900 mt-1 tabular-nums">{seg.count}</p>
                    <p className="text-xs text-slate-500 mt-1">{seg.desc}</p>
                  </div>
                  <Button
                    size="sm"
                    className="mt-4 w-full bg-[#2a777a] hover:bg-[#1d5658] text-white"
                    onClick={() => openNewBuilder(seg.audience, seg.filters)}
                  >
                    <Send className="h-3.5 w-3.5 mr-1.5" /> Compose Email
                  </Button>
                </Card>
              ))}
            </div>

            <div className="pt-2 space-y-3">
              <div>
                <h3 className="text-base font-semibold text-slate-900">CRM Enquiries by Category</h3>
                <p className="text-xs text-slate-500">
                  Same categories as Website Leads Overview (PR, TR, Work, Study, Tourist, Family, General, Registered Users, Atlas).
                </p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
                {dynamicCategories.map((cat) => (
                  <Card
                    key={cat.key}
                    className={`p-4 border-slate-200 border-l-4 ${BADGE_BORDER_MAP[cat.badge_color] || 'border-l-teal-500'} flex items-center justify-between gap-3`}
                  >
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-slate-700 truncate">{cat.label}</p>
                      <p className="text-2xl font-bold text-slate-900 tabular-nums mt-0.5">
                        {cat.count ?? segments?.lead_categories?.[cat.key] ?? 0}
                      </p>
                      <p className="text-[11px] text-slate-500 line-clamp-1">{cat.description}</p>
                    </div>
                    <Button
                      size="sm"
                      variant="outline"
                      className="shrink-0 border-[#2a777a] text-[#2a777a] hover:bg-[#2a777a] hover:text-white"
                      onClick={() => openNewBuilder('leads', { category: cat.key })}
                    >
                      <Send className="h-3.5 w-3.5 mr-1" /> Email
                    </Button>
                  </Card>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* TAB 4: SUPPRESSION / UNSUBSCRIBES */}
        {tab === 'unsubscribes' && (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <Card className="p-5 border-slate-200 h-fit">
              <h3 className="font-semibold text-slate-900 mb-3">Add to Suppression List</h3>
              <form onSubmit={handleAddUnsubscribe} className="space-y-3">
                <div>
                  <Label>Email Address *</Label>
                  <Input
                    type="email"
                    value={newUnsubEmail}
                    onChange={(e) => setNewUnsubEmail(e.target.value)}
                    placeholder="user@example.com"
                    required
                  />
                </div>
                <div>
                  <Label>Reason</Label>
                  <Input
                    value={newUnsubReason}
                    onChange={(e) => setNewUnsubReason(e.target.value)}
                    placeholder="Requested opt-out / Bounce"
                  />
                </div>
                <Button type="submit" className="w-full bg-[#2a777a] hover:bg-[#1d5658] text-white">
                  Suppress Email
                </Button>
              </form>
            </Card>

            <Card className="md:col-span-2 p-5 border-slate-200">
              <h3 className="font-semibold text-slate-900 mb-3">Unsubscribed Recipients ({unsubscribes.length})</h3>
              {unsubscribes.length === 0 ? (
                <p className="text-sm text-slate-500 py-8 text-center">No unsubscribed email addresses yet.</p>
              ) : (
                <div className="divide-y divide-slate-100">
                  {unsubscribes.map((u) => (
                    <div key={u.id || u.email} className="py-3 flex items-center justify-between gap-3">
                      <div>
                        <p className="text-sm font-medium text-slate-800">{u.email}</p>
                        <p className="text-xs text-slate-500">
                          {u.reason || 'Unsubscribed'} ·{' '}
                          {u.unsubscribed_at ? new Date(u.unsubscribed_at).toLocaleDateString() : ''}
                        </p>
                      </div>
                      <Button size="sm" variant="outline" onClick={() => handleRemoveUnsubscribe(u.email)}>
                        Re-subscribe
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        )}
      </div>

      {/* Test Email Modal */}
      <Dialog open={testModal.open} onOpenChange={(o) => setTestModal({ ...testModal, open: o })}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Send Test Email</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 py-2">
            <Label>Recipient Email Address</Label>
            <Input
              type="email"
              value={testModal.email}
              onChange={(e) => setTestModal({ ...testModal, email: e.target.value })}
              placeholder="you@leamss.com"
            />
            {!stats.email_provider_configured && (
              <p className="text-xs text-amber-700 bg-amber-50 p-2.5 rounded border border-amber-200 flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                RESEND_API_KEY is not configured — test will be logged in preview_only mode.
              </p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setTestModal({ open: false, campaignId: null, email: '' })}>
              Cancel
            </Button>
            <Button className="bg-[#2a777a] text-white" onClick={handleSendTest} disabled={sendingTest}>
              {sendingTest ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Send className="h-4 w-4 mr-1" />}
              Send Test
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Campaign Analytics & Delivery Log Modal */}
      <Dialog open={analyticsModal.open} onOpenChange={(o) => setAnalyticsModal({ ...analyticsModal, open: o })}>
        <DialogContent className="max-w-3xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Campaign Analytics — {analyticsModal.campaign?.name}</DialogTitle>
          </DialogHeader>
          {analyticsModal.loading ? (
            <div className="py-12 text-center text-slate-500">
              <Loader2 className="h-6 w-6 animate-spin mx-auto mb-2" /> Loading delivery logs...
            </div>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-4 gap-3">
                <Card className="p-3 text-center">
                  <p className="text-lg font-bold">{analyticsModal.campaign?.sent_count || 0}</p>
                  <p className="text-xs text-slate-500">Processed</p>
                </Card>
                <Card className="p-3 text-center">
                  <p className="text-lg font-bold text-indigo-600">{analyticsModal.campaign?.opened_count || 0}</p>
                  <p className="text-xs text-slate-500">Opened</p>
                </Card>
                <Card className="p-3 text-center">
                  <p className="text-lg font-bold text-orange-600">{analyticsModal.campaign?.clicked_count || 0}</p>
                  <p className="text-xs text-slate-500">Clicked</p>
                </Card>
                <Card className="p-3 text-center">
                  <p className="text-lg font-bold text-rose-600">{analyticsModal.campaign?.unsubscribed_count || 0}</p>
                  <p className="text-xs text-slate-500">Unsubscribed</p>
                </Card>
              </div>

              <div className="border rounded-lg overflow-hidden">
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 border-b">
                    <tr className="text-left text-slate-500">
                      <th className="p-2.5">Recipient</th>
                      <th className="p-2.5">Delivery</th>
                      <th className="p-2.5">Opened</th>
                      <th className="p-2.5">Clicked</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {(analyticsModal.campaign?.recipients || []).map((r) => (
                      <tr key={r.id}>
                        <td className="p-2.5">
                          <div className="font-medium text-slate-800">{r.name || '—'}</div>
                          <div className="text-slate-500">{r.email}</div>
                        </td>
                        <td className="p-2.5">
                          <Badge variant="outline" className="text-[10px]">
                            {r.status}
                          </Badge>
                        </td>
                        <td className="p-2.5 text-slate-600">
                          {r.opened_at ? new Date(r.opened_at).toLocaleString() : '—'}
                        </td>
                        <td className="p-2.5 text-slate-600">
                          {r.clicked_at ? new Date(r.clicked_at).toLocaleString() : '—'}
                        </td>
                      </tr>
                    ))}
                    {(analyticsModal.campaign?.recipients || []).length === 0 && (
                      <tr>
                        <td colSpan={4} className="p-6 text-center text-slate-400">
                          No recipient logs recorded.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
