import React, { useCallback, useEffect, useRef, useState } from 'react';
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
  History,
  Play,
  BarChart3,
} from 'lucide-react';
import EmojiKeyboardPopover, { toUnicodeFont } from '@/components/marketing/EmojiKeyboardPopover';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const WA_EMOJIS = ['👋', '🎉', '✨', '🔥', '✅', '📄', '🎓', '✈️', '🇦🇺', '🇨🇦', '🇬🇧', '📞', '💬', '👇', '👉', '⏰', '💼', '🏆', '🙏', '🚀', '📌', '💡', '📢', '❤️'];

function renderWaFormattedText(text) {
  const sample = String(text || '').replace(/\{\{1\}\}|\{\{name\}\}/g, 'Rahul');
  return sample.split('\n').map((line, i) => {
    const parts = line.split(/(\*[^*]+\*|_[^_]+_)/g).map((seg, j) => {
      if (seg.startsWith('*') && seg.endsWith('*') && seg.length > 2) {
        return <strong key={j}>{seg.slice(1, -1)}</strong>;
      }
      if (seg.startsWith('_') && seg.endsWith('_') && seg.length > 2) {
        return <em key={j}>{seg.slice(1, -1)}</em>;
      }
      return seg;
    });
    return (
      <div key={i} className="min-h-[16px]">
        {parts}
      </div>
    );
  });
}

const CHANNEL_META = {
  facebook: {
    title: 'Facebook Campaigns & Facebook Marketing',
    defaultChannel: 'facebook_campaign',
    channelOptions: [
      { id: 'facebook_campaign', label: 'Facebook Campaign (Paid Ads)' },
      { id: 'facebook_marketing', label: 'Facebook Marketing (Page / Organic)' },
    ],
    badge: 'bg-blue-50 text-blue-700 border-blue-200',
    icon: Facebook,
  },
  instagram: {
    title: 'Instagram & InstaBoost Campaigns',
    defaultChannel: 'instaboost',
    channelOptions: [{ id: 'instaboost', label: 'InstaBoost (Instagram Boost)' }],
    badge: 'bg-pink-50 text-pink-700 border-pink-200',
    icon: Instagram,
  },
  whatsapp_ads: {
    title: 'WhatsApp Ads (Click-to-WhatsApp)',
    defaultChannel: 'whatsapp_ads',
    channelOptions: [{ id: 'whatsapp_ads', label: 'WhatsApp Ads (Click-to-WhatsApp)' }],
    badge: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    icon: MessageSquare,
  },
};

