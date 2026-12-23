import React, { useState, useEffect } from 'react';
import axios from 'axios';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const SUB_TABS = [
  { id: 'part_e', label: 'Part E · Role & Splits' },
  { id: 'part_f', label: 'Part F · Day-1 Open' },
  { id: 'part_g', label: 'Part G · Awards & Loyalty' },
  { id: 'part_h', label: 'Part H · Partners' },
  { id: 'part_i', label: 'Part I · Gates & Exit' },
  { id: 'part_j_ann', label: 'Part J & Annexures 2–3' },
];

const CURRENCY_KEY_RE = /(inr|payout|incentive|bonus|reward|amount|payable|commission|tds|credit|share|balance|top_up|savings|fee|gainshare|total_payout|final|gross|net|pool|reserve)/i;
const PCT_KEY_RE = /(pct|percent|rate_pct|multiplier)/i;

const fmtINR = (val) => {
  const num = Number(val);
  if (Number.isNaN(num)) return String(val);
  return `₹${num.toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
};

const humanizeKey = (key) =>
  String(key)
    .replace(/_inr$/i, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());

function formatMetricValue(key, val) {
  if (val === null || val === undefined || val === '') return '—';
  if (typeof val === 'boolean') return val ? 'Yes' : 'No';
  if (typeof val === 'number') {
    if (PCT_KEY_RE.test(key)) return `${val}%`;
    if (CURRENCY_KEY_RE.test(key) && !/score|points|days|months|count|workers|band/i.test(key)) {
      return fmtINR(val);
    }
    return val.toLocaleString('en-IN', { maximumFractionDigits: 2 });
  }
  return String(val).replace(/_/g, ' ');
}

function PolicyResultPanel({ title, data }) {
  if (!data || typeof data !== 'object') return null;

  const entries = Object.entries(data).filter(([, v]) => v !== undefined && v !== null && !(Array.isArray(v) && v.length === 0));
  const scalars = entries.filter(([, v]) => typeof v !== 'object');
  const nested = entries.filter(([, v]) => typeof v === 'object');
  const eligibleFlag = typeof data.eligible === 'boolean' ? data.eligible : null;

  return (
    <div className="rounded-xl border border-teal-200 bg-gradient-to-br from-slate-50 to-teal-50/40 p-3.5 space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <span className="text-xs font-bold text-slate-800">{title || 'Calculation Summary'}</span>
        {eligibleFlag !== null && (
          <Badge className={eligibleFlag ? 'bg-emerald-600 text-white' : 'bg-rose-600 text-white'}>
            {eligibleFlag ? 'Eligible' : 'Not Eligible'}
          </Badge>
        )}
      </div>

      {scalars.length > 0 && (
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
          {scalars.map(([k, v]) => {
            if (k === 'eligible') return null;
            const isMoney = typeof v === 'number' && CURRENCY_KEY_RE.test(k) && !/score|points|days|months|count|workers|band/i.test(k);
            return (
              <div key={k} className="rounded-lg bg-white border border-slate-200 px-2.5 py-2 shadow-xs">
                <div className="text-[10px] font-medium text-slate-500">{humanizeKey(k)}</div>
                <div className={`text-xs font-bold mt-0.5 ${isMoney ? 'text-teal-700' : 'text-slate-900'}`}>
                  {formatMetricValue(k, v)}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {nested.map(([k, v]) => (
        <div key={k} className="rounded-lg bg-white border border-slate-200 p-2.5 space-y-1.5">
          <div className="text-[11px] font-semibold text-slate-700">{humanizeKey(k)}</div>
          {Array.isArray(v) ? (
            <ul className="space-y-1 text-[11px] text-slate-700 list-disc pl-4">
              {v.map((item, idx) => (
                <li key={idx}>
                  {typeof item === 'object' && item !== null
                    ? Object.entries(item).map(([ik, iv]) => `${humanizeKey(ik)}: ${formatMetricValue(ik, iv)}`).join(' · ')
                    : String(item)}
                </li>
              ))}
            </ul>
          ) : (
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-1.5">
              {Object.entries(v).map(([nk, nv]) => (
                <div key={nk} className="rounded bg-slate-50 border border-slate-100 px-2 py-1.5">
                  <div className="text-[10px] text-slate-500">{humanizeKey(nk)}</div>
                  <div className="text-[11px] font-semibold text-slate-800">
                    {typeof nv === 'object' && nv !== null ? JSON.stringify(nv) : formatMetricValue(nk, nv)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function PartHResultCard({ result }) {
  if (!result) return null;
  const factors = result.employee_handling_factors || {};
  return (
    <div className="rounded-xl border border-teal-200 bg-gradient-to-br from-emerald-50/60 via-white to-teal-50/50 p-4 space-y-3">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-2 flex-wrap">
          <Badge className={result.eligible ? 'bg-emerald-600 text-white' : 'bg-rose-600 text-white'}>
            {result.eligible ? 'Eligible for Payout' : 'Ineligible'}
          </Badge>
          <Badge variant="outline" className="capitalize border-teal-300 text-teal-800 bg-white">
            {String(result.partner_type || '').replace(/_/g, ' ')} · {String(result.tier || '').toUpperCase()}
          </Badge>
          <Badge variant="outline" className="border-slate-300 text-slate-700 bg-white">
            {humanizeKey(result.product_type || '')}
          </Badge>
        </div>
        <span className="text-[11px] font-medium text-slate-500">
          Non-Circumvention: {result.non_circumvention_months || 24} months (H6)
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
        <div className="rounded-lg bg-white border border-slate-200 p-2.5">
          <div className="text-[10px] text-slate-500">Effective Rate (H2)</div>
          <div className="text-sm font-bold text-slate-900">{result.total_rate_pct}%</div>
          <div className="text-[10px] text-slate-500">
            {result.base_rate_pct}% base + {result.associate_uplift_pct}% uplift
          </div>
        </div>
        <div className="rounded-lg bg-white border border-slate-200 p-2.5">
          <div className="text-[10px] text-slate-500">Gross Commission</div>
          <div className="text-sm font-bold text-slate-900">{fmtINR(result.gross_commission)}</div>
          <div className="text-[10px] text-slate-500">On {fmtINR(result.commission_base_inr)}</div>
        </div>
        <div className="rounded-lg bg-white border border-slate-200 p-2.5">
          <div className="text-[10px] text-slate-500">TDS (Sec 393 · 2%)</div>
          <div className="text-sm font-bold text-amber-700">− {fmtINR(result.tds_deducted)}</div>
          <div className="text-[10px] text-slate-500">{result.tds_applicable ? 'Applied (>₹20k YTD)' : 'Below ₹20k threshold'}</div>
        </div>
        <div className="rounded-lg bg-emerald-600 text-white p-2.5 shadow-xs">
          <div className="text-[10px] text-emerald-100">Net Payable (15 Days)</div>
          <div className="text-base font-extrabold">{fmtINR(result.net_payable)}</div>
          <div className="text-[10px] text-emerald-100">After hold period (H3)</div>
        </div>
      </div>

      {Object.keys(factors).length > 0 && (
        <div className="rounded-lg bg-white border border-slate-200 p-2.5">
          <div className="text-[11px] font-semibold text-slate-700 mb-1.5">
            Internal Team Handling Credit on This Partner Case (H5)
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {Object.entries(factors).map(([dept, factor]) => (
              <div key={dept} className="rounded bg-slate-50 border border-slate-100 px-2 py-1.5 flex items-center justify-between">
                <span className="text-[11px] text-slate-600">{humanizeKey(dept)}</span>
                <span className="text-[11px] font-bold text-teal-700">{Math.round(Number(factor) * 100)}%</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {Array.isArray(result.reasons) && result.reasons.length > 0 && (
        <div className="rounded-lg bg-rose-50 border border-rose-200 p-2 text-[11px] text-rose-700">
          {result.reasons.join(' · ')}
        </div>
      )}
    </div>
  );
}

export default function PolicyV11Hub() {
  const [subTab, setSubTab] = useState('part_e');
  const token = localStorage.getItem('token');
  const headers = { Authorization: `Bearer ${token}` };

  // Part E state
  const [eDept, setEDept] = useState('sales');
  const [eScore, setEScore] = useState('75');
  const [ePrFee, setEPrFee] = useState('400000');
  const [eTenureMonth, setETenureMonth] = useState('1');
  const [eCmTier, setECmTier] = useState('tier_a');
  const [eCmMilestone, setECmMilestone] = useState('M4');
  const [eCmCsat, setECmCsat] = useState('4.6');
  const [eWalkins, setEWalkins] = useState('5');
  const [eResult, setEResult] = useState(null);

  // E12 Split state
  const [splitFee, setSplitFee] = useState('150000');
  const [splitPrimaryPct, setSplitPrimaryPct] = useState('70');
  const [splitSupportPct, setSplitSupportPct] = useState('30');
  const [splitNonSales, setSplitNonSales] = useState(true);
  const [splitMentor, setSplitMentor] = useState(false);
  const [splitResult, setSplitResult] = useState(null);
  const [productMap, setProductMap] = useState({});

  // Part F state
  const [fStream, setFStream] = useState('f1_client_referral');
  const [fPrFee, setFPrFee] = useState('150000');
  const [fCounsellorInc, setFCounsellorInc] = useState('10000');
  const [fHireLevel, setFHireLevel] = useState('L2');
  const [fIdeaSavings, setFIdeaSavings] = useState('200000');
  const [fCertFee, setFCertFee] = useState('30000');
  const [fResult, setFResult] = useState(null);

  // Part G state
  const [gScore, setGScore] = useState('80');
  const [gCrossNoms, setGCrossNoms] = useState('2');
  const [gClientCompliments, setGClientCompliments] = useState('1');
  const [gStarResult, setGStarResult] = useState(null);
  const [gReserveBal, setGReserveBal] = useState('10000');
  const [gExitStatus, setGExitStatus] = useState('active_on_march_31');
  const [gLoyaltyResult, setGLoyaltyResult] = useState(null);

  // Part H state
  const [hProduct, setHProduct] = useState('australia_canada_pr');
  const [hBase, setHBase] = useState('200000');
  const [hPartnerType, setHPartnerType] = useState('associate_partner');
  const [hTier, setHTier] = useState('gold');
  const [hYtd, setHYtd] = useState('10000');
  const [hResult, setHResult] = useState(null);

  // Part I state
  const [iExitType, setIExitType] = useState('good_leaver');
  const [iPoolAmt, setIPoolAmt] = useState('9000');
  const [iReserveAmt, setIReserveAmt] = useState('10000');
  const [iResult, setIResult] = useState(null);

  // Part J & Annexures 2–3 state
  const [jDays, setJDays] = useState('10');
  const [jWorkers, setJWorkers] = useState('20');
  const [jDisputeResult, setJDisputeResult] = useState(null);
  const [ann2Result, setAnn2Result] = useState(null);
  const [ann3Info, setAnn3Info] = useState(null);
  const [ann3Signature, setAnn3Signature] = useState('');

  useEffect(() => {
    axios.get(`${API}/growth-pool/part-e/catalog`, { headers })
      .then(res => setProductMap(res.data?.e11_product_contribution_map || {}))
      .catch(() => {});
    axios.get(`${API}/growth-pool/annexure-3/template`, { headers })
      .then(res => setAnn3Info(res.data))
      .catch(() => {});
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const runPartE = async () => {
    try {
      let params = {};
      if (eDept === 'sales') params = { pr: { net_pr_fee_inr: Number(ePrFee), tenure_month: Number(eTenureMonth) } };
      else if (eDept === 'case_management') params = { tier: eCmTier, milestone: eCmMilestone, csat_score: Number(eCmCsat) };
      else if (eDept === 'front_office') params = { walkin_paid_consultations: Number(eWalkins), lead_capture_100pct_monthly: true };
      const res = await axios.post(`${API}/growth-pool/part-e/calculate`, {
        department: eDept,
        quality_or_quarterly_score: Number(eScore),
        params,
      }, { headers });
      setEResult(res.data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Part E calculation failed');
    }
  };

  const runCreditSplit = async () => {
    try {
      const res = await axios.post(`${API}/growth-pool/part-e/credit-split/calculate`, {
        net_fee_inr: Number(splitFee),
        product_type: 'pr',
        contributors: [
          { employee_id: 'Primary Owner', split_pct: Number(splitPrimaryPct), is_primary: true },
          { employee_id: 'Support Member', split_pct: Number(splitSupportPct), is_non_sales: splitNonSales, has_logged_activity: true },
        ],
        mentor_id: splitMentor ? 'Senior Mentor' : null,
      }, { headers });
      setSplitResult(res.data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Credit split calculation failed');
    }
  };

  const runPartF = async () => {
    try {
      let params = {};
      if (fStream === 'f1_client_referral') params = { product_type: 'australia_canada_pr', net_pr_fee_inr: Number(fPrFee) };
      else if (fStream === 'f2_lead_finder') params = { closing_counsellor_incentive_inr: Number(fCounsellorInc) };
      else if (fStream === 'f3_hiring_referral') params = { hired_level: fHireLevel, joined: true, probation_confirmed: true };
      else if (fStream === 'f4_idea_to_impact') params = { accepted_for_trial: true, measured_12m_savings_or_margin_inr: Number(fIdeaSavings) };
      else if (fStream === 'f5_certification') params = { certification_fee_inr: Number(fCertFee), skill_bonus_inr: 3000 };
      const res = await axios.post(`${API}/growth-pool/part-f/calculate`, { stream: fStream, params }, { headers });
      setFResult(res.data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Part F calculation failed');
    }
  };

  const runPartG = async () => {
    try {
      const [starRes, loyRes] = await Promise.all([
        axios.post(`${API}/growth-pool/part-g/calculate`, {
          action: 'star_of_month',
          params: {
            locked_monthly_score: Number(gScore),
            cross_dept_nominations: Number(gCrossNoms),
            verified_client_compliments: Number(gClientCompliments),
          },
        }, { headers }),
        axios.post(`${API}/growth-pool/part-g/calculate`, {
          action: 'loyalty_settlement',
          params: { reserve_balance_inr: Number(gReserveBal), status: gExitStatus },
        }, { headers }),
      ]);
      setGStarResult(starRes.data);
      setGLoyaltyResult(loyRes.data);
    } catch (err) {
      toast.error('Part G calculation failed');
    }
  };

  const runPartH = async () => {
    try {
      const res = await axios.post(`${API}/growth-pool/part-h/calculate`, {
        action: 'commission',
        params: {
          product_type: hProduct,
          commission_base_inr: Number(hBase),
          partner_type: hPartnerType,
          tier: hTier,
          annual_paid_ytd_inr: Number(hYtd),
        },
      }, { headers });
      setHResult(res.data);
    } catch (err) {
      toast.error('Part H calculation failed');
    }
  };

  const runPartI = async () => {
    try {
      const res = await axios.post(`${API}/growth-pool/part-i/evaluate`, {
        action: 'exit_settlement',
        params: {
          exit_type: iExitType,
          met_role_incentives_inr: 2000,
          pending_hold_role_incentives_inr: 3000,
          completed_quarter_pool_inr: Number(iPoolAmt),
          current_quarter_prorata_pool_inr: 4000,
          full_locked_months_in_quarter: 2,
          loyalty_reserve_balance_inr: Number(iReserveAmt),
        },
      }, { headers });
      setIResult(res.data);
    } catch (err) {
      toast.error('Part I evaluation failed');
    }
  };

  const runPartJAndAnn2 = async () => {
    try {
      const [jRes, aRes] = await Promise.all([
        axios.post(`${API}/growth-pool/part-j/evaluate`, {
          action: 'dispute_timeline',
          params: { days_since_statement: Number(jDays), worker_count: Number(jWorkers) },
        }, { headers }),
        axios.post(`${API}/growth-pool/annexure-2/calculate`, {
          department: 'sales',
          role_kpi_inputs: {
            collections: { target: 500000, actual: 420000 },
            conversion_rate: { target: 15, actual: 12.5 },
            followup_compliance: { target: 95, actual: 95 },
            refund_rate: { target: 2, actual: 0 },
          },
          tickets_total: 12,
          tickets_in_sla: 11,
          own_error_tickets: 1,
          peer_rating_1_to_5: 4.0,
          collaboration_pct: 100,
          late_marks_beyond_grace: 1,
          same_day_update_pct: 92,
          training_completed: true,
        }, { headers }),
      ]);
      setJDisputeResult(jRes.data);
      setAnn2Result(aRes.data);
    } catch (err) {
      toast.error('Part J / Annexure 2 calculation failed');
    }
  };

  const signAnn3 = async () => {
    if (!ann3Signature.trim()) return toast.error('Enter your signature name');
    try {
      const res = await axios.post(`${API}/growth-pool/annexure-3/acknowledge`, { signature: ann3Signature.trim() }, { headers });
      toast.success('Annexure 3 Policy v1.1 Acknowledged!');
      setAnn3Info({ ...ann3Info, acknowledged: true, record: res.data?.acknowledgement });
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Acknowledgement failed');
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5 bg-white p-2 rounded-xl border border-slate-200">
        {SUB_TABS.map(t => (
          <button
            key={t.id}
            onClick={() => setSubTab(t.id)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${subTab === t.id ? 'bg-teal-700 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'}`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {subTab === 'part_e' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold">Part E (E1–E10) · Department Role Incentive Calculator</CardTitle>
              <CardDescription className="text-xs">E1 Quality gate (70 Sales/CM, 60 others) + Department payouts</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="font-semibold block mb-1">Department</label>
                  <select value={eDept} onChange={e => setEDept(e.target.value)} className="w-full h-8 px-2 border rounded bg-white">
                    <option value="sales">Sales (E2 PR Bands)</option>
                    <option value="case_management">Case Management (E3 Milestones)</option>
                    <option value="front_office">Front Office (E10)</option>
                  </select>
                </div>
                <div>
                  <label className="font-semibold block mb-1">Quality / Scorecard</label>
                  <input type="number" value={eScore} onChange={e => setEScore(e.target.value)} className="w-full h-8 px-2 border rounded" />
                </div>
              </div>
              {eDept === 'sales' && (
                <div className="grid grid-cols-2 gap-2">
                  <div><label className="font-semibold block mb-1">Net PR Fee (₹)</label><input type="number" value={ePrFee} onChange={e => setEPrFee(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
                  <div><label className="font-semibold block mb-1">Tenure Month (1–4+)</label><input type="number" value={eTenureMonth} onChange={e => setETenureMonth(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
                </div>
              )}
              {eDept === 'case_management' && (
                <div className="grid grid-cols-3 gap-2">
                  <select value={eCmTier} onChange={e => setECmTier(e.target.value)} className="h-8 px-2 border rounded bg-white">
                    <option value="tier_a">Tier A (PR)</option><option value="tier_b">Tier B (Work/Study)</option><option value="tier_c">Tier C (Visitor)</option>
                  </select>
                  <select value={eCmMilestone} onChange={e => setECmMilestone(e.target.value)} className="h-8 px-2 border rounded bg-white">
                    <option value="M1">M1</option><option value="M2">M2</option><option value="M3">M3</option><option value="M4">M4</option>
                  </select>
                  <input type="number" step="0.1" value={eCmCsat} onChange={e => setECmCsat(e.target.value)} placeholder="CSAT" className="h-8 px-2 border rounded" />
                </div>
              )}
              {eDept === 'front_office' && (
                <div><label className="font-semibold block mb-1">Walk-ins Converted to Paid</label><input type="number" value={eWalkins} onChange={e => setEWalkins(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
              )}
              <Button size="sm" onClick={runPartE} className="bg-teal-700 text-white h-8 text-xs">Calculate Part E Incentive</Button>
              {eResult && <PolicyResultPanel title="Part E · Role Incentive Result" data={eResult} />}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold">Part E12 · Shared Deals &amp; Credit Splits</CardTitle>
              <CardDescription className="text-xs">100% credit split + Non-Sales Support Share + 10% Mentor Credit</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="grid grid-cols-3 gap-2">
                <div><label className="font-semibold block mb-1">Net PR Fee (₹)</label><input type="number" value={splitFee} onChange={e => setSplitFee(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
                <div><label className="font-semibold block mb-1">Primary %</label><input type="number" value={splitPrimaryPct} onChange={e => setSplitPrimaryPct(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
                <div><label className="font-semibold block mb-1">Support %</label><input type="number" value={splitSupportPct} onChange={e => setSplitSupportPct(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
              </div>
              <div className="flex gap-4">
                <label className="flex items-center gap-1.5"><input type="checkbox" checked={splitNonSales} onChange={e => setSplitNonSales(e.target.checked)} /> Support is Non-Sales (5% PR rate)</label>
                <label className="flex items-center gap-1.5"><input type="checkbox" checked={splitMentor} onChange={e => setSplitMentor(e.target.checked)} /> Senior Mentor (+10% extra)</label>
              </div>
              <Button size="sm" onClick={runCreditSplit} className="bg-teal-700 text-white h-8 text-xs">Calculate E12 Split</Button>
              {splitResult && <PolicyResultPanel title="Part E12 · Shared Deal & Credit Split" data={splitResult} />}
            </CardContent>
          </Card>

          {Object.keys(productMap).length > 0 && (
            <Card className="lg:col-span-2">
              <CardHeader className="pb-2"><CardTitle className="text-sm font-bold">Part E11 · Product Contribution Map</CardTitle></CardHeader>
              <CardContent className="overflow-x-auto">
                <table className="w-full text-[11px] text-left border">
                  <thead className="bg-slate-100"><tr><th className="p-2">Product</th><th className="p-2">Marketing</th><th className="p-2">Sales</th><th className="p-2">Case Mgmt</th><th className="p-2">Ops</th><th className="p-2">Accounts</th></tr></thead>
                  <tbody>
                    {Object.entries(productMap).map(([k, v]) => (
                      <tr key={k} className="border-t"><td className="p-2 font-semibold">{v.name}</td><td className="p-2">{v.marketing}</td><td className="p-2">{v.sales}</td><td className="p-2">{v.case_management}</td><td className="p-2">{v.operations}</td><td className="p-2">{v.accounts}</td></tr>
                    ))}
                  </tbody>
                </table>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {subTab === 'part_f' && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-bold">Part F (F1–F5) · Open Earnings from Day One</CardTitle>
            <CardDescription className="text-xs">Client Referrals, 25% Lead Finder, Hiring Referrals, Idea-to-Impact &amp; Certifications</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <select value={fStream} onChange={e => setFStream(e.target.value)} className="h-8 px-2 border rounded bg-white">
                <option value="f1_client_referral">F1 · Client Referral (2% PR ₹2k–₹6k)</option>
                <option value="f2_lead_finder">F2 · Lead Finder Share (25% extra)</option>
                <option value="f3_hiring_referral">F3 · Hiring Referral (L1 ₹5k / L2-L3 ₹10k)</option>
                <option value="f4_idea_to_impact">F4 · Idea-to-Impact (₹500 + 10% up to ₹25k)</option>
                <option value="f5_certification">F5 · Certification &amp; Skill Bonus</option>
              </select>
              {fStream === 'f1_client_referral' && <input type="number" value={fPrFee} onChange={e => setFPrFee(e.target.value)} placeholder="PR Net Fee" className="h-8 px-2 border rounded" />}
              {fStream === 'f2_lead_finder' && <input type="number" value={fCounsellorInc} onChange={e => setFCounsellorInc(e.target.value)} placeholder="Counsellor Incentive" className="h-8 px-2 border rounded" />}
              {fStream === 'f3_hiring_referral' && (
                <select value={fHireLevel} onChange={e => setFHireLevel(e.target.value)} className="h-8 px-2 border rounded bg-white">
                  <option value="L1">L1 (₹5,000)</option><option value="L2">L2 (₹10,000)</option><option value="L3">L3 (₹10,000)</option>
                </select>
              )}
              {fStream === 'f4_idea_to_impact' && <input type="number" value={fIdeaSavings} onChange={e => setFIdeaSavings(e.target.value)} placeholder="12m Savings (₹)" className="h-8 px-2 border rounded" />}
              {fStream === 'f5_certification' && <input type="number" value={fCertFee} onChange={e => setFCertFee(e.target.value)} placeholder="Cert Fee (₹)" className="h-8 px-2 border rounded" />}
            </div>
            <Button size="sm" onClick={runPartF} className="bg-teal-700 text-white h-8 text-xs">Calculate Part F Stream</Button>
            {fResult && <PolicyResultPanel title="Part F · Day-1 Open Stream Result" data={fResult} />}
          </CardContent>
        </Card>
      )}

      {subTab === 'part_g' && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-bold">Part G (G1–G4) · Star of the Month &amp; Annual Loyalty Reserve</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-5 gap-2">
              <div><label className="font-semibold block mb-1">Locked Score</label><input type="number" value={gScore} onChange={e => setGScore(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
              <div><label className="font-semibold block mb-1">Cross-Dept Noms</label><input type="number" value={gCrossNoms} onChange={e => setGCrossNoms(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
              <div><label className="font-semibold block mb-1">Client 5★</label><input type="number" value={gClientCompliments} onChange={e => setGClientCompliments(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
              <div><label className="font-semibold block mb-1">Reserve Balance (₹)</label><input type="number" value={gReserveBal} onChange={e => setGReserveBal(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
              <div>
                <label className="font-semibold block mb-1">Settlement Type</label>
                <select value={gExitStatus} onChange={e => setGExitStatus(e.target.value)} className="w-full h-8 px-2 border rounded bg-white">
                  <option value="active_on_march_31">Active 31 Mar (+10%)</option>
                  <option value="good_leaver">Good Leaver (0% top-up)</option>
                  <option value="death_or_disability">Death/Disability (+10%)</option>
                  <option value="bad_leaver">Bad Leaver (Forfeit)</option>
                </select>
              </div>
            </div>
            <Button size="sm" onClick={runPartG} className="bg-teal-700 text-white h-8 text-xs">Calculate Part G Awards &amp; Reserve</Button>
            {(gStarResult || gLoyaltyResult) && (
              <div className="space-y-3">
                {gStarResult && <PolicyResultPanel title="G1 · Star of the Month Score (100 pts)" data={gStarResult} />}
                {gLoyaltyResult && <PolicyResultPanel title="G2 · Annual Loyalty Reserve Payout" data={gLoyaltyResult} />}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {subTab === 'part_h' && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-bold">Part H (H1–H6) · Freelance Partner Commission &amp; TDS</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
              <select value={hProduct} onChange={e => setHProduct(e.target.value)} className="h-8 px-2 border rounded bg-white">
                <option value="australia_canada_pr">AU/CA PR</option><option value="work_study_visa">Work/Study</option><option value="visitor_visa">Visitor</option><option value="international_education">Int'l Edu</option><option value="domestic_education">Domestic Edu</option>
              </select>
              <select value={hPartnerType} onChange={e => setHPartnerType(e.target.value)} className="h-8 px-2 border rounded bg-white">
                <option value="associate_partner">Associate Partner</option><option value="referral_partner">Referral Partner</option>
              </select>
              <select value={hTier} onChange={e => setHTier(e.target.value)} className="h-8 px-2 border rounded bg-white">
                <option value="silver">Silver (&lt;₹5L)</option><option value="gold">Gold (₹5L–₹15L)</option><option value="platinum">Platinum (&gt;₹15L)</option>
              </select>
              <input type="number" value={hBase} onChange={e => setHBase(e.target.value)} placeholder="Base (₹)" className="h-8 px-2 border rounded" />
              <input type="number" value={hYtd} onChange={e => setHYtd(e.target.value)} placeholder="Paid YTD (₹)" className="h-8 px-2 border rounded" />
            </div>
            <Button size="sm" onClick={runPartH} className="bg-teal-700 text-white h-8 text-xs">Calculate Partner Commission</Button>
            {hResult && <PartHResultCard result={hResult} />}
          </CardContent>
        </Card>
      )}

      {subTab === 'part_i' && (
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-sm font-bold">Part I (I1–I6) · Exit Settlement &amp; Safeguards Simulator</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <select value={iExitType} onChange={e => setIExitType(e.target.value)} className="h-8 px-2 border rounded bg-white">
                <option value="good_leaver">Good Leaver</option><option value="death_or_disability">Death / Permanent Disability</option><option value="resignation_without_notice">Resignation Without Notice</option><option value="misconduct_dismissal">Misconduct Dismissal</option>
              </select>
              <input type="number" value={iPoolAmt} onChange={e => setIPoolAmt(e.target.value)} placeholder="Completed Qtr Pool (₹)" className="h-8 px-2 border rounded" />
              <input type="number" value={iReserveAmt} onChange={e => setIReserveAmt(e.target.value)} placeholder="Loyalty Reserve (₹)" className="h-8 px-2 border rounded" />
            </div>
            <Button size="sm" onClick={runPartI} className="bg-teal-700 text-white h-8 text-xs">Simulate Exit Settlement</Button>
            {iResult && <PolicyResultPanel title="Part I · Exit Settlement & Safeguards" data={iResult} />}
          </CardContent>
        </Card>
      )}

      {subTab === 'part_j_ann' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold">Part J &amp; Annexure 2 · Disputes &amp; Worked Monthly Scorecard</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-2">
                <div><label className="font-semibold block mb-1">Days Since Statement (≤15)</label><input type="number" value={jDays} onChange={e => setJDays(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
                <div><label className="font-semibold block mb-1">Company Headcount (≥20 GRC)</label><input type="number" value={jWorkers} onChange={e => setJWorkers(e.target.value)} className="w-full h-8 px-2 border rounded" /></div>
              </div>
              <Button size="sm" onClick={runPartJAndAnn2} className="bg-teal-700 text-white h-8 text-xs">Test Dispute SLA &amp; Annexure 2 (88.9 Sales)</Button>
              {(jDisputeResult || ann2Result) && (
                <div className="space-y-3">
                  {jDisputeResult && <PolicyResultPanel title="Part J · Dispute SLA Timeline" data={jDisputeResult} />}
                  {ann2Result && <PolicyResultPanel title="Annexure 2 · Worked Monthly Scorecard" data={ann2Result} />}
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm font-bold flex items-center justify-between">
                <span>Annexure 3 · Policy v1.1 Acknowledgement</span>
                <Badge className={ann3Info?.acknowledged ? 'bg-emerald-600 text-white' : 'bg-amber-600 text-white'}>
                  {ann3Info?.acknowledged ? 'Acknowledged' : 'Pending'}
                </Badge>
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <p className="p-2.5 rounded bg-slate-50 border text-slate-700 leading-relaxed">
                {ann3Info?.record?.statement_text || ann3Info?.template_text || 'Loading Policy v1.1 acknowledgement statement...'}
              </p>
              <div className="flex gap-2">
                <input type="text" value={ann3Signature} onChange={e => setAnn3Signature(e.target.value)} placeholder="Type your full name as signature" className="flex-1 h-8 px-2 border rounded" />
                <Button size="sm" onClick={signAnn3} className="bg-emerald-600 hover:bg-emerald-700 text-white h-8 text-xs">Sign &amp; Acknowledge</Button>
              </div>
            </CardContent>
          </Card>
        </div>
      )}
    </div>
  );
}
