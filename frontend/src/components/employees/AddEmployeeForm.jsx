import { useState, useEffect, useMemo } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { toast } from 'sonner';
import { ChevronRight, ChevronLeft, Check, Copy, Mail, Shield, Plus, Wallet } from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const EMP_TYPES = ['full_time', 'part_time', 'contract', 'intern'];
const WORK_MODES = ['onsite', 'remote', 'hybrid'];
const DEFAULT_LEVEL_OPTIONS = [
  { level_code: 'L1', level_name: 'Intern, trainee (if eligible), associate, executive', level_factor: 1.00 },
  { level_code: 'L2', level_name: 'Senior executive, senior counsellor, senior developer, senior accountant', level_factor: 1.25 },
  { level_code: 'L3', level_name: 'Lead, manager, team leader, department head', level_factor: 1.50 },
  { level_code: 'Not Eligible', level_name: 'Director / Owner', level_factor: 0.00 },
];

const Step = ({ num, label, active, done }) => (
  <div className="flex items-center gap-2">
    <div className={`w-8 h-8 rounded-full flex items-center justify-center text-xs font-bold transition-colors ${
      done ? 'bg-emerald-500 text-white' : active ? 'bg-teal-700 text-white' : 'bg-slate-200 text-slate-500'
    }`}>{done ? <Check className="h-4 w-4" /> : num}</div>
    <span className={`text-sm font-medium ${active ? 'text-slate-900' : 'text-slate-500'}`}>{label}</span>
  </div>
);

