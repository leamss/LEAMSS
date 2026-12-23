import { useState, useEffect } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { toast } from 'sonner';
import {
  Shield, TrendingUp, Megaphone, Briefcase, Users, Receipt, Server, ScrollText,
  Building2, Pencil, ChevronRight, UserCheck, Plus, Award, Layers, Trash2
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const ICONS = { Shield, TrendingUp, Megaphone, Briefcase, Users, Receipt, Server, ScrollText, Building2 };
const ICON_OPTIONS = [
  { key: 'Building2', label: 'Building' },
  { key: 'Users', label: 'Users / HR' },
  { key: 'TrendingUp', label: 'Growth / Sales' },
  { key: 'Megaphone', label: 'Marketing' },
  { key: 'Briefcase', label: 'Operations' },
  { key: 'Receipt', label: 'Finance' },
  { key: 'Server', label: 'IT / Systems' },
  { key: 'ScrollText', label: 'Compliance' },
  { key: 'Shield', label: 'Admin / Security' },
];
const COLOR_OPTIONS = ['#0f766e', '#2563eb', '#7c3aed', '#db2777', '#ea580c', '#059669', '#475569', '#b91c1c'];

const slugifyDeptKey = (val) =>
  String(val || '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');

const DEFAULT_LEVEL_OPTIONS = [
  { level_code: 'L1', level_name: 'Intern, trainee (if eligible), associate, executive', level_factor: 1.00 },
  { level_code: 'L2', level_name: 'Senior executive, senior counsellor, senior developer, senior accountant', level_factor: 1.25 },
  { level_code: 'L3', level_name: 'Lead, manager, team leader, department head', level_factor: 1.50 },
  { level_code: 'Not Eligible', level_name: 'Director / Owner', level_factor: 0.00 },
];

const levelBadgeClass = (lvl) => {
  if (lvl === 'Not Eligible') return 'bg-rose-50 text-rose-700 border-rose-200';
  if (lvl === 'L3') return 'bg-emerald-50 text-emerald-800 border-emerald-200';
  if (lvl === 'L2') return 'bg-blue-50 text-blue-800 border-blue-200';
  if (lvl === 'L1') return 'bg-slate-100 text-slate-800 border-slate-200';
  return 'bg-violet-50 text-violet-800 border-violet-200';
};

export default function DepartmentsPage({ onNavigate }) {
  const [departments, setDepartments] = useState([]);
  const [loading, setLoading] = useState(true);
  const [allInternalEmps, setAllInternalEmps] = useState([]);
  const [editDept, setEditDept] = useState(null);
  const [editForm, setEditForm] = useState({ name: '', description: '', head_user_id: 'none', color: '#0f766e', icon: 'Building2' });
  const [createOpen, setCreateOpen] = useState(false);
  const [createKeyManual, setCreateKeyManual] = useState(false);
  const [createForm, setCreateForm] = useState({ name: '', key: '', description: '', head_user_id: 'none', color: '#0f766e', icon: 'Building2' });
  const [savingDept, setSavingDept] = useState(false);
  const [deleteDept, setDeleteDept] = useState(null);
  const [deletingDept, setDeletingDept] = useState(false);

  // Roles & Growth Pool Level Modal state
  const [rolesModalDept, setRolesModalDept] = useState(null);
  const [deptRoles, setDeptRoles] = useState([]);
  const [rolesLoading, setRolesLoading] = useState(false);
  const [levelOptions, setLevelOptions] = useState(DEFAULT_LEVEL_OPTIONS);
  const [editingRoleKey, setEditingRoleKey] = useState(null);
  const [editRoleForm, setEditRoleForm] = useState({ name: '', growth_pool_level: 'L1', description: '' });
  const [newRoleForm, setNewRoleForm] = useState({
    department: '',
    name: '',
    growth_pool_level: 'L1',
    description: '',
  });
  const [savingRole, setSavingRole] = useState(false);
  const [showNewLevel, setShowNewLevel] = useState(false);
  const [newLevelForm, setNewLevelForm] = useState({
    level_code: '',
    level_name: '',
    level_factor: '1.75',
    is_eligible: true,
  });
  const [savingLevel, setSavingLevel] = useState(false);

  const token = localStorage.getItem('token');

  const load = async () => {
    setLoading(true);
    try {
      const [d, e, p] = await Promise.all([
        axios.get(`${API}/departments`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/employees?limit=500`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/growth-pool/policy-config`, { headers: { Authorization: `Bearer ${token}` } }).catch(() => ({ data: null })),
      ]);
      setDepartments(d.data);
      setAllInternalEmps(e.data.items || []);
      if (p.data?.level_factors?.length) {
        setLevelOptions(p.data.level_factors);
      }
    } catch (err) {
      console.error('Failed to load departments:', err);
      toast.error('Failed to load departments');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const openCreate = () => {
    setCreateForm({ name: '', key: '', description: '', head_user_id: 'none', color: '#0f766e', icon: 'Building2' });
    setCreateKeyManual(false);
    setCreateOpen(true);
  };

  const handleCreateDepartment = async () => {
    const name = createForm.name.trim();
    if (name.length < 2) return toast.error('Department name must be at least 2 characters');
    const key = slugifyDeptKey(createForm.key || name);
    if (!key) return toast.error('Enter a valid department key');
    setSavingDept(true);
    try {
      const body = {
        name,
        key,
        description: createForm.description.trim(),
        head_user_id: createForm.head_user_id === 'none' ? null : createForm.head_user_id,
        color: createForm.color,
        icon: createForm.icon,
      };
      const res = await axios.post(`${API}/departments`, body, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(res.data?.message || `Department '${name}' created`);
      setCreateOpen(false);
      await load();
    } catch (err) {
      const msg = err?.response?.data?.detail || 'Failed to create department';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setSavingDept(false);
    }
  };

  const openEdit = (dept) => {
    setEditDept(dept);
    setEditForm({
      name: dept.name || '',
      description: dept.description || '',
      head_user_id: dept.head_user_id || 'none',
      color: dept.color || '#0f766e',
      icon: dept.icon || 'Building2',
    });
  };

  const saveEdit = async () => {
    if (!editForm.name.trim() || editForm.name.trim().length < 2) {
      return toast.error('Department name must be at least 2 characters');
    }
    setSavingDept(true);
    try {
      const body = {
        name: editForm.name.trim(),
        description: editForm.description.trim(),
        head_user_id: editForm.head_user_id === 'none' ? null : editForm.head_user_id,
        color: editForm.color,
        icon: editForm.icon,
      };
      await axios.patch(`${API}/departments/${editDept.key}`, body, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(`${editForm.name.trim()} updated`);
      setEditDept(null);
      await load();
    } catch (err) {
      const msg = err?.response?.data?.detail || 'Failed to update department';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setSavingDept(false);
    }
  };

  const confirmDeleteDepartment = async () => {
    if (!deleteDept) return;
    setDeletingDept(true);
    try {
      const force = (deleteDept.role_count || 0) > 0;
      const res = await axios.delete(`${API}/departments/${deleteDept.key}${force ? '?force=true' : ''}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(res.data?.message || `${deleteDept.name} deleted`);
      setDeleteDept(null);
      await load();
    } catch (err) {
      const msg = err?.response?.data?.detail || 'Failed to delete department';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setDeletingDept(false);
    }
  };

  const loadDeptRoles = async (deptKey) => {
    if (!deptKey) return;
    setRolesLoading(true);
    try {
      const res = await axios.get(`${API}/roles/by-department/${deptKey}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setDeptRoles(res.data || []);
    } catch (err) {
      toast.error('Failed to load department roles');
      setDeptRoles([]);
    } finally {
      setRolesLoading(false);
    }
  };

  const openRolesModal = (dept) => {
    const targetDept = dept || departments[0];
    if (!targetDept) return;
    setRolesModalDept(targetDept);
    setEditingRoleKey(null);
    setShowNewLevel(false);
    setNewRoleForm({
      department: targetDept.key,
      name: '',
      growth_pool_level: 'L1',
      description: '',
    });
    loadDeptRoles(targetDept.key);
  };

  const handleCreateLevel = async () => {
    const code = newLevelForm.level_code.trim();
    const title = newLevelForm.level_name.trim();
    const factorNum = newLevelForm.is_eligible ? Number(newLevelForm.level_factor) : 0;
    if (!code) return toast.error('Enter a level code (e.g. L4)');
    if (!title) return toast.error('Enter level name / typical titles');
    if (newLevelForm.is_eligible && (Number.isNaN(factorNum) || factorNum < 0)) {
      return toast.error('Enter a valid non-negative level factor');
    }
    setSavingLevel(true);
    try {
      const res = await axios.post(`${API}/growth-pool/policy-config/level-factors`, {
        level_code: code,
        level_name: title,
        level_factor: factorNum,
        is_eligible: newLevelForm.is_eligible,
        match_keywords: [],
      }, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const updated = res.data?.level_factors || [];
      if (updated.length) setLevelOptions(updated);
      const createdCode = res.data?.level_factor?.level_code || code.toUpperCase();
      setNewRoleForm(f => ({ ...f, growth_pool_level: createdCode }));
      if (editingRoleKey) {
        setEditRoleForm(f => ({ ...f, growth_pool_level: createdCode }));
      }
      setShowNewLevel(false);
      setNewLevelForm({ level_code: '', level_name: '', level_factor: '1.75', is_eligible: true });
      toast.success(res.data?.message || `Level ${createdCode} created and selected`);
    } catch (err) {
      const msg = err?.response?.data?.detail || 'Failed to create level';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setSavingLevel(false);
    }
  };

  const handleCreateRole = async () => {
    if (!newRoleForm.department) return toast.error('Select a department');
    if (!newRoleForm.name.trim() || newRoleForm.name.trim().length < 2) {
      return toast.error('Enter a valid role name (min 2 characters)');
    }
    setSavingRole(true);
    try {
      const payload = {
        name: newRoleForm.name.trim(),
        department: newRoleForm.department,
        growth_pool_level: newRoleForm.growth_pool_level,
        description: newRoleForm.description.trim(),
      };
      const res = await axios.post(`${API}/roles`, payload, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(res.data.message || 'Role created');
      setNewRoleForm(f => ({ ...f, name: '', description: '' }));
      await loadDeptRoles(newRoleForm.department);
      await load();
    } catch (err) {
      const msg = err?.response?.data?.detail || 'Failed to create role';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setSavingRole(false);
    }
  };

  const handleSaveRoleEdit = async (roleKey) => {
    if (!editRoleForm.name.trim()) return toast.error('Role name cannot be empty');
    setSavingRole(true);
    try {
      const res = await axios.patch(`${API}/roles/${roleKey}`, {
        name: editRoleForm.name.trim(),
        growth_pool_level: editRoleForm.growth_pool_level,
        description: editRoleForm.description.trim(),
      }, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(`${res.data.message}. Employees with this role auto-updated.`);
      setEditingRoleKey(null);
      await loadDeptRoles(rolesModalDept.key);
      await load();
    } catch (err) {
      const msg = err?.response?.data?.detail || 'Failed to update role';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setSavingRole(false);
    }
  };

  if (loading) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4 p-6">
        {Array.from({ length: 8 }).map((_, i) => <Card key={i} className="h-44 animate-pulse bg-slate-50" />)}
      </div>
    );
  }

  return (
    <div className="space-y-6 p-6" data-testid="departments-page">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-3xl font-bold text-slate-900">Departments</h1>
          <p className="text-slate-500 mt-1 text-sm">{departments.length} departments · {allInternalEmps.length} total employees · manage department roles & Growth Pool levels</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <Button
            onClick={openCreate}
            variant="outline"
            className="border-teal-600 text-teal-700 hover:bg-teal-50 text-xs font-semibold"
            data-testid="create-department-btn"
          >
            <Plus className="h-4 w-4 mr-1.5" /> Create Department
          </Button>
          <Button
            onClick={() => openRolesModal(departments[0])}
            className="bg-teal-700 hover:bg-teal-800 text-white text-xs font-semibold"
            data-testid="create-role-dept-btn"
          >
            <Plus className="h-4 w-4 mr-1.5" /> Create / Manage Roles
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
        {departments.map(dept => {
          const Icon = ICONS[dept.icon] || Building2;
          return (
            <Card key={dept.key} className="p-5 hover:shadow-lg transition-all cursor-pointer group relative overflow-hidden" data-testid={`dept-card-${dept.key}`}>
              <div className="absolute top-0 right-0 w-24 h-24 rounded-full opacity-10 group-hover:opacity-20 transition-opacity" style={{ background: dept.color, transform: 'translate(30%, -30%)' }} />
              <div className="flex items-start justify-between relative">
                <div className="p-3 rounded-xl" style={{ background: `${dept.color}15` }}>
                  <Icon className="h-6 w-6" style={{ color: dept.color }} />
                </div>
                <div className="flex items-center gap-1">
                  <button
                    onClick={(e) => { e.stopPropagation(); openEdit(dept); }}
                    className="p-1.5 rounded-md hover:bg-slate-100 text-slate-400 hover:text-slate-700 transition-colors"
                    title={`Edit ${dept.name}`}
                    data-testid={`edit-dept-${dept.key}`}
                  >
                    <Pencil className="h-4 w-4" />
                  </button>
                  {dept.key !== 'admin' && (
                    <button
                      onClick={(e) => { e.stopPropagation(); setDeleteDept(dept); }}
                      className="p-1.5 rounded-md hover:bg-rose-50 text-slate-400 hover:text-rose-600 transition-colors"
                      title={`Delete ${dept.name}`}
                      data-testid={`delete-dept-${dept.key}`}
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>

              <div className="mt-4">
                <h3 className="font-bold text-slate-900 text-lg">{dept.name}</h3>
                <p className="text-xs text-slate-500 mt-1 line-clamp-2">{dept.description || 'No description'}</p>
              </div>

              <div className="mt-4 pt-4 border-t border-slate-100 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Users className="h-4 w-4 text-slate-400" />
                  <span className="text-sm font-medium text-slate-700">{dept.employee_count} {dept.employee_count === 1 ? 'member' : 'members'}</span>
                </div>
                <Badge variant="outline" className="text-xs" style={{ color: dept.color, borderColor: `${dept.color}40` }}>{dept.key}</Badge>
              </div>

              {dept.head ? (
                <div className="mt-3 flex items-center gap-2 text-xs text-slate-600 bg-slate-50 rounded-md p-2">
                  <UserCheck className="h-3.5 w-3.5 text-slate-400" />
                  <span className="font-medium truncate">{dept.head.name}</span>
                  <span className="text-slate-400 truncate">· {dept.head.designation || 'Head'}</span>
                </div>
              ) : (
                <div className="mt-3 text-xs text-slate-400 italic flex items-center gap-2">
                  <UserCheck className="h-3.5 w-3.5" /> No head assigned
                </div>
              )}

              <div className="mt-3 flex items-center gap-2">
                <button
                  onClick={() => openRolesModal(dept)}
                  className="flex-1 text-xs font-semibold px-2.5 py-1.5 rounded-md bg-slate-50 hover:bg-teal-50 text-slate-700 hover:text-teal-800 border border-slate-200 flex items-center justify-center gap-1"
                  data-testid={`manage-roles-${dept.key}`}
                >
                  <Layers className="h-3.5 w-3.5" /> Roles ({dept.role_count ?? 0}) & Levels
                </button>
                <button
                  onClick={() => onNavigate('emp-list', { department: dept.key })}
                  className="text-xs font-medium px-2.5 py-1.5 text-teal-700 hover:underline flex items-center gap-0.5"
                  data-testid={`view-dept-emps-${dept.key}`}
                >
                  Staff <ChevronRight className="h-3 w-3" />
                </button>
              </div>
            </Card>
          );
        })}
      </div>

      {/* Create dept dialog */}
      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent data-testid="create-dept-dialog">
          <DialogHeader><DialogTitle>Create New Department</DialogTitle></DialogHeader>
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <Label>Department Name *</Label>
                <Input
                  value={createForm.name}
                  onChange={(e) => {
                    const name = e.target.value;
                    setCreateForm((f) => ({
                      ...f,
                      name,
                      key: createKeyManual ? f.key : slugifyDeptKey(name),
                    }));
                  }}
                  placeholder="e.g. Customer Success"
                  data-testid="create-dept-name"
                />
              </div>
              <div>
                <Label>Department Key *</Label>
                <Input
                  value={createForm.key}
                  onChange={(e) => {
                    setCreateKeyManual(true);
                    setCreateForm((f) => ({ ...f, key: slugifyDeptKey(e.target.value) }));
                  }}
                  placeholder="e.g. customer_success"
                  className="font-mono text-xs"
                  data-testid="create-dept-key"
                />
              </div>
            </div>
            <div>
              <Label>Description</Label>
              <Textarea
                rows={2}
                value={createForm.description}
                onChange={(e) => setCreateForm({ ...createForm, description: e.target.value })}
                placeholder="Responsibilities and scope..."
                data-testid="create-dept-desc"
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <Label>Icon</Label>
                <Select value={createForm.icon} onValueChange={(v) => setCreateForm({ ...createForm, icon: v })}>
                  <SelectTrigger data-testid="create-dept-icon"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {ICON_OPTIONS.map((ic) => (
                      <SelectItem key={ic.key} value={ic.key}>{ic.label}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label>Department Head (optional)</Label>
                <Select value={createForm.head_user_id} onValueChange={(v) => setCreateForm({ ...createForm, head_user_id: v })}>
                  <SelectTrigger data-testid="create-dept-head"><SelectValue placeholder="Select head..." /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">No head assigned</SelectItem>
                    {allInternalEmps.map((u) => (
                      <SelectItem key={u.id} value={u.id}>{u.name} ({u.designation || u.rbac_role})</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div>
              <Label>Accent Color</Label>
              <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                {COLOR_OPTIONS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setCreateForm({ ...createForm, color: c })}
                    className={`w-6 h-6 rounded-full border-2 transition-transform ${
                      createForm.color === c ? 'border-slate-900 scale-110' : 'border-transparent'
                    }`}
                    style={{ background: c }}
                    title={c}
                  />
                ))}
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setCreateOpen(false)} data-testid="cancel-create-dept">Cancel</Button>
            <Button onClick={handleCreateDepartment} disabled={savingDept} className="bg-teal-700 hover:bg-teal-800 text-white" data-testid="submit-create-dept">
              {savingDept ? 'Creating...' : 'Create Department'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Edit dept dialog */}
      <Dialog open={!!editDept} onOpenChange={(v) => !v && setEditDept(null)}>
        <DialogContent data-testid="edit-dept-dialog">
          <DialogHeader><DialogTitle>Edit {editDept?.name}</DialogTitle></DialogHeader>
          <div className="space-y-4">
            <div>
              <Label>Name</Label>
              <Input value={editForm.name} onChange={(e) => setEditForm({ ...editForm, name: e.target.value })} data-testid="edit-dept-name" />
            </div>
            <div>
              <Label>Description</Label>
              <Textarea rows={3} value={editForm.description} onChange={(e) => setEditForm({ ...editForm, description: e.target.value })} data-testid="edit-dept-desc" />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <Label>Icon</Label>
                <Select value={editForm.icon} onValueChange={(v) => setEditForm({ ...editForm, icon: v })}>
                  <SelectTrigger data-testid="edit-dept-icon"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {ICON_OPTIONS.map((ic) => (
                      <SelectItem key={ic.key} value={ic.key}>{ic.label}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label>Department Head</Label>
                <Select value={editForm.head_user_id} onValueChange={(v) => setEditForm({ ...editForm, head_user_id: v })}>
                  <SelectTrigger data-testid="edit-dept-head"><SelectValue placeholder="Select head..." /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">No head assigned</SelectItem>
                    {allInternalEmps.map(u => (
                      <SelectItem key={u.id} value={u.id}>{u.name} ({u.designation || u.rbac_role})</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
            <div>
              <Label>Accent Color</Label>
              <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                {COLOR_OPTIONS.map((c) => (
                  <button
                    key={c}
                    type="button"
                    onClick={() => setEditForm({ ...editForm, color: c })}
                    className={`w-6 h-6 rounded-full border-2 transition-transform ${
                      editForm.color === c ? 'border-slate-900 scale-110' : 'border-transparent'
                    }`}
                    style={{ background: c }}
                    title={c}
                  />
                ))}
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditDept(null)} data-testid="cancel-edit-dept">Cancel</Button>
            <Button onClick={saveEdit} disabled={savingDept} className="bg-teal-700 hover:bg-teal-800 text-white" data-testid="save-edit-dept">
              {savingDept ? 'Saving...' : 'Save Changes'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Delete dept confirmation dialog */}
      <Dialog open={!!deleteDept} onOpenChange={(v) => !v && setDeleteDept(null)}>
        <DialogContent data-testid="delete-dept-dialog">
          <DialogHeader><DialogTitle>Delete {deleteDept?.name}?</DialogTitle></DialogHeader>
          <div className="space-y-2 text-sm text-slate-600">
            {(deleteDept?.employee_count || 0) > 0 ? (
              <p className="text-rose-600 font-medium">
                This department has {deleteDept.employee_count} active employee(s). Reassign them to another department before deleting.
              </p>
            ) : (
              <p>
                Are you sure you want to delete <strong>{deleteDept?.name}</strong> ({deleteDept?.key})?
                {(deleteDept?.role_count || 0) > 0
                  ? ` Its ${deleteDept.role_count} empty role(s) will also be removed.`
                  : ''}
              </p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteDept(null)} data-testid="cancel-delete-dept">Cancel</Button>
            <Button
              variant="destructive"
              onClick={confirmDeleteDepartment}
              disabled={deletingDept || (deleteDept?.employee_count || 0) > 0}
              data-testid="confirm-delete-dept"
            >
              {deletingDept ? 'Deleting...' : 'Delete Department'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Department Roles & Growth Pool Levels Dialog */}
      <Dialog open={!!rolesModalDept} onOpenChange={(v) => !v && setRolesModalDept(null)}>
        <DialogContent className="max-w-3xl max-h-[85vh] overflow-y-auto" data-testid="dept-roles-dialog">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Layers className="h-5 w-5 text-teal-700" />
              Department Roles & Growth Pool Levels
            </DialogTitle>
          </DialogHeader>

          <div className="space-y-5 text-xs">
            {/* Department Switcher */}
            <div className="flex items-center justify-between gap-3 bg-slate-50 p-3 rounded-lg border border-slate-200">
              <div>
                <p className="font-semibold text-slate-800">Selected Department</p>
                <p className="text-[11px] text-slate-500">Employees assigned a role automatically inherit that role&apos;s Growth Pool Level.</p>
              </div>
              <Select
                value={rolesModalDept?.key || ''}
                onValueChange={(v) => {
                  const found = departments.find(d => d.key === v);
                  if (found) {
                    setRolesModalDept(found);
                    setNewRoleForm(f => ({ ...f, department: found.key }));
                    setEditingRoleKey(null);
                    loadDeptRoles(found.key);
                  }
                }}
              >
                <SelectTrigger className="w-56 bg-white" data-testid="roles-dept-select">
                  <SelectValue placeholder="Choose department" />
                </SelectTrigger>
                <SelectContent>
                  {departments.map(d => (
                    <SelectItem key={d.key} value={d.key}>{d.name}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {/* Create New Role in Department */}
            <Card className="p-4 border-teal-200 bg-teal-50/40 space-y-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <p className="font-bold text-teal-900 text-sm flex items-center gap-1.5">
                  <Plus className="h-4 w-4" /> Create New Role in {rolesModalDept?.name}
                </p>
                <button
                  type="button"
                  onClick={() => setShowNewLevel(v => !v)}
                  className="text-xs font-semibold text-violet-700 hover:underline flex items-center gap-1"
                  data-testid="toggle-create-level"
                >
                  <Award className="h-3.5 w-3.5" /> {showNewLevel ? 'Close Create Level' : '+ Create New Level'}
                </button>
              </div>

              {showNewLevel && (
                <div className="p-3 rounded-lg bg-violet-50/80 border border-violet-200 space-y-2.5" data-testid="create-level-panel">
                  <p className="text-xs font-bold text-violet-900">Create New Growth Pool Level</p>
                  <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5 items-end">
                    <div>
                      <Label className="text-[11px]">Level Code *</Label>
                      <Input
                        value={newLevelForm.level_code}
                        onChange={(e) => setNewLevelForm({ ...newLevelForm, level_code: e.target.value })}
                        placeholder="e.g. L4"
                        className="bg-white h-8 text-xs mt-1"
                        data-testid="new-level-code"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <Label className="text-[11px]">Level Name / Typical Titles *</Label>
                      <Input
                        value={newLevelForm.level_name}
                        onChange={(e) => setNewLevelForm({ ...newLevelForm, level_name: e.target.value })}
                        placeholder="e.g. Senior Lead, Principal Architect"
                        className="bg-white h-8 text-xs mt-1"
                        data-testid="new-level-name"
                      />
                    </div>
                    <div>
                      <Label className="text-[11px]">Level Factor *</Label>
                      <Input
                        type="number"
                        step="0.05"
                        min="0"
                        disabled={!newLevelForm.is_eligible}
                        value={newLevelForm.is_eligible ? newLevelForm.level_factor : '0'}
                        onChange={(e) => setNewLevelForm({ ...newLevelForm, level_factor: e.target.value })}
                        className="bg-white h-8 text-xs mt-1"
                        data-testid="new-level-factor"
                      />
                    </div>
                  </div>
                  <div className="flex items-center justify-between gap-2 pt-1">
                    <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={newLevelForm.is_eligible}
                        onChange={(e) => setNewLevelForm({ ...newLevelForm, is_eligible: e.target.checked })}
                        data-testid="new-level-eligible"
                      />
                      Eligible for Growth Pool share
                    </label>
                    <Button
                      type="button"
                      size="sm"
                      onClick={handleCreateLevel}
                      disabled={savingLevel}
                      className="bg-violet-700 hover:bg-violet-800 text-white h-7 px-3 text-xs"
                      data-testid="submit-new-level"
                    >
                      {savingLevel ? 'Creating…' : 'Save & Select Level'}
                    </Button>
                  </div>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <Label className="text-xs">Role Name *</Label>
                  <Input
                    value={newRoleForm.name}
                    onChange={(e) => setNewRoleForm({ ...newRoleForm, name: e.target.value })}
                    placeholder="e.g. Senior Counsellor, Intern, Team Leader"
                    className="bg-white mt-1"
                    data-testid="new-role-name"
                  />
                </div>
                <div>
                  <Label className="text-xs">Growth Pool Level *</Label>
                  <Select
                    value={newRoleForm.growth_pool_level}
                    onValueChange={(v) => setNewRoleForm({ ...newRoleForm, growth_pool_level: v })}
                  >
                    <SelectTrigger className="bg-white mt-1" data-testid="new-role-level">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {levelOptions.map(lf => (
                        <SelectItem key={lf.level_code} value={lf.level_code}>
                          {lf.level_code} — {lf.level_name} ({Number(lf.level_factor) === 0 ? 'Not Eligible' : `${Number(lf.level_factor).toFixed(2)}x`})
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <div className="sm:col-span-2">
                  <Label className="text-xs">Description</Label>
                  <Input
                    value={newRoleForm.description}
                    onChange={(e) => setNewRoleForm({ ...newRoleForm, description: e.target.value })}
                    placeholder="Brief role scope"
                    className="bg-white mt-1"
                  />
                </div>
              </div>
              <div className="flex justify-end">
                <Button
                  size="sm"
                  onClick={handleCreateRole}
                  disabled={savingRole}
                  className="bg-teal-700 hover:bg-teal-800 text-white text-xs"
                  data-testid="submit-new-role"
                >
                  {savingRole ? 'Saving…' : 'Create Role with Level'}
                </Button>
              </div>
            </Card>

            {/* Existing Roles Table */}
            <div className="border border-slate-200 rounded-lg overflow-hidden">
              <table className="w-full text-xs text-left border-collapse">
                <thead className="bg-slate-50 border-b border-slate-200 font-semibold text-slate-600 text-[11px] uppercase">
                  <tr>
                    <th className="p-2.5">Role Name</th>
                    <th className="p-2.5">Key</th>
                    <th className="p-2.5">Growth Pool Level</th>
                    <th className="p-2.5 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rolesLoading ? (
                    <tr><td colSpan={4} className="p-6 text-center text-slate-400">Loading roles…</td></tr>
                  ) : deptRoles.length === 0 ? (
                    <tr><td colSpan={4} className="p-6 text-center text-slate-400">No roles in this department yet. Create one above.</td></tr>
                  ) : (
                    deptRoles.map(r => {
                      const isEd = editingRoleKey === r.key;
                      const lvl = r.growth_pool_level || 'L1';
                      return (
                        <tr key={r.key} className="hover:bg-slate-50">
                          <td className="p-2.5">
                            {isEd ? (
                              <Input
                                value={editRoleForm.name}
                                onChange={(e) => setEditRoleForm({ ...editRoleForm, name: e.target.value })}
                                className="h-7 text-xs"
                              />
                            ) : (
                              <>
                                <div className="font-semibold text-slate-900">{r.name}</div>
                                <div className="text-[10px] text-slate-400">{r.description}</div>
                              </>
                            )}
                          </td>
                          <td className="p-2.5 font-mono text-[11px] text-slate-500">{r.key}</td>
                          <td className="p-2.5">
                            {isEd ? (
                              <Select
                                value={editRoleForm.growth_pool_level}
                                onValueChange={(v) => setEditRoleForm({ ...editRoleForm, growth_pool_level: v })}
                              >
                                <SelectTrigger className="h-7 text-xs w-44">
                                  <SelectValue />
                                </SelectTrigger>
                                <SelectContent>
                                  {levelOptions.map(lf => (
                                    <SelectItem key={lf.level_code} value={lf.level_code}>
                                      {lf.level_code} ({Number(lf.level_factor) === 0 ? 'Not Eligible' : `${Number(lf.level_factor).toFixed(2)}x`})
                                    </SelectItem>
                                  ))}
                                </SelectContent>
                              </Select>
                            ) : (
                              <Badge variant="outline" className={`font-mono text-[10px] ${levelBadgeClass(lvl)}`}>
                                {lvl}
                              </Badge>
                            )}
                          </td>
                          <td className="p-2.5 text-right whitespace-nowrap">
                            {isEd ? (
                              <div className="flex items-center justify-end gap-1">
                                <Button size="sm" onClick={() => handleSaveRoleEdit(r.key)} disabled={savingRole} className="h-7 px-2 text-xs bg-emerald-600 text-white">Save</Button>
                                <Button variant="ghost" size="sm" onClick={() => setEditingRoleKey(null)} className="h-7 px-2 text-xs">Cancel</Button>
                              </div>
                            ) : (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => {
                                  setEditingRoleKey(r.key);
                                  setEditRoleForm({
                                    name: r.name || '',
                                    growth_pool_level: lvl,
                                    description: r.description || '',
                                  });
                                }}
                                className="h-7 px-2 text-xs"
                              >
                                Edit Level
                              </Button>
                            )}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
