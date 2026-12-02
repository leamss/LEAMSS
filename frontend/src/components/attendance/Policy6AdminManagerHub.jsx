import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  Users, Clock, Laptop, Calendar, AlertTriangle, CheckCircle2,
  ShieldCheck, PhoneCall, Search, RefreshCw, Loader2, Check, X
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

export default function Policy6AdminManagerHub({ isHrHeadOrAdmin = false }) {
  const [section, setSection] = useState('overview'); // 'overview' | 'approvals' | 'unauthorised' | 'late_report'
  const [loading, setLoading] = useState(true);

  // Filters
  const todayStr = new Date().toISOString().slice(0, 10);
  const [startDate, setStartDate] = useState(todayStr);
  const [endDate, setEndDate] = useState(todayStr);
  const [department, setDepartment] = useState('all');
  const [designation, setDesignation] = useState('all');
  const [employeeId, setEmployeeId] = useState('all');
  const [managerId, setManagerId] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');

  // Data
  const [dash, setDash] = useState(null);
  const [otInbox, setOtInbox] = useState([]);
  const [wfhInbox, setWfhInbox] = useState([]);
  const [flexiInbox, setFlexiInbox] = useState([]);
  const [unauthAlerts, setUnauthAlerts] = useState([]);
  const [lateReport, setLateReport] = useState(null);

  // Modals for unauthorised absence contact & review
  const [contactModal, setContactModal] = useState(null); // alert obj
  const [contactTarget, setContactTarget] = useState('employee');
  const [contactMethod, setContactMethod] = useState('phone');
  const [contactOutcome, setContactOutcome] = useState('no_answer');
  const [contactNotes, setContactNotes] = useState('');

  const [reviewModal, setReviewModal] = useState(null);
  const [reviewStatus, setReviewStatus] = useState('contacted_resolved');
  const [reviewNotes, setReviewNotes] = useState('');

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const token = localStorage.getItem('token');
      const headers = { Authorization: `Bearer ${token}` };
      const params = new URLSearchParams({
        start_date: startDate,
        end_date: endDate,
        department,
        designation,
        employee_id: employeeId,
        manager_id: managerId,
        status: statusFilter,
      });

      const reqs = [
        axios.get(`${API}/attendance/admin/policy6-dashboard?${params.toString()}`, { headers }),
        axios.get(`${API}/attendance/overtime/inbox?status=all`, { headers }),
        axios.get(`${API}/attendance/wfh/inbox?status=all`, { headers }),
        axios.get(`${API}/attendance/flexi-time/inbox?status=all`, { headers }),
      ];
      if (isHrHeadOrAdmin) {
        reqs.push(axios.get(`${API}/attendance/unauthorised-absence/alerts?status=all`, { headers }));
        reqs.push(axios.get(`${API}/attendance/reports/late-arrivals?year_month=${endDate.slice(0, 7)}&department=${department}`, { headers }));
      }
      const res = await Promise.all(reqs);
      setDash(res[0].data);
      setOtInbox(res[1].data?.requests || []);
      setWfhInbox(res[2].data?.requests || []);
      setFlexiInbox(res[3].data?.requests || []);
      if (isHrHeadOrAdmin) {
        setUnauthAlerts(res[4]?.data?.alerts || []);
        setLateReport(res[5]?.data || null);
      }
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load Policy 6 dashboard');
    } finally {
      setLoading(false);
    }
  }, [startDate, endDate, department, designation, employeeId, managerId, statusFilter, isHrHeadOrAdmin]);

  useEffect(() => { loadData(); }, [loadData]);

  const handleDecide = async (kind, id, decision) => {
    const note = window.prompt(`Optional note for ${decision}:`, '') ?? '';
    if (!window.confirm(`Are you sure you want to mark this ${kind} request as ${decision.toUpperCase()}?`)) return;
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/attendance/${kind}/${id}/decide`,
        { decision, note },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(`${kind} request ${decision}`);
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || `Failed to ${decision} request`);
    }
  };

  const handleScanUnauthorised = async () => {
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/attendance/unauthorised-absence/scan`, {}, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(`Scan complete: ${r.data.alerts_created} new alert(s), ${r.data.alerts_updated} updated.`);
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Scan failed');
    }
  };

  const handleScanMissedCheckouts = async () => {
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/attendance/missed-checkout/scan`, {}, { headers: { Authorization: `Bearer ${token}` } });
      toast.success(`Missed check-out scan complete: ${r.data.flagged} record(s) flagged incomplete.`);
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Scan failed');
    }
  };

  const handleLogContact = async (e) => {
    e.preventDefault();
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/attendance/unauthorised-absence/${contactModal.id}/contact-attempt`,
        { target: contactTarget, method: contactMethod, outcome: contactOutcome, notes: contactNotes },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success('Contact attempt logged');
      setContactModal(null);
      setContactNotes('');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to log contact attempt');
    }
  };

  const handleReviewSubmit = async (e) => {
    e.preventDefault();
    if (!window.confirm(`Confirm HR review decision: ${reviewStatus}?`)) return;
    try {
      const token = localStorage.getItem('token');
      await axios.post(
        `${API}/attendance/unauthorised-absence/${reviewModal.id}/review`,
        { status: reviewStatus, notes: reviewNotes },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success('HR review saved');
      setReviewModal(null);
      setReviewNotes('');
      await loadData();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to save HR review');
    }
  };

  const kpis = dash?.kpis || {};
  const meta = dash?.filters_meta || {};

  return (
    <div className="space-y-4" data-testid="policy6-admin-hub">
      {/* Header & Section Tabs */}
      <Card className="p-4 bg-white border-slate-200 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-slate-900 flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-teal-600" />
            Policy 6 Operations, Approvals &amp; Compliance Hub
          </h2>
          <p className="text-xs text-slate-500">
            Attendance, 8h/48h Working Hours, Prior-Approved Overtime (2x / Comp-Off), Hybrid WFH (4/mo), Flexi-Time &amp; Unauthorised Absence Controls
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {[
            { id: 'overview', label: 'Dashboard & Weekly Hours' },
            { id: 'approvals', label: `Approvals (${(kpis.overtime_pending || 0) + (kpis.pending_wfh || 0) + (kpis.pending_flexi_time || 0)})` },
            ...(isHrHeadOrAdmin ? [
              { id: 'unauthorised', label: `Unauthorised Absence (${kpis.unauthorised_absence_alerts || 0})` },
              { id: 'late_report', label: 'Monthly Late-Arrival Report' },
            ] : []),
          ].map((t) => (
            <Button
              key={t.id}
              size="sm"
              variant={section === t.id ? 'default' : 'outline'}
              onClick={() => setSection(t.id)}
              className={section === t.id ? 'bg-teal-600 hover:bg-teal-700 text-white text-xs' : 'text-xs'}
            >
              {t.label}
            </Button>
          ))}
        </div>
      </Card>

      {/* Filters Bar */}
      <Card className="p-3.5 bg-white border-slate-200">
        <div className="grid grid-cols-2 md:grid-cols-7 gap-2 text-xs">
          <div>
            <label className="text-[10px] font-semibold text-slate-500 uppercase">From Date</label>
            <input type="date" value={startDate} onChange={(e) => setStartDate(e.target.value)} className="w-full mt-0.5 px-2 py-1.5 border rounded" />
          </div>
          <div>
            <label className="text-[10px] font-semibold text-slate-500 uppercase">To Date</label>
            <input type="date" value={endDate} onChange={(e) => setEndDate(e.target.value)} className="w-full mt-0.5 px-2 py-1.5 border rounded" />
          </div>
          <div>
            <label className="text-[10px] font-semibold text-slate-500 uppercase">Department</label>
            <select value={department} onChange={(e) => setDepartment(e.target.value)} className="w-full mt-0.5 px-2 py-1.5 border rounded">
              <option value="all">All Departments</option>
              {(meta.departments || []).map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
          </div>
          <div>
            <label className="text-[10px] font-semibold text-slate-500 uppercase">Designation</label>
            <select value={designation} onChange={(e) => setDesignation(e.target.value)} className="w-full mt-0.5 px-2 py-1.5 border rounded">
              <option value="all">All Designations</option>
              {(meta.designations || []).map((g) => <option key={g} value={g}>{g}</option>)}
            </select>
          </div>
          <div>
            <label className="text-[10px] font-semibold text-slate-500 uppercase">Employee</label>
            <select value={employeeId} onChange={(e) => setEmployeeId(e.target.value)} className="w-full mt-0.5 px-2 py-1.5 border rounded">
              <option value="all">All Employees</option>
              {(meta.employees || []).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
            </select>
          </div>
          <div>
            <label className="text-[10px] font-semibold text-slate-500 uppercase">Reporting Manager</label>
            <select value={managerId} onChange={(e) => setManagerId(e.target.value)} className="w-full mt-0.5 px-2 py-1.5 border rounded">
              <option value="all">All Managers</option>
              {(meta.managers || []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </select>
          </div>
          <div>
            <label className="text-[10px] font-semibold text-slate-500 uppercase">Status</label>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="w-full mt-0.5 px-2 py-1.5 border rounded">
              <option value="all">All Statuses</option>
              <option value="present">Present</option>
              <option value="late">Late</option>
              <option value="wfh">WFH</option>
              <option value="half_day">Half Day</option>
              <option value="incomplete">Missed Check-Out</option>
            </select>
          </div>
        </div>
        {isHrHeadOrAdmin && (
          <div className="flex flex-wrap gap-2 mt-2.5 pt-2.5 border-t border-slate-100">
            <Button size="sm" variant="outline" onClick={handleScanMissedCheckouts} className="h-7 text-xs">
              <RefreshCw className="h-3 w-3 mr-1" /> Flag Missed Check-Outs
            </Button>
            <Button size="sm" variant="outline" onClick={handleScanUnauthorised} className="h-7 text-xs text-rose-700 border-rose-200 hover:bg-rose-50">
              <AlertTriangle className="h-3 w-3 mr-1" /> Scan Unauthorised Absence (&gt;3 Days)
            </Button>
          </div>
        )}
      </Card>

      {loading ? (
        <Card className="p-8 flex items-center justify-center text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin mr-2" /> Loading dashboard...
        </Card>
      ) : (
        <>
          {/* 13 KPIs Grid */}
          <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-2.5">
            {[
              { label: 'Present', val: kpis.present || 0, cls: 'text-emerald-700' },
              { label: 'Absent', val: kpis.absent || 0, cls: 'text-rose-700' },
              { label: 'On Leave', val: kpis.on_leave || 0, cls: 'text-teal-700' },
              { label: 'Remote / WFH', val: kpis.working_remotely || 0, cls: 'text-sky-700' },
              { label: 'Late Arrivals', val: kpis.late_arrivals || 0, cls: 'text-amber-700' },
              { label: 'Half-Day / Missed Out', val: `${kpis.half_day || 0} / ${kpis.incomplete_missed_checkout || 0}`, cls: 'text-orange-700' },
              { label: 'Pending Overtime', val: kpis.overtime_pending || 0, cls: 'text-indigo-700' },
              { label: 'Approved Overtime', val: `${kpis.approved_overtime_hours || 0}h (${kpis.approved_overtime_count || 0})`, cls: 'text-indigo-800' },
              { label: 'Pending WFH', val: kpis.pending_wfh || 0, cls: 'text-cyan-700' },
              { label: 'Approved WFH Days', val: kpis.approved_wfh_days || 0, cls: 'text-cyan-800' },
              { label: 'Exceeding Late Limit', val: kpis.exceeding_late_limits || 0, cls: 'text-rose-800' },
              { label: 'Unauthorised Alerts', val: kpis.unauthorised_absence_alerts || 0, cls: 'text-rose-900' },
            ].map((k) => (
              <Card key={k.label} className="p-3 bg-white border-slate-200">
                <p className="text-[10px] font-semibold uppercase text-slate-500">{k.label}</p>
                <p className={`text-lg font-bold mt-0.5 tabular-nums ${k.cls}`}>{k.val}</p>
              </Card>
            ))}
          </div>

          {/* ── OVERVIEW: WEEKLY SUMMARIES + FILTERED LOGS ── */}
          {section === 'overview' && (
            <div className="space-y-4">
              <Card className="p-4 bg-white border-slate-200">
                <h3 className="text-sm font-bold text-slate-900 mb-2">
                  Weekly Working-Hour Summaries ({dash?.date_range?.week_start} – {dash?.date_range?.week_end}, Standard 48h/week)
                </h3>
                <div className="overflow-x-auto max-h-[300px]">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b text-left text-slate-500 uppercase text-[10px]">
                        <th className="py-2 pr-2">Employee</th>
                        <th className="py-2 pr-2">Dept / Designation</th>
                        <th className="py-2 pr-2">Worked</th>
                        <th className="py-2 pr-2">Remaining (48h)</th>
                        <th className="py-2 pr-2">Weekly OT</th>
                        <th className="py-2">Approved OT</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(dash?.weekly_summaries || []).map((w) => (
                        <tr key={w.user_id} className="border-b border-slate-100">
                          <td className="py-1.5 pr-2 font-semibold text-slate-800">{w.name}</td>
                          <td className="py-1.5 pr-2 text-slate-500">{w.department} · {w.designation || '—'}</td>
                          <td className="py-1.5 pr-2 font-mono">{w.worked_str}</td>
                          <td className="py-1.5 pr-2 font-mono text-slate-600">{w.remaining_str}</td>
                          <td className="py-1.5 pr-2 font-mono text-indigo-700">{w.weekly_overtime_str}</td>
                          <td className="py-1.5 font-mono text-emerald-700">{w.approved_overtime_str}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>

              <Card className="p-4 bg-white border-slate-200">
                <h3 className="text-sm font-bold text-slate-900 mb-2">Attendance Records ({(dash?.records || []).length})</h3>
                <div className="overflow-x-auto max-h-[360px]">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b text-left text-slate-500 uppercase text-[10px]">
                        <th className="py-2 pr-2">Date</th>
                        <th className="py-2 pr-2">Employee</th>
                        <th className="py-2 pr-2">Dept / Designation / Manager</th>
                        <th className="py-2 pr-2">In / Out</th>
                        <th className="py-2 pr-2">Net Work (Meal Excl.)</th>
                        <th className="py-2 pr-2">Approved OT</th>
                        <th className="py-2">Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(dash?.records || []).map((r) => (
                        <tr key={r.id || `${r.user_id}-${r.date}`} className="border-b border-slate-100">
                          <td className="py-1.5 pr-2 font-mono">{r.date}</td>
                          <td className="py-1.5 pr-2 font-semibold">{r.employee_name}</td>
                          <td className="py-1.5 pr-2 text-slate-500">{r.department} · {r.designation || '—'} · {r.manager_name}</td>
                          <td className="py-1.5 pr-2 font-mono">{r.punch_in || '—'} / {r.punch_out || '—'}</td>
                          <td className="py-1.5 pr-2 font-mono">
                            {r.work_hours_str} {r.meal_break_minutes > 0 ? <span className="text-[10px] text-slate-400">(-{r.meal_break_minutes}m)</span> : null}
                          </td>
                          <td className="py-1.5 pr-2 font-mono text-indigo-700">
                            {r.approved_overtime_minutes > 0 ? `${Math.floor(r.approved_overtime_minutes / 60)}h ${r.approved_overtime_minutes % 60}m` : '—'}
                          </td>
                          <td className="py-1.5">
                            <Badge variant="outline" className="text-[10px] uppercase">{r.status}</Badge>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            </div>
          )}

          {/* ── APPROVALS INBOX ── */}
          {section === 'approvals' && (
            <div className="space-y-4">
              {/* Overtime Inbox */}
              <Card className="p-4 bg-white border-slate-200">
                <h3 className="text-sm font-bold text-slate-900 mb-2">Overtime Approval Queue ({otInbox.length})</h3>
                {otInbox.length === 0 ? <p className="text-xs text-slate-500">No overtime requests.</p> : (
                  <div className="space-y-2">
                    {otInbox.map((r) => (
                      <div key={r.id} className="p-3 rounded-lg border border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div>
                          <p className="font-bold text-slate-900">{r.user_name} ({r.department || 'General'}) · <span className="font-mono">{r.date}</span></p>
                          <p className="text-slate-600">{r.expected_hours}h · {r.compensation_type === 'comp_off' ? 'Compensatory Time Off' : '2x Normal Wage Rate'} · Consent: ✓</p>
                          <p className="text-slate-500 italic">{r.reason}</p>
                        </div>
                        <div className="flex items-center gap-2">
                          <Badge variant="outline" className="uppercase text-[10px]">{r.status}</Badge>
                          {r.status === 'pending' && (
                            <>
                              <Button size="sm" className="h-7 text-xs bg-emerald-600 hover:bg-emerald-700" onClick={() => handleDecide('overtime', r.id, 'approved')}>
                                <Check className="h-3 w-3 mr-1" /> Approve
                              </Button>
                              <Button size="sm" variant="outline" className="h-7 text-xs text-rose-700 border-rose-300" onClick={() => handleDecide('overtime', r.id, 'rejected')}>
                                <X className="h-3 w-3 mr-1" /> Reject
                              </Button>
                            </>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>

              {/* WFH Inbox */}
              <Card className="p-4 bg-white border-slate-200">
                <h3 className="text-sm font-bold text-slate-900 mb-2">Work From Home (WFH) Approval Queue ({wfhInbox.length})</h3>
                {wfhInbox.length === 0 ? <p className="text-xs text-slate-500">No WFH requests.</p> : (
                  <div className="space-y-2">
                    {wfhInbox.map((r) => (
                      <div key={r.id} className="p-3 rounded-lg border border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div>
                          <div className="flex items-center gap-2">
                            <p className="font-bold text-slate-900">{r.user_name} ({r.department || 'General'})</p>
                            <Badge className={r.wfh_type === 'emergency' ? 'bg-amber-100 text-amber-900 text-[10px]' : 'bg-teal-100 text-teal-900 text-[10px]'}>
                              {r.wfh_type === 'emergency' ? '🚨 Same-Day Emergency' : 'Regular WFH'}
                            </Badge>
                          </div>
                          <p className="text-slate-600 font-mono">{r.from_date}{r.to_date !== r.from_date ? ` → ${r.to_date}` : ''} ({r.total_days} day)</p>
                          <p className="text-slate-500 italic">{r.reason}</p>
                        </div>
                        <div className="flex items-center gap-2">
                          <Badge variant="outline" className="uppercase text-[10px]">{r.status}</Badge>
                          {r.status === 'pending' && (
                            <>
                              <Button size="sm" className="h-7 text-xs bg-emerald-600 hover:bg-emerald-700" onClick={() => handleDecide('wfh', r.id, 'approved')}>
                                <Check className="h-3 w-3 mr-1" /> Approve
                              </Button>
                              <Button size="sm" variant="outline" className="h-7 text-xs text-rose-700 border-rose-300" onClick={() => handleDecide('wfh', r.id, 'rejected')}>
                                <X className="h-3 w-3 mr-1" /> Reject
                              </Button>
                            </>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>

              {/* Flexi-Time Inbox */}
              <Card className="p-4 bg-white border-slate-200">
                <h3 className="text-sm font-bold text-slate-900 mb-2">Flexi-Time Approval Queue ({flexiInbox.length})</h3>
                {flexiInbox.length === 0 ? <p className="text-xs text-slate-500">No flexi-time requests.</p> : (
                  <div className="space-y-2">
                    {flexiInbox.map((r) => (
                      <div key={r.id} className="p-3 rounded-lg border border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div>
                          <p className="font-bold text-slate-900">{r.user_name} ({r.department || 'General'})</p>
                          <p className="text-slate-600 font-mono">{r.requested_start_time} – {r.calculated_end_time} ({r.effective_from} → {r.effective_to})</p>
                          <p className="text-slate-500">Core covered: {r.core_hours_covered ? '✓' : '✗'} · Team coverage: {r.team_coverage_snapshot?.standard_coverage_pct}% · {r.reason}</p>
                        </div>
                        <div className="flex items-center gap-2">
                          <Badge variant="outline" className="uppercase text-[10px]">{r.status}</Badge>
                          {r.status === 'pending' && (
                            <>
                              <Button size="sm" className="h-7 text-xs bg-emerald-600 hover:bg-emerald-700" onClick={() => handleDecide('flexi-time', r.id, 'approved')}>
                                <Check className="h-3 w-3 mr-1" /> Approve
                              </Button>
                              <Button size="sm" variant="outline" className="h-7 text-xs text-rose-700 border-rose-300" onClick={() => handleDecide('flexi-time', r.id, 'rejected')}>
                                <X className="h-3 w-3 mr-1" /> Reject
                              </Button>
                            </>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
            </div>
          )}

          {/* ── UNAUTHORISED ABSENCE ALERTS ── */}
          {section === 'unauthorised' && isHrHeadOrAdmin && (
            <Card className="p-4 bg-white border-slate-200 space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Unauthorised Absence Alerts (&gt;3 Consecutive Working Days)</h3>
                  <p className="text-xs text-slate-500">
                    HR must attempt contacting both the employee and their emergency contact before classifying any case as misconduct.
                  </p>
                </div>
              </div>
              {unauthAlerts.length === 0 ? (
                <p className="text-xs text-slate-500 py-6 text-center">No unauthorised absence alerts found.</p>
              ) : (
                <div className="space-y-3">
                  {unauthAlerts.map((a) => (
                    <div key={a.id} className="p-3.5 rounded-xl border border-rose-200 bg-rose-50/30 space-y-2 text-xs">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <p className="font-bold text-slate-900 text-sm">
                            {a.user_name} ({a.department || 'General'}) — {a.consecutive_working_days} consecutive working days
                          </p>
                          <p className="font-mono text-slate-600">{a.streak_start_date} to {a.streak_end_date}</p>
                        </div>
                        <div className="flex items-center gap-2">
                          <Badge className={a.misconduct_classified ? 'bg-rose-600 text-white' : 'bg-amber-100 text-amber-900'}>
                            {a.status}
                          </Badge>
                          <Button size="sm" variant="outline" className="h-7 text-xs bg-white" onClick={() => setContactModal(a)}>
                            <PhoneCall className="h-3 w-3 mr-1" /> Log Contact Attempt
                          </Button>
                          <Button size="sm" className="h-7 text-xs bg-slate-800 hover:bg-slate-900" onClick={() => setReviewModal(a)}>
                            HR Review
                          </Button>
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-2 text-[11px]">
                        <Badge variant="outline" className={a.employee_contact_attempted ? 'bg-emerald-50 text-emerald-800 border-emerald-300' : 'bg-white text-slate-500'}>
                          Employee Contacted: {a.employee_contact_attempted ? 'Yes ✓' : 'Pending'}
                        </Badge>
                        <Badge variant="outline" className={a.emergency_contact_attempted ? 'bg-emerald-50 text-emerald-800 border-emerald-300' : 'bg-white text-slate-500'}>
                          Emergency Contacted: {a.emergency_contact_attempted ? 'Yes ✓' : 'Pending'}
                        </Badge>
                      </div>
                      {(a.contact_attempts || []).length > 0 && (
                        <div className="bg-white p-2 rounded border border-slate-200 space-y-1">
                          {a.contact_attempts.map((ca) => (
                            <p key={ca.id} className="text-[11px] text-slate-700">
                              <strong className="uppercase">{ca.target.replace('_', ' ')}</strong> ({ca.attempt_date} via {ca.method} · {ca.outcome}): {ca.notes} — <em>{ca.logged_by_name}</em>
                            </p>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </Card>
          )}

          {/* ── MONTHLY LATE-ARRIVAL REPORT ── */}
          {section === 'late_report' && isHrHeadOrAdmin && (
            <Card className="p-4 bg-white border-slate-200 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Monthly Late-Arrival &amp; Leave Adjustment Report ({lateReport?.year_month})</h3>
                  <p className="text-xs text-slate-500">
                    Total CL Deducted: <strong>{lateReport?.summary?.total_cl_days_deducted || 0}d</strong> · Total Unpaid LWP: <strong>{lateReport?.summary?.total_unpaid_days_marked || 0}d</strong> · Monetary Fines: <strong>₹0</strong>
                  </p>
                </div>
              </div>
              {(lateReport?.records || []).length === 0 ? (
                <p className="text-xs text-slate-500 py-6 text-center">No late arrivals or grace usage recorded this month.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b text-left text-slate-500 uppercase text-[10px]">
                        <th className="py-2 pr-2">Employee</th>
                        <th className="py-2 pr-2">Dept</th>
                        <th className="py-2 pr-2">Grace Used</th>
                        <th className="py-2 pr-2">Late Arrivals</th>
                        <th className="py-2 pr-2">CL Deducted</th>
                        <th className="py-2 pr-2">Unpaid LWP</th>
                        <th className="py-2">Monetary Fine</th>
                      </tr>
                    </thead>
                    <tbody>
                      {lateReport.records.map((r) => (
                        <tr key={r.user_id} className="border-b border-slate-100">
                          <td className="py-2 pr-2 font-semibold">{r.name} {r.exceeds_limit && <Badge className="ml-1 bg-rose-100 text-rose-800 text-[9px]">Exceeds Limit</Badge>}</td>
                          <td className="py-2 pr-2 text-slate-500">{r.department}</td>
                          <td className="py-2 pr-2 font-mono">{r.grace_used} / {r.grace_limit}</td>
                          <td className="py-2 pr-2 font-mono font-bold text-amber-800">{r.late_arrivals_count}</td>
                          <td className="py-2 pr-2 font-mono">{r.cl_days_deducted}d</td>
                          <td className="py-2 pr-2 font-mono text-rose-700">{r.unpaid_days_marked}d</td>
                          <td className="py-2 font-mono text-emerald-700">₹0</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          )}
        </>
      )}

      {/* Contact Attempt Modal */}
      {contactModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setContactModal(null)}>
          <Card className="max-w-md w-full p-5 bg-white space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-sm font-bold text-slate-900">Log Contact Attempt — {contactModal.user_name}</h3>
            <form onSubmit={handleLogContact} className="space-y-2.5 text-xs">
              <div>
                <label className="font-semibold">Target</label>
                <select value={contactTarget} onChange={(e) => setContactTarget(e.target.value)} className="w-full mt-1 px-2 py-1.5 border rounded">
                  <option value="employee">Employee</option>
                  <option value="emergency_contact">Emergency Contact</option>
                </select>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="font-semibold">Method</label>
                  <select value={contactMethod} onChange={(e) => setContactMethod(e.target.value)} className="w-full mt-1 px-2 py-1.5 border rounded">
                    <option value="phone">Phone</option>
                    <option value="whatsapp">WhatsApp</option>
                    <option value="email">Email</option>
                    <option value="in_person">In Person</option>
                  </select>
                </div>
                <div>
                  <label className="font-semibold">Outcome</label>
                  <select value={contactOutcome} onChange={(e) => setContactOutcome(e.target.value)} className="w-full mt-1 px-2 py-1.5 border rounded">
                    <option value="no_answer">No Answer</option>
                    <option value="reached">Reached</option>
                    <option value="switched_off">Switched Off</option>
                    <option value="callback_promised">Callback Promised</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="font-semibold">Notes</label>
                <textarea value={contactNotes} onChange={(e) => setContactNotes(e.target.value)} rows={3} minLength={3} required className="w-full mt-1 px-2 py-1.5 border rounded" />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="outline" size="sm" onClick={() => setContactModal(null)}>Cancel</Button>
                <Button type="submit" size="sm" className="bg-teal-600 hover:bg-teal-700">Save Contact Attempt</Button>
              </div>
            </form>
          </Card>
        </div>
      )}

      {/* HR Review Modal */}
      {reviewModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={() => setReviewModal(null)}>
          <Card className="max-w-md w-full p-5 bg-white space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-sm font-bold text-slate-900">HR Review — {reviewModal.user_name}</h3>
            <form onSubmit={handleReviewSubmit} className="space-y-2.5 text-xs">
              <div>
                <label className="font-semibold">Classification / Outcome</label>
                <select value={reviewStatus} onChange={(e) => setReviewStatus(e.target.value)} className="w-full mt-1 px-2 py-1.5 border rounded">
                  <option value="contacted_resolved">Contacted &amp; Resolved</option>
                  <option value="leave_regularized">Leave Regularized</option>
                  <option value="escalated_for_review">Escalated for Review</option>
                  <option value="misconduct_confirmed">Misconduct Confirmed (Requires Both Contact Attempts)</option>
                </select>
              </div>
              <div>
                <label className="font-semibold">HR Review Notes</label>
                <textarea value={reviewNotes} onChange={(e) => setReviewNotes(e.target.value)} rows={3} minLength={5} required className="w-full mt-1 px-2 py-1.5 border rounded" />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="outline" size="sm" onClick={() => setReviewModal(null)}>Cancel</Button>
                <Button type="submit" size="sm" className="bg-slate-800 hover:bg-slate-900">Submit Review</Button>
              </div>
            </form>
          </Card>
        </div>
      )}
    </div>
  );
}
