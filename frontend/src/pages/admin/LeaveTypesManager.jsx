import { useState, useEffect } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Switch } from '@/components/ui/switch';
import { toast } from 'sonner';
import { Plus, X, History, Pencil, Trash2, EyeOff, Eye, AlertTriangle, Sparkles, Zap, Calendar, Clock, CheckCircle2 } from 'lucide-react';
import HRSettingsLayout from '@/components/hr/HRSettingsLayout';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

export const PRESET_COLORS = [
  { name: 'Blue',    hex: '#3b82f6' },
  { name: 'Red',     hex: '#ef4444' },
  { name: 'Green',   hex: '#10b981' },
  { name: 'Yellow',  hex: '#eab308' },
  { name: 'Purple',  hex: '#a855f7' },
  { name: 'Pink',    hex: '#ec4899' },
  { name: 'Cyan',    hex: '#06b6d4' },
  { name: 'Orange',  hex: '#f97316' },
  { name: 'Indigo',  hex: '#6366f1' },
  { name: 'Teal',    hex: '#14b8a6' },
  { name: 'Rose',    hex: '#f43f5e' },
  { name: 'Gray',    hex: '#737373' },
];

export function getLeaveDayFactorBadge(key) {
  switch (key) {
    case 'casual_leave':
      return { text: '+1.0 Day Factor (1d/mo cap)', color: 'bg-blue-50 text-blue-700 border-blue-200' };
    case 'sick_leave':
      return { text: '+1.0 Day Factor (Proof > 2d)', color: 'bg-rose-50 text-rose-700 border-rose-200' };
    case 'earned_leave':
      return { text: '+1.0 Day Factor (1d / 20d work)', color: 'bg-emerald-50 text-emerald-700 border-emerald-200' };
    case 'comp_off':
      return { text: '+1.0 Day Factor (Compensatory)', color: 'bg-purple-50 text-purple-700 border-purple-200' };
    case 'lwp':
      return { text: '-1.0 Day Cut (Unpaid Absence)', color: 'bg-slate-100 text-slate-700 border-slate-300' };
    case 'maternity_leave':
      return { text: '+1.0 Day Factor (Statutory Right)', color: 'bg-pink-50 text-pink-700 border-pink-200' };
    case 'paternity_leave':
      return { text: '+1.0 Day Factor (Statutory Right)', color: 'bg-cyan-50 text-cyan-700 border-cyan-200' };
    case 'posh_legal':
      return { text: '+1.0 Day Factor (Legal Right Protection)', color: 'bg-indigo-50 text-indigo-700 border-indigo-200' };
    case 'bereavement_leave':
      return { text: '+1.0 Day Factor (Compassionate)', color: 'bg-slate-100 text-slate-700 border-slate-300' };
    case 'marriage_leave':
      return { text: '+1.0 Day Factor (15d notice)', color: 'bg-amber-50 text-amber-700 border-amber-200' };
    default:
      return { text: '+1.0 Day Factor (Paid Leave)', color: 'bg-emerald-50 text-emerald-700 border-emerald-200' };
  }
}

