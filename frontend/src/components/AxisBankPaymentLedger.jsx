import { useState, useEffect, useMemo, useCallback } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter
} from '@/components/ui/dialog';
import {
  Building2, IndianRupee, ArrowDownLeft, ArrowUpRight,
  TrendingDown, TrendingUp, RefreshCw, Download, Search,
  CreditCard, QrCode, CheckCircle2, AlertCircle, ExternalLink,
  Wallet, Landmark, Receipt, FileSpreadsheet, Layers, ShieldCheck,
  Key, Lock, Eye, EyeOff
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const formatINR = (val) => {
  const n = Number(val) || 0;
  return `₹${Math.abs(n).toLocaleString('en-IN', { maximumFractionDigits: 2 })}`;
};

const formatTxDate = (val) => {
  if (!val) return 'Recent';
  const d = new Date(val);
  if (!isNaN(d.getTime())) {
    return d.toLocaleDateString('en-IN', {
      day: '2-digit', month: 'short', year: 'numeric',
      hour: '2-digit', minute: '2-digit'
    });
  }
  const num = Number(val);
  if (!isNaN(num) && num > 1000000000) {
    const tsDate = new Date(num > 1000000000000 ? num : num * 1000);
    if (!isNaN(tsDate.getTime())) {
      return tsDate.toLocaleDateString('en-IN', {
        day: '2-digit', month: 'short', year: 'numeric',
        hour: '2-digit', minute: '2-digit'
      });
    }
  }
  return 'Recent';
};

export default function AxisBankPaymentLedger({ token }) {
  const [loading, setLoading] = useState(true);
  const [data, setData] = useState(null);
  const [search, setSearch] = useState('');
  const [channelFilter, setChannelFilter] = useState('all');

  // Developer Key Modal State
  const [configModalOpen, setConfigModalOpen] = useState(false);
  const [corpIdInput, setCorpIdInput] = useState('');
  const [accountNumInput, setAccountNumInput] = useState('924020021437590');
  const [clientIdInput, setClientIdInput] = useState('');
  const [clientSecretInput, setClientSecretInput] = useState('');
  const [encKeyInput, setEncKeyInput] = useState('');
  const [showSecret, setShowSecret] = useState(false);
  const [savingKeys, setSavingKeys] = useState(false);
  const [exportingExcel, setExportingExcel] = useState(false);

  const headers = useMemo(() => ({
    Authorization: `Bearer ${token || localStorage.getItem('token')}`
  }), [token]);

  const loadLedger = useCallback(async () => {
    setLoading(true);
    try {
      const res = await axios.get(`${API}/payments/axis-bank-ledger`, { headers });
      setData(res.data);
    } catch (e) {
      toast.error('Failed to load Axis Bank ledger');
    } finally {
      setLoading(false);
    }
  }, [headers]);

  useEffect(() => {
    loadLedger();
  }, [loadLedger]);

  const summary = data?.summary || {};
  const account = data?.account_details || {};
  const rawTransactions = useMemo(() => data?.transactions || [], [data?.transactions]);

  useEffect(() => {
    if (account?.corp_id) setCorpIdInput(account.corp_id);
    if (account?.account_number) setAccountNumInput(account.account_number);
  }, [account?.corp_id, account?.account_number]);

  const handleSaveKeys = async () => {
    if (!corpIdInput && !clientIdInput) {
      toast.error('Please enter at least your Corporate ID or Developer Client ID');
      return;
    }
    setSavingKeys(true);
    try {
      await axios.post(`${API}/integrations`, {
        provider: 'axis_bank',
        name: 'Axis Bank (Neo for Corporate)',
        category: 'payments',
        credentials: {
          corporate_id: corpIdInput,
          account_number: accountNumInput || '924020021437590',
          client_id: clientIdInput,
          client_secret: clientSecretInput,
          encryption_key: encKeyInput,
        }
      }, { headers });
      toast.success('Axis Bank developer credentials saved and connected!');
      setConfigModalOpen(false);
      loadLedger();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save Axis Bank keys');
    } finally {
      setSavingKeys(false);
    }
  };

  // Filter transactions
  const filteredTransactions = useMemo(() => {
    return rawTransactions.filter(tx => {
      const matchesSearch = search === '' ||
        tx.client_name?.toLowerCase().includes(search.toLowerCase()) ||
        tx.reference_id?.toLowerCase().includes(search.toLowerCase()) ||
        tx.axis_utr?.toLowerCase().includes(search.toLowerCase());

      const matchesChannel = channelFilter === 'all' ||
        tx.channel?.toLowerCase().includes(channelFilter.toLowerCase());

      return matchesSearch && matchesChannel;
    });
  }, [rawTransactions, search, channelFilter]);

  // Export Excel (.xlsx)
  const handleExportExcel = async () => {
    setExportingExcel(true);
    try {
      const res = await axios.get(`${API}/payments/axis-bank-ledger/export-excel?channel=${channelFilter}`, {
        headers,
        responseType: 'blob'
      });
      const blob = new Blob([res.data], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
      });
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `Axis_Bank_Payment_Ledger_${new Date().toISOString().slice(0, 10)}.xlsx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      toast.success('Excel workbook (.xlsx) downloaded successfully!');
    } catch (err) {
      toast.error('Failed to export Excel file. Please try again.');
    } finally {
      setExportingExcel(false);
    }
  };

  // Export CSV (Fallback)
  const handleExportCSV = () => {
    if (!filteredTransactions.length) {
      toast.error('No transactions to export');
      return;
    }
    const headersList = ['Date', 'Client / Beneficiary', 'Reference ID', 'Payment Channel', 'Gross Amount (INR)', 'Gateway Cut (INR)', 'Net in Axis Bank (INR)', 'Axis UTR', 'Status'];
    const rows = filteredTransactions.map(tx => [
      `"${tx.date || ''}"`,
      `"${tx.client_name || ''}"`,
      `"${tx.reference_id || ''}"`,
      `"${tx.channel || ''}"`,
      tx.gross_amount || 0,
      tx.total_cut || 0,
      tx.net_axis_amount || 0,
      `"${tx.axis_utr || ''}"`,
      `"${tx.status || ''}"`
    ]);

    const csvContent = 'data:text/csv;charset=utf-8,' + [headersList.join(','), ...rows.map(e => e.join(','))].join('\n');
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement('a');
    link.setAttribute('href', encodedUri);
    link.setAttribute('download', `Axis_Bank_Payment_Ledger_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    toast.success('Ledger exported to CSV');
  };

  return (
    <div className="space-y-6" data-testid="axis-bank-ledger-page">
      {/* Top Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="p-2.5 bg-gradient-to-br from-[#800020] to-[#5a0016] text-white rounded-xl shadow-md">
              <Building2 className="h-6 w-6" />
            </div>
            <div>
              <h2 className="text-2xl font-bold text-slate-800 dark:text-white tracking-tight flex items-center gap-2">
                Axis Bank & Payment Ledger
                <Badge className="bg-[#800020] text-white text-[11px] font-normal px-2">Neo for Corporate</Badge>
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                Unified real-time reconciliation of Razorpay links, QR Scanner collections, Gateway fee cuts, and Axis Bank settlement credits.
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Button
            size="sm"
            onClick={() => setConfigModalOpen(true)}
            className="text-xs bg-amber-500 hover:bg-amber-600 text-slate-950 font-medium shadow-sm"
          >
            <Key className="h-3.5 w-3.5 mr-1.5" />
            Enter Developer Key
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={loadLedger}
            disabled={loading}
            className="text-xs border-slate-200"
          >
            <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${loading ? 'animate-spin' : ''}`} />
            Sync Bank Feed
          </Button>
          <Button
            size="sm"
            onClick={handleExportExcel}
            disabled={exportingExcel}
            className="text-xs bg-[#107c41] hover:bg-[#0e6b37] text-white font-medium shadow-sm transition-all"
            data-testid="export-excel-btn"
          >
            <FileSpreadsheet className={`h-3.5 w-3.5 mr-1.5 ${exportingExcel ? 'animate-bounce' : ''}`} />
            {exportingExcel ? 'Generating Excel...' : 'Export Excel (.xlsx)'}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={handleExportCSV}
            className="text-xs text-slate-600 dark:text-slate-300 border-slate-200 dark:border-slate-700"
            title="Download plain CSV format"
          >
            <Download className="h-3 w-3 mr-1" />
            CSV
          </Button>
        </div>
      </div>

      {/* Corporate Account Details Banner */}
      <Card className="p-4 bg-gradient-to-r from-rose-950 via-[#800020] to-rose-900 text-white rounded-xl shadow-lg border-0">
        <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="p-3 bg-white/10 rounded-lg backdrop-blur-sm">
              <Landmark className="h-6 w-6 text-rose-200" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-semibold text-sm tracking-wide uppercase text-rose-200">{account.bank_name || 'AXIS Bank'} · {account.account_type || 'Neo Corporate Account'}</span>
                <Badge className={account.is_connected ? "bg-emerald-500/20 text-emerald-200 border-emerald-400/30" : "bg-amber-400/20 text-amber-200 border-amber-300/30"}>
                  {account.api_status || 'Ready for Neo API Key'}
                </Badge>
              </div>
              <p className="text-lg font-mono font-bold mt-0.5 tracking-wider">
                A/C: {account.account_number || '924020021437590'}
              </p>
              <p className="text-xs text-rose-200/90 flex flex-wrap gap-x-3 gap-y-1 mt-1">
                <span>IFSC: <strong className="text-white font-mono">{account.ifsc || 'UTIB0001364'}</strong></span>
                <span>Branch: <strong className="text-white">{account.branch || 'Dombivali East'}</strong></span>
                <span>UPI ID: <strong className="text-white font-mono">{account.upi_id || '7738352427@okbizaxis'}</strong></span>
                {account.corp_id && <span>Corp ID: <strong className="text-white font-mono">{account.corp_id}</strong></span>}
                {account.client_id && <span>Client ID: <strong className="text-white font-mono">{account.client_id}</strong></span>}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-4 bg-white/10 backdrop-blur-sm p-3 rounded-lg border border-white/10">
            <div>
              <p className="text-[11px] text-rose-200 uppercase font-medium tracking-wider">Corporate Account Balance</p>
              <p className="text-2xl font-bold tracking-tight text-white mt-0.5" data-testid="axis-live-balance">
                {formatINR(summary.axis_bank_balance || 0)}
              </p>
              <p className="text-[10px] text-rose-300 mt-0.5 flex items-center gap-1">
                <ShieldCheck className="h-3 w-3 text-emerald-400" /> Auto-reconciled with settlements
              </p>
            </div>
          </div>
        </div>
      </Card>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Total Inflow */}
        <Card className="p-4 bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-emerald-600 dark:text-emerald-400 flex items-center gap-1.5">
              <ArrowDownLeft className="h-4 w-4" /> Total Gross Received
            </span>
            <Badge className="bg-emerald-50 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300 text-[10px]">Inflow</Badge>
          </div>
          <p className="text-2xl font-bold text-slate-800 dark:text-white" data-testid="stat-gross-received">
            {formatINR(summary.total_gross_received || 0)}
          </p>
          <p className="text-xs text-slate-400 mt-1">From all payment links, QR scanner & NEFT</p>
        </Card>

        {/* Razorpay Fee Cut */}
        <Card className="p-4 bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-rose-600 dark:text-rose-400 flex items-center gap-1.5">
              <TrendingDown className="h-4 w-4" /> Gateway Cuts (MDR + GST)
            </span>
            <Badge className="bg-rose-50 text-rose-700 dark:bg-rose-950 dark:text-rose-300 text-[10px]">
              Avg {summary.effective_gateway_fee_rate || 2.36}%
            </Badge>
          </div>
          <p className="text-2xl font-bold text-rose-600 dark:text-rose-400" data-testid="stat-gateway-cuts">
            -{formatINR(summary.total_gateway_cuts || 0)}
          </p>
          <p className="text-xs text-slate-400 mt-1">Razorpay 2%–4% fee + 18% GST deducted</p>
        </Card>

        {/* Net Bank Settled */}
        <Card className="p-4 bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-[#2a777a] dark:text-[#4db8bb] flex items-center gap-1.5">
              <CheckCircle2 className="h-4 w-4" /> Net Axis Bank Settled
            </span>
            <Badge className="bg-teal-50 text-teal-700 dark:bg-teal-950 dark:text-teal-300 text-[10px]">Credited</Badge>
          </div>
          <p className="text-2xl font-bold text-[#2a777a] dark:text-[#4db8bb]" data-testid="stat-net-settled">
            {formatINR(summary.net_bank_settled || 0)}
          </p>
          <p className="text-xs text-slate-400 mt-1">Actual amount deposited into Axis Bank</p>
        </Card>

        {/* Outflows / NEFT */}
        <Card className="p-4 bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700 shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold uppercase tracking-wider text-amber-600 dark:text-amber-400 flex items-center gap-1.5">
              <ArrowUpRight className="h-4 w-4" /> Employee & Vendor NEFT
            </span>
            <Badge className="bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300 text-[10px]">Outflow</Badge>
          </div>
          <p className="text-2xl font-bold text-amber-600 dark:text-amber-400" data-testid="stat-neft-outflow">
            {formatINR(summary.total_neft_outflows || 0)}
          </p>
          <p className="text-xs text-slate-400 mt-1">Salaries, commissions, refunds disbursed</p>
        </Card>
      </div>

      {/* Filters & Controls */}
      <Card className="p-4 bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700">
        <div className="flex flex-col sm:flex-row items-center justify-between gap-3">
          <div className="relative w-full sm:w-80">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <Input
              placeholder="Search by client, reference, or UTR..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9 h-9 text-xs"
            />
          </div>

          <div className="flex items-center gap-2 w-full sm:w-auto">
            <Select value={channelFilter} onValueChange={setChannelFilter}>
              <SelectTrigger className="h-9 text-xs w-full sm:w-56">
                <SelectValue placeholder="All Channels" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Channels</SelectItem>
                <SelectItem value="razorpay">Razorpay Payment Links</SelectItem>
                <SelectItem value="qr">QR Scanner (UPI)</SelectItem>
                <SelectItem value="neft">Direct Axis NEFT / Transfer</SelectItem>
                <SelectItem value="employee">Employee NEFT Outflows</SelectItem>
                <SelectItem value="refund">Client Refunds</SelectItem>
              </SelectContent>
            </Select>
          </div>
        </div>
      </Card>

      {/* Master Transaction Ledger Table */}
      <Card className="overflow-hidden bg-white dark:bg-slate-800 border-slate-200 dark:border-slate-700">
        <div className="p-4 border-b border-slate-100 dark:border-slate-700 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-800 dark:text-white flex items-center gap-2">
            <Receipt className="h-4 w-4 text-[#800020]" />
            Transaction Ledger & Reconciliation Records ({filteredTransactions.length})
          </h3>
          <span className="text-xs text-slate-400">Amounts shown in Indian Rupee (₹)</span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 dark:bg-slate-900 text-slate-600 dark:text-slate-300 font-semibold border-b border-slate-200 dark:border-slate-700">
                <th className="p-3">Date & Time</th>
                <th className="p-3">Client / Beneficiary</th>
                <th className="p-3">Reference / Trans ID</th>
                <th className="p-3">Payment Channel</th>
                <th className="p-3 text-right">Gross Amount</th>
                <th className="p-3 text-right">Gateway Cut (MDR + GST)</th>
                <th className="p-3 text-right">Net in Axis Bank</th>
                <th className="p-3">Axis UTR & Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-700 text-slate-700 dark:text-slate-200">
              {filteredTransactions.length === 0 ? (
                <tr>
                  <td colSpan={8} className="p-8 text-center text-slate-400">
                    No transactions found matching the selected filters.
                  </td>
                </tr>
              ) : (
                filteredTransactions.map((tx) => {
                  const isOutflow = tx.type === 'outflow';
                  return (
                    <tr
                      key={tx.id}
                      className="hover:bg-slate-50/80 dark:hover:bg-slate-700/50 transition-colors"
                      data-testid={`tx-row-${tx.id}`}
                    >
                      {/* Date */}
                      <td className="p-3 whitespace-nowrap text-slate-500 font-mono text-[11px]">
                        {formatTxDate(tx.date)}
                      </td>

                      {/* Client / Beneficiary */}
                      <td className="p-3 font-medium text-slate-800 dark:text-white">
                        <div className="flex items-center gap-1.5">
                          <span>{tx.client_name}</span>
                        </div>
                        {tx.notes && <p className="text-[10px] text-slate-400 font-normal">{tx.notes}</p>}
                      </td>

                      {/* Reference ID */}
                      <td className="p-3 font-mono text-[11px] text-slate-600 dark:text-slate-400">
                        {tx.reference_id}
                      </td>

                      {/* Channel Badge */}
                      <td className="p-3 whitespace-nowrap">
                        <Badge
                          variant="outline"
                          className={
                            tx.channel?.includes('QR') ? 'bg-purple-50 text-purple-700 border-purple-200' :
                            tx.channel?.includes('Link') ? 'bg-blue-50 text-blue-700 border-blue-200' :
                            tx.channel?.includes('Direct') ? 'bg-emerald-50 text-emerald-700 border-emerald-200' :
                            tx.channel?.includes('PayPal') ? 'bg-indigo-50 text-indigo-700 border-indigo-200' :
                            'bg-amber-50 text-amber-700 border-amber-200'
                          }
                        >
                          {tx.channel}
                        </Badge>
                      </td>

                      {/* Gross Amount */}
                      <td className="p-3 text-right font-medium">
                        <span className={isOutflow ? 'text-amber-600' : 'text-slate-800 dark:text-white'}>
                          {isOutflow ? '-' : ''}{formatINR(tx.gross_amount)}
                        </span>
                      </td>

                      {/* Gateway Cut */}
                      <td className="p-3 text-right font-mono text-rose-600 dark:text-rose-400">
                        {tx.total_cut > 0 ? (
                          <div>
                            <span>-{formatINR(tx.total_cut)}</span>
                            <p className="text-[9px] text-slate-400 font-sans">
                              (Fee: ₹{tx.fee_cut} + GST: ₹{tx.gst_on_fee})
                            </p>
                          </div>
                        ) : (
                          <span className="text-slate-400">₹0 (0%)</span>
                        )}
                      </td>

                      {/* Net in Axis Bank */}
                      <td className="p-3 text-right font-bold">
                        <span className={isOutflow ? 'text-amber-600' : 'text-emerald-700 dark:text-emerald-400'}>
                          {isOutflow ? '-' : '+'}{formatINR(tx.net_axis_amount)}
                        </span>
                      </td>

                      {/* Axis UTR & Status */}
                      <td className="p-3 whitespace-nowrap">
                        <div className="flex flex-col gap-0.5">
                          <span className="font-mono text-[10px] text-slate-600 dark:text-slate-300">
                            UTR: {tx.axis_utr}
                          </span>
                          <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-medium flex items-center gap-1">
                            <CheckCircle2 className="h-3 w-3 inline" /> {tx.status}
                          </span>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Developer Key & Credentials Modal */}
      <Dialog open={configModalOpen} onOpenChange={setConfigModalOpen}>
        <DialogContent className="sm:max-w-[500px]">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-slate-900 dark:text-white">
              <div className="p-1.5 bg-[#800020] text-white rounded-lg">
                <Landmark className="h-4 w-4" />
              </div>
              Axis Bank Developer Key & Credentials
            </DialogTitle>
            <DialogDescription className="text-xs text-slate-500">
              Enter your Axis Bank Corporate ID and Developer API keys. Credentials are encrypted and auto-reconcile your account.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3.5 py-2">
            <div>
              <Label className="text-xs font-semibold text-slate-700 dark:text-slate-200">Corporate ID (Corp ID)</Label>
              <Input
                placeholder="e.g. LADHANIEDU"
                value={corpIdInput}
                onChange={(e) => setCorpIdInput(e.target.value)}
                className="mt-1 h-9 text-xs font-mono"
              />
              <p className="text-[10px] text-slate-400 mt-0.5">Your Corporate NetBanking login ID</p>
            </div>

            <div>
              <Label className="text-xs font-semibold text-slate-700 dark:text-slate-200">Account Number</Label>
              <Input
                value={accountNumInput}
                onChange={(e) => setAccountNumInput(e.target.value)}
                className="mt-1 h-9 text-xs font-mono"
              />
            </div>

            <div>
              <Label className="text-xs font-semibold text-slate-700 dark:text-slate-200">Client ID / Developer Key</Label>
              <Input
                placeholder="Developer Client ID or Channel Code"
                value={clientIdInput}
                onChange={(e) => setClientIdInput(e.target.value)}
                className="mt-1 h-9 text-xs font-mono"
              />
              <p className="text-[10px] text-slate-400 mt-0.5">Provided by Axis Open Banking or Branch RM</p>
            </div>

            <div>
              <div className="flex items-center justify-between">
                <Label className="text-xs font-semibold text-slate-700 dark:text-slate-200">Client Secret</Label>
                <button
                  type="button"
                  onClick={() => setShowSecret(!showSecret)}
                  className="text-[11px] text-slate-500 hover:text-slate-700 flex items-center gap-1"
                >
                  {showSecret ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3" />}
                  {showSecret ? 'Hide' : 'Show'}
                </button>
              </div>
              <Input
                type={showSecret ? 'text' : 'password'}
                placeholder="••••••••••••••••••••"
                value={clientSecretInput}
                onChange={(e) => setClientSecretInput(e.target.value)}
                className="mt-1 h-9 text-xs font-mono"
              />
            </div>

            <div>
              <Label className="text-xs font-semibold text-slate-700 dark:text-slate-200">Encryption Key / Checksum Secret (Optional)</Label>
              <Input
                type="password"
                placeholder="Optional digital signature / encryption key"
                value={encKeyInput}
                onChange={(e) => setEncKeyInput(e.target.value)}
                className="mt-1 h-9 text-xs font-mono"
              />
            </div>
          </div>

          <DialogFooter className="gap-2 sm:gap-0">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setConfigModalOpen(false)}
              className="text-xs"
            >
              Cancel
            </Button>
            <Button
              size="sm"
              onClick={handleSaveKeys}
              disabled={savingKeys}
              className="text-xs bg-[#800020] hover:bg-[#600018] text-white"
            >
              {savingKeys ? 'Saving...' : 'Save & Connect Keys'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
