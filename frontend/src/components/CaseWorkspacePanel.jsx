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
import { Textarea } from '@/components/ui/textarea';
import {
  ShieldCheck,
  Briefcase,
  KeyRound,
  UserCheck,
  Eye,
  EyeOff,
  Copy,
  Plus,
  RefreshCw,
  ExternalLink,
  Lock,
  Unlock,
  AlertTriangle,
  Clock,
  CheckCircle2,
  XCircle,
  FileText,
  Users,
  UserCog,
  Check,
  X,
  HelpCircle,
  Shield,
  ShieldAlert,
  Layers,
  ArrowRightLeft,
  Info,
  Mail,
  Inbox,
  Send,
  Sparkles,
  Paperclip,
  ChevronRight,
  Filter,
  Search,
  Share2,
  FolderPlus,
  FileCheck,
  FileEdit,
  Trash2,
  Reply,
  ReplyAll,
  Forward,
  Upload,
  Download
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const formatApiError = (err, fallback = 'Request failed') => {
  const detail = err?.response?.data?.detail;
  if (!detail) return err?.message || fallback;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') {
          const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : '';
          const msg = item.msg || item.message || JSON.stringify(item);
          return field ? `${field}: ${msg}` : msg;
        }
        return '';
      })
      .filter(Boolean);
    return msgs.length > 0 ? msgs.join('; ') : fallback;
  }
  if (typeof detail === 'object') {
    return detail.message || detail.error || fallback;
  }
  return fallback;
};

const LIFECYCLE_STATES = [
  { value: 'intake', label: '1. Initial Intake' },
  { value: 'assessment', label: '2. Skills Assessment' },
  { value: 'document_gathering', label: '3. Document Gathering' },
  { value: 'lodgement_preparation', label: '4. Lodgement Preparation' },
  { value: 'lodged_awaiting_decision', label: '5. Lodged (Awaiting Decision)' },
  { value: 'decision_received', label: '6. Decision Received' },
  { value: 'post_decision', label: '7. Post-Decision & Settlement' }
];

const APPLICATION_TYPES = [
  { value: 'skills_assessment', label: 'Skills Assessment' },
  { value: 'eoi', label: 'EOI (Expression of Interest)' },
  { value: 'roi_nomination', label: 'State Nomination (ROI)' },
  { value: 'visa_lodgement', label: 'Visa Lodgement' },
  { value: 'other', label: 'Other Application' }
];

const APPLICATION_STATUS_OPTIONS = [
  { value: 'pending', label: 'Pending' },
  { value: 'draft', label: 'Draft' },
  { value: 'submitted', label: 'Submitted' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'additional_info_requested', label: 'Info Requested' },
  { value: 'invited', label: 'Invited' },
  { value: 'nominated', label: 'Nominated' },
  { value: 'approved', label: 'Approved' },
  { value: 'done', label: 'Done' },
  { value: 'refused', label: 'Refused' }
];

const STATUS_BADGE_CLASS = {
  pending: 'bg-amber-50 text-amber-800 border-amber-300',
  draft: 'bg-slate-50 text-slate-700 border-slate-300',
  submitted: 'bg-sky-50 text-sky-800 border-sky-300',
  in_progress: 'bg-blue-50 text-blue-800 border-blue-300',
  additional_info_requested: 'bg-orange-50 text-orange-800 border-orange-300',
  invited: 'bg-indigo-50 text-indigo-800 border-indigo-300',
  nominated: 'bg-teal-50 text-teal-800 border-teal-300',
  approved: 'bg-emerald-50 text-emerald-800 border-emerald-300',
  done: 'bg-emerald-100 text-emerald-900 border-emerald-400',
  refused: 'bg-rose-50 text-rose-800 border-rose-300'
};

const DEFAULT_SUBCLASS_OPTIONS = [
  { code: '189', label: '189', points: 80, is_default: true },
  { code: '190', label: '190', points: 85, is_default: true },
  { code: '491', label: '491', points: 95, is_default: true },
  { code: '186', label: '186', points: 80, is_default: true }
];

const createDefaultAppForm = () => ({
  application_type: 'eoi',
  custom_application_type: '',
  country: 'AU',
  authority_or_state: 'SkillSelect',
  subclass_or_stream: '189',
  subclass_entries: [{ subclass_or_stream: '189', points_claimed: 80 }],
  reference_identifier: '',
  status: 'submitted',
  points_claimed: 80,
  submission_date: '',
  deadline: '',
  notes: ''
});

const formatApplicationTypeLabel = (app, typeOptions = APPLICATION_TYPES) => {
  if (!app) return '—';
  if (app.application_type === 'other' && app.custom_application_type) {
    return app.custom_application_type;
  }
  const matched = (typeOptions || []).find(t => t.value === app.application_type && !t.is_default);
  if (matched?.label) return matched.label;
  return app.application_type ? app.application_type.replace(/_/g, ' ') : '—';
};

const MASTER_AUTHORITIES = [
  { value: 'SkillSelect', label: 'SkillSelect (Department of Home Affairs)' },
  { value: 'ACS', label: 'Australian Computer Society (ACS)' },
  { value: 'VETASSESS', label: 'VETASSESS' },
  { value: 'Engineers Australia', label: 'Engineers Australia (EA)' },
  { value: 'TRA', label: 'Trades Recognition Australia (TRA)' },
  { value: 'ANMAC', label: 'Nursing & Midwifery (ANMAC)' },
  { value: 'MedBA / AMC', label: 'Medical Board of Australia / AMC' },
  { value: 'CPA / CA ANZ / IPA', label: 'Accounting Assessing Authorities (CPA/CA/IPA)' },
  { value: 'NSW', label: 'New South Wales (NSW Investment)' },
  { value: 'VIC', label: 'Victoria (Live in Melbourne)' },
  { value: 'QLD', label: 'Queensland (Migration Queensland)' },
  { value: 'WA', label: 'Western Australia (Migration WA)' },
  { value: 'SA', label: 'South Australia (Skilled Migration SA)' },
  { value: 'TAS', label: 'Tasmania (Migration Tasmania)' },
  { value: 'ACT', label: 'Australian Capital Territory (Canberra Matrix)' },
  { value: 'NT', label: 'Northern Territory' },
  { value: 'other', label: 'Other Assessing Body / State' }
];

const GRANULAR_ACTION_OPTIONS = [
  { id: 'case.view', label: 'View Case Metadata & Applications', default: true },
  { id: 'document.preview', label: 'Preview Watermarked Documents', default: true },
  { id: 'document.upload', label: 'Upload Case Documents', default: false },
  { id: 'case.update', label: 'Update Case & Application Records', default: false },
  { id: 'document.download', label: 'Download Documents', default: false },
  { id: 'identifier.reveal', label: 'Reveal Protected Identifiers (Sensitive)', default: false },
  { id: 'credential.access', label: 'Access Credential Vault (Sensitive)', default: false }
];

