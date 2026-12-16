import React, { useState, useEffect, useMemo, useCallback } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { toast } from 'sonner';
import {
  Shield, Plus, Search, Users, Eye, Pencil, Trash2, Lock, Check, Layers, X
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const DEPT_BADGES = {
  admin: 'bg-rose-50 text-rose-700 border-rose-200',
  sales: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  marketing: 'bg-orange-50 text-orange-700 border-orange-200',
  operations: 'bg-cyan-50 text-cyan-700 border-cyan-200',
  hr: 'bg-pink-50 text-pink-700 border-pink-200',
  accounts: 'bg-sky-50 text-sky-700 border-sky-200',
  it: 'bg-slate-100 text-slate-800 border-slate-300',
  compliance: 'bg-purple-50 text-purple-700 border-purple-200',
};

const LEVEL_LABELS = {
  1: { label: 'L1 · Executive', color: 'bg-slate-100 text-slate-700' },
  2: { label: 'L2 · Specialist', color: 'bg-blue-50 text-blue-700' },
  3: { label: 'L3 · Lead / Manager', color: 'bg-amber-50 text-amber-700' },
  4: { label: 'L4 · Dept Head', color: 'bg-emerald-50 text-emerald-700' },
  5: { label: 'L5 · Executive Dir', color: 'bg-indigo-50 text-indigo-700' },
  6: { label: 'L6 · Owner / Board', color: 'bg-purple-50 text-purple-700' },
};

const DEFAULT_LEVEL_OPTIONS = [
  { level_code: 'L1', level_name: 'Associate / Executive', level_factor: 1.0 },
  { level_code: 'L2', level_name: 'Senior Executive / Specialist', level_factor: 1.25 },
  { level_code: 'L3', level_name: 'Lead / Manager / Dept Head', level_factor: 1.5 },
  { level_code: 'Not Eligible', level_name: 'Director / Owner', level_factor: 0.0 },
];

const defaultLevelForHierarchy = (h) => {
  const num = Number(h) || 1;
  if (num >= 5) return 'Not Eligible';
  if (num >= 3) return 'L3';
  if (num === 2) return 'L2';
  return 'L1';
};

const hierarchyFromGrowthLevel = (levelCode, levelOptions = DEFAULT_LEVEL_OPTIONS) => {
  const raw = String(levelCode || '').trim();
  const upper = raw.toUpperCase();
  if (upper === 'NOT ELIGIBLE' || upper === 'NOT_ELIGIBLE') return 6;
  if (upper.startsWith('L') && /^\d+$/.test(upper.slice(1))) {
    return Math.max(1, Math.min(6, Number(upper.slice(1))));
  }
  const idx = (levelOptions || []).findIndex(
    (lf) => String(lf.level_code || '').trim().toUpperCase() === upper
  );
  return idx >= 0 ? Math.min(5, idx + 1) : 1;
};

export default function RolesPage() {
  const [roles, setRoles] = useState([]);
  const [departments, setDepartments] = useState([]);
  const [levelOptions, setLevelOptions] = useState(DEFAULT_LEVEL_OPTIONS);
  const [permissionsGrouped, setPermissionsGrouped] = useState(null);
  const [selectedDept, setSelectedDept] = useState('all');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);

  // Create / Edit modal state
  const [roleDialog, setRoleDialog] = useState({ open: false, mode: 'create', roleKey: null, isSystem: false });
  const [submitting, setSubmitting] = useState(false);
  const [permSearch, setPermSearch] = useState('');
  const [form, setForm] = useState({
    name: '',
    department: 'it',
    hierarchy_level: '2',
    growth_pool_level: 'L2',
    description: '',
    copy_permissions_from: '__auto__',
    reports_to_roles: [],
    permissions: [],
    all_departments: false,
    requires_location: false,
  });

  // View role details modal state
  const [viewRole, setViewRole] = useState(null);
  const [viewLoading, setViewLoading] = useState(false);

  // Delete confirmation dialog state
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const token = localStorage.getItem('token');
  const authHeader = useMemo(() => ({ headers: { Authorization: `Bearer ${token}` } }), [token]);

  const loadData = async () => {
    setLoading(true);
    try {
      const [rRes, dRes, pRes] = await Promise.all([
        axios.get(`${API}/roles?hide_admin=false`, authHeader),
        axios.get(`${API}/departments`, authHeader),
        axios.get(`${API}/growth-pool/policy-config`, authHeader).catch(() => ({ data: null })),
      ]);
      setRoles((rRes.data || []).filter((r) => r.user_type !== 'client' && r.key !== 'client'));
      setDepartments(dRes.data || []);
      if (pRes.data?.level_factors?.length) {
        setLevelOptions(pRes.data.level_factors);
      }
    } catch (err) {
      console.error(err);
      toast.error('Failed to load roles');
    } finally {
      setLoading(false);
    }
  };

  const refreshLevelOptions = useCallback(async () => {
    try {
      const pRes = await axios.get(`${API}/growth-pool/policy-config`, authHeader);
      if (pRes.data?.level_factors?.length) {
        setLevelOptions(pRes.data.level_factors);
      }
    } catch (_) {}
  }, [authHeader]);

  useEffect(() => {
    loadData();
    const onLevelsUpdated = () => refreshLevelOptions();
    window.addEventListener('growth_pool_levels_updated', onLevelsUpdated);
    return () => window.removeEventListener('growth_pool_levels_updated', onLevelsUpdated);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const ensurePermissionsLoaded = async () => {
    if (permissionsGrouped) return permissionsGrouped;
    try {
      const res = await axios.get(`${API}/permissions?grouped=true`, authHeader);
      const grouped = res.data?.grouped || {};
      setPermissionsGrouped(grouped);
      return grouped;
    } catch (err) {
      console.error('Failed to load permissions catalog:', err);
      return {};
    }
  };

  const openCreateModal = () => {
    refreshLevelOptions();
    const defaultDept = selectedDept !== 'all' ? selectedDept : (departments[0]?.key || 'it');
    setForm({
      name: '',
      department: defaultDept,
      hierarchy_level: '1',
      growth_pool_level: 'L1',
      description: '',
      copy_permissions_from: '__auto__',
      reports_to_roles: [],
      permissions: [],
      all_departments: defaultDept === '__none__',
      requires_location: false,
    });
    setPermSearch('');
    setRoleDialog({ open: true, mode: 'create', roleKey: null, isSystem: false });
  };

  const openEditModal = async (role) => {
    refreshLevelOptions();
    setPermSearch('');
    setForm({
      name: role.name || '',
      department: role.department || '__none__',
      hierarchy_level: String(role.hierarchy_level ?? 1),
      growth_pool_level: role.growth_pool_level || defaultLevelForHierarchy(role.hierarchy_level),
      description: role.description || '',
      copy_permissions_from: '__auto__',
      reports_to_roles: Array.isArray(role.reports_to_roles) ? [...role.reports_to_roles] : [],
      permissions: Array.isArray(role.permissions) ? [...role.permissions] : [],
      all_departments: Boolean(role.all_departments),
      requires_location: Boolean(role.requires_location),
    });
    setRoleDialog({
      open: true,
      mode: 'edit',
      roleKey: role.key,
      isSystem: Boolean(role.is_system || role.key === 'admin_owner'),
    });
    await ensurePermissionsLoaded();
  };

  const openViewModal = async (role) => {
    setViewRole({ ...role });
    setViewLoading(true);
    try {
      const res = await axios.get(`${API}/roles/${encodeURIComponent(role.key)}`, authHeader);
      setViewRole(res.data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to load role details');
    } finally {
      setViewLoading(false);
    }
  };

  const toggleReportToRole = (roleKey) => {
    setForm((prev) => {
      const exists = prev.reports_to_roles.includes(roleKey);
      return {
        ...prev,
        reports_to_roles: exists
          ? prev.reports_to_roles.filter((k) => k !== roleKey)
          : [...prev.reports_to_roles, roleKey],
      };
    });
  };

  const togglePermission = (permKey) => {
    setForm((prev) => {
      const exists = prev.permissions.includes(permKey);
      return {
        ...prev,
        permissions: exists
          ? prev.permissions.filter((k) => k !== permKey)
          : [...prev.permissions, permKey],
      };
    });
  };

  const toggleCategoryPermissions = (catPerms) => {
    const keys = catPerms.map((p) => p.key);
    const allSelected = keys.every((k) => form.permissions.includes(k));
    setForm((prev) => ({
      ...prev,
      permissions: allSelected
        ? prev.permissions.filter((k) => !keys.includes(k))
        : Array.from(new Set([...prev.permissions, ...keys])),
    }));
  };

  const handleSaveRole = async (e) => {
    e.preventDefault();
    if (!form.name.trim() || form.name.trim().length < 2) {
      toast.error('Role name must be at least 2 characters');
      return;
    }
    setSubmitting(true);
    try {
      if (roleDialog.mode === 'create') {
        const gpLevel = form.growth_pool_level || 'L1';
        const payload = {
          name: form.name.trim(),
          department: form.department === '__none__' ? null : form.department,
          hierarchy_level: hierarchyFromGrowthLevel(gpLevel, levelOptions),
          growth_pool_level: gpLevel,
          description: form.description.trim() || undefined,
          copy_permissions_from: form.copy_permissions_from !== '__auto__' ? form.copy_permissions_from : undefined,
          reports_to_roles: form.reports_to_roles.length > 0 ? form.reports_to_roles : undefined,
          all_departments: Boolean(form.all_departments),
          requires_location: Boolean(form.requires_location),
        };
        const res = await axios.post(`${API}/roles`, payload, authHeader);
        const createdName = res.data?.role?.name || form.name.trim();
        toast.success(`Role '${createdName}' created successfully!`);
      } else {
        const isOwner = roleDialog.roleKey === 'admin_owner';
        const gpLevel = form.growth_pool_level || 'L1';
        const payload = {
          name: form.name.trim(),
          department: isOwner ? undefined : (form.department === '__none__' ? '__none__' : form.department),
          hierarchy_level: isOwner ? Number(form.hierarchy_level) || 6 : hierarchyFromGrowthLevel(gpLevel, levelOptions),
          growth_pool_level: gpLevel,
          description: form.description.trim(),
          reports_to_roles: isOwner ? undefined : form.reports_to_roles,
          permissions: isOwner ? undefined : form.permissions,
          all_departments: isOwner ? undefined : Boolean(form.all_departments),
          requires_location: isOwner ? undefined : Boolean(form.requires_location),
        };
        const res = await axios.patch(`${API}/roles/${encodeURIComponent(roleDialog.roleKey)}`, payload, authHeader);
        toast.success(res.data?.message || `Role '${form.name.trim()}' updated!`);
      }
      setRoleDialog({ open: false, mode: 'create', roleKey: null, isSystem: false });
      await loadData();
    } catch (err) {
      toast.error(err?.response?.data?.detail || `Failed to ${roleDialog.mode === 'create' ? 'create' : 'update'} role`);
    } finally {
      setSubmitting(false);
    }
  };

  const handleDeleteRole = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      const res = await axios.delete(`${API}/roles/${encodeURIComponent(deleteTarget.key)}`, authHeader);
      toast.success(res.data?.message || `Role '${deleteTarget.name}' deleted`);
      setDeleteTarget(null);
      if (viewRole?.key === deleteTarget.key) {
        setViewRole(null);
      }
      await loadData();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to delete role');
    } finally {
      setDeleting(false);
    }
  };

  const filteredRoles = useMemo(() => {
    return roles.filter((r) => {
      const matchDept =
        selectedDept === 'all' ||
        (selectedDept === '__none__' ? !r.department : r.department === selectedDept);
      const q = search.trim().toLowerCase();
      const matchSearch = !q ||
        r.name?.toLowerCase().includes(q) ||
        r.key?.toLowerCase().includes(q) ||
        r.description?.toLowerCase().includes(q);
      return matchDept && matchSearch;
    });
  }, [roles, selectedDept, search]);

  const filteredPermissionCategories = useMemo(() => {
    if (!permissionsGrouped) return [];
    const q = permSearch.trim().toLowerCase();
    return Object.entries(permissionsGrouped)
      .map(([cat, list]) => [
        cat,
        q
          ? list.filter((p) =>
              p.key?.toLowerCase().includes(q) ||
              p.display_name?.toLowerCase().includes(q) ||
              cat.toLowerCase().includes(q)
            )
          : list,
      ])
      .filter(([, list]) => list.length > 0);
  }, [permissionsGrouped, permSearch]);

  const availableManagerRoles = useMemo(() => {
    return roles.filter((r) => r.key !== roleDialog.roleKey);
  }, [roles, roleDialog.roleKey]);

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-6" data-testid="roles-page">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
            <Shield className="h-6 w-6 text-teal-700" />
            Roles &amp; Permissions
          </h1>
          <p className="text-sm text-slate-500 mt-1">
            Create, view, edit, and manage company job roles, hierarchy levels, reporting lines, and permissions.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            onClick={openCreateModal}
            className="bg-teal-700 hover:bg-teal-800 text-white shadow-sm flex items-center gap-2"
            data-testid="sidebar-add-role-btn"
          >
            <Plus className="h-4 w-4" /> Add Role
          </Button>
        </div>
      </div>

      {/* Filter Toolbar */}
      <Card className="p-4 bg-white border-slate-200">
        <div className="flex flex-col sm:flex-row gap-3 items-center justify-between">
          {/* Department Filter Tabs */}
          <div className="flex items-center gap-1.5 flex-wrap w-full sm:w-auto">
            <button
              onClick={() => setSelectedDept('all')}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                selectedDept === 'all'
                  ? 'bg-teal-700 text-white shadow-sm'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              All Departments ({roles.length})
            </button>
            <button
              onClick={() => setSelectedDept('__none__')}
              className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                selectedDept === '__none__'
                  ? 'bg-teal-700 text-white shadow-sm'
                  : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
              }`}
            >
              No Dept / Cross-Dept ({roles.filter((r) => !r.department).length})
            </button>
            {departments.map((d) => {
              const count = roles.filter((r) => r.department === d.key).length;
              return (
                <button
                  key={d.key}
                  onClick={() => setSelectedDept(d.key)}
                  className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                    selectedDept === d.key
                      ? 'bg-teal-700 text-white shadow-sm'
                      : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                  }`}
                >
                  {d.name} ({count})
                </button>
              );
            })}
          </div>

          {/* Search Box */}
          <div className="relative w-full sm:w-64">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-slate-400" />
            <Input
              type="text"
              placeholder="Search roles..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-8 text-xs h-8"
              data-testid="search-roles-input"
            />
          </div>
        </div>
      </Card>

      {/* Roles Grid */}
      {loading ? (
        <div className="p-12 text-center text-slate-400">Loading roles...</div>
      ) : filteredRoles.length === 0 ? (
        <Card className="p-12 text-center text-slate-400">
          <p className="text-sm font-medium">No roles found matching your filter</p>
        </Card>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredRoles.map((role) => {
            const levelInfo = LEVEL_LABELS[role.hierarchy_level] || { label: `L${role.hierarchy_level}`, color: 'bg-slate-100 text-slate-700' };
            const deptClass = DEPT_BADGES[role.department] || 'bg-violet-50 text-violet-700 border-violet-200';
            const deptName = role.department
              ? (departments.find((d) => d.key === role.department)?.name || role.department)
              : (role.all_departments ? 'All Departments (Cross-Dept)' : 'No Department');
            const isProtected = role.key === 'admin_owner';

            return (
              <Card
                key={role.key}
                className="p-5 border-slate-200 hover:shadow-md transition-shadow flex flex-col justify-between bg-white"
                data-testid={`role-card-${role.key}`}
              >
                <div>
                  <div className="flex items-start justify-between gap-2 mb-2">
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <h3 className="font-semibold text-slate-900 text-base truncate">{role.name}</h3>
                        {isProtected && (
                          <Lock className="h-3.5 w-3.5 text-slate-400 shrink-0" title="System-protected role" />
                        )}
                      </div>
                      <p className="font-mono text-[11px] text-slate-400 truncate">{role.key}</p>
                    </div>
                    <Badge variant="outline" className={`text-xs px-2 py-0.5 capitalize border shrink-0 ${deptClass}`}>
                      {deptName}
                    </Badge>
                  </div>

                  <p className="text-xs text-slate-600 line-clamp-2 mt-2 mb-3">
                    {role.description || 'Standard departmental authorization profile.'}
                  </p>
                </div>

                <div className="pt-3 border-t border-slate-100 space-y-2 text-xs">
                  {(() => {
                    const gpCode = role.growth_pool_level || defaultLevelForHierarchy(role.hierarchy_level);
                    const gpMeta = levelOptions.find((lf) => String(lf.level_code || '').toLowerCase() === String(gpCode || '').toLowerCase());
                    const gpFactorText = gpMeta
                      ? (Number(gpMeta.level_factor) === 0 || gpMeta.is_eligible === false ? 'Not Eligible' : `${Number(gpMeta.level_factor).toFixed(2)}x`)
                      : '';
                    return (
                      <div className="flex items-center justify-between text-slate-500">
                        <span>Level (Growth Pool)</span>
                        <span className={`px-2 py-0.5 rounded font-semibold font-mono text-[11px] ${gpCode === 'Not Eligible' ? 'bg-rose-50 text-rose-700' : levelInfo.color}`}>
                          {gpCode}{gpFactorText ? ` · ${gpFactorText}` : ''}
                        </span>
                      </div>
                    );
                  })()}

                  <div className="flex items-center justify-between text-slate-500">
                    <span>Reports To</span>
                    <span className="font-medium text-slate-700 truncate max-w-[160px]" title={(role.reports_to_roles || []).join(', ')}>
                      {role.reports_to_roles && role.reports_to_roles.length > 0
                        ? role.reports_to_roles.join(', ')
                        : 'Top Level / Direct'}
                    </span>
                  </div>

                  <div className="flex items-center justify-between text-slate-500">
                    <span>Permissions</span>
                    <button
                      type="button"
                      onClick={() => openViewModal(role)}
                      className="text-teal-700 hover:underline font-semibold"
                    >
                      {role.permissions ? (role.permissions.includes('*') ? 'Full System (*)' : `${role.permissions.length} items`) : '0 items'}
                    </button>
                  </div>

                  {/* CRUD Action Bar */}
                  <div className="pt-2.5 mt-2 border-t border-slate-100 flex items-center justify-between gap-2">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => openViewModal(role)}
                      className="h-7 px-2 text-xs text-slate-600 hover:text-teal-700"
                      data-testid={`view-role-${role.key}`}
                    >
                      <Eye className="h-3.5 w-3.5 mr-1" /> View
                    </Button>
                    <div className="flex items-center gap-1">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => openEditModal(role)}
                        className="h-7 px-2.5 text-xs"
                        data-testid={`edit-role-${role.key}`}
                      >
                        <Pencil className="h-3 w-3 mr-1" /> Edit
                      </Button>
                      {!isProtected ? (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => setDeleteTarget(role)}
                          className="h-7 px-2 text-xs text-rose-600 border-rose-200 hover:bg-rose-50 hover:text-rose-700"
                          data-testid={`delete-role-${role.key}`}
                          title="Delete custom role"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      ) : (
                        <span
                          className="inline-flex items-center px-2 h-7 rounded border border-slate-200 bg-slate-50 text-[11px] text-slate-400"
                          title="Built-in system roles can be edited but cannot be deleted"
                        >
                          System
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {/* Create / Edit Role Modal */}
      <Dialog open={roleDialog.open} onOpenChange={(open) => !open && setRoleDialog({ open: false, mode: 'create', roleKey: null, isSystem: false })}>
        <DialogContent className="sm:max-w-2xl max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Shield className="h-5 w-5 text-teal-700" />
              {roleDialog.mode === 'create' ? 'Add New Role' : `Edit Role: ${form.name || roleDialog.roleKey}`}
            </DialogTitle>
          </DialogHeader>

          <form onSubmit={handleSaveRole} className="space-y-4 py-2">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <Label>Role Name *</Label>
                <Input
                  placeholder="e.g. QA Automation Engineer, Cloud Architect"
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  required
                  data-testid="role-form-name"
                />
              </div>

              <div>
                <Label>Department</Label>
                <Select
                  value={form.department}
                  onValueChange={(v) => setForm((prev) => ({
                    ...prev,
                    department: v,
                    all_departments: v === '__none__' ? true : prev.all_departments,
                  }))}
                  disabled={roleDialog.roleKey === 'admin_owner'}
                >
                  <SelectTrigger data-testid="role-form-dept"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="__none__">No Department (Cross-Dept / Executive)</SelectItem>
                    {departments.map((d) => (
                      <SelectItem key={d.key} value={d.key}>{d.name}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div>
                <Label>Level (Growth Pool) *</Label>
                <Select
                  value={form.growth_pool_level}
                  onValueChange={(v) => setForm((prev) => ({
                    ...prev,
                    growth_pool_level: v,
                    hierarchy_level: String(hierarchyFromGrowthLevel(v, levelOptions)),
                  }))}
                  disabled={roleDialog.roleKey === 'admin_owner'}
                >
                  <SelectTrigger data-testid="role-form-growth-level"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {levelOptions.map((lf) => (
                      <SelectItem key={lf.level_code} value={lf.level_code}>
                        {lf.level_code}{lf.level_name ? ` · ${lf.level_name}` : ''} ({Number(lf.level_factor) === 0 || lf.is_eligible === false ? 'Not Eligible' : `${Number(lf.level_factor).toFixed(2)}x`})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              <div>
                <Label>Description</Label>
                <Input
                  placeholder="Key responsibilities and access scope"
                  value={form.description}
                  onChange={(e) => setForm({ ...form, description: e.target.value })}
                  data-testid="role-form-description"
                />
              </div>
            </div>

            {roleDialog.roleKey !== 'admin_owner' && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3 rounded-lg bg-slate-50 border border-slate-200">
                <label className="flex items-start gap-2 cursor-pointer text-xs">
                  <input
                    type="checkbox"
                    checked={Boolean(form.all_departments)}
                    onChange={(e) => setForm({ ...form, all_departments: e.target.checked })}
                    className="mt-0.5 rounded border-slate-300 text-teal-700"
                    data-testid="role-form-all-depts"
                  />
                  <span>
                    <strong className="block text-slate-800">All-Department Access</strong>
                    <span className="text-slate-500">Grants cross-department permissions & capability packs (e.g. Branch Manager, VP).</span>
                  </span>
                </label>
                <label className="flex items-start gap-2 cursor-pointer text-xs">
                  <input
                    type="checkbox"
                    checked={Boolean(form.requires_location)}
                    onChange={(e) => setForm({ ...form, requires_location: e.target.checked })}
                    className="mt-0.5 rounded border-slate-300 text-teal-700"
                    data-testid="role-form-requires-location"
                  />
                  <span>
                    <strong className="block text-slate-800">Requires Branch / Location</strong>
                    <span className="text-slate-500">Requires Work/Branch Location when onboarding (e.g. Branch Manager).</span>
                  </span>
                </label>
              </div>
            )}

            {roleDialog.mode === 'create' && (
              <div>
                <Label>Copy Base Permissions From (Optional)</Label>
                <Select value={form.copy_permissions_from} onValueChange={(v) => setForm({ ...form, copy_permissions_from: v })}>
                  <SelectTrigger data-testid="role-form-copy-from"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="__auto__">
                      {form.all_departments ? 'Auto-grant all-department permissions' : 'Auto-inherit nearest role in department'}
                    </SelectItem>
                    {roles.filter((r) => r.key !== 'admin_owner').map((r) => (
                      <SelectItem key={r.key} value={r.key}>
                        {r.name} ({r.department || 'Cross-Dept'})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}

            {roleDialog.roleKey !== 'admin_owner' && (
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <Label>Reports To Roles</Label>
                  <span className="text-[11px] text-slate-400">
                    {roleDialog.mode === 'create' && form.reports_to_roles.length === 0
                      ? 'Auto-assigns higher-level roles in dept if left empty'
                      : `${form.reports_to_roles.length} selected`}
                  </span>
                </div>
                <div className="flex flex-wrap gap-1.5 p-2.5 rounded-lg border border-slate-200 bg-slate-50/70 max-h-36 overflow-y-auto">
                  {availableManagerRoles.map((mr) => {
                    const active = form.reports_to_roles.includes(mr.key);
                    return (
                      <button
                        key={mr.key}
                        type="button"
                        onClick={() => toggleReportToRole(mr.key)}
                        className={`px-2 py-1 rounded text-[11px] font-medium border transition-colors flex items-center gap-1 ${
                          active
                            ? 'bg-teal-700 text-white border-teal-700'
                            : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-100'
                        }`}
                      >
                        {active && <Check className="h-3 w-3" />}
                        {mr.name} <span className="opacity-70">({mr.department})</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {roleDialog.mode === 'edit' && (
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <Label>Permissions ({form.permissions.includes('*') ? 'Full System (*)' : `${form.permissions.length} selected`})</Label>
                  {roleDialog.roleKey !== 'admin_owner' && (
                    <div className="relative w-52">
                      <Search className="absolute left-2 top-1/2 -translate-y-1/2 h-3 w-3 text-slate-400" />
                      <Input
                        type="text"
                        placeholder="Filter permissions..."
                        value={permSearch}
                        onChange={(e) => setPermSearch(e.target.value)}
                        className="pl-7 h-7 text-xs"
                      />
                    </div>
                  )}
                </div>

                {roleDialog.roleKey === 'admin_owner' ? (
                  <div className="p-3 rounded-lg bg-purple-50 border border-purple-200 text-xs text-purple-800 flex items-center gap-2">
                    <Lock className="h-4 w-4 shrink-0" />
                    Admin Owner holds wildcard full system access (`*`) and cannot be restricted.
                  </div>
                ) : !permissionsGrouped ? (
                  <div className="p-4 text-xs text-slate-400 border rounded-lg">Loading permissions catalog...</div>
                ) : (
                  <div className="border border-slate-200 rounded-lg max-h-60 overflow-y-auto divide-y divide-slate-100">
                    {filteredPermissionCategories.map(([cat, list]) => {
                      const selectedInCat = list.filter((p) => form.permissions.includes(p.key)).length;
                      const allInCat = selectedInCat === list.length && list.length > 0;
                      return (
                        <div key={cat} className="p-2.5 space-y-1.5">
                          <div className="flex items-center justify-between">
                            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-600">
                              {cat.replace(/_/g, ' ')} ({selectedInCat}/{list.length})
                            </span>
                            <button
                              type="button"
                              onClick={() => toggleCategoryPermissions(list)}
                              className="text-[11px] font-medium text-teal-700 hover:underline"
                            >
                              {allInCat ? 'Clear category' : 'Select all'}
                            </button>
                          </div>
                          <div className="flex flex-wrap gap-1.5">
                            {list.map((p) => {
                              const checked = form.permissions.includes(p.key);
                              return (
                                <button
                                  key={p.key}
                                  type="button"
                                  onClick={() => togglePermission(p.key)}
                                  className={`px-2 py-0.5 rounded text-[11px] border transition-colors ${
                                    checked
                                      ? 'bg-teal-50 text-teal-800 border-teal-300 font-medium'
                                      : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
                                  }`}
                                  title={p.key}
                                >
                                  {p.display_name || p.key}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            <DialogFooter className="mt-4 flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setRoleDialog({ open: false, mode: 'create', roleKey: null, isSystem: false })}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={submitting} className="bg-teal-700 hover:bg-teal-800 text-white" data-testid="save-role-btn">
                {submitting
                  ? (roleDialog.mode === 'create' ? 'Creating...' : 'Saving...')
                  : (roleDialog.mode === 'create' ? 'Create Role' : 'Save Changes')}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* View Role Details Modal */}
      <Dialog open={Boolean(viewRole)} onOpenChange={(open) => !open && setViewRole(null)}>
        <DialogContent className="sm:max-w-2xl max-h-[90vh] overflow-y-auto">
          {viewRole && (
            <>
              <DialogHeader>
                <DialogTitle className="flex items-center justify-between gap-2 pr-6">
                  <span className="flex items-center gap-2">
                    <Shield className="h-5 w-5 text-teal-700" />
                    {viewRole.name}
                  </span>
                  <Badge variant="outline" className="font-mono text-xs">{viewRole.key}</Badge>
                </DialogTitle>
              </DialogHeader>

              <div className="space-y-4 text-sm">
                <p className="text-slate-600 text-xs">{viewRole.description || 'Standard departmental authorization profile.'}</p>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                  <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                    <p className="text-slate-400 text-[11px]">Department</p>
                    <p className="font-semibold text-slate-800 capitalize mt-0.5">{viewRole.department || '—'}</p>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                    <p className="text-slate-400 text-[11px]">Level (Growth Pool)</p>
                    <p className="font-semibold text-slate-800 mt-0.5 font-mono">
                      {viewRole.growth_pool_level || defaultLevelForHierarchy(viewRole.hierarchy_level)}
                    </p>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                    <p className="text-slate-400 text-[11px]">Active Staff</p>
                    <p className="font-semibold text-slate-800 mt-0.5 flex items-center gap-1">
                      <Users className="h-3.5 w-3.5 text-teal-700" />
                      {viewLoading ? '...' : (viewRole.user_count ?? 0)}
                    </p>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200">
                    <p className="text-slate-400 text-[11px]">UI Modules</p>
                    <p className="font-semibold text-slate-800 mt-0.5 flex items-center gap-1">
                      <Layers className="h-3.5 w-3.5 text-teal-700" />
                      {viewRole.total_ui_modules ?? (viewRole.ui_modules?.length || 0)}
                    </p>
                  </div>
                </div>

                <div>
                  <p className="text-xs font-semibold text-slate-700 mb-1.5">Reports To</p>
                  <div className="flex flex-wrap gap-1.5">
                    {viewRole.reports_to_roles?.length ? (
                      viewRole.reports_to_roles.map((rk) => (
                        <Badge key={rk} variant="secondary" className="text-xs font-mono">{rk}</Badge>
                      ))
                    ) : (
                      <span className="text-xs text-slate-400 italic">Top Level / Direct</span>
                    )}
                  </div>
                </div>

                <div>
                  <p className="text-xs font-semibold text-slate-700 mb-1.5">
                    Permissions ({viewRole.permissions?.includes('*') ? 'Full System (*)' : (viewRole.total_permissions ?? viewRole.permissions?.length ?? 0)})
                  </p>
                  {viewLoading ? (
                    <div className="p-4 text-xs text-slate-400">Loading permissions...</div>
                  ) : viewRole.permissions_grouped ? (
                    <div className="border border-slate-200 rounded-lg divide-y divide-slate-100 max-h-64 overflow-y-auto">
                      {Object.entries(viewRole.permissions_grouped).map(([cat, list]) => (
                        <div key={cat} className="p-2.5">
                          <p className="text-[11px] font-bold uppercase text-slate-500 mb-1.5">{cat.replace(/_/g, ' ')}</p>
                          <div className="flex flex-wrap gap-1">
                            {list.map((p) => (
                              <Badge key={p.key} variant="outline" className="text-[11px] bg-teal-50/50 text-teal-800 border-teal-200">
                                {p.display_name || p.key}
                              </Badge>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="flex flex-wrap gap-1">
                      {(viewRole.permissions || []).map((pk) => (
                        <Badge key={pk} variant="outline" className="text-[11px] font-mono">{pk}</Badge>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              <DialogFooter className="mt-4 flex justify-between gap-2">
                {!viewRole.is_system && viewRole.key !== 'admin_owner' ? (
                  <Button
                    type="button"
                    variant="outline"
                    className="text-rose-600 border-rose-200 hover:bg-rose-50"
                    onClick={() => {
                      const target = viewRole;
                      setViewRole(null);
                      setDeleteTarget(target);
                    }}
                  >
                    <Trash2 className="h-3.5 w-3.5 mr-1" /> Delete Role
                  </Button>
                ) : <div />}
                <div className="flex gap-2">
                  <Button type="button" variant="outline" onClick={() => setViewRole(null)}>Close</Button>
                  <Button
                    type="button"
                    className="bg-teal-700 hover:bg-teal-800 text-white"
                    onClick={() => {
                      const target = viewRole;
                      setViewRole(null);
                      openEditModal(target);
                    }}
                  >
                    <Pencil className="h-3.5 w-3.5 mr-1" /> Edit Role
                  </Button>
                </div>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>

      {/* Delete Role Confirmation Dialog */}
      <Dialog open={Boolean(deleteTarget)} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-rose-700">
              <Trash2 className="h-5 w-5" /> Delete Role
            </DialogTitle>
          </DialogHeader>
          {deleteTarget && (
            <div className="space-y-2 text-sm text-slate-600">
              <p>
                Are you sure you want to delete the custom role <strong>{deleteTarget.name}</strong> (<span className="font-mono text-xs">{deleteTarget.key}</span>)?
              </p>
              <p className="text-xs text-slate-500">
                Roles with active employees currently assigned cannot be deleted until those employees are reassigned.
              </p>
            </div>
          )}
          <DialogFooter className="mt-4 flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setDeleteTarget(null)} disabled={deleting}>
              Cancel
            </Button>
            <Button
              type="button"
              onClick={handleDeleteRole}
              disabled={deleting}
              className="bg-rose-600 hover:bg-rose-700 text-white"
              data-testid="confirm-delete-role-btn"
            >
              {deleting ? 'Deleting...' : 'Delete Role'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
