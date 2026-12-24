import { useState, useEffect, useCallback, useMemo } from 'react';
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
import {
  Sparkles, ArrowLeft, Wand2, Copy, RefreshCw, Save,
  Megaphone, FileText, Mail, Share2, Newspaper, Target,
  Clock, Languages, Loader2, Calendar, Trash2, CheckCircle2,
  FolderOpen, Plus, Search, Globe,
} from 'lucide-react';
import WebsiteBlogsPanel from '@/components/marketing/WebsiteBlogsPanel';
import SocialMediaPanel from '@/components/marketing/SocialMediaPanel';
import ContentApprovalsPanel from '@/components/marketing/ContentApprovalsPanel';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const CONTENT_TYPES = [
  { id: 'social_post', label: 'Social Post', icon: Share2 },
  { id: 'email', label: 'Email', icon: Mail },
  { id: 'blog', label: 'Blog', icon: Newspaper },
  { id: 'landing_copy', label: 'Landing Copy', icon: FileText },
  { id: 'press_release', label: 'Press Release', icon: Megaphone },
  { id: 'ad_copy', label: 'Ad Copy', icon: Target },
];

const PLATFORMS = [
  { id: 'instagram', label: 'Instagram' },
  { id: 'linkedin', label: 'LinkedIn' },
  { id: 'facebook', label: 'Facebook' },
  { id: 'youtube', label: 'YouTube' },
  { id: 'blog', label: 'Website Blog' },
  { id: 'email', label: 'Email Newsletter' },
  { id: 'whatsapp', label: 'WhatsApp' },
];

const VOICES = ['professional', 'conversational', 'authoritative', 'empathetic', 'witty'];
const LANGS = [
  { id: 'en', label: 'English' },
  { id: 'hi', label: 'Hindi' },
  { id: 'hinglish', label: 'Hinglish' },
];

const STATUS_BADGE = {
  draft: 'bg-slate-100 text-slate-700 border-slate-200',
  review: 'bg-amber-50 text-amber-700 border-amber-200',
  scheduled: 'bg-blue-50 text-blue-700 border-blue-200',
  published: 'bg-emerald-50 text-emerald-700 border-emerald-200',
};

