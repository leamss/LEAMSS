import React, { useEffect, useState, useCallback } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  Download, Eye, Receipt, Shield, HandCoins, Gift, TrendingUp, BookOpen,
  FileSpreadsheet, FileText, Calculator, Calendar,
} from 'lucide-react';
import SalarySlipModal, { downloadAuthenticatedFile, downloadAuthenticatedPayslipPdf } from '@/components/payroll/SalarySlipModal';
import PayrollPeriodCalendar from '@/components/payroll/PayrollPeriodCalendar';

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;

const fmtINR = (n) => {
  if (n === null || n === undefined) return '0';
  return new Intl.NumberFormat('en-IN').format(Math.round(Number(n)));
};

const STATUS_BADGE = {
  draft: 'bg-slate-100 text-slate-600',
  approved: 'bg-sky-100 text-sky-700',
  paid: 'bg-emerald-100 text-emerald-700',
};

const SUB_TABS = [
  { id: 'payslips', label: 'Payslips & Annual Statement', icon: Receipt },
  { id: 'structure', label: 'Current Salary Structure', icon: Shield },
  { id: 'advances', label: 'Salary Advances', icon: HandCoins },
  { id: 'tax', label: 'Tax Declarations', icon: Calculator },
  { id: 'benefits', label: 'Company Benefits', icon: Gift },
  { id: 'revisions', label: 'Revision History', icon: TrendingUp },
  { id: 'policy8', label: 'Policy 8', icon: BookOpen },
];

