import React, { useEffect, useState, useCallback } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import {
  PlayCircle, CheckCircle2, Lock, FileSpreadsheet, FileText, Gift,
  TrendingUp, HandCoins, AlertTriangle, Plus, Trash2, History,
} from 'lucide-react';
import { downloadAuthenticatedFile } from '@/components/payroll/SalarySlipModal';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const WORKFLOW_STAGES = [
  { key: 'draft', label: 'Draft Payroll' },
  { key: 'calculated', label: 'Payroll Calculation' },
  { key: 'hr_reviewed', label: 'HR Review' },
  { key: 'admin_approved', label: 'Admin Approval' },
  { key: 'finalised', label: 'Payroll Finalisation' },
  { key: 'payslips_generated', label: 'Payslip Generation' },
  { key: 'processing_payment', label: 'Payment Processing' },
  { key: 'paid', label: 'Paid Status' },
];

const NEXT_STAGE = {
  draft: 'calculated',
  calculated: 'hr_reviewed',
  hr_reviewed: 'admin_approved',
  admin_approved: 'finalised',
  finalised: 'payslips_generated',
  payslips_generated: 'processing_payment',
  processing_payment: 'paid',
};

export function PayrollWorkflowTab({ auth, selectedPeriod, onRefreshParent }) {
  const [period, setPeriod] = useState(selectedPeriod || new Date().toISOString().slice(0, 7));
  const [runs, setRuns] = useState([]);
  const [busy, setBusy] = useState(false);
  const [payRef, setPayRef] = useState('');

  const loadRuns = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/payroll/runs`, auth);
      setRuns(data || []);
    } catch (e) {}
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { loadRuns(); }, [loadRuns]);
  useEffect(() => { if (selectedPeriod) setPeriod(selectedPeriod); }, [selectedPeriod]);

  const currentRun = runs.find(r => r.period === period);

  const handleInitiate = async () => {
    setBusy(true);
    try {
      await axios.post(`${API}/payroll/runs/initiate`, { period }, auth);
      toast.success(`Calculated payroll run for ${period}`);
      await loadRuns();
      if (onRefreshParent) await onRefreshParent();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Payroll calculation failed');
    } finally { setBusy(false); }
  };

  const handleAdvanceStage = async (run) => {
    const next = NEXT_STAGE[run.workflow_stage];
    if (!next) return;
    if (next === 'paid' && !payRef.trim()) {
      toast.error('Enter payment batch UTR / reference before marking Paid');
      return;
    }
    setBusy(true);
    try {
      await axios.patch(`${API}/payroll/runs/${run.id}/transition`, {
        target_stage: next,
        payment_reference: payRef.trim(),
      }, auth);
      toast.success(`Moved payroll run to: ${WORKFLOW_STAGES.find(s => s.key === next)?.label}`);
      setPayRef('');
      await loadRuns();
      if (onRefreshParent) await onRefreshParent();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Transition failed');
    } finally { setBusy(false); }
  };

  const curIdx = currentRun ? WORKFLOW_STAGES.findIndex(s => s.key === currentRun.workflow_stage) : -1;

  return (
    <div className="space-y-4">
      <Card className="p-4 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div>
            <h3 className="text-base font-bold text-slate-900">8-Stage Payroll Approval &amp; Locking Workflow</h3>
            <p className="text-xs text-slate-500">Calculates salary, LWP, joining/exit pro-rata, tax, 50% caps &amp; locks payroll upon finalisation.</p>
          </div>
          <div className="flex items-center gap-2">
            <Input type="month" value={period} onChange={e => setPeriod(e.target.value)} className="w-40" />
            <Button
              onClick={handleInitiate}
              disabled={busy || currentRun?.is_locked}
              className="bg-leamss-teal-700 hover:bg-leamss-teal-800 text-white"
              data-testid="initiate-payroll-run-btn"
            >
              <PlayCircle className="h-4 w-4 mr-1.5" />
              {currentRun ? 'Recalculate Run' : 'Initiate & Calculate'}
            </Button>
          </div>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2">
          {WORKFLOW_STAGES.map((st, idx) => {
            const done = curIdx >= idx;
            const active = curIdx === idx;
            return (
              <div
                key={st.key}
                className={`p-2 rounded-lg border text-[11px] ${
                  active ? 'bg-leamss-teal-700 text-white border-leamss-teal-800 font-bold'
                    : done ? 'bg-emerald-50 text-emerald-900 border-emerald-200 font-semibold'
                      : 'bg-slate-50 text-slate-400 border-slate-200'
                }`}
              >
                <div>{idx + 1}. {st.label}</div>
              </div>
            );
          })}
        </div>

        {currentRun && (
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex items-center justify-between flex-wrap gap-3 text-xs">
            <div className="flex flex-wrap gap-4">
              <span>Employees: <strong>{currentRun.employee_count}</strong></span>
              <span>Gross: <strong>₹{(currentRun.total_gross_inr || 0).toLocaleString('en-IN')}</strong></span>
              <span>Deductions: <strong>₹{(currentRun.total_deductions_inr || 0).toLocaleString('en-IN')}</strong></span>
              <span>Net Payable: <strong className="text-emerald-700">₹{(currentRun.total_net_inr || 0).toLocaleString('en-IN')}</strong></span>
              {currentRun.is_locked && <Badge className="bg-slate-900 text-white"><Lock className="h-3 w-3 mr-1" /> Locked</Badge>}
            </div>
            <div className="flex items-center gap-2">
              {currentRun.workflow_stage === 'processing_payment' && (
                <Input placeholder="Bank Batch UTR / Ref" value={payRef} onChange={e => setPayRef(e.target.value)} className="h-8 w-44" />
              )}
              {NEXT_STAGE[currentRun.workflow_stage] && (
                <Button size="sm" onClick={() => handleAdvanceStage(currentRun)} disabled={busy} className="bg-emerald-600 hover:bg-emerald-700 text-white" data-testid="advance-payroll-stage-btn">
                  <CheckCircle2 className="h-3.5 w-3.5 mr-1" />
                  Move to {WORKFLOW_STAGES.find(s => s.key === NEXT_STAGE[currentRun.workflow_stage])?.label}
                </Button>
              )}
            </div>
          </div>
        )}

        {currentRun?.warnings?.length > 0 && (
          <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 space-y-1 text-xs">
            <div className="font-bold text-amber-900 flex items-center gap-1.5">
              <AlertTriangle className="h-4 w-4 text-amber-600" /> Calculation Review Warnings ({currentRun.warnings.length})
            </div>
            {currentRun.warnings.map((w, i) => (
              <div key={i} className="text-amber-800">• <strong>{w.name}</strong>: {w.message}</div>
            ))}
          </div>
        )}
      </Card>

      <Card className="p-4 space-y-2">
        <h4 className="text-sm font-bold text-slate-900">All Monthly Payroll Runs</h4>
        <div className="space-y-1.5 text-xs">
          {runs.length === 0 && <p className="text-slate-400">No monthly payroll runs initiated yet.</p>}
          {runs.map(r => (
            <div key={r.id} className="p-2.5 rounded border border-slate-200 flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2">
                <strong>{r.period_label || r.period}</strong>
                <Badge className="bg-slate-100 text-slate-800">{WORKFLOW_STAGES.find(s => s.key === r.workflow_stage)?.label || r.workflow_stage}</Badge>
                {r.is_locked && <Badge className="bg-slate-900 text-white">Locked</Badge>}
              </div>
              <div className="font-mono">
                {r.employee_count} staff · Net ₹{(r.total_net_inr || 0).toLocaleString('en-IN')}
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

export function SalaryRevisionsTab({ auth, employees, structures, preselectEmployeeId, onClearPreselect, onRefreshParent }) {
  const [revisions, setRevisions] = useState([]);
  const [open, setOpen] = useState(false);
  const [applyNow, setApplyNow] = useState(true);
  const [form, setForm] = useState({
    employee_id: '', effective_date: new Date().toISOString().slice(0, 10),
    revision_reason_type: 'allowance_restructure', new_designation: '',
    basic: '30000', da: '0', retaining_allowance: '0', hra: '0',
    conveyance: '0', medical_allowance: '0', special_allowance: '0', other_allowances: '0',
    remarks: 'Allowance / Salary Breakup Update',
  });

  const load = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/payroll/revisions`, auth);
      setRevisions(data || []);
    } catch (e) {}
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);

  const selectEmp = useCallback((eid) => {
    const emp = employees.find(e => (e.id || e.user_id) === eid || e.employee_id === eid);
    if (!emp) {
      toast.error('Employee record not found in active employees list. Please select an employee from the dropdown.');
      setForm(f => ({ ...f, employee_id: '' }));
      return;
    }
    const resolvedId = emp.id || emp.user_id;
    const st = structures.find(s => s.employee_id === resolvedId);
    const c = st?.components || {};
    setForm(f => ({
      ...f,
      employee_id: resolvedId,
      new_designation: emp?.designation || '',
      basic: String(c.basic ?? 25000),
      da: String(c.da ?? 0),
      retaining_allowance: String(c.retaining_allowance ?? 0),
      hra: String(c.hra ?? 0),
      conveyance: String(c.conveyance ?? 0),
      medical_allowance: String(c.medical_allowance ?? 0),
      special_allowance: String(c.special_allowance ?? 0),
      other_allowances: String(c.other_allowances ?? 0),
    }));
  }, [structures, employees]);

  useEffect(() => {
    if (preselectEmployeeId) {
      selectEmp(preselectEmployeeId);
      setOpen(true);
      if (onClearPreselect) onClearPreselect();
    }
  }, [preselectEmployeeId, selectEmp, onClearPreselect]);

  const handleSubmit = async () => {
    if (!form.employee_id) { toast.error('Select an employee'); return; }
    try {
      const { data: created } = await axios.post(`${API}/payroll/revisions`, {
        employee_id: form.employee_id,
        effective_date: form.effective_date,
        revision_reason_type: form.revision_reason_type,
        new_designation: form.new_designation.trim() || null,
        revised_components: {
          basic: Number(form.basic) || 0, da: Number(form.da) || 0,
          retaining_allowance: Number(form.retaining_allowance) || 0, hra: Number(form.hra) || 0,
          conveyance: Number(form.conveyance) || 0, medical_allowance: Number(form.medical_allowance) || 0,
          special_allowance: Number(form.special_allowance) || 0, other_allowances: Number(form.other_allowances) || 0,
        },
        remarks: form.remarks,
      }, auth);
      let applied = false;
      if (applyNow && created?.id) {
        try {
          await axios.patch(`${API}/payroll/revisions/${created.id}/review`, { decision: 'approve', remarks: 'Approved immediately on save' }, auth);
          applied = true;
        } catch (revErr) {
          // Non-admin HR cannot self-approve; remains pending Admin approval
        }
      }
      toast.success(applied ? 'Salary / allowance changes saved & applied (recalculate any draft slips if needed)' : 'Proposal submitted for Admin approval');
      setOpen(false);
      await load();
      if (onRefreshParent) await onRefreshParent();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Failed'); }
  };

  const handleReview = async (id, decision) => {
    try {
      await axios.patch(`${API}/payroll/revisions/${id}/review`, { decision }, auth);
      toast.success(`Revision ${decision}d`);
      await load();
      if (onRefreshParent) await onRefreshParent();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Review failed'); }
  };

  return (
    <Card className="p-4 space-y-3">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-emerald-700" /> Annual Salary Review &amp; Revision History
          </h3>
          <p className="text-xs text-slate-500">New revisions take effect only from their approved Effective Date.</p>
        </div>
        <Button size="sm" onClick={() => setOpen(true)} className="bg-leamss-teal-700 hover:bg-leamss-teal-800 text-white" data-testid="propose-revision-btn">
          <Plus className="h-3.5 w-3.5 mr-1" /> Promote / Edit Allowances
        </Button>
      </div>

      <div className="space-y-2 text-xs">
        {revisions.length === 0 && <p className="text-slate-400">No salary revisions recorded yet.</p>}
        {revisions.map(r => (
          <div key={r.id} className="p-3 rounded-lg border border-slate-200 flex items-center justify-between flex-wrap gap-2">
            <div>
              <div className="flex items-center gap-2">
                <strong>{r.employee_name}</strong>
                <Badge className={r.status === 'approved' ? 'bg-emerald-100 text-emerald-800' : r.status === 'rejected' ? 'bg-rose-100 text-rose-800' : 'bg-amber-100 text-amber-800'}>{r.status}</Badge>
                <Badge className="bg-sky-100 text-sky-800">+{r.percentage_increase}%</Badge>
              </div>
              <div className="text-slate-500 mt-0.5">
                ₹{(r.existing_gross_inr || 0).toLocaleString('en-IN')} → <strong>₹{(r.revised_gross_inr || 0).toLocaleString('en-IN')}/mo</strong> · Effective {r.effective_date} · {r.remarks}
              </div>
            </div>
            {r.status === 'pending' && (
              <div className="flex gap-1.5">
                <Button size="sm" onClick={() => handleReview(r.id, 'approve')} className="bg-emerald-600 hover:bg-emerald-700 text-white h-7 text-[11px]">Approve</Button>
                <Button size="sm" variant="outline" onClick={() => handleReview(r.id, 'reject')} className="h-7 text-[11px] text-rose-700">Reject</Button>
              </div>
            )}
          </div>
        ))}
      </div>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-lg max-h-[88vh] overflow-y-auto">
          <DialogHeader><DialogTitle>Promote / Edit Allowances &amp; Salary Breakup</DialogTitle></DialogHeader>
          {(() => {
            const compKeys = ['basic', 'da', 'retaining_allowance', 'hra', 'conveyance', 'medical_allowance', 'special_allowance', 'other_allowances'];
            const revisedGross = compKeys.reduce((acc, k) => acc + (Number(form[k]) || 0), 0);
            const corePay = (Number(form.basic) || 0) + (Number(form.da) || 0) + (Number(form.retaining_allowance) || 0);
            const corePct = revisedGross > 0 ? Math.round((corePay / revisedGross) * 100) : 0;
            return (
              <div className="space-y-3 text-xs">
                <div className="p-2.5 rounded-lg bg-slate-900 text-white flex items-center justify-between font-mono">
                  <div>
                    <span className="text-[10px] text-slate-400 block">Revised Monthly Gross</span>
                    <strong className="text-sm text-emerald-300">₹{revisedGross.toLocaleString('en-IN')}</strong>
                  </div>
                  <div className="text-right">
                    <span className="text-[10px] text-slate-400 block">Basic + DA + Retaining</span>
                    <strong className={corePct >= 50 ? 'text-emerald-300' : 'text-amber-300'}>{corePct}% (Min 50%)</strong>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="font-semibold block mb-1">Reason Type</label>
                    <Select value={form.revision_reason_type} onValueChange={v => setForm({ ...form, revision_reason_type: v })}>
                      <SelectTrigger className="h-9 text-xs"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="allowance_restructure">Allowance / Rent (HRA) Change</SelectItem>
                        <SelectItem value="promotion">Promotion</SelectItem>
                        <SelectItem value="annual_appraisal">Annual Appraisal (April)</SelectItem>
                        <SelectItem value="role_change">Role / Designation Change</SelectItem>
                        <SelectItem value="increment">Performance Increment</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">New Designation (optional)</label>
                    <Input value={form.new_designation} onChange={e => setForm({ ...form, new_designation: e.target.value })} placeholder="Keep blank if unchanged" />
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="font-semibold block mb-1">Employee</label>
                    <Select value={form.employee_id} onValueChange={selectEmp}>
                      <SelectTrigger className="h-9 text-xs"><SelectValue placeholder="Choose employee" /></SelectTrigger>
                      <SelectContent>
                        {employees.map(e => (
                          <SelectItem key={e.id || e.user_id} value={e.id || e.user_id}>{e.name || e.email}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                  <div>
                    <label className="font-semibold block mb-1">Effective Date</label>
                    <Input type="date" value={form.effective_date} onChange={e => setForm({ ...form, effective_date: e.target.value })} />
                  </div>
                </div>
                <p className="text-[11px] text-slate-500">Uncheck any allowance an employee does not receive (e.g. HRA / Rent) to set it to ₹0:</p>
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="font-semibold block mb-1">Basic Salary (₹) *</label>
                    <Input type="number" value={form.basic} onChange={e => setForm({ ...form, basic: e.target.value })} />
                  </div>
                  {[
                    ['hra', 'HRA / Rent Allow.'],
                    ['conveyance', 'Conveyance'],
                    ['medical_allowance', 'Medical Allow.'],
                    ['special_allowance', 'Special Allow.'],
                    ['da', 'DA'],
                    ['retaining_allowance', 'Retaining Allow.'],
                    ['other_allowances', 'Other Allow.'],
                  ].map(([k, lbl]) => {
                    const active = (Number(form[k]) || 0) > 0;
                    return (
                      <div key={k}>
                        <label className="flex items-center gap-1.5 font-semibold mb-1 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={active}
                            onChange={e => setForm(f => ({ ...f, [k]: e.target.checked ? (f[k] && Number(f[k]) > 0 ? f[k] : '1000') : '0' }))}
                            className="w-3.5 h-3.5 rounded text-teal-700"
                          />
                          <span>{lbl} (₹)</span>
                        </label>
                        <Input type="number" value={form[k]} onChange={e => setForm({ ...form, [k]: e.target.value })} />
                      </div>
                    );
                  })}
                </div>
                <div>
                  <label className="font-semibold block mb-1">Remarks</label>
                  <Input value={form.remarks} onChange={e => setForm({ ...form, remarks: e.target.value })} />
                </div>
                <label className="flex items-center gap-2 p-2 rounded bg-teal-50 border border-teal-200 cursor-pointer text-teal-900">
                  <input type="checkbox" checked={applyNow} onChange={e => setApplyNow(e.target.checked)} className="w-3.5 h-3.5 rounded text-teal-700" />
                  <span>Approve &amp; apply immediately (Admin only; HR proposals queue for Admin sign-off)</span>
                </label>
              </div>
            );
          })()}
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={handleSubmit} className="bg-leamss-teal-700 text-white">Save Changes</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}

export function SalaryAdvancesTab({ auth }) {
  const [advances, setAdvances] = useState([]);
  const [startPeriod, setStartPeriod] = useState(new Date().toISOString().slice(0, 7));

  const load = useCallback(async () => {
    try {
      const { data } = await axios.get(`${API}/payroll/advances`, auth);
      setAdvances(data || []);
    } catch (e) {}
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);

  const handleReview = async (id, decision) => {
    try {
      await axios.patch(`${API}/payroll/advances/${id}/review`, { decision, start_period: startPeriod }, auth);
      toast.success(`Advance ${decision}d`);
      await load();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Failed'); }
  };

  const handleDisburse = async (id) => {
    try {
      await axios.patch(`${API}/payroll/advances/${id}/disburse`, {}, auth);
      toast.success('Advance marked disbursed');
      await load();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Failed'); }
  };

  return (
    <Card className="p-4 space-y-3">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
            <HandCoins className="h-4 w-4 text-leamss-orange-600" /> Salary Advance Requests &amp; Recovery Schedules (Policy 8.5)
          </h3>
          <p className="text-xs text-slate-500">Max 1 month net salary · 0% interest · Up to 6 installments · Max 1 approved advance/year.</p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span className="text-slate-600">Recovery Start Month:</span>
          <Input type="month" value={startPeriod} onChange={e => setStartPeriod(e.target.value)} className="h-8 w-36" />
        </div>
      </div>

      <div className="space-y-2 text-xs">
        {advances.length === 0 && <p className="text-slate-400">No salary advance requests yet.</p>}
        {advances.map(a => (
          <div key={a.id} className="p-3 rounded-lg border border-slate-200 space-y-2">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <strong>{a.employee_name}</strong> · ₹{(a.amount_inr || 0).toLocaleString('en-IN')} ({a.installments} EMIs, 0% int)
                <Badge className="ml-2 bg-slate-100 text-slate-800">{a.status}</Badge>
                <div className="text-slate-500 mt-0.5">
                  Balance: <strong>₹{(a.remaining_balance_inr || 0).toLocaleString('en-IN')}</strong> · Remaining Inst: {a.remaining_installments} · Reason: {a.reason}
                </div>
              </div>
              <div className="flex gap-1.5">
                {a.status === 'pending' && (
                  <>
                    <Button size="sm" onClick={() => handleReview(a.id, 'approve')} className="bg-emerald-600 text-white h-7 text-[11px]">Approve &amp; Schedule</Button>
                    <Button size="sm" variant="outline" onClick={() => handleReview(a.id, 'reject')} className="h-7 text-[11px] text-rose-700">Reject</Button>
                  </>
                )}
                {a.status === 'approved' && (
                  <Button size="sm" onClick={() => handleDisburse(a.id)} className="bg-sky-600 text-white h-7 text-[11px]">Mark Disbursed</Button>
                )}
              </div>
            </div>
            {a.schedule?.length > 0 && (
              <div className="flex flex-wrap gap-1.5 pt-1 border-t border-slate-100">
                {a.schedule.map(sc => (
                  <Badge key={sc.id} className={sc.status === 'recovered' ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-700'}>
                    #{sc.installment_no} ({sc.due_period}): ₹{sc.amount_inr} · {sc.status}
                  </Badge>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}

export function BenefitsAndTaxTab({ auth }) {
  const [benefits, setBenefits] = useState([]);
  const [declarations, setDeclarations] = useState([]);
  const [open, setOpen] = useState(false);
  const [editId, setEditId] = useState(null);
  const [bForm, setBForm] = useState({ code: '', title: '', category: 'Benefits', available: true, eligibility: '', annual_limit_inr: '0', coverage_summary: '', description: '' });

  const load = useCallback(async () => {
    try {
      const [b, td] = await Promise.all([
        axios.get(`${API}/payroll/benefits`, auth),
        axios.get(`${API}/payroll/tax-declarations`, auth),
      ]);
      setBenefits(b.data || []);
      setDeclarations(td.data || []);
    } catch (e) {}
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { load(); }, [load]);

  const saveBenefit = async () => {
    const payload = { ...bForm, annual_limit_inr: Number(bForm.annual_limit_inr) || 0 };
    try {
      if (editId) await axios.put(`${API}/payroll/benefits/${editId}`, payload, auth);
      else await axios.post(`${API}/payroll/benefits`, payload, auth);
      toast.success('Benefit saved');
      setOpen(false);
      await load();
    } catch (e) { toast.error('Failed to save benefit'); }
  };

  const deleteBenefit = async (id) => {
    try { await axios.delete(`${API}/payroll/benefits/${id}`, auth); toast.success('Deleted'); await load(); } catch (e) {}
  };

  const reviewTax = async (empId, fy, decision) => {
    try {
      await axios.patch(`${API}/payroll/tax-declarations/${empId}/review?financial_year=${fy}&decision=${decision}`, {}, auth);
      toast.success(`Declaration ${decision}d`);
      await load();
    } catch (e) { toast.error('Review failed'); }
  };

  return (
    <div className="space-y-4">
      <Card className="p-4 space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
            <Gift className="h-4 w-4 text-leamss-teal-700" /> Company Benefits Administration
          </h3>
          <Button size="sm" onClick={() => { setEditId(null); setBForm({ code: `ben_${Date.now()}`, title: '', category: 'Benefits', available: true, eligibility: '', annual_limit_inr: '0', coverage_summary: '', description: '' }); setOpen(true); }} className="bg-leamss-teal-700 text-white">
            <Plus className="h-3.5 w-3.5 mr-1" /> Add Benefit
          </Button>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {benefits.map(b => (
            <div key={b.id} className="p-3 rounded-lg border border-slate-200 space-y-1">
              <div className="flex items-center justify-between">
                <strong className="text-sm text-slate-900">{b.title}</strong>
                <div className="flex items-center gap-1.5">
                  <Badge className={b.available ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-500'}>{b.available ? 'Active' : 'Disabled'}</Badge>
                  <Button size="sm" variant="outline" className="h-6 text-[10px]" onClick={() => { setEditId(b.id); setBForm({ ...b, annual_limit_inr: String(b.annual_limit_inr || 0) }); setOpen(true); }}>Edit</Button>
                  <Button size="sm" variant="ghost" className="h-6 px-1.5 text-rose-600" onClick={() => deleteBenefit(b.id)}><Trash2 className="h-3 w-3" /></Button>
                </div>
              </div>
              <div className="text-slate-600">{b.coverage_summary}</div>
              <div className="text-[11px] text-slate-500">Eligibility: {b.eligibility}</div>
            </div>
          ))}
        </div>
      </Card>

      <Card className="p-4 space-y-2">
        <h4 className="text-sm font-bold text-slate-900">Employee Tax Declarations &amp; Regime Choices</h4>
        <div className="space-y-1.5 text-xs">
          {declarations.length === 0 && <p className="text-slate-400">No tax declarations submitted yet.</p>}
          {declarations.map(d => (
            <div key={d.id} className="p-2.5 rounded border border-slate-200 flex items-center justify-between flex-wrap gap-2">
              <div>
                <strong>{d.employee_name}</strong> · FY {d.financial_year} · <Badge className="bg-sky-100 text-sky-800 uppercase">{d.tax_regime} regime</Badge> · 80C ₹{(d.sec_80c_inr || 0).toLocaleString('en-IN')} · Est Monthly TDS: <strong>₹{(d.estimated_tax?.monthly_tds_inr || 0).toLocaleString('en-IN')}</strong>
              </div>
              <div className="flex items-center gap-1.5">
                <Badge className={d.status === 'approved' ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'}>{d.status}</Badge>
                {d.status === 'submitted' && (
                  <>
                    <Button size="sm" onClick={() => reviewTax(d.employee_id, d.financial_year, 'approve')} className="h-7 text-[11px] bg-emerald-600 text-white">Approve</Button>
                    <Button size="sm" variant="outline" onClick={() => reviewTax(d.employee_id, d.financial_year, 'reject')} className="h-7 text-[11px] text-rose-700">Reject</Button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      </Card>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader><DialogTitle>{editId ? 'Edit Company Benefit' : 'Add Company Benefit'}</DialogTitle></DialogHeader>
          <div className="space-y-2.5 text-xs">
            <div><label className="font-semibold block mb-1">Title</label><Input value={bForm.title} onChange={e => setBForm({ ...bForm, title: e.target.value })} /></div>
            <div className="grid grid-cols-2 gap-2">
              <div><label className="font-semibold block mb-1">Category</label><Input value={bForm.category} onChange={e => setBForm({ ...bForm, category: e.target.value })} /></div>
              <div><label className="font-semibold block mb-1">Annual Limit (₹)</label><Input type="number" value={bForm.annual_limit_inr} onChange={e => setBForm({ ...bForm, annual_limit_inr: e.target.value })} /></div>
            </div>
            <div><label className="font-semibold block mb-1">Eligibility</label><Input value={bForm.eligibility} onChange={e => setBForm({ ...bForm, eligibility: e.target.value })} /></div>
            <div><label className="font-semibold block mb-1">Coverage Summary</label><Input value={bForm.coverage_summary} onChange={e => setBForm({ ...bForm, coverage_summary: e.target.value })} /></div>
            <label className="flex items-center gap-2"><input type="checkbox" checked={bForm.available} onChange={e => setBForm({ ...bForm, available: e.target.checked })} /> Available to Employees</label>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
            <Button onClick={saveBenefit} className="bg-leamss-teal-700 text-white">Save</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

const REPORT_TYPES = [
  ['monthly_register', 'Monthly Payroll Register'],
  ['employee_wise', 'Employee-wise Salary Report'],
  ['department_wise', 'Department-wise Salary Report'],
  ['pf', 'PF Report (EPFO)'],
  ['esi', 'ESI Report (ESIC)'],
  ['professional_tax', 'Professional Tax Report'],
  ['tds', 'TDS Income Tax Report'],
  ['gratuity', 'Gratuity Liability Report'],
  ['salary_advance', 'Salary Advance Report'],
  ['annual_statement', 'Annual Salary Statement'],
];

export function ReportsAndAuditTab({ auth, selectedPeriod }) {
  const [reportType, setReportType] = useState('monthly_register');
  const [period, setPeriod] = useState(selectedPeriod || '');
  const [reportData, setReportData] = useState(null);
  const [auditLogs, setAuditLogs] = useState([]);

  const loadReport = useCallback(async () => {
    try {
      const qs = period ? `?period=${period}` : '';
      const [rep, aud] = await Promise.all([
        axios.get(`${API}/payroll/reports/${reportType}${qs}`, auth),
        axios.get(`${API}/payroll/audit-logs?limit=50`, auth),
      ]);
      setReportData(rep.data);
      setAuditLogs(aud.data || []);
    } catch (e) {}
  }, [reportType, period]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { loadReport(); }, [loadReport]);

  const handleExport = async (fmt) => {
    try {
      const qs = `?export=${fmt}${period ? `&period=${period}` : ''}`;
      await downloadAuthenticatedFile(`/payroll/reports/${reportType}${qs}`, `LEAMSS-${reportType}-${period || 'all'}.${fmt}`);
      toast.success(`Exported ${fmt.toUpperCase()} report`);
    } catch (e) { toast.error(e.message || 'Export failed'); }
  };

  return (
    <div className="space-y-4">
      <Card className="p-4 space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <h3 className="text-base font-bold text-slate-900">Payroll Compliance &amp; Statutory Reports</h3>
          <div className="flex items-center gap-2 flex-wrap">
            <Select value={reportType} onValueChange={setReportType}>
              <SelectTrigger className="w-60 h-9 text-xs" data-testid="report-type-select"><SelectValue /></SelectTrigger>
              <SelectContent>
                {REPORT_TYPES.map(([val, lbl]) => <SelectItem key={val} value={val}>{lbl}</SelectItem>)}
              </SelectContent>
            </Select>
            <Input type="month" value={period} onChange={e => setPeriod(e.target.value)} className="w-40 h-9" />
            <Button size="sm" variant="outline" onClick={() => handleExport('xlsx')} data-testid="export-report-xlsx-btn">
              <FileSpreadsheet className="h-3.5 w-3.5 mr-1 text-emerald-700" /> Excel
            </Button>
            <Button size="sm" onClick={() => handleExport('pdf')} className="bg-leamss-teal-700 text-white" data-testid="export-report-pdf-btn">
              <FileText className="h-3.5 w-3.5 mr-1" /> PDF
            </Button>
          </div>
        </div>

        <div className="overflow-x-auto max-h-80 border rounded">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-slate-50 border-b text-slate-700 text-left">
                {(reportData?.headers || []).map((h, i) => <th key={i} className="p-2 whitespace-nowrap">{h}</th>)}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {(reportData?.rows || []).length === 0 ? (
                <tr><td className="p-4 text-center text-slate-400" colSpan={15}>No records for selected filters.</td></tr>
              ) : (
                reportData.rows.map((r, rIdx) => (
                  <tr key={rIdx} className="hover:bg-slate-50">
                    {r.map((cell, cIdx) => <td key={cIdx} className="p-2 whitespace-nowrap">{String(cell ?? '—')}</td>)}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>

      <Card className="p-4 space-y-2">
        <h4 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
          <History className="h-4 w-4 text-slate-600" /> Payroll Audit Trail (Latest {auditLogs.length})
        </h4>
        <div className="max-h-56 overflow-y-auto space-y-1 text-xs">
          {auditLogs.map(log => (
            <div key={log.id} className="p-2 rounded bg-slate-50 border border-slate-100 flex items-center justify-between gap-2">
              <div>
                <Badge className="bg-slate-200 text-slate-800 mr-2 text-[10px]">{log.action}</Badge>
                <span className="text-slate-700">{log.entity_type} ({String(log.entity_id).slice(0, 12)})</span>
              </div>
              <span className="text-slate-400 text-[11px]">{log.actor_name} · {String(log.created_at || '').slice(0, 19).replace('T', ' ')}</span>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}