export default function MarketingContentStudio() {
  const navigate = useNavigate();
  const token = localStorage.getItem('token');
  const auth = useMemo(() => ({ headers: { Authorization: `Bearer ${token}` } }), [token]);

  const [tab, setTab] = useState('creator');
  const [form, setForm] = useState({
    title: '',
    brief: '',
    content_type: 'social_post',
    platform: 'instagram',
    target_audience: 'Indian IT & Skilled Professionals',
    keywords: '',
    brand_voice: 'professional',
    language: 'en',
    variants_count: 3,
    scheduled_date: '',
    status: 'draft',
  });
  const [variants, setVariants] = useState([]);
  const [selectedVariant, setSelectedVariant] = useState(null);
  const [finalContent, setFinalContent] = useState('');
  const [editingDraftId, setEditingDraftId] = useState(null);
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);

  const [drafts, setDrafts] = useState([]);
  const [loadingDrafts, setLoadingDrafts] = useState(false);
  const [librarySearch, setLibrarySearch] = useState('');
  const [libraryStatus, setLibraryStatus] = useState('all');
  const [prefillBlog, setPrefillBlog] = useState(null);

  const loadDrafts = useCallback(async () => {
    setLoadingDrafts(true);
    try {
      const { data } = await axios.get(`${API}/content-studio/drafts`, auth);
      setDrafts(Array.isArray(data) ? data : []);
    } catch {
      // silent if empty
    } finally {
      setLoadingDrafts(false);
    }
  }, [auth]);

  useEffect(() => {
    loadDrafts();
  }, [loadDrafts]);

  const generate = async () => {
    if (!form.brief.trim()) {
      toast.error('Please enter a brief or topic first');
      return;
    }
    setGenerating(true);
    try {
      const payload = {
        brief: form.brief,
        content_type: form.content_type,
        target_audience: form.target_audience,
        keywords: form.keywords.split(',').map((k) => k.trim()).filter(Boolean),
        brand_voice: form.brand_voice,
        language: form.language,
        variants_count: Number(form.variants_count) || 3,
      };
      const { data } = await axios.post(`${API}/content-studio/generate`, payload, auth);
      setVariants(data.variants || []);
      setSelectedVariant(null);
      toast.success(`Generated ${data.variants?.length || 0} AI variants`);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'AI generation unavailable — you can still write & save manually below');
    } finally {
      setGenerating(false);
    }
  };

  const selectVariant = (v) => {
    setSelectedVariant(v.variant_number);
    setFinalContent(`Headline / Subject: ${v.subject_or_headline}\n\n${v.body}\n\nCTA: ${v.cta}`);
    toast.success(`Loaded variant ${v.variant_number} into editor`);
  };

  const saveContent = async () => {
    const title = (form.title || form.brief || '').trim().slice(0, 80);
    if (!title && !finalContent.trim()) {
      toast.error('Enter a Title or Content before saving');
      return;
    }
    setSaving(true);
    try {
      if (editingDraftId) {
        await axios.patch(
          `${API}/content-studio/drafts/${editingDraftId}`,
          {
            title: title || 'Untitled Content',
            type: form.content_type,
            final_content: finalContent,
            platform: form.platform,
            scheduled_date: form.scheduled_date || null,
            status: form.scheduled_date && form.status === 'draft' ? 'scheduled' : form.status,
            published: form.status === 'published',
          },
          auth
        );
        toast.success('Content updated!');
      } else {
        await axios.post(
          `${API}/content-studio/save-draft`,
          {
            title: title || 'Untitled Content',
            type: form.content_type,
            brief: form.brief || title,
            variants,
            selected_variant: selectedVariant,
            final_content: finalContent || form.brief,
            platform: form.platform,
            scheduled_date: form.scheduled_date || null,
            status: form.scheduled_date && form.status === 'draft' ? 'scheduled' : form.status,
          },
          auth
        );
        toast.success('Saved to Content Library & Calendar!');
      }
      setEditingDraftId(null);
      setForm({
        ...form,
        title: '',
        brief: '',
        scheduled_date: '',
        status: 'draft',
      });
      setVariants([]);
      setSelectedVariant(null);
      setFinalContent('');
      await loadDrafts();
      setTab('library');
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to save content');
    } finally {
      setSaving(false);
    }
  };

  const openDraftInCreator = (d) => {
    setEditingDraftId(d.id);
    setForm((prev) => ({
      ...prev,
      title: d.title || '',
      brief: d.brief || '',
      content_type: d.type || 'social_post',
      platform: d.platform || 'instagram',
      scheduled_date: d.scheduled_date || '',
      status: d.status || (d.published ? 'published' : 'draft'),
    }));
    setVariants(Array.isArray(d.variants) ? d.variants : []);
    setSelectedVariant(d.selected_variant || null);
    setFinalContent(d.final_content || '');
    setTab('creator');
  };

  const updateDraftStatus = async (draftId, newStatus) => {
    try {
      await axios.patch(
        `${API}/content-studio/drafts/${draftId}`,
        { status: newStatus, published: newStatus === 'published' },
        auth
      );
      toast.success(`Marked as ${newStatus}`);
      await loadDrafts();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to update status');
    }
  };

  const deleteDraft = async (draftId) => {
    if (!window.confirm('Delete this content item?')) return;
    try {
      await axios.delete(`${API}/content-studio/drafts/${draftId}`, auth);
      toast.success('Deleted');
      await loadDrafts();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Delete failed');
    }
  };

  const filteredDrafts = useMemo(() => {
    const q = librarySearch.trim().toLowerCase();
    return drafts.filter((d) => {
      const st = d.status || (d.published ? 'published' : 'draft');
      if (libraryStatus !== 'all' && st !== libraryStatus) return false;
      if (!q) return true;
      return (
        (d.title || '').toLowerCase().includes(q) ||
        (d.final_content || '').toLowerCase().includes(q) ||
        (d.platform || '').toLowerCase().includes(q)
      );
    });
  }, [drafts, librarySearch, libraryStatus]);

  const calendarGroups = useMemo(() => {
    const scheduled = drafts
      .filter((d) => d.scheduled_date)
      .sort((a, b) => (a.scheduled_date || '').localeCompare(b.scheduled_date || ''));
    const unscheduled = drafts.filter((d) => !d.scheduled_date);
    return { scheduled, unscheduled };
  }, [drafts]);

  return (
    <div className="min-h-screen bg-slate-50 p-4 md:p-6">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-center gap-3">
            <Button variant="outline" size="sm" onClick={() => navigate(-1)}>
              <ArrowLeft className="h-4 w-4 mr-1" /> Back
            </Button>
            <div>
              <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
                <Sparkles className="h-6 w-6 text-[#2a777a]" />
                Content Creator &amp; Calendar
              </h1>
              <p className="text-sm text-slate-500">
                Create AI-powered or manual posts, emails, blogs &amp; ads, and schedule them on your Content Calendar.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={loadDrafts} disabled={loadingDrafts}>
              <RefreshCw className={`h-4 w-4 mr-1 ${loadingDrafts ? 'animate-spin' : ''}`} /> Refresh
            </Button>
            <Button
              className="bg-[#2a777a] hover:bg-[#1d5658] text-white"
              onClick={() => {
                setEditingDraftId(null);
                setTab('creator');
              }}
            >
              <Plus className="h-4 w-4 mr-1.5" /> New Content
            </Button>
          </div>
        </div>

        {/* Tabs */}
        <div className="flex items-center gap-2 border-b border-slate-200 pb-2 flex-wrap">
          {[
            { id: 'creator', label: editingDraftId ? 'Edit Content' : 'Content Creator', icon: Wand2 },
            { id: 'library', label: `Content Library (${drafts.length})`, icon: FolderOpen },
            { id: 'calendar', label: `Content Calendar (${calendarGroups.scheduled.length})`, icon: Calendar },
            { id: 'blogs', label: 'Website Blogs (leamss.com)', icon: Globe },
            { id: 'social', label: 'Social Media Management', icon: Share2 },
            { id: 'approvals', label: 'Pre-Publish Approvals', icon: CheckCircle2 },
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

        {/* TAB 1: CONTENT CREATOR */}
        {tab === 'creator' && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <Card className="lg:col-span-5 p-5 border-slate-200 space-y-4">
              <h2 className="font-semibold text-slate-900">1. Content Brief &amp; Schedule</h2>

              <div>
                <Label>Title</Label>
                <Input
                  value={form.title}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                  placeholder="e.g., Australia Subclass 189 Invitation Round Reel"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Content Type</Label>
                  <Select value={form.content_type} onValueChange={(v) => setForm({ ...form, content_type: v })}>
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {CONTENT_TYPES.map((ct) => (
                        <SelectItem key={ct.id} value={ct.id}>{ct.label}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div>
                  <Label>Platform</Label>
                  <Select value={form.platform} onValueChange={(v) => setForm({ ...form, platform: v })}>
                    <SelectTrigger>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {PLATFORMS.map((pl) => (
                        <SelectItem key={pl.id} value={pl.id}>{pl.label}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div>
                <Label>Topic / AI Brief</Label>
                <Textarea
                  rows={3}
                  value={form.brief}
                  onChange={(e) => setForm({ ...form, brief: e.target.value })}
                  placeholder="Describe what you want to create (e.g., Highlight new 2026 Australia PR state nomination slots for IT & Healthcare)..."
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Target Audience</Label>
                  <Input
                    value={form.target_audience}
                    onChange={(e) => setForm({ ...form, target_audience: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Keywords (comma separated)</Label>
                  <Input
                    value={form.keywords}
                    onChange={(e) => setForm({ ...form, keywords: e.target.value })}
                    placeholder="Australia PR, 189, ANZSCO"
                  />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Brand Voice</Label>
                  <Select value={form.brand_voice} onValueChange={(v) => setForm({ ...form, brand_voice: v })}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {VOICES.map((v) => <SelectItem key={v} value={v} className="capitalize">{v}</SelectItem>)}
                    </SelectContent>
                  </Select>
                </div>
                <div>
                  <Label className="flex items-center gap-1"><Languages className="h-3.5 w-3.5" /> Language</Label>
                  <Select value={form.language} onValueChange={(v) => setForm({ ...form, language: v })}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {LANGS.map((l) => <SelectItem key={l.id} value={l.id}>{l.label}</SelectItem>)}
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <Label>Publish Date (Calendar)</Label>
                  <Input
                    type="date"
                    value={form.scheduled_date}
                    onChange={(e) => setForm({ ...form, scheduled_date: e.target.value })}
                  />
                </div>
                <div>
                  <Label>Status</Label>
                  <Select value={form.status} onValueChange={(v) => setForm({ ...form, status: v })}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="draft">Draft</SelectItem>
                      <SelectItem value="review">In Review</SelectItem>
                      <SelectItem value="scheduled">Scheduled</SelectItem>
                      <SelectItem value="published">Published</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
              </div>

              <Button
                className="w-full bg-[#2a777a] hover:bg-[#1d5658] text-white"
                onClick={generate}
                disabled={generating}
              >
                {generating ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Wand2 className="h-4 w-4 mr-2" />}
                Generate AI Variants
              </Button>
            </Card>

            <Card className="lg:col-span-7 p-5 border-slate-200 space-y-4">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <h2 className="font-semibold text-slate-900">2. Content Editor &amp; AI Variants</h2>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    className="border-[#2a777a] text-[#2a777a] hover:bg-[#2a777a]/10"
                    onClick={() => {
                      setPrefillBlog({
                        title: form.title || form.brief.slice(0, 80),
                        content: finalContent || form.brief,
                        short_description: form.brief.slice(0, 160),
                        keywords: form.keywords,
                        scheduled_date: form.scheduled_date,
                      });
                      setTab('blogs');
                    }}
                  >
                    <Globe className="h-4 w-4 mr-1.5" />
                    Publish to leamss.com Blog
                  </Button>
                  <Button
                    size="sm"
                    className="bg-[#f7620b] hover:bg-[#e55a09] text-white"
                    onClick={saveContent}
                    disabled={saving}
                  >
                    {saving ? <Loader2 className="h-4 w-4 mr-1.5 animate-spin" /> : <Save className="h-4 w-4 mr-1.5" />}
                    {editingDraftId ? 'Update Content' : 'Save to Library & Calendar'}
                  </Button>
                </div>
              </div>

              {variants.length > 0 && (
                <div className="grid gap-3">
                  {variants.map((v) => (
                    <Card
                      key={v.variant_number}
                      className={`p-3 cursor-pointer border transition-all ${
                        selectedVariant === v.variant_number
                          ? 'border-[#2a777a] bg-[#2a777a]/5'
                          : 'border-slate-200 hover:border-slate-300'
                      }`}
                      onClick={() => selectVariant(v)}
                    >
                      <div className="flex items-center justify-between mb-1">
                        <Badge variant="outline">Variant {v.variant_number}</Badge>
                        <span className="text-xs text-[#2a777a] font-medium">Click to use →</span>
                      </div>
                      <p className="text-sm font-semibold text-slate-800">{v.subject_or_headline}</p>
                      <p className="text-xs text-slate-600 mt-1 line-clamp-3">{v.body}</p>
                    </Card>
                  ))}
                </div>
              )}

              <div>
                <div className="flex items-center justify-between mb-1">
                  <Label>Final Content (Write manually or edit AI variant)</Label>
                  {finalContent && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-7 text-xs"
                      onClick={() => {
                        navigator.clipboard.writeText(finalContent);
                        toast.success('Copied to clipboard');
                      }}
                    >
                      <Copy className="h-3.5 w-3.5 mr-1" /> Copy
                    </Button>
                  )}
                </div>
                <Textarea
                  rows={14}
                  value={finalContent}
                  onChange={(e) => setFinalContent(e.target.value)}
                  placeholder="Write your caption, blog post, reel script, or email copy here..."
                  className="font-sans text-sm"
                />
              </div>
            </Card>
          </div>
        )}

        {/* TAB 2: CONTENT LIBRARY */}
        {tab === 'library' && (
          <div className="space-y-4">
            <div className="flex flex-col sm:flex-row gap-3 items-stretch sm:items-center justify-between">
              <div className="relative flex-1 max-w-md">
                <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <Input
                  value={librarySearch}
                  onChange={(e) => setLibrarySearch(e.target.value)}
                  placeholder="Search content by title, platform, or text..."
                  className="pl-9 bg-white"
                />
              </div>
              <Select value={libraryStatus} onValueChange={setLibraryStatus}>
                <SelectTrigger className="w-44 bg-white">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">All Statuses</SelectItem>
                  <SelectItem value="draft">Draft</SelectItem>
                  <SelectItem value="review">In Review</SelectItem>
                  <SelectItem value="scheduled">Scheduled</SelectItem>
                  <SelectItem value="published">Published</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {filteredDrafts.length === 0 ? (
              <Card className="p-12 text-center border-dashed border-slate-300">
                <FolderOpen className="h-10 w-10 text-slate-300 mx-auto mb-3" />
                <p className="font-semibold text-slate-700">No saved content yet</p>
                <p className="text-sm text-slate-500 mt-1 mb-4">Create your first post, blog, or email in Content Creator.</p>
                <Button className="bg-[#2a777a] text-white" onClick={() => setTab('creator')}>
                  <Plus className="h-4 w-4 mr-1.5" /> Create Content
                </Button>
              </Card>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {filteredDrafts.map((d) => {
                  const st = d.status || (d.published ? 'published' : 'draft');
                  return (
                    <Card key={d.id} className="p-4 border-slate-200 flex flex-col justify-between gap-3">
                      <div className="space-y-1.5">
                        <div className="flex items-center gap-2 flex-wrap">
                          <h3 className="font-semibold text-slate-900">{d.title}</h3>
                          <Badge variant="outline" className={STATUS_BADGE[st] || STATUS_BADGE.draft}>{st}</Badge>
                          <Badge variant="secondary" className="text-[11px] capitalize">{d.platform || d.type}</Badge>
                        </div>
                        <p className="text-xs text-slate-600 line-clamp-3 whitespace-pre-wrap">
                          {d.final_content || d.brief}
                        </p>
                        <div className="flex items-center gap-3 text-[11px] text-slate-500 pt-1">
                          {d.created_by_name && <span>By: {d.created_by_name}</span>}
                          {d.scheduled_date && (
                            <span className="flex items-center gap-1 text-blue-600 font-medium">
                              <Calendar className="h-3 w-3" /> {d.scheduled_date}
                            </span>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-100">
                        <div className="flex items-center gap-1.5">
                          <Button size="sm" variant="outline" onClick={() => openDraftInCreator(d)}>
                            Edit
                          </Button>
                          {st !== 'published' && (
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-emerald-700 border-emerald-200"
                              onClick={() => updateDraftStatus(d.id, 'published')}
                            >
                              <CheckCircle2 className="h-3.5 w-3.5 mr-1" /> Publish
                            </Button>
                          )}
                        </div>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="text-rose-600 hover:bg-rose-50"
                          onClick={() => deleteDraft(d.id)}
                        >
                          <Trash2 className="h-4 w-4" />
                        </Button>
                      </div>
                    </Card>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* TAB 3: CONTENT CALENDAR */}
        {tab === 'calendar' && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <Card className="lg:col-span-2 p-5 border-slate-200 space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold text-slate-900 flex items-center gap-2">
                  <Calendar className="h-4 w-4 text-[#2a777a]" /> Scheduled Content Timeline
                </h2>
                <Button size="sm" variant="outline" onClick={() => setTab('creator')}>
                  <Plus className="h-3.5 w-3.5 mr-1" /> Schedule New
                </Button>
              </div>
              {calendarGroups.scheduled.length === 0 ? (
                <p className="text-sm text-slate-500 py-8 text-center">
                  No scheduled content yet. Set a Publish Date in Content Creator to place items on the calendar.
                </p>
              ) : (
                <div className="divide-y divide-slate-100">
                  {calendarGroups.scheduled.map((d) => {
                    const st = d.status || (d.published ? 'published' : 'scheduled');
                    return (
                      <div key={d.id} className="py-3 flex items-center justify-between gap-3">
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="px-3 py-1.5 rounded-lg bg-[#2a777a]/10 text-[#1d5658] text-xs font-bold shrink-0">
                            {d.scheduled_date}
                          </div>
                          <div className="min-w-0">
                            <p className="text-sm font-semibold text-slate-900 truncate">{d.title}</p>
                            <p className="text-xs text-slate-500 capitalize">
                              {d.platform || 'social'} · {d.type} {d.created_by_name ? `· ${d.created_by_name}` : ''}
                            </p>
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <Badge variant="outline" className={STATUS_BADGE[st] || STATUS_BADGE.scheduled}>{st}</Badge>
                          <Button size="sm" variant="outline" onClick={() => openDraftInCreator(d)}>
                            Open
                          </Button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </Card>

            <Card className="p-5 border-slate-200 space-y-3 h-fit">
              <h3 className="font-semibold text-slate-900 flex items-center gap-2">
                <Clock className="h-4 w-4 text-amber-600" /> Unscheduled Backlog ({calendarGroups.unscheduled.length})
              </h3>
              {calendarGroups.unscheduled.length === 0 ? (
                <p className="text-xs text-slate-500">All content items have publish dates!</p>
              ) : (
                <div className="space-y-2">
                  {calendarGroups.unscheduled.map((d) => (
                    <div key={d.id} className="p-2.5 rounded-lg border border-slate-200 bg-slate-50 flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-xs font-semibold text-slate-800 truncate">{d.title}</p>
                        <p className="text-[11px] text-slate-500 capitalize">{d.platform || d.type}</p>
                      </div>
                      <Button size="sm" variant="outline" className="h-7 text-xs shrink-0" onClick={() => openDraftInCreator(d)}>
                        Schedule
                      </Button>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
        )}

        {/* TAB 4: WEBSITE BLOGS (leamss.com + Employee Tracker) */}
        {tab === 'blogs' && (
          <WebsiteBlogsPanel
            prefillBlog={prefillBlog}
            onClearPrefill={() => setPrefillBlog(null)}
          />
        )}

        {/* TAB 5: SOCIAL MEDIA MANAGEMENT (Platform Work Log + KPI Sync) */}
        {tab === 'social' && <SocialMediaPanel />}

        {/* TAB 6: PRE-PUBLISH APPROVALS (Approve/Revise -> Publish & Record + Error-Free KPI) */}
        {tab === 'approvals' && <ContentApprovalsPanel />}
      </div>
    </div>
  );
}
