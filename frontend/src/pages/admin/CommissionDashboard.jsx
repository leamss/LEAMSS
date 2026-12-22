/**
 * LEAMSS Admin Sales Incentive & Commission Management Dashboard
 * Compliant with Policy LEAMSS-HR-09 v1.1, Amendment 1
 *
 * Provides:
 * 1. Company-wide Policy v1.1 Team Calculation Overview:
 *    - All Sales Persons' Net Collections, Target Achievement %
 *    - Progressive PR Bands, Visa slabs, Edu splits, Milestone bonuses
 *    - 50 : 50 Payment Staging (Stage 1 Ready vs Stage 2 Held)
 *    - 30-Day Hold countdown tracking
 *    - Maker-Checker Actions: Sales Manager Review (Maker) and Finance UTR Verification (Checker)
 *    - 180-Day Refund Clawback adjustments
 * 2. Tab for Legacy Flat Slab Leaderboard & Deal Ledger
 */

import { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  ArrowLeft,
  Trophy,
  CheckCircle,
  IndianRupee,
  Crown,
  TrendingUp,
  Trash2,
  Layers,
  ShieldCheck,
  Clock,
  AlertTriangle,
  Flame,
  FileCheck,
  Users,
  Calendar,
  ExternalLink,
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

const STATUS_COLOR = {
  pending: 'bg-amber-100 text-amber-700',
  approved: 'bg-sky-100 text-sky-700',
  paid: 'bg-emerald-100 text-emerald-700',
  reversed: 'bg-rose-100 text-rose-700',
};

export default function CommissionDashboard() {
  const navigate = useNavigate();
  const [period, setPeriod] = useState(currentPeriod());
  const [activeTab, setActiveTab] = useState('policy_v1_team'); // 'policy_v1_team' | 'legacy_ledger'

  // Policy v1.1 team summary state
  const [teamSummary, setTeamSummary] = useState(null);
  const [loadingTeam, setLoadingTeam] = useState(true);

  // Legacy state
  const [entries, setEntries] = useState([]);
  const [leaderboard, setLeaderboard] = useState([]);
  const [legacyStats, setLegacyStats] = useState({ total_revenue: 0, total_commission: 0 });
  const [statusFilter, setStatusFilter] = useState('');
  const [loadingLegacy, setLoadingLegacy] = useState(false);

  // Modals for maker-checker
  const [approvalModalDeal, setApprovalModalDeal] = useState(null);
  const [approvalNotes, setApprovalNotes] = useState('');

  const [financeModalDeal, setFinanceModalDeal] = useState(null);
  const [financeForm, setFinanceForm] = useState({
    utr_number: '',
    payout_schedule: 'option_a_25_30',
    notes: 'Verified bank settlement against HDFC current account',
  });

  const loadTeamSummary = useCallback(async () => {
    setLoadingTeam(true);
    try {
      const token = localStorage.getItem('token');
      const res = await axios.get(`${API}/sales-incentive/admin/team-summary?period=${period}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setTeamSummary(res.data);
    } catch (e) {
      toast.error('Failed to load team sales incentive summary');
    } finally {
      setLoadingTeam(false);
    }
  }, [period]);

  const loadLegacy = useCallback(async () => {
    setLoadingLegacy(true);
    try {
      const token = localStorage.getItem('token');
      const headers = { Authorization: `Bearer ${token}` };
      const [eRes, lRes] = await Promise.all([
        axios.get(`${API}/sales-commission/all?period=${period}${statusFilter ? `&status=${statusFilter}` : ''}`, { headers }),
        axios.get(`${API}/sales-commission/leaderboard?period=${period}`, { headers }),
      ]);
      setEntries(eRes.data.entries || []);
      setLeaderboard(lRes.data.leaderboard || []);
      setLegacyStats({ total_revenue: eRes.data.total_revenue || 0, total_commission: eRes.data.total_commission || 0 });
    } catch (e) {
      toast.error('Failed to load legacy commission entries');
    } finally {
      setLoadingLegacy(false);
    }
  }, [period, statusFilter]);

  useEffect(() => {
    if (activeTab === 'policy_v1_team') {
      loadTeamSummary();
    } else {
      loadLegacy();
    }
  }, [activeTab, loadTeamSummary, loadLegacy]);

  // Maker sign-off action
  const handleManagerApprove = async () => {
    if (!approvalModalDeal) return;
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/sales-incentive/deals/${approvalModalDeal.id}/manager-approve`,
        { notes: approvalNotes || 'Approved by Sales Manager' },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success('Deal approved by Manager (Maker sign-off complete)');
      setApprovalModalDeal(null);
      setApprovalNotes('');
      loadTeamSummary();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Approval failed');
    }
  };

  // Checker verify action
  const handleFinanceVerify = async () => {
    if (!financeModalDeal || !financeForm.utr_number) {
      toast.error('Please enter the Bank UTR / Reference number');
      return;
    }
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/sales-incentive/deals/${financeModalDeal.id}/finance-verify`,
        financeForm,
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success('Finance verified bank settlement! Stage 1 unlocked.');
      setFinanceModalDeal(null);
      loadTeamSummary();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Verification failed');
    }
  };

  // Clawback action
  const handleClawbackDeal = async (deal) => {
    if (!deal) return;
    const reason = window.prompt(`Apply 180-day refund clawback for "${deal.client_name}"? Enter clawback reason:`, 'Client refund processed');
    if (!reason) return;
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/sales-incentive/deals/${deal.id}/clawback`,
        { reason, refund_amount: Number(deal.staging?.stage_1_amount || deal.base_incentive || 0) },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(`Clawback applied for ${deal.client_name}`);
      loadTeamSummary();
    } catch (e) {
      toast.error(e?.response?.data?.detail || 'Clawback failed');
    }
  };

  // Legacy action
  const actionLegacy = async (entryId, type, payload = {}) => {
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/sales-commission/entries/${entryId}/${type}`, payload, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(`${type} completed`);
      loadLegacy();
    } catch (e) {
      toast.error(e?.response?.data?.detail || `${type} failed`);
    }
  };

  const totals = teamSummary?.company_totals || {};
  const salespersons = teamSummary?.salespersons || [];

  return (
    <div className="min-h-screen bg-slate-50/70 p-6" data-testid="commission-dashboard-page">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white p-5 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex items-center gap-3">
            <button
              onClick={() => navigate('/admin')}
              className="p-2 rounded-lg hover:bg-slate-100 transition-colors"
              data-testid="back-to-admin"
            >
              <ArrowLeft className="h-5 w-5 text-slate-700" />
            </button>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2">
                  <IndianRupee className="h-6 w-6 text-emerald-600" />
                  Sales Incentive Admin Center
                </h1>
                <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 text-xs font-semibold">
                  Policy LEAMSS-HR-09 v1.1
                </Badge>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                Executive & Finance Control: Team-wide Progressive Calculations, 50:50 Staging, Maker-Checker & Clawbacks.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => navigate('/sales/my-commission')}
              className="text-xs text-slate-700 flex items-center gap-1.5"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              My Incentive Portal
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

        {/* Tab Controls */}
        <div className="flex items-center gap-2 border-b border-slate-200 pb-2">
          <Button
            variant={activeTab === 'policy_v1_team' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setActiveTab('policy_v1_team')}
            className={`text-xs ${activeTab === 'policy_v1_team' ? 'bg-slate-900 text-white' : 'text-slate-700'}`}
          >
            <Users className="h-3.5 w-3.5 mr-1.5" />
            Policy v1.1 Team Incentive Hub
          </Button>
          <Button
            variant={activeTab === 'legacy_ledger' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setActiveTab('legacy_ledger')}
            className={`text-xs ${activeTab === 'legacy_ledger' ? 'bg-slate-900 text-white' : 'text-slate-700'}`}
          >
            <Layers className="h-3.5 w-3.5 mr-1.5" />
            Legacy Slabs & Entries Ledger
          </Button>
        </div>

        {/* TAB 1: Policy v1.1 Team Calculation Hub */}
        {activeTab === 'policy_v1_team' && (
          <div className="space-y-6">
            {/* Company Totals Overview */}
            <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
              <Card className="p-3 bg-white border border-slate-200">
                <span className="text-[10px] font-bold uppercase text-slate-500">Net Collections</span>
                <p className="text-lg font-bold text-slate-900 mt-1">{formatINR(totals.net_collections)}</p>
                <p className="text-[10px] text-slate-400">Excl. GST & Pass-through</p>
              </Card>

              <Card className="p-3 bg-white border border-slate-200">
                <span className="text-[10px] font-bold uppercase text-slate-500">Gross Variable</span>
                <p className="text-lg font-bold text-slate-900 mt-1">{formatINR(totals.gross_incentives)}</p>
                <p className="text-[10px] text-slate-400">PR + Visas + Edu + Bonus</p>
              </Card>

              <Card className="p-3 bg-rose-50/70 border border-rose-200">
                <span className="text-[10px] font-bold uppercase text-rose-700">180d Clawbacks</span>
                <p className="text-lg font-bold text-rose-700 mt-1">-{formatINR(totals.clawback_deductions)}</p>
                <p className="text-[10px] text-rose-600">Client refunds deducted</p>
              </Card>

              <Card className="p-3 bg-emerald-50/70 border border-emerald-200">
                <span className="text-[10px] font-bold uppercase text-emerald-800">Net Payable</span>
                <p className="text-lg font-bold text-emerald-800 mt-1">{formatINR(totals.net_variable_payable)}</p>
                <p className="text-[10px] text-emerald-600">Variable take-home</p>
              </Card>

              <Card className="p-3 bg-teal-50/70 border border-teal-200">
                <span className="text-[10px] font-bold uppercase text-teal-800">Stage 1 Ready</span>
                <p className="text-lg font-bold text-teal-800 mt-1">{formatINR(totals.stage_1_ready_for_payout)}</p>
                <p className="text-[10px] text-teal-600">50% on agreement/1st inst</p>
              </Card>

              <Card className="p-3 bg-amber-50/70 border border-amber-200">
                <span className="text-[10px] font-bold uppercase text-amber-800">Stage 2 Held</span>
                <p className="text-lg font-bold text-amber-800 mt-1">{formatINR(totals.stage_2_held_in_trust)}</p>
                <p className="text-[10px] text-amber-600">Held for full fee & audit</p>
              </Card>
            </div>

            {/* Sales Persons Team Calculation Cards */}
            <div className="space-y-4">
              <h3 className="font-bold text-slate-900 text-sm flex items-center gap-2">
                <Users className="h-4 w-4 text-emerald-600" />
                Sales Team Calculations & Maker-Checker Disbursal Status ({period})
              </h3>

              {loadingTeam ? (
                <div className="text-center py-10 bg-white rounded-xl border border-slate-200">
                  <p className="text-xs text-slate-500">Loading team calculation breakdown...</p>
                </div>
              ) : salespersons.length === 0 ? (
                <div className="text-center py-10 bg-white rounded-xl border border-slate-200">
                  <p className="text-xs text-slate-500 italic">No sales deals logged for {period}.</p>
                </div>
              ) : (
                salespersons.map((sp) => (
                  <Card key={sp.user_id} className="p-5 bg-white border border-slate-200 shadow-sm space-y-4">
                    {/* Rep Header */}
                    <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 border-b border-slate-100 pb-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <h4 className="font-bold text-slate-900 text-base">{sp.user_name}</h4>
                          <Badge className="bg-slate-100 text-slate-700 text-[10px]">
                            {sp.deal_count} Active Deal{sp.deal_count !== 1 ? 's' : ''}
                          </Badge>
                          {sp.clawback_count > 0 && (
                            <Badge className="bg-rose-100 text-rose-700 border-rose-300 text-[10px]">
                              {sp.clawback_count} Refund Clawback
                            </Badge>
                          )}
                        </div>
                        <p className="text-xs text-slate-500 mt-0.5">
                          Net Collections: <strong className="text-slate-800">{formatINR(sp.net_collections)}</strong> ·
                          {sp.cost_allocation_incentive > 0 && <span> Cost Allocations: <strong className="text-emerald-700">{formatINR(sp.cost_allocation_incentive)}</strong> ·</span>}
                          PR: {formatINR(sp.pr_incentive)} · Visas: {formatINR(sp.visa_incentive)} · Edu: {formatINR(sp.edu_incentive)} ·
                          Milestone Bonus: {formatINR(sp.milestone_bonus)}
                        </p>
                      </div>

                      <div className="flex items-center gap-4 text-right">
                        <div>
                          <span className="text-[10px] uppercase font-bold text-slate-500">Net Incentive Payable</span>
                          <p className="text-xl font-extrabold text-emerald-700">{formatINR(sp.net_incentive_payable)}</p>
                          {sp.clawback_deducted > 0 && (
                            <span className="text-[10px] text-rose-600 font-medium">
                              (after -{formatINR(sp.clawback_deducted)} clawback)
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Staging & Approvals Status */}
                    <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
                      <div className="p-3 rounded-lg bg-teal-50 border border-teal-200">
                        <span className="text-[10px] font-bold uppercase text-teal-800">Stage 1 (Unlocked)</span>
                        <p className="text-base font-bold text-teal-900 mt-0.5">{formatINR(sp.stage_1_ready)}</p>
                        <p className="text-[10px] text-teal-700">Ready for payment disbursal</p>
                      </div>

                      <div className="p-3 rounded-lg bg-amber-50 border border-amber-200">
                        <span className="text-[10px] font-bold uppercase text-amber-800">Stage 2 (Held)</span>
                        <p className="text-base font-bold text-amber-900 mt-0.5">{formatINR(sp.stage_2_held)}</p>
                        <p className="text-[10px] text-amber-700">Awaiting full fee & compliance</p>
                      </div>

                      <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex flex-col justify-center">
                        <span className="text-[10px] font-bold uppercase text-slate-500">Maker Sign-Off</span>
                        <p className="text-xs font-semibold text-slate-800 mt-0.5">
                          {sp.pending_manager_approvals === 0 ? (
                            <span className="text-emerald-700 flex items-center gap-1">
                              <CheckCircle className="h-3 w-3" /> All Deals Signed-Off
                            </span>
                          ) : (
                            <span className="text-amber-700 font-medium">
                              {sp.pending_manager_approvals} Deal(s) Pending Manager
                            </span>
                          )}
                        </p>
                      </div>

                      <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 flex flex-col justify-center">
                        <span className="text-[10px] font-bold uppercase text-slate-500">Checker Finance Verification</span>
                        <p className="text-xs font-semibold text-slate-800 mt-0.5">
                          {sp.pending_finance_verifications === 0 ? (
                            <span className="text-emerald-700 flex items-center gap-1">
                              <ShieldCheck className="h-3 w-3" /> Bank UTR Reconciled
                            </span>
                          ) : (
                            <span className="text-sky-700 font-medium">
                              {sp.pending_finance_verifications} Deal(s) Pending Finance
                            </span>
                          )}
                        </p>
                      </div>
                    </div>

                    {/* Deal Breakdown Table */}
                    <div className="overflow-x-auto bg-slate-50/50 rounded-lg border border-slate-200">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="border-b text-[10px] uppercase text-slate-500 bg-slate-100/60">
                            <th className="text-left py-2 px-3">Client Case</th>
                            <th className="text-right py-2 px-3">Net Collected</th>
                            <th className="text-center py-2 px-3">Stage 1 (50%)</th>
                            <th className="text-center py-2 px-3">30-Day Hold</th>
                            <th className="text-center py-2 px-3">Maker-Checker</th>
                            <th className="text-right py-2 px-3">Admin Action</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-200/60">
                          {sp.deals.map((d) => {
                            const isClawback = d.clawback?.is_clawback;
                            const holdDaysRemaining = d.hold_expiry_date
                              ? Math.max(0, Math.ceil((new Date(d.hold_expiry_date) - new Date()) / (1000 * 60 * 60 * 24)))
                              : 0;
                            const isHoldPassed = d.is_hold_cleared || holdDaysRemaining === 0;

                            if (isClawback) {
                              return (
                                <tr key={d.id} className="bg-rose-50/40">
                                  <td className="py-2 px-3">
                                    <span className="font-semibold text-rose-900">{d.client_name}</span>
                                    <p className="text-[10px] text-rose-600 font-medium">
                                      {d.clawback?.reason || 'Client Refund (180-day clawback)'}
                                    </p>
                                  </td>
                                  <td className="py-2 px-3 text-right font-medium text-slate-600">
                                    {formatINR(d.clawback?.refund_amount || d.net_fee_collected)}
                                    <p className="text-[10px] text-rose-600 font-semibold">Refunded</p>
                                  </td>
                                  <td className="py-2 px-3 text-center font-bold text-rose-700">
                                    -{formatINR(d.clawback?.clawback_amount)}
                                  </td>
                                  <td className="py-2 px-3 text-center text-slate-400">—</td>
                                  <td className="py-2 px-3 text-center">
                                    <Badge className="bg-rose-100 text-rose-800 border-rose-300 text-[10px]">
                                      Clawback Deducted
                                    </Badge>
                                  </td>
                                  <td className="py-2 px-3 text-right text-slate-400">—</td>
                                </tr>
                              );
                            }

                            return (
                              <tr key={d.id} className="hover:bg-white transition-colors">
                                <td className="py-2 px-3">
                                  <span className="font-semibold text-slate-800">{d.client_name}</span>
                                  <p className="text-[10px] text-slate-500">{d.service_type}</p>
                                </td>
                                <td className="py-2 px-3 text-right font-semibold text-slate-800">
                                  {formatINR(d.net_fee_collected)}
                                </td>
                                <td className="py-2 px-3 text-center text-emerald-700 font-bold">
                                  {formatINR(d.staging?.stage_1_amount)}
                                </td>
                                <td className="py-2 px-3 text-center">
                                  {isHoldPassed ? (
                                    <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 text-[10px]">
                                      Hold Cleared
                                    </Badge>
                                  ) : (
                                    <Badge className="bg-amber-100 text-amber-800 border-amber-300 text-[10px]">
                                      {holdDaysRemaining}d in Hold
                                    </Badge>
                                  )}
                                </td>
                                <td className="py-2 px-3 text-center">
                                  {d.workflow_status === 'finance_verified' ? (
                                    <div className="flex flex-col items-center gap-0.5">
                                      <Badge className="bg-emerald-600 text-white text-[9px]">
                                        Finance Verified
                                      </Badge>
                                      {d.finance_verification?.payout_schedule === 'option_b_payroll' ? (
                                        <Badge className="bg-slate-100 text-slate-700 border-slate-300 text-[8px] px-1 py-0 font-medium">
                                          1st–10th Payroll
                                        </Badge>
                                      ) : (
                                        <Badge className="bg-indigo-50 text-indigo-700 border-indigo-200 text-[8px] px-1 py-0 font-medium">
                                          25th–30th Disbursal
                                        </Badge>
                                      )}
                                    </div>
                                  ) : d.workflow_status === 'manager_approved' ? (
                                    <Badge className="bg-sky-100 text-sky-800 border-sky-300 text-[9px]">
                                      Manager Signed-Off
                                    </Badge>
                                  ) : (
                                    <Badge className="bg-amber-50 text-amber-800 border-amber-200 text-[9px]">
                                      Pending Manager
                                    </Badge>
                                  )}
                                </td>
                                <td className="py-2 px-3 text-right">
                                  <div className="flex items-center justify-end gap-1">
                                    {!d.manager_approval?.approved && (
                                      <Button
                                        size="sm"
                                        variant="outline"
                                        className="h-6 text-[10px] px-2 bg-sky-50 text-sky-700 border-sky-200"
                                        onClick={() => setApprovalModalDeal(d)}
                                      >
                                        Sign-Off
                                      </Button>
                                    )}
                                    {d.manager_approval?.approved && !d.finance_verification?.verified && (
                                      <Button
                                        size="sm"
                                        className="h-6 text-[10px] px-2 bg-emerald-600 hover:bg-emerald-700 text-white"
                                        onClick={() => {
                                          setFinanceModalDeal(d);
                                          setFinanceForm((prev) => ({ ...prev, utr_number: '' }));
                                        }}
                                      >
                                        Verify UTR
                                      </Button>
                                    )}
                                    {d.finance_verification?.verified && (
                                      <Button
                                        size="sm"
                                        variant="outline"
                                        className="h-6 text-[10px] px-2 text-rose-700 border-rose-200 hover:bg-rose-50"
                                        onClick={() => handleClawbackDeal(d)}
                                      >
                                        Clawback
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
                  </Card>
                ))
              )}
            </div>
          </div>
        )}

        {/* TAB 2: Legacy Flat Slabs & Ledger */}
        {activeTab === 'legacy_ledger' && (
          <div className="space-y-6">
            <div className="flex justify-between items-center">
              <h3 className="font-bold text-slate-800 text-sm">Legacy Slabs & Commission Entries</h3>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/admin/sales/commission-slabs')}
                data-testid="manage-slabs-btn"
                className="text-xs"
              >
                <Trophy className="h-3.5 w-3.5 mr-1.5" />
                Configure Slabs
              </Button>
            </div>

            {/* Stats */}
            <div className="grid grid-cols-3 gap-3">
              <Card className="p-4 bg-emerald-50 border-emerald-200">
                <p className="text-xs font-bold uppercase text-emerald-800">Total Revenue</p>
                <p className="text-2xl font-extrabold text-emerald-900 mt-1" data-testid="total-revenue">
                  {formatINR(legacyStats.total_revenue)}
                </p>
                <p className="text-[10px] text-emerald-700 mt-1">{period}</p>
              </Card>
              <Card className="p-4 bg-sky-50 border-sky-200">
                <p className="text-xs font-bold uppercase text-sky-800">Total Commission</p>
                <p className="text-2xl font-extrabold text-sky-900 mt-1" data-testid="total-commission">
                  {formatINR(legacyStats.total_commission)}
                </p>
                <p className="text-[10px] text-sky-700 mt-1">{entries.length} entries</p>
              </Card>
              <Card className="p-4 bg-amber-50 border-amber-200">
                <p className="text-xs font-bold uppercase text-amber-800">Avg Rate</p>
                <p className="text-2xl font-extrabold text-amber-900 mt-1">
                  {legacyStats.total_revenue > 0
                    ? `${((legacyStats.total_commission / legacyStats.total_revenue) * 100).toFixed(1)}%`
                    : '—'}
                </p>
                <p className="text-[10px] text-amber-700 mt-1">across entries</p>
              </Card>
            </div>

            {/* Leaderboard */}
            <Card className="p-5" data-testid="leaderboard-card">
              <h2 className="font-bold flex items-center gap-2 mb-4 text-sm">
                <Crown className="h-4 w-4 text-amber-500" />
                Top Performers Leaderboard
              </h2>
              {leaderboard.length === 0 ? (
                <p className="text-xs text-slate-400 italic text-center py-4">No data for {period}</p>
              ) : (
                <div className="space-y-2">
                  {leaderboard.slice(0, 10).map((l, i) => (
                    <div
                      key={l.user_id}
                      className="flex items-center gap-3 p-2 bg-slate-50 rounded"
                      data-testid={`lb-row-${i}`}
                    >
                      <span
                        className={`w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold ${
                          i === 0
                            ? 'bg-amber-500 text-white'
                            : i === 1
                            ? 'bg-slate-400 text-white'
                            : i === 2
                            ? 'bg-orange-500 text-white'
                            : 'bg-slate-200 text-slate-700'
                        }`}
                      >
                        {i + 1}
                      </span>
                      <div className="flex-1">
                        <p className="font-medium text-xs">{l.user_name || l.user_email}</p>
                        <p className="text-[10px] text-slate-500">
                          {l.deal_count} deal{l.deal_count !== 1 ? 's' : ''}
                        </p>
                      </div>
                      <div className="text-right">
                        <p className="text-xs font-bold text-emerald-700">{formatINR(l.total_revenue)}</p>
                        <p className="text-[10px] text-sky-600">
                          <TrendingUp className="h-2.5 w-2.5 inline" /> {formatINR(l.total_commission)}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </Card>

            {/* Entries Table */}
            <Card className="p-5" data-testid="entries-card">
              <div className="flex items-center justify-between mb-3">
                <h2 className="font-bold text-sm">Commission Entries</h2>
                <div className="flex gap-1.5 text-xs">
                  {['', 'pending', 'approved', 'paid', 'reversed'].map((s) => (
                    <button
                      key={s}
                      onClick={() => setStatusFilter(s)}
                      className={`px-2.5 py-1 rounded text-xs ${
                        statusFilter === s ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600'
                      }`}
                      data-testid={`filter-${s || 'all'}`}
                    >
                      {s || 'All'}
                    </button>
                  ))}
                </div>
              </div>

              {loadingLegacy ? (
                <p className="text-xs text-slate-500 text-center py-6">Loading entries...</p>
              ) : entries.length === 0 ? (
                <p className="text-xs text-slate-400 italic text-center py-6">No entries for {period}</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b text-[10px] uppercase text-slate-500">
                        <th className="text-left py-2">Rep</th>
                        <th className="text-left py-2">Client</th>
                        <th className="text-right py-2">Revenue</th>
                        <th className="text-center py-2">Slab</th>
                        <th className="text-right py-2">Commission</th>
                        <th className="text-center py-2">Status</th>
                        <th className="text-right py-2">Action</th>
                      </tr>
                    </thead>
                    <tbody>
                      {entries.map((e) => (
                        <tr key={e.id} className="border-b last:border-b-0 hover:bg-slate-50">
                          <td className="py-2">
                            <p className="font-medium">{e.user_name}</p>
                            <p className="text-[10px] text-slate-500">{e.user_email}</p>
                          </td>
                          <td className="py-2">
                            <p className="text-xs">{e.client_name}</p>
                            <p className="text-[10px] text-slate-500">{e.pa_number}</p>
                          </td>
                          <td className="py-2 text-right font-medium">{formatINR(e.revenue)}</td>
                          <td className="py-2 text-center">
                            <Badge className="bg-amber-100 text-amber-700 text-[10px]">
                              {e.slab_name} ({e.rate_pct}%)
                            </Badge>
                          </td>
                          <td className="py-2 text-right font-bold text-emerald-700">
                            {formatINR(e.commission_amount)}
                          </td>
                          <td className="py-2 text-center">
                            <Badge className={`${STATUS_COLOR[e.status] || ''} text-[10px]`}>{e.status}</Badge>
                          </td>
                          <td className="py-2 text-right">
                            <div className="flex gap-1 justify-end">
                              {e.status === 'pending' && (
                                <Button
                                  size="sm"
                                  variant="outline"
                                  className="h-6 text-[10px] px-2"
                                  onClick={() => actionLegacy(e.id, 'approve')}
                                >
                                  Approve
                                </Button>
                              )}
                              {(e.status === 'pending' || e.status === 'approved') && (
                                <Button
                                  size="sm"
                                  className="h-6 text-[10px] px-2 bg-emerald-600 hover:bg-emerald-700 text-white"
                                  onClick={() =>
                                    actionLegacy(e.id, 'mark-paid', {
                                      payment_reference: prompt('Bank Reference (UTR / UPI):') || '',
                                    })
                                  }
                                >
                                  <CheckCircle className="h-3 w-3 mr-0.5" />
                                  Pay
                                </Button>
                              )}
                              {e.status !== 'reversed' && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  className="h-6 text-rose-600 px-2"
                                  title="Reverse"
                                  onClick={() => {
                                    if (window.confirm('Reverse this commission entry?'))
                                      actionLegacy(e.id, 'reverse');
                                  }}
                                >
                                  <Trash2 className="h-3 w-3" />
                                </Button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        )}
      </div>

      {/* Modal 1: Manager Sign-Off (Maker) */}
      <Dialog open={!!approvalModalDeal} onOpenChange={() => setApprovalModalDeal(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
              <FileCheck className="h-5 w-5 text-sky-600" />
              Manager Sign-Off (Maker Step)
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 text-xs">
            <p className="text-slate-600">
              Sign off on client case for <strong className="text-slate-900">{approvalModalDeal?.client_name}</strong> (
              Net Fee: {formatINR(approvalModalDeal?.net_fee_collected)}).
            </p>
            <div>
              <Label className="text-xs font-semibold">Review Notes</Label>
              <Input
                placeholder="e.g. Agreement verified, quality score passed"
                value={approvalNotes}
                onChange={(e) => setApprovalNotes(e.target.value)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setApprovalModalDeal(null)}>
              Cancel
            </Button>
            <Button size="sm" className="bg-sky-600 hover:bg-sky-700 text-white" onClick={handleManagerApprove}>
              Confirm Sign-Off
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Modal 2: Finance Verification (Checker) */}
      <Dialog open={!!financeModalDeal} onOpenChange={() => setFinanceModalDeal(null)}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-base font-bold text-slate-900 flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-emerald-600" />
              Finance UTR Verification (Checker Step)
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 text-xs">
            <p className="text-slate-600">
              Reconcile bank deposit for <strong className="text-slate-900">{financeModalDeal?.client_name}</strong> to
              unlock Stage 1 payout.
            </p>
            <div>
              <Label className="text-xs font-semibold">Bank UTR / Reference</Label>
              <Input
                placeholder="e.g. HDFC9823481239"
                value={financeForm.utr_number}
                onChange={(e) => setFinanceForm({ ...financeForm, utr_number: e.target.value })}
                required
              />
            </div>
            <div>
              <Label className="text-xs font-semibold">Disbursal Window Tag</Label>
              <Select
                value={financeForm.payout_schedule}
                onValueChange={(val) => setFinanceForm({ ...financeForm, payout_schedule: val })}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="option_a_25_30">Option A: 25th–30th Interim Disbursal</SelectItem>
                  <SelectItem value="option_b_payroll">Option B: 1st–7th Monthly Payroll</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" size="sm" onClick={() => setFinanceModalDeal(null)}>
              Cancel
            </Button>
            <Button size="sm" className="bg-emerald-600 hover:bg-emerald-700 text-white" onClick={handleFinanceVerify}>
              Verify & Unlock Stage 1
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
