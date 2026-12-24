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
  ShieldCheck, Plus, CheckCircle2, AlertTriangle, ThumbsUp, Send,
  Award, Loader2, X, Edit2, Trash2, ExternalLink, Globe, Share2,
} from 'lucide-react';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const PLATFORMS = [
  'Instagram', 'Facebook', 'LinkedIn', 'YouTube', 'X (Twitter)',
  'Threads', 'Pinterest', 'Google Business Profile', 'WhatsApp Channel', 'leamss.com', 'Other',
];

const ACTIVITIES = [
  'Reel / Short Video', 'Feed Post / Carousel', 'Story', 'Video Upload',
  'Website Blog Article', 'Comment / DM Engagement', 'Live Session',
  'Ad Creative', 'Other',
];

const todayStr = () => new Date().toISOString().slice(0, 10);

export default function ContentApprovalsPanel() {
  const navigate = useNavigate();
  const token = localStorage.getItem('token');
  const auth = { headers: { Authorization: `Bearer ${token}` } };

  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [items, setItems] = useState([]);
  const [isLeader, setIsLeader] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);
  const [errorFreeKpi, setErrorFreeKpi] = useState(null);

  const [filterType, setFilterType] = useState('all');
  const [filterReview, setFilterReview] = useState('all');

  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState({
    target_type: 'social',
    platform: 'Instagram',
    activity_type: 'Reel / Short Video',
    title: '',
    content: '',
    reference_url: '',
    planned_date: todayStr(),
  });

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (filterType !== 'all') params.set('target_type', filterType);
      if (filterReview !== 'all') params.set('review_status', filterReview);
      const { data } = await axios.get(`${API}/content-approvals?${params.toString()}`, auth);
      setItems(data.items || []);
      setIsLeader(Boolean(data.is_leader));
      setIsAdmin(Boolean(data.is_admin));
      setErrorFreeKpi(data.error_free_kpi || null);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to load approvals');
    } finally {
      setLoading(false);
    }
  }, [filterType, filterReview]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    loadData();
  }, [loadData]);

  const openSubmit = () => {
    setEditingId(null);
    setForm({
      target_type: 'social',
      platform: 'Instagram',
      activity_type: 'Reel / Short Video',
      title: '',
      content: '',
      reference_url: '',
      planned_date: todayStr(),
    });
    setModalOpen(true);
  };

  const openEdit = (item) => {
    setEditingId(item.id);
    setForm({
      target_type: item.target_type || 'social',
      platform: item.platform || 'Instagram',
      activity_type: item.activity_type || 'Feed Post / Carousel',
      title: item.title || '',
      content: item.content || '',
      reference_url: item.reference_url || '',
      planned_date: item.planned_date || todayStr(),
    });
    setModalOpen(true);
  };

  const handleSave = async () => {
    if (!form.title.trim()) {
      toast.error('Please enter a title');
      return;
    }
    setSaving(true);
    try {
      if (editingId) {
        await axios.put(`${API}/content-approvals/${editingId}`, form, auth);
        toast.success('Draft updated & resubmitted for approval');
      } else {
        await axios.post(`${API}/content-approvals`, form, auth);
        toast.success('Submitted for Marketing Head / Admin approval');
      }
      setModalOpen(false);
      await loadData();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to submit draft');
    } finally {
      setSaving(false);
    }
  };

  const handleReview = async (id, reviewStatus) => {
    let note = '';
    if (reviewStatus === 'needs_revision') {
      note = window.prompt('Suggest change / revision note for employee:', '') || '';
      if (!note.trim()) return;
    } else if (reviewStatus === 'rejected') {
      note = window.prompt('Reason for rejection:', '') || '';
      if (!note.trim()) return;
    }
    try {
      await axios.post(`${API}/content-approvals/${id}/review`, { review_status: reviewStatus, review_note: note }, auth);
      toast.success(
        reviewStatus === 'approved'
          ? 'Approved! Employee can now Publish & Record.'
          : reviewStatus === 'rejected'
          ? 'Rejected'
          : 'Change suggested to employee'
      );
      await loadData();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Review failed');
    }
  };

  const handlePublishAndRecord = async (item) => {
    let postUrl = item.reference_url || '';
    if (item.target_type === 'social') {
      const entered = window.prompt('Paste live published Post URL (optional):', postUrl);
      if (entered === null) return;
      postUrl = entered.trim();
    }
    try {
      await axios.post(`${API}/content-approvals/${item.id}/publish-record`, {
        post_url: postUrl,
        activity_date: todayStr(),
      }, auth);
      toast.success(
        item.target_type === 'blog'
          ? 'Published & recorded in Website Blogs!'
          : 'Published & recorded in Social Media Management!'
      );
      await loadData();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to publish & record');
    }
  };

  const handleDelete = async (id) => {
    if (!window.confirm('Delete this approval draft?')) return;
    try {
      await axios.delete(`${API}/content-approvals/${id}`, auth);
      toast.success('Deleted');
      await loadData();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to delete');
    }
  };

  const errPts = Number(errorFreeKpi?.points_awarded ?? 0);
  const errMax = Number(errorFreeKpi?.max_points ?? 10);
  const errPct = errMax > 0 ? Math.min(100, Math.round((errPts / errMax) * 100)) : 0;

  return (
    <div className="space-y-5">
      <Card className="p-5 border-slate-200 bg-white space-y-4">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-xl bg-emerald-50 text-emerald-700 flex items-center justify-center shrink-0">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-lg font-bold text-slate-900">Pre-Publish Approvals</h2>
                <Badge className="bg-emerald-50 text-emerald-700 border-emerald-200">
                  Calculates Error-Free Execution &amp; Zero Escalations KPI
                </Badge>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                Submit Social Media posts or Website Blogs here for Marketing Head / Admin approval before publishing. Once approved, click <strong>Publish &amp; Record</strong> to log it into Social Media Management or Website Blogs.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0 flex-wrap">
            <Button variant="outline" size="sm" onClick={() => navigate('/portal/performance')}>
              <Award className="h-4 w-4 mr-1.5 text-[#2a777a]" /> View Performance Card
            </Button>
            <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" size="sm" onClick={openSubmit}>
              <Plus className="h-4 w-4 mr-1.5" /> Submit Draft for Approval
            </Button>
          </div>
        </div>

        <div className="p-3.5 rounded-xl bg-emerald-50/60 border border-emerald-200/80">
          <div className="flex items-center justify-between text-xs font-semibold text-emerald-900">
            <span>Common KPI: Error-Free Execution &amp; Zero Escalations</span>
            <span>{errPts.toFixed(1)} / {errMax} pts ({errPct}%)</span>
          </div>
          <div className="w-full h-2 bg-emerald-100 rounded-full overflow-hidden mt-2">
            <div className="h-full bg-emerald-600 transition-all" style={{ width: `${errPct}%` }} />
          </div>
          <div className="text-[11px] text-emerald-800 mt-1.5">
            First-pass approved drafts score 100%. Suggested changes deduct 25% per revision on that draft.
          </div>
        </div>
      </Card>

      <Card className="p-4 border-slate-200 bg-white space-y-4">
        <div className="flex items-center gap-3 flex-wrap">
          <Select value={filterType} onValueChange={setFilterType}>
            <SelectTrigger className="w-44"><SelectValue placeholder="All Types" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All Types</SelectItem>
              <SelectItem value="social">Social Media Posts</SelectItem>
              <SelectItem value="blog">Website Blogs</SelectItem>
            </SelectContent>
          </Select>

          <Select value={filterReview} onValueChange={setFilterReview}>
            <SelectTrigger className="w-48"><SelectValue placeholder="All Review Status" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All Review Status</SelectItem>
              <SelectItem value="pending">Pending Approval</SelectItem>
              <SelectItem value="needs_revision">Change Suggested</SelectItem>
              <SelectItem value="approved">Approved</SelectItem>
              <SelectItem value="rejected">Rejected</SelectItem>
            </SelectContent>
          </Select>
        </div>

        {loading ? (
          <div className="py-12 text-center text-slate-500 text-sm flex items-center justify-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading approval queue...
          </div>
        ) : items.length === 0 ? (
          <div className="py-12 text-center text-slate-500 text-sm">
            No drafts in Pre-Publish Approvals. Click <strong>"Submit Draft for Approval"</strong> to send work for review.
          </div>
        ) : (
          <div className="space-y-2.5">
            {items.map((item) => {
              const rev = item.review_status || 'pending';
              const canReview = isLeader && (!item.requires_admin_approval || isAdmin);
              return (
                <div
                  key={item.id}
                  className="p-3.5 rounded-xl border border-slate-200 bg-slate-50/40 flex flex-col md:flex-row md:items-center md:justify-between gap-3"
                >
                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <Badge variant="outline" className="text-[11px]">
                        {item.target_type === 'blog' ? <Globe className="h-3 w-3 mr-1" /> : <Share2 className="h-3 w-3 mr-1" />}
                        {item.target_type === 'blog' ? 'Website Blog' : item.platform}
                      </Badge>
                      <Badge variant="outline" className="text-[11px]">{item.activity_type}</Badge>
                      <Badge
                        className={
                          rev === 'approved'
                            ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                            : rev === 'rejected'
                            ? 'bg-red-100 text-red-800 border-red-300'
                            : rev === 'needs_revision'
                            ? 'bg-rose-50 text-rose-700 border-rose-200'
                            : 'bg-amber-50 text-amber-700 border-amber-200'
                        }
                      >
                        {rev === 'approved'
                          ? `Approved${item.reviewed_by_name ? ` by ${item.reviewed_by_name}` : ''}`
                          : rev === 'rejected'
                          ? 'Rejected'
                          : rev === 'needs_revision'
                          ? 'Change Suggested'
                          : item.requires_admin_approval
                          ? 'Pending Admin Approval'
                          : 'Pending Head Approval'}
                      </Badge>
                      {Number(item.revision_count || 0) > 0 && (
                        <Badge variant="outline" className="text-[10px] text-amber-700 border-amber-300">
                          Changes: {item.revision_count}
                        </Badge>
                      )}
                      {item.published_recorded && (
                        <Badge className="bg-teal-50 text-teal-700 border-teal-200 text-[10px]">
                          <CheckCircle2 className="h-3 w-3 mr-1" /> Published &amp; Recorded
                        </Badge>
                      )}
                      <span className="text-xs text-slate-400">{item.planned_date}</span>
                    </div>
                    <div className="font-semibold text-sm text-slate-900">{item.title}</div>
                    {item.content && <p className="text-xs text-slate-600 line-clamp-2">{item.content}</p>}
                    {item.review_note && <p className="text-xs text-rose-600 font-medium">Review note: {item.review_note}</p>}
                    <div className="flex items-center gap-3 text-[11px] text-slate-500">
                      <span>By: <strong className="text-slate-700">{item.employee_name}</strong></span>
                      {item.reference_url && (
                        <a href={item.reference_url} target="_blank" rel="noreferrer" className="text-[#2a777a] hover:underline inline-flex items-center gap-1">
                          Draft / Asset Link <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                    {rev === 'approved' && !item.published_recorded && (
                      <Button
                        size="sm"
                        className="bg-[#2a777a] hover:bg-[#1d5658] text-white text-xs"
                        onClick={() => handlePublishAndRecord(item)}
                      >
                        <Send className="h-3.5 w-3.5 mr-1" /> Publish &amp; Record
                      </Button>
                    )}
                    {canReview && rev !== 'approved' && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-emerald-700 border-emerald-200 hover:bg-emerald-50 text-xs"
                        onClick={() => handleReview(item.id, 'approved')}
                      >
                        <ThumbsUp className="h-3.5 w-3.5 mr-1" /> Approve
                      </Button>
                    )}
                    {canReview && rev !== 'needs_revision' && !item.published_recorded && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-amber-700 border-amber-200 hover:bg-amber-50 text-xs"
                        onClick={() => handleReview(item.id, 'needs_revision')}
                      >
                        <AlertTriangle className="h-3.5 w-3.5 mr-1" /> Suggest Change
                      </Button>
                    )}
                    {canReview && rev !== 'rejected' && !item.published_recorded && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-red-700 border-red-200 hover:bg-red-50 text-xs"
                        onClick={() => handleReview(item.id, 'rejected')}
                      >
                        Reject
                      </Button>
                    )}
                    {!item.published_recorded && (
                      <Button variant="outline" size="sm" onClick={() => openEdit(item)} title="Edit / Resubmit">
                        <Edit2 className="h-3.5 w-3.5" />
                      </Button>
                    )}
                    <Button variant="outline" size="sm" className="text-rose-600 hover:bg-rose-50" onClick={() => handleDelete(item.id)}>
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <Card className="w-full max-w-xl bg-white p-5 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <h3 className="font-bold text-slate-900">
                {editingId ? 'Edit & Resubmit Draft' : 'Submit Draft for Pre-Publish Approval'}
              </h3>
              <button onClick={() => setModalOpen(false)} className="text-slate-400 hover:text-slate-600">
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div>
                <Label>Type *</Label>
                <Select value={form.target_type} onValueChange={(v) => setForm({ ...form, target_type: v, platform: v === 'blog' ? 'leamss.com' : 'Instagram' })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="social">Social Media Post</SelectItem>
                    <SelectItem value="blog">Website Blog</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label>Platform *</Label>
                <Select value={form.platform} onValueChange={(v) => setForm({ ...form, platform: v })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {PLATFORMS.map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label>Activity Type</Label>
                <Select value={form.activity_type} onValueChange={(v) => setForm({ ...form, activity_type: v })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {ACTIVITIES.map((a) => <SelectItem key={a} value={a}>{a}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div>
              <Label>Title *</Label>
              <Input
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                placeholder="e.g., Australia Subclass 189 Reel Draft"
              />
            </div>

            <div>
              <Label>Content / Caption / Draft Notes</Label>
              <textarea
                rows={4}
                value={form.content}
                onChange={(e) => setForm({ ...form, content: e.target.value })}
                placeholder="Paste the post caption, blog draft, or creative details for approval..."
                className="w-full rounded-md border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#2a777a]"
              />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <Label>Draft / Google Drive / Canva Link</Label>
                <Input
                  value={form.reference_url}
                  onChange={(e) => setForm({ ...form, reference_url: e.target.value })}
                  placeholder="https://..."
                />
              </div>
              <div>
                <Label>Planned Publish Date</Label>
                <Input
                  type="date"
                  value={form.planned_date}
                  onChange={(e) => setForm({ ...form, planned_date: e.target.value })}
                />
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
              <Button variant="outline" onClick={() => setModalOpen(false)}>Cancel</Button>
              <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" onClick={handleSave} disabled={saving}>
                {saving && <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />}
                {editingId ? 'Save & Resubmit' : 'Submit for Approval'}
              </Button>
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
