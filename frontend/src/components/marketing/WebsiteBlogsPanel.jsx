import { useState, useEffect, useCallback, useMemo } from 'react';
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
  Newspaper, Plus, RefreshCw, Search, Edit, Trash2, CheckCircle2,
  Calendar, Globe, Users, Activity, ExternalLink, Settings, Loader2,
  FolderOpen, Clock, X,
} from 'lucide-react';
import RichBlogEditor from '@/components/marketing/RichBlogEditor';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const STATUS_STYLES = {
  published: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  scheduled: 'bg-blue-50 text-blue-700 border-blue-200',
  draft: 'bg-slate-100 text-slate-700 border-slate-200',
};

const EMPTY_FORM = {
  title: '',
  slug: '',
  category_name: 'General',
  category_id: '',
  short_description: '',
  content: '',
  featured_image: '',
  image_base64: '',
  image_alt: '',
  faqs: [],
  meta_title: '',
  meta_description: '',
  meta_keywords: '',
  seo_og_title: '',
  seo_canonical_url: '',
  seo_google_bot: 'index, follow',
  seo_robots: 'index, follow',
  status: 'published',
  posted_on: new Date().toISOString().slice(0, 10),
  scheduled_date: new Date().toISOString().slice(0, 10),
  scheduled_time: '10:00',
  author_id: '',
  sync_to_website: true,
};

