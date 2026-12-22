import React, { useEffect, useState, useCallback } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { ShieldCheck, BookOpen, Save, Send, Eye, History, Calculator } from 'lucide-react';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

export function StatutoryComplianceTab({ auth, onConfigUpdated }) {
  const [cfg, setCfg] = useState(null);
  const [history, setHistory] = useState([]);
  const [gratuityList, setGratuityList] = useState([]);
  const [bonusList, setBonusList] = useState([]);
  const [saving, setSaving] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const [cur, hist, grat, bon] = await Promise.all([
        axios.get(`${API}/payroll/statutory-settings`, auth),
        axios.get(`${API}/payroll/statutory-settings/history`, auth),
        axios.get(`${API}/payroll/gratuity/estimates`, auth),
        axios.get(`${API}/payroll/statutory-bonus/estimates`, auth),
      ]);
      setCfg({
        ...cur.data,
        effective_from: cur.data?.effective_from || new Date().toISOString().slice(0, 10),
      });
      setHistory(hist.data || []);
      setGratuityList(grat.data || []);
      setBonusList(bon.data || []);
    } catch (e) {
      toast.error('Failed to load statutory configuration');
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { loadData(); }, [loadData]);

  const handleSaveNewVersion = async () => {
    if (!cfg) return;
    setSaving(true);
    try {
      await axios.post(`${API}/payroll/statutory-settings`, {
        effective_from: cfg.effective_from,
        financial_year: cfg.financial_year,
        working_day_basis: cfg.working_day_basis,
        wage_code_50_rule_enabled: Boolean(cfg.wage_code_50_rule_enabled),
        wage_code_min_pct: Number(cfg.wage_code_min_pct) || 50,
        max_deduction_cap_pct: Number(cfg.max_deduction_cap_pct) || 50,
        company_info: cfg.company_info || {},
        pf: cfg.pf || {},
        esi: cfg.esi || {},
        professional_tax: cfg.professional_tax || {},
        income_tax: cfg.income_tax || {},
        gratuity: cfg.gratuity || {},
        statutory_bonus: cfg.statutory_bonus || {},
        advance_policy: cfg.advance_policy || {},
      }, auth);
      toast.success(`Published statutory settings version effective from ${cfg.effective_from}. Past payslips remain unchanged.`);
      await loadData();
      if (onConfigUpdated) await onConfigUpdated();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to save statutory settings');
    } finally {
      setSaving(false);
    }
  };

  if (!cfg) return <Card className="p-6 text-sm text-slate-500">Loading statutory configuration…</Card>;

  return (
    <div className="space-y-4">
      <Card className="p-4 border-slate-200 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div>
            <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-leamss-teal-700" />
              Statutory Compliance Rules (Effective-Dated &amp; Historical Safe)
            </h3>
            <p className="text-xs text-slate-500">
              Updates create a new version with an Effective From date — historical payslips always keep their original rates.
            </p>
          </div>
          <Button onClick={handleSaveNewVersion} disabled={saving} className="bg-leamss-teal-700 hover:bg-leamss-teal-800 text-white" data-testid="save-statutory-btn">
            <Save className="h-3.5 w-3.5 mr-1.5" /> {saving ? 'Saving…' : 'Save New Effective Version'}
          </Button>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-5 gap-3 text-xs">
          <div>
            <label className="font-semibold text-slate-600 block mb-1">Effective From</label>
            <Input type="date" value={cfg.effective_from || ''} onChange={e => setCfg({ ...cfg, effective_from: e.target.value })} />
          </div>
          <div>
            <label className="font-semibold text-slate-600 block mb-1">Financial Year</label>
            <Input value={cfg.financial_year || ''} onChange={e => setCfg({ ...cfg, financial_year: e.target.value })} />
          </div>
          <div>
            <label className="font-semibold text-slate-600 block mb-1">Working-Day Basis</label>
            <Select value={cfg.working_day_basis || 'calendar_days'} onValueChange={v => setCfg({ ...cfg, working_day_basis: v })}>
              <SelectTrigger className="h-9 text-xs"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="calendar_days">Calendar Days (28-31)</SelectItem>
                <SelectItem value="fixed_30">Fixed 30 Days</SelectItem>
                <SelectItem value="fixed_26">Fixed 26 Days</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div>
            <label className="font-semibold text-slate-600 block mb-1">50% Wage Code Rule</label>
            <label className="flex items-center gap-2 h-9 px-2.5 border rounded bg-slate-50 cursor-pointer">
              <input
                type="checkbox"
                checked={Boolean(cfg.wage_code_50_rule_enabled)}
                onChange={e => setCfg({ ...cfg, wage_code_50_rule_enabled: e.target.checked })}
              />
              <span>Enforce Min {cfg.wage_code_min_pct || 50}%</span>
            </label>
          </div>
          <div>
            <label className="font-semibold text-slate-600 block mb-1">Policy 8.4 Max Ded (%)</label>
            <Input type="number" value={cfg.max_deduction_cap_pct ?? 50} onChange={e => setCfg({ ...cfg, max_deduction_cap_pct: Number(e.target.value) })} />
          </div>
        </div>

        {/* PF, ESI, PT, Gratuity, Bonus Grid */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
          <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50 space-y-2">
            <div className="font-bold text-slate-800 flex items-center justify-between">
              <span>EPFO Provident Fund (PF)</span>
              <input type="checkbox" checked={cfg.pf?.enabled !== false} onChange={e => setCfg({ ...cfg, pf: { ...cfg.pf, enabled: e.target.checked } })} />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="text-[10px] text-slate-500">Wage Cap (₹)</label>
                <Input type="number" className="h-8" value={cfg.pf?.wage_ceiling_inr ?? 15000} onChange={e => setCfg({ ...cfg, pf: { ...cfg.pf, wage_ceiling_inr: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Emp PF %</label>
                <Input type="number" step="0.1" className="h-8" value={cfg.pf?.employee_pct ?? 12} onChange={e => setCfg({ ...cfg, pf: { ...cfg.pf, employee_pct: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Empr PF %</label>
                <Input type="number" step="0.1" className="h-8" value={cfg.pf?.employer_pct ?? 12} onChange={e => setCfg({ ...cfg, pf: { ...cfg.pf, employer_pct: Number(e.target.value) } })} />
              </div>
            </div>
          </div>

          <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50 space-y-2">
            <div className="font-bold text-slate-800 flex items-center justify-between">
              <span>ESIC (Employee State Insurance)</span>
              <input type="checkbox" checked={cfg.esi?.enabled !== false} onChange={e => setCfg({ ...cfg, esi: { ...cfg.esi, enabled: e.target.checked } })} />
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="text-[10px] text-slate-500">Ceiling (₹)</label>
                <Input type="number" className="h-8" value={cfg.esi?.gross_ceiling_inr ?? 21000} onChange={e => setCfg({ ...cfg, esi: { ...cfg.esi, gross_ceiling_inr: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Emp ESI %</label>
                <Input type="number" step="0.05" className="h-8" value={cfg.esi?.employee_pct ?? 0.75} onChange={e => setCfg({ ...cfg, esi: { ...cfg.esi, employee_pct: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Empr ESI %</label>
                <Input type="number" step="0.05" className="h-8" value={cfg.esi?.employer_pct ?? 3.25} onChange={e => setCfg({ ...cfg, esi: { ...cfg.esi, employer_pct: Number(e.target.value) } })} />
              </div>
            </div>
          </div>

          <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50 space-y-2">
            <div className="font-bold text-slate-800 flex items-center justify-between">
              <span>Maharashtra Professional Tax</span>
              <input type="checkbox" checked={cfg.professional_tax?.enabled !== false} onChange={e => setCfg({ ...cfg, professional_tax: { ...cfg.professional_tax, enabled: e.target.checked } })} />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="text-[10px] text-slate-500">Feb Tax (₹)</label>
                <Input type="number" className="h-8" value={cfg.professional_tax?.feb_amount_inr ?? 300} onChange={e => setCfg({ ...cfg, professional_tax: { ...cfg.professional_tax, feb_amount_inr: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Female Exempt ≤ (₹)</label>
                <Input type="number" className="h-8" value={cfg.professional_tax?.female_exempt_upto_inr ?? 25000} onChange={e => setCfg({ ...cfg, professional_tax: { ...cfg.professional_tax, female_exempt_upto_inr: Number(e.target.value) } })} />
              </div>
            </div>
          </div>
        </div>

        {/* Gratuity + Statutory Bonus + Tax Config */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          <div className="p-3 rounded-lg border border-slate-200 space-y-2">
            <div className="font-bold text-slate-800">Gratuity Rules (Payment of Gratuity Act)</div>
            <div className="grid grid-cols-4 gap-2">
              <div>
                <label className="text-[10px] text-slate-500">Continuous Yrs</label>
                <Input type="number" step="0.5" className="h-8" value={cfg.gratuity?.continuous_service_years ?? 5} onChange={e => setCfg({ ...cfg, gratuity: { ...cfg.gratuity, continuous_service_years: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Fixed-Term Yrs</label>
                <Input type="number" step="0.5" className="h-8" value={cfg.gratuity?.fixed_term_service_years ?? 1} onChange={e => setCfg({ ...cfg, gratuity: { ...cfg.gratuity, fixed_term_service_years: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Formula (15/26)</label>
                <Input disabled className="h-8 bg-slate-50" value={`${cfg.gratuity?.formula_numerator ?? 15}/${cfg.gratuity?.formula_denominator ?? 26}`} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Max Cap (₹)</label>
                <Input type="number" className="h-8" value={cfg.gratuity?.max_gratuity_inr ?? 2000000} onChange={e => setCfg({ ...cfg, gratuity: { ...cfg.gratuity, max_gratuity_inr: Number(e.target.value) } })} />
              </div>
            </div>
          </div>

          <div className="p-3 rounded-lg border border-slate-200 space-y-2">
            <div className="font-bold text-slate-800">Statutory Bonus &amp; Income Tax</div>
            <div className="grid grid-cols-4 gap-2">
              <div>
                <label className="text-[10px] text-slate-500">Bonus Ceiling (₹)</label>
                <Input type="number" className="h-8" value={cfg.statutory_bonus?.gross_eligibility_ceiling_inr ?? 21000} onChange={e => setCfg({ ...cfg, statutory_bonus: { ...cfg.statutory_bonus, gross_eligibility_ceiling_inr: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Bonus Rate (%)</label>
                <Input type="number" step="0.01" className="h-8" value={cfg.statutory_bonus?.default_bonus_pct ?? 8.33} onChange={e => setCfg({ ...cfg, statutory_bonus: { ...cfg.statutory_bonus, default_bonus_pct: Number(e.target.value) } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">New Reg Std Ded</label>
                <Input type="number" className="h-8" value={cfg.income_tax?.new_regime?.standard_deduction_inr ?? 75000} onChange={e => setCfg({ ...cfg, income_tax: { ...cfg.income_tax, new_regime: { ...cfg.income_tax?.new_regime, standard_deduction_inr: Number(e.target.value) } } })} />
              </div>
              <div>
                <label className="text-[10px] text-slate-500">Tax Cess (%)</label>
                <Input type="number" step="0.5" className="h-8" value={cfg.income_tax?.cess_pct ?? 4} onChange={e => setCfg({ ...cfg, income_tax: { ...cfg.income_tax, cess_pct: Number(e.target.value) } })} />
              </div>
            </div>
          </div>
        </div>
      </Card>

      {/* Gratuity & Statutory Bonus Live Estimate Tables */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card className="p-4 space-y-2">
          <h4 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
            <Calculator className="h-4 w-4 text-emerald-700" /> Employee Gratuity Estimates
          </h4>
          <div className="overflow-x-auto max-h-64">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-slate-50 text-slate-600 text-left">
                  <th className="p-2">Employee</th><th className="p-2">DOJ</th><th className="p-2">Yrs</th><th className="p-2">Eligible</th><th className="p-2 text-right">Accrued Est.</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {gratuityList.map(g => (
                  <tr key={g.employee_id}>
                    <td className="p-2 font-medium">{g.name}</td>
                    <td className="p-2 text-slate-500">{g.date_of_joining || '—'}</td>
                    <td className="p-2">{g.service_years_exact}</td>
                    <td className="p-2"><Badge className={g.eligible ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-600'}>{g.eligible ? 'Eligible' : `< ${g.required_years}y`}</Badge></td>
                    <td className="p-2 text-right font-mono font-semibold">₹{(g.accrued_estimate_inr || 0).toLocaleString('en-IN')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card className="p-4 space-y-2">
          <h4 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
            <Calculator className="h-4 w-4 text-sky-700" /> Statutory Bonus Eligibility ({bonusList.filter(b => b.eligible).length} Eligible)
          </h4>
          <div className="overflow-x-auto max-h-64">
            <table className="w-full text-xs">
              <thead>
                <tr className="bg-slate-50 text-slate-600 text-left">
                  <th className="p-2">Employee</th><th className="p-2">Gross</th><th className="p-2">Eligible</th><th className="p-2 text-right">Annual Bonus ({cfg.statutory_bonus?.default_bonus_pct || 8.33}%)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {bonusList.map(b => (
                  <tr key={b.employee_id}>
                    <td className="p-2 font-medium">{b.name}</td>
                    <td className="p-2 font-mono">₹{(b.fixed_gross_inr || 0).toLocaleString('en-IN')}</td>
                    <td className="p-2"><Badge className={b.eligible ? 'bg-sky-100 text-sky-800' : 'bg-slate-100 text-slate-500'}>{b.eligible ? 'Eligible' : 'Above ₹21k'}</Badge></td>
                    <td className="p-2 text-right font-mono font-semibold">₹{(b.annual_bonus_inr || 0).toLocaleString('en-IN')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      {/* Historical Versions */}
      <Card className="p-4 space-y-2">
        <h4 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
          <History className="h-4 w-4 text-slate-600" /> Statutory Configuration History ({history.length})
        </h4>
        <div className="space-y-1.5 text-xs">
          {history.map(h => {
            const todayIso = new Date().toISOString().slice(0, 10);
            const isSuperseded = h.status === 'superseded';
            const isScheduled = !isSuperseded && h.effective_from > todayIso;
            const isActiveCurrent = cfg?.id === h.id;
            return (
              <div key={h.id} className={`p-2 rounded border flex items-center justify-between flex-wrap gap-2 ${isActiveCurrent ? 'border-teal-300 bg-teal-50/40' : 'border-slate-200'}`}>
                <div className="flex items-center flex-wrap gap-1.5">
                  <Badge className="bg-slate-100 text-slate-800">v{h.version}</Badge>
                  {isActiveCurrent && <Badge className="bg-emerald-100 text-emerald-800">Active Now</Badge>}
                  {isScheduled && <Badge className="bg-blue-100 text-blue-800">Scheduled</Badge>}
                  {isSuperseded && <Badge className="bg-slate-100 text-slate-500">Superseded</Badge>}
                  <span>
                    <strong>Effective {h.effective_from}</strong> · FY {h.financial_year} ·{' '}
                    {h.pf?.enabled === false ? 'PF Off' : `PF ${h.pf?.employee_pct}%/${h.pf?.employer_pct}% (cap ₹${h.pf?.wage_ceiling_inr})`} ·{' '}
                    {h.esi?.enabled === false ? 'ESI Off' : `ESI ≤₹${h.esi?.gross_ceiling_inr}`} ·{' '}
                    {h.professional_tax?.enabled === false ? 'PT Off' : 'PT On'} · Cap {h.max_deduction_cap_pct}%
                  </span>
                </div>
                <span className="text-[11px] text-slate-400">By {h.created_by_name || 'System'}</span>
              </div>
            );
          })}
        </div>
      </Card>
    </div>
  );
}

export function Policy8ManagementTab({ auth }) {
  const [data, setData] = useState(null);
  const [title, setTitle] = useState('');
  const [sections, setSections] = useState([]);
  const [changeNotes, setChangeNotes] = useState('');
  const [previewOpen, setPreviewOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  const loadPolicy = useCallback(async () => {
    try {
      const { data: res } = await axios.get(`${API}/payroll/policy8`, auth);
      setData(res);
      const src = res.draft || res.published;
      setTitle(src?.title || 'Policy 8 — LEAMSS Payroll, Statutory Benefits & Compensation Governance');
      setSections(src?.sections || []);
      setChangeNotes(res.draft?.change_notes || '');
    } catch (e) {
      toast.error('Failed to load Policy 8');
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { loadPolicy(); }, [loadPolicy]);

  const handleSaveDraft = async () => {
    setSaving(true);
    try {
      await axios.post(`${API}/payroll/policy8/draft`, { title, sections, change_notes: changeNotes }, auth);
      toast.success('Policy 8 draft saved');
      await loadPolicy();
    } catch (e) { toast.error('Failed to save draft'); }
    finally { setSaving(false); }
  };

  const handlePublish = async () => {
    setSaving(true);
    try {
      await axios.post(`${API}/payroll/policy8/publish`, { title, sections, change_notes: changeNotes }, auth);
      toast.success('Published new Policy 8 version to Employee Portal');
      setChangeNotes('');
      await loadPolicy();
    } catch (e) { toast.error('Failed to publish Policy 8'); }
    finally { setSaving(false); }
  };

  return (
    <div className="space-y-4">
      <Card className="p-4 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div>
            <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
              <BookOpen className="h-4 w-4 text-leamss-teal-700" />
              Policy 8 Editor &amp; Publishing
              {data?.published && <Badge className="bg-emerald-100 text-emerald-800">{data.published.version_label} Published</Badge>}
              {data?.draft && <Badge className="bg-amber-100 text-amber-800">Draft Pending</Badge>}
            </h3>
            <p className="text-xs text-slate-500">Employees see only the latest published version.</p>
          </div>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => setPreviewOpen(true)}>
              <Eye className="h-3.5 w-3.5 mr-1" /> Preview
            </Button>
            <Button variant="outline" size="sm" onClick={handleSaveDraft} disabled={saving}>
              <Save className="h-3.5 w-3.5 mr-1" /> Save Draft
            </Button>
            <Button size="sm" onClick={handlePublish} disabled={saving} className="bg-emerald-600 hover:bg-emerald-700 text-white" data-testid="publish-policy8-btn">
              <Send className="h-3.5 w-3.5 mr-1" /> Publish New Version
            </Button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          <div>
            <label className="font-semibold text-slate-600 block mb-1">Policy Title</label>
            <Input value={title} onChange={e => setTitle(e.target.value)} />
          </div>
          <div>
            <label className="font-semibold text-slate-600 block mb-1">Version Change Summary</label>
            <Input placeholder="e.g. Updated PT Feb slab & 50% Wage Code wording" value={changeNotes} onChange={e => setChangeNotes(e.target.value)} />
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {sections.map((sec, idx) => (
            <div key={sec.code} className="p-3 rounded-lg border border-slate-200 bg-slate-50/50 space-y-1.5">
              <div className="font-bold text-xs text-leamss-teal-800">{sec.code} {sec.title}</div>
              <Textarea
                rows={4}
                className="text-xs bg-white"
                value={sec.content}
                onChange={e => setSections(prev => prev.map((s, i) => i === idx ? { ...s, content: e.target.value } : s))}
              />
            </div>
          ))}
        </div>
      </Card>

      <Card className="p-4 space-y-2">
        <h4 className="text-sm font-bold text-slate-900">Published Policy 8 Version History</h4>
        <div className="space-y-1.5 text-xs">
          {(data?.history || []).map(h => (
            <div key={h.id} className="p-2 rounded border border-slate-200 flex items-center justify-between">
              <div>
                <Badge className="bg-emerald-100 text-emerald-800 mr-2">{h.version_label}</Badge>
                <strong>{h.change_notes}</strong>
              </div>
              <span className="text-slate-500">Published {String(h.published_at || '').slice(0, 10)} by {h.published_by_name}</span>
            </div>
          ))}
        </div>
      </Card>

      <Dialog open={previewOpen} onOpenChange={setPreviewOpen}>
        <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
          <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
          <div className="space-y-3 text-xs">
            {sections.map(sec => (
              <div key={sec.code} className="p-3 rounded border border-slate-200">
                <div className="font-bold text-sm text-leamss-teal-900 mb-1">{sec.code} {sec.title}</div>
                <pre className="whitespace-pre-wrap font-sans text-slate-700 leading-relaxed">{sec.content}</pre>
              </div>
            ))}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
