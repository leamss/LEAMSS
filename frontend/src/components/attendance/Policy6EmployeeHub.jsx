import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  Clock, Laptop, Calendar, ShieldCheck, AlertTriangle, CheckCircle2,
  Send, Loader2, Info, Sparkles, Check, XCircle
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const STATUS_BADGE = {
  pending: 'bg-amber-100 text-amber-800 border-amber-300',
  approved: 'bg-emerald-100 text-emerald-800 border-emerald-300',
  rejected: 'bg-rose-100 text-rose-800 border-rose-300',
};

export default function Policy6EmployeeHub({ lateMarks, onUpdated }) {
  const [subTab, setSubTab] = useState('overtime'); // 'overtime' | 'wfh' | 'flexi' | 'punctuality'
  const [loading, setLoading] = useState(true);

  // Overtime state
  const [otRequests, setOtRequests] = useState([]);
  const [otDate, setOtDate] = useState(new Date().toISOString().slice(0, 10));
  const [otHours, setOtHours] = useState('2');
  const [otReason, setOtReason] = useState('');
  const [otConsent, setOtConsent] = useState(false);
  const [submittingOt, setSubmittingOt] = useState(false);

  // WFH state
  const [wfhData, setWfhData] = useState(null);
  const [wfhType, setWfhType] = useState('regular');
  const [wfhFrom, setWfhFrom] = useState(new Date().toISOString().slice(0, 10));
  const [wfhTo, setWfhTo] = useState(new Date().toISOString().slice(0, 10));
  const [wfhReason, setWfhReason] = useState('');
  const [ackReachable, setAckReachable] = useState(false);
  const [ackDevices, setAckDevices] = useState(false);
  const [ackNoDocs, setAckNoDocs] = useState(false);
  const [submittingWfh, setSubmittingWfh] = useState(false);

  // Flexi-Time state
  const [flexiData, setFlexiData] = useState(null);
  const [flexiStart, setFlexiStart] = useState('08:30');
  const [flexiFrom, setFlexiFrom] = useState(new Date().toISOString().slice(0, 10));
  const [flexiTo, setFlexiTo] = useState(new Date().toISOString().slice(0, 10));
  const [flexiReason, setFlexiReason] = useState('');
  const [flexiPreview, setFlexiPreview] = useState(null);
  const [submittingFlexi, setSubmittingFlexi] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const headers = { Authorization: `Bearer ${token}` };
      const [rOt, rWfh, rFlexi] = await Promise.all([
        axios.get(`${API}/attendance/overtime/my`, { headers }),
        axios.get(`${API}/attendance/wfh/my-status`, { headers }),
        axios.get(`${API}/attendance/flexi-time/my`, { headers }),
      ]);
      setOtRequests(rOt.data?.requests || []);
      setWfhData(rWfh.data || null);
      if (rWfh.data?.policy_acknowledged) {
        setAckReachable(true);
        setAckDevices(true);
        setAckNoDocs(true);
      }
      setFlexiData(rFlexi.data || null);
    } catch (e) {
      toast.error('Failed to load Policy 6 requests');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { loadAll(); }, [loadAll]);

  const previewFlexi = useCallback(async (startStr, fromStr, toStr) => {
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/attendance/flexi-time/preview`, {
        requested_start_time: startStr,
        effective_from: fromStr,
        effective_to: toStr || fromStr,
      }, { headers: { Authorization: `Bearer ${token}` } });
      setFlexiPreview(r.data);
    } catch (_) {
      setFlexiPreview(null);
    }
  }, []);

  useEffect(() => {
    if (subTab === 'flexi' && flexiStart && flexiFrom) {
      previewFlexi(flexiStart, flexiFrom, flexiTo);
    }
  }, [subTab, flexiStart, flexiFrom, flexiTo, previewFlexi]);

  const handleSubmitOvertime = async (e) => {
    e.preventDefault();
    if (!otConsent) {
      toast.error('Please check the voluntary employee consent box.');
      return;
    }
    if (!window.confirm(`Submit voluntary overtime request for ${otHours}h on ${otDate}?`)) return;
    setSubmittingOt(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/attendance/overtime/request`, {
        date: otDate,
        expected_hours: parseFloat(otHours),
        reason: otReason,
        employee_consent: otConsent,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(r.data.message || 'Overtime request submitted');
      setOtReason('');
      setOtConsent(false);
      await loadAll();
      if (onUpdated) onUpdated();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to submit overtime request');
    } finally {
      setSubmittingOt(false);
    }
  };

  const handleAcknowledgeWfh = async () => {
    if (!(ackReachable && ackDevices && ackNoDocs)) {
      toast.error('Confirm all 3 WFH policy rules first.');
      return;
    }
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/attendance/wfh/acknowledge`, {
        reachable_confirmed: ackReachable,
        approved_devices_confirmed: ackDevices,
        no_physical_docs_confirmed: ackNoDocs,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success('WFH Policy acknowledged');
      await loadAll();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to acknowledge WFH policy');
    }
  };

  const handleSubmitWfh = async (e) => {
    e.preventDefault();
    if (!(ackReachable && ackDevices && ackNoDocs)) {
      toast.error('Please acknowledge all WFH policy rules before submitting.');
      return;
    }
    const todayStr = new Date().toISOString().slice(0, 10);
    const fDate = wfhType === 'emergency' ? todayStr : wfhFrom;
    const tDate = wfhType === 'emergency' ? todayStr : (wfhTo || wfhFrom);
    if (!window.confirm(`Submit ${wfhType.toUpperCase()} WFH request (${fDate}${tDate !== fDate ? ` to ${tDate}` : ''})?`)) return;
    setSubmittingWfh(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/attendance/wfh/request`, {
        wfh_type: wfhType,
        from_date: fDate,
        to_date: tDate,
        reason: wfhReason,
        policy_acknowledged: true,
        reachable_confirmed: ackReachable,
        approved_devices_confirmed: ackDevices,
        no_physical_docs_confirmed: ackNoDocs,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(r.data.message || 'WFH request submitted');
      setWfhReason('');
      await loadAll();
      if (onUpdated) onUpdated();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to submit WFH request');
    } finally {
      setSubmittingWfh(false);
    }
  };

  const handleSubmitFlexi = async (e) => {
    e.preventDefault();
    if (!window.confirm(`Submit Flexi-Time request starting at ${flexiStart} (${flexiFrom} to ${flexiTo || flexiFrom})?`)) return;
    setSubmittingFlexi(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/attendance/flexi-time/request`, {
        requested_start_time: flexiStart,
        effective_from: flexiFrom,
        effective_to: flexiTo || flexiFrom,
        reason: flexiReason,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(r.data.message || 'Flexi-Time request submitted');
      setFlexiReason('');
      await loadAll();
      if (onUpdated) onUpdated();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to submit Flexi-Time request');
    } finally {
      setSubmittingFlexi(false);
    }
  };

  if (loading) {
    return (
      <Card className="p-8 flex items-center justify-center text-slate-500">
        <Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading Policy 6 self-service...
      </Card>
    );
  }

  const wfhUsage = wfhData?.usage || { monthly_limit: 4, regular_approved_days: 0, regular_remaining_days: 4, emergency_approved_days: 0 };
  const wfhElig = wfhData?.eligibility || { eligible: false, reason: '' };

  return (
    <div className="space-y-4" data-testid="policy6-employee-hub">
      {/* Sub-tabs */}
      <div className="flex flex-wrap gap-2">
        {[
          { id: 'overtime', label: 'Overtime Requests', icon: Clock },
          { id: 'wfh', label: `Hybrid / WFH (${wfhUsage.regular_remaining_days}/${wfhUsage.monthly_limit} left)`, icon: Laptop },
          { id: 'flexi', label: 'Flexi-Time (8:30–10:30)', icon: Calendar },
          { id: 'punctuality', label: `Grace & Late Deductions (${lateMarks?.grace_used || 0}/${lateMarks?.allowed_grace || 3})`, icon: ShieldCheck },
        ].map((t) => {
          const Icon = t.icon;
          const active = subTab === t.id;
          return (
            <Button
              key={t.id}
              size="sm"
              variant={active ? 'default' : 'outline'}
              onClick={() => setSubTab(t.id)}
              className={active ? 'bg-teal-600 hover:bg-teal-700 text-white text-xs' : 'text-xs bg-white'}
              data-testid={`p6-emp-tab-${t.id}`}
            >
              <Icon className="h-3.5 w-3.5 mr-1.5" /> {t.label}
            </Button>
          );
        })}
      </div>

      {/* ── OVERTIME ── */}
      {subTab === 'overtime' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <Card className="p-4 bg-white border-slate-200 space-y-3">
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
              <Clock className="h-4 w-4 text-indigo-600" /> Request Prior-Approved Overtime
            </h3>
            <p className="text-[11px] text-slate-500">
              Overtime is voluntary, requires employee consent and prior Reporting Manager approval. Unapproved extra hours do not generate payable overtime.
            </p>
            <form onSubmit={handleSubmitOvertime} className="space-y-3 text-xs">
              <div>
                <label className="font-semibold text-slate-700">Date</label>
                <input
                  type="date"
                  value={otDate}
                  min={new Date().toISOString().slice(0, 10)}
                  onChange={(e) => setOtDate(e.target.value)}
                  className="w-full mt-1 px-2.5 py-1.5 border rounded"
                  required
                />
              </div>
              <div>
                <label className="font-semibold text-slate-700">Expected Additional Hours</label>
                <input
                  type="number"
                  step="0.5"
                  min="0.5"
                  max="8"
                  value={otHours}
                  onChange={(e) => setOtHours(e.target.value)}
                  className="w-full mt-1 px-2.5 py-1.5 border rounded"
                  required
                />
              </div>
              <div>
                <label className="font-semibold text-slate-700">Reason / Deliverable</label>
                <textarea
                  value={otReason}
                  onChange={(e) => setOtReason(e.target.value)}
                  rows={3}
                  minLength={5}
                  placeholder="Describe task requiring overtime..."
                  className="w-full mt-1 px-2.5 py-1.5 border rounded"
                  required
                />
              </div>
              <label className="flex items-start gap-2 bg-indigo-50/70 border border-indigo-200 p-2.5 rounded cursor-pointer">
                <input
                  type="checkbox"
                  checked={otConsent}
                  onChange={(e) => setOtConsent(e.target.checked)}
                  className="mt-0.5"
                />
                <span className="text-[11px] text-indigo-950">
                  I voluntarily consent to working these additional overtime hours (2x normal wage rate for eligible workers, or compensatory time off for managerial/supervisory roles).
                </span>
              </label>
              <Button type="submit" size="sm" disabled={submittingOt || !otConsent} className="w-full bg-indigo-600 hover:bg-indigo-700">
                <Send className="h-3.5 w-3.5 mr-1.5" /> {submittingOt ? 'Submitting...' : 'Submit Overtime Request'}
              </Button>
            </form>
          </Card>

          <Card className="p-4 bg-white border-slate-200 lg:col-span-2">
            <h3 className="text-sm font-bold text-slate-900 mb-3">My Overtime History</h3>
            {otRequests.length === 0 ? (
              <p className="text-xs text-slate-500 py-8 text-center">No overtime requests submitted yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b text-left text-slate-500 uppercase text-[10px]">
                      <th className="py-2 pr-2">Date</th>
                      <th className="py-2 pr-2">Requested</th>
                      <th className="py-2 pr-2">Payable / Comp-Off</th>
                      <th className="py-2 pr-2">Reason</th>
                      <th className="py-2">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {otRequests.map((r) => (
                      <tr key={r.id} className="border-b border-slate-100">
                        <td className="py-2 pr-2 font-mono">{r.date}</td>
                        <td className="py-2 pr-2 font-semibold">{r.expected_hours}h</td>
                        <td className="py-2 pr-2">
                          {r.compensation_type === 'comp_off' ? (
                            <Badge variant="outline" className="text-[10px] bg-purple-50 text-purple-800 border-purple-200">
                              Comp-Off ({r.payable_overtime_hours || r.expected_hours}h)
                            </Badge>
                          ) : (
                            <span className="font-mono text-emerald-700 font-semibold">
                              2x Pay · {r.payable_overtime_hours || 0}h (₹{r.overtime_amount_inr || 0})
                            </span>
                          )}
                        </td>
                        <td className="py-2 pr-2 max-w-[220px] truncate" title={r.reason}>{r.reason}</td>
                        <td className="py-2">
                          <Badge variant="outline" className={`text-[10px] uppercase ${STATUS_BADGE[r.status] || ''}`}>
                            {r.status}
                          </Badge>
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

      {/* ── HYBRID / WFH ── */}
      {subTab === 'wfh' && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <Card className="p-3.5 bg-white border-slate-200">
              <p className="text-[10px] font-bold uppercase text-slate-500">Regular WFH Monthly Balance</p>
              <p className="text-2xl font-bold text-teal-700 mt-0.5">
                {wfhUsage.regular_remaining_days} / {wfhUsage.monthly_limit} days left
              </p>
              <p className="text-[11px] text-slate-500 mt-0.5">
                Used this month: {wfhUsage.regular_approved_days} regular · {wfhUsage.emergency_approved_days} emergency
              </p>
            </Card>
            <Card className="p-3.5 bg-white border-slate-200">
              <p className="text-[10px] font-bold uppercase text-slate-500">Role Eligibility (Regular WFH)</p>
              <div className="mt-1">
                {wfhElig.eligible ? (
                  <Badge className="bg-emerald-100 text-emerald-800 border border-emerald-300">Eligible</Badge>
                ) : (
                  <Badge className="bg-amber-100 text-amber-800 border border-amber-300">Emergency WFH Only</Badge>
                )}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">{wfhElig.reason}</p>
            </Card>
            <Card className="p-3.5 bg-white border-slate-200">
              <p className="text-[10px] font-bold uppercase text-slate-500">WFH Policy Acknowledgement</p>
              <div className="mt-1">
                {wfhData?.policy_acknowledged ? (
                  <Badge className="bg-emerald-100 text-emerald-800 border border-emerald-300">Acknowledged</Badge>
                ) : (
                  <Badge className="bg-rose-100 text-rose-800 border border-rose-300">Required Before Request</Badge>
                )}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">
                Must remain reachable, use approved devices/networks, and handle zero physical client documents at home.
              </p>
            </Card>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <Card className="p-4 bg-white border-slate-200 space-y-3">
              <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
                <Laptop className="h-4 w-4 text-teal-600" /> Request Work From Home
              </h3>
              <form onSubmit={handleSubmitWfh} className="space-y-3 text-xs">
                <div>
                  <label className="font-semibold text-slate-700">WFH Type</label>
                  <select
                    value={wfhType}
                    onChange={(e) => setWfhType(e.target.value)}
                    className="w-full mt-1 px-2.5 py-1.5 border rounded"
                  >
                    <option value="regular" disabled={!wfhElig.eligible}>
                      Regular WFH (Prior Approval · Max 4/mo)
                    </option>
                    <option value="emergency">
                      Emergency WFH (Same-Day Reporting Manager Approval)
                    </option>
                  </select>
                </div>

                {wfhType === 'regular' ? (
                  <div className="grid grid-cols-2 gap-2">
                    <div>
                      <label className="font-semibold text-slate-700">From Date</label>
                      <input type="date" value={wfhFrom} onChange={(e) => setWfhFrom(e.target.value)} className="w-full mt-1 px-2 py-1.5 border rounded" required />
                    </div>
                    <div>
                      <label className="font-semibold text-slate-700">To Date</label>
                      <input type="date" value={wfhTo} onChange={(e) => setWfhTo(e.target.value)} className="w-full mt-1 px-2 py-1.5 border rounded" required />
                    </div>
                  </div>
                ) : (
                  <div className="p-2 rounded bg-amber-50 border border-amber-200 text-[11px] text-amber-900">
                    Same-day date: <strong>{new Date().toISOString().slice(0, 10)}</strong> (requires Reporting Manager approval).
                  </div>
                )}

                <div>
                  <label className="font-semibold text-slate-700">Reason</label>
                  <textarea
                    value={wfhReason}
                    onChange={(e) => setWfhReason(e.target.value)}
                    rows={2}
                    minLength={5}
                    placeholder="Reason for WFH request..."
                    className="w-full mt-1 px-2.5 py-1.5 border rounded"
                    required
                  />
                </div>

                <div className="space-y-1.5 bg-slate-50 border border-slate-200 p-2.5 rounded text-[11px]">
                  <p className="font-bold text-slate-800">Policy 6 WFH Compliance Acknowledgement:</p>
                  <label className="flex items-start gap-2 cursor-pointer">
                    <input type="checkbox" checked={ackReachable} onChange={(e) => setAckReachable(e.target.checked)} className="mt-0.5" />
                    <span>I will remain reachable on portal/calls during working hours.</span>
                  </label>
                  <label className="flex items-start gap-2 cursor-pointer">
                    <input type="checkbox" checked={ackDevices} onChange={(e) => setAckDevices(e.target.checked)} className="mt-0.5" />
                    <span>I will use only LEAMSS-approved devices and secure networks.</span>
                  </label>
                  <label className="flex items-start gap-2 cursor-pointer">
                    <input type="checkbox" checked={ackNoDocs} onChange={(e) => setAckNoDocs(e.target.checked)} className="mt-0.5" />
                    <span>I confirm no physical client documents will be handled at home.</span>
                  </label>
                  {!wfhData?.policy_acknowledged && (
                    <Button type="button" size="sm" variant="outline" onClick={handleAcknowledgeWfh} className="h-7 text-[11px] mt-1">
                      Save Acknowledgement Only
                    </Button>
                  )}
                </div>

                <Button type="submit" size="sm" disabled={submittingWfh} className="w-full bg-teal-600 hover:bg-teal-700">
                  <Send className="h-3.5 w-3.5 mr-1.5" /> {submittingWfh ? 'Submitting...' : 'Submit WFH Request'}
                </Button>
              </form>
            </Card>

            <Card className="p-4 bg-white border-slate-200 lg:col-span-2">
              <h3 className="text-sm font-bold text-slate-900 mb-3">My WFH History (Regular &amp; Emergency)</h3>
              {(wfhData?.requests || []).length === 0 ? (
                <p className="text-xs text-slate-500 py-8 text-center">No WFH requests submitted yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b text-left text-slate-500 uppercase text-[10px]">
                        <th className="py-2 pr-2">Dates</th>
                        <th className="py-2 pr-2">Type</th>
                        <th className="py-2 pr-2">Days</th>
                        <th className="py-2 pr-2">Reason</th>
                        <th className="py-2">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(wfhData?.requests || []).map((r) => (
                        <tr key={r.id} className="border-b border-slate-100">
                          <td className="py-2 pr-2 font-mono">{r.from_date}{r.to_date !== r.from_date ? ` → ${r.to_date}` : ''}</td>
                          <td className="py-2 pr-2">
                            <Badge variant="outline" className={r.wfh_type === 'emergency' ? 'bg-amber-50 text-amber-800 border-amber-300 text-[10px]' : 'bg-teal-50 text-teal-800 border-teal-200 text-[10px]'}>
                              {r.wfh_type}
                            </Badge>
                          </td>
                          <td className="py-2 pr-2 font-semibold">{r.total_days}</td>
                          <td className="py-2 pr-2 max-w-[220px] truncate" title={r.reason}>{r.reason}</td>
                          <td className="py-2">
                            <Badge variant="outline" className={`text-[10px] uppercase ${STATUS_BADGE[r.status] || ''}`}>
                              {r.status}
                            </Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        </div>
      )}

      {/* ── FLEXI-TIME ── */}
      {subTab === 'flexi' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <Card className="p-4 bg-white border-slate-200 space-y-3">
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5">
              <Calendar className="h-4 w-4 text-teal-600" /> Request Flexi-Time Schedule
            </h3>
            <p className="text-[11px] text-slate-500">
              Request start time between <strong>08:30 AM and 10:30 AM</strong> (±1h of standard 9:30 AM). Core hours <strong>10:30 AM – 5:30 PM</strong> and team client coverage must be preserved.
            </p>
            <form onSubmit={handleSubmitFlexi} className="space-y-3 text-xs">
              <div>
                <label className="font-semibold text-slate-700">Requested Start Time (08:30 – 10:30)</label>
                <input
                  type="time"
                  min="08:30"
                  max="10:30"
                  value={flexiStart}
                  onChange={(e) => setFlexiStart(e.target.value)}
                  className="w-full mt-1 px-2.5 py-1.5 border rounded font-mono"
                  required
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="font-semibold text-slate-700">Effective From</label>
                  <input type="date" value={flexiFrom} onChange={(e) => setFlexiFrom(e.target.value)} className="w-full mt-1 px-2 py-1.5 border rounded" required />
                </div>
                <div>
                  <label className="font-semibold text-slate-700">Effective To</label>
                  <input type="date" value={flexiTo} onChange={(e) => setFlexiTo(e.target.value)} className="w-full mt-1 px-2 py-1.5 border rounded" required />
                </div>
              </div>

              {flexiPreview && (
                <div className={`p-2.5 rounded border text-[11px] space-y-1 ${flexiPreview.valid && flexiPreview.team_coverage?.coverage_ok ? 'bg-emerald-50 border-emerald-200 text-emerald-950' : 'bg-rose-50 border-rose-200 text-rose-900'}`}>
                  <p>
                    Calculated Schedule: <strong className="font-mono">{flexiPreview.requested_start_time} – {flexiPreview.calculated_end_time}</strong> ({flexiPreview.work_hours}h work + {flexiPreview.meal_break_hours}h meal)
                  </p>
                  <p>
                    Core Hours ({flexiPreview.core_window}): <strong>{flexiPreview.core_hours_covered ? 'Covered ✓' : 'Not Covered ✗'}</strong>
                  </p>
                  <p>
                    Team Client Coverage: <strong>{flexiPreview.team_coverage?.standard_coverage_pct}%</strong>
                    {flexiPreview.team_coverage?.warning && <span className="block text-rose-700 mt-0.5">{flexiPreview.team_coverage.warning}</span>}
                  </p>
                  {flexiPreview.errors?.length > 0 && <p className="font-semibold">{flexiPreview.errors.join(' ')}</p>}
                </div>
              )}

              <div>
                <label className="font-semibold text-slate-700">Reason</label>
                <textarea
                  value={flexiReason}
                  onChange={(e) => setFlexiReason(e.target.value)}
                  rows={2}
                  minLength={5}
                  placeholder="Reason for flexi-time adjustment..."
                  className="w-full mt-1 px-2.5 py-1.5 border rounded"
                  required
                />
              </div>

              <Button
                type="submit"
                size="sm"
                disabled={submittingFlexi || (flexiPreview && (!flexiPreview.valid || !flexiPreview.team_coverage?.coverage_ok))}
                className="w-full bg-teal-600 hover:bg-teal-700"
              >
                <Send className="h-3.5 w-3.5 mr-1.5" /> {submittingFlexi ? 'Submitting...' : 'Submit Flexi-Time Request'}
              </Button>
            </form>
          </Card>

          <Card className="p-4 bg-white border-slate-200 lg:col-span-2">
            <h3 className="text-sm font-bold text-slate-900 mb-3">My Flexi-Time Requests</h3>
            {(flexiData?.requests || []).length === 0 ? (
              <p className="text-xs text-slate-500 py-8 text-center">No flexi-time requests submitted yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b text-left text-slate-500 uppercase text-[10px]">
                      <th className="py-2 pr-2">Schedule</th>
                      <th className="py-2 pr-2">Effective Dates</th>
                      <th className="py-2 pr-2">Core Hours</th>
                      <th className="py-2 pr-2">Reason</th>
                      <th className="py-2">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(flexiData?.requests || []).map((r) => (
                      <tr key={r.id} className="border-b border-slate-100">
                        <td className="py-2 pr-2 font-mono font-semibold">{r.requested_start_time} – {r.calculated_end_time}</td>
                        <td className="py-2 pr-2 font-mono">{r.effective_from} → {r.effective_to}</td>
                        <td className="py-2 pr-2">{r.core_hours_covered ? 'Covered ✓' : '—'}</td>
                        <td className="py-2 pr-2 max-w-[200px] truncate" title={r.reason}>{r.reason}</td>
                        <td className="py-2">
                          <Badge variant="outline" className={`text-[10px] uppercase ${STATUS_BADGE[r.status] || ''}`}>
                            {r.status}
                          </Badge>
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

      {/* ── PUNCTUALITY, GRACE & DEDUCTIONS ── */}
      {subTab === 'punctuality' && (
        <Card className="p-5 bg-white border-slate-200 space-y-4">
          <div className="flex items-start justify-between flex-wrap gap-3">
            <div>
              <h3 className="text-sm font-bold text-slate-900">Punctuality, Grace Allowance &amp; Casual Leave Adjustment ({lateMarks?.year_month})</h3>
              <p className="text-xs text-slate-500 mt-0.5">
                15-minute grace period up to 3 times/month. Every 3 applicable late arrivals after grace adjust 0.5 day Casual Leave (or unpaid absence if CL balance is 0). No monetary fines are ever charged.
              </p>
            </div>
            <Badge className="bg-emerald-100 text-emerald-800 border border-emerald-300 text-xs">Monetary Fines: ₹0 (Never Imposed)</Badge>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
              <p className="text-[10px] uppercase font-semibold text-slate-500">Grace Period Used</p>
              <p className="text-xl font-bold text-slate-900">{lateMarks?.grace_used || 0} / {lateMarks?.allowed_grace || 3}</p>
              <p className="text-[10px] text-slate-500">Remaining: {lateMarks?.grace_remaining ?? (lateMarks?.allowed_grace || 3)}</p>
            </div>
            <div className="p-3 rounded-lg bg-amber-50 border border-amber-200">
              <p className="text-[10px] uppercase font-semibold text-amber-800">Applicable Late Arrivals</p>
              <p className="text-xl font-bold text-amber-900">{lateMarks?.count || 0}</p>
              <p className="text-[10px] text-amber-700">Every {lateMarks?.every_n || 3} = 0.5 day CL</p>
            </div>
            <div className="p-3 rounded-lg bg-orange-50 border border-orange-200">
              <p className="text-[10px] uppercase font-semibold text-orange-800">CL Deducted (Lateness)</p>
              <p className="text-xl font-bold text-orange-900">{((lateMarks?.cl_half_days || 0) * 0.5)} day(s)</p>
              <p className="text-[10px] text-orange-700">{lateMarks?.cl_half_days || 0} half-day adjustment(s)</p>
            </div>
            <div className="p-3 rounded-lg bg-rose-50 border border-rose-200">
              <p className="text-[10px] uppercase font-semibold text-rose-800">Unpaid Absence (No CL)</p>
              <p className="text-xl font-bold text-rose-900">{((lateMarks?.unpaid_half_days || 0) * 0.5)} day(s)</p>
              <p className="text-[10px] text-rose-700">{lateMarks?.unpaid_half_days || 0} half-day LWP</p>
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="p-3 rounded-lg border border-slate-200">
              <p className="font-semibold text-slate-800 mb-1">Grace Dates Used This Month</p>
              {(lateMarks?.grace_dates || []).length === 0 ? (
                <p className="text-slate-400">None used yet.</p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {lateMarks.grace_dates.map((d) => <Badge key={d} variant="outline" className="font-mono text-[11px]">{d}</Badge>)}
                </div>
              )}
            </div>
            <div className="p-3 rounded-lg border border-slate-200">
              <p className="font-semibold text-slate-800 mb-1">Applicable Late Arrival Dates</p>
              {(lateMarks?.dates || []).length === 0 ? (
                <p className="text-slate-400">No late arrivals recorded.</p>
              ) : (
                <div className="flex flex-wrap gap-1.5">
                  {lateMarks.dates.map((d) => <Badge key={d} className="bg-amber-100 text-amber-900 font-mono text-[11px]">{d}</Badge>)}
                </div>
              )}
            </div>
          </div>
        </Card>
      )}
    </div>
  );
}
