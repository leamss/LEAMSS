import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  ArrowLeft, CheckSquare, CheckCircle2, XCircle, AlertTriangle,
  Inbox, Lock, History, ShieldAlert, Clock, Sparkles, Calendar
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

export default function LeaveApprovals() {
  const navigate = useNavigate();
  const [tab, setTab] = useState('pending'); // 'pending' | 'approved' | 'history'
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [decideItem, setDecideItem] = useState(null);
  const [selectedAuditItem, setSelectedAuditItem] = useState(null);
  const [modifyDatesItem, setModifyDatesItem] = useState(null);

  const currentUser = (() => {
    try {
      return JSON.parse(localStorage.getItem('user') || '{}');
    } catch {
      return {};
    }
  })();
  const userRole = currentUser.rbac_role || currentUser.role || '';
  const isAdmin = ['admin_owner', 'admin'].includes(userRole);
  const isHrHead = ['hr_head', 'hr_admin'].includes(userRole);

  const handleApproveCancel = async (r) => {
    if (!window.confirm(`Confirm cancellation of leave for ${r.user_name}? ${r.total_days} day(s) will be refunded to their bucket.`)) return;
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/leaves/${r.id}/approve-cancel`, {}, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(res.data.message || 'Leave cancelled and balance credited to employee bucket');
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to approve cancellation');
    }
  };

  const handleRejectCancel = async (r) => {
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/leaves/${r.id}/reject-cancel`, {}, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success('Cancellation request dismissed');
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Action failed');
    }
  };

  const handleApproveChange = async (r) => {
    if (!window.confirm(`Approve date change for ${r.user_name} to ${r.proposed_from_date} → ${r.proposed_to_date}? Balance will be automatically adjusted.`)) return;
    try {
      const token = localStorage.getItem('token');
      const res = await axios.post(`${API}/leaves/${r.id}/approve-change`, {}, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success(res.data.message || 'Date change approved and balance updated');
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to approve date change');
    }
  };

  const handleRejectChange = async (r) => {
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/leaves/${r.id}/reject-change`, {}, {
        headers: { Authorization: `Bearer ${token}` },
      });
      toast.success('Date change request dismissed');
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Action failed');
    }
  };

  const load = async () => {
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      let url = `${API}/leaves/inbox?status=pending`;
      if (tab === 'approved') {
        url = `${API}/leaves/inbox?status=approved`;
      } else if (tab === 'rejected') {
        url = `${API}/leaves/inbox?status=rejected`;
      } else if (tab === 'history') {
        url = `${API}/leaves/all?limit=100`;
      }

      const r = await axios.get(url, {
        headers: { Authorization: `Bearer ${token}` },
      });
      const data = r.data?.items ? r.data.items : (Array.isArray(r.data) ? r.data : []);
      setItems(data);
    } catch (e) {
      setItems([]);
      toast.error('Failed to load leave approvals');
    } finally {
      setLoading(false);
    }
  };

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [tab]);

  return (
    <div className="min-h-screen bg-slate-50" data-testid="leave-approvals-page">
      <header className="bg-white border-b border-slate-200 px-6 py-3 flex items-center justify-between sticky top-0 z-10">
        <div className="flex items-center gap-3">
          <Button variant="ghost" size="sm" onClick={() => navigate('/portal/welcome')} data-testid="back-btn">
            <ArrowLeft className="h-4 w-4 mr-1.5" /> Back
          </Button>
          <h1 className="font-bold text-slate-900 flex items-center gap-2">
            <CheckSquare className="h-5 w-5 text-leamss-teal-600" /> Leave Approvals & Oversight
          </h1>
        </div>
        <div className="flex items-center gap-2">
          {isAdmin && (
            <Badge className="bg-indigo-100 text-indigo-900 border-indigo-200 text-xs font-semibold">
              👑 Admin (Full Override Rights)
            </Badge>
          )}
          {isHrHead && !isAdmin && (
            <Badge className="bg-purple-100 text-purple-900 border-purple-200 text-xs font-semibold">
              💼 HR Head Approver
            </Badge>
          )}
        </div>
      </header>

      <main className="max-w-5xl mx-auto p-6 space-y-4">
        {/* Navigation Tabs */}
        <div className="flex gap-2 border-b border-slate-200 pb-2">
          <Button
            variant={tab === 'pending' ? 'default' : 'outline'}
            onClick={() => setTab('pending')}
            size="sm"
            className={tab === 'pending' ? 'bg-leamss-teal-600 hover:bg-leamss-teal-700' : ''}
            data-testid="tab-pending"
          >
            Pending Approvals ({tab === 'pending' ? items.length : '•'})
          </Button>
          <Button
            variant={tab === 'approved' ? 'default' : 'outline'}
            onClick={() => setTab('approved')}
            size="sm"
            className={tab === 'approved' ? 'bg-emerald-600 hover:bg-emerald-700' : ''}
            data-testid="tab-approved"
          >
            Approved Leaves ({tab === 'approved' ? items.length : '•'})
          </Button>
          <Button
            variant={tab === 'rejected' ? 'default' : 'outline'}
            onClick={() => setTab('rejected')}
            size="sm"
            className={tab === 'rejected' ? 'bg-rose-600 hover:bg-rose-700' : ''}
            data-testid="tab-rejected"
          >
            Rejected Leaves ({tab === 'rejected' ? items.length : '•'})
          </Button>
          <Button
            variant={tab === 'history' ? 'default' : 'outline'}
            onClick={() => setTab('history')}
            size="sm"
            className={tab === 'history' ? 'bg-slate-700 hover:bg-slate-800' : ''}
            data-testid="tab-history"
          >
            All Requests & Audit Log
          </Button>
        </div>

        {loading ? (
          <p className="text-slate-500 text-sm">Loading leaves...</p>
        ) : items.length === 0 ? (
          <Card className="p-10 text-center" data-testid="empty-state">
            <Inbox className="h-10 w-10 text-slate-300 mx-auto mb-3" />
            <p className="text-sm text-slate-500">
              {tab === 'pending'
                ? 'No pending leaves waiting for approval.'
                : tab === 'approved'
                ? 'No approved leaves found.'
                : tab === 'rejected'
                ? 'No rejected leaves found.'
                : 'No leave records found.'}
            </p>
          </Card>
        ) : (
          <div className="space-y-3" data-testid="approval-list">
            {items.map((r) => {
              const isPending = ['pending', 'pending_l1', 'pending_final'].includes(r.status);
              const isApproved = r.status === 'approved';
              const isRejected = r.status === 'rejected';

              return (
                <Card key={r.id} className="p-4 bg-white border hover:shadow-xs transition-shadow" data-testid={`approval-${r.id}`}>
                  <div className="flex items-start justify-between gap-4 flex-wrap">
                    <div className="flex-1 min-w-[260px]">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-semibold text-slate-900">{r.user_name}</span>
                        <Badge variant="outline" className="text-[10px]">{r.user_employee_id || r.department || 'Staff'}</Badge>
                        <Badge className="bg-leamss-teal-100 text-leamss-teal-800 text-[10px]">{r.leave_type_name}</Badge>
                        
                        {r.is_emergency && (
                          <Badge className="bg-rose-100 text-rose-800 border-rose-300 text-[10px] flex items-center gap-1 font-bold">
                            🚨 Emergency Leave
                          </Badge>
                        )}

                        {r.is_sandwich && (
                          <Badge className="bg-amber-100 text-amber-800 text-[10px] flex items-center gap-1">
                            <AlertTriangle className="h-3 w-3" /> Sandwich
                          </Badge>
                        )}

                        {isApproved && (
                          <Badge className="bg-emerald-100 text-emerald-800 text-[10px]">
                            ✓ Approved
                          </Badge>
                        )}
                        {isRejected && (
                          <Badge className="bg-rose-100 text-rose-800 text-[10px]">
                            ✕ Rejected
                          </Badge>
                        )}
                      </div>

                      <p className="text-xs text-slate-600 mt-1">
                        📅 {r.from_date} → {r.to_date} · <strong>{r.total_days} day{r.total_days > 1 ? 's' : ''}</strong>
                        {r.working_days !== r.total_days && ` (${r.working_days} working + ${r.weekend_included} weekend)`}
                      </p>

                      <p className="text-xs text-slate-700 mt-1.5 italic bg-slate-50 p-2 rounded border border-slate-100">
                        "{r.reason}"
                      </p>

                      {r.approved_by_name && (
                        <p className="text-xs text-emerald-700 mt-1.5 font-medium">
                          ✓ Approved by <strong>{r.approved_by_role || 'Approver'}</strong>: {r.approved_by_name}
                          {r.decision_note && ` ("${r.decision_note}")`}
                        </p>
                      )}

                      {r.rejected_by_name && (
                        <p className="text-xs text-rose-700 mt-1.5 font-medium">
                          ✕ Rejected by <strong>{r.rejected_by_role || 'Approver'}</strong>: {r.rejected_by_name}
                          {r.rejection_reason && ` ("${r.rejection_reason}")`}
                        </p>
                      )}

                      {r.admin_override_rejected && (
                        <p className="text-[11px] text-amber-900 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded mt-1.5 inline-block font-semibold">
                          ⚠️ Revoked by Admin prior to leave start date (Balance Refunded)
                        </p>
                      )}

                      {r.admin_override_approved && (
                        <p className="text-[11px] text-emerald-900 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded mt-1.5 inline-block font-semibold">
                          ✓ Re-Approved by Admin prior to leave start date (Balance Deducted)
                        </p>
                      )}

                      {/* Cancellation Request Banner */}
                      {r.cancellation_requested && (
                        <div className="p-3 bg-amber-50 border border-amber-300 rounded-lg text-xs text-amber-900 mt-2 space-y-1" data-testid={`cancellation-banner-${r.id}`}>
                          <p className="font-bold flex items-center gap-1.5 text-amber-950">
                            <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
                            Employee Requested Leave Cancellation:
                          </p>
                          <p className="italic bg-white/70 p-1.5 rounded border border-amber-200">
                            "{r.cancellation_reason || 'No reason provided'}"
                          </p>
                          <p className="text-[11px] text-amber-800 font-medium">
                            ✓ If approved, <strong>{r.total_days} day(s)</strong> will be automatically credited back into the employee's bucket.
                          </p>
                          <div className="flex gap-2 pt-1.5 flex-wrap">
                            <Button
                              size="sm"
                              className="bg-rose-600 hover:bg-rose-700 text-white font-semibold text-xs h-7"
                              onClick={() => handleApproveCancel(r)}
                              data-testid={`approve-cancel-${r.id}`}
                            >
                              ✓ Confirm Cancellation & Refund {r.total_days}d
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-slate-600 border-slate-300 text-xs h-7 bg-white"
                              onClick={() => handleRejectCancel(r)}
                              data-testid={`reject-cancel-${r.id}`}
                            >
                              ✕ Dismiss Request
                            </Button>
                          </div>
                        </div>
                      )}

                      {/* Date Change Request Banner */}
                      {r.change_requested && (
                        <div className="p-3 bg-teal-50 border border-teal-300 rounded-lg text-xs text-teal-950 mt-2 space-y-1" data-testid={`change-banner-${r.id}`}>
                          <p className="font-bold flex items-center gap-1.5 text-teal-900">
                            <Calendar className="h-4 w-4 text-teal-600 shrink-0" />
                            Employee Requested Date Change:
                          </p>
                          <div className="bg-white/80 p-2 rounded border border-teal-200 text-xs text-slate-800 space-y-0.5">
                            <p>Current: <strong>{r.from_date} → {r.to_date} ({r.total_days}d)</strong></p>
                            <p>Proposed: <strong className="text-teal-800">{r.proposed_from_date} → {r.proposed_to_date} ({r.proposed_total_days}d)</strong></p>
                            <p className="font-semibold text-indigo-900">
                              Balance Adjustment: {r.change_delta_days > 0 ? `+${r.change_delta_days} day(s) extra deduction` : r.change_delta_days < 0 ? `${Math.abs(r.change_delta_days)} day(s) refunded to bucket` : 'Dates shifted (same count)'}
                            </p>
                            {r.proposed_reason && <p className="italic text-slate-600">"{r.proposed_reason}"</p>}
                          </div>
                          <div className="flex gap-2 pt-1.5 flex-wrap">
                            <Button
                              size="sm"
                              className="bg-emerald-600 hover:bg-emerald-700 text-white font-semibold text-xs h-7"
                              onClick={() => handleApproveChange(r)}
                              data-testid={`approve-change-${r.id}`}
                            >
                              ✓ Approve Date Change ({r.change_delta_days > 0 ? '+' : ''}{r.change_delta_days}d)
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              className="text-slate-600 border-slate-300 text-xs h-7 bg-white"
                              onClick={() => handleRejectChange(r)}
                              data-testid={`reject-change-${r.id}`}
                            >
                              ✕ Reject Change
                            </Button>
                          </div>
                        </div>
                      )}

                      <div className="flex items-center gap-3 text-[10px] text-slate-400 mt-2 flex-wrap">
                        <span>Applied: {new Date(r.applied_at || r.created_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</span>
                        {r.manager_name && <span>· Reporting Mgr: <strong>{r.manager_name}</strong></span>}
                      </div>
                    </div>

                    {/* Actions */}
                    <div className="flex items-center gap-2 flex-wrap">
                      {/* Audit Trail Button */}
                      {r.audit_trail && r.audit_trail.length > 0 && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => setSelectedAuditItem(r)}
                          className="text-xs text-slate-600 border-slate-300"
                          data-testid={`audit-${r.id}`}
                        >
                          <History className="h-3.5 w-3.5 mr-1" /> Audit Trail
                        </Button>
                      )}

                      {/* Pending Decisions (Allowed strictly for: That Employee's RM, Admin, HR Head) */}
                      {isPending && (r.can_approve ?? true) && (
                        <>
                          <Button
                            size="sm"
                            className="bg-emerald-600 hover:bg-emerald-700"
                            onClick={() => setDecideItem({ ...r, decision: 'approved' })}
                            data-testid={`approve-${r.id}`}
                          >
                            <CheckCircle2 className="h-4 w-4 mr-1" /> Approve
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="text-rose-600 border-rose-300 hover:bg-rose-50"
                            onClick={() => setDecideItem({ ...r, decision: 'rejected' })}
                            data-testid={`reject-${r.id}`}
                          >
                            <XCircle className="h-4 w-4 mr-1" /> Reject
                          </Button>
                        </>
                      )}

                      {/* Approved Leave: Admin Override Rejection (BEFORE leave day ONLY — Vanishes on or after leave day) */}
                      {isApproved && (
                        r.can_admin_reject ? (
                          <Button
                            size="sm"
                            variant="outline"
                            className="text-rose-700 border-rose-300 bg-rose-50 hover:bg-rose-100 font-semibold"
                            onClick={() => setDecideItem({ ...r, decision: 'rejected', is_admin_override: true })}
                            data-testid={`admin-reject-${r.id}`}
                          >
                            <ShieldAlert className="h-4 w-4 mr-1 text-rose-600" />
                            Admin Reject (Pre-Leave)
                          </Button>
                        ) : r.is_on_or_after_leave_day && isAdmin ? (
                          <div
                            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded bg-slate-100 border border-slate-200 text-[11px] text-slate-500 font-medium"
                            title="Cannot reject on or after the leave start date per policy. Reject option has vanished."
                            data-testid={`locked-${r.id}`}
                          >
                            <Lock className="h-3.5 w-3.5 text-slate-400" />
                            Locked (On / After Leave Day)
                          </div>
                        ) : null
                      )}

                      {/* Rejected Leave: Admin Override Approval (BEFORE leave day ONLY — Vanishes on or after leave day) */}
                      {isRejected && (
                        r.can_admin_approve ? (
                          <Button
                            size="sm"
                            variant="outline"
                            className="text-emerald-700 border-emerald-300 bg-emerald-50 hover:bg-emerald-100 font-semibold"
                            onClick={() => setDecideItem({ ...r, decision: 'approved', is_admin_override: true })}
                            data-testid={`admin-approve-${r.id}`}
                          >
                            <CheckCircle2 className="h-4 w-4 mr-1 text-emerald-600" />
                            Admin Approve (Pre-Leave)
                          </Button>
                        ) : r.is_on_or_after_leave_day && isAdmin ? (
                          <div
                            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded bg-slate-100 border border-slate-200 text-[11px] text-slate-500 font-medium"
                            title="Cannot approve on or after the leave start date per policy. Approve option has vanished."
                            data-testid={`locked-${r.id}`}
                          >
                            <Lock className="h-3.5 w-3.5 text-slate-400" />
                            Locked (On / After Leave Day)
                          </div>
                        ) : null
                      )}

                      {/* Direct Approver Pre-Leave Actions: Modify Dates & Cancel Leave */}
                      {!r.is_on_or_after_leave_day && (isPending || isApproved) && (
                        <>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setModifyDatesItem(r)}
                            className="text-xs text-teal-700 border-teal-300 hover:bg-teal-50"
                            title="Directly modify leave dates and recalculate balance"
                            data-testid={`modify-dates-${r.id}`}
                          >
                            <Calendar className="h-3.5 w-3.5 mr-1 text-teal-600" />
                            Modify Dates
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => handleApproveCancel(r)}
                            className="text-xs text-rose-600 border-rose-300 hover:bg-rose-50"
                            title="Cancel leave and credit balance back to employee bucket"
                            data-testid={`cancel-leave-${r.id}`}
                          >
                            <XCircle className="h-3.5 w-3.5 mr-1 text-rose-600" />
                            Cancel & Refund
                          </Button>
                        </>
                      )}
                    </div>
                  </div>
                </Card>
              );
            })}
          </div>
        )}
      </main>

      {/* Decision Modal */}
      {decideItem && (
        <DecideModal
          item={decideItem}
          onClose={() => setDecideItem(null)}
          onSuccess={() => { setDecideItem(null); load(); }}
        />
      )}

      {modifyDatesItem && (
        <ApproverModifyDatesModal
          item={modifyDatesItem}
          onClose={() => setModifyDatesItem(null)}
          onSuccess={() => { setModifyDatesItem(null); load(); }}
        />
      )}

      {/* Audit Trail Modal */}
      {selectedAuditItem && (
        <AuditTrailModal
          item={selectedAuditItem}
          onClose={() => setSelectedAuditItem(null)}
        />
      )}
    </div>
  );
}


function DecideModal({ item, onClose, onSuccess }) {
  const [note, setNote] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const isOverride = item.is_admin_override;
  const isOverrideApprove = isOverride && item.decision === 'approved';
  const isOverrideReject = isOverride && item.decision === 'rejected';

  const submit = async () => {
    if ((item.decision === 'rejected' || isOverride) && note.trim().length < 5) {
      toast.error('Please provide a reason / note (minimum 5 characters)');
      return;
    }
    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/leaves/${item.id}/decide`, {
        decision: item.decision,
        note,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(r.data.message || `Leave ${item.decision}`);
      onSuccess();
    } catch (e) {
      const detail = e.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'Action failed');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <Card className="max-w-md w-full p-5 bg-white shadow-xl" onClick={(e) => e.stopPropagation()} data-testid="decide-modal">
        <h2 className="text-base font-bold text-slate-900 mb-2 flex items-center gap-2">
          {isOverrideApprove ? (
            <span className="text-emerald-700 flex items-center gap-1.5">
              <CheckCircle2 className="h-5 w-5 text-emerald-600" /> Re-Approve Rejected Leave (Admin Override)
            </span>
          ) : isOverrideReject ? (
            <span className="text-rose-700 flex items-center gap-1.5">
              <ShieldAlert className="h-5 w-5 text-rose-600" /> Revoke Approved Leave (Admin Override)
            </span>
          ) : item.decision === 'approved' ? (
            <span className="text-emerald-700 flex items-center gap-1.5">
              <CheckCircle2 className="h-5 w-5 text-emerald-600" /> Approve Leave Request
            </span>
          ) : (
            <span className="text-rose-700 flex items-center gap-1.5">
              <XCircle className="h-5 w-5 text-rose-600" /> Reject Leave Request
            </span>
          )}
        </h2>

        {isOverrideReject && (
          <div className="p-2.5 rounded bg-amber-50 border border-amber-200 text-xs text-amber-900 mb-3">
            ⚠️ <strong>Admin Notice:</strong> This leave was previously approved. You are rejecting it prior to the leave start date ({item.from_date}). The deducted leave count ({item.total_days} days) will be refunded to the employee's available balance and all parties will be notified.
          </div>
        )}

        {isOverrideApprove && (
          <div className="p-2.5 rounded bg-emerald-50 border border-emerald-200 text-xs text-emerald-900 mb-3">
            ⚠️ <strong>Admin Notice:</strong> This leave was previously rejected. You are re-approving it prior to the leave start date ({item.from_date}). The leave count ({item.total_days} days) will be deducted from the employee's available balance and all parties will be notified.
          </div>
        )}

        <div className="text-sm text-slate-700 bg-slate-50 p-3 rounded-lg border mb-3">
          <p className="font-semibold text-slate-800">{item.user_name} · {item.leave_type_name}</p>
          <p className="text-xs text-slate-600 mt-1">
            📅 {item.from_date} → {item.to_date} · <strong>{item.total_days} day(s)</strong>
          </p>
          {item.is_emergency && (
            <p className="text-xs text-rose-700 mt-1 font-bold">🚨 Emergency Leave Application</p>
          )}
          {item.is_sandwich && (
            <p className="text-xs text-amber-700 mt-1">🥪 Sandwich leave — {item.weekend_included} weekend day(s) included</p>
          )}
        </div>

        <div>
          <label className="text-xs font-semibold text-slate-700 uppercase">
            {isOverrideApprove
              ? 'Approval Note / Reason for Re-Approval (required)'
              : item.decision === 'rejected' || isOverrideReject
              ? 'Reason for Rejection / Revocation (required)'
              : 'Approval Note (optional)'}
          </label>
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={3}
            className="w-full mt-1 px-3 py-2 border rounded text-sm focus:outline-none focus:ring-1 focus:ring-leamss-teal-500"
            placeholder={
              isOverrideApprove
                ? 'State reason for re-approving this rejected leave...'
                : item.decision === 'rejected' || isOverrideReject
                ? 'Explain reason for rejection...'
                : 'Add remarks for employee...'
            }
            data-testid="decide-note"
          />
        </div>

        <div className="flex gap-2 justify-end pt-3">
          <Button variant="outline" onClick={onClose} data-testid="decide-cancel">Cancel</Button>
          <Button
            onClick={submit}
            disabled={submitting}
            className={item.decision === 'approved' ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-rose-600 hover:bg-rose-700'}
            data-testid="decide-confirm"
          >
            {submitting
              ? 'Submitting...'
              : isOverrideApprove
              ? 'Confirm Re-Approval & Deduct'
              : isOverrideReject
              ? 'Confirm Revocation & Refund'
              : `Confirm ${item.decision === 'approved' ? 'Approval' : 'Rejection'}`}
          </Button>
        </div>
      </Card>
    </div>
  );
}


function AuditTrailModal({ item, onClose }) {
  const trail = item.audit_trail || [];

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <Card className="max-w-xl w-full p-6 bg-white shadow-xl max-h-[85vh] flex flex-col" onClick={(e) => e.stopPropagation()} data-testid="approvals-audit-modal">
        <div className="flex items-center justify-between border-b pb-3 mb-4">
          <div className="flex items-center gap-2">
            <History className="h-5 w-5 text-leamss-teal-600" />
            <h2 className="text-base font-bold text-slate-900">
              Audit & Decision History: {item.user_name}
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


function ApproverModifyDatesModal({ item, onClose, onSuccess }) {
  const [fromDate, setFromDate] = useState(item.from_date);
  const [toDate, setToDate] = useState(item.to_date);
  const [note, setNote] = useState('');
  const [validation, setValidation] = useState(null);
  const [submitting, setSubmitting] = useState(false);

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
    setSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/leaves/${item.id}/approve-change`, {
        new_from_date: fromDate,
        new_to_date: toDate,
        note: note || 'Dates updated by approver',
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(r.data.message || 'Leave dates updated');
      onSuccess();
    } catch (e) {
      const detail = e.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : 'Failed to update dates');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={onClose}>
      <Card className="max-w-lg w-full p-5 bg-white shadow-xl" onClick={(e) => e.stopPropagation()} data-testid="approver-modify-modal">
        <h2 className="text-base font-bold text-slate-900 mb-2 flex items-center gap-2">
          <Calendar className="h-5 w-5 text-leamss-teal-600" />
          Modify Leave Dates for {item.user_name}
        </h2>

        <div className="p-3 bg-slate-50 border rounded-lg text-xs text-slate-700 mb-3 space-y-1">
          <p className="font-semibold text-slate-800">{item.leave_type_name}</p>
          <p className="text-slate-600">Current: <strong>{item.from_date} → {item.to_date}</strong> ({oldDays} day{oldDays > 1 ? 's' : ''})</p>
        </div>

        <div className="space-y-3">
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
              />
            </div>
          </div>

          <div>
            <span className="text-[10px] text-slate-500 font-medium mr-2">Quick Duration Presets:</span>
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

          {fromDate && toDate && (
            <div className={`p-3 rounded-lg border text-xs ${delta > 0 ? 'bg-amber-50 border-amber-300' : delta < 0 ? 'bg-emerald-50 border-emerald-300' : 'bg-slate-50 border-slate-200'}`}>
              <div className="flex items-center justify-between font-semibold">
                <span>Calculated Days: <strong>{newDays} day{newDays > 1 ? 's' : ''}</strong></span>
                <span className={`px-2 py-0.5 rounded text-[11px] font-bold ${
                  delta > 0 ? 'bg-amber-200 text-amber-900' : delta < 0 ? 'bg-emerald-200 text-emerald-900' : 'bg-slate-200 text-slate-800'
                }`}>
                  {delta > 0 ? `+${delta} Day(s) Deducted` : delta < 0 ? `${delta} Day(s) Refunded to Employee` : 'Same Days (Shifted)'}
                </span>
              </div>
            </div>
          )}

          <div>
            <label className="text-xs font-semibold text-slate-700 uppercase">Reason / Note for Change</label>
            <textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={2}
              className="w-full mt-1 px-3 py-2 border rounded text-sm focus:outline-none focus:ring-1 focus:ring-teal-500"
              placeholder="Add note for employee regarding date change..."
            />
          </div>
        </div>

        <div className="flex gap-2 justify-end pt-3 border-t mt-4">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button
            onClick={submit}
            disabled={submitting || (validation && !validation.ok)}
            className="bg-leamss-teal-600 hover:bg-leamss-teal-700 text-white"
          >
            {submitting ? 'Updating...' : 'Confirm Date Change & Adjust Balance'}
          </Button>
        </div>
      </Card>
    </div>
  );
}
