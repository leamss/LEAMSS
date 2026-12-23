import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  ArrowLeft, Calendar, Plus, AlertTriangle, CheckCircle2, XCircle,
  Clock as ClockIcon, Hourglass, Gift, Sparkles, Award, History, CheckSquare,
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const STATUS_META = {
  pending:       { label: 'Pending Approval', color: 'bg-amber-100 text-amber-800', icon: Hourglass },
  pending_l1:    { label: 'Pending Approval', color: 'bg-amber-100 text-amber-800', icon: Hourglass },
  pending_final: { label: 'Pending Approval', color: 'bg-amber-100 text-amber-800', icon: Hourglass },
  approved:      { label: 'Approved',         color: 'bg-emerald-100 text-emerald-800', icon: CheckCircle2 },
  rejected:      { label: 'Rejected',         color: 'bg-rose-100 text-rose-800', icon: XCircle },
  cancelled:     { label: 'Cancelled',        color: 'bg-slate-100 text-slate-700', icon: XCircle },
};

export default function MyLeaves() {
  const navigate = useNavigate();
  const [selectedYear, setSelectedYear] = useState(2026);
  const [balances, setBalances] = useState([]);
  const [history, setHistory] = useState([]);
  const [creditsHistory, setCreditsHistory] = useState([]);
  const [activeHistoryTab, setActiveHistoryTab] = useState('requests'); // 'requests' | 'credits'
  const [holidays, setHolidays] = useState([]);
  const [showApply, setShowApply] = useState(false);
  const [selectedAuditItem, setSelectedAuditItem] = useState(null);
  const [cancelModalItem, setCancelModalItem] = useState(null);
  const [changeDatesModalItem, setChangeDatesModalItem] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = async (yr = selectedYear) => {
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const [bal, hist, hols, creds] = await Promise.all([
        axios.get(`${API}/leaves/my-balance?year=${yr}`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/leaves/my-history?limit=20`, { headers: { Authorization: `Bearer ${token}` } }),
        axios.get(`${API}/hr/holidays?year=${yr}`, { headers: { Authorization: `Bearer ${token}` } }).catch(() => ({ data: [] })),
        axios.get(`${API}/leaves/my-credits?limit=50`, { headers: { Authorization: `Bearer ${token}` } }).catch(() => ({ data: [] })),
      ]);
      setBalances(bal.data.balances || []);
      setHistory(hist.data || []);
      setHolidays(hols.data || []);
      setCreditsHistory(creds.data || []);
    } catch (e) {
      toast.error('Failed to load leaves');
    } finally {
      setLoading(false);
    }
  };

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(selectedYear); }, [selectedYear]);

  const handleCancel = async (id) => {
    if (!window.confirm('Cancel this leave request?')) return;
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/leaves/${id}/cancel`, {}, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success('Leave request cancelled');
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Cancel failed');
    }
  };

  if (loading) {
    return <div className="min-h-screen flex items-center justify-center text-slate-500">Loading leaves...</div>;
  }

  return (
    <div className="min-h-screen bg-slate-50" data-testid="my-leaves-page">
      <header className="bg-white border-b border-slate-200 px-6 py-3 flex items-center justify-between sticky top-0 z-10">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="sm" onClick={() => navigate('/portal/welcome')} data-testid="back-btn">
            <ArrowLeft className="h-4 w-4 mr-1.5" /> Back
          </Button>
          <h1 className="font-bold text-slate-900 flex items-center gap-2">
            <Calendar className="h-5 w-5 text-leamss-teal-600" /> My Leaves
          </h1>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => navigate('/portal/leave-approvals')}
            className="border-slate-300 text-slate-700 hover:bg-slate-100"
            data-testid="nav-approvals-btn"
          >
            <CheckSquare className="h-4 w-4 mr-1.5 text-leamss-teal-600" /> Leave Approvals
          </Button>
          <Button onClick={() => setShowApply(true)} className="bg-leamss-teal-600 hover:bg-leamss-teal-700" data-testid="apply-leave-btn">
            <Plus className="h-4 w-4 mr-1.5" /> Apply Leave
          </Button>
        </div>
      </header>

      <main className="max-w-6xl mx-auto p-6 space-y-5">
        {/* Balance cards */}
        <Card className="p-5" data-testid="balance-section">
          <div className="flex items-center justify-between flex-wrap gap-2 mb-3">
            <div className="flex items-center gap-3">
              <h2 className="text-sm font-bold text-slate-800 uppercase tracking-wide">
                Leave Balances ({selectedYear})
              </h2>
              <div className="flex items-center bg-slate-100 rounded-lg p-0.5 border border-slate-200">
                <button
                  type="button"
                  onClick={() => setSelectedYear(2026)}
                  className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-all ${
                    selectedYear === 2026 ? 'bg-white text-leamss-teal-700 shadow-xs' : 'text-slate-600 hover:text-slate-900'
                  }`}
                  data-testid="year-btn-2026"
                >
                  2026
                </button>
                <button
                  type="button"
                  onClick={() => setSelectedYear(2027)}
                  className={`px-2.5 py-1 text-xs font-semibold rounded-md transition-all ${
                    selectedYear === 2027 ? 'bg-white text-leamss-teal-700 shadow-xs' : 'text-slate-600 hover:text-slate-900'
                  }`}
                  data-testid="year-btn-2027"
                >
                  2027
                </button>
              </div>
            </div>
            <span className="text-xs text-slate-500 font-medium">
              Real-time balance, quarterly/annual quotas & usage
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
            {balances.map((b) => {
              const isEarned = b.leave_type_key === 'earned_leave';
              const isLwp = b.leave_type_key === 'lwp';
              const isQuarterly = b.credit_frequency === 'quarterly';
              const isMonthly = b.credit_frequency === 'monthly';
              const maxQuota = b.annual_quota > 0 ? b.annual_quota : (b.credit_days_per_cycle || 1);
              const pct = maxQuota > 0 ? (b.available / maxQuota) * 100 : 0;

              return (
                <Card
                  key={b.leave_type_key}
                  className="p-3.5 border bg-white shadow-2xs hover:shadow-xs transition-shadow flex flex-col justify-between"
                  style={{ borderLeftColor: b.color, borderLeftWidth: '4px' }}
                  data-testid={`balance-${b.leave_type_key}`}
                >
                  <div>
                    {/* Header: Title and Short Code */}
                    <div className="flex items-start justify-between gap-1 mb-1">
                      <p className="text-xs font-bold text-slate-800 leading-tight">{b.leave_type_name}</p>
                      <Badge className="text-[10px] font-bold shrink-0" style={{ background: `${b.color}20`, color: b.color }}>
                        {b.short_code}
                      </Badge>
                    </div>

                    {/* Main Counter & Annual/Total Quota */}
                    <div className="flex items-baseline justify-between mt-1.5 mb-1">
                      <div className="flex items-baseline gap-1">
                        <span className="text-2xl font-black tabular-nums tracking-tight" style={{ color: b.color }}>
                          {b.available}
                        </span>
                        <span className="text-[11px] font-semibold text-slate-500">
                          {isLwp ? 'unpaid' : 'avail'}
                        </span>
                      </div>
                      <div className="text-right">
                        <span className="text-[11px] font-medium text-slate-400">
                          {isEarned
                            ? (b.earned > 0 ? `/ ${b.earned} earned` : '/ 0 earned')
                            : isLwp
                            ? 'unpaid'
                            : `/ ${b.annual_quota ?? '—'} annual`}
                        </span>
                      </div>
                    </div>

                    {/* Progress Bar */}
                    <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden my-2">
                      <div
                        className="h-full rounded-full transition-all duration-300"
                        style={{ width: `${Math.min(100, Math.max(0, pct))}%`, background: b.color }}
                      />
                    </div>
                  </div>

                  {/* Structured Details Breakdown */}
                  <div className="pt-2 border-t border-slate-100 text-[11px] space-y-1 mt-auto">
                    {/* Cycle Crediting pill/row */}
                    {isQuarterly ? (
                      <div className="flex items-center justify-between text-slate-600 bg-blue-50/50 px-1.5 py-0.5 rounded text-[10px]">
                        <span className="text-blue-800 font-medium">⚡ Quarterly Credited:</span>
                        <span className="font-bold text-blue-900">
                          {b.credit_days_per_cycle}d {b.last_credit_period ? `(${b.last_credit_period})` : '/ qtr'}
                        </span>
                      </div>
                    ) : isMonthly ? (
                      <div className="flex items-center justify-between text-slate-600 bg-purple-50/50 px-1.5 py-0.5 rounded text-[10px]">
                        <span className="text-purple-800 font-medium">🗓️ Monthly Credited:</span>
                        <span className="font-bold text-purple-900">
                          {b.credit_days_per_cycle}d / month
                        </span>
                      </div>
                    ) : isEarned ? (
                      <div className="flex items-center justify-between text-slate-600 bg-emerald-50/50 px-1.5 py-0.5 rounded text-[10px]">
                        <span className="text-emerald-800 font-medium">⭐ Statutory Accrual:</span>
                        <span className="font-bold text-emerald-900">1d / 20d work</span>
                      </div>
                    ) : null}

                    {/* Annual Total Quota (prominent for all types) */}
                    {!isLwp && !isEarned && (
                      <div className="flex items-center justify-between text-slate-500 text-[10px]">
                        <span>📅 Annual Quota:</span>
                        <span className="font-bold text-slate-800">{b.annual_quota} days / year</span>
                      </div>
                    )}

                    {/* Used and Monthly Cap */}
                    <div className="flex items-center justify-between text-slate-500 text-[10px]">
                      <span>Used: <strong className="text-slate-800">{b.used}</strong></span>
                      {b.monthly_cap > 0 && (
                        <span className={b.used_this_month >= b.monthly_cap ? 'text-rose-600 font-semibold' : 'text-slate-500'}>
                          Monthly cap: {b.used_this_month || 0}/{b.monthly_cap}
                        </span>
                      )}
                    </div>

                    {/* Policy / Carry Forward notes */}
                    {b.leave_type_key === 'sick_leave' ? (
                      <p className="text-[10px] text-slate-400 italic">Cert required for &gt; 2 days</p>
                    ) : isEarned ? (
                      <p className="text-[10px] text-slate-400 italic">Accrual after 180d service</p>
                    ) : b.carry_forward ? (
                      <p className="text-[10px] text-emerald-600 font-medium">
                        ✓ Carry Forward active {b.carried_forward > 0 ? `(+${b.carried_forward}d)` : ''}
                      </p>
                    ) : isQuarterly ? (
                      <p className="text-[10px] text-slate-400">Carry Forward: No (quarterly cycle)</p>
                    ) : null}
                  </div>
                </Card>
              );
            })}
          </div>
        </Card>

        {/* Company & National Holidays Section */}
        <Card className="p-5 border-emerald-200/80 bg-gradient-to-r from-emerald-50/60 to-teal-50/60" data-testid="holidays-section">
          <div className="flex items-center justify-between flex-wrap gap-2 mb-3">
            <div className="flex items-center gap-2">
              <Calendar className="h-4 w-4 text-emerald-700" />
              <h2 className="text-sm font-bold text-slate-800 uppercase tracking-wide">
                Company & National Holidays ({new Date().getFullYear()})
              </h2>
              <Badge className="bg-emerald-600 text-white text-[10px]">
                {holidays.length} Paid Holiday{holidays.length !== 1 ? 's' : ''}
              </Badge>
            </div>
            <p className="text-xs text-emerald-800 font-medium">
              ⭐ All statutory holidays count as full paid days (+1.0 Eligible Day in Day Factor)
            </p>
          </div>

          {holidays.length === 0 ? (
            <p className="text-xs text-slate-500 italic">No holidays published yet for this year.</p>
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2.5">
              {holidays.map((h) => {
                const isNational = ['Republic Day', 'Independence Day', 'Gandhi Jayanti', 'Mahatma Gandhi Jayanti'].some(n => (h.name || '').toLowerCase().includes(n.toLowerCase()));
                const d = new Date(h.date);
                const dayName = isNaN(d) ? '' : d.toLocaleDateString('en-IN', { weekday: 'long' });
                const isPassed = new Date(h.date) < new Date(new Date().setHours(0, 0, 0, 0));
                return (
                  <div
                    key={h.id || h.date}
                    className={`p-3 bg-white rounded-xl border transition-all ${
                      isNational ? 'border-orange-300 ring-1 ring-orange-100' : 'border-emerald-200'
                    } ${isPassed ? 'opacity-70 bg-slate-50/60' : 'shadow-2xs'}`}
                  >
                    <div className="flex items-start justify-between gap-1 mb-1">
                      <span className="text-xs font-bold text-slate-900 truncate">
                        {isNational ? '🇮🇳 ' : '🎉 '} {h.name}
                      </span>
                      <Badge className={`text-[9px] shrink-0 ${
                        isNational ? 'bg-orange-100 text-orange-900 border-orange-200' : 'bg-emerald-100 text-emerald-800 border-emerald-200'
                      }`}>
                        {isNational ? 'National' : 'Public'}
                      </Badge>
                    </div>
                    <div className="flex items-center justify-between text-[11px] text-slate-600 pt-0.5">
                      <span className="font-mono font-semibold text-slate-700">{h.date}</span>
                      <span className="text-slate-500">{dayName}</span>
                    </div>
                    <div className="mt-1.5 pt-1.5 border-t border-slate-100 flex items-center justify-between text-[10px]">
                      <span className="text-emerald-700 font-semibold">● Paid Day Off</span>
                      <span className="text-teal-700 font-mono">+1.0 Day Factor</span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        {/* History Section: Leave Requests & Bucket Credits */}
        <Card className="p-5" data-testid="history-section">
          <div className="flex items-center justify-between flex-wrap gap-2 mb-4 border-b pb-3">
            <div className="flex items-center gap-2">
              <History className="h-4 w-4 text-leamss-teal-600" />
              <h2 className="text-sm font-bold text-slate-800 uppercase tracking-wide">Leave History & Credits</h2>
            </div>
            <div className="inline-flex rounded-lg border border-slate-200 p-0.5 bg-slate-50 text-xs">
              <button
                type="button"
                onClick={() => setActiveHistoryTab('requests')}
                className={`px-3 py-1 font-semibold rounded-md transition-all ${
                  activeHistoryTab === 'requests'
                    ? 'bg-leamss-teal-600 text-white shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                My Requests ({history.length})
              </button>
              <button
                type="button"
                onClick={() => setActiveHistoryTab('credits')}
                className={`px-3 py-1 font-semibold rounded-md transition-all flex items-center gap-1 ${
                  activeHistoryTab === 'credits'
                    ? 'bg-emerald-600 text-white shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Sparkles className="h-3 w-3" />
                Credits & Accruals ({creditsHistory.length})
              </button>
            </div>
          </div>

          {activeHistoryTab === 'requests' && (
            history.length === 0 ? (
              <p className="text-sm text-slate-500 italic">No leave requests yet.</p>
            ) : (
              <div className="space-y-2">
                {history.map((r) => {
                  const meta = STATUS_META[r.status] || { label: r.status, color: 'bg-slate-100 text-slate-700', icon: ClockIcon };
                  const Icon = meta.icon;
                  return (
                    <Card key={r.id} className="p-3.5 border hover:border-slate-300 transition-colors" data-testid={`history-item-${r.id}`}>
                      <div className="flex items-start justify-between gap-3 flex-wrap">
                        <div className="flex-1 min-w-[200px]">
                          <div className="flex items-center gap-2 flex-wrap">
                            <Badge className={meta.color}><Icon className="h-3 w-3 mr-1" />{meta.label}</Badge>
                            <span className="text-sm font-semibold text-slate-800">{r.leave_type_name}</span>
                            {r.is_emergency && (
                              <Badge className="bg-rose-100 text-rose-800 border-rose-300 text-[10px] flex items-center gap-1 font-bold">
                                🚨 Emergency
                              </Badge>
                            )}
                            {r.is_sandwich && <Badge className="bg-amber-100 text-amber-800 text-[10px]">🥪 Sandwich</Badge>}
                            {r.status === 'approved' && (
                              <Badge className="bg-teal-50 text-teal-700 border-teal-200 text-[10px] font-mono">
                                +1.0 Day Factor / Day
                              </Badge>
                            )}
                            {r.status === 'cancelled' && (
                              <Badge className="bg-slate-100 text-slate-600 border-slate-200 text-[10px]">
                                Day Factor: Cancelled (Refunded)
                              </Badge>
                            )}
                            {r.status === 'rejected' && (
                              <Badge className="bg-rose-50 text-rose-700 border-rose-200 text-[10px]">
                                Day Factor: Revoked / Unpaid
                              </Badge>
                            )}
                          </div>
                          <p className="text-xs text-slate-600 mt-1">
                            📅 {r.from_date} → {r.to_date} · <strong>{r.total_days} day{r.total_days > 1 ? 's' : ''}</strong>
                            {r.working_days !== r.total_days && ` (${r.working_days} working)`}
                          </p>
                          <p className="text-xs text-slate-500 mt-0.5">"{r.reason}"</p>
                          {r.approved_by_name && (
                            <p className="text-xs text-emerald-700 mt-1 font-medium">
                              ✓ Approved by {r.approved_by_role || 'Approver'}: {r.approved_by_name}
                              {r.decision_note && ` ("${r.decision_note}")`}
                            </p>
                          )}
                          {r.rejected_by_name && (
                            <p className="text-xs text-rose-700 mt-1 font-medium">
                              ✕ Rejected by {r.rejected_by_role || 'Approver'}: {r.rejected_by_name}
                              {r.rejection_reason && ` ("${r.rejection_reason}")`}
                            </p>
                          )}
                          {r.admin_override_rejected && (
                            <p className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded mt-1 inline-block font-semibold">
                              ⚠️ Pre-Leave Reversal: Revoked by Admin prior to leave start date
                            </p>
                          )}
                          {r.cancellation_requested && (
                            <p className="text-[11px] text-amber-900 bg-amber-50 border border-amber-300 px-2.5 py-1 rounded-md mt-1.5 inline-block font-semibold">
                              ⚠️ Cancellation Requested: "{r.cancellation_reason}" (Pending Confirmation)
                            </p>
                          )}
                          {r.change_requested && (
                            <p className="text-[11px] text-teal-900 bg-teal-50 border border-teal-300 px-2.5 py-1 rounded-md mt-1.5 inline-block font-semibold">
                              🔄 Date Change Requested: Proposed <strong>{r.proposed_from_date} → {r.proposed_to_date} ({r.proposed_total_days}d)</strong>. Reason: "{r.proposed_reason}"
                            </p>
                          )}
                          <p className="text-[10px] text-slate-400 mt-1.5 flex items-center gap-2 flex-wrap">
                            <span>Applied: {new Date(r.applied_at || r.created_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</span>
                            {r.manager_name && <span>· Manager: <strong>{r.manager_name}</strong></span>}
                          </p>
                        </div>
                        <div className="flex items-center gap-1.5 flex-wrap">
                          {r.audit_trail && r.audit_trail.length > 0 && (
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => setSelectedAuditItem(r)}
                              className="text-xs text-slate-600 border-slate-300 hover:bg-slate-50"
                              data-testid={`audit-${r.id}`}
                            >
                              <History className="h-3.5 w-3.5 mr-1" /> Audit Trail
                            </Button>
                          )}

                          {/* Pre-leave action buttons: Cancel & Change Dates */}
                          {(() => {
                            const todayStr = new Date().toISOString().split('T')[0];
                            const isPreLeave = r.from_date > todayStr;
                            const isPending = ['pending', 'pending_l1', 'pending_final'].includes(r.status);
                            const isApproved = r.status === 'approved';

                            if (!isPreLeave || (!isPending && !isApproved)) return null;

                            return (
                              <>
                                {/* Change Dates Button */}
                                {!r.change_requested && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => setChangeDatesModalItem(r)}
                                    className="text-xs text-teal-700 border-teal-300 hover:bg-teal-50 font-medium"
                                    data-testid={`change-dates-${r.id}`}
                                  >
                                    <Calendar className="h-3.5 w-3.5 mr-1 text-teal-600" />
                                    {isPending ? 'Edit Dates' : 'Change Dates'}
                                  </Button>
                                )}

                                {/* Cancel Button */}
                                {!r.cancellation_requested && (
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={() => setCancelModalItem(r)}
                                    className="text-xs text-rose-600 border-rose-300 hover:bg-rose-50 font-medium"
                                    data-testid={`cancel-${r.id}`}
                                  >
                                    <XCircle className="h-3.5 w-3.5 mr-1 text-rose-600" />
                                    {isPending ? 'Cancel Leave' : 'Request Cancel'}
                                  </Button>
                                )}
                              </>
                            );
                          })()}
                        </div>
                      </div>
                    </Card>
                  );
                })}
              </div>
            )
          )}

          {activeHistoryTab === 'credits' && (
            creditsHistory.length === 0 ? (
              <div className="p-6 text-center text-slate-400 italic bg-slate-50 rounded-xl border border-slate-200">
                <Gift className="h-6 w-6 text-slate-300 mx-auto mb-1.5" />
                No leave credits or accrual grants recorded yet for your bucket list.
              </div>
            ) : (
              <div className="space-y-2.5">
                {creditsHistory.map((c, idx) => {
                  const isEL = c.leave_type_key === 'earned_leave';
                  const isCL = c.leave_type_key === 'casual_leave';
                  const formattedDate = c.created_at || c.date
                    ? new Date(c.created_at || c.date).toLocaleString('en-IN', {
                        dateStyle: 'medium',
                        timeStyle: 'short',
                      })
                    : '—';

                  return (
                    <Card
                      key={c.id || idx}
                      className={`p-3.5 border transition-all ${
                        isEL
                          ? 'border-emerald-200 bg-emerald-50/20'
                          : isCL
                          ? 'border-blue-200 bg-blue-50/20'
                          : 'border-slate-200'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-3 flex-wrap">
                        <div className="space-y-1">
                          <div className="flex items-center gap-2 flex-wrap">
                            <Badge
                              className={`text-[11px] font-bold ${
                                isEL
                                  ? 'bg-emerald-600 text-white'
                                  : isCL
                                  ? 'bg-blue-600 text-white'
                                  : 'bg-slate-700 text-white'
                              }`}
                            >
                              {isEL ? '🏅 Earned Leave' : isCL ? '📅 Casual Leave' : (c.leave_type_key || 'Leave').replace('_', ' ').toUpperCase()}
                            </Badge>

                            {c.period_label && (
                              <Badge className="bg-indigo-100 text-indigo-900 border-indigo-200 text-[10px] font-semibold">
                                Cycle: {c.period_label}
                              </Badge>
                            )}

                            <span className="text-xs font-mono font-bold text-emerald-700 bg-emerald-100 px-2 py-0.5 rounded">
                              +{c.delta} Day{c.delta !== 1 ? 's' : ''} Credited
                            </span>
                          </div>

                          <p className="text-xs text-slate-700 font-medium">
                            "{c.reason || 'Leave quota credit'}"
                          </p>

                          <div className="flex items-center gap-3 text-[11px] text-slate-400 font-mono flex-wrap">
                            <span>Balance: <strong>{c.balance_before ?? 0} d</strong> → <strong className="text-emerald-700">{c.balance_after ?? c.delta} d</strong></span>
                            <span>•</span>
                            <span>Credited on: {formattedDate}</span>
                            {c.triggered_by && (
                              <>
                                <span>•</span>
                                <span>By: <strong>{c.triggered_by}</strong></span>
                              </>
                            )}
                          </div>
                        </div>

                        <div className="text-right">
                          <span className="text-[10px] text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded font-semibold">
                            ✓ Credited to Bucket
                          </span>
                        </div>
                      </div>
                    </Card>
                  );
                })}
              </div>
            )
          )}
        </Card>
      </main>

      {showApply && (
        <ApplyLeaveModal
          balances={balances}
          onClose={() => setShowApply(false)}
          onSuccess={() => { setShowApply(false); load(); }}
        />
      )}

      {cancelModalItem && (
        <CancelLeaveModal
          item={cancelModalItem}
          onClose={() => setCancelModalItem(null)}
          onSuccess={() => { setCancelModalItem(null); load(); }}
        />
      )}

      {changeDatesModalItem && (
        <ChangeDatesModal
          item={changeDatesModalItem}
          onClose={() => setChangeDatesModalItem(null)}
          onSuccess={() => { setChangeDatesModalItem(null); load(); }}
        />
      )}

      {selectedAuditItem && (
        <AuditTrailModal
          item={selectedAuditItem}
          onClose={() => setSelectedAuditItem(null)}
        />
      )}
    </div>
  );
}