export default function LeaveTypesManager() {
  const [types, setTypes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [editItem, setEditItem] = useState(null);
  const [deleteItem, setDeleteItem] = useState(null);
  const [deactivateItem, setDeactivateItem] = useState(null);
  const [auditLog, setAuditLog] = useState([]);
  const [showAudit, setShowAudit] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const [r1, r2] = await Promise.all([
        axios.get(`${API}/hr/leave-types`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/hr/audit-log?limit=30`, { headers: { Authorization: `Bearer ${token}` } }),
      ]);
      setTypes(r1.data || []);
      setAuditLog((r2.data || []).filter((a) => a.scope?.startsWith('leave_type')));
    } catch (e) {
      toast.error('Failed to load leave types');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, []);

  const handleToggleActive = async (lt, next) => {
    try {
      const token = localStorage.getItem('token');
      if (next) {
        await axios.post(`${API}/hr/leave-types/${lt.key}/activate`, {}, { headers: { Authorization: `Bearer ${token}` } });
        toast.success(`${lt.name} reactivated`);
        load();
      } else {
        setDeactivateItem(lt);
      }
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed');
    }
  };

  return (
    <HRSettingsLayout
      title="Leave Types & Policies"
      subtitle="Configure annual quotas, monthly caps, colors, and rules per leave type"
      breadcrumb="Leave Types & Policies"
    >
      <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
        <div className="flex items-center gap-2">
          <Badge variant="outline" className="text-xs">{types.filter((t) => t.is_active && !t.soft_deleted).length} active</Badge>
          <Badge variant="outline" className="text-xs text-slate-500">{types.filter((t) => !t.is_active && !t.soft_deleted).length} inactive</Badge>
          {types.some((t) => t.soft_deleted) && (
            <Badge variant="outline" className="text-xs text-rose-500">{types.filter((t) => t.soft_deleted).length} deleted</Badge>
          )}
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => setShowAudit(!showAudit)} data-testid="toggle-audit">
            <History className="h-3.5 w-3.5 mr-1.5" /> Audit Log
          </Button>
          <Button size="sm" onClick={() => setShowCreate(true)} className="bg-leamss-teal-600 hover:bg-leamss-teal-700" data-testid="add-leave-type-btn">
            <Plus className="h-3.5 w-3.5 mr-1.5" /> Add Custom Type
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {loading ? (
          <p className="text-slate-500 text-sm">Loading...</p>
        ) : (
          types.map((lt) => (
            <LeaveTypeCard
              key={lt.key}
              lt={lt}
              onEdit={() => setEditItem(lt)}
              onDelete={() => setDeleteItem(lt)}
              onToggleActive={(v) => handleToggleActive(lt, v)}
            />
          ))
        )}
      </div>

      {showAudit && (
        <Card className="mt-5 p-4" data-testid="audit-panel">
          <div className="flex items-center justify-between mb-3">
            <h3 className="text-sm font-bold text-slate-800">Recent Policy Changes</h3>
            <Button size="sm" variant="ghost" onClick={() => setShowAudit(false)}><X className="h-4 w-4" /></Button>
          </div>
          {auditLog.length === 0 ? (
            <p className="text-xs text-slate-500 italic">No recent changes</p>
          ) : (
            <div className="space-y-1.5 max-h-96 overflow-y-auto">
              {auditLog.map((a) => (
                <div key={a.id} className="text-xs p-2 bg-slate-50 rounded">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <Badge className="text-[10px]">{a.action}</Badge>
                    <span className="font-mono text-slate-700">{a.scope}</span>
                    <span className="text-slate-500">by {a.actor_name}</span>
                    <span className="text-[10px] text-slate-400 ml-auto">{new Date(a.created_at).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' })}</span>
                  </div>
                  {(Object.keys(a.before || {}).length > 0 || Object.keys(a.after || {}).length > 0) && (
                    <div className="mt-1 text-[11px]">
                      {Object.keys(a.before || {}).map((k) => {
                        const isColor = k === 'color';
                        return (
                          <div key={k} className="text-slate-600 flex items-center gap-1">
                            <strong>{k}:</strong>
                            {isColor ? (
                              <><span className="inline-block w-3 h-3 rounded border" style={{ background: a.before[k] }} /> {a.before[k]}</>
                            ) : (
                              <span>{JSON.stringify(a.before[k])}</span>
                            )}
                            <span className="text-slate-400">→</span>
                            {isColor ? (
                              <><span className="inline-block w-3 h-3 rounded border" style={{ background: a.after[k] }} /> {a.after[k]}</>
                            ) : (
                              <strong>{JSON.stringify(a.after[k])}</strong>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                  {a.note && <p className="text-[10px] text-slate-500 italic mt-1">"{a.note}"</p>}
                </div>
              ))}
            </div>
          )}
        </Card>
      )}

      {showCreate && (
        <EditCreateModal mode="create" onClose={() => setShowCreate(false)} onSuccess={() => { setShowCreate(false); load(); }} />
      )}
      {editItem && (
        <EditCreateModal mode="edit" item={editItem} onClose={() => setEditItem(null)} onSuccess={() => { setEditItem(null); load(); }} />
      )}
      {deleteItem && (
        <DeleteModal item={deleteItem} onClose={() => setDeleteItem(null)} onSuccess={() => { setDeleteItem(null); load(); }} />
      )}
      {deactivateItem && (
        <DeactivateModal item={deactivateItem} onClose={() => setDeactivateItem(null)} onSuccess={() => { setDeactivateItem(null); load(); }} />
      )}
    </HRSettingsLayout>
  );
}


export function LeaveTypeCard({ lt, onEdit, onDelete, onToggleActive }) {
  const stats = lt.stats || {};
  const isInactive = !lt.is_active;
  const isDeleted = lt.soft_deleted;

  return (
    <Card
      className={`overflow-hidden border-t-4 transition-opacity ${isInactive ? 'opacity-60' : ''}`}
      style={{ borderTopColor: lt.color || '#6b7280' }}
      data-testid={`leave-type-${lt.key}`}
    >
      <div className="p-4">
        {/* Top action bar */}
        <div className="flex items-start justify-between mb-3">
          <div className="flex-1">
            <h3 className={`text-sm font-bold flex items-center gap-2 ${isInactive ? 'line-through text-slate-500' : 'text-slate-900'}`}>
              {lt.name}
              <Badge className="text-[10px]" style={{ background: `${lt.color}22`, color: lt.color }}>{lt.short_code}</Badge>
              {lt.is_system && <Badge variant="outline" className="text-[10px]">System</Badge>}
              {isDeleted && <Badge className="text-[10px] bg-rose-100 text-rose-800">Deleted</Badge>}
            </h3>
            <p className="text-[10px] text-slate-400 uppercase tracking-wide mt-0.5 font-mono">{lt.key}</p>
            {lt.description && <p className="text-[11px] text-slate-600 mt-1">{lt.description}</p>}
            <div className="mt-1.5 flex items-center gap-1.5 flex-wrap">
              <span className={`inline-block px-1.5 py-0.5 rounded text-[10px] font-semibold border ${getLeaveDayFactorBadge(lt.key).color}`}>
                {getLeaveDayFactorBadge(lt.key).text}
              </span>
              {lt.auto_credit_enabled && (
                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold bg-indigo-50 text-indigo-700 border border-indigo-200">
                  <Zap className="h-2.5 w-2.5 text-indigo-600" />
                  Auto: {lt.credit_frequency ? lt.credit_frequency.charAt(0).toUpperCase() + lt.credit_frequency.slice(1) : 'Quarterly'} ({lt.credit_days_per_cycle ?? Math.max(0.5, Math.round(((lt.annual_quota || 0) / 4) * 2) / 2)}d)
                </span>
              )}
            </div>
          </div>
          <div className="flex items-center gap-1">
            {!isDeleted && (
              <Switch
                checked={!!lt.is_active}
                onCheckedChange={onToggleActive}
                data-testid={`toggle-active-${lt.key}`}
                title={lt.is_active ? 'Deactivate' : 'Reactivate'}
              />
            )}
          </div>
        </div>

        {isInactive && !isDeleted && (
          <div className="mb-3 p-2 bg-slate-100 rounded text-[10px] text-slate-700 flex items-center gap-1.5" data-testid={`inactive-banner-${lt.key}`}>
            <EyeOff className="h-3 w-3" /> Inactive — Not shown to employees
          </div>
        )}
        {isDeleted && (
          <div className="mb-3 p-2 bg-rose-50 rounded text-[10px] text-rose-700 flex items-center gap-1.5" data-testid={`deleted-banner-${lt.key}`}>
            <Trash2 className="h-3 w-3" /> Soft-deleted on {lt.deleted_at ? new Date(lt.deleted_at).toLocaleDateString('en-IN') : '?'}
            {lt.delete_reason && <span className="ml-1 italic">"{lt.delete_reason}"</span>}
          </div>
        )}

        {/* Read-only summary fields */}
        <div className="space-y-1 text-xs">
          <SummaryRow label="Annual Quota" value={lt.annual_quota} />
          <SummaryRow label="Monthly Cap" value={lt.monthly_cap > 0 ? lt.monthly_cap : 'None'} />
          <SummaryRow label="Max Consecutive" value={lt.max_consecutive} unit="days" />
          <SummaryRow label="Min Notice" value={lt.min_notice_days || 0} unit="days" />
          {lt.carry_forward && (
            <SummaryRow label="Carry Forward" value={lt.carry_forward_cap > 0 ? `up to ${lt.carry_forward_cap}` : 'enabled'} />
          )}
          {lt.requires_proof_after_days > 0 && (
            <SummaryRow label="Proof After" value={lt.requires_proof_after_days} unit="days" />
          )}
        </div>

        {/* Stats */}
        <div className="mt-3 pt-3 border-t border-slate-200">
          <div className="grid grid-cols-2 gap-2 text-[10px]">
            <div>
              <p className="text-slate-400 uppercase">Active Apps</p>
              <p className="font-bold text-slate-700">{stats.active_applications || 0}</p>
            </div>
            <div>
              <p className="text-slate-400 uppercase">Employees Used</p>
              <p className="font-bold text-slate-700">{stats.employees_used || 0}</p>
            </div>
          </div>
          {lt.updated_by_name && (
            <p className="text-[10px] text-slate-400 mt-2 italic">
              Last edited by {lt.updated_by_name} · {lt.updated_at ? new Date(lt.updated_at).toLocaleDateString('en-IN', { dateStyle: 'medium' }) : '?'}
            </p>
          )}
        </div>

        {/* Action buttons */}
        {!isDeleted && (
          <div className="mt-3 pt-3 border-t border-slate-200 flex gap-2 justify-end">
            <Button size="sm" variant="outline" onClick={onEdit} data-testid={`edit-${lt.key}`}>
              <Pencil className="h-3 w-3 mr-1" /> Edit
            </Button>
            {lt.is_system ? (
              <Button size="sm" variant="outline" className="text-slate-600" onClick={() => onToggleActive(!lt.is_active)} disabled={!lt.is_active} data-testid={`deactivate-${lt.key}`}>
                <EyeOff className="h-3 w-3 mr-1" /> Deactivate
              </Button>
            ) : (
              <Button size="sm" variant="outline" className="text-rose-600 border-rose-200 hover:bg-rose-50" onClick={onDelete} data-testid={`delete-${lt.key}`}>
                <Trash2 className="h-3 w-3 mr-1" /> Delete
              </Button>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}


export function SummaryRow({ label, value, unit }) {
  return (
    <div className="flex items-center justify-between text-xs">
      <span className="text-slate-600">{label}</span>
      <span className="font-semibold text-slate-800">
        {value}{unit ? ` ${unit}` : ''}
      </span>
    </div>
  );
}


// ─────────────────────────────────────────────────────────────────
// Edit / Create Modal — handles both modes
// ─────────────────────────────────────────────────────────────────
export function EditCreateModal({ mode, item, onClose, onSuccess }) {
  const initial = mode === 'edit' ? { ...item } : {
    key: '',
    name: '',
    short_code: '',
    annual_quota: 12,
    monthly_cap: 0,
    max_consecutive: 7,
    carry_forward: false,
    carry_forward_cap: 0,
    requires_proof_after_days: 0,
    min_notice_days: 0,
    color: '#6366f1',
    description: '',
    applicable_to: ['all'],
    credit_frequency: 'quarterly',
    auto_credit_enabled: false,
    credit_days_per_cycle: 3,
  };
  const [form, setForm] = useState(initial);
  const [submitting, setSubmitting] = useState(false);

  // Auto-crediting state & calculations
  const calculateSuggestedDays = (cycle, annualQ, monthlyC) => {
    const aq = parseFloat(annualQ) || 0;
    const mc = parseFloat(monthlyC) || 0;
    if (cycle === 'annually') {
      return aq;
    }
    if (cycle === 'quarterly') {
      return Math.max(0.5, Math.round((aq / 4) * 2) / 2);
    }
    if (cycle === 'monthly') {
      return mc > 0 ? mc : Math.max(0.5, Math.round((aq / 12) * 2) / 2) || 1.0;
    }
    return 1.0;
  };

  const getPeriodDetails = (dateStr, cycle) => {
    if (!dateStr) return { label: 'Selected Period', key: 'custom', year: new Date().getFullYear() };
    const d = new Date(dateStr);
    const year = isNaN(d.getFullYear()) ? new Date().getFullYear() : d.getFullYear();
    const month = isNaN(d.getMonth()) ? new Date().getMonth() : d.getMonth();
    const quarter = Math.floor(month / 3) + 1;
    const monthNames = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

    if (cycle === 'quarterly') {
      return { label: `Q${quarter} ${year}`, key: `Q${quarter}_${year}`, year, quarter: `Q${quarter}` };
    }
    if (cycle === 'annually') {
      return { label: `Annual ${year}`, key: `annual_${year}`, year };
    }
    if (cycle === 'monthly') {
      return { label: `${monthNames[month]} ${year}`, key: `${year}_${String(month + 1).padStart(2, '0')}`, year, month: month + 1 };
    }
    return { label: `Custom (${dateStr})`, key: `custom_${dateStr.replace(/-/g, '')}`, year };
  };

  const [creditCycle, setCreditCycle] = useState(item?.credit_frequency || 'quarterly');
  const [creditDate, setCreditDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [creditDays, setCreditDays] = useState(() => (item?.credit_days_per_cycle != null && item.credit_days_per_cycle > 0) ? item.credit_days_per_cycle : calculateSuggestedDays(item?.credit_frequency || 'quarterly', initial.annual_quota, initial.monthly_cap));
  const [autoCreditOnSave, setAutoCreditOnSave] = useState(() => mode === 'edit' ? !!item?.auto_credit_enabled : false);
  const [creditingNow, setCreditingNow] = useState(false);
  const [creditReason, setCreditReason] = useState('');

  const isSystem = mode === 'edit' && form.is_system;
  const setF = (k, v) => setForm({ ...form, [k]: v });

  const handleCycleChange = (cycle) => {
    setCreditCycle(cycle);
    if (cycle !== 'custom') {
      setCreditDays(calculateSuggestedDays(cycle, form.annual_quota, form.monthly_cap));
    }
  };

  useEffect(() => {
    if (creditCycle !== 'custom') {
      setCreditDays(calculateSuggestedDays(creditCycle, form.annual_quota, form.monthly_cap));
    }
  }, [form.annual_quota, form.monthly_cap, creditCycle]);

  const handleDirectCredit = async () => {
    if (form.key === 'lwp') {
      toast.error('LWP is unpaid leave and cannot be credited to bucket list.');
      return;
    }
    const daysNum = parseFloat(creditDays);
    if (!daysNum || daysNum <= 0) {
      toast.error('Please specify valid days to credit (> 0)');
      return;
    }
    const period = getPeriodDetails(creditDate, creditCycle);
    const leaveName = form.name || form.key;
    if (!window.confirm(`Credit ${daysNum} day(s) of "${leaveName}" for ${period.label} (Effective: ${creditDate}) to all active employees' bucket list now?`)) {
      return;
    }
    setCreditingNow(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/hr/leaves/credit-quota`, {
        leave_type_key: form.key,
        days: daysNum,
        credit_date: creditDate,
        period_type: creditCycle,
        period_label: period.label,
        year: period.year,
        quarter: period.quarter,
        month: period.month,
        reason: creditReason || `${leaveName} Quota Credit for ${period.label} (Effective: ${creditDate})`,
      }, { headers: { Authorization: `Bearer ${token}` } });

      toast.success(res.data?.message || `Successfully credited ${daysNum} day(s) to employees!`);
      onSuccess();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Credit failed');
    } finally {
      setCreditingNow(false);
    }
  };

  const submit = async () => {
    if (mode === 'create') {
      if (!/^[a-z][a-z0-9_]+$/.test(form.key)) {
        toast.error('Key must be lowercase letters/numbers/underscore');
        return;
      }
      if (!form.name || form.name.length < 2) { toast.error('Name is required'); return; }
      if (!form.short_code) { toast.error('Short code is required'); return; }
    }

    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      const currentForm = {
        ...form,
        credit_frequency: creditCycle,
        auto_credit_enabled: autoCreditOnSave,
        credit_days_per_cycle: parseFloat(creditDays) || 0,
      };

      if (mode === 'edit') {
        // Build diff
        const allowedFields = isSystem
          ? ['annual_quota', 'monthly_cap', 'max_consecutive', 'min_notice_days', 'requires_proof_after_days', 'color', 'description', 'carry_forward', 'carry_forward_cap', 'is_active', 'credit_frequency', 'auto_credit_enabled', 'credit_days_per_cycle']
          : ['name', 'annual_quota', 'monthly_cap', 'max_consecutive', 'min_notice_days', 'requires_proof_after_days', 'color', 'description', 'carry_forward', 'carry_forward_cap', 'is_active', 'credit_frequency', 'auto_credit_enabled', 'credit_days_per_cycle'];
        const payload = {};
        for (const f of allowedFields) {
          if (JSON.stringify(currentForm[f]) !== JSON.stringify(item[f])) {
            payload[f] = currentForm[f];
          }
        }
        if (Object.keys(payload).length > 0) {
          await axios.patch(`${API}/hr/leave-types/${item.key}`, payload, { headers: { Authorization: `Bearer ${token}` } });
          toast.success(`${item.name} rules updated`);
        } else if (!autoCreditOnSave) {
          toast.info('No changes to save');
          setSubmitting(false);
          return;
        }
      } else {
        await axios.post(`${API}/hr/leave-types`, currentForm, { headers: { Authorization: `Bearer ${token}` } });
        toast.success(`Leave type "${form.name}" created`);
      }

      // Automatically credit active employee bucket lists if checked
      if (autoCreditOnSave && form.key !== 'lwp' && parseFloat(creditDays) > 0) {
        const period = getPeriodDetails(creditDate, creditCycle);
        const leaveName = form.name || form.key;
        try {
          const creditRes = await axios.post(`${API}/hr/leaves/credit-quota`, {
            leave_type_key: form.key,
            days: parseFloat(creditDays),
            credit_date: creditDate,
            period_type: creditCycle,
            period_label: period.label,
            year: period.year,
            quarter: period.quarter,
            month: period.month,
            reason: creditReason || `${leaveName} Quota Credit for ${period.label} (Effective: ${creditDate})`,
          }, { headers: { Authorization: `Bearer ${token}` } });

          toast.success(creditRes.data?.message || `Credited ${creditDays} day(s) to all employee buckets!`);
        } catch (err) {
          toast.warning(`Saved rules, but employee crediting failed: ${err.response?.data?.detail || err.message}`);
        }
      }

      onSuccess();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Save failed');
    } finally {
      setSubmitting(false);
    }
  };

  const periodInfo = getPeriodDetails(creditDate, creditCycle);

  return (
    <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-4 overflow-y-auto" onClick={onClose}>
      <Card className="max-w-2xl w-full p-5 bg-white my-8 max-h-[90vh] overflow-y-auto" onClick={(e) => e.stopPropagation()} data-testid="edit-modal">
        <div className="flex items-center justify-between mb-4 sticky top-0 bg-white z-10 pb-2 border-b">
          <div>
            <h2 className="text-lg font-bold">
              {mode === 'edit' ? `Edit ${item.name}` : 'Create Custom Leave Type'}
            </h2>
            {isSystem && (
              <p className="text-xs text-amber-700 mt-0.5 flex items-center gap-1">
                <AlertTriangle className="h-3 w-3" /> System type — limited editing (Name, Key, Short Code locked)
              </p>
            )}
          </div>
          <Button variant="ghost" size="sm" onClick={onClose}><X className="h-4 w-4" /></Button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {mode === 'create' && (
            <FormField label="Key (slug)" hint="lowercase_with_underscores">
              <input value={form.key} onChange={(e) => setF('key', e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, ''))} className="w-full px-3 py-2 border rounded text-sm font-mono" data-testid="modal-key" />
            </FormField>
          )}
          <FormField label="Display Name">
            <input value={form.name} onChange={(e) => setF('name', e.target.value)} disabled={isSystem} className="w-full px-3 py-2 border rounded text-sm disabled:bg-slate-100" data-testid="modal-name" />
          </FormField>
          {mode === 'create' && (
            <FormField label="Short Code">
              <input value={form.short_code} onChange={(e) => setF('short_code', e.target.value.toUpperCase())} maxLength={8} className="w-full px-3 py-2 border rounded text-sm uppercase font-mono" data-testid="modal-short" />
            </FormField>
          )}
          <FormField label="Annual Quota (Full Year Days)">
            <input type="number" min="0" value={form.annual_quota || 0} onChange={(e) => setF('annual_quota', parseInt(e.target.value) || 0)} className="w-full px-3 py-2 border rounded text-sm font-semibold" data-testid="modal-quota" />
          </FormField>
          <FormField label="Monthly Cap" hint="0 = no monthly cap">
            <input type="number" min="0" value={form.monthly_cap || 0} onChange={(e) => setF('monthly_cap', parseInt(e.target.value) || 0)} className="w-full px-3 py-2 border rounded text-sm" data-testid="modal-monthly" />
          </FormField>
          <FormField label="Max Consecutive (days)">
            <input type="number" min="1" max="365" value={form.max_consecutive || 1} onChange={(e) => setF('max_consecutive', parseInt(e.target.value) || 1)} className="w-full px-3 py-2 border rounded text-sm" data-testid="modal-consec" />
          </FormField>
          <FormField label="Min Notice (days)">
            <input type="number" min="0" value={form.min_notice_days || 0} onChange={(e) => setF('min_notice_days', parseInt(e.target.value) || 0)} className="w-full px-3 py-2 border rounded text-sm" data-testid="modal-notice" />
          </FormField>
          <FormField label="Proof Required After (days)" hint="0 = never">
            <input type="number" min="0" value={form.requires_proof_after_days || 0} onChange={(e) => setF('requires_proof_after_days', parseInt(e.target.value) || 0)} className="w-full px-3 py-2 border rounded text-sm" data-testid="modal-proof" />
          </FormField>
          <FormField label="Carry Forward">
            <label className="flex items-center gap-2 mt-2">
              <Switch checked={!!form.carry_forward} onCheckedChange={(v) => setF('carry_forward', v)} data-testid="modal-carry" />
              <span className="text-xs text-slate-700">{form.carry_forward ? 'Enabled' : 'Disabled'}</span>
            </label>
          </FormField>
          {form.carry_forward && (
            <FormField label="Carry Forward Cap">
              <input type="number" min="0" value={form.carry_forward_cap || 0} onChange={(e) => setF('carry_forward_cap', parseInt(e.target.value) || 0)} className="w-full px-3 py-2 border rounded text-sm" data-testid="modal-carry-cap" />
            </FormField>
          )}
        </div>

        {/* Color Picker */}
        <div className="mt-4 pt-4 border-t border-slate-200">
          <label className="text-xs font-semibold text-slate-700 uppercase mb-2 block">Color</label>
          <div className="flex items-start gap-4 flex-wrap">
            <div className="flex flex-wrap gap-1.5" data-testid="color-presets">
              {PRESET_COLORS.map((c) => (
                <button
                  key={c.hex}
                  type="button"
                  onClick={() => setF('color', c.hex)}
                  className={`w-8 h-8 rounded border-2 transition-transform hover:scale-110 ${form.color === c.hex ? 'border-slate-800 ring-2 ring-offset-1 ring-slate-300' : 'border-slate-200'}`}
                  style={{ background: c.hex }}
                  title={c.name}
                  data-testid={`color-${c.name.toLowerCase()}`}
                />
              ))}
            </div>
            <div className="flex items-center gap-2">
              <input
                type="color"
                value={form.color || '#6366f1'}
                onChange={(e) => setF('color', e.target.value)}
                className="w-12 h-8 border rounded cursor-pointer"
                data-testid="modal-color-custom"
              />
              <input
                type="text"
                value={form.color || ''}
                onChange={(e) => setF('color', e.target.value)}
                className="w-24 px-2 py-1 border rounded text-xs font-mono"
                placeholder="#3b82f6"
                data-testid="modal-color-hex"
              />
            </div>
          </div>

          {/* Live preview */}
          <div className="mt-3 p-3 bg-slate-50 rounded">
            <p className="text-[10px] uppercase text-slate-500 font-semibold mb-2">Live Preview</p>
            <div className="flex items-center gap-3 flex-wrap text-xs">
              <Card className="p-2 border-t-2" style={{ borderTopColor: form.color, minWidth: '100px' }}>
                <p className="font-bold text-slate-800">{form.name || 'Type Name'}</p>
                <span className="text-[10px]" style={{ color: form.color }}>{form.short_code || 'SC'}</span>
              </Card>
              <Badge style={{ background: `${form.color}22`, color: form.color }}>{form.short_code || 'CODE'}</Badge>
              <span className="px-2 py-1 rounded text-[10px] text-white" style={{ background: form.color }}>Notification</span>
              <div className="w-8 h-8 rounded border-t-4 bg-white shadow-sm flex items-center justify-center" style={{ borderTopColor: form.color }}>
                <span className="text-[10px]">CAL</span>
              </div>
            </div>
          </div>
        </div>

        {/* Description */}
        <div className="mt-4">
          <FormField label="Description (optional)">
            <textarea value={form.description || ''} onChange={(e) => setF('description', e.target.value)} rows={2} className="w-full px-3 py-2 border rounded text-sm" data-testid="modal-description" />
          </FormField>
        </div>

        {/* Automatic Bucket Crediting & Quota Distribution */}
        <div className="mt-4 pt-4 border-t border-slate-200">
          <div className="bg-gradient-to-r from-blue-50/90 via-indigo-50/80 to-teal-50/90 p-4 rounded-xl border border-indigo-200 shadow-2xs space-y-3.5">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <div className="p-1.5 bg-indigo-600 text-white rounded-lg shadow-2xs">
                  <Zap className="h-4 w-4" />
                </div>
                <div>
                  <h4 className="font-bold text-xs uppercase text-indigo-950 flex items-center gap-1.5">
                    Employee Bucket Crediting & Quota Distribution
                  </h4>
                  <p className="text-[11px] text-indigo-800">
                    Credit quota directly into all internal employee buckets by frequency & effective date
                  </p>
                </div>
              </div>
              <Badge className="bg-indigo-600 text-white text-[10px] px-2.5 py-0.5">
                {periodInfo.label}
              </Badge>
            </div>

            {form.key === 'lwp' ? (
              <div className="p-3 bg-white/90 rounded-lg border border-slate-200 text-xs text-slate-600 flex items-center gap-2">
                <span>ℹ️</span>
                <span>Loss of Pay (LWP) is unpaid leave. It is deducted from Day Factor and does not receive bucket quota credits.</span>
              </div>
            ) : (
              <>
                {/* Frequency Selector: Quarterly, Annually, Custom, Monthly */}
                <div>
                  <label className="text-[11px] font-semibold text-slate-700 uppercase block mb-1.5">
                    Crediting Frequency
                  </label>
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                    {[
                      { id: 'quarterly', label: 'Quarterly', hint: '4x / yr (e.g. Q1-Q4)', icon: '📅' },
                      { id: 'annually', label: 'Annually', hint: '1x / yr (Full Quota)', icon: '📆' },
                      { id: 'custom', label: 'Custom', hint: 'Ad-hoc / Manual Days', icon: '⚙️' },
                      { id: 'monthly', label: 'Monthly', hint: '12x / yr (Per Month)', icon: '🗓️' },
                    ].map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => handleCycleChange(c.id)}
                        className={`p-2.5 rounded-lg border text-left transition-all ${
                          creditCycle === c.id
                            ? 'border-indigo-600 bg-white ring-2 ring-indigo-500/20 shadow-xs'
                            : 'border-slate-200 bg-white/70 hover:bg-white text-slate-600'
                        }`}
                      >
                        <div className="flex items-center gap-1.5 font-bold text-xs text-slate-900">
                          <span>{c.icon}</span> {c.label}
                        </div>
                        <div className="text-[10px] text-slate-500 mt-0.5">{c.hint}</div>
                      </button>
                    ))}
                  </div>
                </div>

                {/* Date Picker & Calculated Days */}
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
                  <div>
                    <label className="text-[11px] font-semibold text-slate-700 uppercase block mb-1">
                      Effective Credit Date
                    </label>
                    <input
                      type="date"
                      value={creditDate}
                      onChange={(e) => setCreditDate(e.target.value)}
                      className="w-full px-2.5 py-1.5 border rounded-md text-xs bg-white font-medium shadow-2xs"
                    />
                    <p className="text-[10px] text-slate-500 mt-1">
                      Target Period: <strong className="text-indigo-900">{periodInfo.label}</strong>
                    </p>
                  </div>

                  <div>
                    <label className="text-[11px] font-semibold text-slate-700 uppercase block mb-1">
                      Calculated Quota to Credit (Days)
                    </label>
                    <div className="flex items-center gap-2">
                      <input
                        type="number"
                        step="0.5"
                        min="0.5"
                        value={creditDays}
                        onChange={(e) => setCreditDays(parseFloat(e.target.value) || 0)}
                        className="w-28 px-2.5 py-1.5 border rounded-md text-xs bg-white font-bold text-indigo-950 shadow-2xs"
                      />
                      <span className="text-xs text-slate-600 font-medium">days / employee</span>
                    </div>
                    <p className="text-[10px] text-slate-500 mt-1">
                      {creditCycle === 'quarterly' && `Calculated: Annual ${form.annual_quota || 0} ÷ 4 = ${Math.max(0.5, Math.round(((form.annual_quota || 0) / 4) * 2) / 2)}d per quarter`}
                      {creditCycle === 'annually' && `Calculated: Full Annual Quota of ${form.annual_quota || 0} days`}
                      {creditCycle === 'monthly' && `Calculated: Monthly rate (${form.monthly_cap || 1}d/mo)`}
                      {creditCycle === 'custom' && 'Manual credit allocation'}
                    </p>
                  </div>
                </div>

                {/* Checkbox & Direct Credit Button */}
                <div className="pt-2 border-t border-indigo-200/70 flex items-center justify-between flex-wrap gap-2">
                  <div className="space-y-0.5">
                    <label className="flex items-center gap-2 cursor-pointer select-none">
                      <input
                        type="checkbox"
                        checked={autoCreditOnSave}
                        onChange={(e) => setAutoCreditOnSave(e.target.checked)}
                        className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 h-4 w-4"
                      />
                      <span className="text-xs text-indigo-950 font-semibold">
                        Enable recurring auto-credit & credit {creditDays} day(s) upon saving
                      </span>
                    </label>
                    <p className="text-[10px] text-indigo-700 pl-6">
                      {autoCreditOnSave
                        ? `⚡ Active: Will automatically credit ${creditDays}d every ${creditCycle} (e.g. Q1, Q2, Q3, Q4) to all employees.`
                        : `Check this to enable continuous automatic crediting on every ${creditCycle} schedule.`}
                    </p>
                  </div>

                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={creditingNow || !creditDays || creditDays <= 0}
                    onClick={handleDirectCredit}
                    className="border-indigo-400 bg-white text-indigo-700 hover:bg-indigo-50 text-xs font-semibold shadow-2xs"
                  >
                    {creditingNow ? 'Crediting...' : `⚡ Credit ${creditDays}d Now`}
                  </Button>
                </div>
              </>
            )}
          </div>
        </div>

        <div className="flex gap-2 justify-end pt-4 mt-4 border-t border-slate-200 sticky bottom-0 bg-white">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={submit} disabled={submitting} className="bg-leamss-teal-600 hover:bg-leamss-teal-700 font-semibold" data-testid="modal-submit">
            {submitting ? 'Saving...' : autoCreditOnSave ? `Save & Credit ${creditDays}d` : (mode === 'edit' ? 'Save Changes' : 'Create Leave Type')}
          </Button>
        </div>
      </Card>
    </div>
  );
}


export function FormField({ label, hint, children }) {
  return (
    <div>
      <label className="text-xs font-semibold text-slate-700 uppercase block">{label}</label>
      {hint && <p className="text-[10px] text-slate-500 mb-1">{hint}</p>}
      {children}
    </div>
  );
}


// ─────────────────────────────────────────────────────────────────
// Delete Modal (custom types only)
// ─────────────────────────────────────────────────────────────────
export function DeleteModal({ item, onClose, onSuccess }) {
  const [usage, setUsage] = useState(null);
  const [reason, setReason] = useState('');
  const [confirmText, setConfirmText] = useState('');
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const fetchUsage = async () => {
      try {
        const token = localStorage.getItem('token');
        const r = await axios.get(`${API}/hr/leave-types/${item.key}/usage`, { headers: { Authorization: `Bearer ${token}` } });
        setUsage(r.data?.stats);
      } catch (e) {
        setUsage(item.stats || {});
      }
    };
    fetchUsage();
  }, [item.key]);

  const submit = async () => {
    if (reason.length < 20) {
      toast.error('Reason must be at least 20 characters');
      return;
    }
    if (confirmText !== 'DELETE') {
      toast.error('Type DELETE to confirm');
      return;
    }
    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.delete(`${API}/hr/leave-types/${item.key}`, {
        headers: { Authorization: `Bearer ${token}` },
        data: { reason },
      });
      toast.success(`Soft-deleted. ${r.data.cancelled_applications || 0} pending application(s) cancelled.`);
      onSuccess();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Delete failed');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-4 overflow-y-auto" onClick={onClose}>
      <Card className="max-w-md w-full p-5 bg-white my-8 border-2 border-rose-300" onClick={(e) => e.stopPropagation()} data-testid="delete-modal">
        <div className="flex items-center gap-2 mb-4 text-rose-700">
          <AlertTriangle className="h-5 w-5" />
          <h2 className="text-lg font-bold">⚠️ Permanent Action</h2>
        </div>
        <p className="text-sm text-slate-700 mb-3">
          Delete leave type: <strong className="text-slate-900">{item.name}</strong>?
        </p>

        {usage && (
          <Card className="p-3 bg-slate-50 mb-3" data-testid="delete-impact">
            <p className="text-xs font-bold text-slate-700 uppercase mb-2">Impact Analysis</p>
            <div className="space-y-1 text-xs text-slate-700">
              <p>• Active applications: <strong className="text-amber-700">{usage.active_applications || 0}</strong> (will be cancelled)</p>
              <p>• Approved future leaves: <strong className="text-amber-700">{usage.approved_future || 0}</strong> (remain valid)</p>
              <p>• Historical records: <strong>{usage.historical_total || 0}</strong> (preserved for audit)</p>
              <p>• Employees ever used: <strong>{usage.employees_used || 0}</strong></p>
            </div>
          </Card>
        )}

        <div className="space-y-3">
          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">
              Reason <span className="text-rose-500">(required, min 20 chars)</span>
            </label>
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={3}
              className="w-full mt-1 px-3 py-2 border rounded text-sm"
              placeholder="Why is this leave type being deleted?"
              data-testid="delete-reason"
            />
            <p className="text-[10px] text-slate-400 mt-0.5">{reason.length}/20 chars</p>
          </div>
          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">
              Type <span className="font-mono text-rose-600">DELETE</span> to confirm
            </label>
            <input
              type="text"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              className="w-full mt-1 px-3 py-2 border rounded text-sm font-mono"
              placeholder="DELETE"
              data-testid="delete-confirm-text"
            />
          </div>
          <div className="flex gap-2 justify-end pt-2">
            <Button variant="outline" onClick={onClose} data-testid="delete-cancel">Cancel</Button>
            <Button
              onClick={submit}
              disabled={submitting || reason.length < 20 || confirmText !== 'DELETE'}
              className="bg-rose-600 hover:bg-rose-700"
              data-testid="delete-confirm"
            >
              {submitting ? 'Deleting...' : 'Permanently Delete'}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}


// ─────────────────────────────────────────────────────────────────
// Deactivate Modal (system types — soft toggle)
// ─────────────────────────────────────────────────────────────────
export function DeactivateModal({ item, onClose, onSuccess }) {
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const submit = async () => {
    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/hr/leave-types/${item.key}/deactivate`, { reason }, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(`${item.name} deactivated. Employees will not see this for new applications.`);
      onSuccess();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-4" onClick={onClose}>
      <Card className="max-w-md w-full p-5 bg-white" onClick={(e) => e.stopPropagation()} data-testid="deactivate-modal">
        <div className="flex items-center gap-2 mb-3 text-amber-700">
          <EyeOff className="h-5 w-5" />
          <h2 className="text-lg font-bold">Deactivate Leave Type</h2>
        </div>
        <Card className="p-3 bg-amber-50 mb-3">
          <p className="text-xs text-amber-900">
            <strong>{item.name}</strong> will be hidden from new leave applications. Existing applications continue normally.
            You can reactivate it anytime.
          </p>
        </Card>
        <div>
          <label className="text-xs font-semibold text-slate-700 uppercase">Reason (optional)</label>
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={2}
            className="w-full mt-1 px-3 py-2 border rounded text-sm"
            data-testid="deactivate-reason"
          />
        </div>
        <div className="flex gap-2 justify-end pt-3">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={submit} disabled={submitting} className="bg-amber-600 hover:bg-amber-700" data-testid="deactivate-confirm">
            {submitting ? 'Saving...' : 'Deactivate'}
          </Button>
        </div>
      </Card>
    </div>
  );
}
