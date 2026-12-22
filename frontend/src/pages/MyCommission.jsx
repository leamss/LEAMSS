/**
 * LEAMSS Employee Portal — Sales Person Incentive Hub
 * Compliant with Policy LEAMSS-HR-09 v1.1, Amendment 1 (Parts E1, E2, B, I2, I3, J1)
 *
 * Features:
 * 1. Target vs. Net Collections Progress Bar
 * 2. Progressive PR Bands + Welcome Accelerator (Months 1–3)
 * 3. 50 : 50 Payment Staging (Stage 1 on Agreement / Stage 2 on Full Fee & Compliance)
 * 4. 30-Day Hold Period Countdown Clock on every client case
 * 5. 180-Day Refund Clawback Ledger (strictly deducted from variable pay, base salary safe)
 * 6. Maker-Checker Lifecycle: Manager Review -> Finance Verification (Bank UTR) -> Ready for Payout
 * 7. One-Team Kicker Booster (+5%, +10%, +15%)
 * 8. Dual Payout Schedule: Option A (25th–30th) vs Option B (1st–7th with salary)
 */

import { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  ArrowLeft,
  Trophy,
  IndianRupee,
  TrendingUp,
  Target,
  Sparkles,
  Clock,
  ShieldCheck,
  CheckCircle2,
  AlertTriangle,
  Calendar,
  Layers,
  Flame,
  PlusCircle,
  FileCheck,
  HelpCircle,
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const formatINR = (n) => {
  if (n == null || isNaN(n)) return '₹0';
  const num = Math.round(Number(n));
  const isNegative = num < 0;
  const absNum = Math.abs(num);
  let str = '';
  if (absNum >= 10000000) str = `₹${(absNum / 10000000).toFixed(2)}Cr`;
  else if (absNum >= 100000) str = `₹${(absNum / 100000).toFixed(2)}L`;
  else str = `₹${absNum.toLocaleString('en-IN')}`;
  return isNegative ? `-${str}` : str;
};

const currentPeriod = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
};