export default function MySalaryPortal({ payslips = [], onOpenSlip }) {
  const [subTab, setSubTab] = useState('payslips');
  const [summary, setSummary] = useState(null);
  const [advData, setAdvData] = useState(null);
  const [annualStmt, setAnnualStmt] = useState(null);
  const [fyFilter, setFyFilter] = useState('2026-27');
  const [monthFilter, setMonthFilter] = useState('');
  const [yearFilter, setYearFilter] = useState('all');
  const [localSlipId, setLocalSlipId] = useState(null);

  // Advance Request Form
  const [advAmt, setAdvAmt] = useState('');
  const [advInst, setAdvInst] = useState('3');
  const [advReason, setAdvReason] = useState('');
  const [submittingAdv, setSubmittingAdv] = useState(false);

  // Tax Declaration Form
  const [taxForm, setTaxForm] = useState({
    financial_year: '2025-26',
    tax_regime: 'new',
    sec_80c_inr: '0',
    sec_80d_inr: '0',
    hra_exemption_inr: '0',
    nps_80ccd_inr: '0',
    home_loan_interest_inr: '0',
    other_exemptions_inr: '0',
  });
  const [savingTax, setSavingTax] = useState(false);

  const token = localStorage.getItem('token');
  const auth = { headers: { Authorization: `Bearer ${token}` } };

  const loadPortal = useCallback(async () => {
    try {
      const [sumRes, advRes] = await Promise.all([
        axios.get(`${API}/payroll/my-summary`, auth),
        axios.get(`${API}/payroll/advances/me`, auth),
      ]);
      setSummary(sumRes.data);
      setAdvData(advRes.data);
      const fy = sumRes.data?.financial_year || '2025-26';
      setFyFilter(fy);
      if (sumRes.data?.tax_declaration) {
        const td = sumRes.data.tax_declaration;
        setTaxForm({
          financial_year: td.financial_year || fy,
          tax_regime: td.tax_regime || 'new',
          sec_80c_inr: String(td.sec_80c_inr ?? 0),
          sec_80d_inr: String(td.sec_80d_inr ?? 0),
          hra_exemption_inr: String(td.hra_exemption_inr ?? 0),
          nps_80ccd_inr: String(td.nps_80ccd_inr ?? 0),
          home_loan_interest_inr: String(td.home_loan_interest_inr ?? 0),
          other_exemptions_inr: String(td.other_exemptions_inr ?? 0),
        });
      } else {
        setTaxForm(f => ({ ...f, financial_year: fy }));
      }
      const annRes = await axios.get(`${API}/payroll/annual-statement?financial_year=${fy}`, auth);
      setAnnualStmt(annRes.data);
    } catch (e) {}
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { loadPortal(); }, [loadPortal]);

  const loadAnnual = async (fy) => {
    setFyFilter(fy);
    try {
      const { data } = await axios.get(`${API}/payroll/annual-statement?financial_year=${fy}`, auth);
      setAnnualStmt(data);
    } catch (e) {}
  };

  const openSlip = (id) => {
    if (onOpenSlip) onOpenSlip(id);
    else setLocalSlipId(id);
  };

  const handleDownloadPdf = async (id, period) => {
    try {
      await downloadAuthenticatedPayslipPdf(id, period);
      toast.success('Salary slip PDF downloaded');
    } catch (e) { toast.error(e.message || 'Download failed'); }
  };

  const handleSubmitAdvance = async () => {
    setSubmittingAdv(true);
    try {
      await axios.post(`${API}/payroll/advances`, {
        amount_inr: Number(advAmt) || 0,
        installments: Number(advInst) || 1,
        reason: advReason,
      }, auth);
      toast.success('Salary advance request submitted for HR/Admin approval');
      setAdvAmt('');
      setAdvReason('');
      await loadPortal();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Advance request failed'); }
    finally { setSubmittingAdv(false); }
  };

  const handleSaveTax = async () => {
    setSavingTax(true);
    try {
      await axios.post(`${API}/payroll/tax-declarations`, {
        financial_year: taxForm.financial_year,
        tax_regime: taxForm.tax_regime,
        sec_80c_inr: Number(taxForm.sec_80c_inr) || 0,
        sec_80d_inr: Number(taxForm.sec_80d_inr) || 0,
        hra_exemption_inr: Number(taxForm.hra_exemption_inr) || 0,
        nps_80ccd_inr: Number(taxForm.nps_80ccd_inr) || 0,
        home_loan_interest_inr: Number(taxForm.home_loan_interest_inr) || 0,
        other_exemptions_inr: Number(taxForm.other_exemptions_inr) || 0,
      }, auth);
      toast.success('Tax regime & declarations saved');
      await loadPortal();
    } catch (err) { toast.error(err?.response?.data?.detail || 'Failed to save declarations'); }
    finally { setSavingTax(false); }
  };

  const filteredPayslips = payslips.filter(p => {
    if (monthFilter && p.period !== monthFilter) return false;
    if (!monthFilter && yearFilter !== 'all' && !String(p.period || '').startsWith(yearFilter)) return false;
    return true;
  });

  const struct = summary?.salary_structure;
  const sSum = summary?.structure_summary;
  const emp = summary?.employee || {};

  return (
    <div className="space-y-4" data-testid="my-salary-portal">
      {/* Banner Header */}
      <div className="p-4 rounded-xl bg-gradient-to-r from-[#0e6065] to-[#15808a] text-white flex items-center justify-between flex-wrap gap-3">
        <div>
          <h2 className="text-lg font-bold">My Salary &amp; Payslips</h2>
          <p className="text-xs text-teal-100">
            {emp.name || 'Employee'} · {emp.employee_id || ''} · PAN: {emp.pan_number || '—'} · UAN: {emp.uan_number || '—'}
          </p>
        </div>
        <div className="flex items-center gap-4 text-xs">
          {sSum && (
            <div className="text-right">
              <div className="text-teal-200 text-[10px] uppercase">Monthly Net In-Hand</div>
              <div className="text-xl font-bold font-mono">₹ {fmtINR(sSum.net_in_hand_monthly_inr)}</div>
            </div>
          )}
          {summary?.upcoming_payroll && (
            <div className="px-3 py-1.5 rounded-lg bg-white/15 border border-white/20 text-[11px]">
              <div className="flex items-center gap-1 text-amber-200 font-semibold"><Calendar className="h-3 w-3" /> Next Pay Date</div>
              <div>{summary.upcoming_payroll.target_pay_date}</div>
            </div>
          )}
        </div>
      </div>

      {/* Sub-Tabs */}
      <div className="flex flex-wrap gap-1.5">
        {SUB_TABS.map(t => {
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              onClick={() => setSubTab(t.id)}
              data-testid={`my-salary-tab-${t.id}`}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 border ${
                subTab === t.id ? 'bg-leamss-teal-700 text-white border-leamss-teal-700' : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
              }`}
            >
              <Icon className="h-3.5 w-3.5" /> {t.label}
            </button>
          );
        })}
      </div>

      {/* 1. PAYSLIPS & ANNUAL STATEMENT */}
      {subTab === 'payslips' && (
        <div className="space-y-4">
          <Card className="p-3 flex items-center gap-2.5 flex-wrap">
            <PayrollPeriodCalendar
              period={monthFilter}
              year={yearFilter}
              onPeriodChange={setMonthFilter}
              onYearChange={setYearFilter}
              testId="my-payslip-month-filter"
            />
          </Card>

          <div data-testid="ws-payslips">
            {filteredPayslips.length === 0 && (
              <Card className="p-8 text-center text-slate-500 italic" data-testid="ws-payslips-empty">No payslips found for the selected filter.</Card>
            )}
            {filteredPayslips.map(p => (
              <Card key={p.id} className="p-4 mb-3" data-testid={`payslip-${p.id}`}>
                <div className="flex items-center justify-between gap-3 flex-wrap">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-base font-semibold text-slate-900">{p.period}</h3>
                      <Badge className={STATUS_BADGE[p.status] || 'bg-slate-100'}>{p.status}</Badge>
                    </div>
                    <p className="text-xs text-slate-500 mt-1">
                      Gross: ₹ {fmtINR(p.gross_inr)} · Deductions: ₹ {fmtINR(p.total_deductions_inr)}
                    </p>
                  </div>
                  <div className="text-right">
                    <p className="text-xs text-slate-500">Net pay</p>
                    <p className="text-2xl font-bold text-leamss-orange-600">₹ {fmtINR(p.net_pay_inr)}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button size="sm" variant="outline" onClick={() => openSlip(p.id)} data-testid={`payslip-view-${p.id}`}>
                      <Eye className="h-3.5 w-3.5 mr-1" /> View Slip
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => handleDownloadPdf(p.id, p.period)} data-testid={`payslip-pdf-${p.id}`}>
                      <Download className="h-3.5 w-3.5 mr-1" /> PDF
                    </Button>
                  </div>
                </div>
                {p.attendance_summary && (
                  <p className="text-[10px] text-slate-500 mt-2">
                    Paid Days: <strong>{p.paid_days ?? p.attendance_summary.present_days}</strong> / {p.attendance_summary.working_days}
                    {' · '}Present: {p.attendance_summary.present_days ?? 0}
                    {' · '}Paid Leave: {p.attendance_summary.paid_leave_days ?? 0}
                    {' · '}Half Days: {p.attendance_summary.half_days ?? 0}
                    {' · '}LWP: {p.attendance_summary.lwp_days ?? 0}
                    {(p.attendance_summary.ot_hours || 0) > 0 ? ` · OT: ${p.attendance_summary.ot_hours}h` : ''}
                  </p>
                )}
              </Card>
            ))}
          </div>

          {/* Annual Salary Statement */}
          <Card className="p-4 space-y-3">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <h3 className="text-sm font-bold text-slate-900">Annual Salary Statement (FY {fyFilter})</h3>
              <div className="flex items-center gap-2">
                <Select value={fyFilter} onValueChange={loadAnnual}>
                  <SelectTrigger className="w-28 h-8 text-xs"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="2025-26">2025-26</SelectItem>
                    <SelectItem value="2026-27">2026-27</SelectItem>
                  </SelectContent>
                </Select>
                <Button size="sm" variant="outline" onClick={() => downloadAuthenticatedFile(`/payroll/annual-statement?financial_year=${fyFilter}&export=xlsx`, `Annual-Statement-${fyFilter}.xlsx`)}>
                  <FileSpreadsheet className="h-3.5 w-3.5 mr-1 text-emerald-700" /> Excel
                </Button>
                <Button size="sm" variant="outline" onClick={() => downloadAuthenticatedFile(`/payroll/annual-statement?financial_year=${fyFilter}&export=pdf`, `Annual-Statement-${fyFilter}.pdf`)}>
                  <FileText className="h-3.5 w-3.5 mr-1" /> PDF
                </Button>
              </div>
            </div>
            {annualStmt && (
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs">
                <div className="p-2.5 rounded bg-slate-50 border"><span className="text-slate-500 block">FY Gross</span><strong className="font-mono">₹ {fmtINR(annualStmt.totals?.gross_inr)}</strong></div>
                <div className="p-2.5 rounded bg-slate-50 border"><span className="text-slate-500 block">FY PF</span><strong className="font-mono">₹ {fmtINR(annualStmt.totals?.pf_employee_inr)}</strong></div>
                <div className="p-2.5 rounded bg-slate-50 border"><span className="text-slate-500 block">FY PT + TDS</span><strong className="font-mono">₹ {fmtINR((annualStmt.totals?.pt_inr || 0) + (annualStmt.totals?.tds_inr || 0))}</strong></div>
                <div className="p-2.5 rounded bg-slate-50 border"><span className="text-slate-500 block">FY Deductions</span><strong className="font-mono">₹ {fmtINR(annualStmt.totals?.total_deductions_inr)}</strong></div>
                <div className="p-2.5 rounded bg-emerald-50 border border-emerald-200"><span className="text-emerald-700 block">FY Net Paid</span><strong className="font-mono text-emerald-900">₹ {fmtINR(annualStmt.totals?.net_pay_inr)}</strong></div>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* 2. CURRENT SALARY STRUCTURE */}
      {subTab === 'structure' && (
        <Card className="p-4 space-y-4">
          {!struct ? (
            <p className="text-sm text-slate-500">No active salary structure configured yet. Contact HR.</p>
          ) : (
            <>
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div>
                  <h3 className="text-base font-bold text-slate-900">Active Salary Structure (Effective {struct.effective_from})</h3>
                  <p className="text-xs text-slate-500">Bank: {emp.bank_name} ({emp.bank_account_no}) · DOJ: {emp.date_of_joining || '—'}</p>
                </div>
                <Badge className="bg-emerald-100 text-emerald-800 font-mono">Annual CTC ₹ {fmtINR(sSum?.ctc_annual_inr)}</Badge>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                <div className="border rounded-lg overflow-hidden">
                  <div className="bg-teal-50 px-3 py-2 font-bold text-teal-900">Monthly Earnings</div>
                  <div className="divide-y">
                    {[
                      ['Basic Salary', struct.components?.basic],
                      ['Dearness Allowance (DA)', struct.components?.da],
                      ['Retaining Allowance', struct.components?.retaining_allowance],
                      ['HRA', struct.components?.hra],
                      ['Conveyance', struct.components?.conveyance],
                      ['Medical Allowance', struct.components?.medical_allowance],
                      ['Special Allowance', struct.components?.special_allowance],
                      ['Other Allowances', struct.components?.other_allowances],
                    ].map(([lbl, val]) => (
                      <div key={lbl} className="px-3 py-1.5 flex justify-between"><span>{lbl}</span><strong className="font-mono">₹ {fmtINR(val)}</strong></div>
                    ))}
                    <div className="px-3 py-2 bg-slate-50 font-bold flex justify-between"><span>Monthly Gross</span><span className="font-mono">₹ {fmtINR(sSum?.gross_monthly_inr)}</span></div>
                  </div>
                </div>
                <div className="border rounded-lg overflow-hidden">
                  <div className="bg-rose-50 px-3 py-2 font-bold text-rose-900">Standard Monthly Deductions</div>
                  <div className="divide-y">
                    {[
                      ['Employee PF', sSum?.pf_employee_monthly_inr],
                      ['Employee ESI', sSum?.esi_employee_monthly_inr],
                      ['Professional Tax', sSum?.professional_tax_inr],
                      ['Income Tax / TDS', sSum?.tds_monthly_inr],
                      ['Other Deductions', sSum?.custom_deductions_inr],
                    ].map(([lbl, val]) => (
                      <div key={lbl} className="px-3 py-1.5 flex justify-between"><span>{lbl}</span><strong className="font-mono">₹ {fmtINR(val)}</strong></div>
                    ))}
                    <div className="px-3 py-2 bg-emerald-50 font-bold text-emerald-900 flex justify-between"><span>Estimated Net In-Hand</span><span className="font-mono">₹ {fmtINR(sSum?.net_in_hand_monthly_inr)}</span></div>
                  </div>
                </div>
              </div>
              {summary?.gratuity_estimate && (
                <div className="p-3 rounded bg-slate-50 border text-xs flex justify-between flex-wrap gap-2">
                  <span>Service Tenure: <strong>{summary.gratuity_estimate.service_years_exact} yrs</strong> ({summary.gratuity_estimate.eligible ? 'Gratuity Eligible' : `Eligible after ${summary.gratuity_estimate.required_years} yrs`})</span>
                  <span>Accrued Gratuity Estimate: <strong className="font-mono">₹ {fmtINR(summary.gratuity_estimate.accrued_estimate_inr)}</strong></span>
                </div>
              )}
            </>
          )}
        </Card>
      )}

      {/* 3. SALARY ADVANCES */}
      {subTab === 'advances' && (
        <div className="space-y-4">
          <Card className="p-4 space-y-3 text-xs">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <h3 className="text-base font-bold text-slate-900">Request Salary Advance (Policy 8.5)</h3>
                <p className="text-slate-500">Interest-free · Max 1 month net salary (₹ {fmtINR(advData?.eligibility?.max_advance_inr)}) · Up to 6 months recovery · Max 1 approved/year.</p>
              </div>
              <Badge className={advData?.eligibility?.eligible ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'}>
                {advData?.eligibility?.eligible ? 'Eligible Now' : 'Limit Reached / Active'}
              </Badge>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
              <Input type="number" placeholder="Amount (₹)" value={advAmt} onChange={e => setAdvAmt(e.target.value)} data-testid="advance-amount-input" />
              <Select value={advInst} onValueChange={setAdvInst}>
                <SelectTrigger className="h-9 text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  {[1, 2, 3, 4, 5, 6].map(n => <SelectItem key={n} value={String(n)}>{n} Month{n > 1 ? 's' : ''} (0% Int)</SelectItem>)}
                </SelectContent>
              </Select>
              <Input placeholder="Reason for advance" value={advReason} onChange={e => setAdvReason(e.target.value)} data-testid="advance-reason-input" />
              <Button onClick={handleSubmitAdvance} disabled={submittingAdv || !advData?.eligibility?.eligible} className="bg-leamss-teal-700 text-white" data-testid="submit-advance-btn">
                {submittingAdv ? 'Submitting…' : 'Submit Advance Request'}
              </Button>
            </div>
          </Card>

          <Card className="p-4 space-y-2 text-xs">
            <h4 className="text-sm font-bold text-slate-900">My Advances &amp; Recovery Schedule</h4>
            {(advData?.advances || []).length === 0 && <p className="text-slate-400">No advance requests yet.</p>}
            {(advData?.advances || []).map(a => (
              <div key={a.id} className="p-3 border rounded-lg space-y-1.5">
                <div className="flex justify-between">
                  <strong>₹ {fmtINR(a.amount_inr)} ({a.installments} EMIs · 0% interest)</strong>
                  <Badge>{a.status}</Badge>
                </div>
                <div className="text-slate-600">Outstanding Balance: <strong>₹ {fmtINR(a.remaining_balance_inr)}</strong> · Remaining Installments: <strong>{a.remaining_installments}</strong></div>
              </div>
            ))}
            {(advData?.schedules || []).length > 0 && (
              <div className="flex flex-wrap gap-1.5 pt-2">
                {advData.schedules.map(sc => (
                  <Badge key={sc.id} className={sc.status === 'recovered' ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-700'}>
                    #{sc.installment_no} ({sc.due_period}): ₹ {fmtINR(sc.amount_inr)} · {sc.status}
                  </Badge>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}

      {/* 4. TAX DECLARATIONS */}
      {subTab === 'tax' && (
        <Card className="p-4 space-y-3 text-xs">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div>
              <h3 className="text-base font-bold text-slate-900">Income Tax Regime &amp; Investment Declarations</h3>
              <p className="text-slate-500">Switch between New Regime &amp; Old Regime and submit eligible Chapter VI-A deductions for TDS computation.</p>
            </div>
            {summary?.tax_declaration?.estimated_tax && (
              <Badge className="bg-sky-100 text-sky-900 font-mono">
                Projected Monthly TDS: ₹ {fmtINR(summary.tax_declaration.estimated_tax.monthly_tds_inr)}
              </Badge>
            )}
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <div>
              <label className="font-semibold block mb-1">Financial Year</label>
              <Input value={taxForm.financial_year} onChange={e => setTaxForm({ ...taxForm, financial_year: e.target.value })} />
            </div>
            <div>
              <label className="font-semibold block mb-1">Tax Regime</label>
              <Select value={taxForm.tax_regime} onValueChange={v => setTaxForm({ ...taxForm, tax_regime: v })}>
                <SelectTrigger className="h-9 text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="new">New Tax Regime</SelectItem>
                  <SelectItem value="old">Old Tax Regime</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div><label className="font-semibold block mb-1">Sec 80C (Max ₹1.5L)</label><Input type="number" value={taxForm.sec_80c_inr} onChange={e => setTaxForm({ ...taxForm, sec_80c_inr: e.target.value })} /></div>
            <div><label className="font-semibold block mb-1">Sec 80D Medical</label><Input type="number" value={taxForm.sec_80d_inr} onChange={e => setTaxForm({ ...taxForm, sec_80d_inr: e.target.value })} /></div>
            <div><label className="font-semibold block mb-1">HRA Exemption</label><Input type="number" value={taxForm.hra_exemption_inr} onChange={e => setTaxForm({ ...taxForm, hra_exemption_inr: e.target.value })} /></div>
            <div><label className="font-semibold block mb-1">NPS 80CCD(1B)</label><Input type="number" value={taxForm.nps_80ccd_inr} onChange={e => setTaxForm({ ...taxForm, nps_80ccd_inr: e.target.value })} /></div>
            <div><label className="font-semibold block mb-1">Home Loan Int 24(b)</label><Input type="number" value={taxForm.home_loan_interest_inr} onChange={e => setTaxForm({ ...taxForm, home_loan_interest_inr: e.target.value })} /></div>
            <div><label className="font-semibold block mb-1">Other Exemptions</label><Input type="number" value={taxForm.other_exemptions_inr} onChange={e => setTaxForm({ ...taxForm, other_exemptions_inr: e.target.value })} /></div>
          </div>
          <Button onClick={handleSaveTax} disabled={savingTax} className="bg-leamss-teal-700 text-white">
            {savingTax ? 'Saving…' : 'Save Tax Declaration'}
          </Button>
        </Card>
      )}

      {/* 5. COMPANY BENEFITS */}
      {subTab === 'benefits' && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {(summary?.benefits || []).map(b => (
            <Card key={b.id} className="p-4 space-y-1.5">
              <div className="flex items-center justify-between">
                <h4 className="font-bold text-sm text-leamss-teal-900">{b.title}</h4>
                <Badge className="bg-emerald-100 text-emerald-800">{b.category}</Badge>
              </div>
              <p className="text-slate-700 font-medium">{b.coverage_summary}</p>
              <p className="text-slate-500">Eligibility: {b.eligibility}</p>
              {b.description && <p className="text-slate-500">{b.description}</p>}
            </Card>
          ))}
        </div>
      )}

      {/* 6. REVISION HISTORY */}
      {subTab === 'revisions' && (
        <Card className="p-4 space-y-2 text-xs">
          <h3 className="text-sm font-bold text-slate-900">My Salary Revision History</h3>
          {(summary?.revisions || []).length === 0 && <p className="text-slate-400">No salary revisions recorded yet.</p>}
          {(summary?.revisions || []).map(r => (
            <div key={r.id} className="p-3 border rounded-lg flex items-center justify-between flex-wrap gap-2">
              <div>
                <strong>Effective {r.effective_date}</strong> · +{r.percentage_increase}%
                <div className="text-slate-500">₹ {fmtINR(r.existing_gross_inr)} → ₹ {fmtINR(r.revised_gross_inr)}/mo · {r.remarks}</div>
              </div>
              <Badge className={r.status === 'approved' ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-700'}>{r.status}</Badge>
            </div>
          ))}
        </Card>
      )}

      {/* 7. POLICY 8 (PUBLISHED ONLY) */}
      {subTab === 'policy8' && (
        <Card className="p-4 space-y-3 text-xs">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div>
              <h3 className="text-base font-bold text-leamss-teal-900">{summary?.policy8_published?.title || 'Policy 8 — Payroll & Benefits'}</h3>
              <p className="text-slate-500">
                Published Version {summary?.policy8_published?.version_label || 'v1.0'} · Updated {String(summary?.policy8_published?.published_at || '').slice(0, 10)}
              </p>
            </div>
            <Badge className="bg-emerald-100 text-emerald-800">{summary?.policy8_published?.version_label || 'Published'}</Badge>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {(summary?.policy8_published?.sections || []).map(sec => (
              <div key={sec.code} className="p-3 rounded-lg border bg-slate-50/70 space-y-1">
                <div className="font-bold text-slate-900">{sec.code} {sec.title}</div>
                <pre className="whitespace-pre-wrap font-sans text-slate-700 leading-relaxed">{sec.content}</pre>
              </div>
            ))}
          </div>
        </Card>
      )}

      {!onOpenSlip && (
        <SalarySlipModal payslipId={localSlipId} open={Boolean(localSlipId)} onOpenChange={v => { if (!v) setLocalSlipId(null); }} />
      )}
    </div>
  );
}