export default function AddEmployeeForm({ onNavigate }) {
  const [step, setStep] = useState(1);
  const [submitting, setSubmitting] = useState(false);
  const [departments, setDepartments] = useState([]);
  const [availableRoles, setAvailableRoles] = useState([]);
  const [levelOptions, setLevelOptions] = useState(DEFAULT_LEVEL_OPTIONS);
  const [showQuickRole, setShowQuickRole] = useState(false);
  const [quickRole, setQuickRole] = useState({ name: '', growth_pool_level: 'L1' });
  const [creatingQuickRole, setCreatingQuickRole] = useState(false);
  const [managers, setManagers] = useState([]);
  const [result, setResult] = useState(null);

  const [form, setForm] = useState({
    name: '', email: '', mobile: '', date_of_birth: '',
    department: '', role: '', designation: '', level_grade: '', reports_to: 'none',
    date_of_joining: new Date().toISOString().slice(0, 10),
    employment_type: 'full_time', work_mode: 'onsite', work_location: '',
    send_welcome_email: true, require_2fa: false,
  });
  const [targetGross, setTargetGross] = useState('42850');
  const [enabledAllow, setEnabledAllow] = useState({
    da: false,
    retaining_allowance: false,
    hra: true,
    conveyance: true,
    medical_allowance: true,
    special_allowance: true,
    lta: false,
    other_allowances: false,
  });
  const [salComp, setSalComp] = useState({
    basic: '25000',
    da: '0',
    retaining_allowance: '0',
    hra: '10000',
    conveyance: '1600',
    medical_allowance: '1250',
    special_allowance: '5000',
    lta: '0',
    other_allowances: '0',
  });
  const [salPreview, setSalPreview] = useState(null);

  const token = localStorage.getItem('token');

  useEffect(() => {
    const load = async () => {
      try {
        const [d, p] = await Promise.all([
          axios.get(`${API}/departments`, { headers: { Authorization: `Bearer ${token}` } }),
          axios.get(`${API}/growth-pool/policy-config`, { headers: { Authorization: `Bearer ${token}` } }).catch(() => ({ data: null })),
        ]);
        setDepartments(d.data);
        if (p.data?.level_factors?.length) setLevelOptions(p.data.level_factors);
      } catch (err) { console.error(err); }
    };
    load();
    const onLevelsUpdated = () => {
      axios.get(`${API}/growth-pool/policy-config`, { headers: { Authorization: `Bearer ${token}` } })
        .then((p) => { if (p.data?.level_factors?.length) setLevelOptions(p.data.level_factors); })
        .catch(() => {});
    };
    window.addEventListener('growth_pool_levels_updated', onLevelsUpdated);
    return () => window.removeEventListener('growth_pool_levels_updated', onLevelsUpdated);
  }, [token]);

  // When department changes — fetch roles for that dept (cascading)
  useEffect(() => {
    if (!form.department) { setAvailableRoles([]); return; }
    (async () => {
      try {
        const r = await axios.get(`${API}/roles/by-department/${form.department}`, { headers: { Authorization: `Bearer ${token}` } });
        setAvailableRoles(r.data);
      } catch (err) { console.error(err); setAvailableRoles([]); }
    })();
  }, [form.department, token]);

  // When role or level changes — fetch valid managers for "reports_to"
  useEffect(() => {
    if (!form.role) { setManagers([]); return; }
    (async () => {
      try {
        const qs = form.level_grade ? `?level_grade=${encodeURIComponent(form.level_grade)}` : '';
        const m = await axios.get(`${API}/employees/managers-for-role/${form.role}${qs}`, { headers: { Authorization: `Bearer ${token}` } });
        setManagers(m.data);
      } catch (err) { console.error(err); setManagers([]); }
    })();
  }, [form.role, form.level_grade, token]);

  const selectedRoleObj = useMemo(() => availableRoles.find(r => r.key === form.role), [form.role, availableRoles]);

  // Auto-fill designation and Growth Pool level when role is selected
  useEffect(() => {
    if (selectedRoleObj) {
      setForm(f => ({
        ...f,
        designation: f.designation || selectedRoleObj.name,
        level_grade: selectedRoleObj.growth_pool_level || 'L1',
      }));
    }
  }, [selectedRoleObj]);  // eslint-disable-line

  const handleCreateQuickRole = async () => {
    if (!form.department) return toast.error('Pick a department (or No Department) first');
    if (!quickRole.name.trim() || quickRole.name.trim().length < 2) return toast.error('Enter role name');
    setCreatingQuickRole(true);
    try {
      const isNoDept = form.department === '__none__';
      const res = await axios.post(`${API}/roles`, {
        name: quickRole.name.trim(),
        department: isNoDept ? null : form.department,
        growth_pool_level: quickRole.growth_pool_level,
        all_departments: isNoDept,
        requires_location: isNoDept && quickRole.name.toLowerCase().includes('branch'),
      }, { headers: { Authorization: `Bearer ${token}` } });
      const created = res.data.role;
      const r = await axios.get(`${API}/roles/by-department/${form.department}`, { headers: { Authorization: `Bearer ${token}` } });
      setAvailableRoles(r.data);
      setForm(f => ({
        ...f,
        role: created.key,
        designation: created.name,
        level_grade: created.growth_pool_level,
      }));
      setQuickRole({ name: '', growth_pool_level: 'L1' });
      setShowQuickRole(false);
      toast.success(`Role "${created.name}" (${created.growth_pool_level}) created and selected`);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to create role');
    } finally {
      setCreatingQuickRole(false);
    }
  };

  // Auto-suggest 2FA based on role hierarchy
  useEffect(() => {
    if (selectedRoleObj && selectedRoleObj.hierarchy_level >= 3) {
      setForm(f => ({ ...f, require_2fa: true }));
    }
  }, [selectedRoleObj]);

  // Live backend Govt statutory calculation preview while onboarding
  useEffect(() => {
    if (step !== 3) return;
    const t = setTimeout(async () => {
      try {
        const { data } = await axios.post(`${API}/salary-structures/calculate-ctc`, {
          components: {
            basic: Number(salComp.basic) || 0,
            da: Number(salComp.da) || 0,
            retaining_allowance: Number(salComp.retaining_allowance) || 0,
            hra: Number(salComp.hra) || 0,
            conveyance: Number(salComp.conveyance) || 0,
            medical_allowance: Number(salComp.medical_allowance) || 0,
            special_allowance: Number(salComp.special_allowance) || 0,
            lta: Number(salComp.lta) || 0,
            other_allowances: Number(salComp.other_allowances) || 0,
            custom: [],
          },
          deductions: { statutory_mode: 'govt_auto', pt_mode: 'auto_slab', tds_mode: 'auto', tax_regime: 'new' },
        }, { headers: { Authorization: `Bearer ${token}` } });
        setSalPreview(data);
      } catch (e) {}
    }, 180);
    return () => clearTimeout(t);
  }, [step, salComp, token]);

  const recomputeGrossSplit = (rawGross, flags) => {
    const total = Math.max(0, Math.round(Number(rawGross) || 0));
    if (total <= 0) return;
    let basic = Math.round(total * 0.50);
    const da = flags.da ? Math.min(total - basic, Number(salComp.da) || 0) : 0;
    const retaining = flags.retaining_allowance ? Math.min(total - basic - da, Number(salComp.retaining_allowance) || 0) : 0;
    const lta = flags.lta ? Math.min(total - basic - da - retaining, Number(salComp.lta) || 0) : 0;
    const other = flags.other_allowances ? Math.min(total - basic - da - retaining - lta, Number(salComp.other_allowances) || 0) : 0;
    const hra = flags.hra ? Math.round(basic * 0.40) : 0;
    const conveyance = flags.conveyance && total >= 15000 ? 1600 : 0;
    const medical = flags.medical_allowance && total >= 15000 ? 1250 : 0;
    const allocated = basic + da + retaining + hra + conveyance + medical + lta + other;
    const remaining = Math.max(0, total - allocated);
    const special = flags.special_allowance ? remaining : 0;
    if (!flags.special_allowance) basic += remaining;
    setSalComp({
      basic: String(basic),
      da: String(da),
      retaining_allowance: String(retaining),
      hra: String(hra),
      conveyance: String(conveyance),
      medical_allowance: String(medical),
      special_allowance: String(special),
      lta: String(lta),
      other_allowances: String(other),
    });
  };

  const handleMonthlyGrossChange = (raw) => {
    setTargetGross(raw);
    recomputeGrossSplit(raw, enabledAllow);
  };

  const toggleAllowanceField = (key, checked) => {
    const nextFlags = { ...enabledAllow, [key]: checked };
    setEnabledAllow(nextFlags);
    recomputeGrossSplit(targetGross, nextFlags);
  };

  const validate = () => {
    if (step === 1) {
      if (!form.name || form.name.length < 2) { toast.error('Name is required (min 2 chars)'); return false; }
      if (!form.email || !form.email.includes('@')) { toast.error('Valid email required'); return false; }
    }
    if (step === 2) {
      if (!form.department) { toast.error('Select a department (or No Department for Cross-Dept roles)'); return false; }
      if (!form.role) { toast.error('Select a role'); return false; }
      if (selectedRoleObj?.requires_location && !form.work_location?.trim()) {
        toast.error('Branch / Work Location is required for this role');
        return false;
      }
    }
    return true;
  };

  const next = () => { if (validate()) setStep(s => Math.min(3, s + 1)); };
  const back = () => setStep(s => Math.max(1, s - 1));

  const submit = async () => {
    if (!validate()) return;
    setSubmitting(true);
    try {
      const payload = {
        ...form,
        department: form.department === '__none__' ? null : form.department,
        reports_to: form.reports_to === 'none' ? null : form.reports_to,
        salary_structure: {
          effective_from: form.date_of_joining || new Date().toISOString().slice(0, 10),
          components: {
            basic: Number(salComp.basic) || 0,
            da: Number(salComp.da) || 0,
            retaining_allowance: Number(salComp.retaining_allowance) || 0,
            hra: Number(salComp.hra) || 0,
            conveyance: Number(salComp.conveyance) || 0,
            medical_allowance: Number(salComp.medical_allowance) || 0,
            special_allowance: Number(salComp.special_allowance) || 0,
            lta: Number(salComp.lta) || 0,
            other_allowances: Number(salComp.other_allowances) || 0,
            custom: [],
          },
          deductions: { statutory_mode: 'govt_auto', pt_mode: 'auto_slab', tds_mode: 'auto', tax_regime: 'new' },
        },
      };
      const res = await axios.post(`${API}/employees`, payload, { headers: { Authorization: `Bearer ${token}` } });
      setResult(res.data);
      toast.success(`Employee ${form.name} created!`);
    } catch (err) {
      const msg = err?.response?.data?.detail || err?.message || 'Failed to create employee';
      toast.error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    } finally {
      setSubmitting(false);
    }
  };

  const copyText = (txt) => { navigator.clipboard.writeText(txt); toast.success('Copied!'); };

  // Success screen
  if (result) {
    return (
      <div className="p-6 max-w-2xl mx-auto" data-testid="add-employee-success">
        <Card className="p-8 text-center">
          <div className="w-16 h-16 mx-auto rounded-full bg-emerald-100 flex items-center justify-center mb-4">
            <Check className="h-8 w-8 text-emerald-600" />
          </div>
          <h2 className="text-2xl font-bold text-slate-900">Employee Created Successfully</h2>
          <p className="text-slate-500 mt-2">{result.message}</p>

          <div className="mt-6 grid grid-cols-2 gap-3 text-left text-sm">
            <div className="p-3 bg-slate-50 rounded-md">
              <p className="text-xs text-slate-500 uppercase tracking-wider">Employee ID</p>
              <p className="font-mono font-semibold text-slate-900">{result.employee_id}</p>
            </div>
            <div className="p-3 bg-slate-50 rounded-md">
              <p className="text-xs text-slate-500 uppercase tracking-wider">Email</p>
              <p className="font-medium text-slate-900 truncate">{result.email}</p>
            </div>
          </div>

          <Card className="mt-4 p-4 bg-amber-50 border-amber-200 text-left">
            <p className="text-xs uppercase tracking-wider text-amber-700 font-semibold mb-2 flex items-center gap-2"><Shield className="h-3.5 w-3.5" /> Temporary Password (show ONCE)</p>
            <div className="flex items-center gap-2">
              <code className="bg-white px-3 py-2 rounded font-mono text-sm text-slate-900 flex-1 select-all" data-testid="temp-password">{result.temporary_password}</code>
              <Button size="sm" variant="outline" onClick={() => copyText(result.temporary_password)} data-testid="copy-password"><Copy className="h-3.5 w-3.5" /></Button>
            </div>
            <p className="text-xs text-amber-700 mt-2">Share this password securely with the employee. They should change it on first login.</p>
          </Card>

          {result.welcome_email_sent && (
            <p className="mt-3 text-xs text-slate-500 flex items-center justify-center gap-1"><Mail className="h-3 w-3" /> Welcome email queued (Resend MOCKED — would deliver when live)</p>
          )}
          {result.require_2fa && (
            <p className="mt-1 text-xs text-leamss-red-600 flex items-center justify-center gap-1"><Shield className="h-3 w-3" /> 2FA will be required on first login</p>
          )}

          <div className="mt-6 flex gap-2 justify-center">
            <Button variant="outline" onClick={() => { setResult(null); setStep(1); setForm({ ...form, name: '', email: '', mobile: '', designation: '' }); }} data-testid="add-another-btn">Add Another</Button>
            <Button onClick={() => onNavigate('emp-list')} className="bg-teal-700 hover:bg-teal-800 text-white" data-testid="goto-list-btn">View All Employees</Button>
          </div>
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-6 p-6 max-w-3xl mx-auto" data-testid="add-employee-form">
      <div>
        <h1 className="text-3xl font-bold text-slate-900">Add New Employee</h1>
        <p className="text-slate-500 mt-1 text-sm">Step-by-step onboarding · creates user with RBAC fields populated</p>
      </div>

      {/* Stepper */}
      <Card className="p-5">
        <div className="flex items-center justify-between gap-2">
          <Step num={1} label="Basic Info" active={step === 1} done={step > 1} />
          <div className="flex-1 h-px bg-slate-200" />
          <Step num={2} label="Employment" active={step === 2} done={step > 2} />
          <div className="flex-1 h-px bg-slate-200" />
          <Step num={3} label="Salary &amp; Access" active={step === 3} done={false} />
        </div>
      </Card>

      <Card className="p-6">
        {step === 1 && (
          <div className="space-y-4" data-testid="step-1">
            <h3 className="text-lg font-semibold">Basic Information</h3>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <Label>Full Name *</Label>
                <Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Rohit Sharma" data-testid="form-name" />
              </div>
              <div>
                <Label>Email *</Label>
                <Input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="rohit@leamss.com" data-testid="form-email" />
              </div>
              <div>
                <Label>Mobile</Label>
                <Input value={form.mobile} onChange={(e) => setForm({ ...form, mobile: e.target.value })} placeholder="+91 98765 43210" data-testid="form-mobile" />
              </div>
              <div>
                <Label>Date of Birth</Label>
                <Input type="date" value={form.date_of_birth} onChange={(e) => setForm({ ...form, date_of_birth: e.target.value })} data-testid="form-dob" />
              </div>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-4" data-testid="step-2">
            <h3 className="text-lg font-semibold">Employment Details</h3>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div>
                <Label>Department *</Label>
                <Select value={form.department} onValueChange={(v) => setForm({ ...form, department: v, role: '', designation: '', level_grade: '' })}>
                  <SelectTrigger data-testid="form-department"><SelectValue placeholder="Select department" /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="__none__">No Department (Branch Manager / VP / Cross-Dept)</SelectItem>
                    {departments.map(d => <SelectItem key={d.key} value={d.key}>{d.name}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <div className="flex items-center justify-between">
                  <Label>Role *</Label>
                  {form.department && (
                    <button
                      type="button"
                      onClick={() => setShowQuickRole(!showQuickRole)}
                      className="text-[11px] font-semibold text-teal-700 hover:underline flex items-center gap-0.5"
                      data-testid="quick-create-role-toggle"
                    >
                      <Plus className="h-3 w-3" /> {showQuickRole ? 'Cancel' : 'New Role'}
                    </button>
                  )}
                </div>
                <Select value={form.role} onValueChange={(v) => {
                  const picked = availableRoles.find(r => r.key === v);
                  setForm({
                    ...form,
                    role: v,
                    designation: picked?.name || '',
                    level_grade: picked?.growth_pool_level || 'L1',
                  });
                }} disabled={!form.department}>
                  <SelectTrigger data-testid="form-role"><SelectValue placeholder={form.department ? 'Select role' : 'Pick a department first'} /></SelectTrigger>
                  <SelectContent>
                    {availableRoles.map(r => (
                      <SelectItem key={r.key} value={r.key}>
                        {r.name} ({r.growth_pool_level || `L${r.hierarchy_level}`})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              {showQuickRole && form.department && (
                <div className="md:col-span-2 p-3 rounded-lg bg-teal-50/70 border border-teal-200 grid grid-cols-1 sm:grid-cols-3 gap-2 items-end">
                  <div>
                    <Label className="text-xs">New Role Name *</Label>
                    <Input
                      value={quickRole.name}
                      onChange={(e) => setQuickRole({ ...quickRole, name: e.target.value })}
                      placeholder="e.g. Senior Counsellor"
                      className="bg-white h-8 text-xs mt-1"
                    />
                  </div>
                  <div>
                    <Label className="text-xs">Growth Pool Level *</Label>
                    <Select value={quickRole.growth_pool_level} onValueChange={(v) => setQuickRole({ ...quickRole, growth_pool_level: v })}>
                      <SelectTrigger className="bg-white h-8 text-xs mt-1"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        {levelOptions.map(lf => (
                          <SelectItem key={lf.level_code} value={lf.level_code}>
                            {lf.level_code} ({Number(lf.level_factor) === 0 ? 'Not Eligible' : `${Number(lf.level_factor).toFixed(2)}x`})
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <Button type="button" size="sm" onClick={handleCreateQuickRole} disabled={creatingQuickRole} className="h-8 bg-teal-700 text-white text-xs">
                    {creatingQuickRole ? 'Creating…' : 'Create & Select'}
                  </Button>
                </div>
              )}
              <div>
                <Label>Designation</Label>
                <Input value={form.designation} onChange={(e) => setForm({ ...form, designation: e.target.value })} placeholder={selectedRoleObj?.name || 'e.g. Senior Sales Executive'} data-testid="form-designation" />
              </div>
              <div>
                <Label>Growth Pool Level (Auto from Role)</Label>
                <Select value={form.level_grade || 'L1'} onValueChange={(v) => setForm({ ...form, level_grade: v })} disabled={!form.role}>
                  <SelectTrigger data-testid="form-level-grade"><SelectValue placeholder="Select role first" /></SelectTrigger>
                  <SelectContent>
                    {levelOptions.map(lf => (
                      <SelectItem key={lf.level_code} value={lf.level_code}>
                        {lf.level_code} — {Number(lf.level_factor) === 0 ? 'Not Eligible' : `${Number(lf.level_factor).toFixed(2)}x`}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label>Reports To</Label>
                <Select value={form.reports_to} onValueChange={(v) => setForm({ ...form, reports_to: v })}>
                  <SelectTrigger data-testid="form-reports-to"><SelectValue placeholder="Select manager" /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">No manager</SelectItem>
                    {managers.map(m => <SelectItem key={m.id} value={m.id}>{m.name} · {m.designation || m.rbac_role}</SelectItem>)}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label>Date of Joining</Label>
                <Input type="date" value={form.date_of_joining} onChange={(e) => setForm({ ...form, date_of_joining: e.target.value })} data-testid="form-doj" />
              </div>
              <div>
                <Label>Employment Type</Label>
                <Select value={form.employment_type} onValueChange={(v) => setForm({ ...form, employment_type: v })}>
                  <SelectTrigger data-testid="form-emp-type"><SelectValue /></SelectTrigger>
                  <SelectContent>{EMP_TYPES.map(t => <SelectItem key={t} value={t}>{t.replace('_', ' ')}</SelectItem>)}</SelectContent>
                </Select>
              </div>
              <div>
                <Label>Work Mode</Label>
                <Select value={form.work_mode} onValueChange={(v) => setForm({ ...form, work_mode: v })}>
                  <SelectTrigger data-testid="form-work-mode"><SelectValue /></SelectTrigger>
                  <SelectContent>{WORK_MODES.map(t => <SelectItem key={t} value={t}>{t}</SelectItem>)}</SelectContent>
                </Select>
              </div>
              <div className="md:col-span-2">
                <Label>
                  {selectedRoleObj?.requires_location ? 'Branch / Work Location *' : 'Work Location'}
                </Label>
                <Input
                  value={form.work_location}
                  onChange={(e) => setForm({ ...form, work_location: e.target.value })}
                  placeholder={selectedRoleObj?.requires_location ? 'Enter branch location (e.g. Mumbai Branch, Delhi HQ)' : 'e.g. Mumbai HQ, Bangalore office'}
                  data-testid="form-location"
                />
                {selectedRoleObj?.requires_location && (
                  <p className="text-[11px] text-amber-700 mt-1">Required for {selectedRoleObj.name} — specifies which branch this manager oversees.</p>
                )}
              </div>
            </div>

            {selectedRoleObj && (
              <Card className="p-3 bg-teal-50 border-teal-200 text-xs space-y-1.5">
                <p className="font-semibold text-teal-900">
                  {selectedRoleObj.name} — Growth Pool Level: <span className="font-mono">{form.level_grade || selectedRoleObj.growth_pool_level || 'L1'}</span>
                </p>
                <p className="text-teal-700">{selectedRoleObj.description}</p>
                <p className="text-teal-700"><strong>{selectedRoleObj.permissions?.length || 0}</strong> permissions across <strong>{selectedRoleObj.ui_modules?.length || 0}</strong> UI modules</p>
                {selectedRoleObj.reports_to_roles && selectedRoleObj.reports_to_roles.length > 0 ? (
                  <p className="text-teal-700">Reports to: <strong>{selectedRoleObj.reports_to_roles.join(', ')}</strong></p>
                ) : (
                  <p className="text-teal-700 italic">Top-level role (no manager needed)</p>
                )}
              </Card>
            )}
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4" data-testid="step-3">
            <h3 className="text-lg font-semibold flex items-center gap-2">
              <Wallet className="h-5 w-5 text-teal-700" /> Compensation &amp; Access Setup
            </h3>
            <p className="text-xs text-slate-600">
              Set the employee&apos;s monthly salary here. Indian Government deductions (PF, ESI, PT, TDS) apply automatically, and future changes require Promotion / Revision approval.
            </p>

            {/* Primary Easy Gross Salary Box */}
            <div className="p-3.5 rounded-xl bg-teal-50/70 border border-teal-200 space-y-3 text-xs">
              <div className="flex items-center justify-between flex-wrap gap-3">
                <div>
                  <Label className="text-xs font-bold text-teal-900 block">Monthly Gross Salary (₹) *</Label>
                  <p className="text-[11px] text-teal-700">Auto-splits into 50% Basic + HRA + Allowances per Policy 8.2</p>
                </div>
                <Input
                  type="number"
                  placeholder="e.g. 50000"
                  value={targetGross}
                  onChange={e => handleMonthlyGrossChange(e.target.value)}
                  className="h-9 w-44 bg-white font-mono text-sm font-bold"
                  data-testid="form-target-gross"
                />
              </div>

              {salPreview && (
                <div className="p-3 rounded-lg bg-slate-900 text-white space-y-1.5 font-mono">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div><span className="text-[10px] text-slate-400 block">Gross Pay</span><strong>₹{(salPreview.gross_monthly_inr || 0).toLocaleString('en-IN')}</strong></div>
                    <span className="text-slate-400">−</span>
                    <div><span className="text-[10px] text-rose-300 block">Govt Deductions</span><strong>₹{(salPreview.total_deductions_monthly_inr || 0).toLocaleString('en-IN')}</strong></div>
                    <span className="text-slate-400">=</span>
                    <div><span className="text-[10px] text-emerald-300 block">Take-Home Net/Mo</span><strong className="text-sm text-emerald-300">₹{(salPreview.net_in_hand_monthly_inr || 0).toLocaleString('en-IN')}</strong></div>
                    <div className="border-l border-slate-700 pl-3"><span className="text-[10px] text-sky-300 block">Annual CTC</span><strong>₹{(salPreview.ctc_annual_inr || 0).toLocaleString('en-IN')}</strong></div>
                  </div>
                  <div className="text-[10px] text-slate-300 border-t border-slate-700 pt-1 flex flex-wrap gap-3">
                    <span>PF (12%): ₹{salPreview.pf_employee_monthly_inr || 0}</span>
                    <span>ESI: ₹{salPreview.esi_employee_monthly_inr || 0} ({salPreview.esi_eligible ? 'Eligible ≤₹21k' : 'Exempt >₹21k'})</span>
                    <span>PT: ₹{salPreview.professional_tax_inr || 0}</span>
                    <span>TDS: ₹{salPreview.tds_monthly_inr || 0}</span>
                  </div>
                </div>
              )}

              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <Label className="text-xs font-semibold text-teal-900">
                    Applicable Salary Components (Uncheck what this employee doesn&apos;t need — e.g. Rent/HRA)
                  </Label>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5 pt-1">
                  <div>
                    <Label className="text-xs font-semibold text-slate-700">Basic Salary (₹) *</Label>
                    <Input
                      type="number"
                      value={salComp.basic}
                      onChange={e => setSalComp(c => ({ ...c, basic: e.target.value }))}
                      className="h-8 mt-1 bg-white"
                      data-testid="form-sal-basic"
                    />
                  </div>
                  {[
                    ['hra', 'HRA / Rent Allow. (₹)'],
                    ['conveyance', 'Conveyance (₹)'],
                    ['medical_allowance', 'Medical Allow. (₹)'],
                    ['special_allowance', 'Special Allow. (₹)'],
                    ['da', 'DA (₹)'],
                    ['retaining_allowance', 'Retaining Allow. (₹)'],
                    ['lta', 'LTA (₹)'],
                    ['other_allowances', 'Other Allow. (₹)'],
                  ].map(([k, lbl]) => {
                    const isOn = Boolean(enabledAllow[k]);
                    return (
                      <div key={k} className={!isOn ? 'opacity-65' : ''}>
                        <label className="flex items-center gap-1.5 text-xs font-medium text-slate-700 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={isOn}
                            onChange={e => toggleAllowanceField(k, e.target.checked)}
                            className="w-3.5 h-3.5 rounded text-teal-700"
                            data-testid={`form-toggle-${k}`}
                          />
                          <span>{lbl}</span>
                        </label>
                        <Input
                          type="number"
                          disabled={!isOn}
                          value={salComp[k]}
                          onChange={e => setSalComp(c => ({ ...c, [k]: e.target.value }))}
                          className="h-8 mt-1 bg-white"
                          data-testid={`form-sal-${k}`}
                        />
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>

            <h4 className="text-sm font-semibold pt-2 border-t border-slate-100">Access &amp; Security</h4>

            <Card className="p-4 bg-slate-50 border-slate-200 text-sm">
              <p className="text-slate-700"><strong>Auto-generated:</strong> A secure temporary password will be created. You can copy it after submission.</p>
              <p className="text-slate-500 text-xs mt-1">The employee will be prompted to change it on first login.</p>
            </Card>

            <label className="flex items-center gap-3 cursor-pointer p-3 hover:bg-slate-50 rounded-md">
              <input type="checkbox" checked={form.send_welcome_email} onChange={(e) => setForm({ ...form, send_welcome_email: e.target.checked })} className="w-4 h-4 rounded text-teal-700" data-testid="form-send-email" />
              <div className="flex-1">
                <p className="font-medium text-slate-800">Send welcome email</p>
                <p className="text-xs text-slate-500">Email with login link + temp password (Resend currently mocked)</p>
              </div>
              <Mail className="h-4 w-4 text-slate-400" />
            </label>

            <label className="flex items-center gap-3 cursor-pointer p-3 hover:bg-slate-50 rounded-md">
              <input type="checkbox" checked={form.require_2fa} onChange={(e) => setForm({ ...form, require_2fa: e.target.checked })} className="w-4 h-4 rounded text-leamss-red-600" data-testid="form-require-2fa" />
              <div className="flex-1">
                <p className="font-medium text-slate-800">Require 2FA on first login</p>
                <p className="text-xs text-slate-500">{selectedRoleObj?.hierarchy_level >= 3 ? 'Auto-enabled (senior role L3+)' : 'Recommended for sensitive roles'}</p>
              </div>
              <Shield className="h-4 w-4 text-leamss-red-500" />
            </label>

            {/* Summary */}
            <Card className="p-4 bg-teal-50 border-teal-200 mt-4">
              <p className="text-xs uppercase tracking-wider text-teal-700 font-semibold mb-2">Review</p>
              <div className="grid grid-cols-2 gap-2 text-sm">
                <div><span className="text-slate-500">Name:</span> <strong>{form.name}</strong></div>
                <div><span className="text-slate-500">Email:</span> <strong>{form.email}</strong></div>
                <div><span className="text-slate-500">Department:</span> <strong className="capitalize">{form.department === '__none__' ? 'No Department (Cross-Dept)' : form.department}</strong></div>
                <div><span className="text-slate-500">Role:</span> <strong>{selectedRoleObj?.name}</strong></div>
                <div><span className="text-slate-500">Type:</span> <strong>{form.employment_type.replace('_', ' ')}</strong></div>
                <div><span className="text-slate-500">Mode:</span> <strong>{form.work_mode}</strong></div>
              </div>
            </Card>
          </div>
        )}

        <div className="flex justify-between mt-6 pt-6 border-t border-slate-100">
          {step > 1 ? <Button variant="outline" onClick={back} data-testid="form-back"><ChevronLeft className="h-4 w-4 mr-1" /> Back</Button> : <div />}
          {step < 3 ? (
            <Button onClick={next} className="bg-teal-700 hover:bg-teal-800 text-white" data-testid="form-next">Next <ChevronRight className="h-4 w-4 ml-1" /></Button>
          ) : (
            <Button onClick={submit} disabled={submitting} className="bg-teal-700 hover:bg-teal-800 text-white" data-testid="form-submit">{submitting ? 'Creating...' : 'Create Employee'}</Button>
          )}
        </div>
      </Card>
    </div>
  );
}