function ApplyLeaveModal({ balances, onClose, onSuccess }) {
  const [leaveType, setLeaveType] = useState('casual_leave');
  const [fromDate, setFromDate] = useState('');
  const [toDate, setToDate] = useState('');
  const [reason, setReason] = useState('');
  const [isEmergency, setIsEmergency] = useState(false);
  const [validation, setValidation] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [acceptSandwich, setAcceptSandwich] = useState(false);

  // Quick duration helper
  const setDuration = (days) => {
    const base = fromDate || new Date().toISOString().split('T')[0];
    if (!fromDate) setFromDate(base);
    const d = new Date(base);
    d.setDate(d.getDate() + (days - 1));
    setToDate(d.toISOString().split('T')[0]);
  };

  const currentTypeBal = balances.find(b => b.leave_type_key === leaveType);

  // Live validation
  useEffect(() => {
    if (!fromDate || !toDate || !leaveType) {
      setValidation(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const token = localStorage.getItem('token');
        const r = await axios.post(`${API}/leaves/validate`, {
          leave_type_key: leaveType,
          from_date: fromDate,
          to_date: toDate,
          is_emergency: isEmergency,
        }, { headers: { Authorization: `Bearer ${token}` } });
        setValidation(r.data);
      } catch (e) {
        setValidation(null);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [fromDate, toDate, leaveType, isEmergency]);

  const submit = async () => {
    if (reason.length < 10) {
      toast.error('Reason must be at least 10 characters');
      return;
    }
    if (!validation?.ok) {
      toast.error('Fix validation errors first');
      return;
    }
    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/leaves/apply`, {
        leave_type_key: leaveType,
        from_date: fromDate,
        to_date: toDate,
        reason,
        accept_sandwich: acceptSandwich,
        is_emergency: isEmergency,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(`✅ Leave applied! ${validation.total_days} day(s) deducted from bucket`);
      onSuccess();
    } catch (e) {
      const detail = e.response?.data?.detail;
      if (typeof detail === 'object') {
        if (detail.requires_acknowledgement) {
          toast.warning('Please tick the sandwich leave checkbox to confirm');
        } else if (detail.errors) {
          toast.error(detail.errors.join(' · '));
        } else {
          toast.error(detail.message || 'Application failed');
        }
      } else {
        toast.error(detail || 'Failed to apply leave');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4 overflow-y-auto" onClick={onClose}>
      <Card className="max-w-lg w-full p-5 bg-white my-8 shadow-xl" onClick={(e) => e.stopPropagation()} data-testid="apply-leave-modal">
        <h2 className="text-lg font-bold text-slate-900 mb-3">Apply for Leave</h2>

        <div className="space-y-3">
          {/* Leave type */}
          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">Leave Type</label>
            <select value={leaveType} onChange={(e) => setLeaveType(e.target.value)} className="w-full mt-1 px-3 py-2 border rounded text-sm" data-testid="apply-leave-type">
              {balances.map((b) => (
                <option key={b.leave_type_key} value={b.leave_type_key}>
                  {b.leave_type_name} ({b.short_code}) — {b.available} available
                  {b.monthly_cap > 0 && ` · monthly cap: ${b.monthly_cap}/month`}
                </option>
              ))}
            </select>
          </div>

          {/* Dates */}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-semibold text-slate-700 uppercase">From Date</label>
              <input
                type="date"
                value={fromDate}
                onChange={(e) => {
                  setFromDate(e.target.value);
                  if (!toDate || e.target.value > toDate) setToDate(e.target.value);
                }}
                className="w-full mt-1 px-3 py-2 border rounded text-sm"
                data-testid="apply-from-date"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-700 uppercase">To Date</label>
              <input
                type="date"
                value={toDate}
                min={fromDate}
                onChange={(e) => setToDate(e.target.value)}
                className="w-full mt-1 px-3 py-2 border rounded text-sm"
                data-testid="apply-to-date"
              />
            </div>
          </div>

          {/* Quick Duration Helper Buttons */}
          <div>
            <div className="flex items-center justify-between text-[11px] mb-1">
              <span className="text-slate-500 font-medium">Quick Duration Presets:</span>
              <span className="text-slate-400 text-[10px]">Click to set exact day range</span>
            </div>
            <div className="flex gap-1.5 flex-wrap">
              {[
                { label: '1 Day', days: 1 },
                { label: '2 Days', days: 2 },
                { label: '3 Days', days: 3 },
                { label: '4 Days', days: 4 },
                { label: '5 Days', days: 5 },
                { label: '1 Week (7d)', days: 7 },
              ].map((p) => (
                <button
                  key={p.days}
                  type="button"
                  onClick={() => setDuration(p.days)}
                  className="px-2.5 py-1 text-xs font-semibold rounded-md border border-teal-200 bg-teal-50/70 hover:bg-teal-100 text-teal-800 transition-colors"
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          {/* Explicit Range Summary Banner */}
          {fromDate && toDate && (
            <div className="p-2.5 bg-gradient-to-r from-teal-50 to-emerald-50 border border-teal-200 rounded-lg flex items-center justify-between text-xs text-teal-900">
              <span className="font-semibold flex items-center gap-1.5">
                <Calendar className="h-4 w-4 text-teal-600 shrink-0" />
                {new Date(fromDate).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}
                {' → '}
                {new Date(toDate).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' })}
              </span>
              <span className="font-bold bg-teal-600 text-white px-2.5 py-0.5 rounded text-[11px]">
                {validation?.total_days ?? (Math.round((new Date(toDate) - new Date(fromDate)) / (1000 * 60 * 60 * 24)) + 1)} Day(s) Selected
              </span>
            </div>
          )}

          {/* Emergency Leave Option */}
          <div className={`p-3 rounded-lg border transition-all ${isEmergency ? 'bg-amber-50 border-amber-300' : 'bg-slate-50 border-slate-200'}`}>
            <label className="flex items-start gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={isEmergency}
                onChange={(e) => setIsEmergency(e.target.checked)}
                className="mt-0.5 h-4 w-4 rounded border-amber-400 text-amber-600 focus:ring-amber-500"
                data-testid="apply-emergency-check"
              />
              <div>
                <span className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                  🚨 Emergency Leave (Same-Day or Past Absence)
                </span>
                <p className="text-[11px] text-slate-600 mt-0.5 leading-snug">
                  Check this if applying on the same day or regularizing an absence after taking it. It waives advance notice rules and routes directly to your Reporting Manager, Admin, and HR Head for review.
                </p>
              </div>
            </label>
          </div>

          {/* Live validation preview */}
          {validation && (
            <div className="space-y-2" data-testid="validation-preview">
              <div className="rounded p-3 bg-slate-50 border">
                <div className="flex items-center justify-between mb-1.5">
                  <p className="text-xs font-bold text-slate-700">Days & Bucket Impact</p>
                  <span className={`text-xs font-semibold ${validation.ok ? 'text-emerald-700' : 'text-rose-700'}`}>
                    {validation.ok ? '✅ Eligible' : `❌ Blocked (${validation.errors?.length || 0} issue${validation.errors?.length > 1 ? 's' : ''})`}
                  </span>
                </div>
                <div className="text-xs text-slate-700 grid grid-cols-3 gap-2 bg-white p-2 rounded border">
                  <div>
                    <p className="text-[10px] uppercase text-slate-400">Total Deduct</p>
                    <p className="font-bold text-rose-700 text-sm">{validation.total_days} day{validation.total_days > 1 ? 's' : ''}</p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase text-slate-400">Current Bucket</p>
                    <p className="font-bold text-slate-800 text-sm">{currentTypeBal?.available ?? '—'} days</p>
                  </div>
                  <div>
                    <p className="text-[10px] uppercase text-slate-400">Bucket After</p>
                    <p className="font-bold text-emerald-700 text-sm">
                      {currentTypeBal ? Math.max(0, currentTypeBal.available - validation.total_days) : '—'} days
                    </p>
                  </div>
                </div>
                {validation.days_breakdown?.is_sandwich && (
                  <div className="mt-2 p-2 bg-amber-100 border border-amber-300 rounded text-xs text-amber-900" data-testid="sandwich-warning">
                    <p className="font-bold">🥪 Sandwich Leave Detected</p>
                    <p className="text-[11px]">Total {validation.total_days} days will be deducted including weekend per company policy.</p>
                  </div>
                )}
              </div>

              {/* BLOCKING ERRORS — must fix before submit */}
              {validation.errors?.length > 0 && (
                <div className="rounded p-3 bg-rose-50 border-2 border-rose-300" data-testid="errors-section">
                  <p className="text-xs font-bold text-rose-900 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
                    🚫 Cannot Submit — {validation.errors.length} blocking issue{validation.errors.length > 1 ? 's' : ''}
                  </p>
                  <ul className="space-y-1">
                    {validation.errors.map((err, i) => (
                      <li key={i} className="text-xs text-rose-800 leading-snug" data-testid={`error-${i}`}>
                        {err}
                      </li>
                    ))}
                  </ul>
                  <p className="text-[10px] text-rose-700 mt-2 italic">
                    These are company policy violations and cannot be bypassed. Adjust dates or leave type.
                  </p>
                </div>
              )}

              {/* WARNINGS — informational, acknowledgement may apply */}
              {validation.warnings?.length > 0 && (
                <div className="rounded p-3 bg-amber-50 border border-amber-300" data-testid="warnings-section">
                  <p className="text-xs font-bold text-amber-900 uppercase tracking-wide mb-1.5 flex items-center gap-1.5">
                    ⚠️ Please Note — {validation.warnings.length} warning{validation.warnings.length > 1 ? 's' : ''}
                  </p>
                  <ul className="space-y-1">
                    {validation.warnings.map((w, i) => (
                      <li key={i} className="text-xs text-amber-800 leading-snug" data-testid={`warning-${i}`}>
                        {w}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          {/* Sandwich acknowledgement */}
          {validation?.days_breakdown?.is_sandwich && (
            <label className="flex items-start gap-2 cursor-pointer">
              <input type="checkbox" checked={acceptSandwich} onChange={(e) => setAcceptSandwich(e.target.checked)} className="mt-1" data-testid="accept-sandwich-check" />
              <span className="text-xs text-slate-700">
                I acknowledge this is a sandwich leave and {validation.total_days} days (including weekend) will be deducted from my balance.
              </span>
            </label>
          )}

          {/* Reason */}
          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">
              Reason <span className="text-slate-400">(min 10 chars)</span>
            </label>
            <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} className="w-full mt-1 px-3 py-2 border rounded text-sm" placeholder="Why are you taking this leave?" data-testid="apply-reason" />
            <p className="text-[10px] text-slate-400 mt-0.5">{reason.length}/10 chars</p>
          </div>

          <div className="flex gap-2 justify-end pt-2 items-center">
            {validation && !validation.ok && (
              <p className="text-[11px] text-rose-700 mr-auto font-medium" data-testid="submit-disabled-hint">
                Fix {validation.errors?.length || 0} error{(validation.errors?.length || 0) > 1 ? 's' : ''} above to enable submit
              </p>
            )}
            {validation?.ok && validation?.days_breakdown?.is_sandwich && !acceptSandwich && (
              <p className="text-[11px] text-amber-700 mr-auto font-medium" data-testid="ack-sandwich-hint">
                ✓ Tick acknowledgement above to enable submit
              </p>
            )}
            <Button variant="outline" onClick={onClose} data-testid="apply-cancel">Cancel</Button>
            <Button
              onClick={submit}
              disabled={submitting || !validation?.ok || reason.length < 10 || (validation?.days_breakdown?.is_sandwich && !acceptSandwich)}
              data-testid="apply-submit"
            >
              {submitting ? 'Submitting...' : 'Submit Application'}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}


function AuditTrailModal({ item, onClose }) {
  const trail = item.audit_trail || [];

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <Card className="max-w-xl w-full p-6 bg-white shadow-xl max-h-[85vh] flex flex-col" onClick={(e) => e.stopPropagation()} data-testid="audit-trail-modal">
        <div className="flex items-center justify-between border-b pb-3 mb-4">
          <div className="flex items-center gap-2">
            <History className="h-5 w-5 text-leamss-teal-600" />
            <h2 className="text-base font-bold text-slate-900">
              Audit & Decision History
            </h2>
          </div>
          <Button variant="ghost" size="sm" onClick={onClose}>✕</Button>
        </div>

        <div className="bg-slate-50 p-3 rounded-lg border mb-4 text-xs text-slate-700 flex justify-between items-center flex-wrap gap-2">
          <div>
            <p className="font-semibold">{item.leave_type_name} ({item.total_days} day{item.total_days > 1 ? 's' : ''})</p>
            <p className="text-slate-500 mt-0.5">📅 {item.from_date} → {item.to_date}</p>
          </div>
          <div className="text-right">
            <Badge className="bg-slate-800 text-white text-[11px] font-mono">
              Status: {item.status?.toUpperCase()}
            </Badge>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto space-y-3 pr-1">
          {trail.length === 0 ? (
            <p className="text-xs text-slate-400 italic text-center py-6">No detailed audit steps recorded.</p>
          ) : (
            trail.map((step, idx) => {
              const isApplied = step.action === 'applied';
              const isApproved = step.action === 'approved';
              const isRejected = step.action === 'rejected';
              const isAdminOverride = step.action === 'admin_override_reject';
              const isCancelled = step.action === 'cancelled';

              return (
                <div key={idx} className="flex gap-3 text-xs border-l-2 pl-3 py-1 relative border-slate-200">
                  <div className="space-y-1 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className={`px-2 py-0.5 rounded font-bold uppercase text-[10px] ${
                        isApproved ? 'bg-emerald-100 text-emerald-800' :
                        isRejected ? 'bg-rose-100 text-rose-800' :
                        isAdminOverride ? 'bg-amber-100 text-amber-900' :
                        isCancelled ? 'bg-slate-200 text-slate-800' :
                        'bg-blue-100 text-blue-800'
                      }`}>
                        {isAdminOverride ? 'Admin Pre-Leave Reversal' : step.action}
                      </span>
                      <span className="font-semibold text-slate-800">
                        {step.actor_name}
                      </span>
                      {step.actor_role && (
                        <span className="text-[10px] text-slate-500">
                          ({step.actor_role})
                        </span>
                      )}
                    </div>

                    {(step.note || step.reason) && (
                      <p className="text-slate-600 bg-slate-50 p-2 rounded border border-slate-100 italic">
                        "{step.note || step.reason}"
                      </p>
                    )}

                    {step.refunded_days && (
                      <p className="text-[11px] text-emerald-700 font-medium">
                        ✓ {step.refunded_days} day(s) refunded back to available leave balance
                      </p>
                    )}

                    <p className="text-[10px] text-slate-400 font-mono">
                      {step.timestamp ? new Date(step.timestamp).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '—'}
                    </p>
                  </div>
                </div>
              );
            })
          )}
        </div>

        <div className="pt-4 border-t flex justify-end">
          <Button onClick={onClose} size="sm">Close</Button>
        </div>
      </Card>
    </div>
  );
}


function CancelLeaveModal({ item, onClose, onSuccess }) {
  const [reason, setReason] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const isApproved = item.status === 'approved';

  const submit = async () => {
    if (reason.trim().length < 5) {
      toast.error('Please provide a reason for cancellation (min 5 characters)');
      return;
    }
    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/leaves/${item.id}/cancel`, { reason }, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(r.data.message || 'Cancellation processed');
      onSuccess();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to process cancellation');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <Card className="max-w-md w-full p-5 bg-white shadow-xl" onClick={(e) => e.stopPropagation()} data-testid="cancel-leave-modal">
        <h2 className="text-base font-bold text-slate-900 mb-2 flex items-center gap-2">
          <XCircle className="h-5 w-5 text-rose-600" />
          {isApproved ? 'Request Leave Cancellation' : 'Cancel Pending Leave'}
        </h2>

        <div className="p-3 bg-slate-50 border rounded-lg text-xs text-slate-700 space-y-1 mb-3">
          <p className="font-semibold text-slate-900">{item.leave_type_name} ({item.total_days} day{item.total_days > 1 ? 's' : ''})</p>
          <p className="text-slate-600">📅 {item.from_date} → {item.to_date}</p>
          <p className="text-emerald-700 font-semibold pt-1">
            ✓ Crediting Back: {item.total_days} day(s) will be refunded to your available bucket upon cancellation.
          </p>
        </div>

        {isApproved && (
          <div className="p-2.5 rounded bg-amber-50 border border-amber-200 text-xs text-amber-900 mb-3">
            ⚠️ <strong>Policy Note:</strong> Because this leave is already approved, your cancellation request will be routed to your Reporting Manager, HR Head, and Admin for confirmation. Once approved, the leave count will be credited back to your bucket.
          </div>
        )}

        <div>
          <label className="text-xs font-semibold text-slate-700 uppercase">Reason for Cancellation (required)</label>
          <textarea
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
            className="w-full mt-1 px-3 py-2 border rounded text-sm focus:outline-none focus:ring-1 focus:ring-rose-500"
            placeholder="Explain why you want to cancel this leave..."
            data-testid="cancel-reason"
          />
        </div>

        <div className="flex gap-2 justify-end pt-3">
          <Button variant="outline" onClick={onClose} data-testid="cancel-modal-close">Back</Button>
          <Button
            onClick={submit}
            disabled={submitting}
            className="bg-rose-600 hover:bg-rose-700 text-white"
            data-testid="cancel-confirm"
          >
            {submitting ? 'Submitting...' : isApproved ? 'Submit Cancellation Request' : 'Confirm Cancel & Refund'}
          </Button>
        </div>
      </Card>
    </div>
  );
}


function ChangeDatesModal({ item, onClose, onSuccess }) {
  const [fromDate, setFromDate] = useState(item.from_date);
  const [toDate, setToDate] = useState(item.to_date);
  const [reason, setReason] = useState('');
  const [validation, setValidation] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const isApproved = item.status === 'approved';

  // Helper duration presets
  const setDuration = (days) => {
    if (!fromDate) return;
    const d = new Date(fromDate);
    d.setDate(d.getDate() + (days - 1));
    setToDate(d.toISOString().split('T')[0]);
  };

  useEffect(() => {
    if (!fromDate || !toDate) {
      setValidation(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const token = localStorage.getItem('token');
        const r = await axios.post(`${API}/leaves/validate`, {
          leave_type_key: item.leave_type_key,
          from_date: fromDate,
          to_date: toDate,
          is_emergency: item.is_emergency || false,
          exclude_request_id: item.id,
        }, { headers: { Authorization: `Bearer ${token}` } });
        setValidation(r.data);
      } catch (e) {
        setValidation(null);
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [fromDate, toDate, item]);

  const oldDays = Number(item.total_days || 1);
  const newDays = validation ? Number(validation.total_days) : oldDays;
  const delta = newDays - oldDays;

  const submit = async () => {
    if (reason.trim().length < 5) {
      toast.error('Please provide a reason for the date change (min 5 characters)');
      return;
    }
    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/leaves/${item.id}/request-change`, {
        new_from_date: fromDate,
        new_to_date: toDate,
        reason,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(r.data.message || 'Date change submitted');
      onSuccess();
    } catch (e) {
      const detail = e.response?.data?.detail;
      if (typeof detail === 'object' && detail.errors) {
        toast.error(detail.errors.join(' · '));
      } else {
        toast.error(typeof detail === 'string' ? detail : 'Failed to change dates');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <Card className="max-w-lg w-full p-5 bg-white shadow-xl" onClick={(e) => e.stopPropagation()} data-testid="change-dates-modal">
        <h2 className="text-base font-bold text-slate-900 mb-2 flex items-center gap-2">
          <Calendar className="h-5 w-5 text-leamss-teal-600" />
          {isApproved ? 'Request Leave Date Change' : 'Edit Pending Leave Dates'}
        </h2>

        <div className="p-3 bg-slate-50 border rounded-lg text-xs text-slate-700 mb-3 space-y-1">
          <p className="font-semibold text-slate-800">{item.leave_type_name}</p>
          <p className="text-slate-600">Current Dates: <strong>{item.from_date} → {item.to_date}</strong> ({oldDays} day{oldDays > 1 ? 's' : ''})</p>
        </div>

        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-semibold text-slate-700 uppercase">New From Date</label>
              <input
                type="date"
                value={fromDate}
                onChange={(e) => {
                  setFromDate(e.target.value);
                  if (!toDate || e.target.value > toDate) setToDate(e.target.value);
                }}
                className="w-full mt-1 px-3 py-2 border rounded text-sm"
                data-testid="change-from-date"
              />
            </div>
            <div>
              <label className="text-xs font-semibold text-slate-700 uppercase">New To Date</label>
              <input
                type="date"
                value={toDate}
                min={fromDate}
                onChange={(e) => setToDate(e.target.value)}
                className="w-full mt-1 px-3 py-2 border rounded text-sm"
                data-testid="change-to-date"
              />
            </div>
          </div>

          {/* Quick presets */}
          <div>
            <span className="text-[10px] text-slate-500 font-medium mr-2">Quick Duration:</span>
            <div className="inline-flex gap-1.5 flex-wrap mt-1">
              {[1, 2, 3, 4, 5, 7].map((num) => (
                <button
                  key={num}
                  type="button"
                  onClick={() => setDuration(num)}
                  className="px-2 py-0.5 text-xs rounded border border-slate-300 bg-slate-100 hover:bg-slate-200 text-slate-700"
                >
                  {num === 7 ? '1 Week' : `${num} Day${num > 1 ? 's' : ''}`}
                </button>
              ))}
            </div>
          </div>

          {/* Live Calculation preview */}
          {fromDate && toDate && (
            <div className={`p-3 rounded-lg border text-xs ${delta > 0 ? 'bg-amber-50 border-amber-300' : delta < 0 ? 'bg-emerald-50 border-emerald-300' : 'bg-slate-50 border-slate-200'}`}>
              <div className="flex items-center justify-between font-semibold">
                <span>Proposed Duration: <strong>{newDays} day{newDays > 1 ? 's' : ''}</strong></span>
                <span className={`px-2 py-0.5 rounded text-[11px] font-bold ${
                  delta > 0 ? 'bg-amber-200 text-amber-900' : delta < 0 ? 'bg-emerald-200 text-emerald-900' : 'bg-slate-200 text-slate-800'
                }`}>
                  {delta > 0 ? `+${delta} Day(s) Extra Deduction` : delta < 0 ? `${delta} Day(s) Refunded to Bucket` : 'Same Days (Shifted)'}
                </span>
              </div>
              <p className="text-[11px] mt-1 text-slate-600">
                {delta > 0
                  ? `Additional ${delta} day(s) will be deducted from your ${item.leave_type_name} balance.`
                  : delta < 0
                  ? `${Math.abs(delta)} day(s) will be refunded and credited back to your ${item.leave_type_name} bucket.`
                  : `Your balance stays the same, only the calendar dates change.`
                }
              </p>
            </div>
          )}

          {validation && !validation.ok && (
            <div className="p-2.5 rounded bg-rose-50 border border-rose-300 text-xs text-rose-800 space-y-1">
              <p className="font-bold flex items-center gap-1 text-rose-900">
                <AlertTriangle className="h-4 w-4 shrink-0" /> Cannot submit date change:
              </p>
              {validation.errors?.map((err, i) => (
                <p key={i}>• {err}</p>
              ))}
            </div>
          )}

          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">Reason for Date Change (required)</label>
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={2}
              className="w-full mt-1 px-3 py-2 border rounded text-sm focus:outline-none focus:ring-1 focus:ring-teal-500"
              placeholder="State reason for shifting or modifying your leave dates..."
              data-testid="change-reason"
            />
          </div>
        </div>

        <div className="flex gap-2 justify-end pt-3 border-t mt-4 items-center">
          <Button variant="outline" onClick={onClose} data-testid="change-cancel">Cancel</Button>
          <Button
            onClick={submit}
            disabled={submitting || (validation && !validation.ok)}
            className="bg-leamss-teal-600 hover:bg-leamss-teal-700 text-white"
            data-testid="change-submit"
          >
            {submitting ? 'Submitting...' : isApproved ? 'Submit Date Change Request' : 'Update Pending Dates'}
          </Button>
        </div>
      </Card>
    </div>
  );
}
