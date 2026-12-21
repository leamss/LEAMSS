import React, { useCallback, useEffect, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import {
  MessageSquare,
  Send,
  Plus,
  Trash2,
  Copy,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  Megaphone,
  Instagram,
  Facebook,
  Sparkles,
  Settings,
  ExternalLink,
  Users,
} from 'lucide-react';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const SOCIAL_CHANNELS = [
  { id: 'facebook_campaign', label: 'Facebook Campaign', badge: 'bg-blue-50 text-blue-700 border-blue-200', icon: Facebook },
  { id: 'facebook_marketing', label: 'Facebook Marketing', badge: 'bg-indigo-50 text-indigo-700 border-indigo-200', icon: Megaphone },
  { id: 'whatsapp_ads', label: 'WhatsApp Ads', badge: 'bg-emerald-50 text-emerald-700 border-emerald-200', icon: MessageSquare },
  { id: 'instaboost', label: 'InstaBoost', badge: 'bg-pink-50 text-pink-700 border-pink-200', icon: Instagram },
];

export default function MultiChannelCampaignsPanel({ mode = 'whatsapp', auth, perms, segments }) {
  const [loading, setLoading] = useState(true);
  const [config, setConfig] = useState({ whatsapp: {}, meta_ads: {} });

  // WhatsApp Campaigns state
  const [waCampaigns, setWaCampaigns] = useState([]);
  const [waTemplates, setWaTemplates] = useState([]);
  const [waAudienceCount, setWaAudienceCount] = useState(null);
  const [sendingWaId, setSendingWaId] = useState(null);
  const [waForm, setWaForm] = useState({
    name: '',
    message_type: 'text',
    template_name: '',
    language_code: 'en',
    body: 'Hi {{name}}, greetings from LEAMSS! Reply to speak with our senior advisor.',
    target_audience: 'leads',
    audience_filters: { country: 'all', lead_status: 'all', category: 'all', navratri_status: 'all', pa_stage: 'all' },
    custom_phones_text: '',
  });

  // Social & Ads state (Facebook, WhatsApp Ads, InstaBoost)
  const [socialCampaigns, setSocialCampaigns] = useState([]);
  const [channelFilter, setChannelFilter] = useState('all');
  const [syncingMetaId, setSyncingMetaId] = useState(null);
  const [socialForm, setSocialForm] = useState({
    name: '',
    channel: 'facebook_campaign',
    objective: 'LEADS',
    budget_inr: '5000',
    spend_inr: '0',
    impressions: '0',
    clicks: '0',
    leads_count: '0',
    target_audience: 'India • Age 22-42 • PR & Study Visa',
    headline: '',
    ad_copy: '',
    cta: 'Learn More',
    destination_url: 'https://app.leamss.com',
  });

  // Meta Config state
  const [metaForm, setMetaForm] = useState({
    meta_ad_account_id: '',
    meta_page_id: '',
    meta_instagram_id: '',
    meta_access_token: '',
  });
  const [savingConfig, setSavingConfig] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [cfgRes, waRes, tmplRes, socRes] = await Promise.all([
        axios.get(`${API}/campaigns/multichannel/config`, auth),
        axios.get(`${API}/campaigns/multichannel/whatsapp`, auth),
        axios.get(`${API}/campaigns/multichannel/whatsapp/templates`, auth),
        axios.get(`${API}/campaigns/multichannel/social`, auth),
      ]);
      const cfg = cfgRes.data || {};
      setConfig(cfg);
      setMetaForm((prev) => ({
        ...prev,
        meta_ad_account_id: cfg.meta_ads?.meta_ad_account_id || '',
        meta_page_id: cfg.meta_ads?.meta_page_id || '',
        meta_instagram_id: cfg.meta_ads?.meta_instagram_id || '',
      }));
      setWaCampaigns(Array.isArray(waRes.data) ? waRes.data : []);
      setWaTemplates(Array.isArray(tmplRes.data?.templates) ? tmplRes.data.templates : []);
      setSocialCampaigns(Array.isArray(socRes.data) ? socRes.data : []);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load multi-channel campaigns');
    } finally {
      setLoading(false);
    }
  }, [auth]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  // Live phone count preview for WhatsApp segment
  useEffect(() => {
    if (mode !== 'whatsapp') return;
    if (waForm.target_audience === 'custom') {
      const count = waForm.custom_phones_text
        .split(/[\n,;]+/)
        .map((s) => s.replace(/\D/g, ''))
        .filter((s) => s.length >= 10).length;
      setWaAudienceCount(count);
      return;
    }
    const params = { target_audience: waForm.target_audience, ...waForm.audience_filters };
    axios
      .get(`${API}/campaigns/multichannel/whatsapp/audience-preview`, { ...auth, params })
      .then((res) => setWaAudienceCount(res.data?.count ?? 0))
      .catch(() => setWaAudienceCount(null));
  }, [mode, waForm.target_audience, waForm.audience_filters, waForm.custom_phones_text, auth]);

  const handleCreateWa = async (e) => {
    e.preventDefault();
    if (!waForm.name.trim()) {
      toast.error('Please enter a WhatsApp campaign name');
      return;
    }
    try {
      const customPhones = waForm.custom_phones_text
        .split(/[\n,;]+/)
        .map((s) => s.trim())
        .filter(Boolean);
      await axios.post(
        `${API}/campaigns/multichannel/whatsapp`,
        { ...waForm, custom_phones: customPhones },
        auth
      );
      toast.success('WhatsApp campaign created');
      setWaForm((p) => ({ ...p, name: '', custom_phones_text: '' }));
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create WhatsApp campaign');
    }
  };

  const handleSendWa = async (id) => {
    if (!window.confirm('Send this WhatsApp campaign live to all matched recipients?')) return;
    setSendingWaId(id);
    try {
      const res = await axios.post(`${API}/campaigns/multichannel/whatsapp/${id}/send`, {}, auth);
      toast.success(res.data?.message || 'WhatsApp campaign sent');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to send WhatsApp campaign');
    } finally {
      setSendingWaId(null);
    }
  };

  const handleDeleteWa = async (id) => {
    if (!window.confirm('Delete this WhatsApp campaign?')) return;
    try {
      await axios.delete(`${API}/campaigns/multichannel/whatsapp/${id}`, auth);
      toast.success('WhatsApp campaign deleted');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to delete');
    }
  };

  const handleCreateSocial = async (e) => {
    e.preventDefault();
    if (!socialForm.name.trim()) {
      toast.error('Please enter a campaign name');
      return;
    }
    try {
      await axios.post(
        `${API}/campaigns/multichannel/social`,
        {
          ...socialForm,
          budget_inr: Number(socialForm.budget_inr || 0),
          spend_inr: Number(socialForm.spend_inr || 0),
          impressions: Number(socialForm.impressions || 0),
          clicks: Number(socialForm.clicks || 0),
          leads_count: Number(socialForm.leads_count || 0),
        },
        auth
      );
      toast.success('Campaign created with UTM tracking link');
      setSocialForm((p) => ({ ...p, name: '', headline: '', ad_copy: '' }));
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create campaign');
    }
  };

  const handleToggleSocialStatus = async (camp) => {
    const nextStatus = camp.status === 'active' ? 'paused' : 'active';
    try {
      await axios.put(`${API}/campaigns/multichannel/social/${camp.id}`, { status: nextStatus }, auth);
      toast.success(`Campaign marked ${nextStatus}`);
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update status');
    }
  };

  const handleUpdateSocialMetrics = async (camp) => {
    const spend = window.prompt('Enter updated Ad Spend (₹):', String(camp.spend_inr || 0));
    if (spend === null) return;
    const leads = window.prompt('Enter logged Leads count (CRM UTM leads auto-count too):', String(camp.leads_count || 0));
    if (leads === null) return;
    try {
      await axios.put(
        `${API}/campaigns/multichannel/social/${camp.id}`,
        { spend_inr: Number(spend || 0), leads_count: Number(leads || 0) },
        auth
      );
      toast.success('Metrics updated');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update metrics');
    }
  };

  const handleSyncMeta = async (id) => {
    setSyncingMetaId(id);
    try {
      const res = await axios.post(`${API}/campaigns/multichannel/social/${id}/sync-meta`, {}, auth);
      toast.success(res.data?.message || 'Synced to Meta Ads');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Meta sync failed');
    } finally {
      setSyncingMetaId(null);
    }
  };

  const handleDeleteSocial = async (id) => {
    if (!window.confirm('Delete this campaign?')) return;
    try {
      await axios.delete(`${API}/campaigns/multichannel/social/${id}`, auth);
      toast.success('Campaign deleted');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to delete');
    }
  };

  const handleSaveMetaConfig = async (e) => {
    e.preventDefault();
    setSavingConfig(true);
    try {
      await axios.put(`${API}/campaigns/multichannel/config`, metaForm, auth);
      toast.success('Meta Ads configuration saved');
      setMetaForm((p) => ({ ...p, meta_access_token: '' }));
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save Meta config');
    } finally {
      setSavingConfig(false);
    }
  };

  const copyText = (text, label = 'Copied') => {
    navigator.clipboard?.writeText(text);
    toast.success(label);
  };

  if (loading) {
    return (
      <Card>
        <CardContent className="p-8 text-center text-slate-500 text-sm">
          Loading multi-channel campaigns...
        </CardContent>
      </Card>
    );
  }

  // ── MODE 1: WHATSAPP CAMPAIGNS ──────────────────────────────────
  if (mode === 'whatsapp') {
    return (
      <div className="space-y-6">
        <div className={`rounded-xl border px-4 py-3 flex items-center justify-between text-xs ${config.whatsapp?.configured ? 'bg-emerald-50 border-emerald-200 text-emerald-800' : 'bg-amber-50 border-amber-200 text-amber-800'}`}>
          <div className="flex items-center gap-2">
            {config.whatsapp?.configured ? <CheckCircle2 className="h-4 w-4" /> : <AlertTriangle className="h-4 w-4" />}
            <span>
              {config.whatsapp?.configured
                ? `WhatsApp Cloud API Connected (${config.whatsapp.provider || 'meta_cloud'})`
                : 'WhatsApp provider not configured in Settings — configure Meta WhatsApp Cloud API or Twilio to send live.'}
            </span>
          </div>
          <Button variant="ghost" size="sm" onClick={loadData} className="h-7 text-xs">
            <RefreshCw className="h-3.5 w-3.5 mr-1" /> Refresh
          </Button>
        </div>

        {perms?.can_create && (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-emerald-600" />
                Create WhatsApp Broadcast / Marketing Campaign
              </CardTitle>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleCreateWa} className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="text-xs font-medium text-slate-600">Campaign Name *</label>
                  <Input
                    value={waForm.name}
                    onChange={(e) => setWaForm((p) => ({ ...p, name: e.target.value }))}
                    placeholder="e.g. Navratri PR Offer — WhatsApp Blast"
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">CRM Target Audience</label>
                  <select
                    className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                    value={waForm.target_audience}
                    onChange={(e) => setWaForm((p) => ({ ...p, target_audience: e.target.value }))}
                  >
                    <option value="leads">CRM Enquiries / Leads</option>
                    <option value="navratri">Navratri Offer Enquiries</option>
                    <option value="pre_assessments">Pre-Assessment Clients</option>
                    <option value="cases">Active Cases</option>
                    <option value="all">Team / Users</option>
                    <option value="custom">Custom Phone Numbers</option>
                  </select>
                </div>

                {waForm.target_audience === 'leads' && (
                  <div>
                    <label className="text-xs font-medium text-slate-600">Category Filter</label>
                    <select
                      className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                      value={waForm.audience_filters.category}
                      onChange={(e) =>
                        setWaForm((p) => ({ ...p, audience_filters: { ...p.audience_filters, category: e.target.value } }))
                      }
                    >
                      <option value="all">All Categories</option>
                      {(segments?.categories || []).map((c) => (
                        <option key={c.key || c} value={c.key || c}>
                          {c.label || c.key || c}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div>
                  <label className="text-xs font-medium text-slate-600">Message Type</label>
                  <select
                    className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                    value={waForm.message_type}
                    onChange={(e) => setWaForm((p) => ({ ...p, message_type: e.target.value }))}
                  >
                    <option value="text">Free-form Text (24h Window / Session)</option>
                    <option value="template">Approved Meta WhatsApp Template</option>
                  </select>
                </div>

                {waForm.message_type === 'template' ? (
                  <div className="md:col-span-2 grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div>
                      <label className="text-xs font-medium text-slate-600">Select Template</label>
                      <select
                        className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                        value={waForm.template_name}
                        onChange={(e) => setWaForm((p) => ({ ...p, template_name: e.target.value }))}
                      >
                        <option value="">-- Choose WhatsApp Template --</option>
                        {waTemplates.map((t) => (
                          <option key={t.id || t.name} value={t.name}>
                            {t.name} ({t.category || 'marketing'})
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="text-xs font-medium text-slate-600">Or Enter Meta Template Name</label>
                      <Input
                        value={waForm.template_name}
                        onChange={(e) => setWaForm((p) => ({ ...p, template_name: e.target.value }))}
                        placeholder="e.g. navratri_offer_2026"
                      />
                    </div>
                  </div>
                ) : (
                  <div className="md:col-span-2">
                    <label className="text-xs font-medium text-slate-600">WhatsApp Message (supports {'{{name}}'})</label>
                    <textarea
                      rows={3}
                      className="w-full rounded-md border border-slate-200 p-2.5 text-sm"
                      value={waForm.body}
                      onChange={(e) => setWaForm((p) => ({ ...p, body: e.target.value }))}
                    />
                  </div>
                )}

                {waForm.target_audience === 'custom' && (
                  <div className="md:col-span-2">
                    <label className="text-xs font-medium text-slate-600">Phone Numbers (one per line or comma-separated)</label>
                    <textarea
                      rows={2}
                      className="w-full rounded-md border border-slate-200 p-2.5 text-sm"
                      placeholder="+919876543210, +919811122233"
                      value={waForm.custom_phones_text}
                      onChange={(e) => setWaForm((p) => ({ ...p, custom_phones_text: e.target.value }))}
                    />
                  </div>
                )}

                <div className="md:col-span-2 flex items-center justify-between pt-1">
                  <div className="text-xs text-slate-600 flex items-center gap-1.5">
                    <Users className="h-3.5 w-3.5 text-emerald-600" />
                    Matched Phone Recipients: <strong>{waAudienceCount ?? '—'}</strong>
                  </div>
                  <Button type="submit" className="bg-emerald-600 hover:bg-emerald-700 text-white">
                    <Plus className="h-4 w-4 mr-1" /> Save WhatsApp Campaign
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">WhatsApp Campaigns ({waCampaigns.length})</CardTitle>
          </CardHeader>
          <CardContent>
            {waCampaigns.length === 0 ? (
              <p className="text-sm text-slate-500 py-6 text-center">No WhatsApp campaigns yet. Create one above.</p>
            ) : (
              <div className="space-y-3">
                {waCampaigns.map((c) => (
                  <div key={c.id} className="border rounded-xl p-4 flex flex-col md:flex-row md:items-center justify-between gap-3 bg-white">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-slate-900">{c.name}</span>
                        <Badge variant="outline" className={c.status === 'sent' ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-slate-50 text-slate-600'}>
                          {c.status}
                        </Badge>
                        <Badge variant="outline" className="text-[11px]">{c.target_audience}</Badge>
                      </div>
                      <p className="text-xs text-slate-500 mt-1">
                        {c.message_type === 'template' ? `Template: ${c.template_name || '—'}` : (c.body || '').slice(0, 110)}
                      </p>
                      <p className="text-[11px] text-slate-400 mt-1">
                        Sent: <strong>{c.sent_count || 0}</strong> • Failed: <strong>{c.failed_count || 0}</strong> • By {c.created_by_name || 'Team'}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      {perms?.can_send && (
                        <Button
                          size="sm"
                          disabled={sendingWaId === c.id}
                          onClick={() => handleSendWa(c.id)}
                          className="bg-emerald-600 hover:bg-emerald-700 text-white"
                        >
                          <Send className="h-3.5 w-3.5 mr-1" />
                          {sendingWaId === c.id ? 'Sending...' : c.status === 'sent' ? 'Resend' : 'Send Live'}
                        </Button>
                      )}
                      {perms?.can_delete && (
                        <Button size="sm" variant="outline" onClick={() => handleDeleteWa(c.id)}>
                          <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    );
  }

  // ── MODE 2: FACEBOOK, WHATSAPP ADS & INSTABOOST ─────────────────
  if (mode === 'social') {
    const filtered = channelFilter === 'all' ? socialCampaigns : socialCampaigns.filter((c) => c.channel === channelFilter);
    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant={channelFilter === 'all' ? 'default' : 'outline'}
            onClick={() => setChannelFilter('all')}
          >
            All Channels ({socialCampaigns.length})
          </Button>
          {SOCIAL_CHANNELS.map((ch) => {
            const Icon = ch.icon;
            const cnt = socialCampaigns.filter((c) => c.channel === ch.id).length;
            return (
              <Button
                key={ch.id}
                size="sm"
                variant={channelFilter === ch.id ? 'default' : 'outline'}
                onClick={() => setChannelFilter(ch.id)}
                className="gap-1.5"
              >
                <Icon className="h-3.5 w-3.5" />
                {ch.label} ({cnt})
              </Button>
            );
          })}
        </div>

        {perms?.can_create && (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-indigo-600" />
                Launch Facebook / WhatsApp Ads / InstaBoost Campaign
              </CardTitle>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleCreateSocial} className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="text-xs font-medium text-slate-600">Channel *</label>
                  <select
                    className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                    value={socialForm.channel}
                    onChange={(e) => setSocialForm((p) => ({ ...p, channel: e.target.value }))}
                  >
                    {SOCIAL_CHANNELS.map((ch) => (
                      <option key={ch.id} value={ch.id}>{ch.label}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">Campaign Name *</label>
                  <Input
                    value={socialForm.name}
                    onChange={(e) => setSocialForm((p) => ({ ...p, name: e.target.value }))}
                    placeholder="e.g. InstaBoost Australia PR Reel"
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">Objective</label>
                  <select
                    className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                    value={socialForm.objective}
                    onChange={(e) => setSocialForm((p) => ({ ...p, objective: e.target.value }))}
                  >
                    <option value="LEADS">Lead Generation</option>
                    <option value="CLICK_TO_WHATSAPP">Click-to-WhatsApp</option>
                    <option value="CONVERSIONS">Paid Conversions</option>
                    <option value="TRAFFIC">Website / Portal Traffic</option>
                    <option value="BRAND_AWARENESS">Brand Awareness / Reel Boost</option>
                  </select>
                </div>

                <div>
                  <label className="text-xs font-medium text-slate-600">Budget (₹)</label>
                  <Input
                    type="number"
                    value={socialForm.budget_inr}
                    onChange={(e) => setSocialForm((p) => ({ ...p, budget_inr: e.target.value }))}
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">Initial Spend (₹)</label>
                  <Input
                    type="number"
                    value={socialForm.spend_inr}
                    onChange={(e) => setSocialForm((p) => ({ ...p, spend_inr: e.target.value }))}
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">Destination URL (for UTM link)</label>
                  <Input
                    value={socialForm.destination_url}
                    onChange={(e) => setSocialForm((p) => ({ ...p, destination_url: e.target.value }))}
                  />
                </div>

                <div className="md:col-span-2">
                  <label className="text-xs font-medium text-slate-600">Target Audience & Placement</label>
                  <Input
                    value={socialForm.target_audience}
                    onChange={(e) => setSocialForm((p) => ({ ...p, target_audience: e.target.value }))}
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">CTA Button</label>
                  <Input
                    value={socialForm.cta}
                    onChange={(e) => setSocialForm((p) => ({ ...p, cta: e.target.value }))}
                  />
                </div>

                <div className="md:col-span-3">
                  <label className="text-xs font-medium text-slate-600">Ad Headline & Copy</label>
                  <Input
                    value={socialForm.ad_copy}
                    onChange={(e) => setSocialForm((p) => ({ ...p, ad_copy: e.target.value }))}
                    placeholder="Primary ad copy / offer text..."
                  />
                </div>

                <div className="md:col-span-3 flex justify-end">
                  <Button type="submit" className="bg-indigo-600 hover:bg-indigo-700 text-white">
                    <Plus className="h-4 w-4 mr-1" /> Create Campaign & Generate UTM
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        )}

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">Social & Paid Ad Campaigns ({filtered.length})</CardTitle>
          </CardHeader>
          <CardContent>
            {filtered.length === 0 ? (
              <p className="text-sm text-slate-500 py-6 text-center">No campaigns in this channel yet.</p>
            ) : (
              <div className="space-y-3">
                {filtered.map((c) => {
                  const chMeta = SOCIAL_CHANNELS.find((x) => x.id === c.channel) || SOCIAL_CHANNELS[0];
                  return (
                    <div key={c.id} className="border rounded-xl p-4 bg-white space-y-2.5">
                      <div className="flex flex-col md:flex-row md:items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-slate-900">{c.name}</span>
                          <Badge variant="outline" className={chMeta.badge}>{chMeta.label}</Badge>
                          <Badge variant="outline" className={c.status === 'active' ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-700 border-amber-200'}>
                            {c.status}
                          </Badge>
                          {c.meta_campaign_id && (
                            <Badge variant="outline" className="bg-blue-50 text-blue-700 border-blue-200">
                              Meta ID: {c.meta_campaign_id}
                            </Badge>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <Button size="sm" variant="outline" onClick={() => copyText(c.tracking_url, 'UTM Tracking Link copied!')}>
                            <Copy className="h-3.5 w-3.5 mr-1" /> Copy UTM Link
                          </Button>
                          {perms?.can_create && (
                            <Button size="sm" variant="outline" onClick={() => handleUpdateSocialMetrics(c)}>
                              Update Spend / Leads
                            </Button>
                          )}
                          {perms?.can_create && (
                            <Button size="sm" variant="outline" onClick={() => handleToggleSocialStatus(c)}>
                              {c.status === 'active' ? 'Pause' : 'Activate'}
                            </Button>
                          )}
                          {perms?.can_send && (
                            <Button
                              size="sm"
                              disabled={syncingMetaId === c.id}
                              onClick={() => handleSyncMeta(c.id)}
                              className="bg-blue-600 hover:bg-blue-700 text-white"
                            >
                              <ExternalLink className="h-3.5 w-3.5 mr-1" />
                              {syncingMetaId === c.id ? 'Syncing...' : 'Sync to Meta Ads'}
                            </Button>
                          )}
                          {perms?.can_delete && (
                            <Button size="sm" variant="outline" onClick={() => handleDeleteSocial(c.id)}>
                              <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                            </Button>
                          )}
                        </div>
                      </div>

                      <div className="grid grid-cols-2 md:grid-cols-5 gap-2 text-xs bg-slate-50 rounded-lg p-2.5">
                        <div>Budget: <strong>₹{Number(c.budget_inr || 0).toLocaleString()}</strong></div>
                        <div>Spend: <strong>₹{Number(c.spend_inr || 0).toLocaleString()}</strong></div>
                        <div>CRM UTM Leads: <strong>{c.crm_leads_attributed || 0}</strong></div>
                        <div>Total Leads: <strong>{c.effective_leads || 0}</strong></div>
                        <div>Cost / Lead: <strong>₹{c.cpl_inr || 0}</strong></div>
                      </div>

                      <div className="text-[11px] text-slate-500 break-all">
                        Tracking URL: <span className="font-mono text-slate-700">{c.tracking_url}</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </CardContent>
        </Card>
      </div>
    );
  }

  // ── MODE 3: META & WHATSAPP CHANNEL CONFIG ──────────────────────
  return (
    <div className="space-y-6">
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="text-base flex items-center gap-2">
            <Settings className="h-4 w-4 text-slate-700" />
            WhatsApp & Meta Marketing API Connection
          </CardTitle>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="rounded-lg border p-3 bg-slate-50 text-xs flex items-center justify-between">
            <div>
              <strong>WhatsApp Business API:</strong>{' '}
              {config.whatsapp?.configured
                ? `Connected (${config.whatsapp.provider} • Phone ID: ${config.whatsapp.phone_number_id || 'Configured'})`
                : 'Not configured yet (set in System / WhatsApp Settings)'}
            </div>
            <Badge variant="outline" className={config.whatsapp?.configured ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}>
              {config.whatsapp?.configured ? 'Live' : 'Pending'}
            </Badge>
          </div>

          <form onSubmit={handleSaveMetaConfig} className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="text-xs font-medium text-slate-600">Meta Ad Account ID (e.g. act_123456789)</label>
              <Input
                value={metaForm.meta_ad_account_id}
                onChange={(e) => setMetaForm((p) => ({ ...p, meta_ad_account_id: e.target.value }))}
                placeholder="act_123456789"
              />
            </div>
            <div>
              <label className="text-xs font-medium text-slate-600">Facebook Page ID</label>
              <Input
                value={metaForm.meta_page_id}
                onChange={(e) => setMetaForm((p) => ({ ...p, meta_page_id: e.target.value }))}
                placeholder="1029384756"
              />
            </div>
            <div>
              <label className="text-xs font-medium text-slate-600">Instagram Business Account ID (for InstaBoost)</label>
              <Input
                value={metaForm.meta_instagram_id}
                onChange={(e) => setMetaForm((p) => ({ ...p, meta_instagram_id: e.target.value }))}
                placeholder="178414..."
              />
            </div>
            <div>
              <label className="text-xs font-medium text-slate-600">
                Meta System User Access Token {config.meta_ads?.token_masked ? `(${config.meta_ads.token_masked})` : ''}
              </label>
              <Input
                type="password"
                value={metaForm.meta_access_token}
                onChange={(e) => setMetaForm((p) => ({ ...p, meta_access_token: e.target.value }))}
                placeholder="Paste EAAB... token (leave blank to keep existing)"
              />
            </div>
            <div className="md:col-span-2 flex items-center justify-between">
              <span className="text-xs text-slate-500">
                Without a Meta token, all Facebook, WhatsApp Ads & InstaBoost campaigns still work with UTM tracking, spend logging & CRM attribution.
              </span>
              {perms?.can_manage_senders && (
                <Button type="submit" disabled={savingConfig}>
                  {savingConfig ? 'Saving...' : 'Save Meta API Config'}
                </Button>
              )}
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