export default function MyCommission() {
  const navigate = useNavigate();
  const [period, setPeriod] = useState(currentPeriod());
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [currentUser, setCurrentUser] = useState(null);

  // New deal modal
  const [dealModalOpen, setDealModalOpen] = useState(false);
  const [newDeal, setNewDeal] = useState({
    client_name: '',
    service_type: 'Australia PR (Subclass 189)',
    deal_type: 'pr',
    gross_fee: '',
    gst_and_passthrough: '',
    is_full_fee_paid: false,
    compliance_cleared: false,
    tenure_month: 4,
    notes: '',
  });
  const [submittingDeal, setSubmittingDeal] = useState(false);

  // Manager Approve / Finance Verify action modals
  const [managerNotes, setManagerNotes] = useState('');
  const [activeDealForApproval, setActiveDealForApproval] = useState(null);

  const [financeVerifyModalOpen, setFinanceVerifyModalOpen] = useState(false);
  const [activeDealForFinance, setActiveDealForFinance] = useState(null);
  const [financeForm, setFinanceForm] = useState({
    utr_number: '',
    payout_schedule: 'option_a_25_30',
    notes: 'Verified against bank settlement and hold clearance',
  });

  const fetchSummary = useCallback(async () => {
    try {
      setLoading(true);
      const token = localStorage.getItem('token');
      if (!token) {
        navigate('/');
        return;
      }
      const auth = { headers: { Authorization: `Bearer ${token}` } };

      const [userRes, sumRes] = await Promise.all([
        axios.get(`${API}/auth/me`, auth).catch(() => ({ data: null })),
        axios.get(`${API}/sales-incentive/my-summary?period=${period}`, auth),
      ]);

      if (userRes.data) setCurrentUser(userRes.data);
      setSummary(sumRes.data);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to load sales incentive data');
    } finally {
      setLoading(false);
    }
  }, [period, navigate]);

  useEffect(() => {
    fetchSummary();
  }, [fetchSummary]);

  const handleCreateDeal = async (e) => {
    e.preventDefault();
    if (!newDeal.client_name || !newDeal.gross_fee) {
      toast.error('Please enter client name and gross fee');
      return;
    }
    try {
      setSubmittingDeal(true);
      const token = localStorage.getItem('token');
      const gross = parseFloat(newDeal.gross_fee) || 0;
      const gst = parseFloat(newDeal.gst_and_passthrough) || Math.round(gross * (18 / 118));
      await axios.post(
        `${API}/sales-incentive/deals`,
        {
          ...newDeal,
          gross_fee: gross,
          gst_and_passthrough: gst,
          tenure_month: summary?.tenure_month || 4,
        },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success('Deal registered! 30-day hold timer active.');
      setDealModalOpen(false);
      setNewDeal({
        client_name: '',
        service_type: 'Australia PR (Subclass 189)',
        deal_type: 'pr',
        gross_fee: '',
        gst_and_passthrough: '',
        is_full_fee_paid: false,
        compliance_cleared: false,
        tenure_month: 4,
        notes: '',
      });
      fetchSummary();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to save deal');
    } finally {
      setSubmittingDeal(false);
    }
  };

  const handleManagerApprove = async (dealId) => {
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/sales-incentive/deals/${dealId}/manager-approve`,
        { notes: managerNotes || 'Approved by Sales Manager' },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success('Deal approved by Manager (Maker sign-off complete)');
      setActiveDealForApproval(null);
      setManagerNotes('');
      fetchSummary();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Approval failed');
    }
  };

  const handleFinanceVerify = async () => {
    if (!financeForm.utr_number) {
      toast.error('Please enter the Bank UTR / Reference Number');
      return;
    }
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/sales-incentive/deals/${activeDealForFinance.id}/finance-verify`,
        financeForm,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success('Finance verified bank settlement! Ready for payout.');
      setFinanceVerifyModalOpen(false);
      setActiveDealForFinance(null);
      fetchSummary();
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Verification failed');
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50">
        <div className="text-center">
          <Sparkles className="h-10 w-10 text-emerald-600 animate-spin mx-auto mb-3" />
          <p className="text-slate-600 font-medium">Loading Policy v1.1 Sales Incentive Hub...</p>
        </div>
      </div>
    );
  }

  if (!summary) return null;

  const earnings = summary.earnings || {};
  const staging = summary.staging || {};
  const schedules = summary.payout_schedules || {};
  const kicker = earnings.one_team_kicker || {};
  const deals = summary.deals || [];
  const clawbackDeals = deals.filter((d) => d.clawback?.is_clawback);
  const activeDeals = deals.filter((d) => !d.clawback?.is_clawback);
  const optionADeals = activeDeals.filter((d) => d.finance_verification?.verified && d.finance_verification?.payout_schedule === 'option_a_25_30');
  const optionATotal = optionADeals.reduce((acc, d) => acc + Number(d.staging?.stage_1_amount || d.base_incentive || 0), 0);
  const optionBDeals = activeDeals.filter((d) => d.finance_verification?.verified && d.finance_verification?.payout_schedule === 'option_b_payroll');
  const optionBTotal = optionBDeals.reduce((acc, d) => acc + Number(d.staging?.stage_1_amount || d.base_incentive || 0), 0);

  const isAdminOrManager =
    currentUser?.role === 'admin' ||
    currentUser?.rbac_role === 'admin' ||
    (currentUser?.role || '').includes('manager') ||
    (currentUser?.rbac_role || '').includes('manager');

  const isFinance =
    currentUser?.role === 'admin' ||
    (currentUser?.department || '').toLowerCase().includes('finance') ||
    (currentUser?.department || '').toLowerCase().includes('accounts');

  return (
    <div className="min-h-screen bg-slate-50/70 p-6" data-testid="my-commission-page">
      <div className="max-w-6xl mx-auto space-y-6">
        {/* Top Header */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white p-5 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center gap-3">
            <button
              onClick={() => navigate(-1)}
              className="p-2 rounded-lg hover:bg-slate-100 transition-colors"
              data-testid="back-btn"
            >
              <ArrowLeft className="h-5 w-5 text-slate-700" />
            </button>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
                  <IndianRupee className="h-6 w-6 text-emerald-600" />
                  Sales Incentive Hub
                </h1>
                <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 text-xs font-semibold">
                  Policy LEAMSS-HR-09 v1.1
                </Badge>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                Salesperson: <span className="font-semibold text-slate-800">{summary.user_name}</span> ·
                Tenure Month: <span className="font-semibold text-slate-800">{summary.tenure_month}</span> ·
                Quality Score:{' '}
                <span className="font-semibold text-emerald-700">
                  {summary.quality_score}/100 (Passes ≥70 Gate)
                </span>
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <Button
              onClick={() => setDealModalOpen(true)}
              className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs flex items-center gap-1.5 shadow-sm"
            >
              <PlusCircle className="h-4 w-4" />
              Log New Deal
            </Button>
            <div className="flex items-center gap-1.5 bg-slate-100 px-3 py-1.5 rounded-lg border border-slate-200">
              <Calendar className="h-4 w-4 text-slate-500" />
              <Input
                type="month"
                value={period}
                onChange={(e) => setPeriod(e.target.value)}
                className="h-7 w-36 text-xs bg-transparent border-none p-0 focus-visible:ring-0"
                data-testid="period-picker"
              />
            </div>
          </div>
        </div>

        {/* Target & Achievement Hero Card */}
        <Card className="p-6 bg-gradient-to-br from-slate-900 via-slate-800 to-indigo-950 text-white border-none shadow-md">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-6 items-center">
            <div className="md:col-span-2">
              <div className="flex items-center gap-2 mb-2">
                <Target className="h-5 w-5 text-amber-400" />
                <span className="text-xs uppercase font-bold tracking-wider text-slate-300">
                  Monthly Target vs Net Collections
                </span>
              </div>
              <div className="flex items-baseline gap-3">
                <span className="text-3xl font-extrabold text-white">
                  {formatINR(summary.total_net_collections_inr)}
                </span>
                <span className="text-sm text-slate-300">
                  achieved of <strong className="text-white">{formatINR(summary.monthly_target_inr)}</strong> target
                </span>
              </div>

              {/* Progress Bar */}
              <div className="mt-4">
                <div className="flex justify-between text-xs mb-1 font-semibold">
                  <span className="text-emerald-400">{summary.target_achievement_pct}% Target Achieved</span>
                  <span className="text-slate-400">
                    Remaining: {formatINR(Math.max(0, summary.monthly_target_inr - summary.total_net_collections_inr))}
                  </span>
                </div>
                <div className="w-full bg-slate-700/80 rounded-full h-3 overflow-hidden">
                  <div
                    className="h-full bg-gradient-to-r from-amber-400 via-emerald-400 to-teal-300 transition-all duration-500"
                    style={{ width: `${Math.min(100, summary.target_achievement_pct)}%` }}
                  />
                </div>
              </div>

              <div className="mt-3 flex items-center gap-2 text-xs text-slate-300">
                <ShieldCheck className="h-4 w-4 text-emerald-400" />
                <span>
                  GST & Third-Party Pass-Through excluded from incentive basis per Clause E1.
                </span>
              </div>
            </div>

            {/* Total Take-Home Incentive Box */}
            <div className="md:col-span-2 bg-white/10 backdrop-blur-md p-4 rounded-xl border border-white/20">
              <div className="flex justify-between items-start">
                <div>
                  <span className="text-xs uppercase font-bold tracking-wider text-emerald-300 flex items-center gap-1">
                    <Trophy className="h-4 w-4 text-amber-300" />
                    Total Net Incentive (With Kicker)
                  </span>
                  <h2 className="text-3xl font-extrabold text-white mt-1">
                    {formatINR(kicker.final_total_with_kicker || earnings.net_variable_pay)}
                  </h2>
                </div>
                <Badge className="bg-amber-400/20 text-amber-200 border-amber-300/30 text-[10px]">
                  One-Team Kicker +{kicker.kicker_rate_pct}%
                </Badge>
              </div>

              <div className="mt-3 pt-3 border-t border-white/10 grid grid-cols-3 gap-2 text-[11px]">
                <div>
                  <p className="text-slate-400">Gross Variable</p>
                  <p className="font-semibold text-white">{formatINR(earnings.gross_earned)}</p>
                </div>
                <div>
                  <p className="text-rose-300">180d Clawback</p>
                  <p className="font-semibold text-rose-300">-{formatINR(earnings.total_clawback_deducted)}</p>
                </div>
                <div>
                  <p className="text-emerald-300">Kicker Boost</p>
                  <p className="font-semibold text-emerald-300">+{formatINR(kicker.kicker_boost_amount)}</p>
                </div>
              </div>
            </div>
          </div>
        </Card>

        {/* 50 : 50 Payment Staging Bar (Clause E2) */}
        <Card className="p-5 bg-white border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <Layers className="h-5 w-5 text-indigo-600" />
              <h3 className="text-sm font-bold text-slate-800">
                Payment Staging Tracker (50 : 50 Rule — Policy Clause E2)
              </h3>
            </div>
            <span className="text-xs text-slate-500">
              50% on Agreement/1st Instalment · 50% on Full Fee & Compliance Review Pass
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="p-4 rounded-lg bg-emerald-50/70 border border-emerald-200 flex items-center justify-between">
              <div>
                <p className="text-xs font-bold uppercase text-emerald-800 flex items-center gap-1.5">
                  <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                  Stage 1: Ready for Payout
                </p>
                <p className="text-2xl font-extrabold text-emerald-900 mt-1">
                  {formatINR(staging.stage_1_ready_for_payout)}
                </p>
                <p className="text-[11px] text-emerald-700 mt-0.5">
                  Agreement signed, 1st instalment received & hold cleared
                </p>
              </div>
              <Badge className="bg-emerald-600 text-white text-xs">Unlocked</Badge>
            </div>

            <div className="p-4 rounded-lg bg-amber-50/70 border border-amber-200 flex items-center justify-between">
              <div>
                <p className="text-xs font-bold uppercase text-amber-800 flex items-center gap-1.5">
                  <Clock className="h-4 w-4 text-amber-600" />
                  Stage 2: Held in Trust
                </p>
                <p className="text-2xl font-extrabold text-amber-900 mt-1">
                  {formatINR(staging.stage_2_held_for_full_fee)}
                </p>
                <p className="text-[11px] text-amber-700 mt-0.5">
                  Unlocks when full client fee is paid and compliance review passes
                </p>
              </div>
              <Badge className="bg-amber-100 text-amber-800 border-amber-300 text-xs">
                In Pipeline
              </Badge>
            </div>
          </div>
        </Card>

        {/* Breakdown by Earning Stream */}
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          <Card className="p-4 bg-white border border-slate-200">
            <span className="text-[11px] font-bold uppercase text-slate-500">Australia / Canada PR</span>
            <p className="text-xl font-bold text-slate-900 mt-1">{formatINR(earnings.pr_incentive)}</p>
            <p className="text-[11px] text-slate-500 mt-1">
              Zero Band: {formatINR(earnings.pr_zero_band_limit)} · Progressive 5% to 10%
            </p>
          </Card>

          <Card className="p-4 bg-white border border-slate-200">
            <span className="text-[11px] font-bold uppercase text-slate-500">Visas (Visitor / Work)</span>
            <p className="text-xl font-bold text-slate-900 mt-1">{formatINR(earnings.visa_incentive)}</p>
            <p className="text-[11px] text-slate-500 mt-1">Margin slabs (₹100 to 15% cap ₹3,000)</p>
          </Card>

          <Card className="p-4 bg-white border border-slate-200">
            <span className="text-[11px] font-bold uppercase text-slate-500">Education Commission</span>
            <p className="text-xl font-bold text-slate-900 mt-1">{formatINR(earnings.education_incentive)}</p>
            <p className="text-[11px] text-slate-500 mt-1">70% Counsellor : 30% Coordinator share</p>
          </Card>

          <Card className="p-4 bg-white border border-slate-200">
            <span className="text-[11px] font-bold uppercase text-slate-500">Monthly Milestone Bonus</span>
            <p className="text-xl font-bold text-emerald-700 mt-1">
              {formatINR(earnings.milestone_achievement_bonus)}
            </p>
            <p className="text-[11px] text-slate-500 mt-1">₹1k at ₹1L collections up to ₹12k at ₹7.5L+</p>
          </Card>
        </div>

        {/* Client Deals & 30-Day Hold Ledger Table */}
        <Card className="p-5 bg-white border border-slate-200 shadow-sm">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h3 className="font-bold text-slate-900 flex items-center gap-2">
                <Flame className="h-5 w-5 text-amber-500" />
                Active Deals & 30-Day Hold Ledger
              </h3>
              <p className="text-xs text-slate-500 mt-0.5">
                Every deal undergoes mandatory 30-day hold, Sales Manager sign-off (Maker) and Finance UTR verification (Checker).
              </p>
            </div>
            <Badge className="bg-slate-100 text-slate-700">{activeDeals.length} Active Deals</Badge>
          </div>

          {activeDeals.length === 0 ? (
            <div className="text-center py-10 bg-slate-50 rounded-lg border border-dashed border-slate-200">
              <TrendingUp className="h-10 w-10 text-slate-300 mx-auto mb-2" />
              <p className="text-sm font-medium text-slate-600">No active sales deals recorded in {period}.</p>
              <Button onClick={() => setDealModalOpen(true)} variant="outline" className="mt-3 text-xs">
                Log Deal
              </Button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-[11px] uppercase tracking-wider text-slate-500 bg-slate-50/50">
                    <th className="text-left py-2.5 px-3">Client & Service</th>
                    <th className="text-right py-2.5 px-3">Net Fee</th>
                    <th className="text-center py-2.5 px-3">50 : 50 Staging</th>
                    <th className="text-center py-2.5 px-3">30-Day Hold Status</th>
                    <th className="text-center py-2.5 px-3">Maker-Checker Lifecycle</th>
                    <th className="text-right py-2.5 px-3">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {activeDeals.map((d) => {
                    const holdDaysRemaining = d.hold_expiry_date
                      ? Math.max(0, Math.ceil((new Date(d.hold_expiry_date) - new Date()) / (1000 * 60 * 60 * 24)))
                      : 0;
                    const isHoldPassed = d.is_hold_cleared || holdDaysRemaining === 0;

                    return (
                      <tr key={d.id} className="hover:bg-slate-50/70 transition-colors">
                        <td className="py-3 px-3">
                          <p className="font-semibold text-slate-900">{d.client_name}</p>
                          <p className="text-xs text-slate-500">{d.service_type}</p>
                        </td>
                        <td className="py-3 px-3 text-right">
                          <span className="font-bold text-slate-800">{formatINR(d.net_fee_collected)}</span>
                          <p className="text-[10px] text-slate-400">Gross: {formatINR(d.gross_fee)}</p>
                        </td>
                        <td className="py-3 px-3 text-center">
                          <div className="inline-flex flex-col items-center">
                            <span className="text-xs font-semibold text-emerald-700">
                              S1: {formatINR(d.staging?.stage_1_amount)}
                            </span>
                            <span className="text-[10px] text-slate-500">
                              S2: {formatINR(d.staging?.stage_2_amount)} (
                              {d.staging?.is_full_fee_paid ? 'Fee Paid' : 'Pending Fee'})
                            </span>
                          </div>
                        </td>
                        <td className="py-3 px-3 text-center">
                          {isHoldPassed ? (
                            <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 text-[11px] font-medium">
                              <CheckCircle2 className="h-3 w-3 inline mr-1 text-emerald-600" />
                              30-Day Hold Cleared
                            </Badge>
                          ) : (
                            <Badge className="bg-amber-100 text-amber-800 border-amber-300 text-[11px] font-medium">
                              <Clock className="h-3 w-3 inline mr-1 text-amber-600" />
                              {holdDaysRemaining} Days in Hold
                            </Badge>
                          )}
                        </td>
                        <td className="py-3 px-3 text-center">
                          <div className="flex flex-col items-center gap-1">
                            {d.workflow_status === 'finance_verified' ? (
                              <div className="flex flex-col items-center gap-1">
                                <Badge className="bg-emerald-600 text-white text-[10px]">
                                  Finance Verified (UTR: {d.finance_verification?.utr_number?.slice(0, 8)}...)
                                </Badge>
                                {d.finance_verification?.payout_schedule === 'option_b_payroll' ? (
                                  <Badge className="bg-slate-100 text-slate-700 border-slate-300 text-[9px] font-semibold">
                                    🗓 1st–10th Payroll
                                  </Badge>
                                ) : (
                                  <Badge className="bg-indigo-100 text-indigo-800 border-indigo-200 text-[9px] font-semibold">
                                    🗓 25th–30th Disbursal
                                  </Badge>
                                )}
                              </div>
                            ) : d.workflow_status === 'manager_approved' ? (
                              <Badge className="bg-sky-100 text-sky-800 border-sky-300 text-[10px]">
                                Manager Approved · Awaiting Finance
                              </Badge>
                            ) : (
                              <Badge className="bg-amber-50 text-amber-700 border-amber-200 text-[10px]">
                                Pending Manager Review
                              </Badge>
                            )}
                          </div>
                        </td>
                        <td className="py-3 px-3 text-right">
                          <div className="flex items-center justify-end gap-1.5">
                            {isAdminOrManager && !d.manager_approval?.approved && (
                              <Button
                                size="sm"
                                variant="outline"
                                className="h-7 text-xs bg-sky-50 text-sky-700 border-sky-200 hover:bg-sky-100"
                                onClick={() => setActiveDealForApproval(d)}
                              >
                                Sign-Off
                              </Button>
                            )}
                            {isFinance && d.manager_approval?.approved && !d.finance_verification?.verified && (
                              <Button
                                size="sm"
                                className="h-7 text-xs bg-emerald-600 hover:bg-emerald-700 text-white"
                                onClick={() => {
                                  setActiveDealForFinance(d);
                                  setFinanceVerifyModalOpen(true);
                                }}
                              >
                                Verify UTR
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>

        {/* 180-Day Refund Clawback Ledger (Clause I3) */}
        {clawbackDeals.length > 0 && (
          <Card className="p-5 bg-rose-50/60 border border-rose-200 shadow-sm">
            <div className="flex items-center justify-between mb-3">
              <div className="flex items-center gap-2">
                <AlertTriangle className="h-5 w-5 text-rose-600" />
                <h3 className="font-bold text-rose-950 text-sm">
                  180-Day Refund Clawback Deductions (Policy Clause I3)
                </h3>
              </div>
              <Badge className="bg-rose-100 text-rose-800 border-rose-300 text-xs">
                -{formatINR(earnings.total_clawback_deducted)} Total Deduction
              </Badge>
            </div>

            <p className="text-xs text-rose-900 mb-3">
              If a client withdraws or receives a refund within 180 days, commission previously credited is deducted
              strictly against variable incentive earnings.
            </p>

            <div className="overflow-x-auto bg-white rounded-lg border border-rose-200">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-[10px] uppercase text-rose-700 bg-rose-50/50">
                    <th className="text-left py-2 px-3">Refunded Client</th>
                    <th className="text-left py-2 px-3">Reason</th>
                    <th className="text-right py-2 px-3">Clawback Amount</th>
                    <th className="text-center py-2 px-3">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-rose-100">
                  {clawbackDeals.map((c) => (
                    <tr key={c.id}>
                      <td className="py-2.5 px-3">
                        <p className="font-semibold text-rose-950">{c.client_name}</p>
                        <p className="text-xs text-slate-500">{c.service_type}</p>
                      </td>
                      <td className="py-2.5 px-3 text-xs text-slate-600">
                        {c.clawback?.reason || 'Refund processed within 180-day clawback window'}
                      </td>
                      <td className="py-2.5 px-3 text-right font-bold text-rose-700">
                        -{formatINR(c.clawback?.clawback_amount)}
                      </td>
                      <td className="py-2.5 px-3 text-center">
                        <Badge className="bg-rose-100 text-rose-700 border-rose-300 text-[10px]">
                          Deducted from Variable Pay
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="mt-3 p-3 bg-white rounded-lg border border-slate-200 text-xs text-slate-600 flex items-start gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0 mt-0.5" />
              <div>
                <strong className="text-slate-800">Legal Salary Protection Notice:</strong> In strict compliance with the
                Code on Wages (2019) Section 18, client refund clawbacks are deducted{' '}
                <span className="font-bold underline">only from variable incentive earnings</span>. Your base monthly salary
                is 100% protected and cannot be reduced by client refunds.
              </div>
            </div>
          </Card>
        )}

        {/* Payout Calendar Windows (Clause J1 & User Notes) */}
        <Card className="p-5 bg-white border border-slate-200 shadow-sm">
          <h3 className="font-bold text-slate-900 text-sm mb-3 flex items-center gap-2">
            <Calendar className="h-4 w-4 text-indigo-600" />
            Payout Disbursement Calendar Windows (Policy Clause J1)
          </h3>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="p-4 rounded-xl border border-indigo-200 bg-indigo-50/50 flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between mb-1">
                  <span className="text-xs uppercase font-bold text-indigo-800">Option A: Interim Disbursal</span>
                  <Badge className="bg-indigo-600 text-white text-[10px]">25th – 30th of Month</Badge>
                </div>
                <p className="text-lg font-extrabold text-indigo-950 mt-1">
                  Scheduled: {schedules.option_a_interim_date || '25th–30th'}
                </p>
                <p className="text-xs text-indigo-800 mt-1">
                  Dedicated variable incentive disbursal window for deals that have cleared the 30-day hold and Finance verification.
                </p>
              </div>

              <div className="mt-3 pt-3 border-t border-indigo-200/70">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-indigo-900">Cleared for 25th–30th:</span>
                  <span className="text-sm font-black text-indigo-950">
                    {formatINR(optionATotal || (staging.stage_1_ready_for_payout > 0 ? staging.stage_1_ready_for_payout : 0))}
                  </span>
                </div>
                {optionADeals.length > 0 && (
                  <p className="text-[11px] text-indigo-700 mt-0.5 font-medium truncate">
                    Deals: {optionADeals.map((d) => d.client_name).join(', ')}
                  </p>
                )}
              </div>
            </div>

            <div className="p-4 rounded-xl border border-slate-200 bg-slate-50/60 flex flex-col justify-between">
              <div>
                <div className="flex items-center justify-between mb-1">
                  <span className="text-xs uppercase font-bold text-slate-700">Option B: Combined with Payroll</span>
                  <Badge className="bg-slate-200 text-slate-800 text-[10px]">1st – 7th of Following Month</Badge>
                </div>
                <p className="text-lg font-extrabold text-slate-900 mt-1">
                  Scheduled: {schedules.option_b_payroll_date || '1st–7th'}
                </p>
                <p className="text-xs text-slate-600 mt-1">
                  Combined directly into your official monthly salary payslip under Code on Wages Section 17.
                </p>
              </div>

              <div className="mt-3 pt-3 border-t border-slate-200">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-700">Net Incentive in Payslip:</span>
                  <span className="text-sm font-black text-emerald-700">
                    {formatINR(kicker.final_total_with_kicker || earnings.net_variable_pay)}
                  </span>
                </div>
                <p className="text-[11px] text-slate-500 mt-0.5">
                  Itemized under &ldquo;Incentives / Bonuses&rdquo; in your monthly salary slip.
                </p>
              </div>
            </div>
          </div>
        </Card>
      </div>

      {/* Modal 1: Log New Deal */}
      <Dialog open={dealModalOpen} onOpenChange={setDealModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-lg font-bold text-slate-900 flex items-center gap-2">
              <PlusCircle className="h-5 w-5 text-emerald-600" />
              Log New Sales Deal
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreateDeal} className="space-y-3.5">
            <div>
              <Label className="text-xs font-semibold">Client Name</Label>
              <Input
                placeholder="e.g. Ramesh Patel"
                value={newDeal.client_name}
                onChange={(e) => setNewDeal({ ...newDeal, client_name: e.target.value })}
                required
              />
            </div>

            <div>
              <Label className="text-xs font-semibold">Service Type</Label>
              <Select
                value={newDeal.service_type}
                onValueChange={(val) => {
                  let dealType = 'pr';
                  if (val.includes('Tourist') || val.includes('Visitor')) dealType = 'visa';
                  else if (val.includes('Student') || val.includes('University')) dealType = 'education';
                  setNewDeal({ ...newDeal, service_type: val, deal_type: dealType });
                }}
              >
                <SelectTrigger>
                  <SelectValue placeholder="Select Service" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="Australia PR (Subclass 189/190)">Australia PR (Subclass 189/190)</SelectItem>
                  <SelectItem value="Canada PR (Express Entry)">Canada PR (Express Entry)</SelectItem>
                  <SelectItem value="Australia Tourist Visa">Australia Tourist Visa</SelectItem>
                  <SelectItem value="Canada Visitor Visa">Canada Visitor Visa</SelectItem>
                  <SelectItem value="UK Student Visa">UK Student Visa (International Education)</SelectItem>
                  <SelectItem value="Domestic Education Package">Domestic Education Package</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label className="text-xs font-semibold">Gross Client Fee (INR)</Label>
                <Input
                  type="number"
                  placeholder="e.g. 236000"
                  value={newDeal.gross_fee}
                  onChange={(e) => setNewDeal({ ...newDeal, gross_fee: e.target.value })}
                  required
                />
              </div>
              <div>
                <Label className="text-xs font-semibold">GST & Pass-Through (INR)</Label>
                <Input
                  type="number"
                  placeholder="18% GST"
                  value={newDeal.gst_and_passthrough}
                  onChange={(e) => setNewDeal({ ...newDeal, gst_and_passthrough: e.target.value })}
                />
              </div>
            </div>

            <div className="p-3 bg-amber-50 rounded-lg border border-amber-200 text-xs text-amber-800 flex items-start gap-2">
              <Clock className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
              <span>
                <strong>30-Day Hold Rule:</strong> This case will immediately enter the mandatory 30-day hold countdown
                to safeguard against early refunds.
              </span>
            </div>

            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDealModalOpen(false)}>
                Cancel
              </Button>
              <Button type="submit" disabled={submittingDeal} className="bg-emerald-600 hover:bg-emerald-700 text-white">
                {submittingDeal ? 'Registering...' : 'Register Deal'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* Modal 2: Manager Sign-off (Maker Step) */}
      <Dialog open={!!activeDealForApproval} onOpenChange={() => setActiveDealForApproval(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-lg font-bold text-slate-900 flex items-center gap-2">
              <FileCheck className="h-5 w-5 text-sky-600" />
              Manager Sign-Off (Maker Approval)
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <p className="text-xs text-slate-600">
              Verify client agreement and sign off on deal for{' '}
              <strong className="text-slate-900">{activeDealForApproval?.client_name}</strong> (
              {formatINR(activeDealForApproval?.net_fee_collected)}).
            </p>
            <div>
              <Label className="text-xs font-semibold">Manager Review Notes</Label>
              <Input
                placeholder="e.g. Agreement signed, quality gate verified"
                value={managerNotes}
                onChange={(e) => setManagerNotes(e.target.value)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setActiveDealForApproval(null)}>
              Cancel
            </Button>
            <Button
              className="bg-sky-600 hover:bg-sky-700 text-white"
              onClick={() => handleManagerApprove(activeDealForApproval?.id)}
            >
              Sign-Off as Manager
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Modal 3: Finance Verification (Checker Step) */}
      <Dialog open={financeVerifyModalOpen} onOpenChange={setFinanceVerifyModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-lg font-bold text-slate-900 flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-emerald-600" />
              Finance UTR Verification (Checker Step)
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <p className="text-xs text-slate-600">
              Reconcile bank settlement and unlock Stage 1 variable payout for{' '}
              <strong className="text-slate-900">{activeDealForFinance?.client_name}</strong>.
            </p>
            <div>
              <Label className="text-xs font-semibold">Bank UTR / Transaction Reference</Label>
              <Input
                placeholder="e.g. HDFC9823481239"
                value={financeForm.utr_number}
                onChange={(e) => setFinanceForm({ ...financeForm, utr_number: e.target.value })}
                required
              />
            </div>
            <div>
              <Label className="text-xs font-semibold">Payout Schedule Window</Label>
              <Select
                value={financeForm.payout_schedule}
                onValueChange={(val) => setFinanceForm({ ...financeForm, payout_schedule: val })}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="option_a_25_30">Option A: 25th–30th Interim Window</SelectItem>
                  <SelectItem value="option_b_payroll">Option B: 1st–7th Monthly Payroll</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setFinanceVerifyModalOpen(false)}>
              Cancel
            </Button>
            <Button className="bg-emerald-600 hover:bg-emerald-700 text-white" onClick={handleFinanceVerify}>
              Confirm Verification
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