export default function CaseWorkspacePanel({ caseData, onUpdate }) {
  const caseId = caseData?.id || caseData?.case_id;
  const [activeSubTab, setActiveSubTab] = useState('applications');
  const [loading, setLoading] = useState(false);
  const [overview, setOverview] = useState(null);
  const [applications, setApplications] = useState([]);
  const [vaultEntries, setVaultEntries] = useState([]);
  const [grants, setGrants] = useState([]);
  const [peopleData, setPeopleData] = useState(null);
  const [accessRequests, setAccessRequests] = useState([]);
  const [staffList, setStaffList] = useState([]);

  // Case Mailbox & Inbound Email states (Section 7 / Google Workspace Group & CM Forwarding)
  const [caseMailboxes, setCaseMailboxes] = useState([]);
  const [canManageMailbox, setCanManageMailbox] = useState(false);
  const [canConfigureSes, setCanConfigureSes] = useState(false);
  const [assignedCmEmail, setAssignedCmEmail] = useState('');
  const [assignedCmEmails, setAssignedCmEmails] = useState([]);
  const [workspaceSummary, setWorkspaceSummary] = useState({
    configured: false,
    case_domain: 'case.leamss.com',
    workspace_group_email: 'cases@case.leamss.com',
    sync_enabled: false,
    last_synced_at: null,
    last_sync_status: null,
  });
  const [allocateMailboxOpen, setAllocateMailboxOpen] = useState(false);
  const [allocateMailboxForm, setAllocateMailboxForm] = useState({
    custom_address: '',
    workspace_group_email: '',
    forward_to_emails: [],
    new_forward_email: '',
    forwarding_enabled: true,
    legacy_addresses_text: '',
    mailbox_password: '',
  });
  const [editForwardingOpen, setEditForwardingOpen] = useState(false);
  const [editForwardingForm, setEditForwardingForm] = useState({
    mailbox_id: '',
    address: '',
    forward_to_emails: [],
    new_forward_email: '',
    forwarding_enabled: true,
    workspace_group_email: '',
    legacy_addresses_text: '',
    status: 'active',
    mailbox_password: '',
    has_mailbox_password: false,
  });
  const [workspaceSettingsOpen, setWorkspaceSettingsOpen] = useState(false);
  const [workspaceConfigForm, setWorkspaceConfigForm] = useState({
    case_domain: 'cases.leamss.com',
    aws_region: 'eu-west-1',
    s3_bucket: '',
    s3_prefix: 'inbound/',
    aws_access_key_id: '',
    aws_secret_access_key: '',
    has_aws_secret: false,
    ses_configuration_set: '',
    sync_enabled: true,
    default_forward_enabled: true,
    default_forward_to_emails_text: '',
  });
  const [webmailLoginOpen, setWebmailLoginOpen] = useState(false);
  const [webmailCreds, setWebmailCreds] = useState(null);
  const [revealingWebmail, setRevealingWebmail] = useState(false);
  const [showWebmailPwd, setShowWebmailPwd] = useState(false);
  const [savingMailboxConfig, setSavingMailboxConfig] = useState(false);
  const [syncingWorkspace, setSyncingWorkspace] = useState(false);

  const [caseEmails, setCaseEmails] = useState([]);
  const [emailFolder, setEmailFolder] = useState('inbox');
  const [emailFolderCounts, setEmailFolderCounts] = useState({ inbox: 0, sent: 0, drafts: 0, unread: 0 });
  const [caseCodes, setCaseCodes] = useState([]);
  const [selectedEmail, setSelectedEmail] = useState(null);
  const [emailDetailModalOpen, setEmailDetailModalOpen] = useState(false);
  const [emailFilterCategory, setEmailFilterCategory] = useState('all');
  const [emailSearchQuery, setEmailSearchQuery] = useState('');
  const [simulatingEmail, setSimulatingEmail] = useState(false);
  const [simulateModalOpen, setSimulateModalOpen] = useState(false);
  const [simulateType, setSimulateType] = useState('invitation');
  const [checklistModalOpen, setChecklistModalOpen] = useState(false);
  const [checklistData, setChecklistData] = useState(null);
  const [checklistLoading, setChecklistLoading] = useState(false);

  // Prompt 4C: Audited Codes Panel reveal, Drafts, Attachment Save & Client Share states
  const [codeRevealModalOpen, setCodeRevealModalOpen] = useState(false);
  const [selectedCodeToReveal, setSelectedCodeToReveal] = useState(null);
  const [codeRevealReason, setCodeRevealReason] = useState('');
  const [revealedCodeData, setRevealedCodeData] = useState(null);
  const [codeRevealCountdown, setCodeRevealCountdown] = useState(0);
  const [tierABlockedInfo, setTierABlockedInfo] = useState(null);
  const [revealingCode, setRevealingCode] = useState(false);
  const [draftModalOpen, setDraftModalOpen] = useState(false);
  const [draftForm, setDraftForm] = useState({ to: '', cc: '', subject: '', body: '' });
  const [savingDraft, setSavingDraft] = useState(false);
  const [shareModalOpen, setShareModalOpen] = useState(false);
  const [shareNote, setShareNote] = useState('');
  const [sharingEmail, setSharingEmail] = useState(false);
  const [savingAttachmentId, setSavingAttachmentId] = useState(null);

  // Prompt 4D: Outbound Compose / Reply / Reply-All / Forward & Send Quota states
  const [sendQuota, setSendQuota] = useState(null);
  const [caseDocumentsList, setCaseDocumentsList] = useState([]);
  const [composeModalOpen, setComposeModalOpen] = useState(false);
  const [composeSending, setComposeSending] = useState(false);
  const [composeForm, setComposeForm] = useState({
    mode: 'new',
    to: '',
    cc: '',
    subject: '',
    body: '',
    parent_email_id: null,
    document_ids: [],
    include_signature: true,
  });

  // Prompt 4E: Import Old Emails (MBOX) states
  const [mboxImportOpen, setMboxImportOpen] = useState(false);
  const [mboxImportFile, setMboxImportFile] = useState(null);
  const [mboxImporting, setMboxImporting] = useState(false);
  const [mboxImportReport, setMboxImportReport] = useState(null);

  // Modals state
  const [newAppOpen, setNewAppOpen] = useState(false);
  const [appDetailsOpen, setAppDetailsOpen] = useState(false);
  const [selectedAppDetails, setSelectedAppDetails] = useState(null);

  // Identifier reveal state: mapping of app_id -> unmasked value
  const [revealModalOpen, setRevealModalOpen] = useState(false);
  const [selectedAppToReveal, setSelectedAppToReveal] = useState(null);
  const [revealReason, setRevealReason] = useState('');
  const [revealedIdentifiers, setRevealedIdentifiers] = useState({});

  // Vault state (Option 2: Copy Protected Hash -> Silent Extension Conversion on Gov Portals Only)
  const [newVaultOpen, setNewVaultOpen] = useState(false);
  const [checkoutOpen, setCheckoutOpen] = useState(false);
  const [selectedVaultToCheckout, setSelectedVaultToCheckout] = useState(null);
  const [checkoutReason, setCheckoutReason] = useState('');
  const [extensionReady, setExtensionReady] = useState(false);
  const [extensionVersion, setExtensionVersion] = useState(null);
  const [extensionGuideOpen, setExtensionGuideOpen] = useState(false);
  const [autofillLaunching, setAutofillLaunching] = useState(false);
  const [autofillStatus, setAutofillStatus] = useState(null);
  const [protectedHashSession, setProtectedHashSession] = useState(null);
  const [hashCountdown, setHashCountdown] = useState(0);
  const [whitelistedPortals, setWhitelistedPortals] = useState([]);

  // Grants state
  const [newGrantOpen, setNewGrantOpen] = useState(false);
  const [reassignOpen, setReassignOpen] = useState(false);
  const [reassignManagerId, setReassignManagerId] = useState('');
  const [reassignReason, setReassignReason] = useState('');

  // Access Requests state
  const [newRequestOpen, setNewRequestOpen] = useState(false);
  const [decisionModalOpen, setDecisionModalOpen] = useState(false);
  const [selectedRequestToDecide, setSelectedRequestToDecide] = useState(null);
  const [decisionType, setDecisionType] = useState('approved');
  const [decisionNotes, setDecisionNotes] = useState('');

  // Forms
  const [appForm, setAppForm] = useState(createDefaultAppForm);
  const [editingAppId, setEditingAppId] = useState(null);
  const [applicationTypeOptions, setApplicationTypeOptions] = useState(APPLICATION_TYPES);
  const [addingCustomAppType, setAddingCustomAppType] = useState(false);
  const [customAppTypeInput, setCustomAppTypeInput] = useState('');
  const [savingAppType, setSavingAppType] = useState(false);
  const [subclassOptions, setSubclassOptions] = useState(DEFAULT_SUBCLASS_OPTIONS);
  const [addingCustomSubclass, setAddingCustomSubclass] = useState(false);
  const [customSubclassRowIdx, setCustomSubclassRowIdx] = useState(0);
  const [customSubclassForm, setCustomSubclassForm] = useState({ code: '', points: '' });
  const [savingSubclass, setSavingSubclass] = useState(false);

  const [vaultForm, setVaultForm] = useState({
    portal_name: 'Department of Home Affairs - ImmiAccount',
    portal_url: 'https://online.immi.gov.au',
    username_or_id: '',
    secret_value: '',
    notes: ''
  });

  const [grantForm, setGrantForm] = useState({
    user_id: '',
    role_granted: 'reviewer',
    resource_scope: 'case',
    reason: '',
    expires_in_hours: 24,
    permissions: ['case.view', 'document.preview']
  });

  const [requestForm, setRequestForm] = useState({
    action: 'identifier.reveal',
    resource_id: '',
    resource_name: '',
    reason: '',
    requested_duration_hours: 24
  });

  const getHeaders = () => {
    const token = localStorage.getItem('token');
    return { headers: { Authorization: `Bearer ${token}` } };
  };

  // Detect LEAMSS Chrome Auto-Fill Extension & receive non-secret status events
  useEffect(() => {
    const handleExtensionMessage = (event) => {
      if (event.source !== window || event.origin !== window.location.origin) return;
      const data = event.data;
      if (!data || typeof data !== 'object') return;

      if (data.type === 'LEAMSS_VAULT_EXTENSION_READY') {
        setExtensionReady(true);
        setExtensionVersion(data.version || '1.1.0');
        return;
      }

      if (data.type === 'LEAMSS_VAULT_AUTOFILL_STATUS') {
        const status = data.status || 'info';
        const message = data.message || '';
        setAutofillStatus((prev) => ({
          ...(prev || {}),
          state: status,
          message,
        }));
        if (status === 'hash_ready') {
          setAutofillLaunching(false);
        } else if (status === 'filled') {
          setAutofillLaunching(false);
          setProtectedHashSession(null);
          setHashCountdown(0);
          toast.success(message || 'Protected hash converted securely on Government Portal');
        } else if (status === 'blocked_domain') {
          setAutofillLaunching(false);
          toast.error(message || 'Blocked: destination is not a verified Government Portal');
        } else if (status === 'error' || status === 'expired' || status === 'cancelled' || status === 'form_not_found') {
          setAutofillLaunching(false);
          if (status === 'expired') {
            setProtectedHashSession(null);
            setHashCountdown(0);
          }
          toast.error(message || 'Protected hash session ended');
        }
      }
    };

    window.addEventListener('message', handleExtensionMessage);
    window.postMessage({ type: 'LEAMSS_VAULT_PING' }, window.location.origin);
    const retryPing = setTimeout(() => {
      window.postMessage({ type: 'LEAMSS_VAULT_PING' }, window.location.origin);
    }, 600);

    return () => {
      window.removeEventListener('message', handleExtensionMessage);
      clearTimeout(retryPing);
    };
  }, []);

  // Load canonical whitelisted Government Portals from backend
  useEffect(() => {
    axios
      .get(`${API}/case-workspace/vault/whitelist`, getHeaders())
      .then((res) => {
        if (Array.isArray(res?.data?.portals)) {
          setWhitelistedPortals(res.data.portals);
        }
      })
      .catch(() => {});
  }, []);

  // Clear revealed unmasked identifiers, protected hash session, and OTP codes when case switching
  useEffect(() => {
    setRevealedIdentifiers({});
    setAutofillStatus(null);
    setProtectedHashSession(null);
    setHashCountdown(0);
    setRevealedCodeData(null);
    setCodeRevealCountdown(0);
  }, [caseId]);

  // Countdown for single-use protected hash token
  useEffect(() => {
    if (hashCountdown <= 0) {
      if (protectedHashSession) setProtectedHashSession(null);
      return;
    }
    const timer = setTimeout(() => setHashCountdown((c) => c - 1), 1000);
    return () => clearTimeout(timer);
  }, [hashCountdown, protectedHashSession]);

  // Auto-hide revealed OTP code after 60 seconds
  useEffect(() => {
    if (codeRevealCountdown <= 0) {
      if (revealedCodeData) setRevealedCodeData(null);
      return;
    }
    const timer = setTimeout(() => setCodeRevealCountdown((c) => c - 1), 1000);
    return () => clearTimeout(timer);
  }, [codeRevealCountdown, revealedCodeData]);

  const fetchMailboxEmails = useCallback(async (targetFolder = emailFolder, searchOverride = null) => {
    if (!caseId) return;
    try {
      const params = { folder: targetFolder };
      const q = searchOverride !== null ? searchOverride : emailSearchQuery;
      if (q && q.trim()) params.search = q.trim();
      const [emRes, codesRes] = await Promise.all([
        axios.get(`${API}/case-workspace/${caseId}/emails`, { ...getHeaders(), params }).catch(() => ({ data: { emails: [], folder_counts: { inbox: 0, sent: 0, drafts: 0, unread: 0 } } })),
        axios.get(`${API}/case-workspace/${caseId}/codes`, getHeaders()).catch(() => ({ data: { codes: [] } })),
      ]);
      setCaseEmails(emRes?.data?.emails || []);
      if (emRes?.data?.folder_counts) {
        setEmailFolderCounts(emRes.data.folder_counts);
      }
      setCaseCodes(codesRes?.data?.codes || []);
    } catch (err) {
      console.error('Error loading case mailbox emails:', err);
    }
  }, [caseId, emailFolder, emailSearchQuery]);

  const loadWorkspaceData = useCallback(async () => {
    if (!caseId) return;
    setLoading(true);
    try {
      const [ovRes, appsRes, vaultRes, grantsRes, peopleRes, requestsRes, usersRes, mbRes, emailsRes, codesRes, quotaRes, docsRes, subclassRes, appTypesRes] = await Promise.all([
        axios.get(`${API}/case-workspace/${caseId}/overview`, getHeaders()).catch(() => ({ data: null })),
        axios.get(`${API}/case-workspace/${caseId}/applications`, getHeaders()).catch(() => ({ data: { applications: [] } })),
        axios.get(`${API}/case-workspace/${caseId}/vault`, getHeaders()).catch(() => ({ data: { credentials: [] } })),
        axios.get(`${API}/case-workspace/${caseId}/grants`, getHeaders()).catch(() => ({ data: { grants: [] } })),
        axios.get(`${API}/case-workspace/${caseId}/people-and-permissions`, getHeaders()).catch(() => ({ data: null })),
        axios.get(`${API}/case-workspace/${caseId}/access-requests`, getHeaders()).catch(() => ({ data: { requests: [] } })),
        axios.get(`${API}/users`, getHeaders()).catch(() => ({ data: [] })),
        axios.get(`${API}/case-workspace/${caseId}/mailbox`, getHeaders()).catch(() => ({ data: { mailboxes: [] } })),
        axios.get(`${API}/case-workspace/${caseId}/emails`, { ...getHeaders(), params: { folder: emailFolder } }).catch(() => ({ data: { emails: [], folder_counts: { inbox: 0, sent: 0, drafts: 0, unread: 0 } } })),
        axios.get(`${API}/case-workspace/${caseId}/codes`, getHeaders()).catch(() => ({ data: { codes: [] } })),
        axios.get(`${API}/case-workspace/${caseId}/mailbox/send-quota`, getHeaders()).catch(() => ({ data: null })),
        axios.get(`${API}/documents/case/${caseId}`, getHeaders()).catch(() => ({ data: [] })),
        axios.get(`${API}/case-workspace/subclass-options`, getHeaders()).catch(() => ({ data: null })),
        axios.get(`${API}/case-workspace/application-types`, getHeaders()).catch(() => ({ data: null })),
      ]);

      setOverview(ovRes?.data);
      setApplications(appsRes?.data?.applications || []);
      setVaultEntries(vaultRes?.data?.credentials || []);
      setGrants(grantsRes?.data?.grants || []);
      setPeopleData(peopleRes?.data);
      setAccessRequests(requestsRes?.data?.requests || []);
      setCaseMailboxes(mbRes?.data?.mailboxes || []);
      setCanManageMailbox(Boolean(mbRes?.data?.can_manage_mailbox));
      setCanConfigureSes(Boolean(mbRes?.data?.can_configure_ses));
      const cmList = Array.isArray(mbRes?.data?.assigned_case_manager_emails)
        ? mbRes.data.assigned_case_manager_emails.filter(Boolean)
        : (mbRes?.data?.assigned_case_manager_email ? [mbRes.data.assigned_case_manager_email] : []);
      setAssignedCmEmails(cmList);
      setAssignedCmEmail(cmList[0] || mbRes?.data?.assigned_case_manager_email || '');
      if (mbRes?.data?.ses_summary || mbRes?.data?.workspace_summary) {
        setWorkspaceSummary(mbRes.data.ses_summary || mbRes.data.workspace_summary);
      }
      setCaseEmails(emailsRes?.data?.emails || []);
      if (emailsRes?.data?.folder_counts) {
        setEmailFolderCounts(emailsRes.data.folder_counts);
      }
      setCaseCodes(codesRes?.data?.codes || []);
      setSendQuota(quotaRes?.data || null);
      setCaseDocumentsList(Array.isArray(docsRes?.data) ? docsRes.data : (docsRes?.data?.documents || []));
      if (Array.isArray(subclassRes?.data?.options) && subclassRes.data.options.length > 0) {
        setSubclassOptions(subclassRes.data.options);
      }
      if (Array.isArray(appTypesRes?.data?.types) && appTypesRes.data.types.length > 0) {
        setApplicationTypeOptions(appTypesRes.data.types);
      }
      if (usersRes?.data && Array.isArray(usersRes.data)) {
        setStaffList(usersRes.data.filter(u => u.role !== 'client'));
      }
    } catch (err) {
      console.error('Error loading workspace data:', err);
    } finally {
      setLoading(false);
    }
  }, [caseId, emailFolder]);

  useEffect(() => {
    loadWorkspaceData();
  }, [loadWorkspaceData]);

  // Live 30-second silent auto-refresh while viewing Case Mailbox & Codes tab
  useEffect(() => {
    if (activeSubTab !== 'emails' || !caseId) return;
    const timer = setInterval(async () => {
      try {
        const [mbRes, emailsRes, codesRes] = await Promise.all([
          axios.get(`${API}/case-workspace/${caseId}/mailbox`, getHeaders()).catch(() => ({ data: null })),
          axios.get(`${API}/case-workspace/${caseId}/emails?folder=${emailFolder}`, getHeaders()).catch(() => ({ data: null })),
          axios.get(`${API}/case-workspace/${caseId}/codes`, getHeaders()).catch(() => ({ data: null })),
        ]);
        if (mbRes?.data) {
          setCaseMailboxes(mbRes.data.mailboxes || []);
          if (mbRes.data.ses_summary || mbRes.data.workspace_summary) {
            setWorkspaceSummary(mbRes.data.ses_summary || mbRes.data.workspace_summary);
          }
        }
        if (emailsRes?.data) {
          setCaseEmails(emailsRes.data.emails || []);
          if (emailsRes.data.folder_counts) {
            setEmailFolderCounts(emailsRes.data.folder_counts);
          }
        }
        if (codesRes?.data) {
          setCaseCodes(codesRes.data.codes || []);
        }
      } catch (_) {
        // silent background poll
      }
    }, 30000);
    return () => clearInterval(timer);
  }, [activeSubTab, caseId, emailFolder]);

  // Overall Case Stage Change
  const handleLifecycleChange = async (newState) => {
    try {
      await axios.put(`${API}/case-workspace/${caseId}/lifecycle`, { lifecycle_state: newState }, getHeaders());
      toast.success('Overall case stage updated');
      loadWorkspaceData();
      if (onUpdate) onUpdate();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to update case stage'));
    }
  };

  // Duplicate Check for Applications
  const checkDuplicateApplication = (form) => {
    const summarySubclass = (form.subclass_entries || [])
      .map(e => (e.subclass_or_stream || '').trim())
      .filter(Boolean)
      .join(' / ') || (form.subclass_or_stream || '').trim();
    return applications.some(a =>
      (!editingAppId || a.id !== editingAppId) &&
      a.application_type === form.application_type &&
      (form.application_type !== 'other' ||
        (a.custom_application_type || '').trim().toLowerCase() === (form.custom_application_type || '').trim().toLowerCase()) &&
      (a.authority_or_state || '').trim().toLowerCase() === (form.authority_or_state || '').trim().toLowerCase() &&
      (a.subclass_or_stream || '').trim().toLowerCase() === summarySubclass.toLowerCase()
    );
  };

  const resetApplicationModalState = () => {
    setEditingAppId(null);
    setAddingCustomAppType(false);
    setCustomAppTypeInput('');
    setAddingCustomSubclass(false);
    setCustomSubclassRowIdx(0);
    setCustomSubclassForm({ code: '', points: '' });
    setAppForm(createDefaultAppForm());
  };

  const openNewAppModal = () => {
    resetApplicationModalState();
    setNewAppOpen(true);
  };

  const openEditAppModal = (app) => {
    if (!app) return;
    const entries =
      Array.isArray(app.subclass_entries) && app.subclass_entries.length > 0
        ? app.subclass_entries.map(e => ({
            subclass_or_stream: e.subclass_or_stream || '',
            points_claimed: e.points_claimed !== null && e.points_claimed !== undefined ? e.points_claimed : ''
          }))
        : [
            {
              subclass_or_stream: app.subclass_or_stream || '',
              points_claimed: app.points_claimed !== null && app.points_claimed !== undefined ? app.points_claimed : ''
            }
          ];
    setEditingAppId(app.id);
    setAddingCustomAppType(false);
    setCustomAppTypeInput('');
    setAddingCustomSubclass(false);
    setCustomSubclassRowIdx(0);
    setCustomSubclassForm({ code: '', points: '' });
    setAppForm({
      application_type: app.application_type || 'eoi',
      custom_application_type: app.custom_application_type || '',
      country: app.country || 'AU',
      authority_or_state: app.authority_or_state || 'SkillSelect',
      subclass_or_stream: app.subclass_or_stream || '',
      subclass_entries: entries,
      reference_identifier: '',
      status: app.status || 'pending',
      points_claimed: entries[0]?.points_claimed ?? '',
      submission_date: app.submission_date || '',
      deadline: app.deadline || '',
      notes: app.notes || ''
    });
    setNewAppOpen(true);
  };

  const handleApplicationTypeChange = (val) => {
    if (val === '__add_custom_type__') {
      setAddingCustomAppType(true);
      return;
    }
    setAppForm(prev => ({
      ...prev,
      application_type: val,
      custom_application_type: val === 'other' ? prev.custom_application_type : ''
    }));
  };

  const handleSaveCustomAppType = async () => {
    const label = (customAppTypeInput || '').trim();
    if (!label) {
      toast.error('Please enter Application Type name');
      return;
    }
    setSavingAppType(true);
    try {
      const res = await axios.post(
        `${API}/case-workspace/application-types`,
        { label },
        getHeaders()
      );
      const savedType = res?.data?.type;
      const updatedTypes = res?.data?.types;
      if (Array.isArray(updatedTypes) && updatedTypes.length > 0) {
        setApplicationTypeOptions(updatedTypes);
      }
      if (savedType?.value) {
        setAppForm(prev => ({
          ...prev,
          application_type: savedType.value,
          custom_application_type: ''
        }));
      }
      setCustomAppTypeInput('');
      setAddingCustomAppType(false);
      toast.success(`Saved application type "${label}"`);
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to save application type'));
    } finally {
      setSavingAppType(false);
    }
  };

  const handleQuickStatusChange = async (appId, newStatus) => {
    try {
      const res = await axios.put(
        `${API}/case-workspace/${caseId}/applications/${appId}`,
        { status: newStatus },
        getHeaders()
      );
      const updatedDoc = res?.data;
      setApplications(prev =>
        prev.map(item => (item.id === appId ? (updatedDoc || { ...item, status: newStatus }) : item))
      );
      toast.success(`Status updated to ${newStatus.replace(/_/g, ' ')}`);
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to update status'));
    }
  };

  // Subclass / Stream selection per row -> auto-fill row points from configured subclass (remains manually editable)
  const handleSubclassEntryChange = (idx, val) => {
    if (val === '__add_custom__') {
      setCustomSubclassRowIdx(idx);
      setAddingCustomSubclass(true);
      return;
    }
    const matched = subclassOptions.find(o => o.code === val);
    setAppForm(prev => {
      const nextEntries = (prev.subclass_entries || []).map((item, i) => {
        if (i !== idx) return item;
        const autoPts =
          matched && matched.points !== null && matched.points !== undefined
            ? matched.points
            : item.points_claimed;
        return { ...item, subclass_or_stream: val, points_claimed: autoPts };
      });
      return {
        ...prev,
        subclass_entries: nextEntries,
        subclass_or_stream: nextEntries.map(e => (e.subclass_or_stream || '').trim()).filter(Boolean).join(' / '),
        points_claimed: nextEntries[0]?.points_claimed ?? prev.points_claimed
      };
    });
  };

  const handleSubclassEntryPointsChange = (idx, rawVal) => {
    const parsed = rawVal === '' ? '' : (parseInt(rawVal, 10) || 0);
    setAppForm(prev => {
      const nextEntries = (prev.subclass_entries || []).map((item, i) =>
        i === idx ? { ...item, points_claimed: parsed } : item
      );
      return {
        ...prev,
        subclass_entries: nextEntries,
        points_claimed: idx === 0 ? parsed : prev.points_claimed
      };
    });
  };

  const handleAddSubclassEntry = () => {
    setAppForm(prev => ({
      ...prev,
      subclass_entries: [...(prev.subclass_entries || []), { subclass_or_stream: '', points_claimed: '' }]
    }));
  };

  const handleRemoveSubclassEntry = (idx) => {
    setAppForm(prev => {
      const current = prev.subclass_entries || [];
      if (current.length <= 1) return prev;
      const nextEntries = current.filter((_, i) => i !== idx);
      return {
        ...prev,
        subclass_entries: nextEntries,
        subclass_or_stream: nextEntries.map(e => (e.subclass_or_stream || '').trim()).filter(Boolean).join(' / '),
        points_claimed: nextEntries[0]?.points_claimed ?? ''
      };
    });
  };

  // Save a new/updated custom Subclass / Stream with manual points
  const handleSaveCustomSubclass = async () => {
    const code = (customSubclassForm.code || '').trim();
    if (!code) {
      toast.error('Please enter Subclass / Stream name');
      return;
    }
    const rawPts = customSubclassForm.points;
    const pts = rawPts === '' || rawPts === null || rawPts === undefined ? null : parseInt(rawPts, 10);
    if (pts !== null && (Number.isNaN(pts) || pts < 0)) {
      toast.error('Please enter valid points (0 or more)');
      return;
    }
    setSavingSubclass(true);
    try {
      const res = await axios.post(
        `${API}/case-workspace/subclass-options`,
        { code, label: code, points: pts },
        getHeaders()
      );
      const updatedOptions = res?.data?.options;
      if (Array.isArray(updatedOptions) && updatedOptions.length > 0) {
        setSubclassOptions(updatedOptions);
      } else {
        setSubclassOptions(prev => {
          const filtered = prev.filter(o => o.code.toLowerCase() !== code.toLowerCase());
          return [...filtered, { code, label: code, points: pts, is_default: false }];
        });
      }
      setAppForm(prev => {
        const nextEntries = (prev.subclass_entries || []).map((item, i) =>
          i === customSubclassRowIdx
            ? { ...item, subclass_or_stream: code, points_claimed: pts !== null ? pts : item.points_claimed }
            : item
        );
        return {
          ...prev,
          subclass_entries: nextEntries,
          subclass_or_stream: nextEntries.map(e => (e.subclass_or_stream || '').trim()).filter(Boolean).join(' / '),
          points_claimed: nextEntries[0]?.points_claimed ?? prev.points_claimed
        };
      });
      setCustomSubclassForm({ code: '', points: '' });
      setAddingCustomSubclass(false);
      toast.success(`Saved subclass ${code}`);
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to save subclass option'));
    } finally {
      setSavingSubclass(false);
    }
  };

  // Submit Application Form (Create or Edit)
  const handleSaveApplication = async (e) => {
    e.preventDefault();
    if (appForm.application_type === 'other' && !(appForm.custom_application_type || '').trim()) {
      toast.error('Please enter a custom application name');
      return;
    }
    const cleanEntries = (appForm.subclass_entries || [])
      .map(entry => ({
        subclass_or_stream: (entry.subclass_or_stream || '').trim(),
        points_claimed:
          entry.points_claimed === '' || entry.points_claimed === null || entry.points_claimed === undefined
            ? null
            : Number(entry.points_claimed)
      }))
      .filter(entry => entry.subclass_or_stream);

    const summarySubclass = cleanEntries.map(entry => entry.subclass_or_stream).join(' / ');
    const summaryPoints = cleanEntries.length > 0 ? cleanEntries[0].points_claimed : null;

    try {
      if (editingAppId) {
        const updatePayload = {
          application_type: appForm.application_type,
          custom_application_type:
            appForm.application_type === 'other' ? (appForm.custom_application_type || '').trim() : '',
          authority_or_state: appForm.authority_or_state,
          subclass_or_stream: summarySubclass || '',
          subclass_entries: cleanEntries,
          points_claimed: summaryPoints,
          status: appForm.status,
          submission_date: appForm.submission_date || '',
          deadline: appForm.deadline || '',
          notes: appForm.notes || ''
        };
        if ((appForm.reference_identifier || '').trim()) {
          updatePayload.reference_identifier = appForm.reference_identifier.trim();
        }
        await axios.put(
          `${API}/case-workspace/${caseId}/applications/${editingAppId}`,
          updatePayload,
          getHeaders()
        );
        toast.success('Application updated successfully');
      } else {
        await axios.post(`${API}/case-workspace/${caseId}/applications`, {
          ...appForm,
          custom_application_type:
            appForm.application_type === 'other' ? (appForm.custom_application_type || '').trim() : null,
          subclass_or_stream: summarySubclass || null,
          subclass_entries: cleanEntries,
          points_claimed: summaryPoints,
          case_id: caseId,
          client_id: caseData?.client_id || caseData?.client_user_id || 'client_ref'
        }, getHeaders());
        toast.success('Application registered in multi-register');
      }
      setNewAppOpen(false);
      resetApplicationModalState();
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, editingAppId ? 'Failed to update application' : 'Failed to register application'));
    }
  };

  // Reveal Identifier (Audited with Toggle Hide)
  const handleRevealIdentifier = async () => {
    if (!revealReason.trim()) {
      toast.error('Operational justification is required to unmask sensitive identifier');
      return;
    }
    try {
      const res = await axios.post(`${API}/case-workspace/${caseId}/reveal-identifier`, {
        case_id: caseId,
        application_id: selectedAppToReveal.id,
        reason: revealReason
      }, getHeaders());

      setRevealedIdentifiers(prev => ({
        ...prev,
        [selectedAppToReveal.id]: res.data.reference_identifier
      }));
      setRevealModalOpen(false);
      setRevealReason('');
      toast.success('Identifier unmasked (Logged to immutable audit repository)');
    } catch (err) {
      const detail = err.response?.data?.detail;
      const errorMsg = typeof detail === 'string' ? detail : detail?.message || 'Failed to unmask identifier';
      toast.error(errorMsg);
    }
  };

  const handleHideIdentifier = (appId) => {
    setRevealedIdentifiers(prev => {
      const next = { ...prev };
      delete next[appId];
      return next;
    });
    toast.info('Identifier hidden from screen view');
  };

  // Vault Registration
  const handleCreateVault = async (e) => {
    e.preventDefault();
    try {
      await axios.post(`${API}/case-workspace/${caseId}/vault`, {
        ...vaultForm,
        case_id: caseId
      }, getHeaders());
      toast.success('Government credential encrypted (AES-256 GCM) & stored in vault');
      setNewVaultOpen(false);
      setVaultForm({
        portal_name: 'Department of Home Affairs - ImmiAccount',
        portal_url: 'https://online.immi.gov.au',
        username_or_id: '',
        secret_value: '',
        notes: ''
      });
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to store credential'));
    }
  };

  // Generate Protected Hash Token for Silent Copy-and-Paste on Whitelisted Government Portal (Option 2)
  const handleGenerateProtectedHash = async () => {
    const trimmedReason = checkoutReason.trim();
    if (trimmedReason.length < 5) {
      toast.error('Operational justification must be at least 5 characters');
      return;
    }
    const credId = selectedVaultToCheckout?.id;
    if (!credId) {
      toast.error('No credential selected');
      return;
    }

    setAutofillLaunching(true);
    setAutofillStatus({
      state: 'creating_session',
      message: 'Validating access permissions and Government Portal whitelist...',
      allowedOrigin: selectedVaultToCheckout?.autofill_origin || selectedVaultToCheckout?.portal_url || '',
    });

    try {
      const res = await axios.post(
        `${API}/case-workspace/${caseId}/vault/${credId}/autofill-session`,
        { reason: trimmedReason },
        getHeaders()
      );
      const session = res.data || {};
      const requestId = `af_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
      const hashTokenString = `LEAMSS-HASH:${session.autofill_token}`;

      setProtectedHashSession({
        hashValue: hashTokenString,
        allowedOrigin: session.allowed_origin || '',
        targetUrl: session.target_url || '',
        portalName: session.portal_name || selectedVaultToCheckout?.portal_name || 'Government Portal',
      });
      setHashCountdown(session.expires_in_seconds || 120);

      // Copy ONLY the single-use protected hash (NEVER the real password!)
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(hashTokenString).catch(() => {});
      }

      if (extensionReady) {
        window.postMessage(
          {
            type: 'LEAMSS_VAULT_REGISTER_HASH_SESSION',
            request_id: requestId,
            autofill_token: session.autofill_token,
            allowed_origin: session.allowed_origin,
            api_base: API,
            auth_token: localStorage.getItem('token') || '',
          },
          window.location.origin
        );
        setAutofillStatus({
          state: 'hash_ready',
          message: `Protected hash copied! Switch to ${session.allowed_origin} and press Cmd+V inside the Password field.`,
          allowedOrigin: session.allowed_origin || '',
        });
        toast.success(`Protected hash copied — paste (Cmd+V) into ${session.allowed_origin} password box`);
      } else {
        setAutofillStatus({
          state: 'warning',
          message:
            'Protected hash generated, but the silent LEAMSS Chrome Extension is not loaded yet. Load chrome-extension/ once in chrome://extensions so pasting on the Government Portal converts this hash into the real password.',
          allowedOrigin: session.allowed_origin || '',
        });
      }
      setAutofillLaunching(false);
    } catch (err) {
      setAutofillLaunching(false);
      const detail = err?.response?.data?.detail;
      const code = detail && typeof detail === 'object' ? detail.code : null;
      const msg = formatApiError(err, 'Failed to generate protected hash');
      setAutofillStatus({
        state: code === 'domain_not_whitelisted' ? 'blocked_domain' : 'error',
        message: msg,
        allowedOrigin: selectedVaultToCheckout?.portal_url || '',
      });
      toast.error(msg);
    }
  };

  // Issue Granular Temporary Grant
  const handleCreateGrant = async (e) => {
    e.preventDefault();
    if (!grantForm.permissions || grantForm.permissions.length === 0) {
      toast.error('Select at least one permitted action');
      return;
    }
    try {
      await axios.post(`${API}/case-workspace/${caseId}/grants`, {
        ...grantForm,
        case_id: caseId,
        duration_hours: grantForm.expires_in_hours
      }, getHeaders());
      toast.success('Temporary access grant issued');
      setNewGrantOpen(false);
      setGrantForm({
        user_id: '',
        role_granted: 'reviewer',
        resource_scope: 'case',
        reason: '',
        expires_in_hours: 24,
        permissions: ['case.view', 'document.preview']
      });
      loadWorkspaceData();
    } catch (err) {
      const detail = err.response?.data?.detail;
      toast.error(typeof detail === 'string' ? detail : detail?.message || 'Failed to issue grant');
    }
  };

  // Revoke Temporary Grant
  const handleRevokeGrant = async (grantId) => {
    try {
      await axios.post(`${API}/case-workspace/${caseId}/grants/${grantId}/revoke`, {
        reason: 'Revoked by authorized case administrator'
      }, getHeaders());
      toast.success('Access grant revoked immediately on backend');
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to revoke grant'));
    }
  };

  // Reassign Case Manager (Reusing Canonical Workflow)
  const handleReassignManager = async (e) => {
    e.preventDefault();
    if (!reassignManagerId) {
      toast.error('Select a case manager');
      return;
    }
    try {
      const res = await axios.post(`${API}/case-workspace/${caseId}/reassign-manager`, {
        new_case_manager_id: reassignManagerId,
        reason: reassignReason || 'Administrative reassignment'
      }, getHeaders());
      toast.success(res.data.message || 'Case manager reassigned');
      setReassignOpen(false);
      setReassignManagerId('');
      setReassignReason('');
      loadWorkspaceData();
      if (onUpdate) onUpdate();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to reassign case manager'));
    }
  };

  // Submit Sensitive Access Request
  const handleCreateAccessRequest = async (e) => {
    e.preventDefault();
    const trimmedReason = (requestForm.reason || '').trim();
    if (trimmedReason.length < 5) {
      toast.error('Please enter a Business Justification Reason (at least 5 characters).');
      return;
    }
    const trimmedResourceId = (requestForm.resource_id || '').trim();
    if (!trimmedResourceId) {
      toast.error('Please enter a Target Resource Identifier.');
      return;
    }
    try {
      await axios.post(`${API}/case-workspace/${caseId}/access-requests`, {
        ...requestForm,
        resource_id: trimmedResourceId,
        reason: trimmedReason,
        requested_duration_hours: Math.min(168, Math.max(1, Number(requestForm.requested_duration_hours) || 24)),
        case_id: caseId
      }, getHeaders());
      toast.success('Access request submitted for Case Head / Admin review');
      setNewRequestOpen(false);
      setRequestForm({
        action: 'identifier.reveal',
        resource_id: '',
        resource_name: '',
        reason: '',
        requested_duration_hours: 24
      });
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to submit access request'));
    }
  };

  // Decide Access Request (Approve / Reject)
  const handleDecideRequest = async () => {
    if (!selectedRequestToDecide) return;
    try {
      await axios.post(`${API}/case-workspace/${caseId}/access-requests/${selectedRequestToDecide.id}/decision`, {
        decision: decisionType,
        notes: decisionNotes
      }, getHeaders());
      toast.success(`Access request marked as ${decisionType}`);
      setDecisionModalOpen(false);
      setSelectedRequestToDecide(null);
      setDecisionNotes('');
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to update access request'));
    }
  };

  const normalizeForwardList = (list = [], extraRaw = '') => {
    const merged = [];
    const rawItems = [...(Array.isArray(list) ? list : [])];
    if (extraRaw && String(extraRaw).trim()) {
      rawItems.push(...String(extraRaw).split(','));
    }
    rawItems.forEach((item) => {
      const cleaned = String(item || '').trim().toLowerCase();
      if (cleaned && !merged.includes(cleaned)) {
        merged.push(cleaned);
      }
    });
    return merged;
  };

  const addForwardRecipient = (setter, emailValue) => {
    const cleaned = String(emailValue || '').trim().toLowerCase();
    if (!cleaned) return;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleaned)) {
      toast.error(`Please enter a valid email address: ${cleaned}`);
      return;
    }
    setter((prev) => {
      const current = Array.isArray(prev.forward_to_emails) ? prev.forward_to_emails : [];
      if (current.includes(cleaned)) {
        return { ...prev, new_forward_email: '' };
      }
      return {
        ...prev,
        forward_to_emails: [...current, cleaned],
        new_forward_email: '',
      };
    });
  };

  const removeForwardRecipient = (setter, emailToRemove) => {
    setter((prev) => ({
      ...prev,
      forward_to_emails: (prev.forward_to_emails || []).filter((e) => e !== emailToRemove),
    }));
  };

  const generateStrongMailboxPassword = () => {
    const upper = 'ABCDEFGHJKLMNPQRSTUVWXYZ';
    const lower = 'abcdefghijkmnopqrstuvwxyz';
    const digits = '23456789';
    const symbols = '@#$%&*!';
    const all = upper + lower + digits + symbols;
    const pick = (s) => s[Math.floor(Math.random() * s.length)];
    let chars = [pick(upper), pick(upper), pick(lower), pick(lower), pick(digits), pick(digits), pick(symbols)];
    while (chars.length < 14) chars.push(pick(all));
    return chars.sort(() => Math.random() - 0.5).join('');
  };

  const buildDefaultMailboxAddress = () => {
    const combinedName = [caseData?.first_name, caseData?.last_name].filter(Boolean).join(' ').trim();
    const rawName = (caseData?.applicant_name || caseData?.client_name || combinedName || overview?.client_name || '').trim();
    const cleanPart = (val) =>
      String(val || '')
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9._-]+/g, '')
        .replace(/\.+/g, '.')
        .replace(/^\.+|\.+$/g, '');
    const parts = rawName.split(/\s+/).map(cleanPart).filter(Boolean);
    const localPart = parts.length > 0 ? parts.join('.') : 'client';
    const domain = String(workspaceSummary?.case_domain || 'cases.leamss.com')
      .trim()
      .toLowerCase()
      .replace(/^@+/, '');
    return `${localPart}@${domain || 'cases.leamss.com'}`;
  };

  // Open Allocate Client Case Mailbox modal (Admin & Case Head only)
  const openAllocateMailboxModal = () => {
    const initialEmails = assignedCmEmails.length > 0
      ? [...assignedCmEmails]
      : (assignedCmEmail ? [assignedCmEmail] : []);
    setAllocateMailboxForm({
      custom_address: buildDefaultMailboxAddress(),
      workspace_group_email: '',
      forward_to_emails: initialEmails,
      new_forward_email: '',
      forwarding_enabled: true,
      legacy_addresses_text: caseData?.client_email || '',
      mailbox_password: generateStrongMailboxPassword(),
    });
    setAllocateMailboxOpen(true);
  };

  // Create Case Mailbox on Amazon SES + Standalone Chrome Webmail (Admin & Case Head only)
  const handleCreateMailbox = async (e) => {
    if (e && e.preventDefault) e.preventDefault();
    setSavingMailboxConfig(true);
    try {
      const nameParts = (caseData?.applicant_name || caseData?.client_name || 'Applicant').trim().split(' ');
      const first = nameParts[0] || 'Applicant';
      const last = nameParts.slice(1).join(' ') || '';
      const legacy = (allocateMailboxForm.legacy_addresses_text || '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const forwardRecipients = normalizeForwardList(
        allocateMailboxForm.forward_to_emails,
        allocateMailboxForm.new_forward_email
      );

      await axios.post(
        `${API}/case-workspace/${caseId}/mailbox`,
        {
          applicant_id: 'PA',
          first_name: first,
          last_name: last,
          legacy_addresses: legacy,
          custom_domain: workspaceSummary?.case_domain || 'cases.leamss.com',
          custom_address: allocateMailboxForm.custom_address?.trim() || null,
          forward_to_email: forwardRecipients[0] || null,
          forward_to_emails: forwardRecipients,
          forwarding_enabled: Boolean(allocateMailboxForm.forwarding_enabled),
          mailbox_password: allocateMailboxForm.mailbox_password?.trim() || null,
        },
        getHeaders()
      );

      toast.success('Client Case Mailbox created & Chrome Webmail password encrypted in Vault!');
      setAllocateMailboxOpen(false);
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to allocate mailbox'));
    } finally {
      setSavingMailboxConfig(false);
    }
  };

  // Open Edit Case Manager Forwarding modal (Admin & Case Head only)
  const openEditForwardingModal = (mb) => {
    const initialList = normalizeForwardList(
      Array.isArray(mb.forward_to_emails) && mb.forward_to_emails.length > 0
        ? mb.forward_to_emails
        : (Array.isArray(mb.effective_forward_to_emails) && mb.effective_forward_to_emails.length > 0
            ? mb.effective_forward_to_emails
            : assignedCmEmails),
      mb.forward_to_email || mb.effective_forward_to_email || ''
    );
    setEditForwardingForm({
      mailbox_id: mb.id,
      address: mb.address || '',
      forward_to_emails: initialList,
      new_forward_email: '',
      forwarding_enabled: mb.forwarding_enabled !== false,
      workspace_group_email: mb.workspace_group_email || '',
      legacy_addresses_text: Array.isArray(mb.legacy_addresses) ? mb.legacy_addresses.join(', ') : '',
      status: mb.status || 'active',
      mailbox_password: '',
      has_mailbox_password: Boolean(mb.has_mailbox_password),
    });
    setEditForwardingOpen(true);
  };

  const handleSaveForwarding = async (e) => {
    e.preventDefault();
    if (!editForwardingForm.mailbox_id) return;
    setSavingMailboxConfig(true);
    try {
      const legacy = (editForwardingForm.legacy_addresses_text || '')
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean);
      const forwardRecipients = normalizeForwardList(
        editForwardingForm.forward_to_emails,
        editForwardingForm.new_forward_email
      );

      await axios.patch(
        `${API}/case-workspace/${caseId}/mailbox/${editForwardingForm.mailbox_id}`,
        {
          address: editForwardingForm.address?.trim() || null,
          forward_to_email: forwardRecipients[0] || '',
          forward_to_emails: forwardRecipients,
          forwarding_enabled: Boolean(editForwardingForm.forwarding_enabled),
          legacy_addresses: legacy,
          status: editForwardingForm.status,
          mailbox_password: editForwardingForm.mailbox_password?.trim() || null,
        },
        getHeaders()
      );
      toast.success('Client Case Mailbox & Case Manager forwarding settings updated');
      setEditForwardingOpen(false);
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to update mailbox forwarding'));
    } finally {
      setSavingMailboxConfig(false);
    }
  };

  // Reveal standalone Chrome Webmail login credentials (Admin & Case Head reveal password; all Case Managers can launch /webmail)
  const handleRevealWebmailLogin = async (mb) => {
    setWebmailCreds(null);
    setShowWebmailPwd(false);
    if (!canManageMailbox) {
      setWebmailCreds({
        address: mb?.address || '',
        password: null,
        viewOnly: true,
      });
      setWebmailLoginOpen(true);
      return;
    }
    setRevealingWebmail(true);
    try {
      const res = await axios.post(
        `${API}/case-workspace/${caseId}/mailbox/${mb.id}/reveal-webmail-credentials`,
        { reason: 'Admin / Case Head standalone Chrome webmail login' },
        getHeaders()
      );
      setWebmailCreds(res.data?.credentials || null);
      setWebmailLoginOpen(true);
    } catch (err) {
      toast.error(formatApiError(err, 'Set a standalone webmail password in Edit Forwarding first'));
    } finally {
      setRevealingWebmail(false);
    }
  };

  // Open Amazon SES Settings modal (Admin only)
  const openWorkspaceSettingsModal = async () => {
    if (!canConfigureSes) return;
    try {
      const res = await axios.get(`${API}/case-mailbox/ses-config`, getHeaders());
      const cfg = res.data || {};
      setWorkspaceConfigForm({
        case_domain: cfg.case_domain || 'cases.leamss.com',
        aws_region: cfg.aws_region || 'eu-west-1',
        s3_bucket: cfg.s3_bucket || '',
        s3_prefix: cfg.s3_prefix || 'inbound/',
        aws_access_key_id: cfg.aws_access_key_id || '',
        aws_secret_access_key: '',
        has_aws_secret: Boolean(cfg.has_aws_secret),
        ses_configuration_set: cfg.ses_configuration_set || '',
        sync_enabled: cfg.sync_enabled !== false,
        default_forward_enabled: cfg.default_forward_enabled !== false,
        default_forward_to_emails_text: Array.isArray(cfg.default_forward_to_emails)
          ? cfg.default_forward_to_emails.join(', ')
          : '',
      });
    } catch (err) {
      toast.error(formatApiError(err, 'Unable to load Amazon SES settings'));
    }
    setWorkspaceSettingsOpen(true);
  };

  const handleSaveWorkspaceConfig = async (e) => {
    e.preventDefault();
    setSavingMailboxConfig(true);
    try {
      const parsedDefaultFwds = String(workspaceConfigForm.default_forward_to_emails_text || '')
        .split(/[\s,;]+/)
        .map((s) => s.trim().toLowerCase())
        .filter((s) => s && s.includes('@'));
      await axios.put(
        `${API}/case-mailbox/ses-config`,
        {
          provider: 'amazon_ses',
          case_domain: workspaceConfigForm.case_domain,
          aws_region: workspaceConfigForm.aws_region,
          s3_bucket: workspaceConfigForm.s3_bucket,
          s3_prefix: workspaceConfigForm.s3_prefix || 'inbound/',
          aws_access_key_id: workspaceConfigForm.aws_access_key_id || null,
          aws_secret_access_key: workspaceConfigForm.aws_secret_access_key || null,
          ses_configuration_set: workspaceConfigForm.ses_configuration_set || '',
          sync_enabled: Boolean(workspaceConfigForm.sync_enabled),
          default_forward_enabled: Boolean(workspaceConfigForm.default_forward_enabled),
          default_forward_to_emails: parsedDefaultFwds,
        },
        getHeaders()
      );
      toast.success('Amazon SES + S3 settings saved (AWS Secret Key encrypted in Vault)');
      setWorkspaceConfigForm((prev) => ({
        ...prev,
        aws_secret_access_key: '',
        has_aws_secret: prev.has_aws_secret || Boolean(prev.aws_secret_access_key),
      }));
      setWorkspaceSettingsOpen(false);
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to save Amazon SES settings'));
    } finally {
      setSavingMailboxConfig(false);
    }
  };

  const handleSyncGoogleWorkspace = async () => {
    setSyncingWorkspace(true);
    try {
      const res = await axios.post(`${API}/case-mailbox/ses-sync`, {}, getHeaders());
      const d = res.data || {};
      toast.success(
        `Amazon SES / S3 sync complete: ${d.ingested || 0} new email(s) filed, ${d.forwarded_count || 0} forwarded to Case Managers`
      );
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Amazon SES / S3 sync failed'));
    } finally {
      setSyncingWorkspace(false);
    }
  };

  // Switch Inbox / Sent / Drafts folder
  const handleSwitchFolder = async (folder) => {
    setEmailFolder(folder);
    await fetchMailboxEmails(folder);
  };

  // Open & Decrypt Email Detail (with Vault OTP redaction & audit)
  const handleOpenEmail = async (emailItem) => {
    try {
      const res = await axios.get(`${API}/case-workspace/${caseId}/emails/${emailItem.id}`, getHeaders());
      setSelectedEmail(res.data);
      setEmailDetailModalOpen(true);
      // Refresh list to update unread badge
      fetchMailboxEmails(emailFolder);
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to load email details'));
    }
  };

  // Save Draft to Case Drafts folder
  const handleSaveDraft = async (e) => {
    e.preventDefault();
    setSavingDraft(true);
    try {
      const toList = draftForm.to.split(',').map((s) => s.trim()).filter(Boolean);
      const ccList = draftForm.cc.split(',').map((s) => s.trim()).filter(Boolean);
      await axios.post(`${API}/case-workspace/${caseId}/emails/drafts`, {
        to: toList,
        cc: ccList,
        subject: draftForm.subject,
        body: draftForm.body,
      }, getHeaders());
      toast.success('Draft saved securely to Case Drafts folder');
      setDraftModalOpen(false);
      setDraftForm({ to: '', cc: '', subject: '', body: '' });
      setEmailFolder('drafts');
      await fetchMailboxEmails('drafts');
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to save draft'));
    } finally {
      setSavingDraft(false);
    }
  };

  // Delete Draft
  const handleDeleteDraft = async (draftId, e) => {
    e.stopPropagation();
    try {
      await axios.delete(`${API}/case-workspace/${caseId}/emails/drafts/${draftId}`, getHeaders());
      toast.success('Draft deleted');
      await fetchMailboxEmails('drafts');
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to delete draft'));
    }
  };

  // Prompt 4D: Open Compose / Reply / Reply-All / Forward Modal
  const openComposeModal = (mode = 'new', parentEmail = null) => {
    const myAddr = (caseMailboxes[0]?.address || '').toLowerCase();
    const extractAddr = (raw) => {
      const m = String(raw || '').match(/[\w.+-]+@[\w.-]+\.\w+/);
      return m ? m[0].toLowerCase() : '';
    };

    if (mode === 'new' || !parentEmail) {
      setComposeForm({
        mode: 'new',
        to: '',
        cc: '',
        subject: '',
        body: '',
        parent_email_id: null,
        document_ids: [],
        include_signature: true,
      });
    } else if (mode === 'reply' || mode === 'reply_all') {
      const fromAddr = extractAddr(parentEmail.from);
      const origTo = (parentEmail.to || []).map(extractAddr).filter(Boolean);
      const origCc = (parentEmail.cc || []).map(extractAddr).filter(Boolean);
      const primaryTo = (fromAddr && fromAddr !== myAddr) ? [fromAddr] : origTo.filter((a) => a !== myAddr);
      let ccList = [];
      if (mode === 'reply_all') {
        ccList = Array.from(new Set([...origTo, ...origCc, fromAddr])).filter(
          (a) => a && a !== myAddr && !primaryTo.includes(a)
        );
      }
      const rawSubj = parentEmail.subject || '';
      const replySubj = rawSubj.toLowerCase().startsWith('re:') ? rawSubj : `Re: ${rawSubj}`;
      setComposeForm({
        mode,
        to: primaryTo.join(', '),
        cc: ccList.join(', '),
        subject: replySubj,
        body: '',
        parent_email_id: parentEmail.id,
        document_ids: [],
        include_signature: true,
      });
    } else if (mode === 'forward') {
      const rawSubj = parentEmail.subject || '';
      const fwdSubj = rawSubj.toLowerCase().startsWith('fwd:') ? rawSubj : `Fwd: ${rawSubj}`;
      setComposeForm({
        mode: 'forward',
        to: '',
        cc: '',
        subject: fwdSubj,
        body: '',
        parent_email_id: parentEmail.id,
        document_ids: [],
        include_signature: true,
      });
    }
    setEmailDetailModalOpen(false);
    setComposeModalOpen(true);
  };

  // Prompt 4D: Send Outbound Email from Case Mailbox (DKIM signed + RFC 5322 threaded)
  const handleSendEmail = async (e) => {
    e.preventDefault();
    setComposeSending(true);
    try {
      const toList = composeForm.to.split(',').map((s) => s.trim()).filter(Boolean);
      const ccList = composeForm.cc.split(',').map((s) => s.trim()).filter(Boolean);
      const res = await axios.post(
        `${API}/case-workspace/${caseId}/emails/send`,
        {
          mode: composeForm.mode,
          to: toList,
          cc: ccList,
          subject: composeForm.subject,
          body: composeForm.body,
          parent_email_id: composeForm.parent_email_id,
          document_ids: composeForm.document_ids,
          include_signature: composeForm.include_signature,
        },
        getHeaders()
      );
      toast.success(`Email sent from ${res.data?.email?.from} (DKIM signed & logged)!`);
      if (res.data?.quota) {
        setSendQuota((prev) => ({ ...(prev || {}), ...res.data.quota }));
      }
      setComposeModalOpen(false);
      setEmailFolder('sent');
      await fetchMailboxEmails('sent');
    } catch (err) {
      const detail = err.response?.data?.detail;
      toast.error(detail?.message || detail || 'Failed to send email');
    } finally {
      setComposeSending(false);
    }
  };

  // Prompt 4E: Import Old Emails (Google Takeout MBOX archive per case)
  const handleCaseMboxImport = async (e) => {
    e.preventDefault();
    if (!mboxImportFile) {
      toast.error('Please select a Google Takeout .mbox file');
      return;
    }
    setMboxImporting(true);
    setMboxImportReport(null);
    try {
      const fd = new FormData();
      fd.append('file', mboxImportFile);
      const res = await axios.post(`${API}/case-workspace/${caseId}/mailbox/import-mbox`, fd, {
        headers: {
          Authorization: `Bearer ${localStorage.getItem('token')}`,
          'Content-Type': 'multipart/form-data',
        },
      });
      setMboxImportReport(res.data?.job);
      toast.success(`Imported ${res.data?.job?.imported_count || 0} historical emails (${res.data?.job?.duplicate_count || 0} duplicates skipped)!`);
      await fetchMailboxEmails('inbox');
    } catch (err) {
      toast.error(formatApiError(err, 'MBOX import failed'));
    } finally {
      setMboxImporting(false);
    }
  };

  // Save Clean Email Attachment to Case Documents (1-click promotion)
  const handleSaveAttachmentToDocs = async (emailId, att) => {
    setSavingAttachmentId(att.id);
    try {
      const res = await axios.post(
        `${API}/case-workspace/${caseId}/emails/${emailId}/attachments/${att.id}/save-to-documents`,
        {
          document_type: selectedEmail?.category || 'government_correspondence',
          step_name: 'Case Mailbox Correspondence',
          notes: `Saved from email: ${selectedEmail?.subject || ''}`,
        },
        getHeaders()
      );
      toast.success(res.data?.already_saved ? 'Attachment already saved to Case Documents' : `"${att.filename}" saved to Case Documents!`);
      // Update selected email attachments state immediately
      const docId = res.data?.document?.id;
      setSelectedEmail((prev) => prev ? {
        ...prev,
        attachments: (prev.attachments || []).map((a) => a.id === att.id ? { ...a, saved_as_document_id: docId || 'saved' } : a),
      } : prev);
      if (onUpdate) onUpdate();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to save attachment'));
    } finally {
      setSavingAttachmentId(null);
    }
  };

  // View inline or Download Clean Email Attachment inside Case Mailbox
  const handleMailboxAttachment = async (emailId, att, inline = false) => {
    if (!caseId || !emailId || !att?.id) return;
    try {
      const response = await axios.get(
        `${API}/case-workspace/${caseId}/emails/${emailId}/attachments/${att.id}?inline=${inline ? 'true' : 'false'}`,
        { ...getHeaders(), responseType: 'blob' }
      );
      const contentType = response.headers['content-type'] || att.content_type || 'application/octet-stream';
      const blob = new Blob([response.data], { type: contentType });
      const url = window.URL.createObjectURL(blob);
      if (inline) {
        window.open(url, '_blank', 'noopener,noreferrer');
      } else {
        const link = document.createElement('a');
        link.href = url;
        link.setAttribute('download', att.filename || 'attachment');
        document.body.appendChild(link);
        link.click();
        link.remove();
        toast.success('Attachment downloaded');
      }
    } catch (err) {
      toast.error(inline ? 'Failed to view attachment' : 'Failed to download attachment');
    }
  };

  // Share single official letter to Client Portal
  const handleShareToClient = async () => {
    if (!selectedEmail) return;
    setSharingEmail(true);
    try {
      const res = await axios.post(
        `${API}/case-workspace/${caseId}/emails/${selectedEmail.id}/share-to-client`,
        { share_note: shareNote, include_attachments: true },
        getHeaders()
      );
      toast.success('Official letter shared to Client Portal!');
      setSelectedEmail((prev) => prev ? { ...prev, shared_to_client: true, shared_at: res.data?.shared_at, share_note: shareNote } : prev);
      setShareModalOpen(false);
      setShareNote('');
      fetchMailboxEmails(emailFolder);
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to share letter'));
    } finally {
      setSharingEmail(false);
    }
  };

  // Open Audited Codes Panel Reveal Modal
  const handleOpenCodeReveal = (codeItem) => {
    setSelectedCodeToReveal(codeItem);
    setCodeRevealReason('');
    setRevealedCodeData(null);
    setTierABlockedInfo(null);
    setCodeRevealCountdown(0);
    setCodeRevealModalOpen(true);
  };

  // Submit Audited OTP Code Reveal (enforces Vault Tier rules)
  const handleSubmitCodeReveal = async (e) => {
    e.preventDefault();
    if (!selectedCodeToReveal || codeRevealReason.trim().length < 3) {
      toast.error('Please enter a brief operational reason (at least 3 characters)');
      return;
    }
    setRevealingCode(true);
    setTierABlockedInfo(null);
    try {
      const res = await axios.post(
        `${API}/case-workspace/${caseId}/codes/${selectedCodeToReveal.id}/reveal`,
        { reason: codeRevealReason.trim() },
        getHeaders()
      );
      setRevealedCodeData(res.data);
      setCodeRevealCountdown(res.data?.display_ttl_seconds || 60);
      toast.success('Code revealed and recorded in audit log');
      fetchMailboxEmails(emailFolder);
    } catch (err) {
      const detail = err.response?.data?.detail;
      if (err.response?.status === 403 && detail?.error === 'tier_a_approval_required') {
        setTierABlockedInfo(detail);
        toast.error('Vault Tier A approval required from Case Head or Admin');
      } else {
        toast.error(detail?.message || detail || 'Code reveal denied');
      }
    } finally {
      setRevealingCode(false);
    }
  };

  // 1-Click Request Tier A Approval for Coordinator
  const handleRequestTierAApproval = async () => {
    if (!selectedCodeToReveal) return;
    try {
      await axios.post(`${API}/case-workspace/${caseId}/access-requests`, {
        action: 'case.mail.reveal_code_tier_a',
        resource_id: selectedCodeToReveal.id,
        resource_name: `${selectedCodeToReveal.portal_name} Tier A Login Code`,
        reason: codeRevealReason.trim() || 'Operational Tier A login code verification required',
        requested_duration_hours: 4,
      }, getHeaders());
      toast.success('Tier A approval request submitted to Case Head / Admin!');
      setCodeRevealModalOpen(false);
      loadWorkspaceData();
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to submit Tier A approval request'));
    }
  };

  // Simulate Inbound Email (Local Test Helper for Prompt 4B + 4C)
  const handleSimulateInbound = async (scenarioType) => {
    setSimulatingEmail(true);
    try {
      const mbAddr = scenarioType === 'unmatched_triage'
        ? 'unknown.external.sender@cases.leamss.com'
        : (caseMailboxes[0]?.address || `applicant.${caseData?.case_id || 'test'}@cases.leamss.com`);

      let fromAddr = 'Department of Home Affairs <noreply@homeaffairs.gov.au>';
      let subject = 'SkillSelect - Invitation to Apply for Subclass 190';
      let body = 'You are invited to lodge an application for a Skilled Nominated (subclass 190) visa within 60 days. Your EOI reference has been selected.';
      let includeAttachment = false;

      if (scenarioType === 'invitation') {
        includeAttachment = true;
      } else if (scenarioType === 'login_code') {
        const randCode = Math.floor(100000 + Math.random() * 900000);
        subject = 'Your Department of Home Affairs ImmiAccount Verification Code';
        body = `Your one-time security verification code is ${randCode}. This code expires in 15 minutes. Never share this code with anyone.`;
      } else if (scenarioType === 'login_code_tier_b') {
        const randCode = Math.floor(100000 + Math.random() * 900000);
        fromAddr = 'VETASSESS Portal <noreply@vetassess.com.au>';
        subject = 'VETASSESS Portal Verification Code';
        body = `Your VETASSESS one-time verification code is ${randCode}. Valid for 15 minutes.`;
      } else if (scenarioType === 'rfi') {
        subject = 'ImmiAccount - Request for Further Information (s56)';
        body = 'A Request for Information (s56) has been issued for your application. Please submit proof of overseas employment within 28 days.';
        includeAttachment = true;
      } else if (scenarioType === 'roi') {
        fromAddr = 'Live in Melbourne <skilled@liveinmelbourne.vic.gov.au>';
        subject = 'Victoria State Nomination - Registration of Interest Selected';
        body = 'Congratulations, your Registration of Interest (ROI) has been selected for invitation to apply for Victorian visa nomination.';
      } else if (scenarioType === 'receipt') {
        subject = 'Department of Home Affairs - Receipt for Payment';
        body = 'This is your official receipt for payment confirmation of visa application charge AUD 4,765.00.';
        includeAttachment = true;
      } else if (scenarioType === 'expiry') {
        subject = 'SkillSelect EOI Expiring Soon - Expiry Notice';
        body = 'Your SkillSelect Expression of Interest is about to expire in 14 days. Please log in to review before it expires.';
      } else if (scenarioType === 'unmatched_triage') {
        fromAddr = 'Migration Office <info@migration.gov.au>';
        subject = 'General Correspondence – Unmatched Reference';
        body = 'This email has no matching case mailbox address or reference number and will route to the Admin / Case Head Triage Queue.';
      }

      let rawMime = '';
      if (includeAttachment) {
        const boundary = `----LEAMSS_SIM_${Date.now()}`;
        const attName = scenarioType === 'rfi' ? 'Section56_RFI_Notice.pdf' : scenarioType === 'receipt' ? 'Payment_Receipt.pdf' : 'SkillSelect_190_Invitation_Letter.pdf';
        const attB64 = btoa(`%PDF-1.4\nOfficial LEAMSS Test Document: ${attName}\nGenerated for Prompt 4C verification.\n`);
        rawMime = `From: ${fromAddr}\r\nTo: ${mbAddr}\r\nSubject: ${subject}\r\nDate: ${new Date().toUTCString()}\r\nMessage-ID: <sim-${Date.now()}@homeaffairs.gov.au>\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary="${boundary}"\r\n\r\n--${boundary}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n${body}\r\n--${boundary}\r\nContent-Type: application/pdf; name="${attName}"\r\nContent-Disposition: attachment; filename="${attName}"\r\nContent-Transfer-Encoding: base64\r\n\r\n${attB64}\r\n--${boundary}--\r\n`;
      } else {
        rawMime = `From: ${fromAddr}\r\nTo: ${mbAddr}\r\nSubject: ${subject}\r\nDate: ${new Date().toUTCString()}\r\nMessage-ID: <sim-${Date.now()}@homeaffairs.gov.au>\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n${body}\r\n`;
      }

      const base64Mime = btoa(rawMime);

      const res = await axios.post(`${API}/case-mailbox/webhook/inbound`, {
        raw_mime_base64: base64Mime,
        test_bypass: true,
      });

      const r = res.data?.result;
      if (scenarioType === 'unmatched_triage') {
        toast.success('Unmatched email routed to Team Mailbox -> Triage Queue!');
      } else {
        toast.success(`Delivered & recognized as "${(r?.category || scenarioType).replace('_', ' ')}"! Timeline/Task/My Today updated.`);
      }
      setSimulateModalOpen(false);
      await fetchMailboxEmails('inbox');
    } catch (err) {
      toast.error(formatApiError(err, 'Simulation failed'));
    } finally {
      setSimulatingEmail(false);
    }
  };

  // SkillSelect Pre-Import Checklist
  const handleOpenChecklist = async (app) => {
    setChecklistLoading(true);
    setChecklistModalOpen(true);
    try {
      const res = await axios.get(`${API}/case-workspace/${caseId}/applications/${app.id}/import-checklist`, getHeaders());
      setChecklistData(res.data);
    } catch (err) {
      toast.error(formatApiError(err, 'Failed to fetch import checklist'));
      setChecklistModalOpen(false);
    } finally {
      setChecklistLoading(false);
    }
  };

  const isDuplicateApp = newAppOpen && checkDuplicateApplication(appForm);
  const callerAuth = peopleData?.caller_authorization;

  return (
    <div className="space-y-6" data-testid="case-workspace-panel">
      {/* HEADER: CASE LIFECYCLE & EVIDENCE-BASED SECURITY INDICATORS */}
      <Card className="p-5 border-l-4 border-l-[#1F4D44] bg-white shadow-xs">
        <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
          <div>
            <div className="flex items-center gap-2">
              <h3 className="text-lg font-bold text-gray-900 tracking-tight">Case Security & Multi-App Workspace</h3>
              <Badge className="bg-[#1F4D44] text-white text-xs">Case-Centred Controls</Badge>
            </div>
            <p className="text-xs text-slate-500 mt-1">
              Active Case: <span className="font-semibold text-slate-800">{caseData?.case_number || caseId}</span> • Client: <span className="font-semibold text-slate-800">{caseData?.client_name || 'Client'}</span>
            </p>
          </div>

          <div className="flex flex-col sm:flex-row items-start sm:items-center gap-2">
            <div>
              <Label className="text-xs text-slate-600 block mb-1 font-medium">Overall Case Stage:</Label>
              <Select
                value={overview?.case?.lifecycle_state || caseData?.lifecycle_state || 'intake'}
                onValueChange={handleLifecycleChange}
              >
                <SelectTrigger className="w-[230px] h-9 text-xs bg-slate-50 border-slate-300">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {LIFECYCLE_STATES.map((s) => (
                    <SelectItem key={s.value} value={s.value} className="text-xs">
                      {s.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <Button
              size="sm"
              variant="outline"
              onClick={loadWorkspaceData}
              disabled={loading}
              className="h-9 text-xs mt-auto"
            >
              <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </div>
        </div>

        {/* EVIDENCE-BASED ACCESS & CONFIGURATION STATUS (NO DECORATIVE BADGES) */}
        <div className="mt-4 pt-3 border-t border-slate-200 grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
          <div className="p-2 rounded bg-slate-50 border border-slate-200">
            <div className="flex items-center gap-1.5 font-semibold text-slate-800">
              <ShieldCheck className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
              <span>Access Control</span>
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">Role & Assignment Enforced (Deny-by-default)</p>
          </div>

          <div className="p-2 rounded bg-slate-50 border border-slate-200">
            <div className="flex items-center gap-1.5 font-semibold text-slate-800">
              <Lock className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
              <span>Credential Vault</span>
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">Local AES-256 GCM authenticated encryption</p>
          </div>

          <div className="p-2 rounded bg-slate-50 border border-slate-200">
            <div className="flex items-center gap-1.5 font-semibold text-slate-800">
              <FileText className="h-3.5 w-3.5 text-blue-600 shrink-0" />
              <span>Audit Repository</span>
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">Immutable checkout & unmask event logging</p>
          </div>

          <div className="p-2 rounded bg-slate-50 border border-slate-200">
            <div className="flex items-center gap-1.5 font-semibold text-slate-800">
              <Eye className="h-3.5 w-3.5 text-amber-600 shrink-0" />
              <span>Identifier Masking</span>
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">Masked by default; audited unmasking</p>
          </div>
        </div>
      </Card>

      {/* WORKSPACE SUB-NAVIGATION TABS */}
      <div className="flex border-b border-slate-200 gap-1 overflow-x-auto pb-px">
        <button
          onClick={() => setActiveSubTab('applications')}
          className={`flex items-center gap-2 px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap ${
            activeSubTab === 'applications'
              ? 'border-[#1F4D44] text-[#1F4D44] bg-emerald-50/40 rounded-t'
              : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <Briefcase className="h-4 w-4" />
          Multi-Application Register
          <Badge variant="secondary" className="ml-1 text-xs px-1.5 py-0">
            {applications.length}
          </Badge>
        </button>

        <button
          onClick={() => setActiveSubTab('people')}
          className={`flex items-center gap-2 px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap ${
            activeSubTab === 'people'
              ? 'border-[#1F4D44] text-[#1F4D44] bg-emerald-50/40 rounded-t'
              : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <Users className="h-4 w-4" />
          People & Permissions
          <Badge variant="secondary" className="ml-1 text-xs px-1.5 py-0">
            {grants.filter(g => !g.revoked_at && (!g.expires_at || new Date(g.expires_at) > new Date())).length} Grants
          </Badge>
        </button>

        <button
          onClick={() => setActiveSubTab('requests')}
          className={`flex items-center gap-2 px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap ${
            activeSubTab === 'requests'
              ? 'border-[#1F4D44] text-[#1F4D44] bg-emerald-50/40 rounded-t'
              : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <ShieldAlert className="h-4 w-4" />
          Access Requests & Approvals
          {accessRequests.filter(r => r.status === 'pending').length > 0 && (
            <Badge className="ml-1 bg-amber-500 text-white text-xs px-1.5 py-0">
              {accessRequests.filter(r => r.status === 'pending').length}
            </Badge>
          )}
        </button>

        <button
          onClick={() => setActiveSubTab('vault')}
          className={`flex items-center gap-2 px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap ${
            activeSubTab === 'vault'
              ? 'border-[#1F4D44] text-[#1F4D44] bg-emerald-50/40 rounded-t'
              : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <KeyRound className="h-4 w-4" />
          Credential Vault
          <Badge variant="secondary" className="ml-1 text-xs px-1.5 py-0">
            {vaultEntries.length}
          </Badge>
        </button>

        <button
          onClick={() => setActiveSubTab('emails')}
          className={`flex items-center gap-2 px-4 py-2.5 text-sm font-semibold border-b-2 transition-all whitespace-nowrap ${
            activeSubTab === 'emails'
              ? 'border-[#1F4D44] text-[#1F4D44] bg-emerald-50/40 rounded-t'
              : 'border-transparent text-slate-600 hover:text-slate-900'
          }`}
        >
          <Mail className="h-4 w-4" />
          Case Mailbox & Codes
          {caseEmails.length > 0 && (
            <Badge className="ml-1 bg-emerald-600 text-white text-xs px-1.5 py-0">
              {caseEmails.length}
            </Badge>
          )}
        </button>
      </div>

      {/* ─────────────────────────────────────────────────────────────────────────────
          TAB 1: MULTI-APPLICATION REGISTER
          ───────────────────────────────────────────────────────────────────────────── */}
      {activeSubTab === 'applications' && (
        <Card className="p-6">
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3 mb-4">
            <div>
              <h4 className="font-bold text-gray-900 text-base">Multi-Application Register</h4>
              <p className="text-xs text-slate-500">
                Track distinct application streams (EOIs, State Nominations, Skills Assessments, Visa Lodgements). Sensitive identifiers are masked in list responses.
              </p>
            </div>
            <Button size="sm" onClick={openNewAppModal} className="bg-[#1F4D44] hover:bg-[#163832]">
              <Plus className="h-4 w-4 mr-1" /> Register Application
            </Button>
          </div>

          {applications.length === 0 ? (
            <div className="text-center py-10 bg-slate-50 rounded-lg border border-dashed border-slate-300">
              <Briefcase className="h-8 w-8 mx-auto text-slate-400 mb-2" />
              <p className="text-sm font-medium text-slate-700">No applications registered for this case</p>
              <p className="text-xs text-slate-500 mb-3">Add skills assessments, EOIs, state nominations, or visa lodgements.</p>
              <Button size="sm" variant="outline" onClick={openNewAppModal}>Register First Application</Button>
            </div>
          ) : (
            <div className="overflow-x-auto rounded border border-slate-200">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-100 text-slate-700 font-semibold uppercase tracking-wider text-[11px] border-b border-slate-200">
                  <tr>
                    <th className="py-2.5 px-3">Type</th>
                    <th className="py-2.5 px-3">Authority / State</th>
                    <th className="py-2.5 px-3">Subclass</th>
                    <th className="py-2.5 px-3">Reference Identifier</th>
                    <th className="py-2.5 px-3">Status</th>
                    <th className="py-2.5 px-3">Points</th>
                    <th className="py-2.5 px-3">Submission Date</th>
                    <th className="py-2.5 px-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 bg-white">
                  {applications.map((app) => {
                    const isRevealed = !!revealedIdentifiers[app.id];
                    const hasProtectedId = Boolean(app.masked_identifier || app.masked_new_eoi_id || app.masked_legacy_eoi_id);
                    const maskedRef = app.masked_identifier || app.masked_new_eoi_id || app.masked_legacy_eoi_id || '—';
                    const displayedRef = isRevealed ? revealedIdentifiers[app.id] : maskedRef;

                    return (
                      <tr key={app.id} className="hover:bg-slate-50/80 transition-colors">
                        <td className="py-3 px-3 font-semibold text-slate-900">
                          <span className={app.application_type === 'other' && app.custom_application_type ? '' : 'capitalize'}>
                            {formatApplicationTypeLabel(app, applicationTypeOptions)}
                          </span>
                        </td>
                        <td className="py-3 px-3 text-slate-700 font-medium">{app.authority_or_state}</td>
                        <td className="py-3 px-3 text-slate-600">
                          {Array.isArray(app.subclass_entries) && app.subclass_entries.length > 0 ? (
                            <div className="space-y-0.5">
                              {app.subclass_entries.map((entry, idx) => (
                                <div key={idx} className="font-medium text-slate-700">
                                  {entry.subclass_or_stream || '—'}
                                </div>
                              ))}
                            </div>
                          ) : (
                            app.subclass_or_stream || '—'
                          )}
                        </td>
                        <td className="py-3 px-3">
                          <div className="flex items-center gap-1.5">
                            <span className={`font-mono text-xs px-2 py-0.5 rounded ${isRevealed ? 'bg-amber-100 text-amber-900 font-bold border border-amber-300' : 'bg-slate-100 text-slate-700'}`}>
                              {displayedRef}
                            </span>
                            {!hasProtectedId ? (
                              <span className="text-[11px] text-slate-400 italic">No ID recorded</span>
                            ) : isRevealed ? (
                              <Button
                                size="sm"
                                variant="ghost"
                                className="h-6 px-1.5 text-[11px] text-slate-600 hover:text-slate-900 hover:bg-slate-200"
                                onClick={() => handleHideIdentifier(app.id)}
                                title="Hide identifier from screen view"
                              >
                                <EyeOff className="h-3 w-3 mr-1 text-slate-500" /> Hide
                              </Button>
                            ) : (
                              <Button
                                size="sm"
                                variant="ghost"
                                className="h-6 px-1.5 text-[11px] text-[#1F4D44] hover:bg-emerald-50"
                                onClick={() => {
                                  setSelectedAppToReveal(app);
                                  setRevealReason('');
                                  setRevealModalOpen(true);
                                }}
                                title="Reveal protected identifier (Audited)"
                              >
                                <Eye className="h-3 w-3 mr-1" /> Reveal identifier
                              </Button>
                            )}
                          </div>
                        </td>
                        <td className="py-3 px-3">
                          <Select
                            value={app.status || 'pending'}
                            onValueChange={(v) => handleQuickStatusChange(app.id, v)}
                          >
                            <SelectTrigger className={`h-7 w-[125px] text-[11px] font-medium ${STATUS_BADGE_CLASS[app.status] || 'bg-slate-50 text-slate-700 border-slate-300'}`}>
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {APPLICATION_STATUS_OPTIONS.map(st => (
                                <SelectItem key={st.value} value={st.value} className="text-xs">
                                  {st.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </td>
                        <td className="py-3 px-3 text-slate-600">
                          {Array.isArray(app.subclass_entries) && app.subclass_entries.length > 0 ? (
                            <div className="space-y-0.5">
                              {app.subclass_entries.map((entry, idx) => (
                                <div key={idx}>
                                  {entry.points_claimed !== null && entry.points_claimed !== undefined ? `${entry.points_claimed} pts` : '—'}
                                </div>
                              ))}
                            </div>
                          ) : (
                            app.points_claimed !== null && app.points_claimed !== undefined ? `${app.points_claimed} pts` : '—'
                          )}
                        </td>
                        <td className="py-3 px-3 text-slate-500">{app.submission_date || '—'}</td>
                        <td className="py-3 px-3 text-right whitespace-nowrap">
                          {(app.application_type === 'eoi' || app.application_subtype === 'legacy_eoi') && (
                            <Button
                              size="sm"
                              variant="outline"
                              className="h-7 text-xs px-2 mr-1.5 border-teal-600 text-teal-800 bg-teal-50 hover:bg-teal-100"
                              onClick={() => handleOpenChecklist(app)}
                              title="Pre-import visual verification checklist for SkillSelect"
                            >
                              Checklist
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-7 text-xs px-2 mr-1.5 border-slate-300 text-slate-700 hover:bg-slate-100"
                            onClick={() => openEditAppModal(app)}
                            title="Edit application, subclasses, points, or status"
                          >
                            <FileEdit className="h-3 w-3 mr-1" /> Edit
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            className="h-7 text-xs px-2"
                            onClick={() => {
                              setSelectedAppDetails(app);
                              setAppDetailsOpen(true);
                            }}
                          >
                            Details
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      )}

      {/* ─────────────────────────────────────────────────────────────────────────────
          TAB 2: PEOPLE & PERMISSIONS CONTROLS
          ───────────────────────────────────────────────────────────────────────────── */}
      {activeSubTab === 'people' && (
        <div className="space-y-6">
          {/* ACCESS EXPLANATION BANNER */}
          <div className="bg-blue-50 border border-blue-200 p-4 rounded-lg text-xs text-blue-900 flex items-start gap-3">
            <Info className="h-5 w-5 text-blue-600 shrink-0 mt-0.5" />
            <div>
              <p className="font-bold text-sm text-blue-950 mb-0.5">Case Access Model & Governance Overview</p>
              <p className="text-blue-800 leading-relaxed">
                Permanent access belongs exclusively to the <strong>Assigned Case Manager</strong>, supervising <strong>Case Heads</strong>, and <strong>System Administrators</strong>.
                A count of 0 temporary grants indicates that <em>no external reviewers</em> have temporary coverage, while authorized permanent staff retain full operational control.
              </p>
              {callerAuth && (
                <p className="mt-2 text-blue-900 font-medium">
                  Your Current Authority: <span className="underline font-bold">{callerAuth.access_basis}</span>
                </p>
              )}
            </div>
          </div>

          {/* PERMANENT CASE ASSIGNMENT & ROLES */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* PRIMARY CASE MANAGER */}
            <Card className="p-5 border border-slate-200">
              <div className="flex justify-between items-start mb-3">
                <div className="flex items-center gap-2">
                  <div className="h-8 w-8 rounded-full bg-emerald-100 text-emerald-800 flex items-center justify-center font-bold text-xs">
                    CM
                  </div>
                  <div>
                    <h5 className="font-bold text-slate-900 text-sm">Primary Case Manager</h5>
                    <p className="text-xs text-slate-500">Permanent assignment with routine operational authority</p>
                  </div>
                </div>
                {callerAuth?.can_reassign && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="text-xs h-7 border-[#1F4D44] text-[#1F4D44] hover:bg-[#1F4D44] hover:text-white"
                    onClick={() => {
                      setReassignManagerId('');
                      setReassignReason('');
                      setReassignOpen(true);
                    }}
                  >
                    <ArrowRightLeft className="h-3 w-3 mr-1" /> Reassign
                  </Button>
                )}
              </div>

              {peopleData?.assigned_case_manager ? (
                <div className="bg-slate-50 p-3 rounded border border-slate-200 space-y-1.5 text-xs">
                  <div className="flex justify-between">
                    <span className="text-slate-500">Name:</span>
                    <span className="font-semibold text-slate-900">{peopleData.assigned_case_manager.name}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Email:</span>
                    <span className="text-slate-800 font-mono">{peopleData.assigned_case_manager.email}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Access Basis:</span>
                    <Badge variant="outline" className="bg-emerald-50 text-emerald-700 border-emerald-300 text-[10px]">
                      {peopleData.assigned_case_manager.access_type}
                    </Badge>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-500">Assigned Since:</span>
                    <span className="text-slate-600">{peopleData.assigned_case_manager.assigned_since ? new Date(peopleData.assigned_case_manager.assigned_since).toLocaleDateString() : 'Active'}</span>
                  </div>
                </div>
              ) : (
                <div className="bg-amber-50 p-3 rounded border border-amber-200 text-xs text-amber-800 flex items-center justify-between">
                  <span>No primary Case Manager currently assigned to this case.</span>
                  {callerAuth?.can_reassign && (
                    <Button size="sm" onClick={() => setReassignOpen(true)} className="h-6 text-xs bg-amber-700 text-white">
                      Assign Now
                    </Button>
                  )}
                </div>
              )}
            </Card>

            {/* SUPERVISING CASE HEADS & ADMINISTRATORS */}
            <Card className="p-5 border border-slate-200">
              <div className="flex items-center gap-2 mb-3">
                <div className="h-8 w-8 rounded-full bg-blue-100 text-blue-800 flex items-center justify-center font-bold text-xs">
                  <Shield className="h-4 w-4" />
                </div>
                <div>
                  <h5 className="font-bold text-slate-900 text-sm">Supervisory & Administrative Authority</h5>
                  <p className="text-xs text-slate-500">Departmental supervision and master system oversight</p>
                </div>
              </div>

              <div className="space-y-2 text-xs">
                <div className="p-2.5 bg-slate-50 rounded border border-slate-200">
                  <div className="flex justify-between items-center">
                    <span className="font-semibold text-slate-800">System Administrators (Global)</span>
                    <Badge variant="outline" className="text-[10px] bg-purple-50 text-purple-700 border-purple-200">Master Control</Badge>
                  </div>
                  <p className="text-[11px] text-slate-500 mt-0.5">
                    Full authority across all cases, vault entries, audit logs, and temporary permissions.
                  </p>
                </div>

                <div className="p-2.5 bg-slate-50 rounded border border-slate-200">
                  <div className="flex justify-between items-center">
                    <span className="font-semibold text-slate-800">Case Heads & Leads (Departmental)</span>
                    <Badge variant="outline" className="text-[10px] bg-blue-50 text-blue-700 border-blue-200">Supervisory</Badge>
                  </div>
                  <p className="text-[11px] text-slate-500 mt-0.5">
                    Authorized to supervise case progress, approve elevation requests, and reassign managers.
                  </p>
                </div>
              </div>
            </Card>
          </div>

          {/* TEMPORARY ACCESS GRANTS SECTION */}
          <Card className="p-6">
            <div className="flex justify-between items-center mb-4">
              <div>
                <h4 className="font-bold text-gray-900 text-base">Granular Temporary Access Grants</h4>
                <p className="text-xs text-slate-500">
                  Time-limited grants for covering staff and external reviewers with granular action limits. Expire automatically on backend.
                </p>
              </div>
              {callerAuth?.can_grant_temporary && (
                <Button size="sm" onClick={() => setNewGrantOpen(true)} className="bg-[#1F4D44] hover:bg-[#163832]">
                  <Plus className="h-4 w-4 mr-1" /> Issue Temporary Grant
                </Button>
              )}
            </div>

            {grants.length === 0 ? (
              <div className="text-center py-8 bg-slate-50 rounded-lg border border-dashed border-slate-300">
                <UserCheck className="h-8 w-8 mx-auto text-slate-400 mb-2" />
                <p className="text-sm font-medium text-slate-700">No temporary access grants active for this case</p>
                <p className="text-xs text-slate-500 mb-3">Normal case work is handled by the assigned manager. Issue a grant only for peer reviews or cover.</p>
                {callerAuth?.can_grant_temporary && (
                  <Button size="sm" variant="outline" onClick={() => setNewGrantOpen(true)}>Issue Temporary Grant</Button>
                )}
              </div>
            ) : (
              <div className="divide-y divide-slate-200">
                {grants.map((g) => {
                  const isRevoked = !!g.revoked_at;
                  const isExpired = g.expires_at && new Date(g.expires_at) < new Date();
                  const isActive = !isRevoked && !isExpired;

                  return (
                    <div key={g.id} className="py-3.5 flex flex-col sm:flex-row justify-between items-start sm:items-center gap-2">
                      <div className="space-y-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-bold text-sm text-slate-900">{g.user_name || g.user_email || g.user_id}</span>
                          <span className="text-xs text-slate-500 font-mono">({g.user_email || g.user_id})</span>
                          {isRevoked ? (
                            <Badge className="bg-red-100 text-red-700 border-red-200 text-xs">Revoked</Badge>
                          ) : isExpired ? (
                            <Badge className="bg-amber-100 text-amber-700 border-amber-200 text-xs">Expired</Badge>
                          ) : (
                            <Badge className="bg-emerald-100 text-emerald-700 border-emerald-200 text-xs">Active Grant</Badge>
                          )}
                          <span className="text-xs text-slate-500">Scope: <strong>{g.resource_scope || 'Entire Case'}</strong></span>
                        </div>

                        {/* Granular Action Badges */}
                        <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
                          <span className="text-[11px] text-slate-500">Permitted:</span>
                          {(g.permissions || ['case.view']).map((perm) => (
                            <span key={perm} className="px-1.5 py-0.5 bg-slate-100 text-slate-700 rounded text-[10px] font-mono border border-slate-200">
                              {perm}
                            </span>
                          ))}
                        </div>

                        <p className="text-xs text-slate-500">
                          Justification: <em>{g.reason || 'None specified'}</em> • Granted by: {g.granted_by_email || g.granted_by || 'Admin'}
                        </p>
                        {g.expires_at && (
                          <p className="text-[11px] text-slate-400 flex items-center gap-1">
                            <Clock className="h-3 w-3" /> Expires: {new Date(g.expires_at).toLocaleString()}
                          </p>
                        )}
                      </div>

                      {isActive && callerAuth?.can_revoke_temporary && (
                        <Button
                          size="sm"
                          variant="destructive"
                          className="text-xs h-7 self-start sm:self-center"
                          onClick={() => handleRevokeGrant(g.id)}
                        >
                          Revoke Access
                        </Button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          {/* RECENT ACCESS AUDIT HISTORY */}
          <Card className="p-6">
            <h4 className="font-bold text-gray-900 text-base mb-1">Recent Access & Audit History</h4>
            <p className="text-xs text-slate-500 mb-4">
              Immutable event log for this case: manager reassignments, identifier unmasking, credential checkouts, and temporary access grants.
            </p>

            {peopleData?.access_history && peopleData.access_history.length > 0 ? (
              <div className="space-y-2 text-xs">
                {peopleData.access_history.map((log, idx) => (
                  <div key={idx} className="p-2.5 rounded bg-slate-50 border border-slate-200 flex justify-between items-start">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-semibold text-slate-900">{log.action}</span>
                        <span className="text-slate-500">by</span>
                        <span className="font-medium text-slate-800">{log.user_name || log.user_id}</span>
                      </div>
                      {log.summary?.reason && (
                        <p className="text-[11px] text-slate-600 mt-0.5">Reason: {log.summary.reason}</p>
                      )}
                    </div>
                    <span className="text-[11px] text-slate-400 whitespace-nowrap ml-2">
                      {log.timestamp ? new Date(log.timestamp).toLocaleString() : 'Recent'}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-slate-500 italic">No historical audit events logged for this case yet.</p>
            )}
          </Card>
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────────────────
          TAB 3: ACCESS REQUESTS & APPROVALS WORKFLOW
          ───────────────────────────────────────────────────────────────────────────── */}
      {activeSubTab === 'requests' && (
        <Card className="p-6">
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3 mb-4">
            <div>
              <h4 className="font-bold text-gray-900 text-base">Sensitive-Action Access Requests</h4>
              <p className="text-xs text-slate-500">
                Staff members needing exceptional access to protected identifiers or credentials must submit a recorded request. Case Heads and Administrators review and decide.
              </p>
            </div>
            <Button size="sm" onClick={() => setNewRequestOpen(true)} className="bg-[#1F4D44] hover:bg-[#163832]">
              <Plus className="h-4 w-4 mr-1" /> Request Access Elevation
            </Button>
          </div>

          {accessRequests.length === 0 ? (
            <div className="text-center py-10 bg-slate-50 rounded-lg border border-dashed border-slate-300">
              <ShieldAlert className="h-8 w-8 mx-auto text-slate-400 mb-2" />
              <p className="text-sm font-medium text-slate-700">No sensitive-action access requests for this case</p>
              <p className="text-xs text-slate-500 mb-3">
                Routine work does not require approval. Requesters may submit exceptional requests here.
              </p>
              <Button size="sm" variant="outline" onClick={() => setNewRequestOpen(true)}>Submit Access Request</Button>
            </div>
          ) : (
            <div className="divide-y divide-slate-200">
              {accessRequests.map((req) => {
                const isPending = req.status === 'pending';
                const isApproved = req.status === 'approved';
                const isRejected = req.status === 'rejected';
                const isStillActive = isApproved && (!req.expires_at || new Date(req.expires_at) > new Date());
                const act = (req.action || '').toLowerCase();

                const handleOpenApprovedTarget = () => {
                  if (act === 'identifier.reveal') {
                    setActiveSubTab('applications');
                    const matchedApp = (applications || []).find(
                      (a) => a.id === req.resource_id || a.reference_identifier === req.resource_id
                    );
                    if (matchedApp && (matchedApp.masked_identifier || matchedApp.masked_new_eoi_id || matchedApp.masked_legacy_eoi_id)) {
                      setSelectedAppToReveal(matchedApp);
                      setRevealReason('');
                      setRevealModalOpen(true);
                    }
                  } else if (act.startsWith('credential.')) {
                    setActiveSubTab('vault');
                  } else if (act.startsWith('case.mail.')) {
                    setActiveSubTab('emails');
                  } else if (act.startsWith('document.')) {
                    const el = document.querySelector('[data-testid="case-documents"]');
                    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
                  }
                };

                const openBtnLabel =
                  act === 'identifier.reveal'
                    ? 'Open & Reveal ID'
                    : act.startsWith('credential.')
                    ? 'Open Credential Vault'
                    : act.startsWith('case.mail.')
                    ? 'Open Codes Panel'
                    : act.startsWith('document.')
                    ? 'View Case Documents'
                    : 'Open Unlocked Resource';

                return (
                  <div key={req.id} className="py-3.5 flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3">
                    <div className="space-y-1 flex-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-bold text-sm text-slate-900">{req.requester_name || req.requester_email}</span>
                        <span className="text-xs text-slate-500">requested</span>
                        <Badge variant="outline" className="font-mono text-xs bg-slate-100 text-slate-800">
                          {req.action}
                        </Badge>
                        {isPending && <Badge className="bg-amber-100 text-amber-800 border-amber-300 text-xs">Pending Decision</Badge>}
                        {isApproved && isStillActive && (
                          <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 text-xs">Approved · Active</Badge>
                        )}
                        {isApproved && !isStillActive && (
                          <Badge variant="outline" className="bg-slate-100 text-slate-500 border-slate-300 text-xs">Approved · Expired</Badge>
                        )}
                        {isRejected && <Badge className="bg-red-100 text-red-800 border-red-300 text-xs">Rejected</Badge>}
                      </div>

                      <p className="text-xs text-slate-600">
                        Target Resource: <span className="font-medium text-slate-800">{req.resource_name || req.resource_id}</span> • Duration: {req.requested_duration_hours}h
                        {isApproved && req.expires_at && (
                          <> • {isStillActive ? 'Expires' : 'Expired'}: <span className="font-medium">{new Date(req.expires_at).toLocaleString()}</span></>
                        )}
                      </p>
                      <p className="text-xs text-slate-500">
                        Reason: <em>"{req.reason}"</em>
                      </p>

                      {req.decided_at && (
                        <p className="text-[11px] text-slate-500">
                          Decided by <strong>{req.decided_by_email || 'Approver'}</strong> on {new Date(req.decided_at).toLocaleString()}
                        </p>
                      )}

                      {req.decision_notes && (
                        <div className={`mt-1.5 px-2.5 py-1.5 rounded border text-xs ${isApproved ? 'bg-emerald-50 border-emerald-200 text-emerald-900' : 'bg-rose-50 border-rose-200 text-rose-900'}`}>
                          <strong>{isApproved ? 'Approver Note / Details:' : 'Rejection Note:'}</strong> {req.decision_notes}
                        </div>
                      )}
                    </div>

                    {isStillActive && (
                      <div className="flex items-center gap-2 self-start sm:self-center shrink-0">
                        <Button
                          size="sm"
                          className="h-7 text-xs bg-[#1F4D44] hover:bg-[#163832] text-white"
                          onClick={handleOpenApprovedTarget}
                          data-testid={`open-approved-req-${req.id}`}
                        >
                          <Eye className="h-3.5 w-3.5 mr-1" /> {openBtnLabel}
                        </Button>
                      </div>
                    )}

                    {isPending && callerAuth?.can_approve_requests && (
                      <div className="flex items-center gap-2 self-start sm:self-center shrink-0">
                        <Button
                          size="sm"
                          className="h-7 text-xs bg-emerald-700 hover:bg-emerald-800 text-white"
                          onClick={() => {
                            setSelectedRequestToDecide(req);
                            setDecisionType('approved');
                            setDecisionNotes('');
                            setDecisionModalOpen(true);
                          }}
                        >
                          <Check className="h-3.5 w-3.5 mr-1" /> Approve
                        </Button>
                        <Button
                          size="sm"
                          variant="destructive"
                          className="h-7 text-xs"
                          onClick={() => {
                            setSelectedRequestToDecide(req);
                            setDecisionType('rejected');
                            setDecisionNotes('');
                            setDecisionModalOpen(true);
                          }}
                        >
                          <X className="h-3.5 w-3.5 mr-1" /> Reject
                        </Button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </Card>
      )}

      {/* ─────────────────────────────────────────────────────────────────────────────
          TAB 4: CREDENTIAL VAULT
          ───────────────────────────────────────────────────────────────────────────── */}
      {activeSubTab === 'vault' && (
        <Card className="p-6">
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3 mb-4">
            <div>
              <h4 className="font-bold text-gray-900 text-base">Government Portal Credential Vault</h4>
              <p className="text-xs text-slate-500">
                Protected Hash Copy &amp; Paste: passwords stay hashed in LEAMSS and clipboard. Pasting into a verified Government Portal password box silently converts the hash into the real masked password; pasting into WhatsApp, Notepad, or Google leaves only the unusable hash.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Button size="sm" variant="outline" onClick={() => setExtensionGuideOpen(true)} className="text-xs">
                <Shield className="h-3.5 w-3.5 mr-1 text-[#1F4D44]" /> Extension Setup
              </Button>
              <Button size="sm" onClick={() => setNewVaultOpen(true)} className="bg-[#1F4D44] hover:bg-[#163832]">
                <Plus className="h-4 w-4 mr-1" /> Store Portal Login
              </Button>
            </div>
          </div>

          {/* Silent Chrome Extension Status Banner */}
          <div
            className={`mb-4 rounded-lg border px-3.5 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs ${
              extensionReady
                ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                : 'bg-amber-50 border-amber-200 text-amber-900'
            }`}
            data-testid="vault-extension-status-banner"
          >
            <div className="flex items-center gap-2">
              {extensionReady ? (
                <ShieldCheck className="h-4 w-4 text-emerald-600 shrink-0" />
              ) : (
                <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0" />
              )}
              <div>
                <span className="font-semibold">
                  {extensionReady
                    ? `Silent Hash-to-Password Bridge Active (v${extensionVersion || '1.1.0'})`
                    : 'One-Time Silent Chrome Extension Setup Required'}
                </span>
                <span className="ml-1.5 opacity-80">
                  {extensionReady
                    ? '· Copy Protected Hash → Paste (Cmd+V) on Verified Gov Portal · Stays Hashed on WhatsApp/Notepad/Google'
                    : '· Load chrome-extension/ once in chrome://extensions so pasting a protected hash on ImmiAccount converts it silently.'}
                </span>
              </div>
            </div>
            {!extensionReady && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => setExtensionGuideOpen(true)}
                className="h-7 text-xs border-amber-400 text-amber-900 hover:bg-amber-100 shrink-0"
              >
                1-Minute Setup
              </Button>
            )}
          </div>

          {vaultEntries.length === 0 ? (
            <div className="text-center py-10 bg-slate-50 rounded-lg border border-dashed border-slate-300">
              <KeyRound className="h-8 w-8 mx-auto text-slate-400 mb-2" />
              <p className="text-sm font-medium text-slate-700">No portal credentials stored for this client</p>
              <p className="text-xs text-slate-500 mb-3">Secure client ImmiAccount or State Portal accounts with zero cleartext visibility.</p>
              <Button size="sm" variant="outline" onClick={() => setNewVaultOpen(true)}>Store First Login</Button>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {vaultEntries.map((v) => {
                const isWhitelisted = v.autofill_whitelisted !== false && Boolean(v.autofill_origin);
                return (
                  <Card key={v.id} className="p-4 border border-slate-200 bg-white shadow-xs hover:border-[#1F4D44]/40 transition-colors">
                    <div className="flex justify-between items-start gap-2 mb-2">
                      <div className="min-w-0">
                        <h5 className="font-bold text-slate-900 flex items-center gap-1.5 text-sm">
                          <Lock className="h-4 w-4 text-emerald-600 shrink-0" />
                          <span className="truncate">{v.portal_name}</span>
                        </h5>
                        {v.portal_url && (
                          <span className="text-xs text-slate-500 flex items-center gap-1 mt-0.5 truncate">
                            {v.portal_url}
                          </span>
                        )}
                      </div>
                      <div className="flex flex-col items-end gap-1 shrink-0">
                        <Badge variant="outline" className="bg-slate-100 text-slate-700 text-[10px]">
                          AES-256 GCM
                        </Badge>
                        {isWhitelisted ? (
                          <Badge className="bg-emerald-100 text-emerald-800 border border-emerald-200 text-[10px]">
                            Whitelisted Portal
                          </Badge>
                        ) : (
                          <Badge className="bg-rose-100 text-rose-800 border border-rose-200 text-[10px]">
                            Unverified URL (Blocked)
                          </Badge>
                        )}
                      </div>
                    </div>

                    {/* Non-Secret Governance Metadata */}
                    <div className="space-y-1.5 my-3 text-xs bg-slate-50 p-2.5 rounded border border-slate-200">
                      <div className="flex justify-between">
                        <span className="text-slate-500">Account Username / ID:</span>
                        <span className="font-mono font-medium text-slate-800">{v.username_or_id}</span>
                      </div>
                      <div className="flex justify-between items-center">
                        <span className="text-slate-500">Password:</span>
                        <span className="font-mono text-slate-400 tracking-widest select-none">•••••••••••• (Hashed Only)</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-500">Access Method:</span>
                        <span className="text-emerald-700 font-medium">Protected Hash Paste</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-500">Last Accessed:</span>
                        <span className="text-slate-600">{v.last_accessed_at ? new Date(v.last_accessed_at).toLocaleString() : 'Never'}</span>
                      </div>
                    </div>

                    {!isWhitelisted && (
                      <div className="mb-3 rounded bg-rose-50 border border-rose-200 p-2 text-[11px] text-rose-800">
                        <strong>Blocked:</strong> {v.autofill_block_reason || 'Portal URL must be a verified HTTPS Government Portal.'}
                      </div>
                    )}

                    {v.notes && <p className="text-xs text-slate-500 mb-3 italic">Note: {v.notes}</p>}

                    <Button
                      size="sm"
                      variant="outline"
                      disabled={!isWhitelisted}
                      className="w-full text-xs border-[#1F4D44] text-[#1F4D44] hover:bg-[#1F4D44] hover:text-white transition-colors disabled:opacity-50"
                      data-testid="vault-launch-autofill-btn"
                      onClick={() => {
                        setSelectedVaultToCheckout(v);
                        setCheckoutReason('');
                        setAutofillStatus(null);
                        setProtectedHashSession(null);
                        setHashCountdown(0);
                        setAutofillLaunching(false);
                        setCheckoutOpen(true);
                      }}
                    >
                      <Copy className="h-3.5 w-3.5 mr-1.5" /> Get Protected Hash (Copy &amp; Paste)
                    </Button>
                  </Card>
                );
              })}
            </div>
          )}
        </Card>
      )}

      {/* ─────────────────────────────────────────────────────────────────────────────
          TAB 5: CASE MAILBOX & CODES (SECTION 7)
          ───────────────────────────────────────────────────────────────────────────── */}
      {activeSubTab === 'emails' && (
        <div className="space-y-6">
          {/* Top Mailbox Identity Card (Amazon WorkMail + Chrome Webmail Login + Multi-Case-Manager Forwarding) */}
          <Card className="p-5 border-emerald-200 bg-gradient-to-r from-emerald-50/70 via-white to-teal-50/50">
            <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
              <div className="space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <Mail className="h-5 w-5 text-[#1F4D44]" />
                  <h4 className="font-bold text-gray-900 text-base">Client Case Mailbox</h4>
                  {caseMailboxes.length > 0 ? (
                    <Badge className="bg-emerald-600 text-white text-xs">Active Routing</Badge>
                  ) : (
                    <Badge variant="outline" className="border-amber-300 text-amber-800 bg-amber-50 text-xs">Not Allocated</Badge>
                  )}
                  <Badge variant="outline" className="border-amber-300 text-amber-900 bg-amber-50 text-[10px]">
                    Amazon SES (@{workspaceSummary?.case_domain || 'cases.leamss.com'})
                  </Badge>
                </div>
                <p className="text-xs text-slate-600">
                  Dedicated client mailbox managed strictly by Admin or Case Head on Amazon SES + Standalone Chrome Webmail (<code>/webmail</code>). Inbound ImmiAccount &amp; government emails auto-sync every 30s and forward to all assigned Case Managers.
                </p>
              </div>

              <div className="flex items-center gap-2 flex-wrap w-full md:w-auto">
                {caseMailboxes.length > 0 ? (
                  <div className="flex items-center gap-2 bg-white px-3 py-1.5 rounded-md border border-slate-200 shadow-sm">
                    <span className="font-mono text-xs font-bold text-slate-800 select-all" data-testid="client-case-mailbox-address">
                      {caseMailboxes[0].address}
                    </span>
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-6 w-6 p-0 text-slate-500 hover:text-slate-900"
                      onClick={() => {
                        navigator.clipboard.writeText(caseMailboxes[0].address);
                        toast.success('Mailbox address copied to clipboard');
                      }}
                      title="Copy Address"
                    >
                      <Copy className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                ) : canManageMailbox ? (
                  <Button
                    size="sm"
                    className="bg-[#1F4D44] hover:bg-[#163832]"
                    onClick={openAllocateMailboxModal}
                    data-testid="allocate-case-mailbox-btn"
                  >
                    <Plus className="h-4 w-4 mr-1.5" /> Allocate Client Mailbox
                  </Button>
                ) : (
                  <Badge variant="outline" className="border-slate-300 bg-slate-50 text-slate-600 text-xs py-1 px-2.5">
                    <Lock className="h-3 w-3 mr-1" /> Pending Admin / Case Head allocation
                  </Badge>
                )}

                {caseMailboxes.length > 0 && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="border-blue-500 text-blue-800 hover:bg-blue-50"
                    disabled={revealingWebmail}
                    onClick={() => handleRevealWebmailLogin(caseMailboxes[0])}
                    data-testid="webmail-login-btn"
                  >
                    <ExternalLink className="h-3.5 w-3.5 mr-1.5" />
                    {revealingWebmail ? 'Loading...' : 'Webmail Login'}
                  </Button>
                )}

                {canManageMailbox && caseMailboxes.length > 0 && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="border-emerald-600 text-[#1F4D44] hover:bg-emerald-50"
                    onClick={() => openEditForwardingModal(caseMailboxes[0])}
                    data-testid="edit-mailbox-forwarding-btn"
                  >
                    <Forward className="h-3.5 w-3.5 mr-1.5" /> Edit Forwarding
                  </Button>
                )}

                {canConfigureSes && (
                  <Button
                    size="sm"
                    variant="outline"
                    className="border-amber-400 text-amber-900 hover:bg-amber-50"
                    onClick={openWorkspaceSettingsModal}
                    data-testid="amazon-ses-settings-btn"
                  >
                    <Shield className="h-3.5 w-3.5 mr-1.5" /> Amazon SES
                  </Button>
                )}

                {canManageMailbox && workspaceSummary?.configured && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={syncingWorkspace}
                    className="border-teal-600 text-teal-800 hover:bg-teal-50"
                    onClick={handleSyncGoogleWorkspace}
                    data-testid="amazon-ses-sync-now-btn"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${syncingWorkspace ? 'animate-spin' : ''}`} />
                    {syncingWorkspace ? 'Syncing...' : 'Sync SES / S3'}
                  </Button>
                )}

                {caseMailboxes.length > 0 && (
                  <Button
                    size="sm"
                    className="bg-[#1F4D44] hover:bg-[#163832] text-white"
                    disabled={caseMailboxes[0].status !== 'active' || (sendQuota && sendQuota.can_send === false)}
                    onClick={() => openComposeModal('new', null)}
                    title={
                      caseMailboxes[0].status !== 'active'
                        ? `Mailbox is ${caseMailboxes[0].status}`
                        : (sendQuota && sendQuota.can_send === false)
                          ? 'Coordinator sending requires Case Head approval on this case'
                          : 'Compose new email from case address'
                    }
                    data-testid="compose-case-email-btn"
                  >
                    <Send className="h-3.5 w-3.5 mr-1.5" /> New Email
                  </Button>
                )}

                <Button
                  size="sm"
                  variant="outline"
                  className="border-slate-300 text-slate-700 hover:bg-slate-50"
                  onClick={() => setDraftModalOpen(true)}
                >
                  <FileEdit className="h-4 w-4 mr-1.5 text-slate-600" /> New Draft
                </Button>

                <Button
                  size="sm"
                  variant="outline"
                  className="border-teal-600 text-teal-800 hover:bg-teal-50"
                  onClick={() => { setMboxImportFile(null); setMboxImportReport(null); setMboxImportOpen(true); }}
                >
                  <Upload className="h-4 w-4 mr-1.5 text-teal-600" /> Import Old Emails
                </Button>

                <Button
                  size="sm"
                  variant="outline"
                  className="border-emerald-600 text-[#1F4D44] hover:bg-emerald-50"
                  onClick={() => setSimulateModalOpen(true)}
                >
                  <Sparkles className="h-4 w-4 mr-1.5 text-emerald-600" /> Test Inbound Flow
                </Button>
              </div>
            </div>

            {/* Amazon SES & Multi-Case-Manager Full Email Forwarding Strip */}
            {caseMailboxes.length > 0 && (() => {
              const mb = caseMailboxes[0];
              const activeForwardList = Array.isArray(mb.effective_forward_to_emails) && mb.effective_forward_to_emails.length > 0
                ? mb.effective_forward_to_emails
                : (Array.isArray(mb.forward_to_emails) && mb.forward_to_emails.length > 0
                    ? mb.forward_to_emails
                    : (mb.forward_to_email || mb.effective_forward_to_email ? [mb.forward_to_email || mb.effective_forward_to_email] : []));
              return (
                <div className="mt-3 pt-2.5 border-t border-emerald-100 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-700" data-testid="cm-forwarding-strip">
                  <div className="flex items-center gap-2 flex-wrap">
                    <Forward className="h-3.5 w-3.5 text-emerald-700 shrink-0" />
                    {mb.forwarding_enabled !== false && activeForwardList.length > 0 ? (
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span>
                          Full inbound emails auto-forwarded via Amazon SES to {activeForwardList.length > 1 ? `Case Managers (${activeForwardList.length})` : 'Case Manager'}:
                        </span>
                        {activeForwardList.map((recipientEmail) => (
                          <span
                            key={recipientEmail}
                            className="font-mono font-semibold text-emerald-800 bg-emerald-100/80 border border-emerald-200 px-1.5 py-0.5 rounded"
                          >
                            {recipientEmail}
                          </span>
                        ))}
                      </div>
                    ) : (
                      <span className="text-amber-800">
                        Case Manager email forwarding is <strong>{mb.forwarding_enabled === false ? 'paused' : 'unassigned'}</strong>
                      </span>
                    )}
                    <span className="text-slate-300">|</span>
                    <span className="text-[11px] text-slate-500">
                      Amazon SES:{' '}
                      <span className="font-mono font-medium text-slate-700">
                        {workspaceSummary?.aws_region || 'eu-west-1'}
                        {workspaceSummary?.s3_bucket ? ` · s3://${workspaceSummary.s3_bucket}` : ''}
                        {mb.has_mailbox_password ? ' · /webmail Ready' : ' · Set Password in Edit Forwarding'}
                      </span>
                    </span>
                  </div>
                  {workspaceSummary?.last_synced_at && (
                    <span className="text-[11px] text-slate-500">
                      Last SES/S3 sync: {new Date(workspaceSummary.last_synced_at).toLocaleString()}
                    </span>
                  )}
                </div>
              );
            })()}

            {/* Daily Send Quota & DKIM Status Strip */}
            {caseMailboxes.length > 0 && sendQuota && (
              <div className="mt-2.5 pt-2 border-t border-emerald-100 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                  <span>DKIM Sub-domain Signing Active</span>
                  <span className="text-slate-300">|</span>
                  <span>
                    Daily Send Quota: <strong>{sendQuota.sent_today}/{sendQuota.daily_limit}</strong> used ({sendQuota.remaining} remaining)
                  </span>
                </div>
                {sendQuota.can_send === false && (
                  <Badge variant="outline" className="border-amber-400 text-amber-800 bg-amber-50 text-[10px]">
                    Sending locked — Case Head approval required for Coordinator
                  </Badge>
                )}
              </div>
            )}

            {/* Bounce / Complaint Delivery Health Alert */}
            {caseMailboxes.length > 0 && (caseMailboxes[0].health_status === 'bounce_alert' || caseMailboxes[0].health_status === 'complaint_alert' || caseMailboxes[0].status === 'suspended') && (
              <div className="mt-3 p-2.5 rounded-lg bg-rose-50 border border-rose-300 flex items-center gap-2 text-xs text-rose-900">
                <AlertTriangle className="h-4 w-4 text-rose-600 shrink-0" />
                <div>
                  <strong>Delivery Health Alert ({caseMailboxes[0].health_status || caseMailboxes[0].status}):</strong>{' '}
                  {caseMailboxes[0].status === 'suspended'
                    ? 'Outbound sending is suspended due to a bounce/complaint event. Contact Admin or Case Head to verify.'
                    : 'A recent outbound email bounced. Please verify recipient addresses before resending.'}
                </div>
              </div>
            )}

            {/* Legacy Forwarding Notice */}
            {caseMailboxes.length > 0 && caseMailboxes[0].legacy_addresses?.length > 0 && (
              <div className="mt-2.5 pt-2.5 border-t border-emerald-100 flex items-center gap-2 text-xs text-slate-600">
                <ArrowRightLeft className="h-3.5 w-3.5 text-teal-600 shrink-0" />
                <span>Inbound forwarding active from legacy address:</span>
                <span className="font-mono text-slate-800 font-semibold">{caseMailboxes[0].legacy_addresses.join(', ')}</span>
              </div>
            )}
          </Card>

          {/* Dedicated Codes Panel (Vault Tiered OTPs stored encrypted in case_email_codes) */}
          {caseCodes.length > 0 && (
            <Card className="p-4 bg-amber-50/90 border-amber-300 shadow-sm" data-testid="case-codes-panel">
              <div className="flex items-center justify-between mb-3">
                <div className="flex items-center gap-2">
                  <div className="p-1.5 rounded bg-amber-200/70 text-amber-900">
                    <KeyRound className="h-4 w-4" />
                  </div>
                  <div>
                    <h5 className="font-bold text-amber-950 text-sm">Codes Panel — Government Login Codes (OTPs)</h5>
                    <p className="text-[11px] text-amber-800">
                      Stored encrypted in Vault. Every &quot;Show Code&quot; reveal requires a reason and is recorded in <code>case_email_audit</code>.
                    </p>
                  </div>
                </div>
                <Badge className="bg-amber-200 text-amber-900 text-[10px]">
                  {caseCodes.filter((c) => !c.is_expired).length} Active / {caseCodes.length} Total
                </Badge>
              </div>

              <div className="space-y-2">
                {caseCodes.slice(0, 5).map((codeItem) => (
                  <div
                    key={codeItem.id}
                    className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-2 p-3 bg-white rounded-lg border border-amber-200/80 shadow-xs"
                  >
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-semibold text-xs text-slate-900">{codeItem.portal_name}</span>
                        <Badge className={`text-[10px] py-0 px-1.5 ${
                          codeItem.vault_tier === 'A'
                            ? 'bg-rose-100 text-rose-800 border border-rose-200'
                            : 'bg-amber-100 text-amber-900 border border-amber-200'
                        }`}>
                          Vault Tier {codeItem.vault_tier}{codeItem.vault_tier === 'A' ? ' (Lodgement-Critical)' : ' (Working)'}
                        </Badge>
                        {codeItem.is_expired ? (
                          <Badge variant="outline" className="text-[10px] py-0 text-slate-500 border-slate-300">Expired</Badge>
                        ) : (
                          <Badge className="bg-emerald-100 text-emerald-800 text-[10px] py-0">Active</Badge>
                        )}
                        {codeItem.requires_tier_a_approval && (
                          <Badge className="bg-rose-600 text-white text-[10px] py-0">Approval Needed</Badge>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-500 flex items-center gap-3">
                        <span>Expires: {codeItem.expires_at ? new Date(codeItem.expires_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—'}</span>
                        <span>Audited Views: <strong>{codeItem.view_count || 0}</strong></span>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <span className="font-mono text-sm tracking-widest font-bold px-3 py-1 bg-amber-50 border border-amber-300 rounded text-amber-950">
                        {codeItem.code_preview || '••••••'}
                      </span>
                      <Button
                        size="sm"
                        className="bg-amber-700 hover:bg-amber-800 text-white text-xs h-8"
                        onClick={() => handleOpenCodeReveal(codeItem)}
                        data-testid={`show-code-btn-${codeItem.id}`}
                      >
                        <Unlock className="h-3.5 w-3.5 mr-1.5" /> Show Code
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {/* Gmail-Style Email List Card with Inbox / Sent / Drafts Folders */}
          <Card className="p-5">
            {/* Folder Navigation Bar */}
            <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-3 mb-4 pb-3 border-b border-slate-200">
              <div className="flex items-center gap-2">
                {[
                  { id: 'inbox', label: 'Inbox', icon: Inbox, count: emailFolderCounts.inbox, unread: emailFolderCounts.unread },
                  { id: 'sent', label: 'Sent', icon: Send, count: emailFolderCounts.sent },
                  { id: 'drafts', label: 'Drafts', icon: FileEdit, count: emailFolderCounts.drafts },
                ].map((f) => {
                  const IconComp = f.icon;
                  const active = emailFolder === f.id;
                  return (
                    <Button
                      key={f.id}
                      size="sm"
                      variant={active ? 'default' : 'outline'}
                      className={`h-8 text-xs px-3 gap-1.5 ${active ? 'bg-[#1F4D44] hover:bg-[#163832] text-white' : 'text-slate-700'}`}
                      onClick={() => handleSwitchFolder(f.id)}
                    >
                      <IconComp className="h-3.5 w-3.5" />
                      <span>{f.label}</span>
                      <span className={`px-1.5 py-0.2 rounded-full text-[10px] font-bold ${active ? 'bg-white/20 text-white' : 'bg-slate-100 text-slate-600'}`}>
                        {f.count || 0}
                      </span>
                      {f.unread > 0 && f.id === 'inbox' && (
                        <span className="px-1.5 py-0.2 rounded-full text-[10px] font-bold bg-amber-400 text-amber-950">
                          {f.unread} new
                        </span>
                      )}
                    </Button>
                  );
                })}
              </div>

              <div className="flex items-center gap-2 w-full md:w-auto">
                <div className="relative w-full md:w-64">
                  <Input
                    placeholder="Search subject or sender..."
                    value={emailSearchQuery}
                    onChange={(e) => setEmailSearchQuery(e.target.value)}
                    onKeyDown={(e) => { if (e.key === 'Enter') fetchMailboxEmails(emailFolder, emailSearchQuery); }}
                    className="h-8 text-xs pl-7"
                  />
                  <Search className="h-3.5 w-3.5 text-slate-400 absolute left-2 top-2.5" />
                </div>
                <Button
                  size="sm"
                  variant="outline"
                  className="h-8 text-xs px-2"
                  onClick={() => fetchMailboxEmails(emailFolder, emailSearchQuery)}
                  title="Refresh Emails"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                </Button>
              </div>
            </div>

            {/* Label / Category Filter Bar */}
            {emailFolder !== 'drafts' && (
              <div className="flex items-center gap-1.5 flex-wrap mb-4">
                <span className="text-xs font-semibold text-slate-500 mr-1 flex items-center gap-1">
                  <Filter className="h-3 w-3" /> Labels:
                </span>
                {['all', 'invitation', 'roi_outcome', 'rfi', 'login_code', 'receipt', 'expiry', 'correspondence'].map((cat) => (
                  <Button
                    key={cat}
                    size="sm"
                    variant={emailFilterCategory === cat ? 'default' : 'outline'}
                    className={`h-7 text-xs px-2.5 capitalize ${
                      emailFilterCategory === cat ? 'bg-[#1F4D44] hover:bg-[#163832] text-white' : 'text-slate-600'
                    }`}
                    onClick={() => setEmailFilterCategory(cat)}
                  >
                    {cat.replace('_', ' ')}
                  </Button>
                ))}
              </div>
            )}

            {/* Email Rows */}
            {(() => {
              const filtered = caseEmails.filter((em) => {
                if (emailFolder !== 'drafts' && emailFilterCategory !== 'all' && em.category !== emailFilterCategory) return false;
                if (emailSearchQuery) {
                  const q = emailSearchQuery.toLowerCase();
                  const subj = (em.subject || '').toLowerCase();
                  const from = (em.from || '').toLowerCase();
                  if (!subj.includes(q) && !from.includes(q)) return false;
                }
                return true;
              });

              if (filtered.length === 0) {
                return (
                  <div className="text-center py-12 bg-slate-50 rounded-lg border border-dashed border-slate-300">
                    <Inbox className="h-9 w-9 mx-auto text-slate-400 mb-2" />
                    <p className="text-sm font-semibold text-slate-700">No emails in {emailFolder}</p>
                    <p className="text-xs text-slate-500 mb-4 max-w-sm mx-auto">
                      {emailFolder === 'drafts'
                        ? 'Save draft correspondence securely before sending.'
                        : emailFolder === 'sent'
                          ? 'Outbound messages sent from this case mailbox will appear here.'
                          : 'Official emails arriving from Home Affairs, SkillSelect, or State Portals will be filed here automatically.'}
                    </p>
                    {emailFolder === 'drafts' ? (
                      <Button size="sm" variant="outline" onClick={() => setDraftModalOpen(true)}>
                        <FileEdit className="h-3.5 w-3.5 mr-1.5" /> Create Draft
                      </Button>
                    ) : (
                      <Button
                        size="sm"
                        variant="outline"
                        className="border-emerald-600 text-[#1F4D44]"
                        onClick={() => setSimulateModalOpen(true)}
                      >
                        <Sparkles className="h-3.5 w-3.5 mr-1.5 text-emerald-600" /> Simulate Inbound Email
                      </Button>
                    )}
                  </div>
                );
              }

              return (
                <div className="divide-y divide-slate-100 rounded border border-slate-200 overflow-hidden">
                  {filtered.map((emailItem) => {
                    const isUnread = emailItem.direction === 'in' && emailItem.is_read === false;
                    return (
                      <div
                        key={emailItem.id}
                        onClick={() => handleOpenEmail(emailItem)}
                        className={`p-3.5 hover:bg-slate-50 cursor-pointer transition-colors flex items-center justify-between gap-3 text-xs ${isUnread ? 'bg-emerald-50/40' : ''}`}
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="p-1.5 rounded-full bg-slate-100 text-slate-600 shrink-0 relative">
                            {emailItem.category === 'login_code' ? (
                              <KeyRound className="h-4 w-4 text-amber-600" />
                            ) : emailItem.category === 'invitation' ? (
                              <Sparkles className="h-4 w-4 text-emerald-600" />
                            ) : emailItem.category === 'expiry' ? (
                              <Clock className="h-4 w-4 text-orange-600" />
                            ) : (
                              <Mail className="h-4 w-4 text-slate-600" />
                            )}
                            {isUnread && <span className="w-2 h-2 rounded-full bg-emerald-600 absolute -top-0.5 -right-0.5" />}
                          </div>

                          <div className="min-w-0">
                            <div className="flex items-center gap-2 mb-0.5 flex-wrap">
                              <span className={`truncate max-w-xs ${isUnread ? 'font-bold text-slate-950' : 'font-semibold text-slate-900'}`}>
                                {emailFolder === 'drafts' || emailFolder === 'sent'
                                  ? `To: ${(Array.isArray(emailItem.to) ? emailItem.to.join(', ') : emailItem.to) || '(No recipient)'}`
                                  : emailItem.from}
                              </span>

                              {/* Category Badge */}
                              <Badge className={`text-[10px] uppercase font-bold py-0 px-1.5 ${
                                emailItem.category === 'invitation' ? 'bg-emerald-100 text-emerald-800' :
                                emailItem.category === 'roi_outcome' ? 'bg-teal-100 text-teal-800' :
                                emailItem.category === 'login_code' ? 'bg-amber-100 text-amber-800' :
                                emailItem.category === 'rfi' ? 'bg-rose-100 text-rose-800' :
                                emailItem.category === 'receipt' ? 'bg-blue-100 text-blue-800' :
                                emailItem.category === 'expiry' ? 'bg-orange-100 text-orange-800' :
                                'bg-slate-100 text-slate-700'
                              }`}>
                                {emailItem.category?.replace('_', ' ')}
                              </Badge>

                              {emailItem.shared_to_client && (
                                <Badge className="bg-indigo-100 text-indigo-800 text-[10px] py-0 px-1.5">
                                  Shared to Client
                                </Badge>
                              )}

                              {emailItem.via_legacy_address && emailItem.forwarded_from_legacy_address && (
                                <Badge className="bg-amber-100 text-amber-900 border border-amber-300 text-[10px] py-0 px-1.5">
                                  Forwarded via {emailItem.forwarded_from_legacy_address}
                                </Badge>
                              )}

                              {((Array.isArray(emailItem.forwarded_to_cm_emails) && emailItem.forwarded_to_cm_emails.length > 0) || emailItem.forwarded_to_cm_email) &&
                                ['sent', 'simulated', 'partial_failed'].includes(emailItem.forwarded_to_cm_status) && (
                                <Badge className="bg-emerald-100 text-emerald-900 border border-emerald-300 text-[10px] py-0 px-1.5">
                                  Forwarded → {(Array.isArray(emailItem.forwarded_to_cm_emails) && emailItem.forwarded_to_cm_emails.length > 0
                                    ? emailItem.forwarded_to_cm_emails
                                    : [emailItem.forwarded_to_cm_email]
                                  ).join(', ')}
                                </Badge>
                              )}

                              {emailItem.matched_by && emailFolder !== 'drafts' && (
                                <Badge variant="outline" className="text-[10px] text-slate-500 py-0 px-1">
                                  {emailItem.matched_by?.replace('_', ' ')}
                                </Badge>
                              )}
                            </div>

                            <p className={`truncate ${isUnread ? 'font-bold text-slate-900' : 'font-medium text-slate-800'}`}>
                              {emailItem.subject}
                            </p>
                          </div>
                        </div>

                        <div className="flex items-center gap-3 shrink-0 text-slate-400">
                          {emailItem.has_attachments && (
                            <div className="flex items-center gap-1 text-[11px] text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                              <Paperclip className="h-3 w-3" />
                              <span>{emailItem.attachment_count || emailItem.attachments?.length || 1}</span>
                            </div>
                          )}
                          <span className="text-[11px] text-slate-500">
                            {emailItem.received_at ? new Date(emailItem.received_at).toLocaleDateString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Just now'}
                          </span>
                          {emailFolder === 'drafts' ? (
                            <Button
                              size="sm"
                              variant="ghost"
                              className="h-6 w-6 p-0 text-rose-500 hover:text-rose-700"
                              onClick={(e) => handleDeleteDraft(emailItem.id, e)}
                              title="Delete Draft"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                          ) : (
                            <ChevronRight className="h-4 w-4 text-slate-400" />
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              );
            })()}
          </Card>
        </div>
      )}

      {/* ─────────────────────────────────────────────────────────────────────────────
          MODALS & DIALOGS
          ───────────────────────────────────────────────────────────────────────────── */}

      {/* MODAL 1: REGISTER / EDIT APPLICATION */}
      <Dialog
        open={newAppOpen}
        onOpenChange={(open) => {
          setNewAppOpen(open);
          if (!open) resetApplicationModalState();
        }}
      >
        <DialogContent className="max-w-md max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{editingAppId ? 'Edit Application' : 'Register New Application'}</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSaveApplication} className="space-y-3 mt-2">
            {isDuplicateApp && (
              <div className="p-2.5 rounded bg-amber-50 border border-amber-300 text-amber-800 text-xs flex items-start gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600 mt-0.5" />
                <div>
                  <strong>Duplicate Notice:</strong> An application with this Type, Authority, and Subclass already exists on this case. If this is a separate stream or resubmission, you may proceed.
                </div>
              </div>
            )}

            <div>
              <div className="flex items-center justify-between mb-1">
                <Label className="text-xs">Application Type</Label>
                <button
                  type="button"
                  onClick={() => setAddingCustomAppType(v => !v)}
                  className="text-[11px] font-medium text-[#1F4D44] hover:underline"
                >
                  {addingCustomAppType ? 'Close' : '+ New Type'}
                </button>
              </div>
              <Select
                value={appForm.application_type}
                onValueChange={handleApplicationTypeChange}
              >
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  {applicationTypeOptions.map(t => (
                    <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>
                  ))}
                  <SelectItem value="__add_custom_type__" className="text-[#1F4D44] font-medium">
                    + Add New Application Type...
                  </SelectItem>
                </SelectContent>
              </Select>
            </div>

            {addingCustomAppType && (
              <div className="p-2.5 rounded border border-emerald-200 bg-emerald-50/60 space-y-2">
                <p className="text-[11px] font-semibold text-[#1F4D44]">Add &amp; Save New Application Type</p>
                <div>
                  <Label className="text-[11px]">Application Type Name *</Label>
                  <Input
                    className="h-8 text-xs bg-white"
                    placeholder="e.g. Bridging Visa A, Police Clearance"
                    value={customAppTypeInput}
                    onChange={(e) => setCustomAppTypeInput(e.target.value)}
                  />
                </div>
                <div className="flex justify-end gap-1.5">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 text-xs"
                    onClick={() => {
                      setAddingCustomAppType(false);
                      setCustomAppTypeInput('');
                    }}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    disabled={savingAppType}
                    className="h-7 text-xs bg-[#1F4D44]"
                    onClick={handleSaveCustomAppType}
                  >
                    {savingAppType ? 'Saving...' : 'Save Type'}
                  </Button>
                </div>
              </div>
            )}

            {appForm.application_type === 'other' && (
              <div>
                <Label className="text-xs">Custom Application Name <span className="text-rose-500">*</span></Label>
                <Input
                  placeholder="Enter custom application name"
                  value={appForm.custom_application_type}
                  onChange={(e) => setAppForm({ ...appForm, custom_application_type: e.target.value })}
                  required
                />
              </div>
            )}

            <div className="grid grid-cols-2 gap-2">
              <div>
                <Label className="text-xs">Assessing Body / Authority</Label>
                <Select
                  value={appForm.authority_or_state}
                  onValueChange={(v) => setAppForm({ ...appForm, authority_or_state: v })}
                >
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {MASTER_AUTHORITIES.map(a => (
                      <SelectItem key={a.value} value={a.value}>{a.label}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label className="text-xs">Status</Label>
                <Select
                  value={appForm.status}
                  onValueChange={(v) => setAppForm({ ...appForm, status: v })}
                >
                  <SelectTrigger><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {APPLICATION_STATUS_OPTIONS.map(st => (
                      <SelectItem key={st.value} value={st.value}>{st.label}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>

            {/* Subclass / Stream & Related Points Section (Multiple Entries Supported) */}
            <div className="p-2.5 rounded-lg border border-slate-200 bg-slate-50/70 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <Label className="text-xs font-semibold text-slate-800">Subclass / Stream &amp; Points</Label>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setCustomSubclassRowIdx(0);
                      setAddingCustomSubclass(v => !v);
                    }}
                    className="text-[11px] font-medium text-slate-600 hover:text-[#1F4D44] hover:underline"
                  >
                    {addingCustomSubclass ? 'Close' : '+ New Subclass Option'}
                  </button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-6 px-2 text-[11px] border-[#1F4D44] text-[#1F4D44] hover:bg-emerald-50"
                    onClick={handleAddSubclassEntry}
                  >
                    <Plus className="h-3 w-3 mr-1" /> Add Subclass
                  </Button>
                </div>
              </div>

              <div className="space-y-1.5">
                {(appForm.subclass_entries || []).map((entry, idx) => (
                  <div key={idx} className="grid grid-cols-12 gap-2 items-center">
                    <div className={appForm.subclass_entries.length > 1 ? 'col-span-6' : 'col-span-7'}>
                      <Select
                        value={entry.subclass_or_stream || ''}
                        onValueChange={(v) => handleSubclassEntryChange(idx, v)}
                      >
                        <SelectTrigger className="h-8 text-xs bg-white">
                          <SelectValue placeholder="Select subclass" />
                        </SelectTrigger>
                        <SelectContent>
                          {subclassOptions.map(opt => (
                            <SelectItem key={opt.code} value={opt.code}>
                              {opt.label || opt.code}
                            </SelectItem>
                          ))}
                          <SelectItem value="__add_custom__" className="text-[#1F4D44] font-medium">
                            + Add New Subclass...
                          </SelectItem>
                        </SelectContent>
                      </Select>
                    </div>
                    <div className={appForm.subclass_entries.length > 1 ? 'col-span-5' : 'col-span-5'}>
                      <Input
                        type="number"
                        min="0"
                        className="h-8 text-xs bg-white"
                        placeholder="Points"
                        value={entry.points_claimed === '' || entry.points_claimed === null || entry.points_claimed === undefined ? '' : entry.points_claimed}
                        onChange={(e) => handleSubclassEntryPointsChange(idx, e.target.value)}
                      />
                    </div>
                    {appForm.subclass_entries.length > 1 && (
                      <div className="col-span-1 flex justify-end">
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          className="h-8 w-8 p-0 text-rose-500 hover:bg-rose-50"
                          onClick={() => handleRemoveSubclassEntry(idx)}
                          title="Remove subclass"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {addingCustomSubclass && (
              <div className="p-2.5 rounded border border-emerald-200 bg-emerald-50/60 space-y-2">
                <p className="text-[11px] font-semibold text-[#1F4D44]">Add & Save Custom Subclass / Stream</p>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <Label className="text-[11px]">Subclass / Stream *</Label>
                    <Input
                      className="h-8 text-xs bg-white"
                      placeholder="e.g. 482, 485"
                      value={customSubclassForm.code}
                      onChange={(e) => setCustomSubclassForm(prev => ({ ...prev, code: e.target.value }))}
                    />
                  </div>
                  <div>
                    <Label className="text-[11px]">Points (Manual)</Label>
                    <Input
                      type="number"
                      min="0"
                      className="h-8 text-xs bg-white"
                      placeholder="e.g. 80"
                      value={customSubclassForm.points}
                      onChange={(e) => setCustomSubclassForm(prev => ({ ...prev, points: e.target.value }))}
                    />
                  </div>
                </div>
                <div className="flex justify-end gap-1.5">
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    className="h-7 text-xs"
                    onClick={() => {
                      setAddingCustomSubclass(false);
                      setCustomSubclassForm({ code: '', points: '' });
                    }}
                  >
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    disabled={savingSubclass}
                    className="h-7 text-xs bg-[#1F4D44]"
                    onClick={handleSaveCustomSubclass}
                  >
                    {savingSubclass ? 'Saving...' : 'Save Subclass'}
                  </Button>
                </div>
              </div>
            )}

            <div>
              <Label className="text-xs">Sensitive Reference Identifier (TRN / EOI ID / SkillSelect)</Label>
              <Input
                placeholder={editingAppId ? 'Leave blank to keep existing identifier' : 'e.g. DHA-9876543210 or E01234567'}
                value={appForm.reference_identifier}
                onChange={(e) => setAppForm({ ...appForm, reference_identifier: e.target.value })}
              />
              <p className="text-[11px] text-slate-500 mt-0.5">Stored masked; unmasked only with recorded operational reason.</p>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <div>
                <Label className="text-xs">Submission Date</Label>
                <Input
                  type="date"
                  value={appForm.submission_date}
                  onChange={(e) => setAppForm({ ...appForm, submission_date: e.target.value })}
                />
              </div>
              <div>
                <Label className="text-xs">Next Deadline</Label>
                <Input
                  type="date"
                  value={appForm.deadline}
                  onChange={(e) => setAppForm({ ...appForm, deadline: e.target.value })}
                />
              </div>
            </div>

            <div>
              <Label className="text-xs">Operational Notes</Label>
              <Textarea
                placeholder="e.g. Primary skilled migration lodgement under ANZSCO 261313"
                value={appForm.notes}
                onChange={(e) => setAppForm({ ...appForm, notes: e.target.value })}
                rows={2}
              />
            </div>

            <DialogFooter className="mt-4">
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setNewAppOpen(false);
                  resetApplicationModalState();
                }}
              >
                Cancel
              </Button>
              <Button type="submit" className="bg-[#1F4D44]">
                {editingAppId ? 'Update Application' : 'Save Application'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL 2: APPLICATION DETAILS DRAWER */}
      <Dialog open={appDetailsOpen} onOpenChange={setAppDetailsOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Application Record Details</DialogTitle>
          </DialogHeader>
          {selectedAppDetails && (
            <div className="space-y-3 mt-2 text-xs">
              <div className="grid grid-cols-2 gap-3 p-3 bg-slate-50 rounded border border-slate-200">
                <div>
                  <span className="text-slate-500 block">Type:</span>
                  <span className={`font-semibold text-slate-900 ${selectedAppDetails.application_type === 'other' && selectedAppDetails.custom_application_type ? '' : 'capitalize'}`}>
                    {formatApplicationTypeLabel(selectedAppDetails, applicationTypeOptions)}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500 block">Status:</span>
                  <Badge variant="outline" className={`capitalize text-[11px] ${STATUS_BADGE_CLASS[selectedAppDetails.status] || ''}`}>
                    {selectedAppDetails.status?.replace(/_/g, ' ')}
                  </Badge>
                </div>
                <div>
                  <span className="text-slate-500 block">Authority / State:</span>
                  <span className="font-semibold text-slate-800">{selectedAppDetails.authority_or_state}</span>
                </div>
                <div>
                  <span className="text-slate-500 block">Subclass / Stream:</span>
                  <span className="font-semibold text-slate-800">
                    {Array.isArray(selectedAppDetails.subclass_entries) && selectedAppDetails.subclass_entries.length > 0
                      ? selectedAppDetails.subclass_entries.map(e => e.subclass_or_stream).join(' / ')
                      : (selectedAppDetails.subclass_or_stream || '—')}
                  </span>
                </div>
                <div className="col-span-2">
                  <span className="text-slate-500 block mb-1">Points Claimed:</span>
                  {Array.isArray(selectedAppDetails.subclass_entries) && selectedAppDetails.subclass_entries.length > 0 ? (
                    <div className="flex flex-wrap gap-1.5">
                      {selectedAppDetails.subclass_entries.map((entry, idx) => (
                        <Badge key={idx} variant="outline" className="bg-white text-slate-800 border-slate-300 text-[11px]">
                          {entry.subclass_or_stream}: {entry.points_claimed !== null && entry.points_claimed !== undefined ? `${entry.points_claimed} pts` : '—'}
                        </Badge>
                      ))}
                    </div>
                  ) : (
                    <span className="font-semibold text-slate-800">
                      {selectedAppDetails.points_claimed !== null && selectedAppDetails.points_claimed !== undefined ? `${selectedAppDetails.points_claimed} pts` : '—'}
                    </span>
                  )}
                </div>
                <div>
                  <span className="text-slate-500 block">Submission Date:</span>
                  <span className="text-slate-800">{selectedAppDetails.submission_date || '—'}</span>
                </div>
                <div>
                  <span className="text-slate-500 block">Next Deadline:</span>
                  <span className="text-slate-800">{selectedAppDetails.deadline || '—'}</span>
                </div>
                <div>
                  <span className="text-slate-500 block">Registered At:</span>
                  <span className="text-slate-800">{selectedAppDetails.created_at ? new Date(selectedAppDetails.created_at).toLocaleString() : '—'}</span>
                </div>
              </div>

              {selectedAppDetails.notes && (
                <div className="p-3 bg-white rounded border border-slate-200">
                  <span className="text-slate-500 block font-semibold mb-1">Operational Notes:</span>
                  <p className="text-slate-700">{selectedAppDetails.notes}</p>
                </div>
              )}

              <DialogFooter className="mt-4">
                <Button type="button" variant="outline" onClick={() => setAppDetailsOpen(false)}>Close</Button>
              </DialogFooter>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* MODAL 3: REVEAL IDENTIFIER (AUDITED) */}
      <Dialog open={revealModalOpen} onOpenChange={setRevealModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-slate-900">
              <Eye className="h-5 w-5 text-amber-600" />
              Audited Identifier Unmasking
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 mt-2">
            <div className="bg-amber-50 border border-amber-200 p-3 rounded text-xs text-amber-900 flex items-start gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-600" />
              <div>
                <strong>Zero-Trust Audit Log:</strong> Unmasking sensitive government reference numbers requires a recorded operational justification. Your identity and IP address are logged to the immutable audit repository.
              </div>
            </div>

            <div>
              <Label className="text-xs">Application</Label>
              <p className="text-sm font-semibold text-slate-800">
                {selectedAppToReveal?.authority_or_state} — {selectedAppToReveal?.application_type?.replace('_', ' ')}
              </p>
            </div>

            <div>
              <Label className="text-xs">Mandatory Operational Reason</Label>
              <Textarea
                placeholder="e.g. Cross-referencing SkillSelect invitation round results against DHA portal"
                value={revealReason}
                onChange={(e) => setRevealReason(e.target.value)}
                rows={3}
                className="mt-1"
                required
              />
            </div>

            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setRevealModalOpen(false)}>Cancel</Button>
              <Button onClick={handleRevealIdentifier} className="bg-[#1F4D44]">
                Confirm & Unmask
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>

      {/* MODAL 4: STORE PORTAL LOGIN IN VAULT */}
      <Dialog open={newVaultOpen} onOpenChange={setNewVaultOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Store Government Portal Login in Vault</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreateVault} className="space-y-3 mt-2">
            <div className="bg-emerald-50 border border-emerald-200 p-3 rounded text-xs text-emerald-800 flex items-start gap-2">
              <Lock className="h-4 w-4 shrink-0 text-emerald-600 mt-0.5" />
              <div>
                <strong>Zero-Visibility Storage:</strong> Passwords are encrypted with AES-256 GCM before saving. Case Managers can only sign in via the LEAMSS Chrome Extension on whitelisted Government Portals — passwords are never revealed or copied.
              </div>
            </div>

            {whitelistedPortals.length > 0 && (
              <div>
                <Label className="text-xs">Verified Government Portal Quick-Select</Label>
                <Select
                  value={whitelistedPortals.some((p) => p.url === vaultForm.portal_url) ? vaultForm.portal_url : ''}
                  onValueChange={(url) => {
                    const found = whitelistedPortals.find((p) => p.url === url);
                    if (found) {
                      setVaultForm((prev) => ({
                        ...prev,
                        portal_name: found.name,
                        portal_url: found.url,
                      }));
                    }
                  }}
                >
                  <SelectTrigger className="mt-1">
                    <SelectValue placeholder="Choose a whitelisted Government Portal..." />
                  </SelectTrigger>
                  <SelectContent className="max-h-60">
                    {whitelistedPortals.map((p) => (
                      <SelectItem key={p.url} value={p.url}>
                        [{p.country}] {p.name}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}

            <div>
              <Label className="text-xs">Portal / Authority Name</Label>
              <Input
                placeholder="e.g. DHA ImmiAccount, Live in Melbourne, SkillSelect"
                value={vaultForm.portal_name}
                onChange={(e) => setVaultForm({ ...vaultForm, portal_name: e.target.value })}
                required
              />
            </div>
            <div>
              <Label className="text-xs">Whitelisted Portal Login URL (HTTPS)</Label>
              <Input
                placeholder="https://online.immi.gov.au"
                value={vaultForm.portal_url}
                onChange={(e) => setVaultForm({ ...vaultForm, portal_url: e.target.value })}
                required
              />
              <p className="text-[11px] text-slate-500 mt-1">
                Only verified Government Portal domains are permitted for auto-fill. Google, WhatsApp, and non-gov URLs are strictly blocked.
              </p>
            </div>
            <div>
              <Label className="text-xs">Account Username / ID</Label>
              <Input
                placeholder="client.immi.username"
                value={vaultForm.username_or_id}
                onChange={(e) => setVaultForm({ ...vaultForm, username_or_id: e.target.value })}
                required
              />
            </div>
            <div>
              <Label className="text-xs">Secret / Password</Label>
              <Input
                type="password"
                placeholder="••••••••••••"
                value={vaultForm.secret_value}
                onChange={(e) => setVaultForm({ ...vaultForm, secret_value: e.target.value })}
                required
              />
            </div>
            <div>
              <Label className="text-xs">Operational Notes</Label>
              <Textarea
                placeholder="e.g. Client primary visa lodgement account"
                value={vaultForm.notes}
                onChange={(e) => setVaultForm({ ...vaultForm, notes: e.target.value })}
                rows={2}
              />
            </div>
            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setNewVaultOpen(false)}>Cancel</Button>
              <Button type="submit" className="bg-[#1F4D44]">Encrypt &amp; Save in Vault</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL 5: PROTECTED HASH FOR SILENT GOVERNMENT PORTAL PASTE (OPTION 2) */}
      <Dialog
        open={checkoutOpen}
        onOpenChange={(open) => {
          setCheckoutOpen(open);
          if (!open) {
            setAutofillStatus(null);
            setProtectedHashSession(null);
            setHashCountdown(0);
            setAutofillLaunching(false);
            setCheckoutReason('');
          }
        }}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-slate-900">
              <ShieldCheck className="h-5 w-5 text-[#1F4D44]" />
              Protected Hash (Gov Portal Paste Only)
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 mt-2">
            <div className="bg-emerald-50 border border-emerald-200 p-3 rounded text-xs text-emerald-900 flex items-start gap-2">
              <Lock className="h-4 w-4 shrink-0 mt-0.5 text-emerald-600" />
              <div>
                <strong>Hashed Copy, Real Paste on Gov Portal Only:</strong> Copy the protected hash below and press <strong>Cmd+V</strong> inside the <strong>Password</strong> box on your open Government Portal tab. Pasting into WhatsApp, Notepad, or Google pastes <strong>only the unusable hash</strong>.
              </div>
            </div>

            <div className="bg-slate-50 border border-slate-200 rounded p-3 text-xs space-y-1">
              <div className="flex justify-between">
                <span className="text-slate-500">Portal:</span>
                <span className="font-semibold text-slate-800">{selectedVaultToCheckout?.portal_name}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Account Username:</span>
                <span className="font-mono text-slate-800">{selectedVaultToCheckout?.username_or_id}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Authorized Origin:</span>
                <span className="font-mono text-emerald-700 font-medium">
                  {selectedVaultToCheckout?.autofill_origin || selectedVaultToCheckout?.portal_url || 'Not verified'}
                </span>
              </div>
            </div>

            {!extensionReady && (
              <div className="bg-amber-50 border border-amber-300 p-3 rounded text-xs text-amber-900 flex items-start gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-600" />
                <div>
                  <strong>One-Time Setup Needed:</strong> Load the silent extension once in Chrome so pasting on{' '}
                  <span className="font-mono">{selectedVaultToCheckout?.autofill_origin || 'the Gov Portal'}</span>{' '}
                  converts this hash into the real password automatically (no extension login ever needed).
                  <Button
                    type="button"
                    size="sm"
                    variant="link"
                    onClick={() => setExtensionGuideOpen(true)}
                    className="p-0 h-auto ml-1 text-amber-900 underline text-xs"
                  >
                    1-minute setup
                  </Button>
                </div>
              </div>
            )}

            {!protectedHashSession ? (
              <div>
                <div className="flex justify-between items-center">
                  <Label className="text-xs">Mandatory Operational Reason</Label>
                  <span className={`text-[11px] ${checkoutReason.trim().length >= 5 ? 'text-emerald-600' : 'text-slate-400'}`}>
                    {checkoutReason.trim().length}/5 min chars
                  </span>
                </div>
                <Textarea
                  placeholder="e.g. Logging into ImmiAccount to attach medical examination clearance"
                  value={checkoutReason}
                  onChange={(e) => setCheckoutReason(e.target.value)}
                  rows={3}
                  minLength={5}
                  className="mt-1"
                />
              </div>
            ) : (
              <div className="bg-slate-900 text-white p-4 rounded-lg space-y-2.5" data-testid="vault-protected-hash-box">
                <div className="flex justify-between items-center text-[11px] text-slate-400 font-mono">
                  <span>PROTECTED HASH (SINGLE-USE)</span>
                  <span className="text-amber-400 font-semibold">{hashCountdown}s remaining</span>
                </div>
                <div className="bg-slate-950 border border-slate-700 rounded p-2.5 font-mono text-xs text-emerald-400 break-all select-all">
                  {protectedHashSession.hashValue}
                </div>
                <div className="flex items-center justify-between gap-2">
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => {
                      navigator.clipboard.writeText(protectedHashSession.hashValue);
                      toast.success(`Protected hash copied — press Cmd+V in ${protectedHashSession.allowedOrigin} password field`);
                    }}
                    className="bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex-1"
                    data-testid="vault-copy-hash-btn"
                  >
                    <Copy className="h-3.5 w-3.5 mr-1.5" /> Copy Protected Hash
                  </Button>
                </div>
                <p className="text-[11px] text-slate-400 leading-relaxed">
                  • <strong>On {protectedHashSession.allowedOrigin}</strong> (Password box): silently converts to the real hidden password.
                  <br />• <strong>On WhatsApp / Notepad / Google:</strong> pastes ONLY this hash string.
                </p>
              </div>
            )}

            {autofillStatus && (
              <div
                className={`p-3 rounded-lg text-xs border flex items-start gap-2 ${
                  autofillStatus.state === 'filled'
                    ? 'bg-emerald-50 border-emerald-300 text-emerald-900'
                    : autofillStatus.state === 'hash_ready'
                    ? 'bg-teal-50 border-teal-300 text-teal-900'
                    : autofillStatus.state === 'warning'
                    ? 'bg-amber-50 border-amber-300 text-amber-900'
                    : autofillStatus.state === 'blocked_domain' || autofillStatus.state === 'error' || autofillStatus.state === 'expired'
                    ? 'bg-rose-50 border-rose-300 text-rose-900'
                    : 'bg-slate-900 border-slate-700 text-slate-100'
                }`}
                data-testid="vault-autofill-status"
              >
                {autofillStatus.state === 'filled' || autofillStatus.state === 'hash_ready' ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0 mt-0.5 text-emerald-600" />
                ) : autofillStatus.state === 'warning' ? (
                  <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-600" />
                ) : autofillStatus.state === 'blocked_domain' || autofillStatus.state === 'error' || autofillStatus.state === 'expired' ? (
                  <XCircle className="h-4 w-4 shrink-0 mt-0.5 text-rose-600" />
                ) : (
                  <RefreshCw className="h-4 w-4 shrink-0 mt-0.5 animate-spin text-emerald-400" />
                )}
                <div>
                  <div className="font-semibold capitalize">{String(autofillStatus.state || '').replace(/_/g, ' ')}</div>
                  <div className="mt-0.5">{autofillStatus.message}</div>
                </div>
              </div>
            )}

            <DialogFooter className="mt-4">
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  setAutofillStatus(null);
                  setProtectedHashSession(null);
                  setHashCountdown(0);
                  setAutofillLaunching(false);
                  setCheckoutReason('');
                  setCheckoutOpen(false);
                }}
              >
                Close
              </Button>
              {!protectedHashSession && (
                <Button
                  onClick={handleGenerateProtectedHash}
                  disabled={autofillLaunching || checkoutReason.trim().length < 5}
                  className="bg-[#1F4D44] hover:bg-[#163832]"
                  data-testid="vault-confirm-autofill-btn"
                >
                  <KeyRound className="h-3.5 w-3.5 mr-1.5" />
                  {autofillLaunching ? 'Generating Hash...' : 'Generate & Copy Protected Hash'}
                </Button>
              )}
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>

      {/* MODAL 5B: ONE-TIME SILENT CHROME EXTENSION SETUP GUIDE */}
      <Dialog open={extensionGuideOpen} onOpenChange={setExtensionGuideOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-[#1F4D44]" />
              One-Time Silent Chrome Extension Setup
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 text-xs text-slate-700 mt-1">
            <div className="bg-slate-50 border border-slate-200 rounded p-3 space-y-1.5">
              <p className="font-semibold text-slate-900">How Silent Copy-Hash &amp; Paste works:</p>
              <ul className="list-disc pl-4 space-y-1">
                <li>No extension login or popup needed — runs 100% silently in Chrome.</li>
                <li>In LEAMSS, copy the <strong>Protected Hash</strong> (real password is never displayed or copied).</li>
                <li>Press <strong>Cmd+V</strong> in your open <strong>ImmiAccount / Gov Portal</strong> Password box → converts silently into the real hidden password.</li>
                <li>Press <strong>Cmd+V</strong> in <strong>WhatsApp, Notepad, or Google</strong> → pastes only the unusable hash string.</li>
              </ul>
            </div>

            <ol className="list-decimal pl-5 space-y-1.5">
              <li>Open Chrome and go to <code className="bg-slate-100 px-1.5 py-0.5 rounded font-mono">chrome://extensions</code>.</li>
              <li>Enable <strong>Developer mode</strong> (toggle in the top-right corner).</li>
              <li>Click <strong>Load unpacked</strong> and select the project&apos;s <code className="bg-slate-100 px-1.5 py-0.5 rounded font-mono">chrome-extension/</code> folder.</li>
              <li>Return to LEAMSS — the Vault header turns green automatically (and your already-open ImmiAccount tabs are ready immediately).</li>
            </ol>

            <DialogFooter className="mt-3">
              <Button type="button" onClick={() => setExtensionGuideOpen(false)} className="bg-[#1F4D44]">
                Got It
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>

      {/* MODAL 6: ISSUE GRANULAR TEMPORARY GRANT */}
      <Dialog open={newGrantOpen} onOpenChange={setNewGrantOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Issue Temporary Access Grant</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreateGrant} className="space-y-3 mt-2">
            <div>
              <Label className="text-xs">Target Staff Member</Label>
              {staffList && staffList.length > 0 && (
                <div className="mb-2">
                  <Select
                    value={staffList.some(s => s.id === grantForm.user_id || s.email === grantForm.user_id) ? grantForm.user_id : ''}
                    onValueChange={(val) => setGrantForm(prev => ({ ...prev, user_id: val }))}
                  >
                    <SelectTrigger className="text-xs">
                      <SelectValue placeholder="Quick-select team member..." />
                    </SelectTrigger>
                    <SelectContent>
                      {staffList.map((s) => (
                        <SelectItem key={s.id} value={s.email || s.id} className="text-xs">
                          {s.name} ({s.email}) — {s.role?.replace('_', ' ')}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              )}
              <Input
                placeholder="Or enter staff ID or email manually..."
                value={grantForm.user_id}
                onChange={(e) => setGrantForm({ ...grantForm, user_id: e.target.value })}
                required
              />
            </div>

            <div>
              <Label className="text-xs">Resource Scope</Label>
              <Select
                value={grantForm.resource_scope}
                onValueChange={(v) => setGrantForm({ ...grantForm, resource_scope: v })}
              >
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="case">Entire Case (Standard Coverage)</SelectItem>
                  <SelectItem value="applications">Applications Only</SelectItem>
                  <SelectItem value="documents">Documents Only</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div>
              <Label className="text-xs font-semibold block mb-1.5">Granular Permitted Actions</Label>
              <div className="space-y-1.5 p-2.5 rounded bg-slate-50 border border-slate-200 max-h-44 overflow-y-auto">
                {GRANULAR_ACTION_OPTIONS.map((action) => {
                  const isChecked = grantForm.permissions.includes(action.id);
                  return (
                    <label key={action.id} className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={isChecked}
                        onChange={(e) => {
                          if (e.target.checked) {
                            setGrantForm(prev => ({ ...prev, permissions: [...prev.permissions, action.id] }));
                          } else {
                            setGrantForm(prev => ({ ...prev, permissions: prev.permissions.filter(p => p !== action.id) }));
                          }
                        }}
                        className="rounded border-slate-300 text-[#1F4D44] focus:ring-[#1F4D44]"
                      />
                      <span>{action.label}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div>
              <Label className="text-xs">Duration (Hours, Max 720h / 30 Days)</Label>
              <Input
                type="number"
                min="1"
                max="720"
                value={grantForm.expires_in_hours}
                onChange={(e) => setGrantForm({ ...grantForm, expires_in_hours: parseInt(e.target.value) || 24 })}
              />
            </div>

            <div>
              <Label className="text-xs">Mandatory Operational Justification</Label>
              <Textarea
                placeholder="e.g. Covering for primary case manager on annual leave"
                value={grantForm.reason}
                onChange={(e) => setGrantForm({ ...grantForm, reason: e.target.value })}
                rows={2}
                required
              />
            </div>

            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setNewGrantOpen(false)}>Cancel</Button>
              <Button type="submit" className="bg-[#1F4D44]">Issue Grant</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL 7: REASSIGN CASE MANAGER */}
      <Dialog open={reassignOpen} onOpenChange={setReassignOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Reassign Primary Case Manager</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleReassignManager} className="space-y-3 mt-2">
            <p className="text-xs text-slate-500">
              Reassigning updates the canonical case manager for this case. Permanent case-assignment access will transfer to the new manager immediately.
            </p>

            <div>
              <Label className="text-xs">New Case Manager</Label>
              <Select
                value={reassignManagerId}
                onValueChange={setReassignManagerId}
              >
                <SelectTrigger><SelectValue placeholder="Select case manager..." /></SelectTrigger>
                <SelectContent>
                  {staffList
                    .filter(s => s.role === 'case_manager' || s.role === 'admin')
                    .map(m => (
                      <SelectItem key={m.id} value={m.id}>
                        {m.name} ({m.email})
                      </SelectItem>
                    ))}
                </SelectContent>
              </Select>
            </div>

            <div>
              <Label className="text-xs">Reassignment Reason</Label>
              <Textarea
                placeholder="e.g. Workload rebalancing or specialized skills assessment requirement"
                value={reassignReason}
                onChange={(e) => setReassignReason(e.target.value)}
                rows={2}
              />
            </div>

            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setReassignOpen(false)}>Cancel</Button>
              <Button type="submit" className="bg-[#1F4D44]">Confirm Reassignment</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL 8: SUBMIT ACCESS REQUEST */}
      <Dialog open={newRequestOpen} onOpenChange={setNewRequestOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Request Sensitive Action Elevation</DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreateAccessRequest} className="space-y-3 mt-2">
            <div>
              <Label className="text-xs">Action Requested</Label>
              <Select
                value={requestForm.action}
                onValueChange={(v) => setRequestForm({ ...requestForm, action: v })}
              >
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="identifier.reveal">Reveal Protected Identifier (EOI / Reference ID)</SelectItem>
                  <SelectItem value="credential.access">Access Credential Vault</SelectItem>
                  <SelectItem value="case.mail.reveal_code_tier_a">Reveal Tier A Mailbox Login Code (ImmiAccount)</SelectItem>
                  <SelectItem value="document.preview">Preview Confidential Document</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <div>
              <Label className="text-xs">Target Resource Identifier</Label>
              <Input
                placeholder="e.g. Application ID, Document ID, or Credential ID"
                value={requestForm.resource_id}
                onChange={(e) => setRequestForm({ ...requestForm, resource_id: e.target.value })}
                required
              />
            </div>

            <div>
              <Label className="text-xs">Resource Label / Description</Label>
              <Input
                placeholder="e.g. VETASSESS Reference Number or DHA ImmiAccount"
                value={requestForm.resource_name}
                onChange={(e) => setRequestForm({ ...requestForm, resource_name: e.target.value })}
              />
            </div>

            <div>
              <Label className="text-xs">Requested Access Duration (Hours)</Label>
              <Input
                type="number"
                min="1"
                max="168"
                value={requestForm.requested_duration_hours}
                onChange={(e) => setRequestForm({ ...requestForm, requested_duration_hours: parseInt(e.target.value) || 24 })}
              />
            </div>

            <div>
              <Label className="text-xs">Business Justification Reason (min. 5 characters)</Label>
              <Textarea
                placeholder="e.g. Required to verify EOI ID or upload documents during lodgement"
                value={requestForm.reason}
                onChange={(e) => setRequestForm({ ...requestForm, reason: e.target.value })}
                minLength={5}
                rows={3}
                required
              />
              <p className="text-[11px] text-slate-500 mt-1">
                {(requestForm.reason || '').trim().length}/5 characters minimum — logged to immutable audit trail.
              </p>
            </div>

            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setNewRequestOpen(false)}>Cancel</Button>
              <Button type="submit" className="bg-[#1F4D44]">Submit Request</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL 9: DECIDE ACCESS REQUEST (APPROVE/REJECT) */}
      <Dialog open={decisionModalOpen} onOpenChange={setDecisionModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>
              {decisionType === 'approved' ? 'Approve Access Request' : 'Reject Access Request'}
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 mt-2">
            <p className="text-xs text-slate-600">
              Request by <strong>{selectedRequestToDecide?.requester_name}</strong> for action{' '}
              <strong className="font-mono">{selectedRequestToDecide?.action}</strong>.
            </p>

            <div>
              <Label className="text-xs">Approver Notes (Optional)</Label>
              <Textarea
                placeholder="e.g. Approved for duration of lodgement preparation"
                value={decisionNotes}
                onChange={(e) => setDecisionNotes(e.target.value)}
                rows={2}
              />
            </div>

            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setDecisionModalOpen(false)}>Cancel</Button>
              <Button
                onClick={handleDecideRequest}
                className={decisionType === 'approved' ? 'bg-emerald-700 hover:bg-emerald-800 text-white' : 'bg-red-700 hover:bg-red-800 text-white'}
              >
                Confirm {decisionType === 'approved' ? 'Approval' : 'Rejection'}
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>

      {/* MODAL: EMAIL DETAIL VIEWER (DECRYPTED VIA VAULT + ATTACHMENT SAVE + CLIENT SHARE) */}
      <Dialog open={emailDetailModalOpen} onOpenChange={setEmailDetailModalOpen}>
        <DialogContent className="w-[95vw] max-w-3xl max-h-[88vh] overflow-y-auto overflow-x-hidden p-5 sm:p-6">
          <DialogHeader className="min-w-0 pr-6">
            <DialogTitle className="flex items-center gap-2 text-base font-semibold text-slate-900 min-w-0">
              <Mail className="h-5 w-5 text-[#1F4D44] shrink-0" />
              <span className="break-words min-w-0">{selectedEmail?.subject || 'Email Details'}</span>
            </DialogTitle>
          </DialogHeader>

          {selectedEmail && (
            <div className="space-y-4 text-xs mt-1 min-w-0 w-full">
              {/* Header Box */}
              <div className="bg-slate-50 p-3.5 rounded-lg border border-slate-200 space-y-2 min-w-0">
                <div className="flex flex-wrap justify-between items-start gap-2 min-w-0">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="break-all">
                      <span className="text-slate-500 font-medium">From: </span>
                      <span className="font-semibold text-slate-900">{selectedEmail.from}</span>
                    </div>
                    <div className="break-all">
                      <span className="text-slate-500 font-medium">To: </span>
                      <span className="font-mono text-slate-800">{Array.isArray(selectedEmail.to) ? selectedEmail.to.join(', ') : selectedEmail.to}</span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5 shrink-0">
                    <Badge className="capitalize text-[10px] bg-emerald-100 text-emerald-800">
                      {selectedEmail.category?.replace('_', ' ')}
                    </Badge>
                    {selectedEmail.shared_to_client && (
                      <Badge className="text-[10px] bg-indigo-100 text-indigo-800">
                        Shared to Client Portal
                      </Badge>
                    )}
                  </div>
                </div>
                <div className="flex flex-wrap justify-between gap-2 text-slate-500 text-[11px] pt-2 border-t border-slate-200">
                  <span>Received: {selectedEmail.received_at ? new Date(selectedEmail.received_at).toLocaleString() : '—'}</span>
                  <span>Matched By: <strong className="text-slate-700 capitalize">{selectedEmail.matched_by?.replace('_', ' ')}</strong></span>
                </div>
              </div>

              {/* Codes Panel Shortcut if this email contains an OTP */}
              {selectedEmail.code_meta && (
                <div className="p-3 rounded-lg bg-amber-50 border border-amber-300 flex flex-wrap items-center justify-between gap-3">
                  <div className="min-w-0 flex-1">
                    <p className="font-bold text-amber-950 text-xs">
                      Login Code Redacted in Body ({selectedEmail.code_meta.portal_name} — Vault Tier {selectedEmail.code_meta.vault_tier})
                    </p>
                    <p className="text-[11px] text-amber-800">
                      Use the audited &quot;Show Code&quot; flow to decrypt and view this temporary passcode.
                    </p>
                  </div>
                  <Button
                    size="sm"
                    className="bg-amber-700 hover:bg-amber-800 text-white text-xs shrink-0"
                    onClick={() => {
                      const matchingCode = caseCodes.find((c) => c.email_id === selectedEmail.id) || selectedEmail.code_meta;
                      setEmailDetailModalOpen(false);
                      handleOpenCodeReveal(matchingCode);
                    }}
                  >
                    <Unlock className="h-3.5 w-3.5 mr-1.5" /> Show Code
                  </Button>
                </div>
              )}

              {/* Decrypted Body Box */}
              <div className="min-w-0">
                <Label className="text-xs font-semibold text-slate-700 mb-1.5 block">Message Content (Decrypted via Vault Master Key):</Label>
                <div className="p-4 bg-white border border-slate-200 rounded-lg whitespace-pre-wrap break-words font-sans text-slate-800 text-xs leading-relaxed max-h-64 overflow-y-auto shadow-inner">
                  {selectedEmail.body_decrypted || selectedEmail.body_text || 'No message content available.'}
                </div>
              </div>

              {/* Attachments with View, Download & 1-Click Save to Case Documents */}
              {selectedEmail.attachments && selectedEmail.attachments.length > 0 && (
                <div className="min-w-0">
                  <Label className="text-xs font-semibold text-slate-700 mb-1.5 block">
                    Attachments ({selectedEmail.attachments.length}):
                  </Label>
                  <div className="space-y-2">
                    {selectedEmail.attachments.map((att) => (
                      <div key={att.id} className="flex flex-col gap-2 p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs min-w-0">
                        <div className="flex items-start justify-between gap-2 min-w-0">
                          <div className="flex items-center gap-2 min-w-0 flex-1">
                            <Paperclip className="h-4 w-4 text-slate-500 shrink-0" />
                            <span className="font-medium text-slate-800 break-all">{att.filename}</span>
                            <span className="text-slate-400 text-[11px] shrink-0 whitespace-nowrap">({(att.size / 1024).toFixed(1)} KB)</span>
                          </div>
                          <Badge variant="outline" className={`text-[10px] shrink-0 ${att.scan_result === 'clean' ? 'border-emerald-300 text-emerald-700 bg-emerald-50' : 'border-rose-300 text-rose-700 bg-rose-50'}`}>
                            {att.scan_result === 'clean' ? 'Virus Scan: Clean' : 'Quarantined'}
                          </Badge>
                        </div>
                        {att.scan_result === 'clean' && (
                          <div className="flex flex-wrap items-center justify-end gap-2 pt-1.5 border-t border-slate-200/70">
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              className="h-7 px-2.5 text-[11px] border-slate-300 text-slate-700 hover:bg-white"
                              onClick={() => handleMailboxAttachment(selectedEmail.id, att, true)}
                              data-testid={`cm-view-att-${att.id}`}
                              title="View attachment"
                            >
                              <Eye className="h-3.5 w-3.5 mr-1 text-slate-600" /> View
                            </Button>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              className="h-7 px-2.5 text-[11px] border-slate-300 text-slate-700 hover:bg-white"
                              onClick={() => handleMailboxAttachment(selectedEmail.id, att, false)}
                              data-testid={`cm-download-att-${att.id}`}
                              title="Download attachment"
                            >
                              <Download className="h-3.5 w-3.5 mr-1 text-slate-600" /> Download
                            </Button>
                            {att.saved_as_document_id ? (
                              <Badge className="bg-emerald-600 text-white text-[10px] py-1 px-2 gap-1">
                                <FileCheck className="h-3 w-3" /> Saved to Docs
                              </Badge>
                            ) : (
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                className="h-7 px-2.5 text-[11px] border-[#1F4D44] text-[#1F4D44] hover:bg-emerald-50"
                                disabled={savingAttachmentId === att.id}
                                onClick={() => handleSaveAttachmentToDocs(selectedEmail.id, att)}
                              >
                                <FolderPlus className="h-3 w-3 mr-1" />
                                {savingAttachmentId === att.id ? 'Saving...' : 'Save to Case Documents'}
                              </Button>
                            )}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <DialogFooter className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap justify-between items-center gap-2">
                <div className="flex items-center gap-1.5 flex-wrap">
                  {caseMailboxes.length > 0 && selectedEmail.status !== 'draft' && (
                    <>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-8 text-xs border-emerald-600 text-[#1F4D44] hover:bg-emerald-50"
                        disabled={caseMailboxes[0].status !== 'active' || (sendQuota && sendQuota.can_send === false)}
                        onClick={() => openComposeModal('reply', selectedEmail)}
                      >
                        <Reply className="h-3.5 w-3.5 mr-1" /> Reply
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-8 text-xs border-slate-300 text-slate-700 hover:bg-slate-50"
                        disabled={caseMailboxes[0].status !== 'active' || (sendQuota && sendQuota.can_send === false)}
                        onClick={() => openComposeModal('reply_all', selectedEmail)}
                      >
                        <ReplyAll className="h-3.5 w-3.5 mr-1" /> Reply All
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        className="h-8 text-xs border-slate-300 text-slate-700 hover:bg-slate-50"
                        disabled={caseMailboxes[0].status !== 'active' || (sendQuota && sendQuota.can_send === false)}
                        onClick={() => openComposeModal('forward', selectedEmail)}
                      >
                        <Forward className="h-3.5 w-3.5 mr-1" /> Forward
                      </Button>
                    </>
                  )}
                  {selectedEmail.category !== 'login_code' && !selectedEmail.has_code && selectedEmail.status !== 'draft' && (
                    selectedEmail.shared_to_client ? (
                      <Badge className="bg-indigo-100 text-indigo-800 py-1.5 px-2.5 text-xs">
                        <CheckCircle2 className="h-3.5 w-3.5 mr-1 inline" /> Shared to Client Portal
                      </Badge>
                    ) : (
                      <Button
                        type="button"
                        size="sm"
                        className="h-8 bg-indigo-600 hover:bg-indigo-700 text-white text-xs"
                        onClick={() => setShareModalOpen(true)}
                      >
                        <Share2 className="h-3.5 w-3.5 mr-1.5" /> Share to Client Portal
                      </Button>
                    )
                  )}
                </div>
                <Button type="button" variant="outline" size="sm" className="h-8 text-xs" onClick={() => setEmailDetailModalOpen(false)}>Close</Button>
              </DialogFooter>
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* MODAL: COMPOSE / REPLY / REPLY-ALL / FORWARD FROM CASE ADDRESS (PROMPT 4D) */}
      <Dialog open={composeModalOpen} onOpenChange={setComposeModalOpen}>
        <DialogContent className="max-w-xl max-h-[88vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <Send className="h-4 w-4 text-[#1F4D44]" />
              <span>
                {composeForm.mode === 'reply' ? 'Reply from Case Mailbox' :
                 composeForm.mode === 'reply_all' ? 'Reply All from Case Mailbox' :
                 composeForm.mode === 'forward' ? 'Forward from Case Mailbox' :
                 'New Email from Case Mailbox'}
              </span>
            </DialogTitle>
          </DialogHeader>

          <form onSubmit={handleSendEmail} className="space-y-3 text-xs mt-2">
            {/* Locked From = Case Mailbox Address + DKIM Badge */}
            <div className="p-2.5 rounded-lg bg-emerald-50/70 border border-emerald-200 flex flex-wrap items-center justify-between gap-2">
              <div>
                <span className="text-slate-500 font-medium">From: </span>
                <span className="font-mono font-bold text-slate-900">{caseMailboxes[0]?.address || 'Not Allocated'}</span>
              </div>
              <Badge className="bg-emerald-600 text-white text-[10px]">DKIM Signed &bull; RFC 5322 Threaded</Badge>
            </div>

            <div>
              <Label className="text-xs font-semibold">To (comma-separated)</Label>
              <Input
                required
                placeholder="recipient@example.com"
                value={composeForm.to}
                onChange={(e) => setComposeForm((p) => ({ ...p, to: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>

            <div>
              <Label className="text-xs font-semibold">CC (optional)</Label>
              <Input
                placeholder="cc@example.com"
                value={composeForm.cc}
                onChange={(e) => setComposeForm((p) => ({ ...p, cc: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>

            <div>
              <Label className="text-xs font-semibold">Subject</Label>
              <Input
                required
                placeholder="Email subject"
                value={composeForm.subject}
                onChange={(e) => setComposeForm((p) => ({ ...p, subject: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>

            <div>
              <Label className="text-xs font-semibold">Message Body</Label>
              <Textarea
                rows={6}
                required
                placeholder="Write your official message..."
                value={composeForm.body}
                onChange={(e) => setComposeForm((p) => ({ ...p, body: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>

            {/* Attach Files from Case Documents */}
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-2">
              <div className="flex items-center justify-between">
                <Label className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                  <Paperclip className="h-3.5 w-3.5 text-slate-500" />
                  <span>Attach Files from Case Documents ({composeForm.document_ids.length} selected)</span>
                </Label>
              </div>
              {caseDocumentsList.length === 0 ? (
                <p className="text-[11px] text-slate-500 italic">No documents uploaded on this case yet.</p>
              ) : (
                <div className="max-h-32 overflow-y-auto space-y-1 pr-1">
                  {caseDocumentsList.map((doc) => {
                    const checked = composeForm.document_ids.includes(doc.id);
                    return (
                      <label
                        key={doc.id}
                        className={`flex items-center justify-between p-1.5 rounded border cursor-pointer text-[11px] ${
                          checked ? 'bg-emerald-50 border-emerald-300' : 'bg-white border-slate-200 hover:bg-slate-50'
                        }`}
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => {
                              setComposeForm((p) => ({
                                ...p,
                                document_ids: checked
                                  ? p.document_ids.filter((id) => id !== doc.id)
                                  : [...p.document_ids, doc.id],
                              }));
                            }}
                          />
                          <span className="font-medium text-slate-800 truncate">{doc.filename || doc.document_type}</span>
                        </div>
                        <span className="text-[10px] text-slate-400 shrink-0 ml-2">{doc.document_type}</span>
                      </label>
                    );
                  })}
                </div>
              )}
            </div>

            {/* Case Signature Toggle & Preview */}
            <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 space-y-1.5">
              <label className="flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={composeForm.include_signature}
                  onChange={(e) => setComposeForm((p) => ({ ...p, include_signature: e.target.checked }))}
                />
                <span>Append Official LEAMSS Case Signature</span>
              </label>
              {composeForm.include_signature && (
                <div className="pl-5 text-[11px] text-slate-500 font-mono leading-snug">
                  --<br />
                  LEAMSS Case Operations | Case Ref: {caseData?.case_id || caseId}<br />
                  Official Case Mailbox: {caseMailboxes[0]?.address}
                </div>
              )}
            </div>

            <DialogFooter className="mt-3">
              <Button type="button" variant="outline" onClick={() => setComposeModalOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={composeSending} className="bg-[#1F4D44] hover:bg-[#163832] text-white">
                <Send className="h-3.5 w-3.5 mr-1.5" />
                {composeSending ? 'Sending...' : (
                  composeForm.mode === 'reply' ? 'Send Reply' :
                  composeForm.mode === 'reply_all' ? 'Send Reply All' :
                  composeForm.mode === 'forward' ? 'Forward Email' :
                  'Send Email'
                )}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: AUDITED CODES PANEL OTP REVEAL (VAULT TIER ENFORCED) */}
      <Dialog open={codeRevealModalOpen} onOpenChange={(open) => { setCodeRevealModalOpen(open); if (!open) { setRevealedCodeData(null); setCodeRevealCountdown(0); } }}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <KeyRound className="h-5 w-5 text-amber-700" />
              <span>Audited Login Code Reveal</span>
            </DialogTitle>
          </DialogHeader>

          {selectedCodeToReveal && (
            <div className="space-y-4 text-xs mt-2">
              <div className="p-3 bg-slate-50 rounded-lg border border-slate-200 flex items-center justify-between">
                <div>
                  <p className="font-bold text-slate-900">{selectedCodeToReveal.portal_name}</p>
                  <p className="text-[11px] text-slate-500">Masked Preview: <span className="font-mono font-bold">{selectedCodeToReveal.code_preview}</span></p>
                </div>
                <Badge className={selectedCodeToReveal.vault_tier === 'A' ? 'bg-rose-100 text-rose-800' : 'bg-amber-100 text-amber-900'}>
                  Vault Tier {selectedCodeToReveal.vault_tier}
                </Badge>
              </div>

              {revealedCodeData ? (
                <div className="p-4 bg-emerald-50 border border-emerald-300 rounded-lg text-center space-y-2.5">
                  <p className="text-[11px] font-semibold text-emerald-800 uppercase tracking-wider">
                    {revealedCodeData.is_forwarding_confirmation ? 'Gmail Forwarding Confirmation' : 'Decrypted One-Time Passcode'}
                  </p>
                  <div className="flex items-center justify-center gap-3 flex-wrap">
                    <span className="font-mono text-xl font-extrabold tracking-[0.2em] text-emerald-950 select-all break-all" data-testid="revealed-otp-code">
                      {revealedCodeData.code}
                    </span>
                    <Button
                      size="sm"
                      variant="outline"
                      className="h-8 text-xs border-emerald-500 text-emerald-800"
                      onClick={() => {
                        navigator.clipboard.writeText(revealedCodeData.code);
                        toast.success('Code copied to clipboard');
                      }}
                    >
                      <Copy className="h-3.5 w-3.5 mr-1" /> Copy
                    </Button>
                  </div>
                  {revealedCodeData.confirmation_link && (
                    <div className="pt-2 border-t border-emerald-200 space-y-1.5 text-left">
                      <p className="text-[11px] font-semibold text-emerald-900">Forwarding Confirmation Link:</p>
                      <div className="flex items-center gap-2">
                        <a
                          href={revealedCodeData.confirmation_link}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-[11px] font-mono text-teal-800 underline truncate flex-1"
                        >
                          {revealedCodeData.confirmation_link}
                        </a>
                        <Button
                          size="sm"
                          variant="outline"
                          className="h-7 text-[10px] shrink-0"
                          onClick={() => {
                            navigator.clipboard.writeText(revealedCodeData.confirmation_link);
                            toast.success('Confirmation link copied');
                          }}
                        >
                          <ExternalLink className="h-3 w-3 mr-1" /> Copy Link
                        </Button>
                      </div>
                    </div>
                  )}
                  <p className="text-[11px] text-emerald-700">
                    Auto-hiding in <strong>{codeRevealCountdown}s</strong> &bull; View recorded in <code>case_email_audit</code>
                  </p>
                </div>
              ) : (
                <form onSubmit={handleSubmitCodeReveal} className="space-y-3">
                  <div>
                    <Label className="text-xs font-semibold text-slate-700">Operational Reason (Mandatory for Audit Log)</Label>
                    <Input
                      required
                      minLength={3}
                      placeholder="e.g., ImmiAccount 2FA login or Gmail forwarding confirmation"
                      value={codeRevealReason}
                      onChange={(e) => setCodeRevealReason(e.target.value)}
                      className="mt-1 text-xs"
                    />
                  </div>

                  {tierABlockedInfo && (
                    <div className="p-3 bg-rose-50 border border-rose-300 rounded-lg text-rose-900 space-y-2">
                      <div className="flex items-start gap-2">
                        <ShieldAlert className="h-4 w-4 text-rose-700 shrink-0 mt-0.5" />
                        <div>
                          <p className="font-bold">Vault Tier A Approval Required</p>
                          <p className="text-[11px] mt-0.5">{tierABlockedInfo.message}</p>
                        </div>
                      </div>
                      <Button
                        type="button"
                        size="sm"
                        className="w-full bg-rose-700 hover:bg-rose-800 text-white text-xs"
                        onClick={handleRequestTierAApproval}
                      >
                        Request Tier A Approval from Case Head / Admin
                      </Button>
                    </div>
                  )}

                  <DialogFooter className="mt-3">
                    <Button type="button" variant="outline" onClick={() => setCodeRevealModalOpen(false)}>Cancel</Button>
                    <Button type="submit" disabled={revealingCode} className="bg-amber-700 hover:bg-amber-800 text-white">
                      <Unlock className="h-3.5 w-3.5 mr-1.5" /> {revealingCode ? 'Decrypting...' : 'Reveal Code (Audited)'}
                    </Button>
                  </DialogFooter>
                </form>
              )}
            </div>
          )}
        </DialogContent>
      </Dialog>

      {/* MODAL: IMPORT OLD EMAILS — GOOGLE TAKEOUT MBOX UPLOAD (PROMPT 4E) */}
      <Dialog open={mboxImportOpen} onOpenChange={setMboxImportOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <Upload className="h-5 w-5 text-teal-700" />
              <span>Import Old Emails (Google Takeout MBOX)</span>
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCaseMboxImport} className="space-y-3 text-xs mt-2">
            <p className="text-slate-600">
              Upload a Google Takeout <code>.mbox</code> export for this case. Emails are de-duplicated by Message-ID, scanned by recognition rules, Vault-encrypted, and temporary files are immediately deleted after import.
            </p>
            <Input
              type="file"
              accept=".mbox,.eml,application/mbox"
              onChange={(e) => setMboxImportFile(e.target.files?.[0] || null)}
              className="text-xs"
            />
            {mboxImporting && (
              <div className="p-3 bg-teal-50 border border-teal-200 rounded text-teal-900 text-xs">
                Parsing MBOX archive, deduplicating Message-IDs, and running government email recognition...
              </div>
            )}
            {mboxImportReport && (
              <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 space-y-1 text-[11px]">
                <div className="font-bold text-emerald-900">Import Finished — {mboxImportReport.status}</div>
                <div>Total Parsed: <strong>{mboxImportReport.total_messages}</strong></div>
                <div>Imported: <strong>{mboxImportReport.imported_count}</strong> &bull; Duplicates Skipped: <strong>{mboxImportReport.duplicate_count}</strong></div>
                <div>Government Emails Recognized: <strong>{mboxImportReport.recognized_gov_count}</strong></div>
                <div>Errors: <strong>{mboxImportReport.error_count}</strong> &bull; Temp File Deleted: <strong>{mboxImportReport.temp_file_deleted ? 'Yes' : 'No'}</strong></div>
                {mboxImportReport.errors?.length > 0 && (
                  <div className="mt-2 pt-2 border-t border-emerald-200 max-h-24 overflow-y-auto text-rose-800">
                    {mboxImportReport.errors.map((errItem, idx) => (
                      <div key={idx}>Msg #{errItem.index}: {errItem.error}</div>
                    ))}
                  </div>
                )}
              </div>
            )}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setMboxImportOpen(false)}>Close</Button>
              <Button type="submit" disabled={mboxImporting || !mboxImportFile} className="bg-[#1F4D44] hover:bg-[#163832] text-white">
                {mboxImporting ? 'Importing...' : 'Upload & Import MBOX'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: SHARE SINGLE LETTER TO CLIENT PORTAL */}
      <Dialog open={shareModalOpen} onOpenChange={setShareModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <Share2 className="h-5 w-5 text-indigo-600" />
              <span>Share Letter to Client Portal</span>
            </DialogTitle>
          </DialogHeader>
          <div className="space-y-3 text-xs mt-2">
            <div className="p-3 bg-indigo-50 border border-indigo-200 rounded-lg text-indigo-900">
              Only this single official letter (<strong>{selectedEmail?.subject}</strong>) and its clean attachments will be shared to the client&apos;s portal. The client never sees the full Case Mailbox or any login codes.
            </div>
            <div>
              <Label className="text-xs font-semibold text-slate-700">Optional Note for Client</Label>
              <Textarea
                rows={3}
                placeholder="e.g., Congratulations! Please find your SkillSelect invitation letter attached."
                value={shareNote}
                onChange={(e) => setShareNote(e.target.value)}
                className="mt-1 text-xs"
              />
            </div>
            <DialogFooter className="mt-3">
              <Button type="button" variant="outline" onClick={() => setShareModalOpen(false)}>Cancel</Button>
              <Button
                type="button"
                disabled={sharingEmail}
                onClick={handleShareToClient}
                className="bg-indigo-600 hover:bg-indigo-700 text-white"
              >
                {sharingEmail ? 'Sharing...' : 'Confirm Share to Client'}
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>

      {/* MODAL: SAVE NEW DRAFT EMAIL */}
      <Dialog open={draftModalOpen} onOpenChange={setDraftModalOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <FileEdit className="h-5 w-5 text-[#1F4D44]" />
              <span>Save Draft Email (Case Drafts Folder)</span>
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSaveDraft} className="space-y-3 text-xs mt-2">
            <div>
              <Label className="text-xs font-semibold">To (comma-separated)</Label>
              <Input
                placeholder="e.g., skilled@liveinmelbourne.vic.gov.au"
                value={draftForm.to}
                onChange={(e) => setDraftForm((p) => ({ ...p, to: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>
            <div>
              <Label className="text-xs font-semibold">CC (optional)</Label>
              <Input
                placeholder="Optional CC addresses"
                value={draftForm.cc}
                onChange={(e) => setDraftForm((p) => ({ ...p, cc: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>
            <div>
              <Label className="text-xs font-semibold">Subject</Label>
              <Input
                required
                placeholder="Subject line"
                value={draftForm.subject}
                onChange={(e) => setDraftForm((p) => ({ ...p, subject: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>
            <div>
              <Label className="text-xs font-semibold">Message Body (Vault-encrypted at rest)</Label>
              <Textarea
                rows={5}
                required
                placeholder="Write draft correspondence..."
                value={draftForm.body}
                onChange={(e) => setDraftForm((p) => ({ ...p, body: e.target.value }))}
                className="mt-1 text-xs"
              />
            </div>
            <DialogFooter className="mt-3">
              <Button type="button" variant="outline" onClick={() => setDraftModalOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={savingDraft} className="bg-[#1F4D44] hover:bg-[#163832] text-white">
                {savingDraft ? 'Saving...' : 'Save Draft'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: SKILLSELECT PRE-IMPORT CHECKLIST (M013) */}
      <Dialog open={checklistModalOpen} onOpenChange={setChecklistModalOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <CheckCircle2 className="h-5 w-5 text-teal-700" />
              <span>SkillSelect Pre-Import Checklist</span>
            </DialogTitle>
          </DialogHeader>

          {checklistLoading ? (
            <div className="py-8 text-center text-xs text-slate-500">Loading pre-import checklist...</div>
          ) : checklistData ? (
            <div className="space-y-4 text-xs mt-2">
              <div className="bg-teal-50 border border-teal-200 p-3 rounded-lg text-teal-900 text-xs">
                <strong>Pre-Import Verification:</strong> Check that these exact details match the legacy EOI record before initiating the import in ImmiAccount.
              </div>

              <div className="space-y-2.5 bg-slate-50 p-3 rounded-lg border border-slate-200">
                <div className="flex justify-between items-center py-1 border-b border-slate-200">
                  <span className="text-slate-500 font-medium">Nominated Occupation:</span>
                  <span className="font-bold text-slate-900">{checklistData.nominated_occupation || 'Software Engineer (261313)'}</span>
                </div>
                <div className="flex justify-between items-center py-1 border-b border-slate-200">
                  <span className="text-slate-500 font-medium">Masked Client Email:</span>
                  <span className="font-mono font-bold text-slate-900">{checklistData.checklist?.email_masked || '—'}</span>
                </div>
                <div className="flex justify-between items-center py-1 border-b border-slate-200">
                  <span className="text-slate-500 font-medium">Masked Date of Birth:</span>
                  <span className="font-mono font-bold text-slate-900">{checklistData.checklist?.date_of_birth_masked || '—'}</span>
                </div>
                <div className="flex justify-between items-center py-1">
                  <span className="text-slate-500 font-medium">Masked Passport Country:</span>
                  <span className="font-mono font-bold text-slate-900">{checklistData.checklist?.passport_country_masked || '—'}</span>
                </div>
              </div>

              <div className="text-[11px] text-slate-500 italic">
                Note: To unmask full cleartext identifiers, use the audited &quot;Reveal Identifier&quot; action with operational reason.
              </div>

              <DialogFooter className="mt-4">
                <Button type="button" onClick={() => setChecklistModalOpen(false)} className="bg-[#1F4D44]">Done Checking</Button>
              </DialogFooter>
            </div>
          ) : null}
        </DialogContent>
      </Dialog>

      {/* MODAL: SIMULATE INBOUND EMAIL (LOCAL TEST TOOL) */}
      <Dialog open={simulateModalOpen} onOpenChange={setSimulateModalOpen}>
        <DialogContent className="max-w-md max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-base">
              <Sparkles className="h-5 w-5 text-emerald-600" />
              <span>Simulate Inbound Email on Localhost</span>
            </DialogTitle>
          </DialogHeader>

          <div className="space-y-4 text-xs mt-2">
            <p className="text-slate-600 leading-normal">
              Test the end-to-end inbound pipeline (MIME parsing, 4-step matching, per-country recognition rules, timeline/task/My Today automation, Vault encryption, and Codes Panel):
            </p>

            <div className="space-y-2">
              <Label className="text-xs font-semibold">Select Official Email Scenario:</Label>
              <div className="space-y-2">
                {[
                  { id: 'invitation', label: '1. SkillSelect 190 Invitation (+ PDF Attachment)', desc: 'Labels Invitation, attaches PDF for 1-click Save to Docs & Share to Client' },
                  { id: 'login_code', label: '2. ImmiAccount 2FA Login Code (Vault Tier A)', desc: 'Isolates 6-digit Tier A OTP in Codes Panel (redacted from body)' },
                  { id: 'login_code_tier_b', label: '3. VETASSESS Verification Code (Vault Tier B)', desc: 'Isolates 6-digit Tier B OTP in Codes Panel' },
                  { id: 'rfi', label: '4. Section 56 Request for Information (+ PDF)', desc: 'Creates urgent RFI task, timeline entry, and My Today alert' },
                  { id: 'roi', label: '5. Victoria Nomination ROI Outcome', desc: 'Recognizes state nomination ROI selection' },
                  { id: 'receipt', label: '6. Official Payment Receipt (+ PDF)', desc: 'Labels Receipt with clean PDF attachment' },
                  { id: 'expiry', label: '7. SkillSelect EOI Expiry Notice', desc: 'Labels Expiry & creates high-priority expiry review task' },
                  { id: 'unmatched_triage', label: '8. Unmatched Email -> Triage Queue', desc: 'Routes to Team Mailbox -> Triage Queue for manual filing' },
                ].map((sc) => (
                  <div
                    key={sc.id}
                    onClick={() => setSimulateType(sc.id)}
                    className={`p-2.5 rounded-lg border cursor-pointer transition-all ${
                      simulateType === sc.id ? 'border-emerald-600 bg-emerald-50/70 shadow-sm' : 'border-slate-200 hover:bg-slate-50'
                    }`}
                  >
                    <div className="font-semibold text-slate-900">{sc.label}</div>
                    <div className="text-[11px] text-slate-500 mt-0.5">{sc.desc}</div>
                  </div>
                ))}
              </div>
            </div>

            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setSimulateModalOpen(false)}>Cancel</Button>
              <Button
                onClick={() => handleSimulateInbound(simulateType)}
                disabled={simulatingEmail}
                className="bg-[#1F4D44] hover:bg-[#163832]"
              >
                {simulatingEmail ? 'Transmitting...' : 'Deliver to Case Mailbox'}
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>

      {/* MODAL: ALLOCATE CLIENT CASE MAILBOX ON AMAZON WORKMAIL (ADMIN & CASE HEAD ONLY) */}
      <Dialog open={allocateMailboxOpen} onOpenChange={setAllocateMailboxOpen}>
        <DialogContent className="max-w-lg max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Mail className="h-5 w-5 text-[#1F4D44]" />
              Allocate Client Case Mailbox (@{workspaceSummary?.case_domain || 'cases.leamss.com'})
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleCreateMailbox} className="space-y-3 text-xs mt-1">
            <div className="bg-emerald-50 border border-emerald-200 p-3 rounded text-emerald-900">
              <strong>Admin &amp; Case Head Only:</strong> Creates a standalone Amazon WorkMail mailbox (real Chrome webmail login + 50 GB storage, $4/mo) that syncs into LEAMSS and auto-forwards to all selected Case Managers.
            </div>

            <div>
              <Label className="text-xs">Client Mailbox Address (editable — leave blank to auto-generate)</Label>
              <Input
                placeholder={`e.g. panu@${workspaceSummary?.case_domain || 'cases.leamss.com'}`}
                value={allocateMailboxForm.custom_address}
                onChange={(e) => setAllocateMailboxForm({ ...allocateMailboxForm, custom_address: e.target.value })}
                className="mt-1 font-mono text-xs"
              />
            </div>

            <div className="space-y-1.5 border border-amber-200 rounded-md p-2.5 bg-amber-50/50">
              <Label className="text-xs font-semibold text-amber-950">
                Standalone Chrome Webmail Password (for <code>/webmail</code> Login — Encrypted in Vault)
              </Label>
              <div className="flex gap-1.5">
                <Input
                  type="text"
                  placeholder="Min 8 chars (Upper, lower, digit, symbol)"
                  value={allocateMailboxForm.mailbox_password}
                  onChange={(e) => setAllocateMailboxForm({ ...allocateMailboxForm, mailbox_password: e.target.value })}
                  className="bg-white font-mono text-xs"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="shrink-0 border-amber-500 text-amber-900 hover:bg-amber-100"
                  onClick={() => setAllocateMailboxForm((prev) => ({ ...prev, mailbox_password: generateStrongMailboxPassword() }))}
                >
                  Generate
                </Button>
              </div>
              <p className="text-[11px] text-amber-900">
                Admin / Case Head can open <strong>Webmail Login</strong> anytime to launch this client&apos;s standalone Gmail-style inbox in Chrome.
              </p>
            </div>

            <div className="space-y-2 border border-slate-200 rounded-md p-2.5 bg-slate-50/70">
              <Label className="text-xs font-semibold text-slate-800">
                Forward Full Emails to Case Managers ({allocateMailboxForm.forward_to_emails.length})
              </Label>

              {allocateMailboxForm.forward_to_emails.length > 0 ? (
                <div className="flex flex-wrap gap-1.5">
                  {allocateMailboxForm.forward_to_emails.map((emailAddr) => (
                    <span
                      key={emailAddr}
                      className="inline-flex items-center gap-1 bg-emerald-100 text-emerald-900 border border-emerald-300 px-2 py-0.5 rounded-full font-mono text-[11px]"
                    >
                      {emailAddr}
                      <button
                        type="button"
                        onClick={() => removeForwardRecipient(setAllocateMailboxForm, emailAddr)}
                        className="text-emerald-700 hover:text-red-600 ml-0.5"
                        title="Remove recipient"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
              ) : (
                <p className="text-[11px] text-slate-500">No Case Manager added yet. Select from staff below or type an email ID.</p>
              )}

              {staffList.length > 0 && (
                <Select
                  value=""
                  onValueChange={(val) => addForwardRecipient(setAllocateMailboxForm, val)}
                >
                  <SelectTrigger className="bg-white text-xs">
                    <SelectValue placeholder="+ Add Case Manager / Case Head / Staff..." />
                  </SelectTrigger>
                  <SelectContent>
                    {staffList
                      .filter((s) => s.email && !allocateMailboxForm.forward_to_emails.includes(s.email.toLowerCase()))
                      .map((s) => (
                        <SelectItem key={s.id} value={s.email} className="text-xs">
                          {s.name} ({s.email}) — {s.role?.replace(/_/g, ' ')}
                        </SelectItem>
                      ))}
                  </SelectContent>
                </Select>
              )}

              <div className="flex gap-1.5">
                <Input
                  type="email"
                  placeholder="Add another Case Manager email (e.g. cm2@leamss.com)"
                  value={allocateMailboxForm.new_forward_email}
                  onChange={(e) => setAllocateMailboxForm({ ...allocateMailboxForm, new_forward_email: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      addForwardRecipient(setAllocateMailboxForm, allocateMailboxForm.new_forward_email);
                    }
                  }}
                  className="bg-white font-mono text-xs"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="shrink-0 border-emerald-600 text-emerald-800 hover:bg-emerald-50"
                  onClick={() => addForwardRecipient(setAllocateMailboxForm, allocateMailboxForm.new_forward_email)}
                >
                  <Plus className="h-3.5 w-3.5 mr-1" /> Add
                </Button>
              </div>
            </div>

            <div className="flex items-center gap-2 pt-1">
              <input
                id="alloc-forward-toggle"
                type="checkbox"
                checked={allocateMailboxForm.forwarding_enabled}
                onChange={(e) => setAllocateMailboxForm({ ...allocateMailboxForm, forwarding_enabled: e.target.checked })}
                className="rounded border-slate-300"
              />
              <Label htmlFor="alloc-forward-toggle" className="text-xs cursor-pointer">
                Auto-forward full inbound government emails to all selected Case Manager email IDs
              </Label>
            </div>

            <div>
              <Label className="text-xs">Legacy / Previous Email Addresses (optional, comma-separated)</Label>
              <Input
                placeholder="old.client@gmail.com"
                value={allocateMailboxForm.legacy_addresses_text}
                onChange={(e) => setAllocateMailboxForm({ ...allocateMailboxForm, legacy_addresses_text: e.target.value })}
                className="mt-1 font-mono text-xs"
              />
            </div>

            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setAllocateMailboxOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={savingMailboxConfig} className="bg-[#1F4D44] hover:bg-[#163832]">
                {savingMailboxConfig ? 'Allocating...' : 'Allocate Client Mailbox'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: EDIT CASE MANAGER FORWARDING & WORKSPACE GROUP (ADMIN & CASE HEAD ONLY) */}
      <Dialog open={editForwardingOpen} onOpenChange={setEditForwardingOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Forward className="h-5 w-5 text-[#1F4D44]" />
              Manage Client Mailbox &amp; Case Manager Forwarding
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSaveForwarding} className="space-y-3 text-xs mt-1">
            <div>
              <Label className="text-xs">Client Case Mailbox Address (@{workspaceSummary?.case_domain || 'case.leamss.com'})</Label>
              <Input
                placeholder={`e.g. panu@${workspaceSummary?.case_domain || 'case.leamss.com'}`}
                value={editForwardingForm.address}
                onChange={(e) => setEditForwardingForm({ ...editForwardingForm, address: e.target.value })}
                className="mt-1 font-mono text-xs font-semibold"
              />
              <p className="text-[11px] text-slate-500 mt-1">
                Admin / Case Head can update this to match the client address under Google Workspace (e.g. <code>panu@case.leamss.com</code>).
              </p>
            </div>

            <div className="space-y-2 border border-slate-200 rounded-md p-2.5 bg-slate-50/70">
              <Label className="text-xs font-semibold text-slate-800">
                Forward Full Inbound Emails To ({editForwardingForm.forward_to_emails.length} Case {editForwardingForm.forward_to_emails.length === 1 ? 'Manager' : 'Managers'})
              </Label>

              {editForwardingForm.forward_to_emails.length > 0 ? (
                <div className="flex flex-wrap gap-1.5">
                  {editForwardingForm.forward_to_emails.map((emailAddr) => (
                    <span
                      key={emailAddr}
                      className="inline-flex items-center gap-1 bg-emerald-100 text-emerald-900 border border-emerald-300 px-2 py-0.5 rounded-full font-mono text-[11px]"
                    >
                      {emailAddr}
                      <button
                        type="button"
                        onClick={() => removeForwardRecipient(setEditForwardingForm, emailAddr)}
                        className="text-emerald-700 hover:text-red-600 ml-0.5"
                        title="Remove recipient"
                      >
                        <X className="h-3 w-3" />
                      </button>
                    </span>
                  ))}
                </div>
              ) : (
                <p className="text-[11px] text-amber-700">No forwarding recipients selected — add one or more Case Manager email IDs below.</p>
              )}

              {staffList.length > 0 && (
                <Select
                  value=""
                  onValueChange={(val) => addForwardRecipient(setEditForwardingForm, val)}
                >
                  <SelectTrigger className="bg-white text-xs">
                    <SelectValue placeholder="+ Add Case Manager / Case Head / Staff..." />
                  </SelectTrigger>
                  <SelectContent>
                    {staffList
                      .filter((s) => s.email && !editForwardingForm.forward_to_emails.includes(s.email.toLowerCase()))
                      .map((s) => (
                        <SelectItem key={s.id} value={s.email} className="text-xs">
                          {s.name} ({s.email}) — {s.role?.replace(/_/g, ' ')}
                        </SelectItem>
                      ))}
                  </SelectContent>
                </Select>
              )}

              <div className="flex gap-1.5">
                <Input
                  type="email"
                  placeholder="Add another Case Manager email (e.g. cm2@leamss.com)"
                  value={editForwardingForm.new_forward_email}
                  onChange={(e) => setEditForwardingForm({ ...editForwardingForm, new_forward_email: e.target.value })}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      addForwardRecipient(setEditForwardingForm, editForwardingForm.new_forward_email);
                    }
                  }}
                  className="bg-white font-mono text-xs"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="shrink-0 border-emerald-600 text-emerald-800 hover:bg-emerald-50"
                  onClick={() => addForwardRecipient(setEditForwardingForm, editForwardingForm.new_forward_email)}
                >
                  <Plus className="h-3.5 w-3.5 mr-1" /> Add
                </Button>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <input
                id="edit-forward-toggle"
                type="checkbox"
                checked={editForwardingForm.forwarding_enabled}
                onChange={(e) => setEditForwardingForm({ ...editForwardingForm, forwarding_enabled: e.target.checked })}
                className="rounded border-slate-300"
              />
              <Label htmlFor="edit-forward-toggle" className="text-xs cursor-pointer">
                Enable automatic full email forwarding to all selected Case Managers
              </Label>
            </div>

            <div>
              <Label className="text-xs">Legacy Forwarding Addresses (comma-separated)</Label>
              <Input
                placeholder="old.address@gmail.com"
                value={editForwardingForm.legacy_addresses_text}
                onChange={(e) => setEditForwardingForm({ ...editForwardingForm, legacy_addresses_text: e.target.value })}
                className="mt-1 font-mono text-xs"
              />
            </div>

            <div className="space-y-1.5 border border-amber-200 rounded-md p-2.5 bg-amber-50/50">
              <Label className="text-xs font-semibold text-amber-950">
                Standalone Chrome Webmail Password {editForwardingForm.has_mailbox_password ? '(Saved & Encrypted in Vault — leave blank to keep)' : '(Set for /webmail Chrome Login)'}
              </Label>
              <div className="flex gap-1.5">
                <Input
                  type="password"
                  placeholder={editForwardingForm.has_mailbox_password ? '•••••••••••• (Encrypted in Vault)' : 'Enter standalone webmail password'}
                  value={editForwardingForm.mailbox_password}
                  onChange={(e) => setEditForwardingForm({ ...editForwardingForm, mailbox_password: e.target.value })}
                  className="bg-white font-mono text-xs"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  className="shrink-0 border-amber-500 text-amber-900 hover:bg-amber-100"
                  onClick={() => setEditForwardingForm((prev) => ({ ...prev, mailbox_password: generateStrongMailboxPassword() }))}
                >
                  Generate
                </Button>
              </div>
            </div>

            <div>
              <Label className="text-xs">Mailbox Status</Label>
              <Select
                value={editForwardingForm.status}
                onValueChange={(val) => setEditForwardingForm({ ...editForwardingForm, status: val })}
              >
                <SelectTrigger className="mt-1 text-xs">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="active">Active</SelectItem>
                  <SelectItem value="suspended">Suspended</SelectItem>
                </SelectContent>
              </Select>
            </div>

            <DialogFooter className="mt-4">
              <Button type="button" variant="outline" onClick={() => setEditForwardingOpen(false)}>Cancel</Button>
              <Button type="submit" disabled={savingMailboxConfig} className="bg-[#1F4D44] hover:bg-[#163832]">
                {savingMailboxConfig ? 'Saving...' : 'Save Forwarding Settings'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: AMAZON SES + S3 CONNECTION & SYNC (ADMIN ONLY) */}
      <Dialog open={canConfigureSes && workspaceSettingsOpen} onOpenChange={setWorkspaceSettingsOpen}>
        <DialogContent className="w-[95vw] max-w-2xl max-h-[88vh] overflow-y-auto overflow-x-hidden p-5 sm:p-6">
          <DialogHeader className="min-w-0 pr-6">
            <DialogTitle className="flex items-center gap-2 text-base font-semibold text-slate-900 min-w-0">
              <Shield className="h-5 w-5 text-amber-700 shrink-0" />
              <span className="break-words min-w-0">
                Amazon SES + S3 Settings (@{workspaceConfigForm.case_domain || 'cases.leamss.com'})
              </span>
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSaveWorkspaceConfig} className="space-y-3.5 text-xs mt-1 min-w-0 w-full">
            <div className="bg-amber-50 border border-amber-200 p-3.5 rounded-lg text-amber-950 space-y-1.5 min-w-0">
              <div className="font-semibold break-words">
                3-Step AWS SES + S3 Setup (~$1 / month total for unlimited client mailboxes + /webmail Chrome login):
              </div>
              <ol className="list-decimal pl-4 space-y-1 text-[11px] leading-relaxed break-words">
                <li>
                  In <strong>AWS Console ({workspaceConfigForm.aws_region}) → Amazon SES → Identities</strong>, verify domain <code className="bg-white px-1 rounded break-all">{workspaceConfigForm.case_domain || 'cases.leamss.com'}</code> (Easy DKIM) and add MX (<code className="bg-white px-1 rounded break-all">10 inbound-smtp.{workspaceConfigForm.aws_region}.amazonaws.com</code>) + SPF + DKIM records in MilesWeb Zone Editor.
                </li>
                <li>
                  Create a private S3 bucket (SSE-KMS) and an <strong>SES Email Receiving Rule Set</strong> delivering mail for <code className="bg-white px-1 rounded break-all">{workspaceConfigForm.case_domain || 'cases.leamss.com'}</code> to S3 prefix <code className="bg-white px-1 rounded">{workspaceConfigForm.s3_prefix || 'inbound/'}</code>.
                </li>
                <li>
                  Enter your <strong>AWS IAM Access Key ID</strong> &amp; <strong>Secret Access Key</strong> below (encrypted in Vault) — LEAMSS auto-syncs every 30s into <strong>/webmail</strong> + <strong>Case Mailbox</strong> and forwards copies to Case Managers via Amazon SES.
                </li>
              </ol>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 min-w-0">
              <div className="min-w-0">
                <Label className="text-xs">Case Sub-domain</Label>
                <Input
                  placeholder="cases.leamss.com"
                  value={workspaceConfigForm.case_domain}
                  onChange={(e) => setWorkspaceConfigForm({ ...workspaceConfigForm, case_domain: e.target.value })}
                  required
                  className="mt-1 font-mono text-xs w-full"
                />
              </div>
              <div className="min-w-0">
                <Label className="text-xs">AWS Region (SES Inbound-Capable)</Label>
                <Select
                  value={workspaceConfigForm.aws_region}
                  onValueChange={(val) => setWorkspaceConfigForm((prev) => ({ ...prev, aws_region: val }))}
                >
                  <SelectTrigger className="mt-1 text-xs font-mono w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="eu-west-1">eu-west-1 (Europe — Ireland)</SelectItem>
                    <SelectItem value="ap-southeast-2">ap-southeast-2 (Asia Pacific — Sydney)</SelectItem>
                    <SelectItem value="us-east-1">us-east-1 (US East — N. Virginia)</SelectItem>
                    <SelectItem value="us-west-2">us-west-2 (US West — Oregon)</SelectItem>
                    <SelectItem value="eu-central-1">eu-central-1 (Europe — Frankfurt)</SelectItem>
                    <SelectItem value="ap-northeast-1">ap-northeast-1 (Asia Pacific — Tokyo)</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 min-w-0">
              <div className="min-w-0">
                <Label className="text-xs">S3 Inbound Bucket Name</Label>
                <Input
                  placeholder="leamss-case-emails-eu-west-1"
                  value={workspaceConfigForm.s3_bucket}
                  onChange={(e) => setWorkspaceConfigForm({ ...workspaceConfigForm, s3_bucket: e.target.value })}
                  required
                  className="mt-1 font-mono text-xs w-full"
                />
              </div>
              <div className="min-w-0">
                <Label className="text-xs">S3 Key Prefix</Label>
                <Input
                  placeholder="inbound/"
                  value={workspaceConfigForm.s3_prefix}
                  onChange={(e) => setWorkspaceConfigForm({ ...workspaceConfigForm, s3_prefix: e.target.value })}
                  className="mt-1 font-mono text-xs w-full"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 min-w-0">
              <div className="min-w-0">
                <Label className="text-xs">AWS Access Key ID</Label>
                <Input
                  placeholder="AKIA..."
                  value={workspaceConfigForm.aws_access_key_id}
                  onChange={(e) => setWorkspaceConfigForm({ ...workspaceConfigForm, aws_access_key_id: e.target.value })}
                  className="mt-1 font-mono text-xs w-full"
                />
              </div>
              <div className="min-w-0">
                <Label className="text-xs block truncate" title={workspaceConfigForm.has_aws_secret ? 'AWS Secret Access Key (Saved & Encrypted — leave blank to keep)' : 'AWS Secret Access Key'}>
                  AWS Secret Access Key {workspaceConfigForm.has_aws_secret ? '(Saved & Encrypted — blank to keep)' : ''}
                </Label>
                <Input
                  type="password"
                  placeholder={workspaceConfigForm.has_aws_secret ? '•••••••••••• (Encrypted in Vault)' : 'Enter AWS Secret Access Key'}
                  value={workspaceConfigForm.aws_secret_access_key}
                  onChange={(e) => setWorkspaceConfigForm({ ...workspaceConfigForm, aws_secret_access_key: e.target.value })}
                  className="mt-1 font-mono text-xs w-full"
                />
              </div>
            </div>

            <div className="min-w-0">
              <Label className="text-xs">Default Tech / Admin Forward-To Emails (comma-separated, optional)</Label>
              <Input
                placeholder="tech@leamss.com"
                value={workspaceConfigForm.default_forward_to_emails_text}
                onChange={(e) => setWorkspaceConfigForm({ ...workspaceConfigForm, default_forward_to_emails_text: e.target.value })}
                className="mt-1 font-mono text-xs w-full"
              />
              <div className="text-[11px] text-slate-500 mt-1">
                Any email listed here automatically receives forwarded copies from all active client mailboxes by default.
              </div>
            </div>

            <div className="bg-slate-50 border border-slate-200 rounded-md p-2.5 text-[11px] text-slate-600 flex items-center justify-between gap-2 min-w-0">
              <span className="truncate font-mono min-w-0 flex-1">
                SNS Webhook (optional): {BACKEND_URL}/api/case-mailbox/webhook/inbound
              </span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                className="h-7 px-2 text-[11px] shrink-0"
                onClick={() => {
                  navigator.clipboard.writeText(`${BACKEND_URL}/api/case-mailbox/webhook/inbound`);
                  toast.success('SNS Webhook URL copied');
                }}
              >
                <Copy className="h-3 w-3 mr-1" /> Copy
              </Button>
            </div>

            <div className="flex flex-col sm:flex-row sm:flex-wrap items-start sm:items-center gap-3 pt-1">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={workspaceConfigForm.sync_enabled}
                  onChange={(e) => setWorkspaceConfigForm({ ...workspaceConfigForm, sync_enabled: e.target.checked })}
                  className="rounded border-slate-300 shrink-0"
                />
                <span>Enable 30s Automatic S3 Inbound Sync</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={workspaceConfigForm.default_forward_enabled}
                  onChange={(e) => setWorkspaceConfigForm({ ...workspaceConfigForm, default_forward_enabled: e.target.checked })}
                  className="rounded border-slate-300 shrink-0"
                />
                <span>Auto-forward full emails via Amazon SES to Case Managers</span>
              </label>
            </div>

            <DialogFooter className="mt-4 pt-3 border-t border-slate-100 flex flex-wrap justify-between items-center gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={syncingWorkspace}
                onClick={handleSyncGoogleWorkspace}
                className="border-teal-600 text-teal-800 hover:bg-teal-50 sm:mr-auto"
              >
                <RefreshCw className={`h-3.5 w-3.5 mr-1.5 ${syncingWorkspace ? 'animate-spin' : ''}`} />
                {syncingWorkspace ? 'Syncing...' : 'Sync SES / S3 Now'}
              </Button>
              <div className="flex items-center gap-2 flex-wrap">
                <Button type="button" size="sm" variant="outline" onClick={() => setWorkspaceSettingsOpen(false)}>Cancel</Button>
                <Button type="submit" size="sm" disabled={savingMailboxConfig} className="bg-[#1F4D44] hover:bg-[#163832]">
                  {savingMailboxConfig ? 'Encrypting & Saving...' : 'Save Amazon SES Settings'}
                </Button>
              </div>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>

      {/* MODAL: CLIENT CHROME WEBMAIL LOGIN (ADMIN/HEAD CREDENTIALS OR CASE MANAGER LAUNCHER) */}
      <Dialog open={webmailLoginOpen} onOpenChange={(open) => { setWebmailLoginOpen(open); if (!open) { setWebmailCreds(null); setShowWebmailPwd(false); } }}>
        <DialogContent className="w-[95vw] max-w-md overflow-x-hidden p-5 sm:p-6">
          <DialogHeader className="min-w-0 pr-6">
            <DialogTitle className="flex items-center gap-2 text-base">
              <ExternalLink className="h-5 w-5 text-blue-700 shrink-0" />
              <span>Client Webmail Login</span>
            </DialogTitle>
          </DialogHeader>
          {webmailCreds ? (() => {
            const launchUrl = `${window.location.origin}/webmail?email=${encodeURIComponent(webmailCreds.address || '')}`;
            return (
              <div className="space-y-3 text-xs mt-1 min-w-0">
                <div className="bg-blue-50 border border-blue-200 p-2.5 rounded text-blue-950 leading-relaxed">
                  {webmailCreds.password ? (
                    <>Use these credentials to sign directly into <strong>LEAMSS Standalone Chrome Webmail</strong> (full Gmail-style inbox backed by Amazon SES). This reveal has been recorded in the audit log.</>
                  ) : (
                    <>Launch <strong>LEAMSS Standalone Chrome Webmail</strong> for this client mailbox below and sign in using your standalone webmail password issued by Admin / Case Head.</>
                  )}
                </div>

                <div>
                  <Label className="text-xs">Client Email ID</Label>
                  <div className="flex gap-1.5 mt-1">
                    <Input readOnly value={webmailCreds.address || ''} className="font-mono text-xs bg-slate-50" />
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => { navigator.clipboard.writeText(webmailCreds.address || ''); toast.success('Email ID copied'); }}
                    >
                      <Copy className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                </div>

                {webmailCreds.password && (
                  <div>
                    <Label className="text-xs">Webmail Password</Label>
                    <div className="flex gap-1.5 mt-1">
                      <Input
                        readOnly
                        type={showWebmailPwd ? 'text' : 'password'}
                        value={webmailCreds.password || ''}
                        className="font-mono text-xs bg-slate-50"
                      />
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => setShowWebmailPwd((v) => !v)}
                        title={showWebmailPwd ? 'Hide' : 'Show'}
                      >
                        {showWebmailPwd ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => { navigator.clipboard.writeText(webmailCreds.password || ''); toast.success('Webmail password copied'); }}
                      >
                        <Copy className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>
                )}

                <div className="pt-1">
                  <a
                    href={launchUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center justify-center w-full gap-2 px-3 py-2.5 rounded-md bg-blue-700 hover:bg-blue-800 text-white font-semibold text-xs shadow-sm"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    Open LEAMSS Webmail in Chrome ({window.location.origin}/webmail)
                  </a>
                </div>
              </div>
            );
          })() : null}
          <DialogFooter className="mt-3">
            <Button type="button" variant="outline" onClick={() => setWebmailLoginOpen(false)}>Close</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