export default function WebsiteBlogsPanel({ prefillBlog = null, onClearPrefill = null }) {
  const token = localStorage.getItem('token');
  const auth = useMemo(() => ({ headers: { Authorization: `Bearer ${token}` } }), [token]);

  const [subTab, setSubTab] = useState('list'); // list | categories | scheduled | tracker
  const [blogs, setBlogs] = useState([]);
  const [categories, setCategories] = useState([]);
  const [employees, setEmployees] = useState([]);
  const [mysqlConfigured, setMysqlConfigured] = useState(false);
  const [websiteUrl, setWebsiteUrl] = useState('https://leamss.com');
  const [loading, setLoading] = useState(false);
  const [syncing, setSyncing] = useState(false);

  const [search, setSearch] = useState('');
  const [employeeFilter, setEmployeeFilter] = useState('all');
  const [categoryFilter, setCategoryFilter] = useState('all');

  const [statsData, setStatsData] = useState({ is_manager: false, employee_stats: [], audit_logs: [] });
  const [newCatName, setNewCatName] = useState('');

  // Modal state for Create / Edit Blog
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);

  // Modal state for MySQL Connection Settings
  const [cfgOpen, setCfgOpen] = useState(false);
  const [cfgForm, setCfgForm] = useState({
    mode: 'bridge',
    bridge_url: 'https://leamss.com/leamss-blog-bridge.php',
    bridge_key: '',
    host: '',
    port: 3306,
    user: 'hosldwuh_staging',
    password: '',
    database: 'hosldwuh_staging',
    website_url: 'https://leamss.com',
  });
  const [savingCfg, setSavingCfg] = useState(false);
  const [testingBridge, setTestingBridge] = useState(false);

  const loadBlogs = useCallback(async () => {
    setLoading(true);
    try {
      const { data } = await axios.get(`${API}/website-blogs`, auth);
      setBlogs(data.blogs || []);
      setCategories(data.categories || []);
      setEmployees(data.employees || []);
      setMysqlConfigured(Boolean(data.mysql_configured));
      setWebsiteUrl(data.website_url || 'https://leamss.com');
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to load website blogs');
    } finally {
      setLoading(false);
    }
  }, [auth]);

  const loadStats = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/website-blogs/employee-stats`, auth);
      setStatsData({
        is_manager: Boolean(data.is_manager),
        employee_stats: data.employee_stats || [],
        audit_logs: data.audit_logs || [],
      });
    } catch {
      // silent
    }
  }, [auth]);

  useEffect(() => {
    loadBlogs();
    loadStats();
  }, [loadBlogs, loadStats]);

  useEffect(() => {
    if (prefillBlog) {
      setEditingId(null);
      setForm({
        ...EMPTY_FORM,
        title: prefillBlog.title || '',
        content: prefillBlog.content || '',
        short_description: prefillBlog.short_description || '',
        meta_keywords: prefillBlog.keywords || '',
        posted_on: prefillBlog.scheduled_date || new Date().toISOString().slice(0, 10),
        status: prefillBlog.scheduled_date ? 'scheduled' : 'published',
      });
      setEditorOpen(true);
      if (onClearPrefill) onClearPrefill();
    }
  }, [prefillBlog, onClearPrefill]);

  const syncWithWebsite = async () => {
    setSyncing(true);
    try {
      const { data } = await axios.post(`${API}/website-blogs/sync`, {}, auth);
      if (data.ok) {
        toast.success(data.message || 'Synced with leamss.com');
        await loadBlogs();
        await loadStats();
      } else {
        toast.info(data.message || 'Configure MySQL connection to sync live with leamss.com');
        setCfgOpen(true);
      }
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Website sync failed');
    } finally {
      setSyncing(false);
    }
  };

  const openNewBlog = () => {
    setEditingId(null);
    setForm(EMPTY_FORM);
    setEditorOpen(true);
  };

  const openEditBlog = (b) => {
    setEditingId(b.id);
    const sched = b.scheduled_at || '';
    setForm({
      title: b.title || '',
      slug: b.slug || '',
      category_name: b.category_name || 'General',
      category_id: b.category_id || '',
      short_description: b.short_description || '',
      content: b.content || '',
      featured_image: b.featured_image || '',
      image_base64: '',
      image_alt: b.image_alt || '',
      faqs: Array.isArray(b.faqs) ? b.faqs : [],
      meta_title: b.meta_title || '',
      meta_description: b.meta_description || '',
      meta_keywords: b.meta_keywords || '',
      seo_og_title: b.seo_og_title || '',
      seo_canonical_url: b.seo_canonical_url || '',
      seo_google_bot: b.seo_google_bot || 'index, follow',
      seo_robots: b.seo_robots || 'index, follow',
      status: b.status || 'published',
      posted_on: (b.posted_on || '').slice(0, 10) || new Date().toISOString().slice(0, 10),
      scheduled_date: sched ? sched.slice(0, 10) : new Date().toISOString().slice(0, 10),
      scheduled_time: sched && sched.length >= 16 ? sched.slice(11, 16) : '10:00',
      author_id: b.author_id || '',
      sync_to_website: true,
    });
    setEditorOpen(true);
  };

  const handleImageFile = (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      setForm((prev) => ({
        ...prev,
        image_base64: String(reader.result || ''),
        featured_image: file.name,
      }));
    };
    reader.readAsDataURL(file);
  };

  const saveBlog = async (overrideStatus = null) => {
    if (!form.title.trim()) {
      toast.error('Blog title is required');
      return;
    }
    if (!form.content.trim()) {
      toast.error('Blog description/content is required');
      return;
    }
    const finalStatus = overrideStatus || form.status;
    const payload = {
      ...form,
      status: finalStatus,
      scheduled_at: finalStatus === 'scheduled' ? `${form.scheduled_date} ${form.scheduled_time || '10:00'}:00` : '',
    };
    setSaving(true);
    try {
      if (editingId) {
        const { data } = await axios.put(`${API}/website-blogs/${editingId}`, payload, auth);
        toast.success(data.sync_error ? `Updated in Portal (Website note: ${data.sync_error})` : 'Blog updated on Portal & leamss.com!');
      } else {
        const { data } = await axios.post(`${API}/website-blogs`, payload, auth);
        toast.success(
          data.synced_to_website
            ? 'Published to Portal & leamss.com!'
            : 'Saved in Portal (configure Connection to auto-push to leamss.com)'
        );
      }
      setEditorOpen(false);
      await loadBlogs();
      await loadStats();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to save blog');
    } finally {
      setSaving(false);
    }
  };

  const toggleStatus = async (b) => {
    const nextStatus = b.status === 'published' ? 'draft' : 'published';
    try {
      await axios.put(`${API}/website-blogs/${b.id}`, { status: nextStatus, sync_to_website: true }, auth);
      toast.success(`Marked as ${nextStatus}`);
      await loadBlogs();
      await loadStats();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to update status');
    }
  };

  const reviewBlog = async (b, reviewStatus) => {
    let note = '';
    if (reviewStatus === 'needs_revision') {
      note = window.prompt('Suggest change / revision note for author:', '') || '';
      if (!note.trim()) return;
    } else if (reviewStatus === 'rejected') {
      note = window.prompt('Reason for rejection:', '') || '';
      if (!note.trim()) return;
    }
    try {
      await axios.post(`${API}/website-blogs/${b.id}/review`, { review_status: reviewStatus, review_note: note }, auth);
      toast.success(
        reviewStatus === 'approved'
          ? 'Blog approved!'
          : reviewStatus === 'rejected'
          ? 'Blog rejected'
          : 'Change suggested to author'
      );
      await loadBlogs();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to review blog');
    }
  };

  const deleteBlog = async (b) => {
    if (!window.confirm(`Delete "${b.title}"?`)) return;
    try {
      await axios.delete(`${API}/website-blogs/${b.id}`, auth);
      toast.success('Blog deleted');
      await loadBlogs();
      await loadStats();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Delete failed');
    }
  };

  const createCategory = async () => {
    if (!newCatName.trim()) return;
    try {
      await axios.post(`${API}/website-blogs/categories`, { name: newCatName.trim() }, auth);
      toast.success('Category added');
      setNewCatName('');
      await loadBlogs();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to create category');
    }
  };

  const openMysqlConfig = async () => {
    try {
      const { data } = await axios.get(`${API}/website-blogs/config`, auth);
      setCfgForm({
        mode: data.mode || 'bridge',
        bridge_url: data.bridge_url || 'https://leamss.com/leamss-blog-bridge.php',
        bridge_key: data.bridge_key || '',
        host: data.host || '',
        port: data.port || 3306,
        user: data.user || 'hosldwuh_staging',
        password: '',
        database: data.database || 'hosldwuh_staging',
        website_url: data.website_url || 'https://leamss.com',
      });
    } catch {
      // keep defaults
    }
    setCfgOpen(true);
  };

  const downloadBridgeScript = async () => {
    try {
      const { data } = await axios.get(`${API}/website-blogs/bridge-script`, {
        ...auth,
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([data]));
      const a = document.createElement('a');
      a.href = url;
      a.download = 'leamss-blog-bridge.php';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
      toast.success('Downloaded leamss-blog-bridge.php — upload it to public_html/ in cPanel File Manager');
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to download bridge script');
    }
  };

  const saveMysqlConfig = async (testAfter = false) => {
    if (cfgForm.mode === 'bridge') {
      if (!cfgForm.bridge_url.trim()) {
        toast.error('Bridge URL is required');
        return;
      }
    } else if (!cfgForm.host.trim() || !cfgForm.database.trim()) {
      toast.error('MySQL Host and Database are required');
      return;
    }
    setSavingCfg(true);
    try {
      await axios.post(`${API}/website-blogs/config`, cfgForm, auth);
      if (testAfter && cfgForm.mode === 'bridge') {
        setTestingBridge(true);
        const { data } = await axios.post(`${API}/website-blogs/test-bridge`, {}, auth);
        toast.success(`Connected to leamss.com! Found table: ${data.blog_table}`);
        setCfgOpen(false);
        await loadBlogs();
        await syncWithWebsite();
      } else {
        toast.success('Website connection saved');
        setCfgOpen(false);
        await loadBlogs();
      }
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to connect');
    } finally {
      setSavingCfg(false);
      setTestingBridge(false);
    }
  };

  const filteredBlogs = useMemo(() => {
    const q = search.trim().toLowerCase();
    return blogs.filter((b) => {
      if (subTab === 'scheduled' && b.status !== 'scheduled') return false;
      if (employeeFilter !== 'all' && b.author_id !== employeeFilter) return false;
      if (categoryFilter !== 'all' && (b.category_name || 'General') !== categoryFilter) return false;
      if (!q) return true;
      return (
        (b.title || '').toLowerCase().includes(q) ||
        (b.author_name || '').toLowerCase().includes(q) ||
        (b.category_name || '').toLowerCase().includes(q)
      );
    });
  }, [blogs, subTab, employeeFilter, categoryFilter, search]);

  return (
    <div className="space-y-5">
      {/* Connection & Action Banner */}
      <Card className="p-4 border-slate-200 bg-white flex flex-col md:flex-row md:items-center md:justify-between gap-3">
        <div className="flex items-center gap-3 flex-wrap">
          <div className="p-2 rounded-lg bg-[#2a777a]/10 text-[#2a777a]">
            <Globe className="h-5 w-5" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h2 className="font-semibold text-slate-900">LEAMSS Website Blogs ({websiteUrl.replace(/^https?:\/\//, '')})</h2>
              <Badge className={mysqlConfigured ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-700 border-amber-200'}>
                {mysqlConfigured ? 'Connected to leamss.com MySQL' : 'Portal Mode (Connect MySQL to Live Sync)'}
              </Badge>
            </div>
            <p className="text-xs text-slate-500">
              Create, schedule, and sync blogs directly with leamss.com/admin/blogs while tracking every employee&apos;s blog output.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <Button variant="outline" size="sm" onClick={syncWithWebsite} disabled={syncing}>
            <RefreshCw className={`h-4 w-4 mr-1.5 ${syncing ? 'animate-spin' : ''}`} />
            Sync from leamss.com
          </Button>
          {statsData.is_manager && (
            <Button variant="outline" size="sm" onClick={openMysqlConfig}>
              <Settings className="h-4 w-4 mr-1.5" /> Connection
            </Button>
          )}
          <a
            href={`${websiteUrl}/admin/blogs`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-xs font-medium px-3 py-2 rounded-md border border-slate-200 hover:bg-slate-50 text-slate-700"
          >
            <ExternalLink className="h-3.5 w-3.5" /> leamss.com/admin/blogs
          </a>
          <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" size="sm" onClick={openNewBlog}>
            <Plus className="h-4 w-4 mr-1.5" /> Add New Blog
          </Button>
        </div>
      </Card>

      {/* Sub-Tabs matching leamss.com/admin/blogs + Employee Tracker */}
      <div className="flex items-center gap-2 border-b border-slate-200 pb-2 flex-wrap">
        {[
          { id: 'list', label: `Blog List (${blogs.length})`, icon: Newspaper },
          { id: 'categories', label: `Blog Categories (${categories.length})`, icon: FolderOpen },
          { id: 'scheduled', label: `Scheduled Blogs (${blogs.filter((b) => b.status === 'scheduled').length})`, icon: Clock },
          ...(statsData.is_manager ? [{ id: 'tracker', label: `Employee Tracker & Audit (${statsData.employee_stats.length})`, icon: Users }] : []),
        ].map((t) => (
          <Button
            key={t.id}
            size="sm"
            variant={subTab === t.id ? 'default' : 'ghost'}
            className={subTab === t.id ? 'bg-slate-900 text-white hover:bg-slate-800' : 'text-slate-600'}
            onClick={() => setSubTab(t.id)}
          >
            <t.icon className="h-4 w-4 mr-1.5" />
            {t.label}
          </Button>
        ))}
      </div>

      {/* BLOG LIST & SCHEDULED BLOGS */}
      {(subTab === 'list' || subTab === 'scheduled') && (
        <Card className="p-4 border-slate-200 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <div className="relative md:col-span-2">
              <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <Input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search blog title, author, category..."
                className="pl-9"
              />
            </div>
            <Select value={employeeFilter} onValueChange={setEmployeeFilter}>
              <SelectTrigger><SelectValue placeholder="All Employees" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Employees</SelectItem>
                {employees.map((emp) => (
                  <SelectItem key={emp.id} value={emp.id}>
                    {emp.name || emp.email}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={categoryFilter} onValueChange={setCategoryFilter}>
              <SelectTrigger><SelectValue placeholder="All Categories" /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Categories</SelectItem>
                <SelectItem value="General">General</SelectItem>
                {categories.map((c) => (
                  <SelectItem key={c.id} value={c.name}>{c.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {loading ? (
            <div className="py-12 text-center text-slate-500">
              <Loader2 className="h-6 w-6 animate-spin mx-auto mb-2 text-[#2a777a]" />
              Loading blogs...
            </div>
          ) : filteredBlogs.length === 0 ? (
            <div className="py-12 text-center text-slate-500">
              <Newspaper className="h-10 w-10 mx-auto mb-2 text-slate-300" />
              <p className="font-medium text-slate-700">No blogs found</p>
              <p className="text-xs mt-1">Click &ldquo;Add New Blog&rdquo; or &ldquo;Sync from leamss.com&rdquo; to load existing website blogs.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead>
                  <tr className="border-b border-slate-200 text-xs uppercase text-slate-500">
                    <th className="py-2.5 px-2">#</th>
                    <th className="py-2.5 px-2">Blog Title</th>
                    <th className="py-2.5 px-2">Employee / Author</th>
                    <th className="py-2.5 px-2">Category</th>
                    <th className="py-2.5 px-2">Created On</th>
                    <th className="py-2.5 px-2">Posted On</th>
                    <th className="py-2.5 px-2">Status</th>
                    <th className="py-2.5 px-2 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredBlogs.map((b, idx) => (
                    <tr key={b.id} className="hover:bg-slate-50">
                      <td className="py-3 px-2 text-slate-400">{idx + 1}</td>
                      <td className="py-3 px-2 font-medium text-slate-900 max-w-md">
                        <div>{b.title}</div>
                        <div className="text-xs text-slate-400 flex items-center gap-2 mt-0.5">
                          <span>/{b.slug}</span>
                          {b.synced_to_website && (
                            <span className="text-emerald-600 font-medium">Synced to leamss.com</span>
                          )}
                        </div>
                      </td>
                      <td className="py-3 px-2">
                        <div className="font-medium text-slate-800">{b.author_name || 'Unknown'}</div>
                        {b.author_role && <div className="text-xs text-slate-400 capitalize">{b.author_role.replace(/_/g, ' ')}</div>}
                      </td>
                      <td className="py-3 px-2 text-slate-600">{b.category_name || 'General'}</td>
                      <td className="py-3 px-2 text-slate-600 whitespace-nowrap">{(b.created_on || '').slice(0, 10) || '—'}</td>
                      <td className="py-3 px-2 text-slate-600 whitespace-nowrap">{(b.posted_on || '').slice(0, 10) || '—'}</td>
                      <td className="py-3 px-2">
                        <div className="flex flex-col gap-1 items-start">
                          <Badge className={STATUS_STYLES[b.status] || STATUS_STYLES.draft}>
                            {b.status || 'published'}
                          </Badge>
                          {b.review_status && (
                            <Badge
                              className={
                                b.review_status === 'approved'
                                  ? 'bg-teal-50 text-teal-700 border-teal-200 text-[10px]'
                                  : b.review_status === 'rejected'
                                  ? 'bg-red-100 text-red-800 border-red-300 text-[10px]'
                                  : b.review_status === 'needs_revision'
                                  ? 'bg-rose-50 text-rose-700 border-rose-200 text-[10px]'
                                  : 'bg-amber-50 text-amber-700 border-amber-200 text-[10px]'
                              }
                            >
                              {b.review_status === 'approved'
                                ? 'Approved'
                                : b.review_status === 'rejected'
                                ? 'Rejected'
                                : b.review_status === 'needs_revision'
                                ? 'Change Suggested'
                                : 'Pending Approval'}
                            </Badge>
                          )}
                          {Number(b.revision_count || 0) > 0 && (
                            <Badge variant="outline" className="text-[10px] text-amber-700 border-amber-300">
                              Changes: {b.revision_count}
                            </Badge>
                          )}
                        </div>
                      </td>
                      <td className="py-3 px-2">
                        <div className="flex items-center justify-end gap-1.5 flex-wrap">
                          {statsData.is_manager && (!['marketing_head', 'marketing_manager'].includes((b.author_role || '').toLowerCase()) || statsData.is_admin) && b.review_status !== 'approved' && (
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-emerald-700 border-emerald-200 hover:bg-emerald-50 text-xs"
                              onClick={() => reviewBlog(b, 'approved')}
                              title="Approve Blog"
                            >
                              Approve
                            </Button>
                          )}
                          {statsData.is_manager && (!['marketing_head', 'marketing_manager'].includes((b.author_role || '').toLowerCase()) || statsData.is_admin) && b.review_status !== 'needs_revision' && (
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-amber-700 border-amber-200 hover:bg-amber-50 text-xs"
                              onClick={() => reviewBlog(b, 'needs_revision')}
                              title="Suggest Change"
                            >
                              Suggest Change
                            </Button>
                          )}
                          {statsData.is_manager && (!['marketing_head', 'marketing_manager'].includes((b.author_role || '').toLowerCase()) || statsData.is_admin) && b.review_status !== 'rejected' && (
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-red-700 border-red-200 hover:bg-red-50 text-xs"
                              onClick={() => reviewBlog(b, 'rejected')}
                              title="Reject Blog"
                            >
                              Reject
                            </Button>
                          )}
                          <Button size="sm" variant="outline" onClick={() => openEditBlog(b)} title="Edit">
                            <Edit className="h-3.5 w-3.5" />
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => toggleStatus(b)}
                            title={b.status === 'published' ? 'Move to Draft' : 'Publish'}
                            className={b.status === 'published' ? 'text-emerald-600 border-emerald-200' : 'text-slate-500'}
                          >
                            <CheckCircle2 className="h-3.5 w-3.5" />
                          </Button>
                          <Button size="sm" variant="outline" className="text-red-600 border-red-200" onClick={() => deleteBlog(b)} title="Delete">
                            <Trash2 className="h-3.5 w-3.5" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {/* BLOG CATEGORIES */}
      {subTab === 'categories' && (
        <Card className="p-5 border-slate-200 space-y-4">
          <div className="flex gap-2 max-w-md">
            <Input
              value={newCatName}
              onChange={(e) => setNewCatName(e.target.value)}
              placeholder="New category name (e.g., Australia PR)"
            />
            <Button onClick={createCategory} className="bg-[#2a777a] hover:bg-[#1d5658] text-white">
              <Plus className="h-4 w-4 mr-1" /> Add
            </Button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
            {categories.length === 0 ? (
              <p className="text-sm text-slate-500">No categories yet. Add one above or sync from leamss.com.</p>
            ) : (
              categories.map((c) => (
                <div key={c.id} className="p-3 rounded-lg border border-slate-200 flex items-center justify-between">
                  <div>
                    <p className="font-medium text-slate-800">{c.name}</p>
                    <p className="text-xs text-slate-400">/{c.slug}</p>
                  </div>
                  <Badge className="bg-slate-100 text-slate-600">
                    {blogs.filter((b) => (b.category_name || '') === c.name).length} blogs
                  </Badge>
                </div>
              ))
            )}
          </div>
        </Card>
      )}

      {/* EMPLOYEE TRACKER & AUDIT LOG */}
      {subTab === 'tracker' && (
        <div className="space-y-5">
          <Card className="p-5 border-slate-200">
            <h3 className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
              <Users className="h-4 w-4 text-[#2a777a]" /> Individual Employee Blog Posting Tracker
            </h3>
            {statsData.employee_stats.length === 0 ? (
              <p className="text-sm text-slate-500">No employee blog activity recorded yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead>
                    <tr className="border-b border-slate-200 text-xs uppercase text-slate-500">
                      <th className="py-2 px-2">Employee</th>
                      <th className="py-2 px-2">Role</th>
                      <th className="py-2 px-2">Total Blogs</th>
                      <th className="py-2 px-2">Published</th>
                      <th className="py-2 px-2">Scheduled</th>
                      <th className="py-2 px-2">Drafts</th>
                      <th className="py-2 px-2">Live on leamss.com</th>
                      <th className="py-2 px-2">This Month</th>
                      <th className="py-2 px-2">Last Posted</th>
                      <th className="py-2 px-2 text-right">View</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {statsData.employee_stats.map((emp) => (
                      <tr key={emp.author_id} className="hover:bg-slate-50">
                        <td className="py-2.5 px-2 font-medium text-slate-900">
                          {emp.author_name}
                          {emp.author_email && <div className="text-xs text-slate-400">{emp.author_email}</div>}
                        </td>
                        <td className="py-2.5 px-2 text-slate-600 capitalize">{(emp.author_role || '').replace(/_/g, ' ') || '—'}</td>
                        <td className="py-2.5 px-2 font-semibold">{emp.total_blogs}</td>
                        <td className="py-2.5 px-2 text-emerald-700 font-medium">{emp.published_count}</td>
                        <td className="py-2.5 px-2 text-blue-700">{emp.scheduled_count}</td>
                        <td className="py-2.5 px-2 text-slate-600">{emp.draft_count}</td>
                        <td className="py-2.5 px-2 text-[#2a777a] font-medium">{emp.synced_to_website_count}</td>
                        <td className="py-2.5 px-2">{emp.this_month_count}</td>
                        <td className="py-2.5 px-2 text-slate-600">{(emp.last_posted_on || '').slice(0, 10) || '—'}</td>
                        <td className="py-2.5 px-2 text-right">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setEmployeeFilter(emp.author_id);
                              setSubTab('list');
                            }}
                          >
                            View Blogs
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card className="p-5 border-slate-200">
            <h3 className="font-semibold text-slate-900 mb-3 flex items-center gap-2">
              <Activity className="h-4 w-4 text-[#f7620b]" /> Blog Posting Audit Log (Date, Day &amp; Time)
            </h3>
            {statsData.audit_logs.length === 0 ? (
              <p className="text-sm text-slate-500">No audit entries yet.</p>
            ) : (
              <div className="overflow-x-auto max-h-96 overflow-y-auto">
                <table className="w-full text-xs text-left">
                  <thead>
                    <tr className="border-b border-slate-200 uppercase text-slate-500">
                      <th className="py-2 px-2">Date</th>
                      <th className="py-2 px-2">Day</th>
                      <th className="py-2 px-2">Time</th>
                      <th className="py-2 px-2">Employee</th>
                      <th className="py-2 px-2">Action</th>
                      <th className="py-2 px-2">Blog / Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {statsData.audit_logs.map((log) => (
                      <tr key={log.id} className="hover:bg-slate-50">
                        <td className="py-2 px-2 whitespace-nowrap">{log.date_str}</td>
                        <td className="py-2 px-2 whitespace-nowrap">{log.day_str}</td>
                        <td className="py-2 px-2 whitespace-nowrap">{log.time_str}</td>
                        <td className="py-2 px-2 font-medium text-slate-800">{log.actor_name}</td>
                        <td className="py-2 px-2">
                          <Badge className="bg-slate-100 text-slate-700">{log.action}</Badge>
                        </td>
                        <td className="py-2 px-2 text-slate-700">{log.blog_title || JSON.stringify(log.details || {})}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* CREATE / EDIT BLOG MODAL */}
      {editorOpen && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4 overflow-y-auto">
          <Card className="w-full max-w-3xl bg-white p-6 space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-center justify-between border-b pb-3">
              <h3 className="text-lg font-bold text-slate-900">
                {editingId ? 'Edit Website Blog' : 'Add New Website Blog (leamss.com)'}
              </h3>
              <Button variant="ghost" size="sm" onClick={() => setEditorOpen(false)}>
                <X className="h-4 w-4" />
              </Button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div>
                <Label>Blog Category *</Label>
                <Select
                  value={form.category_name}
                  onValueChange={(v) => {
                    const found = categories.find((c) => c.name === v);
                    setForm({
                      ...form,
                      category_name: v,
                      category_id: found?.website_category_id || found?.id || '',
                    });
                  }}
                >
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="General">General</SelectItem>
                    {categories.map((c) => (
                      <SelectItem key={c.id} value={c.name}>{c.name}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label>Blog Title *</Label>
                <Input
                  value={form.title}
                  onChange={(e) => {
                    const t = e.target.value;
                    const autoSlug = t.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
                    setForm((prev) => ({
                      ...prev,
                      title: t,
                      slug: editingId ? prev.slug : autoSlug,
                      seo_canonical_url: editingId ? prev.seo_canonical_url : (autoSlug ? `https://leamss.com/${autoSlug}` : ''),
                    }));
                  }}
                  placeholder="e.g., Australia 189 Visa Occupation List 2026"
                />
              </div>
              <div>
                <Label>Auto Created URL / Slug *</Label>
                <Input
                  value={form.slug}
                  onChange={(e) => setForm({ ...form, slug: e.target.value })}
                  placeholder="australia-189-visa-occupation-list-2026"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <Label>Blog Image [JPEG, JPG, PNG, WEBP]</Label>
                <div className="flex gap-2 items-center">
                  <Input type="file" accept=".jpg,.jpeg,.png,.webp" onChange={handleImageFile} className="text-xs" />
                </div>
                {form.featured_image && (
                  <p className="text-[11px] text-slate-500 mt-1 truncate">Current: {form.featured_image}</p>
                )}
              </div>
              <div>
                <Label>Image ALT Text *</Label>
                <Input
                  value={form.image_alt}
                  onChange={(e) => setForm({ ...form, image_alt: e.target.value })}
                  placeholder="Enter ALT text for image (SEO Friendly)"
                />
              </div>
            </div>

            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-3">
              <p className="text-xs font-bold text-slate-800 uppercase tracking-wider">SEO Related Tags</p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <Label>SEO Title</Label>
                  <Input value={form.meta_title} onChange={(e) => setForm({ ...form, meta_title: e.target.value })} placeholder="SEO Title" />
                </div>
                <div>
                  <Label>SEO Description</Label>
                  <Input value={form.meta_description} onChange={(e) => setForm({ ...form, meta_description: e.target.value })} placeholder="SEO Description" />
                </div>
                <div>
                  <Label>SEO Keyword</Label>
                  <Input value={form.meta_keywords} onChange={(e) => setForm({ ...form, meta_keywords: e.target.value })} placeholder="keyword, keyword name, last keyword" />
                </div>
                <div>
                  <Label>SEO OG Title</Label>
                  <Input value={form.seo_og_title} onChange={(e) => setForm({ ...form, seo_og_title: e.target.value })} placeholder="SEO OG Title" />
                </div>
                <div>
                  <Label>SEO Canonical URL</Label>
                  <Input value={form.seo_canonical_url} onChange={(e) => setForm({ ...form, seo_canonical_url: e.target.value })} placeholder="https://leamss.com/..." />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <Label>SEO Google Bot</Label>
                    <Input value={form.seo_google_bot} onChange={(e) => setForm({ ...form, seo_google_bot: e.target.value })} placeholder="index, follow" />
                  </div>
                  <div>
                    <Label>SEO Robots</Label>
                    <Input value={form.seo_robots} onChange={(e) => setForm({ ...form, seo_robots: e.target.value })} placeholder="index, follow" />
                  </div>
                </div>
              </div>
            </div>

            <div>
              <Label>Blog Description *</Label>
              <RichBlogEditor
                value={form.content}
                onChange={(html) => setForm((prev) => ({ ...prev, content: html }))}
              />
            </div>

            {/* FAQ Repeater */}
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-2.5">
              <div className="flex items-center justify-between">
                <p className="text-xs font-bold text-slate-800 uppercase tracking-wider">Frequently Asked Questions ({form.faqs.length})</p>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="border-emerald-300 text-emerald-700 hover:bg-emerald-50"
                  onClick={() => setForm({ ...form, faqs: [...form.faqs, { question: '', answer: '' }] })}
                >
                  <Plus className="h-3.5 w-3.5 mr-1" /> Add FAQ
                </Button>
              </div>
              {form.faqs.map((faq, idx) => (
                <div key={idx} className="p-2.5 rounded bg-white border border-slate-200 space-y-2">
                  <div className="flex gap-2 items-center">
                    <Input
                      value={faq.question}
                      onChange={(e) => {
                        const next = [...form.faqs];
                        next[idx] = { ...next[idx], question: e.target.value };
                        setForm({ ...form, faqs: next });
                      }}
                      placeholder={`FAQ Question #${idx + 1}`}
                    />
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="text-red-600 border-red-200"
                      onClick={() => setForm({ ...form, faqs: form.faqs.filter((_, i) => i !== idx) })}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                  <Textarea
                    rows={2}
                    value={faq.answer}
                    onChange={(e) => {
                      const next = [...form.faqs];
                      next[idx] = { ...next[idx], answer: e.target.value };
                      setForm({ ...form, faqs: next });
                    }}
                    placeholder="FAQ Answer"
                  />
                </div>
              ))}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
              <div>
                <Label>Status</Label>
                <Select value={form.status} onValueChange={(v) => setForm({ ...form, status: v })}>
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="published">Active (Publish Now)</SelectItem>
                    <SelectItem value="scheduled">Scheduled</SelectItem>
                    <SelectItem value="draft">Inactive (Draft)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              {form.status === 'scheduled' ? (
                <>
                  <div>
                    <Label>Schedule Date</Label>
                    <Input type="date" value={form.scheduled_date} onChange={(e) => setForm({ ...form, scheduled_date: e.target.value })} />
                  </div>
                  <div>
                    <Label>Schedule Time</Label>
                    <Input type="time" value={form.scheduled_time} onChange={(e) => setForm({ ...form, scheduled_time: e.target.value })} />
                  </div>
                </>
              ) : (
                <div>
                  <Label>Posted On Date</Label>
                  <Input type="date" value={form.posted_on} onChange={(e) => setForm({ ...form, posted_on: e.target.value })} />
                </div>
              )}
              {statsData.is_manager && employees.length > 0 && (
                <div>
                  <Label>Author Employee</Label>
                  <Select value={form.author_id || 'self'} onValueChange={(v) => setForm({ ...form, author_id: v === 'self' ? '' : v })}>
                    <SelectTrigger><SelectValue placeholder="Current User" /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="self">Current Logged-in User</SelectItem>
                      {employees.map((emp) => (
                        <SelectItem key={emp.id} value={emp.id}>{emp.name || emp.email}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}
            </div>

            <div className="flex justify-end gap-2 border-t pt-3 flex-wrap">
              <Button variant="outline" onClick={() => setEditorOpen(false)}>Cancel</Button>
              {!editingId && (
                <Button
                  variant="outline"
                  className="border-amber-300 text-amber-700 hover:bg-amber-50"
                  onClick={() => saveBlog('scheduled')}
                  disabled={saving}
                >
                  <Clock className="h-4 w-4 mr-1.5" /> Schedule Blog
                </Button>
              )}
              <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" onClick={() => saveBlog()} disabled={saving}>
                {saving && <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />}
                {editingId ? 'Update Blog' : 'Submit & Publish'}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* WEBSITE CONNECTION SETTINGS MODAL */}
      {cfgOpen && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <Card className="w-full max-w-lg bg-white p-6 space-y-4">
            <div className="flex items-center justify-between border-b pb-2">
              <h3 className="font-bold text-slate-900">Connect leamss.com/admin/blogs</h3>
              <Button variant="ghost" size="sm" onClick={() => setCfgOpen(false)}>
                <X className="h-4 w-4" />
              </Button>
            </div>

            <div className="flex gap-2">
              <Button
                type="button"
                size="sm"
                variant={cfgForm.mode === 'bridge' ? 'default' : 'outline'}
                className={cfgForm.mode === 'bridge' ? 'bg-[#2a777a] text-white' : ''}
                onClick={() => setCfgForm({ ...cfgForm, mode: 'bridge' })}
              >
                HTTPS Bridge (cPanel)
              </Button>
              <Button
                type="button"
                size="sm"
                variant={cfgForm.mode === 'mysql' ? 'default' : 'outline'}
                className={cfgForm.mode === 'mysql' ? 'bg-[#2a777a] text-white' : ''}
                onClick={() => setCfgForm({ ...cfgForm, mode: 'mysql' })}
              >
                Direct MySQL
              </Button>
            </div>

            {cfgForm.mode === 'bridge' ? (
              <div className="space-y-3">
                <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs text-slate-700 space-y-2">
                  <p className="font-semibold text-slate-900">2-Step cPanel Setup (Works even if port 3306 is closed):</p>
                  <p>1. Download the bridge file (your unique secret key is already embedded).</p>
                  <p>2. Upload <code className="bg-white px-1 py-0.5 rounded border">leamss-blog-bridge.php</code> into <code className="bg-white px-1 py-0.5 rounded border">public_html/</code> in cPanel File Manager.</p>
                  <Button type="button" size="sm" variant="outline" onClick={downloadBridgeScript} className="border-[#2a777a] text-[#2a777a]">
                    Download leamss-blog-bridge.php
                  </Button>
                </div>
                <div>
                  <Label>Bridge URL</Label>
                  <Input
                    value={cfgForm.bridge_url}
                    onChange={(e) => setCfgForm({ ...cfgForm, bridge_url: e.target.value })}
                    placeholder="https://leamss.com/leamss-blog-bridge.php"
                  />
                </div>
                <div>
                  <Label>Bridge Secret Key (must match BRIDGE_SECRET_KEY in leamss-blog-bridge.php)</Label>
                  <Input
                    value={cfgForm.bridge_key}
                    onChange={(e) => setCfgForm({ ...cfgForm, bridge_key: e.target.value })}
                    placeholder="Auto-generated secret key"
                    className="font-mono text-xs"
                  />
                </div>
                <div>
                  <Label>Website Base URL</Label>
                  <Input
                    value={cfgForm.website_url}
                    onChange={(e) => setCfgForm({ ...cfgForm, website_url: e.target.value })}
                  />
                </div>
              </div>
            ) : (
              <div className="space-y-3">
                <div>
                  <Label>MySQL Host</Label>
                  <Input value={cfgForm.host} onChange={(e) => setCfgForm({ ...cfgForm, host: e.target.value })} placeholder="e.g., 103.x.x.x or leamss.com" />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <Label>Port</Label>
                    <Input type="number" value={cfgForm.port} onChange={(e) => setCfgForm({ ...cfgForm, port: Number(e.target.value) })} />
                  </div>
                  <div>
                    <Label>Database</Label>
                    <Input value={cfgForm.database} onChange={(e) => setCfgForm({ ...cfgForm, database: e.target.value })} />
                  </div>
                </div>
                <div>
                  <Label>MySQL Username</Label>
                  <Input value={cfgForm.user} onChange={(e) => setCfgForm({ ...cfgForm, user: e.target.value })} />
                </div>
                <div>
                  <Label>MySQL Password (leave blank to keep existing)</Label>
                  <Input type="password" value={cfgForm.password} onChange={(e) => setCfgForm({ ...cfgForm, password: e.target.value })} />
                </div>
                <div>
                  <Label>Website Base URL</Label>
                  <Input value={cfgForm.website_url} onChange={(e) => setCfgForm({ ...cfgForm, website_url: e.target.value })} />
                </div>
              </div>
            )}

            <div className="flex justify-end gap-2 pt-2">
              <Button variant="outline" onClick={() => setCfgOpen(false)}>Cancel</Button>
              {cfgForm.mode === 'bridge' ? (
                <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" onClick={() => saveMysqlConfig(true)} disabled={savingCfg || testingBridge}>
                  {(savingCfg || testingBridge) && <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />}
                  Save, Test &amp; Sync
                </Button>
              ) : (
                <Button className="bg-[#2a777a] hover:bg-[#1d5658] text-white" onClick={() => saveMysqlConfig(false)} disabled={savingCfg}>
                  {savingCfg && <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />}
                  Save Connection
                </Button>
              )}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}
