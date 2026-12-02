import { useEffect, useState } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Download, Printer, Receipt, AlertTriangle, Sliders } from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const fmtINR = (v) => Number(v || 0).toLocaleString('en-IN');

export async function downloadAuthenticatedFile(urlPath, filename) {
  const token = localStorage.getItem('token');
  const res = await fetch(`${API}${urlPath}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!res.ok) {
    let msg = 'Failed to download file';
    try {
      const err = await res.json();
      if (err?.detail) msg = err.detail;
    } catch (_) {}
    throw new Error(msg);
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function downloadAuthenticatedPayslipPdf(payslipId, periodLabel = '') {
  return downloadAuthenticatedFile(`/payslips/${payslipId}/pdf`, `LEAMSS-Payslip-${periodLabel || payslipId}.pdf`);
}

export default function SalarySlipModal({ payslipId, open, onOpenChange, employeeFallback, onEditAllowances }) {
  const [slip, setSlip] = useState(null);
  const [loading, setLoading] = useState(false);
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    if (!open || !payslipId) return;
    let active = true;
    setLoading(true);
    const token = localStorage.getItem('token');
    axios.get(`${API}/payslips/${payslipId}`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(res => { if (active) setSlip(res.data); })
      .catch(err => toast.error(err?.response?.data?.detail || 'Failed to load salary slip'))
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [open, payslipId]);

  const handleDownload = async () => {
    if (!payslipId) return;
    setDownloading(true);
    try {
      await downloadAuthenticatedPayslipPdf(payslipId, slip?.period || '');
      toast.success('Salary slip PDF downloaded');
    } catch (err) {
      toast.error(err.message || 'Download failed');
    } finally {
      setDownloading(false);
    }
  };

  const emp = slip?.employee_info || employeeFallback || {};
  const earn = slip?.earnings || {};
  const ded = slip?.deductions || {};
  const att = slip?.attendance_summary || {};
  const compInfo = slip?.statutory_snapshot?.company_info || {
    name: 'LEAMSS Private Limited',
    address: 'Thane West, Maharashtra 400601, India',
  };

  const incentivesTotal = Number(earn.incentives || 0) + Number(earn.bonus || 0);
  const otherAllowancesTotal = Number(earn.other_allowances || 0) + Number(earn.lta || 0);
  const paidDays = slip?.paid_days ?? Math.max(0, Number(att.working_days || 30) - Number(att.lwp_days || 0));

  const allEarningsRows = [
    ['Basic Salary', earn.basic],
    ['Dearness Allowance (DA)', earn.da || 0],
    ['Retaining Allowance', earn.retaining_allowance || 0],
    ['House Rent Allowance (HRA)', earn.hra],
    ['Conveyance Allowance', earn.conveyance],
    ['Medical Allowance', earn.medical_allowance],
    ['Special Allowance', earn.special_allowance],
    ['Other Allowances', otherAllowancesTotal],
    ['Incentives / Bonuses', incentivesTotal],
    ['Overtime', earn.overtime || 0],
    ['Reimbursements', earn.reimbursements || 0],
  ];
  const earningsRows = allEarningsRows.filter(([label, val], idx) => idx === 0 || Number(val || 0) > 0);

  const rawDeductionRows = [
    ['Employee PF', ded.pf_employee],
    ['Employee ESI', ded.esi_employee],
    ['Professional Tax', ded.professional_tax],
    ['Income Tax / TDS', ded.tds],
    ['LWP Deduction', ded.lwp_deduction],
    ['Advance Recovery', ded.advance_recovery || 0],
    ['Other Deductions', ded.other_deductions ?? ded.custom_total ?? 0],
  ].filter(([, val]) => Number(val || 0) > 0);
  const deductionRows = rawDeductionRows.length > 0 ? rawDeductionRows : [['No Statutory / Other Deductions', 0]];

  const pfEmployer = Number(slip?.pf_employer_inr || 0);
  const esiEmployer = Number(slip?.esi_employer_inr || 0);
  const totalCtc = Number(slip?.gross_inr || 0) + pfEmployer + esiEmployer;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl max-h-[92vh] overflow-y-auto p-0" data-testid="salary-slip-modal">
        <DialogHeader className="px-6 py-4 border-b border-slate-100 flex flex-row items-center justify-between">
          <DialogTitle className="flex items-center gap-2 text-base font-bold text-slate-900">
            <Receipt className="h-4 w-4 text-teal-700" />
            LEAMSS Salary Slip {slip?.period_label ? `— ${slip.period_label}` : ''}
          </DialogTitle>
          <div className="flex items-center gap-2 mr-6">
            {onEditAllowances && slip?.employee_id && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => onEditAllowances(slip.employee_id)}
                disabled={!slip || loading}
                className="border-teal-200 text-teal-700 hover:bg-teal-50"
                data-testid="modal-edit-allowances-btn"
              >
                <Sliders className="h-3.5 w-3.5 mr-1.5" /> Edit Allowances
              </Button>
            )}
            <Button size="sm" variant="outline" onClick={() => window.print()} disabled={!slip || loading}>
              <Printer className="h-3.5 w-3.5 mr-1.5" /> Print
            </Button>
            <Button
              size="sm"
              onClick={handleDownload}
              disabled={!slip || loading || downloading}
              className="bg-teal-700 hover:bg-teal-800 text-white"
              data-testid="modal-download-pdf-btn"
            >
              <Download className="h-3.5 w-3.5 mr-1.5" />
              {downloading ? 'Downloading…' : 'Download PDF'}
            </Button>
          </div>
        </DialogHeader>

        {loading || !slip ? (
          <div className="p-10 text-center text-sm text-slate-500">Loading salary slip…</div>
        ) : (
          <div className="p-6 space-y-4 text-xs bg-white">
            {/* Branded Banner with Logo Mark & Company Address */}
            <div className="rounded-xl bg-gradient-to-r from-[#0e6065] to-[#15808a] text-white p-5 flex items-center justify-between flex-wrap gap-3">
              <div className="flex items-center gap-3.5">
                <div className="h-11 w-11 rounded-lg bg-orange-500 border border-white/40 flex items-center justify-center font-black text-xl shadow">
                  L
                </div>
                <div>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-amber-200">{compInfo.name}</div>
                  <div className="text-[10px] text-teal-100">{compInfo.address}</div>
                  <div className="text-lg font-black tracking-tight mt-0.5">SALARY SLIP — {String(slip.period_label || slip.period).toUpperCase()}</div>
                </div>
              </div>
              <div className="text-right space-y-1">
                <Badge className="bg-white/20 text-white border border-white/30 uppercase text-xs font-bold px-3 py-1">
                  {slip.status}
                </Badge>
                <div className="text-[10px] text-teal-100">
                  Generated: {String(slip.generated_at || '').slice(0, 10) || '—'}
                </div>
              </div>
            </div>

            {/* Employee & Masked Statutory IDs Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="rounded-lg border border-slate-200 p-3.5 space-y-1.5">
                <div className="flex justify-between"><span className="text-slate-500">Employee Name</span><strong className="text-slate-900">{emp.name || '—'}</strong></div>
                <div className="flex justify-between"><span className="text-slate-500">Employee ID</span><strong className="font-mono">{emp.employee_id || emp.id || slip.employee_id}</strong></div>
                <div className="flex justify-between"><span className="text-slate-500">Department / Designation</span><strong>{emp.department || '—'} · {emp.designation || '—'}</strong></div>
                <div className="flex justify-between"><span className="text-slate-500">Date of Joining</span><strong>{emp.date_of_joining || '—'}</strong></div>
              </div>
              <div className="rounded-lg border border-slate-200 p-3.5 space-y-1.5">
                <div className="flex justify-between"><span className="text-slate-500">Paid / LWP / Working Days</span><strong>{paidDays} / {att.lwp_days ?? 0} / {att.working_days ?? 30}</strong></div>
                <div className="flex justify-between"><span className="text-slate-500">Present / Paid Leave / Half</span><strong>{att.present_days ?? 0} / {att.paid_leave_days ?? 0} / {att.half_days ?? 0}</strong></div>
                <div className="flex justify-between"><span className="text-slate-500">Approved Overtime</span><strong>{att.ot_hours ?? 0} hrs</strong></div>
                <div className="flex justify-between"><span className="text-slate-500">PAN (Masked)</span><strong className="font-mono">{emp.pan_number || '—'}</strong></div>
                <div className="flex justify-between"><span className="text-slate-500">UAN (Masked)</span><strong className="font-mono">{emp.uan_number || '—'}</strong></div>
                <div className="flex justify-between"><span className="text-slate-500">Bank A/C (Masked) &amp; UTR</span><strong className="font-mono">{emp.bank_account_no || '—'} · {slip.payment_reference || 'Pending'}</strong></div>
              </div>
            </div>

            {/* Earnings & Deductions Tables */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="rounded-lg border border-slate-200 overflow-hidden">
                <div className="bg-teal-50 px-3.5 py-2 font-bold text-teal-900 border-b border-slate-200 flex justify-between">
                  <span>EARNINGS</span><span>AMOUNT (₹)</span>
                </div>
                <div className="divide-y divide-slate-100">
                  {earningsRows.map(([lbl, val]) => (
                    <div key={lbl} className="px-3.5 py-1.5 flex justify-between">
                      <span className="text-slate-700">{lbl}</span>
                      <span className="font-mono font-semibold">₹ {fmtINR(val)}</span>
                    </div>
                  ))}
                  <div className="px-3.5 py-2 bg-slate-50 font-bold text-slate-900 flex justify-between border-t border-slate-200">
                    <span>Gross Earnings</span>
                    <span className="font-mono">₹ {fmtINR(slip.gross_inr)}</span>
                  </div>
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 overflow-hidden">
                <div className="bg-rose-50 px-3.5 py-2 font-bold text-rose-900 border-b border-slate-200 flex justify-between">
                  <span>DEDUCTIONS</span><span>AMOUNT (₹)</span>
                </div>
                <div className="divide-y divide-slate-100">
                  {deductionRows.map(([lbl, val]) => (
                    <div key={lbl} className="px-3.5 py-1.5 flex justify-between">
                      <span className="text-slate-700">{lbl}</span>
                      <span className="font-mono font-semibold">₹ {fmtINR(val)}</span>
                    </div>
                  ))}
                  <div className="px-3.5 py-2 bg-slate-50 font-bold text-slate-900 flex justify-between border-t border-slate-200">
                    <span>Total Deductions</span>
                    <span className="font-mono">₹ {fmtINR(slip.total_deductions_inr)}</span>
                  </div>
                </div>
              </div>
            </div>

            {Number(ded.excess_recovery_deferred || 0) > 0 && (
              <div className="rounded-lg bg-amber-50 border border-amber-200 p-3 flex items-center gap-2 text-amber-900">
                <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
                <span>
                  <strong>Policy 8.4 (50% Maximum Deduction Ceiling Applied):</strong> ₹ {fmtINR(ded.excess_recovery_deferred)} excess recovery was deferred to the next payroll cycle rather than deducted.
                </span>
              </div>
            )}

            {/* Net Payable Highlight */}
            <div className="rounded-xl bg-orange-50 border border-orange-200 p-4 flex items-center justify-between flex-wrap gap-2">
              <div>
                <div className="text-[11px] font-bold uppercase text-orange-800">Net Salary Payable</div>
                <div className="text-xs italic text-slate-600 mt-0.5">{slip.net_pay_words || ''}</div>
              </div>
              <div className="text-2xl font-black text-orange-700 font-mono">
                ₹ {fmtINR(slip.net_pay_inr)}
              </div>
            </div>

            {/* Footer CTC summary */}
            <div className="rounded-lg bg-slate-50 border border-slate-200 px-4 py-2.5 flex flex-wrap justify-between gap-2 text-[11px] text-slate-600">
              <span>Employer PF: <strong className="text-slate-900">₹ {fmtINR(pfEmployer)}</strong></span>
              <span>Employer ESI: <strong className="text-slate-900">₹ {fmtINR(esiEmployer)}</strong></span>
              <span>Monthly CTC: <strong className="text-slate-900">₹ {fmtINR(totalCtc)}</strong></span>
              <span>Paid On: <strong className="text-slate-900">{String(slip.paid_at || slip.paid_on || '').slice(0, 10) || 'Pending'}</strong></span>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
