import React, { useState, useEffect, useCallback } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from '@/components/ui/dialog';
import {
  ArrowRightLeft,
  Download,
  Upload,
  Plus,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  ShieldCheck,
  ShieldAlert,
  FileArchive,
  Clock,
  Lock,
  Eye,
  ListChecks,
  Search
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const WAVES = ['all', 'Wave 0', 'Wave 1', 'Wave 2', 'Wave 3', 'Wave 4'];

export default function MailboxMigrationRegister({ cases = [] }) {
  const [subView, setSubView] = useState('register'); // register | leftover
  const [records, setRecords] = useState([]);
  const [summary, setSummary] = useState({});
  const [leftoverSenders, setLeftoverSenders] = useState([]);
  const [loading, setLoading] = useState(false);

  const [waveFilter, setWaveFilter] = useState('all');
  const [ownershipFilter, setOwnershipFilter] = useState('all');
  const [searchQuery, setSearchQuery] = useState('');

  // Modals
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [addForm, setAddForm] = useState({
    case_id: '',
    legacy_address: '',
    account_ownership: 'leamss_created',
    wave: 'Wave 2',
    notes: '',
  });
  const [submitting, setSubmitting] = useState(false);

  // Portal registrations modal
  const [regModalOpen, setRegModalOpen] = useState(false);
  const [selectedMig, setSelectedMig] = useState(null);
  const [caseDocsForProof, setCaseDocsForProof] = useState([]);

  // MBOX import modal
  const [mboxModalOpen, setMboxModalOpen] = useState(false);
  const [mboxTargetMig, setMboxTargetMig] = useState(null);
  const [mboxFile, setMboxFile] = useState(null);
  const [mboxUploading, setMboxUploading] = useState(false);
  const [mboxResult, setMboxResult] = useState(null);

  // Retire modal
  const [retireModalOpen, setRetireModalOpen] = useState(false);
  const [retireTargetMig, setRetireTargetMig] = useState(null);
  const [retiring, setRetiring] = useState(false);

  const getHeaders = () => ({
    headers: { Authorization: `Bearer ${localStorage.getItem('token')}` },
  });

  const loadRegister = useCallback(async () => {
    setLoading(true);
    try {
      const params = {};
      if (waveFilter !== 'all') params.wave = waveFilter;
      if (ownershipFilter !== 'all') params.ownership = ownershipFilter;
      if (searchQuery.trim()) params.search = searchQuery.trim();

      const [regRes, leftRes] = await Promise.all([
        axios.get(`${API}/mailbox-migration/register`, { ...getHeaders(), params }),
        axios.get(`${API}/mailbox-migration/leftover-watch`, getHeaders()).catch(() => ({ data: { leftover_senders: [] } })),
      ]);
      setRecords(regRes.data?.records || []);
      setSummary(regRes.data?.summary || {});
      setLeftoverSenders(leftRes.data?.leftover_senders || []);
    } catch (err) {
      toast.error(err.response?.data?.detail || 'Failed to load Mailbox Migration Register');
    } finally {
      setLoading(false);
    }
  }, [waveFilter, ownershipFilter, searchQuery]);

  useEffect(() => {
    loadRegister();
  }, [loadRegister]);

  const handleAddRecord = async (e) => {
    e.preventDefault();
    if (!addForm.case_id || !addForm.legacy_address.trim()) {
      toast.error('Please select a case and enter the legacy address');
      return;
    }
    setSubmitting(true);
    try {
      await axios.post(`${API}/mailbox-migration/initialize`, addForm, getHeaders());
      toast.success(
        addForm.account_ownership === 'client_personal'
          ? 'Client personal email recorded (excluded from migration & forwarding).'
          : 'Legacy email registered and linked to case portal mailbox!'
      );
      setAddModalOpen(false);
      setAddForm({ case_id: '', legacy_address: '', account_ownership: 'leamss_created', wave: 'Wave 2', notes: '' });
      loadRegister();
    } catch (err) {
      toast.error(err.response?.data?.detail?.message || err.response?.data?.detail || 'Failed to add legacy email');
    } finally {
      setSubmitting(false);
    }
  };

  const handleExportCsv = async () => {
    try {
      const res = await axios.get(`${API}/mailbox-migration/export`, {
        ...getHeaders(),
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const a = document.createElement('a');
      a.href = url;
      a.download = 'mailbox_migration_register.csv';
      a.click();
      window.URL.revokeObjectURL(url);
      toast.success('Mailbox Migration Register CSV exported!');
    } catch (err) {
      toast.error('Failed to export CSV');
    }
  };

  const handleImportCsvFile = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    try {
      const res = await axios.post(`${API}/mailbox-migration/import-csv`, fd, {
        headers: {
          Authorization: `Bearer ${localStorage.getItem('token')}`,
          'Content-Type': 'multipart/form-data',
        },
      });
      toast.success(`CSV imported: ${res.data?.created_count || 0} created, ${res.data?.skipped_count || 0} skipped`);
      loadRegister();
    } catch (err) {
      toast.error(err.response?.data?.detail || 'CSV import failed');
    } finally {
      e.target.value = '';
    }
  };

  const openRegistrationsModal = async (rec) => {
    setSelectedMig(rec);
    setRegModalOpen(true);
    try {
      const res = await axios.get(`${API}/documents/case/${rec.case_id}`, getHeaders());
      setCaseDocsForProof(Array.isArray(res.data) ? res.data : (res.data?.documents || []));
    } catch {
      setCaseDocsForProof([]);
    }
  };

  const handleUpdateRegistration = async (portal, status, evidenceDocId = undefined) => {
    if (!selectedMig) return;
    try {
      const payload = { status };
      if (evidenceDocId !== undefined) payload.evidence_doc_id = evidenceDocId || null;
      const res = await axios.put(
        `${API}/mailbox-migration/${selectedMig.id}/registrations/${encodeURIComponent(portal)}`,
        payload,
        getHeaders()
      );
      setSelectedMig(res.data?.record);
      toast.success(`${portal} marked as ${status}`);
      loadRegister();
    } catch (err) {
      toast.error(err.response?.data?.detail?.message || err.response?.data?.detail || 'Update failed');
    }
  };

  const handleVerifyForwarding = async (rec) => {
    try {
      await axios.post(`${API}/mailbox-migration/${rec.id}/verify-forwarding`, {}, getHeaders());
      toast.success(`Forwarding verified for ${rec.legacy_address}`);
      loadRegister();
    } catch (err) {
      toast.error(err.response?.data?.detail?.message || err.response?.data?.detail || 'Verification failed');
    }
  };

  const handleUploadMbox = async (e) => {
    e.preventDefault();
    if (!mboxTargetMig || !mboxFile) {
      toast.error('Please choose a Google Takeout .mbox file');
      return;
    }
    setMboxUploading(true);
    setMboxResult(null);
    try {
      const fd = new FormData();
      fd.append('file', mboxFile);
      const res = await axios.post(`${API}/mailbox-migration/${mboxTargetMig.id}/import-mbox`, fd, {
        headers: {
          Authorization: `Bearer ${localStorage.getItem('token')}`,
          'Content-Type': 'multipart/form-data',
        },
      });
      setMboxResult(res.data?.job);
      toast.success(`MBOX imported: ${res.data?.job?.imported_count || 0} emails filed (${res.data?.job?.duplicate_count || 0} duplicates skipped)`);
      loadRegister();
    } catch (err) {
      toast.error(err.response?.data?.detail?.message || err.response?.data?.detail || 'MBOX import failed');
    } finally {
      setMboxUploading(false);
    }
  };

  const handleExecuteRetire = async () => {
    if (!retireTargetMig) return;
    setRetiring(true);
    try {
      await axios.post(`${API}/mailbox-migration/${retireTargetMig.id}/retire`, {}, getHeaders());
      toast.success('Legacy account safely retired! Vault password rotated, forwarding kept ON, 12-month keepalive task created.');
      setRetireModalOpen(false);
      setRetireTargetMig(null);
      loadRegister();
    } catch (err) {
      toast.error(err.response?.data?.detail?.message || err.response?.data?.detail || 'Retire blocked');
    } finally {
      setRetiring(false);
    }
  };

  return (
    <div className="space-y-4" data-testid="mailbox-migration-register">
      {/* KPI Strip */}
      <div className="grid grid-cols-2 md:grid-cols-6 gap-2.5">
        <Card className="p-3">
          <p className="text-[10px] text-slate-500">LEAMSS Accounts</p>
          <p className="text-lg font-bold text-slate-900">{summary.leamss_created || 0}</p>
        </Card>
        <Card className="p-3">
          <p className="text-[10px] text-slate-500">Personal (Excluded)</p>
          <p className="text-lg font-bold text-slate-500">{summary.client_personal_excluded || 0}</p>
        </Card>
        <Card className="p-3">
          <p className="text-[10px] text-slate-500">Forwarding Verified</p>
          <p className="text-lg font-bold text-emerald-700">{summary.forwarding_verified || 0}</p>
        </Card>
        <Card className="p-3">
          <p className="text-[10px] text-slate-500">History Imported</p>
          <p className="text-lg font-bold text-blue-700">{summary.history_imported || 0}</p>
        </Card>
        <Card className="p-3">
          <p className="text-[10px] text-slate-500">Retire Ready (90d)</p>
          <p className="text-lg font-bold text-amber-700">{summary.retire_ready || 0}</p>
        </Card>
        <Card className="p-3">
          <p className="text-[10px] text-slate-500">Safely Retired</p>
          <p className="text-lg font-bold text-teal-700">{summary.retired || 0}</p>
        </Card>
      </div>

      {/* Controls & Sub-View Toggle */}
      <Card className="p-4">
        <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-3 mb-4 pb-3 border-b border-slate-200">
          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant={subView === 'register' ? 'default' : 'outline'}
              className={`h-8 text-xs ${subView === 'register' ? 'bg-[#1F4D44] text-white' : ''}`}
              onClick={() => setSubView('register')}
            >
              <ArrowRightLeft className="h-3.5 w-3.5 mr-1.5" /> Migration Register ({records.length})
            </Button>
            <Button
              size="sm"
              variant={subView === 'leftover' ? 'default' : 'outline'}
              className={`h-8 text-xs ${subView === 'leftover' ? 'bg-amber-700 text-white hover:bg-amber-800' : ''}`}
              onClick={() => setSubView('leftover')}
            >
              <Eye className="h-3.5 w-3.5 mr-1.5" /> Leftover-Mail Watch ({leftoverSenders.length})
            </Button>
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            <Button size="sm" className="h-8 text-xs bg-[#1F4D44] hover:bg-[#163832] text-white" onClick={() => setAddModalOpen(true)}>
              <Plus className="h-3.5 w-3.5 mr-1" /> Record Legacy Email
            </Button>
            <Button size="sm" variant="outline" className="h-8 text-xs" onClick={handleExportCsv}>
              <Download className="h-3.5 w-3.5 mr-1" /> Export Tracker CSV
            </Button>
            <label className="inline-flex items-center gap-1 h-8 px-3 rounded-md border border-slate-200 bg-white hover:bg-slate-50 text-xs font-medium cursor-pointer">
              <Upload className="h-3.5 w-3.5" /> Import CSV
              <input type="file" accept=".csv" className="hidden" onChange={handleImportCsvFile} />
            </label>
            <Button size="sm" variant="outline" className="h-8 text-xs px-2" onClick={loadRegister}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            </Button>
          </div>
        </div>

        {/* SUB-VIEW 1: MIGRATION REGISTER TABLE */}
        {subView === 'register' && (
          <>
            <div className="flex flex-wrap items-center gap-2 mb-3">
              <div className="relative flex-1 min-w-[200px]">
                <Input
                  placeholder="Search legacy address, new address, client, or case..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="h-8 text-xs pl-7"
                />
                <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2 top-2.5" />
              </div>
              <Select value={waveFilter} onValueChange={setWaveFilter}>
                <SelectTrigger className="w-28 h-8 text-xs"><SelectValue placeholder="Wave" /></SelectTrigger>
                <SelectContent>
                  {WAVES.map((w) => (
                    <SelectItem key={w} value={w} className="text-xs">{w === 'all' ? 'All Waves' : w}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select value={ownershipFilter} onValueChange={setOwnershipFilter}>
                <SelectTrigger className="w-40 h-8 text-xs"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="all" className="text-xs">All Ownership</SelectItem>
                  <SelectItem value="leamss_created" className="text-xs">LEAMSS-Created Only</SelectItem>
                  <SelectItem value="client_personal" className="text-xs">Client Personal (Excluded)</SelectItem>
                </SelectContent>
              </Select>
            </div>

            {records.length === 0 ? (
              <div className="text-center py-10 bg-slate-50 rounded border border-dashed text-xs text-slate-500">
                No legacy client email accounts in the Mailbox Migration Register yet. Click <strong>Record Legacy Email</strong> or <strong>Import CSV</strong> to begin.
              </div>
            ) : (
              <div className="overflow-x-auto rounded border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-[11px] text-slate-600">
                    <tr>
                      <th className="p-2.5">Case &amp; Client</th>
                      <th className="p-2.5">Legacy → Portal Address</th>
                      <th className="p-2.5">Wave</th>
                      <th className="p-2.5">Forwarding &amp; Test</th>
                      <th className="p-2.5">MBOX History</th>
                      <th className="p-2.5">Portals Changed</th>
                      <th className="p-2.5">Last Old Mail</th>
                      <th className="p-2.5">Retire Status</th>
                      <th className="p-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {records.map((rec) => {
                      const isPersonal = rec.account_ownership === 'client_personal';
                      const regs = rec.registrations || [];
                      const doneRegs = regs.filter((r) => ['updated', 'verified', 'not_applicable'].includes(r.status)).length;
                      return (
                        <tr key={rec.id} className={isPersonal ? 'bg-slate-50/70' : 'hover:bg-slate-50'}>
                          <td className="p-2.5">
                            <div className="font-mono font-bold text-slate-900 text-[11px]">{rec.case_number}</div>
                            <div className="text-[11px] text-slate-600">{rec.client_name}</div>
                          </td>
                          <td className="p-2.5">
                            <div className="font-mono text-[11px] text-slate-800">{rec.legacy_address}</div>
                            {isPersonal ? (
                              <Badge variant="outline" className="text-[10px] border-slate-400 text-slate-600 mt-0.5">
                                Client Personal — Never Migrate / Forward
                              </Badge>
                            ) : (
                              <div className="font-mono text-[11px] text-emerald-700 font-semibold">→ {rec.new_address}</div>
                            )}
                          </td>
                          <td className="p-2.5">
                            <Badge variant="outline" className="text-[10px]">{rec.wave}</Badge>
                          </td>
                          <td className="p-2.5">
                            <Badge className={`text-[10px] capitalize ${
                              rec.forwarding_status === 'verified' ? 'bg-emerald-100 text-emerald-800' :
                              rec.forwarding_status === 'confirmation_received' ? 'bg-amber-100 text-amber-800' :
                              'bg-slate-100 text-slate-600'
                            }`}>
                              {rec.forwarding_status?.replace('_', ' ')}
                            </Badge>
                            {!isPersonal && (
                              <div className="text-[10px] text-slate-500 mt-0.5">
                                Test: <strong>{rec.test_received ? 'Received' : 'Pending'}</strong>
                              </div>
                            )}
                          </td>
                          <td className="p-2.5">
                            <Badge variant="outline" className={`text-[10px] capitalize ${
                              rec.history_import_status === 'completed' ? 'border-emerald-300 text-emerald-700 bg-emerald-50' :
                              'text-slate-600'
                            }`}>
                              {rec.history_import_status?.replace('_', ' ')}
                            </Badge>
                            {rec.imported_emails_count > 0 && (
                              <div className="text-[10px] text-slate-500 mt-0.5">{rec.imported_emails_count} emails</div>
                            )}
                          </td>
                          <td className="p-2.5">
                            {isPersonal ? (
                              <span className="text-slate-400">—</span>
                            ) : (
                              <span className={`font-bold ${doneRegs === regs.length && regs.length > 0 ? 'text-emerald-700' : 'text-amber-700'}`}>
                                {doneRegs} / {regs.length}
                              </span>
                            )}
                          </td>
                          <td className="p-2.5 text-[11px] text-slate-600">
                            {rec.last_mail_via_old_address ? new Date(rec.last_mail_via_old_address).toLocaleDateString() : 'None'}
                          </td>
                          <td className="p-2.5">
                            <Badge className={`text-[10px] capitalize ${
                              rec.retire_status === 'retired' ? 'bg-teal-100 text-teal-800' :
                              rec.retire_status === 'retire_ready_90d' ? 'bg-emerald-100 text-emerald-800' :
                              rec.retire_status === 'personal_excluded' ? 'bg-slate-200 text-slate-700' :
                              'bg-amber-50 text-amber-800 border border-amber-200'
                            }`}>
                              {rec.retire_status?.replace(/_/g, ' ')}
                            </Badge>
                          </td>
                          <td className="p-2.5 text-right">
                            {isPersonal ? (
                              <span className="text-[10px] text-slate-400 italic">Excluded</span>
                            ) : (
                              <div className="flex items-center justify-end gap-1 flex-wrap">
                                <Button size="sm" variant="outline" className="h-7 text-[10px] px-2" onClick={() => openRegistrationsModal(rec)}>
                                  <ListChecks className="h-3 w-3 mr-1" /> Portals
                                </Button>
                                <Button size="sm" variant="outline" className="h-7 text-[10px] px-2" onClick={() => { setMboxTargetMig(rec); setMboxFile(null); setMboxResult(null); setMboxModalOpen(true); }}>
                                  <FileArchive className="h-3 w-3 mr-1" /> MBOX
                                </Button>
                                {rec.forwarding_status !== 'verified' && (
                                  <Button size="sm" variant="outline" className="h-7 text-[10px] px-2 text-emerald-700 border-emerald-300" onClick={() => handleVerifyForwarding(rec)}>
                                    Verify Fwd
                                  </Button>
                                )}
                                {rec.retire_status !== 'retired' && (
                                  <Button
                                    size="sm"
                                    className={`h-7 text-[10px] px-2 ${rec.retire_eligibility?.eligible ? 'bg-teal-700 hover:bg-teal-800 text-white' : 'bg-slate-200 text-slate-600 hover:bg-slate-300'}`}
                                    onClick={() => { setRetireTargetMig(rec); setRetireModalOpen(true); }}
                                  >
                                    <Lock className="h-3 w-3 mr-1" /> Retire
                                  </Button>
                                )}
                              </div>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}

        {/* SUB-VIEW 2: LEFTOVER-MAIL WATCH */}
        {subView === 'leftover' && (
          <div className="space-y-3">
            <div className="p-3 bg-amber-50 border border-amber-200 rounded-lg text-xs text-amber-900">
              <strong>Leftover-Mail Watch:</strong> Shows external senders still writing to old LEAMSS-created Gmail addresses so the team can update those portal registrations.
            </div>
            {leftoverSenders.length === 0 ? (
              <div className="text-center py-8 bg-emerald-50/40 rounded border border-dashed text-xs text-emerald-800">
                No leftover mail detected via old addresses!
              </div>
            ) : (
              <div className="divide-y divide-slate-100 rounded border border-slate-200">
                {leftoverSenders.map((item, idx) => (
                  <div key={`${item.legacy_address}-${item.sender}-${idx}`} className="p-3 flex flex-col md:flex-row md:items-center justify-between gap-2 text-xs">
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Badge variant="outline" className="font-mono text-[10px]">{item.case_number}</Badge>
                        <span className="font-semibold text-slate-900">{item.sender}</span>
                        <Badge className="bg-amber-100 text-amber-900 text-[10px]">{item.email_count} email(s)</Badge>
                      </div>
                      <p className="text-[11px] text-slate-600">
                        Still writing to old address: <code className="font-bold text-rose-700">{item.legacy_address}</code>
                        {item.pending_portals?.length > 0 && (
                          <span> &bull; Pending portals: <strong>{item.pending_portals.join(', ')}</strong></span>
                        )}
                      </p>
                    </div>
                    <span className="text-[11px] text-slate-500">
                      Last seen: {item.last_received_at ? new Date(item.last_received_at).toLocaleString() : '—'}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </Card>

      {/* MODAL: RECORD LEGACY EMAIL */}
      <Dialog open={addModalOpen} onOpenChange={setAddModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm">Record Legacy Client Email in Migration Register</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleAddRecord} className="space-y-3 text-xs mt-2">
            <div>
              <Label className="text-xs">Case</Label>
              <Select value={addForm.case_id} onValueChange={(v) => setAddForm((p) => ({ ...p, case_id: v }))}>
                <SelectTrigger className="mt-1 text-xs"><SelectValue placeholder="Select case..." /></SelectTrigger>
                <SelectContent>
                  {cases.map((c) => (
                    <SelectItem key={c.id} value={c.id} className="text-xs">{c.case_id || c.id} — {c.client_name}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label className="text-xs">Legacy Email Address</Label>
              <Input
                required
                type="email"
                placeholder="e.g., anita.sharma.leamss@gmail.com"
                value={addForm.legacy_address}
                onChange={(e) => setAddForm((p) => ({ ...p, legacy_address: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <Label className="text-xs">Account Ownership</Label>
                <Select value={addForm.account_ownership} onValueChange={(v) => setAddForm((p) => ({ ...p, account_ownership: v }))}>
                  <SelectTrigger className="mt-1 text-xs"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="leamss_created" className="text-xs">LEAMSS-Created (Migrate)</SelectItem>
                    <SelectItem value="client_personal" className="text-xs">Client Personal (Record Only)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label className="text-xs">Migration Wave</Label>
                <Select value={addForm.wave} onValueChange={(v) => setAddForm((p) => ({ ...p, wave: v }))}>
                  <SelectTrigger className="mt-1 text-xs"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {WAVES.filter((w) => w !== 'all').map((w) => (
                      <SelectItem key={w} value={w} className="text-xs">{w}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
            {addForm.account_ownership === 'client_personal' && (
              <div className="p-2.5 rounded bg-slate-100 border border-slate-300 text-[11px] text-slate-700">
                <strong>Policy Guard:</strong> A client&apos;s own personal email is recorded for inventory visibility only and can never be migrated, forwarded, or retired.
              </div>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" size="sm" onClick={() => setAddModalOpen(false)}>Cancel</Button>
              <Button type="submit" size="sm" className="bg-[#1F4D44] text-white" disabled={submitting}>
                {submitting ? 'Saving...' : 'Save to Register'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: PORTAL REGISTRATIONS CHECKLIST */}
      <Dialog open={regModalOpen} onOpenChange={setRegModalOpen}>
        <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-sm">Portal Registrations — {selectedMig?.legacy_address}</DialogTitle>
          </DialogHeader>
          {selectedMig && (
            <div className="space-y-2.5 text-xs mt-2">
              <p className="text-[11px] text-slate-600">
                Update each portal&apos;s email to <code className="font-bold text-emerald-700">{selectedMig.new_address}</code> and link proof from case documents. All portals must be updated before retiring.
              </p>
              {(selectedMig.registrations || []).map((reg) => (
                <div key={reg.portal} className="p-3 rounded-lg border border-slate-200 bg-slate-50/70 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <div className="font-semibold text-slate-900">{reg.portal}</div>
                    <div className="text-[10px] text-slate-500">
                      Changed: {reg.changed_on ? reg.changed_on.slice(0, 10) : 'Not yet'}
                      {reg.evidence_doc_id && <span> &bull; Proof linked</span>}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 flex-wrap">
                    <Select
                      value={reg.status}
                      onValueChange={(val) => handleUpdateRegistration(reg.portal, val)}
                    >
                      <SelectTrigger className="w-32 h-7 text-[11px] bg-white"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="pending" className="text-xs">Pending</SelectItem>
                        <SelectItem value="in_progress" className="text-xs">In Progress</SelectItem>
                        <SelectItem value="updated" className="text-xs">Updated</SelectItem>
                        <SelectItem value="verified" className="text-xs">Verified</SelectItem>
                        <SelectItem value="not_applicable" className="text-xs">N/A</SelectItem>
                      </SelectContent>
                    </Select>
                    <Select
                      value={reg.evidence_doc_id || '__none__'}
                      onValueChange={(val) => handleUpdateRegistration(reg.portal, reg.status, val === '__none__' ? '' : val)}
                    >
                      <SelectTrigger className="w-40 h-7 text-[11px] bg-white"><SelectValue placeholder="Proof Doc" /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="__none__" className="text-xs">No proof linked</SelectItem>
                        {caseDocsForProof.map((d) => (
                          <SelectItem key={d.id} value={d.id} className="text-xs">{d.filename}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </div>
                </div>
              ))}
              <DialogFooter>
                <Button size="sm" variant="outline" onClick={() => setRegModalOpen(false)}>Close</Button>
              </DialogFooter>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* MODAL: MBOX UPLOAD */}
      <Dialog open={mboxModalOpen} onOpenChange={setMboxModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm flex items-center gap-2">
              <FileArchive className="h-4 w-4 text-[#1F4D44]" />
              <span>Import Old Emails (Google Takeout MBOX)</span>
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleUploadMbox} className="space-y-3 text-xs mt-2">
            <p className="text-slate-600">
              Upload the Google Takeout <code>.mbox</code> export for <strong>{mboxTargetMig?.legacy_address}</strong>. Messages are de-duplicated by Message-ID, scanned by recognition rules, Vault-encrypted, and the temporary file is immediately deleted after import.
            </p>
            <Input
              type="file"
              accept=".mbox,.eml,application/mbox"
              onChange={(e) => setMboxFile(e.target.files?.[0] || null)}
              className="text-xs"
            />
            {mboxResult && (
              <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 space-y-1 text-[11px]">
                <div className="font-bold text-emerald-900">Import Complete ({mboxResult.status})</div>
                <div>Total Parsed: <strong>{mboxResult.total_messages}</strong></div>
                <div>Imported: <strong>{mboxResult.imported_count}</strong> &bull; Duplicates Skipped: <strong>{mboxResult.duplicate_count}</strong></div>
                <div>Government Emails Recognized: <strong>{mboxResult.recognized_gov_count}</strong></div>
                <div>Errors: <strong>{mboxResult.error_count}</strong> &bull; Temp File Deleted: <strong>{mboxResult.temp_file_deleted ? 'Yes' : 'No'}</strong></div>
              </div>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" size="sm" onClick={() => setMboxModalOpen(false)}>Close</Button>
              <Button type="submit" size="sm" className="bg-[#1F4D44] text-white" disabled={mboxUploading || !mboxFile}>
                {mboxUploading ? 'Importing...' : 'Start MBOX Import'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: SAFE RETIRE WORKFLOW */}
      <Dialog open={retireModalOpen} onOpenChange={setRetireModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="text-sm flex items-center gap-2">
              <Lock className="h-4 w-4 text-teal-700" />
              <span>Retire Legacy Email Account</span>
            </DialogTitle>
          </DialogHeader>
          {retireTargetMig && (
            <div className="space-y-3 text-xs mt-2">
              <p className="text-slate-700">
                Retiring <code className="font-bold">{retireTargetMig.legacy_address}</code> will:
              </p>
              <ul className="list-disc pl-5 space-y-1 text-[11px] text-slate-600">
                <li>Rotate the account password in the Credential Vault (encrypted).</li>
                <li><strong>Keep forwarding ON</strong> and <strong>never delete</strong> the old account.</li>
                <li>Create a recurring <strong>12-month sign-in keepalive task</strong> (Google 2-year inactivity rule).</li>
              </ul>

              <div className={`p-3 rounded-lg border text-[11px] space-y-1 ${retireTargetMig.retire_eligibility?.eligible ? 'bg-emerald-50 border-emerald-200 text-emerald-900' : 'bg-rose-50 border-rose-200 text-rose-900'}`}>
                <div className="font-bold flex items-center gap-1.5">
                  {retireTargetMig.retire_eligibility?.eligible ? (
                    <><ShieldCheck className="h-4 w-4 text-emerald-700" /> All Safety Guards Satisfied</>
                  ) : (
                    <><ShieldAlert className="h-4 w-4 text-rose-700" /> Retire Guard Blocked</>
                  )}
                </div>
                <div>
                  1. All Portal Registrations Changed:{' '}
                  <strong>
                    {(retireTargetMig.retire_eligibility?.pending_portals || []).length === 0
                      ? 'Yes'
                      : `No (Pending: ${retireTargetMig.retire_eligibility.pending_portals.join(', ')})`}
                  </strong>
                </div>
                <div>
                  2. 90 Days Quiet Since Last Mail on Old Address:{' '}
                  <strong>
                    {(retireTargetMig.retire_eligibility?.days_remaining_90d || 0) === 0
                      ? `Yes (${retireTargetMig.retire_eligibility?.days_since_last_mail} days)`
                      : `No (${retireTargetMig.retire_eligibility?.days_since_last_mail || 0}/90 days — ${retireTargetMig.retire_eligibility?.days_remaining_90d} days remaining)`}
                  </strong>
                </div>
              </div>

              <DialogFooter>
                <Button type="button" variant="outline" size="sm" onClick={() => setRetireModalOpen(false)}>Cancel</Button>
                <Button
                  type="button"
                  size="sm"
                  className="bg-teal-700 hover:bg-teal-800 text-white"
                  disabled={!retireTargetMig.retire_eligibility?.eligible || retiring}
                  onClick={handleExecuteRetire}
                >
                  {retiring ? 'Retiring...' : 'Confirm Safe Retire'}
                </Button>
              </DialogFooter>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