export default function MultiChannelCampaignsPanel({ mode = 'whatsapp', auth, perms, segments }) {
  const waBodyRef = useRef(null);
  const tmplBodyRef = useRef(null);
  const [loading, setLoading] = useState(true);

  const applyWaFormat = (ref, currentVal, setter, prefix, suffix = '', fallback = 'text') => {
    const el = ref.current;
    const val = String(currentVal || '');
    if (!el) {
      setter(`${val}${prefix}${suffix ? fallback + suffix : ''}`);
      return;
    }
    const start = el.selectionStart ?? val.length;
    const end = el.selectionEnd ?? val.length;
    const selected = val.slice(start, end);
    const inner = selected || (suffix ? fallback : '');
    const next = `${val.slice(0, start)}${prefix}${inner}${suffix}${val.slice(end)}`;
    setter(next);
    setTimeout(() => {
      el.focus();
      const pos = start + prefix.length + inner.length + suffix.length;
      el.setSelectionRange(pos, pos);
    }, 0);
  };
  const applyWaUnicodeFont = (ref, currentVal, setter, styleKey) => {
    const el = ref.current;
    const val = String(currentVal || '');
    if (!el) return;
    const start = el.selectionStart ?? val.length;
    const end = el.selectionEnd ?? val.length;
    const selected = val.slice(start, end) || 'Text';
    const converted = toUnicodeFont(selected, styleKey);
    const next = `${val.slice(0, start)}${converted}${val.slice(end)}`;
    setter(next);
    setTimeout(() => {
      el.focus();
      el.setSelectionRange(start + converted.length, start + converted.length);
    }, 0);
  };
  const [config, setConfig] = useState({ whatsapp: {}, meta_ads: {} });
  const [auditLogs, setAuditLogs] = useState([]);
  const [auditChannelFilter, setAuditChannelFilter] = useState('all');

  // WhatsApp Campaigns state
  const [waCampaigns, setWaCampaigns] = useState([]);
  const [waTemplates, setWaTemplates] = useState([]);
  const [waSegments, setWaSegments] = useState(null);
  const [waSubTab, setWaSubTab] = useState('builder');
  const [uploadingMedia, setUploadingMedia] = useState(false);
  const [waAudienceCount, setWaAudienceCount] = useState(null);
  const [sendingWaId, setSendingWaId] = useState(null);
  const [verifyingTemplate, setVerifyingTemplate] = useState(false);
  const [syncingTemplates, setSyncingTemplates] = useState(false);
  const [templateVerifyResult, setTemplateVerifyResult] = useState(null);
  const [testWaPhone, setTestWaPhone] = useState('');
  const [sendingTestWa, setSendingTestWa] = useState(false);
  const [showCreateTemplate, setShowCreateTemplate] = useState(false);
  const [creatingTemplate, setCreatingTemplate] = useState(false);
  const [newTemplateForm, setNewTemplateForm] = useState({
    name: '',
    category: 'MARKETING',
    language: 'en',
    header_type: 'NONE',
    header_text: '',
    body: 'Hi {{1}}, greetings from LEAMSS! *Claim your consultation slot today.*',
    footer: 'LEAMSS Migration & Education',
    buttons: [
      {
        type: 'QUICK_REPLY',
        text: 'Send Resume',
        url: '',
        auto_reply: 'Thank you {{name}}! Please reply with your resume PDF here or upload it at https://app.leamss.com/start',
      },
    ],
  });
  const [showWaSetup, setShowWaSetup] = useState(false);
  const [savingWaSetup, setSavingWaSetup] = useState(false);
  const [waSetupForm, setWaSetupForm] = useState({
    whatsapp_phone_number_id: '',
    whatsapp_waba_id: '',
    whatsapp_access_token: '',
  });
  const [waForm, setWaForm] = useState({
    name: '',
    message_type: 'text',
    template_name: '',
    language_code: 'en',
    body: 'Hi {{name}}, greetings from LEAMSS! Reply to speak with our senior advisor.',
    media_url: '',
    media_type: 'image',
    target_audience: 'leads',
    audience_filters: { country: 'all', lead_status: 'all', category: 'all', navratri_status: 'all', pa_stage: 'all' },
    custom_phones_text: '',
  });

  // Social & Ads state (Facebook / Instagram / WhatsApp Ads)
  const [socialCampaigns, setSocialCampaigns] = useState([]);
  const [syncingMetaId, setSyncingMetaId] = useState(null);
  const [socialForm, setSocialForm] = useState({
    name: '',
    ad_name: '',
    channel: 'facebook_campaign',
    objective: 'LEADS',
    budget_inr: '5000',
    spend_inr: '0',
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

  // Sync default channel when switching between facebook / instagram / whatsapp_ads
  useEffect(() => {
    if (CHANNEL_META[mode]) {
      setSocialForm((prev) => ({
        ...prev,
        channel: CHANNEL_META[mode].defaultChannel,
        objective: mode === 'whatsapp_ads' ? 'CLICK_TO_WHATSAPP' : 'LEADS',
      }));
    }
  }, [mode]);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const auditCh = mode === 'audit' ? auditChannelFilter : mode;
      const socialCh = CHANNEL_META[mode] ? mode : 'all';
      const [cfgRes, waRes, tmplRes, socRes, audRes, waSegRes] = await Promise.all([
        axios.get(`${API}/campaigns/multichannel/config`, auth),
        axios.get(`${API}/campaigns/multichannel/whatsapp`, auth),
        axios.get(`${API}/campaigns/multichannel/whatsapp/templates`, auth),
        axios.get(`${API}/campaigns/multichannel/social`, { ...auth, params: { channel: socialCh } }),
        axios.get(`${API}/campaigns/multichannel/audit-logs`, { ...auth, params: { channel: auditCh } }).catch(() => ({ data: { logs: [] } })),
        axios.get(`${API}/campaigns/multichannel/whatsapp/audience/segments`, auth).catch(() => ({ data: null })),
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
      setAuditLogs(Array.isArray(audRes.data?.logs) ? audRes.data.logs : []);
      if (waSegRes?.data) setWaSegments(waSegRes.data);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load campaigns');
    } finally {
      setLoading(false);
    }
  }, [auth, mode, auditChannelFilter]);

  useEffect(() => {
    loadData();
  }, [loadData]);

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

  const handleUploadWaMedia = async (e, target = 'campaign') => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingMedia(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await axios.post(`${API}/campaigns/multichannel/whatsapp/upload-media`, fd, {
        headers: { ...auth.headers, 'Content-Type': 'multipart/form-data' },
      });
      if (target === 'template') {
        setNewTemplateForm((p) => ({ ...p, header_media_url: res.data.media_url }));
      } else {
        setWaForm((p) => ({ ...p, media_url: res.data.media_url, media_type: res.data.media_type }));
      }
      toast.success(`Uploaded "${file.name}" from device`);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to upload file');
    } finally {
      setUploadingMedia(false);
      e.target.value = '';
    }
  };

  const handlePhoneCsvUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await axios.post(`${API}/campaigns/multichannel/whatsapp/upload-bulk-contacts`, fd, {
        headers: { ...auth.headers, 'Content-Type': 'multipart/form-data' },
      });
      const phones = res.data?.phones || [];
      if (phones.length === 0) {
        toast.error('No valid phone numbers found in file');
        return;
      }
      setWaForm((p) => ({ ...p, target_audience: 'custom', custom_phones_text: phones.join('\n') }));
      toast.success(`Imported ${phones.length} unique phone numbers from ${file.name}`);
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to parse bulk contacts file');
    } finally {
      e.target.value = '';
    }
  };

  const handleDownloadBulkTemplate = () => {
    window.open(`${API}/campaigns/multichannel/whatsapp/bulk-template.xlsx`, '_blank');
  };

  const handleSaveWa = async (saveAndRun = false) => {
    if (!waForm.name.trim()) {
      toast.error('Please enter a WhatsApp campaign name');
      return;
    }
    if (saveAndRun && !window.confirm('Save and send this WhatsApp campaign live now?')) return;
    try {
      const customPhones = waForm.custom_phones_text.split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean);
      const res = await axios.post(
        `${API}/campaigns/multichannel/whatsapp`,
        { ...waForm, custom_phones: customPhones, save_and_run: saveAndRun },
        auth
      );
      toast.success(res.data?.run_message || (saveAndRun ? 'WhatsApp campaign sent!' : 'WhatsApp draft saved'));
      setWaForm((p) => ({ ...p, name: '', custom_phones_text: '' }));
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save/send WhatsApp campaign');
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

  const handleSyncMetaTemplates = async () => {
    setSyncingTemplates(true);
    try {
      const res = await axios.post(`${API}/campaigns/multichannel/whatsapp/sync-meta-templates`, {}, auth);
      toast.success(res.data?.message || 'Templates synced from Meta');
      if (Array.isArray(res.data?.templates)) setWaTemplates(res.data.templates);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to sync Meta templates');
    } finally {
      setSyncingTemplates(false);
    }
  };

  const handleVerifyTemplate = async (overrideName = null) => {
    const targetName = String(overrideName || waForm.template_name || '').trim();
    if (!targetName) {
      toast.error('Select or enter a template name first');
      return;
    }
    setVerifyingTemplate(true);
    setTemplateVerifyResult(null);
    try {
      const res = await axios.post(
        `${API}/campaigns/multichannel/whatsapp/verify-template`,
        { template_name: targetName },
        auth
      );
      setTemplateVerifyResult(res.data);
      if (res.data?.language) {
        setWaForm((p) => ({ ...p, language_code: res.data.language }));
      }
      if (res.data?.status === 'APPROVED') toast.success(res.data.message);
      else toast.info(res.data?.message || 'Verification checked');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Template verification failed');
    } finally {
      setVerifyingTemplate(false);
    }
  };

  const handleDeleteTemplate = async (name) => {
    if (!window.confirm(`Delete template "${name}" from LEAMSS?`)) return;
    try {
      await axios.delete(`${API}/campaigns/multichannel/whatsapp/templates/${encodeURIComponent(name)}`, auth);
      toast.success('Template deleted');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to delete template');
    }
  };

  const handleSendTestWa = async () => {
    if (!testWaPhone.trim()) {
      toast.error('Enter a test phone number with country code');
      return;
    }
    setSendingTestWa(true);
    try {
      const res = await axios.post(
        `${API}/campaigns/multichannel/whatsapp/send-test`,
        {
          test_phone: testWaPhone.trim(),
          message_type: waForm.message_type,
          template_name: waForm.template_name,
          language_code: waForm.language_code,
          body: waForm.body,
        },
        auth
      );
      toast.success(res.data?.message || 'Test WhatsApp sent!');
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Test WhatsApp failed');
    } finally {
      setSendingTestWa(false);
    }
  };

  const handleCreateTemplate = async () => {
    if (!newTemplateForm.name.trim() || !newTemplateForm.body.trim()) {
      toast.error('Enter template name and body text');
      return;
    }
    setCreatingTemplate(true);
    try {
      const res = await axios.post(
        `${API}/campaigns/multichannel/whatsapp/templates/create-and-submit`,
        { ...newTemplateForm, submit_to_meta: true },
        auth
      );
      toast.success(res.data?.message || 'Template created!');
      if (Array.isArray(res.data?.templates)) setWaTemplates(res.data.templates);
      if (res.data?.template?.name) {
        setWaForm((p) => ({ ...p, message_type: 'template', template_name: res.data.template.name }));
      }
      setShowCreateTemplate(false);
      setNewTemplateForm((p) => ({ ...p, name: '' }));
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to create template');
    } finally {
      setCreatingTemplate(false);
    }
  };

  const handleSaveWaSetup = async (e) => {
    e.preventDefault();
    setSavingWaSetup(true);
    try {
      const res = await axios.put(`${API}/campaigns/multichannel/whatsapp/config`, waSetupForm, auth);
      toast.success(res.data?.message || 'WhatsApp API configured!');
      setShowWaSetup(false);
      setWaSetupForm((p) => ({ ...p, whatsapp_access_token: '' }));
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save WhatsApp API config');
    } finally {
      setSavingWaSetup(false);
    }
  };

  const handleSaveSocial = async (saveAndRun = true) => {
    if (!socialForm.name.trim()) {
      toast.error('Please enter a campaign name');
      return;
    }
    try {
      const res = await axios.post(
        `${API}/campaigns/multichannel/social`,
        {
          ...socialForm,
          budget_inr: Number(socialForm.budget_inr || 0),
          spend_inr: Number(socialForm.spend_inr || 0),
          save_and_run: saveAndRun,
        },
        auth
      );
      toast.success(res.data?.run_message || (saveAndRun ? 'Campaign launched!' : 'Campaign saved as draft'));
      setSocialForm((p) => ({ ...p, name: '', ad_name: '', headline: '', ad_copy: '' }));
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save/launch campaign');
    }
  };

  const handleAddAd = async (camp) => {
    const adName = window.prompt(`New Ad name under "${camp.name}":`, `${camp.name} — Ad ${(camp.ads?.length || 0) + 1}`);
    if (!adName || !adName.trim()) return;
    const headline = window.prompt('Ad Headline:', adName.trim()) || adName.trim();
    try {
      await axios.post(
        `${API}/campaigns/multichannel/social/${camp.id}/ads`,
        { name: adName.trim(), headline },
        auth
      );
      toast.success(`Ad "${adName.trim()}" added with unique tracking link`);
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to add Ad');
    }
  };

  const handleUpdateAdMetrics = async (ad) => {
    const spend = window.prompt(`Spend (₹) for "${ad.name}":`, String(ad.spend_inr || 0));
    if (spend === null) return;
    const impressions = window.prompt(`Impressions for "${ad.name}":`, String(ad.impressions || 0));
    if (impressions === null) return;
    const leads = window.prompt(`Logged Leads for "${ad.name}" (UTM leads auto-count too):`, String(ad.leads_count || 0));
    if (leads === null) return;
    try {
      await axios.put(
        `${API}/campaigns/multichannel/social/ads/${ad.id}`,
        { spend_inr: Number(spend || 0), impressions: Number(impressions || 0), leads_count: Number(leads || 0) },
        auth
      );
      toast.success('Ad metrics updated');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to update Ad');
    }
  };

  const handleDeleteAd = async (adId) => {
    if (!window.confirm('Delete this Ad unit?')) return;
    try {
      await axios.delete(`${API}/campaigns/multichannel/social/ads/${adId}`, auth);
      toast.success('Ad deleted');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to delete Ad');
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

  const handlePullMetaInsights = async (id) => {
    try {
      const res = await axios.post(`${API}/campaigns/multichannel/social/${id}/pull-meta-insights`, {}, auth);
      toast.success(res.data?.message || 'Insights refreshed');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Could not pull Meta Insights');
    }
  };

  const handleDeleteSocial = async (id) => {
    if (!window.confirm('Delete this campaign and all its ads?')) return;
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

  const copyText = (text, label = 'Copied!') => {
    navigator.clipboard?.writeText(text);
    toast.success(label);
  };

  const renderAuditTable = (title) => (
    <Card>
      <CardHeader className="pb-3 flex flex-row items-center justify-between">
        <CardTitle className="text-base flex items-center gap-2">
          <History className="h-4 w-4 text-slate-600" />
          {title} ({auditLogs.length})
        </CardTitle>
        {mode === 'audit' && (
          <select
            className="h-8 rounded-md border border-slate-200 px-2.5 text-xs bg-white"
            value={auditChannelFilter}
            onChange={(e) => setAuditChannelFilter(e.target.value)}
          >
            <option value="all">All Channels</option>
            <option value="email">Email</option>
            <option value="whatsapp">WhatsApp</option>
            <option value="facebook">Facebook</option>
            <option value="instagram">Instagram / InstaBoost</option>
            <option value="whatsapp_ads">WhatsApp Ads</option>
          </select>
        )}
      </CardHeader>
      <CardContent>
        {auditLogs.length === 0 ? (
          <p className="text-xs text-slate-500 py-4 text-center">No audit entries yet for this channel.</p>
        ) : (
          <div className="space-y-2 max-h-80 overflow-y-auto">
            {auditLogs.map((log) => (
              <div key={log.id} className="text-xs border rounded-lg px-3 py-2 flex flex-col md:flex-row md:items-center justify-between gap-1 bg-slate-50/70">
                <div>
                  <Badge variant="outline" className="mr-2 text-[10px]">{log.action}</Badge>
                  <span className="font-medium text-slate-800">{log.campaign_name || '—'}</span>
                  {log.details && <span className="text-slate-500 ml-2">• {log.details}</span>}
                </div>
                <div className="text-[11px] text-slate-400">
                  {log.actor_name || log.actor_email || 'System'} •{' '}
                  {log.created_at
                    ? new Date(log.created_at).toLocaleString('en-IN', {
                        weekday: 'short',
                        day: '2-digit',
                        month: 'short',
                        year: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit',
                        second: '2-digit',
                        hour12: true,
                      })
                    : ''}
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );

  if (loading) {
    return (
      <Card>
        <CardContent className="p-8 text-center text-slate-500 text-sm">Loading...</CardContent>
      </Card>
    );
  }

  // ── AUDIT LOG MODE ──────────────────────────────────────────────
  if (mode === 'audit') {
    return renderAuditTable('Unified Multi-Channel Audit Log');
  }

  // ── CONFIG MODE ─────────────────────────────────────────────────
  if (mode === 'config') {
    return (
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
                Without a Meta token, all campaigns still run locally with live Ad-wise click & UTM CRM lead tracking.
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
    );
  }

  // ── WHATSAPP CAMPAIGNS MODE ─────────────────────────────────────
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
          <div className="flex items-center gap-2">
            {(perms?.can_create || perms?.can_manage_senders) && (
              <Button variant="outline" size="sm" onClick={() => setShowWaSetup((s) => !s)} className="h-7 text-xs bg-white">
                <Settings className="h-3.5 w-3.5 mr-1" /> {showWaSetup ? 'Hide API Setup' : 'Configure WhatsApp API'}
              </Button>
            )}
            <Button variant="ghost" size="sm" onClick={loadData} className="h-7 text-xs">
              <RefreshCw className="h-3.5 w-3.5 mr-1" /> Refresh
            </Button>
          </div>
        </div>

        {showWaSetup && (perms?.can_create || perms?.can_manage_senders) && (
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm">Configure Meta WhatsApp Cloud API (Right Here)</CardTitle>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleSaveWaSetup} className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div>
                  <label className="text-xs font-medium text-slate-600">WhatsApp Phone Number ID *</label>
                  <Input
                    value={waSetupForm.whatsapp_phone_number_id}
                    onChange={(e) => setWaSetupForm((p) => ({ ...p, whatsapp_phone_number_id: e.target.value }))}
                    placeholder="e.g. 491234567890123"
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">WhatsApp Business Account (WABA) ID *</label>
                  <Input
                    value={waSetupForm.whatsapp_waba_id}
                    onChange={(e) => setWaSetupForm((p) => ({ ...p, whatsapp_waba_id: e.target.value }))}
                    placeholder="e.g. 102938475612345"
                  />
                </div>
                <div>
                  <label className="text-xs font-medium text-slate-600">Permanent Access Token *</label>
                  <Input
                    type="password"
                    value={waSetupForm.whatsapp_access_token}
                    onChange={(e) => setWaSetupForm((p) => ({ ...p, whatsapp_access_token: e.target.value }))}
                    placeholder="Paste EAAB... token"
                  />
                </div>
                <div className="md:col-span-3 flex justify-end">
                  <Button type="submit" size="sm" disabled={savingWaSetup} className="bg-emerald-600 hover:bg-emerald-700 text-white">
                    {savingWaSetup ? 'Saving...' : 'Save WhatsApp Cloud API'}
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        )}

        {/* WhatsApp Sub-Tabs (Mirroring Email) */}
        <div className="flex items-center gap-2 border-b border-slate-200 pb-2">
          <Button
            type="button"
            size="sm"
            variant={waSubTab === 'builder' ? 'default' : 'ghost'}
            className={waSubTab === 'builder' ? 'bg-emerald-700 hover:bg-emerald-800 text-white' : 'text-slate-600'}
            onClick={() => setWaSubTab('builder')}
          >
            WhatsApp Campaigns &amp; Templates
          </Button>
          <Button
            type="button"
            size="sm"
            variant={waSubTab === 'audiences' ? 'default' : 'ghost'}
            className={waSubTab === 'audiences' ? 'bg-emerald-700 hover:bg-emerald-800 text-white' : 'text-slate-600'}
            onClick={() => setWaSubTab('audiences')}
          >
            CRM Audiences (WhatsApp)
          </Button>
        </div>

        {waSubTab === 'audiences' ? (
          <div className="space-y-6">
            <div>
              <h3 className="text-base font-semibold text-slate-900">Segregated CRM WhatsApp Lists</h3>
              <p className="text-xs text-slate-500">Click any CRM segment below to launch a WhatsApp campaign with live phone deduplication.</p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3">
              {[
                { title: 'Navratri Offer — All', count: waSegments?.navratri_all ?? 0, desc: 'All Navratri enquiries with WhatsApp/phone', audience: 'navratri', filters: {}, accent: 'border-l-4 border-l-orange-500' },
                { title: 'Navratri — Paid + Resume', count: waSegments?.navratri_paid_resume ?? 0, desc: 'Paid & resume uploaded', audience: 'navratri', filters: { navratri_status: 'paid_resume_received' }, accent: 'border-l-4 border-l-emerald-500' },
                { title: 'Navratri — Paid (No Resume)', count: waSegments?.navratri_paid_no_resume ?? 0, desc: 'Paid, awaiting resume upload', audience: 'navratri', filters: { navratri_status: 'paid_resume_pending' }, accent: 'border-l-4 border-l-amber-500' },
                { title: 'Navratri — Unpaid', count: waSegments?.navratri_unpaid ?? 0, desc: 'Unpaid / payment pending', audience: 'navratri', filters: { navratri_status: 'unpaid' }, accent: 'border-l-4 border-l-rose-500' },
                { title: 'CRM Enquiries / Leads', count: waSegments?.leads ?? 0, desc: 'All CRM leads with phone', audience: 'leads', filters: {}, accent: 'border-l-4 border-l-teal-500' },
                { title: 'Pre-Assessments', count: waSegments?.pre_assessments ?? 0, desc: 'Pre-assessment clients with phone', audience: 'pre_assessments', filters: {}, accent: 'border-l-4 border-l-blue-500' },
                { title: 'Active & All Cases', count: waSegments?.cases ?? 0, desc: 'Cases with phone', audience: 'cases', filters: {}, accent: 'border-l-4 border-l-indigo-500' },
                { title: 'Clients & Partners', count: (waSegments?.clients ?? 0) + (waSegments?.partners ?? 0), desc: `${waSegments?.clients ?? 0} Clients • ${waSegments?.partners ?? 0} Partners`, audience: 'all', filters: {}, accent: 'border-l-4 border-l-slate-500' },
              ].map((seg) => (
                <Card key={seg.title} className={`p-4 border-slate-200 flex flex-col justify-between ${seg.accent}`}>
                  <div>
                    <p className="text-xs font-semibold text-slate-500 uppercase tracking-wide">{seg.title}</p>
                    <p className="text-3xl font-bold text-slate-900 mt-1 tabular-nums">{seg.count}</p>
                    <p className="text-xs text-slate-500 mt-1">{seg.desc}</p>
                  </div>
                  <Button
                    type="button"
                    size="sm"
                    className="mt-4 w-full bg-emerald-600 hover:bg-emerald-700 text-white"
                    onClick={() => {
                      setWaForm((p) => ({
                        ...p,
                        target_audience: seg.audience,
                        audience_filters: { ...p.audience_filters, ...seg.filters },
                      }));
                      setWaSubTab('builder');
                      toast.success(`Loaded "${seg.title}" into WhatsApp campaign`);
                    }}
                  >
                    <Send className="h-3.5 w-3.5 mr-1.5" /> Send WhatsApp
                  </Button>
                </Card>
              ))}
            </div>

            <div className="space-y-3">
              <h3 className="text-base font-semibold text-slate-900">CRM Enquiries by Category (WhatsApp)</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
                {(waSegments?.categories || []).map((cat) => (
                  <Card key={cat.key} className="p-4 border-slate-200 border-l-4 border-l-emerald-500 flex items-center justify-between gap-3">
                    <div>
                      <p className="text-xs font-semibold text-slate-700">{cat.label}</p>
                      <p className="text-2xl font-bold text-slate-900 tabular-nums mt-0.5">{cat.count}</p>
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="border-emerald-600 text-emerald-700 hover:bg-emerald-600 hover:text-white"
                      onClick={() => {
                        setWaForm((p) => ({
                          ...p,
                          target_audience: 'leads',
                          audience_filters: { ...p.audience_filters, category: cat.key },
                        }));
                        setWaSubTab('builder');
                        toast.success(`Selected "${cat.label}" category for WhatsApp`);
                      }}
                    >
                      <Send className="h-3.5 w-3.5 mr-1" /> WhatsApp
                    </Button>
                  </Card>
                ))}
              </div>
            </div>
          </div>
        ) : (
        <>
        {perms?.can_create && (
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                <MessageSquare className="h-4 w-4 text-emerald-600" />
                Create WhatsApp Broadcast / Marketing Campaign
              </CardTitle>
            </CardHeader>
            <CardContent>
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
              <div className="lg:col-span-8 grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <label className="text-xs font-medium text-slate-600">Campaign Name *</label>
                  <Input
                    value={waForm.name}
                    onChange={(e) => setWaForm((p) => ({ ...p, name: e.target.value }))}
                    placeholder="e.g. Navratri PR Offer — WhatsApp Blast"
                  />
                </div>
                <div>
                  <div className="flex items-center justify-between mb-1 gap-2 flex-wrap">
                    <label className="text-xs font-medium text-slate-600">CRM Target Audience</label>
                    <div className="flex items-center gap-3">
                      <button
                        type="button"
                        onClick={handleDownloadBulkTemplate}
                        className="text-[11px] font-medium text-emerald-700 hover:underline"
                      >
                        Download Excel Template
                      </button>
                      <label className="text-[11px] font-medium text-indigo-700 cursor-pointer hover:underline">
                        + Bulk Upload Excel / CSV
                        <input type="file" accept=".xlsx,.xlsm,.csv,.txt" className="hidden" onChange={handlePhoneCsvUpload} />
                      </label>
                    </div>
                  </div>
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
                  <div className="md:col-span-2 space-y-3">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      <div>
                        <div className="flex items-center justify-between mb-1">
                          <label className="text-xs font-medium text-slate-600">Select Template</label>
                          <div className="flex items-center gap-3">
                            <button
                              type="button"
                              onClick={() => setShowCreateTemplate((s) => !s)}
                              className="text-[11px] font-medium text-indigo-700 hover:underline"
                            >
                              {showCreateTemplate ? 'Close Builder' : '+ Create & Submit Template'}
                            </button>
                            <button
                              type="button"
                              onClick={handleSyncMetaTemplates}
                              disabled={syncingTemplates}
                              className="text-[11px] font-medium text-emerald-700 hover:underline disabled:opacity-50"
                            >
                              {syncingTemplates ? 'Syncing...' : 'Sync from Meta'}
                            </button>
                          </div>
                        </div>
                        <select
                          className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                          value={waForm.template_name}
                          onChange={(e) => {
                            setWaForm((p) => ({ ...p, template_name: e.target.value }));
                            setTemplateVerifyResult(null);
                          }}
                        >
                          <option value="">-- Choose WhatsApp Template --</option>
                          {waTemplates.map((t) => (
                            <option key={t.id || t.name} value={t.name}>
                              {t.name} ({t.meta_status || t.category || 'marketing'})
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="text-xs font-medium text-slate-600">Or Enter Meta Template Name &amp; Verify</label>
                        <div className="flex gap-2 mt-1">
                          <Input
                            value={waForm.template_name}
                            onChange={(e) => {
                              setWaForm((p) => ({ ...p, template_name: e.target.value }));
                              setTemplateVerifyResult(null);
                            }}
                            placeholder="e.g. navratri_offer_2026"
                          />
                          <Button
                            type="button"
                            variant="outline"
                            onClick={() => handleVerifyTemplate()}
                            disabled={verifyingTemplate}
                            className="shrink-0"
                          >
                            {verifyingTemplate ? 'Checking...' : 'Verify Template'}
                          </Button>
                        </div>
                      </div>
                    </div>
                    {showCreateTemplate && (
                      <div className="border border-indigo-200 bg-indigo-50/40 rounded-lg p-3 space-y-3">
                        <div className="text-xs font-semibold text-indigo-900">
                          Create &amp; Submit WhatsApp Template to Meta (or Save Locally)
                        </div>
                        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                          <div>
                            <label className="text-[11px] font-medium text-slate-600">Template Name (snake_case) *</label>
                            <Input
                              value={newTemplateForm.name}
                              onChange={(e) => setNewTemplateForm((p) => ({ ...p, name: e.target.value }))}
                              placeholder="e.g. navratri_offer_2026"
                              className="h-8 text-xs bg-white"
                            />
                          </div>
                          <div>
                            <label className="text-[11px] font-medium text-slate-600">Category</label>
                            <select
                              className="w-full h-8 rounded-md border border-slate-200 px-2 text-xs bg-white"
                              value={newTemplateForm.category}
                              onChange={(e) => setNewTemplateForm((p) => ({ ...p, category: e.target.value }))}
                            >
                              <option value="MARKETING">MARKETING</option>
                              <option value="UTILITY">UTILITY</option>
                            </select>
                          </div>
                          <div>
                            <label className="text-[11px] font-medium text-slate-600">Language</label>
                            <Input
                              value={newTemplateForm.language}
                              onChange={(e) => setNewTemplateForm((p) => ({ ...p, language: e.target.value }))}
                              placeholder="en"
                              className="h-8 text-xs bg-white"
                            />
                          </div>
                        </div>
                        <div>
                          <label className="text-[11px] font-medium text-slate-600">Body Text (use {'{{1}}'} for name)</label>
                          <textarea
                            rows={2}
                            className="w-full rounded-md border border-slate-200 p-2 text-xs bg-white"
                            value={newTemplateForm.body}
                            onChange={(e) => setNewTemplateForm((p) => ({ ...p, body: e.target.value }))}
                          />
                        </div>
                        <div className="flex justify-end">
                          <Button
                            type="button"
                            size="sm"
                            onClick={handleCreateTemplate}
                            disabled={creatingTemplate}
                            className="bg-indigo-600 hover:bg-indigo-700 text-white h-8 text-xs"
                          >
                            {creatingTemplate ? 'Submitting...' : 'Create & Submit Template'}
                          </Button>
                        </div>
                      </div>
                    )}
                    {templateVerifyResult && (
                      <div
                        className={`text-xs rounded-lg border px-3 py-2 flex items-center justify-between ${
                          templateVerifyResult.status === 'APPROVED'
                            ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                            : templateVerifyResult.status === 'PENDING' || templateVerifyResult.status === 'LOCAL_ONLY'
                            ? 'bg-amber-50 border-amber-200 text-amber-800'
                            : 'bg-rose-50 border-rose-200 text-rose-800'
                        }`}
                      >
                        <span>{templateVerifyResult.message}</span>
                        <Badge variant="outline" className="text-[11px]">{templateVerifyResult.status}</Badge>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="md:col-span-2 space-y-3">
                    <div>
                      <div className="flex items-center justify-between flex-wrap gap-1 mb-1">
                        <label className="text-xs font-medium text-slate-600">WhatsApp Rich Message Editor</label>
                        <div className="flex items-center gap-1 flex-wrap">
                          <select
                            defaultValue=""
                            onChange={(e) => {
                              if (e.target.value) {
                                applyWaUnicodeFont(waBodyRef, waForm.body, (v) => setWaForm((p) => ({ ...p, body: v })), e.target.value);
                                e.target.value = '';
                              }
                            }}
                            className="h-6 rounded border border-slate-200 bg-white px-1 text-[11px] text-slate-700"
                            title="Apply WhatsApp Font Style to Selected Text"
                          >
                            <option value="" disabled>Font Style</option>
                            <option value="sans_bold">𝗦𝗮𝗻𝘀 𝗕𝗼𝗹𝗱</option>
                            <option value="serif_bold">𝐒𝐞𝐫𝐢𝐟 𝐁𝐨𝐥𝐝</option>
                            <option value="italic">𝐼𝑡𝑎𝑙𝑖𝑐</option>
                            <option value="mono">𝙼𝚘𝚗𝚘𝚜𝚙𝚊𝚌𝚎</option>
                          </select>
                          <button type="button" onClick={() => applyWaFormat(waBodyRef, waForm.body, (v) => setWaForm((p) => ({ ...p, body: v })), '*', '*', 'bold')} className="px-1.5 py-0.5 text-[11px] border rounded bg-slate-50 font-bold" title="Bold">B</button>
                          <button type="button" onClick={() => applyWaFormat(waBodyRef, waForm.body, (v) => setWaForm((p) => ({ ...p, body: v })), '_', '_', 'italic')} className="px-1.5 py-0.5 text-[11px] border rounded bg-slate-50 italic" title="Italic">I</button>
                          <button type="button" onClick={() => applyWaFormat(waBodyRef, waForm.body, (v) => setWaForm((p) => ({ ...p, body: v })), '~', '~', 'strike')} className="px-1.5 py-0.5 text-[11px] border rounded bg-slate-50 line-through" title="Strikethrough">S</button>
                          <button type="button" onClick={() => applyWaFormat(waBodyRef, waForm.body, (v) => setWaForm((p) => ({ ...p, body: v })), '\n• ', '')} className="px-1.5 py-0.5 text-[11px] border rounded bg-slate-50" title="Bullet Point">• List</button>
                          <button type="button" onClick={() => applyWaFormat(waBodyRef, waForm.body, (v) => setWaForm((p) => ({ ...p, body: v })), '{{name}}', '')} className="px-1.5 py-0.5 text-[11px] border rounded bg-slate-50">+ Name</button>
                          <EmojiKeyboardPopover
                            onSelect={(em) => applyWaFormat(waBodyRef, waForm.body, (v) => setWaForm((p) => ({ ...p, body: v })), em, '')}
                            buttonLabel="Emojis"
                          />
                        </div>
                      </div>
                      <textarea
                        ref={waBodyRef}
                        rows={4}
                        className="w-full rounded-md border border-slate-200 p-2.5 text-sm"
                        value={waForm.body}
                        onChange={(e) => setWaForm((p) => ({ ...p, body: e.target.value }))}
                      />
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                      <div>
                        <label className="text-xs font-medium text-slate-600">Attachment Type (Optional)</label>
                        <select
                          className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                          value={waForm.media_type}
                          onChange={(e) => setWaForm((p) => ({ ...p, media_type: e.target.value }))}
                        >
                          <option value="image">Image (JPG / PNG)</option>
                          <option value="document">Document / Brochure (PDF)</option>
                        </select>
                      </div>
                      <div className="md:col-span-2">
                        <div className="flex items-center justify-between mb-1">
                          <label className="text-xs font-medium text-slate-600">Image or PDF Attachment (Upload from Device or Paste URL)</label>
                          <label className="text-[11px] font-medium text-indigo-700 cursor-pointer hover:underline">
                            {uploadingMedia ? 'Uploading...' : '+ Upload from Device'}
                            <input type="file" accept="image/*,.pdf" className="hidden" onChange={(e) => handleUploadWaMedia(e, 'campaign')} />
                          </label>
                        </div>
                        <Input
                          value={waForm.media_url}
                          onChange={(e) => setWaForm((p) => ({ ...p, media_url: e.target.value }))}
                          placeholder="Upload from device or paste https://..."
                        />
                      </div>
                    </div>
                  </div>
                )}

                <div className="md:col-span-2 flex flex-col sm:flex-row items-stretch sm:items-center gap-2 bg-slate-50 border border-slate-200 rounded-lg p-2.5">
                  <span className="text-xs font-medium text-slate-600 shrink-0">Verify Delivery on Your Phone:</span>
                  <Input
                    value={testWaPhone}
                    onChange={(e) => setTestWaPhone(e.target.value)}
                    placeholder="+919876543210"
                    className="h-8 text-xs bg-white max-w-xs"
                  />
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={handleSendTestWa}
                    disabled={sendingTestWa}
                    className="h-8 text-xs shrink-0"
                  >
                    <Send className="h-3 w-3 mr-1" />
                    {sendingTestWa ? 'Sending Test...' : 'Send Test WhatsApp'}
                  </Button>
                </div>

                {waForm.target_audience === 'custom' && (
                  <div className="md:col-span-2 space-y-2">
                    <div className="flex items-center justify-between flex-wrap gap-2">
                      <label className="text-xs font-medium text-slate-600">Bulk Phone Numbers (Paste or Upload Excel / CSV)</label>
                      <div className="flex items-center gap-3">
                        <button
                          type="button"
                          onClick={handleDownloadBulkTemplate}
                          className="text-xs font-medium text-emerald-700 hover:underline"
                        >
                          Download Excel Template
                        </button>
                        <label className="text-xs font-medium text-indigo-700 cursor-pointer hover:underline">
                          + Upload Excel / CSV
                          <input type="file" accept=".xlsx,.xlsm,.csv,.txt" className="hidden" onChange={handlePhoneCsvUpload} />
                        </label>
                      </div>
                    </div>
                    <textarea
                      rows={3}
                      className="w-full rounded-md border border-slate-200 p-2.5 text-sm"
                      placeholder="+919876543210, +919811122233 (one per line or comma-separated)"
                      value={waForm.custom_phones_text}
                      onChange={(e) => setWaForm((p) => ({ ...p, custom_phones_text: e.target.value }))}
                    />
                  </div>
                )}

                <div className="md:col-span-2 flex flex-wrap items-center justify-between gap-2 pt-1">
                  <div className="text-xs text-slate-600 flex items-center gap-1.5">
                    <Users className="h-3.5 w-3.5 text-emerald-600" />
                    Matched Phone Recipients: <strong>{waAudienceCount ?? '—'}</strong>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button type="button" variant="outline" onClick={() => handleSaveWa(false)}>
                      <Plus className="h-4 w-4 mr-1" /> Save Draft
                    </Button>
                    {perms?.can_send && (
                      <Button type="button" onClick={() => handleSaveWa(true)} className="bg-emerald-600 hover:bg-emerald-700 text-white">
                        <Play className="h-4 w-4 mr-1" /> Save & Run Live
                      </Button>
                    )}
                  </div>
                </div>
              </div>

              {/* Side-by-Side Live WhatsApp Phone Preview */}
              <div className="lg:col-span-4">
                <div className="text-xs font-semibold text-slate-700 mb-2">Live WhatsApp Preview</div>
                <div className="rounded-2xl overflow-hidden border border-slate-300 shadow-sm bg-[#efeae2]">
                  <div className="bg-[#075e54] text-white px-3 py-2 flex items-center gap-2 text-xs font-semibold">
                    <div className="h-6 w-6 rounded-full bg-emerald-400/30 flex items-center justify-center text-[11px]">L</div>
                    <div>
                      <div>LEAMSS Advisory</div>
                      <div className="text-[10px] text-emerald-100 font-normal">WhatsApp Business</div>
                    </div>
                  </div>
                  <div className="p-3 min-h-[200px]">
                    <div className="bg-white rounded-xl rounded-tl-none shadow-xs overflow-hidden border border-slate-200">
                      {waForm.message_type === 'text' && waForm.media_url && waForm.media_type === 'image' && (
                        <img src={waForm.media_url} alt="Attachment" className="w-full max-h-40 object-cover" />
                      )}
                      {waForm.message_type === 'text' && waForm.media_url && waForm.media_type === 'document' && (
                        <div className="bg-slate-100 px-3 py-2 text-xs font-medium text-slate-700 border-b">📄 PDF Attachment</div>
                      )}
                      <div className="px-3 py-2.5 text-xs text-slate-800 leading-relaxed">
                        {waForm.message_type === 'template' ? (
                          (() => {
                            const sel = waTemplates.find((t) => t.name === waForm.template_name);
                            return sel?.body
                              ? renderWaFormattedText(sel.body)
                              : <span className="text-slate-400">Template: {waForm.template_name || 'Select a template...'}</span>;
                          })()
                        ) : (
                          renderWaFormattedText(waForm.body || 'Start typing your WhatsApp message...')
                        )}
                      </div>
                      <div className="px-3 pb-1.5 text-right text-[10px] text-slate-400">12:00 PM ✓✓</div>
                    </div>
                  </div>
                </div>
              </div>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Dedicated Always-Visible WhatsApp Templates Section */}
        <Card>
          <CardHeader className="pb-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <CardTitle className="text-base flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-indigo-600" />
              WhatsApp Templates — Create, Verify &amp; Use ({waTemplates.length})
            </CardTitle>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={handleSyncMetaTemplates}
                disabled={syncingTemplates}
              >
                <RefreshCw className="h-3.5 w-3.5 mr-1" />
                {syncingTemplates ? 'Syncing...' : 'Sync from Meta'}
              </Button>
        {perms?.can_create && (
                <Button
                  type="button"
                  size="sm"
                  onClick={() => setShowCreateTemplate((s) => !s)}
                  className="bg-indigo-600 hover:bg-indigo-700 text-white"
                >
                  <Plus className="h-3.5 w-3.5 mr-1" />
                  {showCreateTemplate ? 'Close Builder' : 'Create Template'}
                </Button>
              )}
            </div>
          </CardHeader>
          <CardContent className="space-y-4">
            {showCreateTemplate && perms?.can_create && (
              <div className="border border-indigo-200 bg-indigo-50/40 rounded-xl p-4 grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
                <div className="lg:col-span-7 space-y-3">
                <div className="text-xs font-semibold text-indigo-900">
                  Create &amp; Submit New WhatsApp Template to Meta
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div>
                    <label className="text-[11px] font-medium text-slate-600">Template Name (snake_case) *</label>
                    <Input
                      value={newTemplateForm.name}
                      onChange={(e) => setNewTemplateForm((p) => ({ ...p, name: e.target.value }))}
                      placeholder="e.g. navratri_offer_2026"
                      className="h-8 text-xs bg-white"
                    />
                  </div>
                  <div>
                    <label className="text-[11px] font-medium text-slate-600">Category</label>
                    <select
                      className="w-full h-8 rounded-md border border-slate-200 px-2 text-xs bg-white"
                      value={newTemplateForm.category}
                      onChange={(e) => setNewTemplateForm((p) => ({ ...p, category: e.target.value }))}
                    >
                      <option value="MARKETING">MARKETING</option>
                      <option value="UTILITY">UTILITY</option>
                    </select>
                  </div>
                  <div>
                    <label className="text-[11px] font-medium text-slate-600">Language</label>
                    <Input
                      value={newTemplateForm.language}
                      onChange={(e) => setNewTemplateForm((p) => ({ ...p, language: e.target.value }))}
                      placeholder="en"
                      className="h-8 text-xs bg-white"
                    />
                  </div>
                </div>
                <div>
                  <div className="flex items-center justify-between flex-wrap gap-1 mb-1">
                    <label className="text-[11px] font-medium text-slate-600">Body Text Editor (*bold*, _italic_, ~strike~, {'{{1}}'})</label>
                    <div className="flex items-center gap-1 flex-wrap">
                      <select
                        defaultValue=""
                        onChange={(e) => {
                          if (e.target.value) {
                            applyWaUnicodeFont(tmplBodyRef, newTemplateForm.body, (v) => setNewTemplateForm((p) => ({ ...p, body: v })), e.target.value);
                            e.target.value = '';
                          }
                        }}
                        className="h-6 rounded border border-slate-200 bg-white px-1 text-[10px] text-slate-700"
                        title="Apply WhatsApp Font Style to Selected Text"
                      >
                        <option value="" disabled>Font Style</option>
                        <option value="sans_bold">𝗦𝗮𝗻𝘀 𝗕𝗼𝗹𝗱</option>
                        <option value="serif_bold">𝐒𝐞𝐫𝐢𝐟 𝐁𝐨𝐥𝐝</option>
                        <option value="italic">𝐼𝑡𝑎𝑙𝑖𝑐</option>
                        <option value="mono">𝙼𝚘𝚗𝚘𝚜𝚙𝚊𝚌𝚎</option>
                      </select>
                      <button type="button" onClick={() => applyWaFormat(tmplBodyRef, newTemplateForm.body, (v) => setNewTemplateForm((p) => ({ ...p, body: v })), '*', '*', 'bold')} className="px-1.5 py-0.5 text-[10px] border rounded bg-white font-bold">B</button>
                      <button type="button" onClick={() => applyWaFormat(tmplBodyRef, newTemplateForm.body, (v) => setNewTemplateForm((p) => ({ ...p, body: v })), '_', '_', 'italic')} className="px-1.5 py-0.5 text-[10px] border rounded bg-white italic">I</button>
                      <button type="button" onClick={() => applyWaFormat(tmplBodyRef, newTemplateForm.body, (v) => setNewTemplateForm((p) => ({ ...p, body: v })), '~', '~', 'strike')} className="px-1.5 py-0.5 text-[10px] border rounded bg-white line-through">S</button>
                      <button type="button" onClick={() => applyWaFormat(tmplBodyRef, newTemplateForm.body, (v) => setNewTemplateForm((p) => ({ ...p, body: v })), '\n• ', '')} className="px-1.5 py-0.5 text-[10px] border rounded bg-white">• List</button>
                      <button type="button" onClick={() => applyWaFormat(tmplBodyRef, newTemplateForm.body, (v) => setNewTemplateForm((p) => ({ ...p, body: v })), '{{1}}', '')} className="px-1.5 py-0.5 text-[10px] border rounded bg-white">+ {'{{1}}'}</button>
                      <EmojiKeyboardPopover
                        onSelect={(em) => applyWaFormat(tmplBodyRef, newTemplateForm.body, (v) => setNewTemplateForm((p) => ({ ...p, body: v })), em, '')}
                        buttonLabel="Emojis"
                        compact
                      />
                    </div>
                  </div>
                  <textarea
                    ref={tmplBodyRef}
                    rows={4}
                    className="w-full rounded-md border border-slate-200 p-2 text-xs bg-white"
                    value={newTemplateForm.body}
                    onChange={(e) => setNewTemplateForm((p) => ({ ...p, body: e.target.value }))}
                  />
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                  <div>
                    <label className="text-[11px] font-medium text-slate-600">Header (Image / Document / Text)</label>
                    <select
                      className="w-full h-8 rounded-md border border-slate-200 px-2 text-xs bg-white"
                      value={newTemplateForm.header_type}
                      onChange={(e) => setNewTemplateForm((p) => ({ ...p, header_type: e.target.value }))}
                    >
                      <option value="NONE">None</option>
                      <option value="IMAGE">Image Attachment</option>
                      <option value="DOCUMENT">Document / PDF</option>
                      <option value="TEXT">Bold Title Text</option>
                    </select>
                  </div>
                  {(newTemplateForm.header_type === 'IMAGE' || newTemplateForm.header_type === 'DOCUMENT') && (
                    <div>
                      <div className="flex items-center justify-between">
                        <label className="text-[11px] font-medium text-slate-600">Upload Sample {newTemplateForm.header_type}</label>
                        <label className="text-[11px] text-indigo-700 cursor-pointer hover:underline">
                          {uploadingMedia ? 'Uploading...' : '+ Upload from Device'}
                          <input type="file" accept="image/*,.pdf" className="hidden" onChange={(e) => handleUploadWaMedia(e, 'template')} />
                        </label>
                      </div>
                      <Input
                        value={newTemplateForm.header_media_url || ''}
                        onChange={(e) => setNewTemplateForm((p) => ({ ...p, header_media_url: e.target.value }))}
                        placeholder="Uploaded file URL..."
                        className="h-8 text-xs bg-white"
                      />
                    </div>
                  )}
                  {newTemplateForm.header_type === 'TEXT' && (
                    <div>
                      <label className="text-[11px] font-medium text-slate-600">Header Title</label>
                      <Input
                        value={newTemplateForm.header_text}
                        onChange={(e) => setNewTemplateForm((p) => ({ ...p, header_text: e.target.value }))}
                        placeholder="e.g. Navratri PR Offer"
                        className="h-8 text-xs bg-white"
                      />
                    </div>
                  )}
                  <div>
                    <label className="text-[11px] font-medium text-slate-600">Footer Text (Optional)</label>
                    <Input
                      value={newTemplateForm.footer}
                      onChange={(e) => setNewTemplateForm((p) => ({ ...p, footer: e.target.value }))}
                      placeholder="LEAMSS Advisory"
                      className="h-8 text-xs bg-white"
                    />
                  </div>
                </div>
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <label className="text-[11px] font-medium text-slate-600">Buttons (e.g. "Send Resume", "Upload Resume" URL)</label>
                    {(newTemplateForm.buttons || []).length < 3 && (
                      <button
                        type="button"
                        className="text-[11px] text-indigo-700 hover:underline"
                        onClick={() =>
                          setNewTemplateForm((p) => ({
                            ...p,
                            buttons: [...(p.buttons || []), { type: 'QUICK_REPLY', text: '', url: '', auto_reply: '' }],
                          }))
                        }
                      >
                        + Add Button
                      </button>
                    )}
                  </div>
                  {(newTemplateForm.buttons || []).map((btn, idx) => (
                    <div key={idx} className="grid grid-cols-1 md:grid-cols-3 gap-2">
                      <select
                        className="h-8 rounded-md border border-slate-200 px-2 text-xs bg-white"
                        value={btn.type}
                        onChange={(e) => {
                          const next = [...newTemplateForm.buttons];
                          next[idx] = { ...next[idx], type: e.target.value };
                          setNewTemplateForm((p) => ({ ...p, buttons: next }));
                        }}
                      >
                        <option value="QUICK_REPLY">Quick Reply (e.g. Send Resume)</option>
                        <option value="URL">Website / Upload Link (URL)</option>
                      </select>
                      <Input
                        value={btn.text}
                        onChange={(e) => {
                          const next = [...newTemplateForm.buttons];
                          next[idx] = { ...next[idx], text: e.target.value };
                          setNewTemplateForm((p) => ({ ...p, buttons: next }));
                        }}
                        placeholder="Button Label (max 25 chars)"
                        className="h-8 text-xs bg-white"
                      />
                      {btn.type === 'URL' ? (
                        <Input
                          value={btn.url}
                          onChange={(e) => {
                            const next = [...newTemplateForm.buttons];
                            next[idx] = { ...next[idx], url: e.target.value };
                            setNewTemplateForm((p) => ({ ...p, buttons: next }));
                          }}
                          placeholder="https://app.leamss.com/upload"
                          className="h-8 text-xs bg-white"
                        />
                      ) : (
                        <Input
                          value={btn.auto_reply || ''}
                          onChange={(e) => {
                            const next = [...newTemplateForm.buttons];
                            next[idx] = { ...next[idx], auto_reply: e.target.value };
                            setNewTemplateForm((p) => ({ ...p, buttons: next }));
                          }}
                          placeholder="Next message when clicked (e.g. Please upload resume...)"
                          className="h-8 text-xs bg-white"
                        />
                      )}
                    </div>
                  ))}
                </div>
                <div className="flex justify-end">
                  <Button
                    type="button"
                    size="sm"
                    onClick={handleCreateTemplate}
                    disabled={creatingTemplate}
                    className="bg-indigo-600 hover:bg-indigo-700 text-white h-8 text-xs"
                  >
                    {creatingTemplate ? 'Submitting...' : 'Create & Submit Template'}
                  </Button>
                </div>
                </div>

                {/* Side-by-Side Live WhatsApp Phone Preview */}
                <div className="lg:col-span-5">
                  <div className="text-[11px] font-semibold text-indigo-900 mb-2">Live WhatsApp Preview</div>
                  <div className="max-w-sm rounded-2xl overflow-hidden border border-slate-300 shadow-sm bg-[#efeae2]">
                    <div className="bg-[#075e54] text-white px-3 py-2 flex items-center gap-2 text-xs font-semibold">
                      <div className="h-6 w-6 rounded-full bg-emerald-400/30 flex items-center justify-center text-[11px]">L</div>
                      <div>
                        <div>LEAMSS Advisory</div>
                        <div className="text-[10px] text-emerald-100 font-normal">Official Business Account</div>
                      </div>
                    </div>
                    <div className="p-3">
                      <div className="bg-white rounded-xl rounded-tl-none shadow-xs overflow-hidden border border-slate-200">
                        {newTemplateForm.header_type === 'IMAGE' && (
                          newTemplateForm.header_media_url ? (
                            <img src={newTemplateForm.header_media_url} alt="Header" className="w-full max-h-40 object-cover" />
                          ) : (
                            <div className="bg-slate-100 text-slate-400 text-[11px] py-6 text-center">Image Header Preview</div>
                          )
                        )}
                        {newTemplateForm.header_type === 'DOCUMENT' && (
                          <div className="bg-slate-100 px-3 py-2 text-xs font-medium text-slate-700 border-b">
                            📄 PDF Attachment {newTemplateForm.header_media_url ? '(Uploaded)' : ''}
                          </div>
                        )}
                        {newTemplateForm.header_type === 'TEXT' && newTemplateForm.header_text && (
                          <div className="px-3 pt-2.5 font-bold text-xs text-slate-900">{newTemplateForm.header_text}</div>
                        )}
                        <div className="px-3 py-2 text-xs text-slate-800 leading-relaxed">
                          {renderWaFormattedText(newTemplateForm.body)}
                        </div>
                        {newTemplateForm.footer && (
                          <div className="px-3 pb-2 text-[10px] text-slate-400">{newTemplateForm.footer}</div>
                        )}
                        {(newTemplateForm.buttons || []).filter((b) => b.text).length > 0 && (
                          <div className="border-t border-slate-100 divide-y divide-slate-100">
                            {(newTemplateForm.buttons || []).filter((b) => b.text).map((b, i) => (
                              <div key={i} className="py-2 px-3 text-center text-xs font-medium text-[#027eb5]">
                                {b.type === 'URL' ? '🔗 ' : '↩️ '}{b.text}
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {waTemplates.length === 0 ? (
              <p className="text-sm text-slate-500 py-4 text-center">
                No WhatsApp templates yet. Click <strong>Create Template</strong> or <strong>Sync from Meta</strong> above.
              </p>
            ) : (
              <div className="space-y-2.5">
                {waTemplates.map((t) => (
                  <div key={t.id || t.name} className="border rounded-xl p-3 flex flex-col md:flex-row md:items-center justify-between gap-2 bg-white">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-sm text-slate-900">{t.name}</span>
                        <Badge variant="outline" className="text-[11px]">{t.category || 'marketing'}</Badge>
                        <Badge variant="outline" className="text-[11px]">{t.language || 'en'}</Badge>
                        <Badge
                          variant="outline"
                          className={
                            t.meta_status === 'APPROVED'
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200 text-[11px]'
                              : t.meta_status === 'PENDING'
                              ? 'bg-amber-50 text-amber-700 border-amber-200 text-[11px]'
                              : 'bg-slate-50 text-slate-600 text-[11px]'
                          }
                        >
                          {t.meta_status || 'LOCAL'}
                        </Badge>
                      </div>
                      {t.body && <p className="text-xs text-slate-500 mt-1 line-clamp-2">{t.body}</p>}
                    </div>
                    <div className="flex flex-wrap items-center gap-2 shrink-0">
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-7 text-xs"
                        onClick={() => handleVerifyTemplate(t.name)}
                      >
                        Verify on Meta
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        className="h-7 text-xs bg-emerald-600 hover:bg-emerald-700 text-white"
                        onClick={() => {
                          setWaForm((p) => ({
                            ...p,
                            message_type: 'template',
                            template_name: t.name,
                            language_code: t.language || 'en',
                          }));
                          toast.success(`Selected template "${t.name}" in campaign form above`);
                        }}
                      >
                        Use in Campaign
                      </Button>
                      {perms?.can_delete && (
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          className="h-7 px-2"
                          onClick={() => handleDeleteTemplate(t.name)}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-rose-500" />
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base">WhatsApp Campaigns ({waCampaigns.length})</CardTitle>
          </CardHeader>
          <CardContent>
            {waCampaigns.length === 0 ? (
              <p className="text-sm text-slate-500 py-6 text-center">No WhatsApp campaigns yet.</p>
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

        {renderAuditTable('WhatsApp Audit Log')}
        </>
        )}
      </div>
    );
  }

  // ── CHANNEL-SCOPED SOCIAL / ADS MODE (facebook | instagram | whatsapp_ads) ──
  const chMeta = CHANNEL_META[mode] || CHANNEL_META.facebook;
  const ChIcon = chMeta.icon;

  return (
    <div className="space-y-6">
      {perms?.can_create && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base flex items-center gap-2">
              <ChIcon className="h-4 w-4 text-indigo-600" />
              Create & Launch — {chMeta.title}
            </CardTitle>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {chMeta.channelOptions.length > 1 && (
                <div>
                  <label className="text-xs font-medium text-slate-600">Campaign Type *</label>
                  <select
                    className="w-full h-9 rounded-md border border-slate-200 px-3 text-sm bg-white"
                    value={socialForm.channel}
                    onChange={(e) => setSocialForm((p) => ({ ...p, channel: e.target.value }))}
                  >
                    {chMeta.channelOptions.map((opt) => (
                      <option key={opt.id} value={opt.id}>{opt.label}</option>
                    ))}
                  </select>
                </div>
              )}
              <div>
                <label className="text-xs font-medium text-slate-600">Campaign Name *</label>
                <Input
                  value={socialForm.name}
                  onChange={(e) => setSocialForm((p) => ({ ...p, name: e.target.value }))}
                  placeholder={`e.g. ${chMeta.channelOptions[0].label} — AU PR`}
                />
              </div>
              <div>
                <label className="text-xs font-medium text-slate-600">First Ad Name (Ad-wise Tracking)</label>
                <Input
                  value={socialForm.ad_name}
                  onChange={(e) => setSocialForm((p) => ({ ...p, ad_name: e.target.value }))}
                  placeholder="e.g. Ad 1 — Carousel Creative"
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
                <label className="text-xs font-medium text-slate-600">Destination URL</label>
                <Input
                  value={socialForm.destination_url}
                  onChange={(e) => setSocialForm((p) => ({ ...p, destination_url: e.target.value }))}
                />
              </div>
              <div className="md:col-span-2">
                <label className="text-xs font-medium text-slate-600">Target Audience</label>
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

              <div className="md:col-span-3 flex items-center justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => handleSaveSocial(false)}>
                  <Plus className="h-4 w-4 mr-1" /> Save Draft
                </Button>
                <Button type="button" onClick={() => handleSaveSocial(true)} className="bg-indigo-600 hover:bg-indigo-700 text-white">
                  <Play className="h-4 w-4 mr-1" /> Save & Run Campaign
                </Button>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader className="pb-3 flex flex-row items-center justify-between">
          <CardTitle className="text-base">{chMeta.title} ({socialCampaigns.length})</CardTitle>
          <Button variant="ghost" size="sm" onClick={loadData}>
            <RefreshCw className="h-3.5 w-3.5 mr-1" /> Refresh Tracking
          </Button>
        </CardHeader>
        <CardContent>
          {socialCampaigns.length === 0 ? (
            <p className="text-sm text-slate-500 py-6 text-center">No campaigns yet in this channel.</p>
          ) : (
            <div className="space-y-4">
              {socialCampaigns.map((c) => (
                <div key={c.id} className="border rounded-xl p-4 bg-white space-y-3">
                  <div className="flex flex-col md:flex-row md:items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-slate-900">{c.name}</span>
                      <Badge variant="outline" className={chMeta.badge}>{c.channel_label}</Badge>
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
        {perms?.can_create && (
                        <Button size="sm" variant="outline" onClick={() => handleAddAd(c)}>
                          <Plus className="h-3.5 w-3.5 mr-1" /> Add Ad
                        </Button>
                      )}
        {perms?.can_create && (
                        <Button size="sm" variant="outline" onClick={() => handleToggleSocialStatus(c)}>
                          {c.status === 'active' ? 'Pause' : 'Run / Activate'}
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
                          {syncingMetaId === c.id ? 'Syncing...' : 'Sync to Meta'}
                        </Button>
                      )}
                      {c.meta_campaign_id && (
                        <Button size="sm" variant="outline" onClick={() => handlePullMetaInsights(c.id)}>
                          <BarChart3 className="h-3.5 w-3.5 mr-1" /> Pull Meta Stats
                        </Button>
                      )}
                      {perms?.can_delete && (
                        <Button size="sm" variant="outline" onClick={() => handleDeleteSocial(c.id)}>
                          <Trash2 className="h-3.5 w-3.5 text-rose-600" />
                        </Button>
                      )}
                    </div>
                  </div>

                  {/* Campaign-wise Totals */}
                  <div className="grid grid-cols-2 md:grid-cols-6 gap-2 text-xs bg-slate-50 rounded-lg p-2.5">
                    <div>Budget: <strong>₹{Number(c.budget_inr || 0).toLocaleString()}</strong></div>
                    <div>Spend: <strong>₹{Number(c.spend_inr || 0).toLocaleString()}</strong></div>
                    <div>Impressions: <strong>{c.impressions || 0}</strong></div>
                    <div>Clicks (CTR): <strong>{c.clicks || 0} ({c.ctr_pct || 0}%)</strong></div>
                    <div>Total Leads: <strong>{c.effective_leads || 0}</strong></div>
                    <div>Cost / Lead: <strong>₹{c.cpl_inr || 0}</strong></div>
                  </div>

                  {/* Ad-wise Breakdown */}
                  <div className="space-y-2 pt-1">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      Ad-Wise Tracking ({(c.ads || []).length} Ads)
                    </div>
                    {(c.ads || []).map((ad) => (
                      <div key={ad.id} className="border border-slate-200 rounded-lg p-3 bg-slate-50/50 flex flex-col gap-2">
                        <div className="flex flex-col md:flex-row md:items-center justify-between gap-2">
                          <div>
                            <span className="font-medium text-sm text-slate-800">{ad.name}</span>
                            <span className="ml-2 text-[11px] text-slate-400">utm_content: {ad.utm_content}</span>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Button
                              size="sm"
                              variant="outline"
                              className="h-7 text-xs"
                              onClick={() => copyText(ad.tracking_click_url || ad.utm_url, 'Trackable Ad Link copied!')}
                            >
                              <Copy className="h-3 w-3 mr-1" /> Copy Trackable Ad Link
                            </Button>
        {perms?.can_create && (
                              <Button size="sm" variant="outline" className="h-7 text-xs" onClick={() => handleUpdateAdMetrics(ad)}>
                                Edit Spend / Stats
                              </Button>
                            )}
                            {perms?.can_delete && (
                              <Button size="sm" variant="ghost" className="h-7 px-2" onClick={() => handleDeleteAd(ad.id)}>
                                <Trash2 className="h-3 w-3 text-rose-500" />
                              </Button>
                            )}
                          </div>
                        </div>
                        <div className="grid grid-cols-2 md:grid-cols-6 gap-2 text-[11px] text-slate-600">
                          <div>Spend: <strong>₹{Number(ad.spend_inr || 0).toLocaleString()}</strong></div>
                          <div>Impr: <strong>{ad.impressions || 0}</strong></div>
                          <div>Clicks: <strong>{ad.clicks || 0}</strong></div>
                          <div>CTR: <strong>{ad.ctr_pct || 0}%</strong></div>
                          <div>Leads: <strong>{ad.effective_leads || 0}</strong></div>
                          <div>CPL: <strong>₹{ad.cpl_inr || 0}</strong></div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      {renderAuditTable(`${chMeta.title} — Audit Log`)}
    </div>
  );
}
