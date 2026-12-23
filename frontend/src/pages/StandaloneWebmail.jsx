import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import {
  Mail,
  Inbox,
  Send,
  KeyRound,
  Archive,
  Search,
  RefreshCw,
  LogOut,
  Plus,
  Paperclip,
  Download,
  Copy,
  Check,
  Reply,
  Forward,
  X,
  Eye,
  EyeOff,
  ShieldCheck,
  Loader2,
  Clock,
  FileText,
  Star,
  Trash2,
  FileEdit,
  Maximize2,
  Minimize2,
  Bold,
  Italic,
  Underline,
  List,
  ListOrdered,
  Link2,
  RemoveFormatting,
  PenLine,
  MailOpen,
  RotateCcw,
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;
const STORAGE_TOKEN_KEY = 'leamss_webmail_token';
const STORAGE_SIG_PREFIX = 'leamss_webmail_sig_v1:';

function buildDefaultSignatureHtml(mailbox) {
  const name = mailbox?.display_name || mailbox?.address?.split('@')[0] || 'Case Team';
  const addr = mailbox?.address || '';
  return `
<div data-leamss-signature="1" style="margin-top:16px;padding-top:12px;border-top:1px solid #e5e7eb;font-family:Arial,Helvetica,sans-serif;font-size:13px;line-height:1.5;color:#111827;">
  <div style="font-weight:800;font-size:18px;letter-spacing:0.5px;margin-bottom:2px;">
    <span style="color:#0f4c5c;">LE</span><span style="color:#dc2626;">AMS</span><span style="color:#0f4c5c;">S</span>
  </div>
  <div style="font-size:11px;color:#0f4c5c;margin-bottom:6px;"><a href="https://www.leamss.com" target="_blank" rel="noopener noreferrer" style="color:#0f4c5c;text-decoration:none;font-weight:600;">WWW.leamss.com</a></div>
  <div style="font-weight:700;font-style:italic;">
    <span style="color:#0f4c5c;">Ladhani Education</span> <span style="color:#ea580c;">And Migration</span> <span style="color:#dc2626;">Services Pvt Ltd.</span>
  </div>
  <div style="font-size:12px;font-weight:700;color:#1f2937;">CIN-U85500MH2024OPC420610</div>
  <div style="font-size:12px;font-weight:700;color:#111827;margin-top:2px;">${name} · <span style="font-weight:500;color:#374151;">${addr}</span></div>
  <div style="margin-top:6px;font-size:12px;">
    <a href="https://www.leamss.com/" target="_blank" rel="noopener noreferrer" style="color:#2563eb;">LEAMSS website</a> |
    <a href="https://www.linkedin.com/company/leamss/" target="_blank" rel="noopener noreferrer" style="color:#2563eb;">LinkedIn</a> |
    <a href="https://www.instagram.com/leamss_official/" target="_blank" rel="noopener noreferrer" style="color:#2563eb;">Instagram</a> |
    <a href="https://www.facebook.com/" target="_blank" rel="noopener noreferrer" style="color:#2563eb;">Facebook</a>
  </div>
</div>`.trim();
}

function formatShortDate(isoStr) {
  if (!isoStr) return '';
  try {
    const d = new Date(isoStr);
    const now = new Date();
    const sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    if (sameDay) {
      return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
    return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
  } catch {
    return '';
  }
}

function formatFullDate(isoStr) {
  if (!isoStr) return '';
  try {
    return new Date(isoStr).toLocaleString([], {
      weekday: 'short',
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  } catch {
    return isoStr;
  }
}

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const res = String(reader.result || '');
      const b64 = res.includes(',') ? res.split(',', 2)[1] : res;
      resolve(b64);
    };
    reader.onerror = () => reject(new Error(`Failed to read ${file.name}`));
    reader.readAsDataURL(file);
  });
}

function parseEmailList(raw) {
  return String(raw || '')
    .split(/[,;\s]+/)
    .map((s) => s.trim())
    .filter((s) => s.includes('@'));
}

export default function StandaloneWebmail() {
  const [searchParams] = useSearchParams();
  const initialEmail = searchParams.get('email') || '';

  const [token, setToken] = useState(() => {
    try {
      return sessionStorage.getItem(STORAGE_TOKEN_KEY) || '';
    } catch {
      return '';
    }
  });
  const [mailbox, setMailbox] = useState(null);
  const [folderCounts, setFolderCounts] = useState({
    inbox: 0,
    starred: 0,
    codes: 0,
    sent: 0,
    drafts: 0,
    trash: 0,
    all: 0,
    unread: 0,
  });

  // Login form state
  const [loginEmail, setLoginEmail] = useState(initialEmail);
  const [loginPassword, setLoginPassword] = useState('');
  const [showLoginPwd, setShowLoginPwd] = useState(false);
  const [loggingIn, setLoggingIn] = useState(false);
  const [loginError, setLoginError] = useState('');

  // Mailbox UI state
  const [activeFolder, setActiveFolder] = useState('inbox');
  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [messages, setMessages] = useState([]);
  const [loadingList, setLoadingList] = useState(false);
  const [syncing, setSyncing] = useState(false);

  const [selectedId, setSelectedId] = useState(null);
  const [selectedMessage, setSelectedMessage] = useState(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [viewMode, setViewMode] = useState('html'); // 'html' | 'text'
  const [copiedFlag, setCopiedFlag] = useState('');

  // Inline Reply state
  const [replyOpen, setReplyOpen] = useState(false);
  const [replyBody, setReplyBody] = useState('');
  const [sendingReply, setSendingReply] = useState(false);

  // Gmail Compose Modal State
  const [composeOpen, setComposeOpen] = useState(false);
  const [composeExpanded, setComposeExpanded] = useState(false);
  const [showCc, setShowCc] = useState(false);
  const [showBcc, setShowBcc] = useState(false);
  const [composeDraftId, setComposeDraftId] = useState(null);
  const [composeTo, setComposeTo] = useState('');
  const [composeCc, setComposeCc] = useState('');
  const [composeBcc, setComposeBcc] = useState('');
  const [composeSubject, setComposeSubject] = useState('');
  const [composeAttachments, setComposeAttachments] = useState([]);
  const [includeSig, setIncludeSig] = useState(true);
  const [sendingCompose, setSendingCompose] = useState(false);
  const [savingDraft, setSavingDraft] = useState(false);

  // Rich Text Editor ref
  const editorRef = useRef(null);
  const fileInputRef = useRef(null);

  // Editable Signature Modal
  const [sigModalOpen, setSigModalOpen] = useState(false);
  const [customSignatureHtml, setCustomSignatureHtml] = useState('');

  const authHeaders = useMemo(
    () => (token ? { Authorization: `Bearer ${token}` } : {}),
    [token]
  );

  // Load saved HTML signature per mailbox
  useEffect(() => {
    if (!mailbox?.address) return;
    try {
      const saved = localStorage.getItem(`${STORAGE_SIG_PREFIX}${mailbox.address}`);
      setCustomSignatureHtml(saved || buildDefaultSignatureHtml(mailbox));
    } catch {
      setCustomSignatureHtml(buildDefaultSignatureHtml(mailbox));
    }
  }, [mailbox]);

  const handleLogout = useCallback(() => {
    try {
      sessionStorage.removeItem(STORAGE_TOKEN_KEY);
    } catch {
      // ignore
    }
    setToken('');
    setMailbox(null);
    setMessages([]);
    setSelectedId(null);
    setSelectedMessage(null);
    setReplyOpen(false);
    setComposeOpen(false);
  }, []);

  useEffect(() => {
    const t = setTimeout(() => setDebouncedSearch(searchQuery.trim()), 250);
    return () => clearTimeout(t);
  }, [searchQuery]);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    (async () => {
      try {
        const res = await axios.get(`${API}/webmail/me`, { headers: authHeaders });
        if (!cancelled) {
          setMailbox(res.data.mailbox);
          if (res.data.folder_counts) setFolderCounts(res.data.folder_counts);
        }
      } catch (err) {
        if (!cancelled && err?.response?.status === 401) {
          handleLogout();
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, authHeaders, handleLogout]);

  const fetchMessages = useCallback(
    async ({ silent = false } = {}) => {
      if (!token) return;
      if (!silent) setLoadingList(true);
      try {
        const params = { folder: activeFolder, limit: 80 };
        if (debouncedSearch) params.q = debouncedSearch;
        const res = await axios.get(`${API}/webmail/messages`, {
          headers: authHeaders,
          params,
        });
        setMessages(res.data.messages || []);
        if (res.data.folder_counts) setFolderCounts(res.data.folder_counts);
      } catch (err) {
        if (err?.response?.status === 401) {
          handleLogout();
        } else if (!silent) {
          toast.error(err?.response?.data?.detail || 'Failed to load messages');
        }
      } finally {
        if (!silent) setLoadingList(false);
      }
    },
    [token, activeFolder, debouncedSearch, authHeaders, handleLogout]
  );

  useEffect(() => {
    fetchMessages();
  }, [fetchMessages]);

  const fetchRef = useRef(fetchMessages);
  fetchRef.current = fetchMessages;
  useEffect(() => {
    if (!token) return undefined;
    const id = setInterval(() => {
      fetchRef.current({ silent: true });
    }, 20000);
    return () => clearInterval(id);
  }, [token]);

  const openComposeWith = useCallback(
    ({
      to = '',
      cc = '',
      bcc = '',
      subject = '',
      initialBodyHtml = '',
      draftId = null,
      withSignature = true,
    } = {}) => {
      setComposeDraftId(draftId);
      setComposeTo(to);
      setComposeCc(cc);
      setComposeBcc(bcc);
      setShowCc(Boolean(cc));
      setShowBcc(Boolean(bcc));
      setComposeSubject(subject);
      setComposeAttachments([]);
      setIncludeSig(withSignature);
      setComposeOpen(true);

      setTimeout(() => {
        if (editorRef.current) {
          const sigBlock = withSignature && customSignatureHtml ? `<br/><br/>${customSignatureHtml}` : '';
          editorRef.current.innerHTML = initialBodyHtml
            ? `${initialBodyHtml}${initialBodyHtml.includes('data-leamss-signature') ? '' : sigBlock}`
            : `<div><br/></div>${sigBlock}`;
        }
      }, 30);
    },
    [customSignatureHtml]
  );

  const openMessage = useCallback(
    async (msgId) => {
      if (!msgId || !token) return;
      setSelectedId(msgId);
      setReplyOpen(false);
      setReplyBody('');
      setLoadingDetail(true);
      try {
        const res = await axios.get(`${API}/webmail/messages/${msgId}`, { headers: authHeaders });
        const detail = res.data;
        if (detail.status === 'draft') {
          openComposeWith({
            to: (detail.to || []).join(', '),
            cc: (detail.cc || []).join(', '),
            bcc: (detail.bcc || []).join(', '),
            subject: detail.subject === '(No Subject)' ? '' : detail.subject || '',
            initialBodyHtml:
              detail.body_html ||
              `<div style="font-family:Arial,sans-serif;font-size:14px;">${(detail.body_text || '').replace(/\n/g, '<br/>')}</div>`,
            draftId: detail.id,
            withSignature: false,
          });
          setSelectedId(null);
          setSelectedMessage(null);
          return;
        }
        setSelectedMessage(detail);
        setViewMode(detail.body_html ? 'html' : 'text');
        setMessages((prev) => prev.map((m) => (m.id === msgId ? { ...m, is_read: true } : m)));
      } catch (err) {
        if (err?.response?.status === 401) {
          handleLogout();
        } else {
          toast.error(err?.response?.data?.detail || 'Failed to open email');
        }
      } finally {
        setLoadingDetail(false);
      }
    },
    [token, authHeaders, handleLogout, openComposeWith]
  );

  const handlePatchMessage = async (msgId, patch, { clearSelectionOnTrash = false } = {}) => {
    try {
      const res = await axios.patch(`${API}/webmail/messages/${msgId}`, patch, { headers: authHeaders });
      if (res.data?.folder_counts) setFolderCounts(res.data.folder_counts);

      setMessages((prev) => {
        if (patch.trashed === true && activeFolder !== 'trash') {
          return prev.filter((m) => m.id !== msgId);
        }
        if (patch.trashed === false && activeFolder === 'trash') {
          return prev.filter((m) => m.id !== msgId);
        }
        if (patch.is_starred === false && activeFolder === 'starred') {
          return prev.filter((m) => m.id !== msgId);
        }
        return prev.map((m) => (m.id === msgId ? { ...m, ...patch } : m));
      });

      if (selectedMessage?.id === msgId) {
        if (clearSelectionOnTrash && patch.trashed) {
          setSelectedId(null);
          setSelectedMessage(null);
        } else {
          setSelectedMessage((prev) => (prev ? { ...prev, ...patch } : prev));
        }
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Could not update message');
    }
  };

  const handleLoginSubmit = async (e) => {
    e.preventDefault();
    setLoginError('');
    if (!loginEmail.trim() || !loginPassword) {
      setLoginError('Please enter your email address and password.');
      return;
    }
    setLoggingIn(true);
    try {
      const res = await axios.post(`${API}/webmail/login`, {
        email: loginEmail.trim(),
        password: loginPassword,
      });
      const tok = res.data.access_token;
      try {
        sessionStorage.setItem(STORAGE_TOKEN_KEY, tok);
      } catch {
        // ignore
      }
      setToken(tok);
      setMailbox(res.data.mailbox);
      setLoginPassword('');
      toast.success(`Signed in to ${res.data.mailbox.address}`);
    } catch (err) {
      setLoginError(err?.response?.data?.detail || 'Invalid email or password.');
    } finally {
      setLoggingIn(false);
    }
  };

  const handleSyncNow = async () => {
    setSyncing(true);
    try {
      const res = await axios.post(`${API}/webmail/sync`, {}, { headers: authHeaders });
      const ingested = res.data?.ingested || 0;
      toast.success(ingested > 0 ? `Synced ${ingested} new email(s)` : 'Inbox is up to date');
      await fetchMessages({ silent: true });
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Sync failed');
    } finally {
      setSyncing(false);
    }
  };

  const handleCopy = (val, key, label) => {
    if (!val) return;
    navigator.clipboard.writeText(val);
    setCopiedFlag(key);
    toast.success(`${label} copied`);
    setTimeout(() => setCopiedFlag(''), 1800);
  };

  const handleDownloadAttachment = async (msgId, att) => {
    try {
      const res = await axios.get(`${API}/webmail/messages/${msgId}/attachments/${att.id}`, {
        headers: authHeaders,
        responseType: 'blob',
      });
      const url = window.URL.createObjectURL(
        new Blob([res.data], { type: att.content_type || 'application/octet-stream' })
      );
      const a = document.createElement('a');
      a.href = url;
      a.download = att.filename || 'attachment';
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Could not download attachment');
    }
  };

  // Rich Text Formatting Commands
  const execFormat = (cmd, value = null) => {
    if (!editorRef.current) return;
    editorRef.current.focus();
    document.execCommand(cmd, false, value);
  };

  const handleInsertLink = () => {
    const url = window.prompt('Enter URL (https://...)');
    if (url && /^https?:\/\//i.test(url.trim())) {
      execFormat('createLink', url.trim());
    } else if (url) {
      toast.error('Please enter a valid https:// link');
    }
  };

  const handleAttachFiles = async (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = '';
    if (!files.length) return;
    const nextList = [];
    for (const f of files) {
      if (f.size > 10 * 1024 * 1024) {
        toast.error(`${f.name} exceeds 10 MB per file`);
        continue;
      }
      try {
        const b64 = await fileToBase64(f);
        nextList.push({
          filename: f.name,
          content_type: f.type || 'application/octet-stream',
          size: f.size,
          content_base64: b64,
        });
      } catch {
        toast.error(`Could not read ${f.name}`);
      }
    }
    if (nextList.length) {
      setComposeAttachments((prev) => [...prev, ...nextList]);
    }
  };

  const handleToggleComposeSignature = () => {
    if (!editorRef.current) return;
    const existingSig = editorRef.current.querySelector('[data-leamss-signature="1"]');
    if (existingSig) {
      existingSig.remove();
      setIncludeSig(false);
    } else if (customSignatureHtml) {
      editorRef.current.insertAdjacentHTML('beforeend', `<br/>${customSignatureHtml}`);
      setIncludeSig(true);
    }
  };

  const handleSaveDraft = async () => {
    setSavingDraft(true);
    try {
      const htmlContent = editorRef.current?.innerHTML || '';
      const plainContent = editorRef.current?.innerText || '';
      const res = await axios.post(
        `${API}/webmail/drafts`,
        {
          draft_id: composeDraftId,
          to: parseEmailList(composeTo),
          cc: parseEmailList(composeCc),
          bcc: parseEmailList(composeBcc),
          subject: composeSubject.trim(),
          body_text: plainContent,
          body_html: htmlContent,
        },
        { headers: authHeaders }
      );
      setComposeDraftId(res.data?.id || composeDraftId);
      toast.success('Draft saved');
      await fetchMessages({ silent: true });
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to save draft');
    } finally {
      setSavingDraft(false);
    }
  };

  const handleDiscardCompose = async () => {
    if (composeDraftId) {
      try {
        await axios.delete(`${API}/webmail/drafts/${composeDraftId}`, { headers: authHeaders });
        await fetchMessages({ silent: true });
      } catch {
        // ignore
      }
    }
    setComposeDraftId(null);
    setComposeOpen(false);
  };

  const handleSendCompose = async (e) => {
    e.preventDefault();
    const toList = parseEmailList(composeTo);
    const ccList = parseEmailList(composeCc);
    const bccList = parseEmailList(composeBcc);
    const htmlContent = editorRef.current?.innerHTML || '';
    const plainContent = (editorRef.current?.innerText || '').trim();

    if (toList.length === 0) {
      toast.error('Please enter at least one valid To email address');
      return;
    }
    if (!composeSubject.trim()) {
      toast.error('Please enter an email Subject');
      return;
    }
    if (!plainContent && !htmlContent.trim()) {
      toast.error('Please write a message before sending');
      return;
    }

    setSendingCompose(true);
    try {
      await axios.post(
        `${API}/webmail/send`,
        {
          to: toList,
          cc: ccList,
          bcc: bccList,
          subject: composeSubject.trim(),
          body_text: plainContent,
          body_html: htmlContent,
          draft_id: composeDraftId,
          attachments: composeAttachments.map((a) => ({
            filename: a.filename,
            content_type: a.content_type,
            content_base64: a.content_base64,
          })),
        },
        { headers: authHeaders }
      );
      toast.success(`Email sent to ${toList.join(', ')}`);
      setComposeDraftId(null);
      setComposeAttachments([]);
      setComposeOpen(false);
      await fetchMessages({ silent: true });
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to send email');
    } finally {
      setSendingCompose(false);
    }
  };

  const handleSendReply = async (e) => {
    e.preventDefault();
    if (!selectedMessage || !replyBody.trim()) return;
    const rawParty =
      selectedMessage.direction === 'out'
        ? (selectedMessage.to || [])[0]
        : selectedMessage.from;
    const bracketMatch = String(rawParty || '').match(/<([^>]+)>/);
    const replyToAddr = (bracketMatch ? bracketMatch[1] : String(rawParty || '')).trim();
    if (!replyToAddr) {
      toast.error('No recipient address found for reply');
      return;
    }
    const rawSubj = selectedMessage.subject || '(No Subject)';
    const subj = /^re:/i.test(rawSubj) ? rawSubj : `Re: ${rawSubj}`;
    const replyHtml = `<div style="font-family:Arial,sans-serif;font-size:14px;color:#111827;">${replyBody
      .trim()
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/\n/g, '<br/>')}</div>${customSignatureHtml ? `<br/>${customSignatureHtml}` : ''}`;

    setSendingReply(true);
    try {
      await axios.post(
        `${API}/webmail/send`,
        {
          to: [replyToAddr],
          cc: [],
          bcc: [],
          subject: subj,
          body_text: replyBody.trim(),
          body_html: replyHtml,
          reply_to_message_id: selectedMessage.id,
        },
        { headers: authHeaders }
      );
      toast.success(`Reply sent to ${replyToAddr}`);
      setReplyBody('');
      setReplyOpen(false);
      await fetchMessages({ silent: true });
      await openMessage(selectedMessage.id);
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to send reply');
    } finally {
      setSendingReply(false);
    }
  };

  const handleForwardMessage = () => {
    if (!selectedMessage) return;
    const rawSubj = selectedMessage.subject || '(No Subject)';
    const subj = /^fwd:/i.test(rawSubj) ? rawSubj : `Fwd: ${rawSubj}`;
    const origBody =
      selectedMessage.body_html ||
      (selectedMessage.body_text || '').replace(/\n/g, '<br/>');
    const quotedHtml = `
<div><br/></div>
${customSignatureHtml ? `${customSignatureHtml}<br/>` : ''}
<div style="margin-top:12px;padding-left:12px;border-left:2px solid #cbd5e1;color:#475569;font-size:13px;">
  <div><strong>---------- Forwarded message ---------</strong></div>
  <div><strong>From:</strong> ${selectedMessage.from || ''}</div>
  <div><strong>Date:</strong> ${formatFullDate(selectedMessage.received_at)}</div>
  <div><strong>Subject:</strong> ${rawSubj}</div>
  <div><strong>To:</strong> ${(selectedMessage.to || []).join(', ')}</div>
  <br/>
  <div>${origBody}</div>
</div>`.trim();

    openComposeWith({
      to: '',
      subject: subj,
      initialBodyHtml: quotedHtml,
      withSignature: false,
    });
  };

  const handleSaveCustomSignature = () => {
    if (!mailbox?.address) return;
    try {
      localStorage.setItem(`${STORAGE_SIG_PREFIX}${mailbox.address}`, customSignatureHtml);
      toast.success('Email signature saved for this mailbox');
      setSigModalOpen(false);
    } catch {
      toast.error('Could not save signature locally');
    }
  };

  // ── SIGN-IN SCREEN ──────────────────────────────────────────────────────────
  if (!token) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-slate-50 via-blue-50/40 to-indigo-50/50 flex flex-col items-center justify-center p-4">
        <div className="w-full max-w-md bg-white rounded-2xl shadow-xl border border-slate-200/80 overflow-hidden">
          <div className="px-8 pt-8 pb-6 border-b border-slate-100 text-center">
            <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center mx-auto shadow-md mb-3">
              <Mail className="w-6 h-6" />
            </div>
            <h1 className="text-xl font-bold text-slate-900 tracking-tight">LEAMSS Webmail</h1>
            <p className="text-xs text-slate-500 mt-1">
              Sign in with your Case Mailbox email &amp; password
            </p>
          </div>

          <form onSubmit={handleLoginSubmit} className="p-8 space-y-4">
            {loginError && (
              <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 font-medium">
                {loginError}
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                Email Address
              </label>
              <input
                type="email"
                autoComplete="username"
                placeholder="panu@cases.leamss.com"
                value={loginEmail}
                onChange={(e) => setLoginEmail(e.target.value)}
                className="w-full h-11 px-3.5 rounded-xl border border-slate-300 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-600 font-mono"
                required
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                Password
              </label>
              <div className="relative">
                <input
                  type={showLoginPwd ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="Enter mailbox password"
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                  className="w-full h-11 pl-3.5 pr-10 rounded-xl border border-slate-300 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-600"
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowLoginPwd((v) => !v)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                  aria-label="Toggle password visibility"
                >
                  {showLoginPwd ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={loggingIn}
              className="w-full h-11 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-sm font-semibold shadow-sm flex items-center justify-center gap-2 transition"
            >
              {loggingIn ? <Loader2 className="w-4 h-4 animate-spin" /> : <Mail className="w-4 h-4" />}
              {loggingIn ? 'Signing in...' : 'Sign In to Webmail'}
            </button>

            <div className="pt-3 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-500" />
              <span>Isolated encrypted mailbox session · Powered by Amazon SES</span>
            </div>
          </form>
        </div>
      </div>
    );
  }

  // ── GMAIL-STYLE STANDALONE WEBMAIL UI ───────────────────────────────────────
  const folders = [
    { key: 'inbox', label: 'Inbox', icon: Inbox, count: folderCounts.unread > 0 ? folderCounts.unread : folderCounts.inbox },
    { key: 'starred', label: 'Starred', icon: Star, count: folderCounts.starred },
    { key: 'codes', label: 'OTPs & Codes', icon: KeyRound, count: folderCounts.codes },
    { key: 'sent', label: 'Sent', icon: Send, count: folderCounts.sent },
    { key: 'drafts', label: 'Drafts', icon: FileEdit, count: folderCounts.drafts },
    { key: 'all', label: 'All Mail', icon: Archive, count: folderCounts.all },
    { key: 'trash', label: 'Trash', icon: Trash2, count: folderCounts.trash },
  ];

  return (
    <div className="h-screen flex flex-col bg-[#f6f8fc] text-slate-900 overflow-hidden">
      {/* Top Bar */}
      <header className="h-16 px-4 bg-white border-b border-slate-200 flex items-center justify-between gap-4 shrink-0">
        <div className="flex items-center gap-2.5 min-w-[200px]">
          <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center shadow-sm">
            <Mail className="w-5 h-5" />
          </div>
          <div>
            <div className="text-sm font-bold text-slate-900 leading-tight">LEAMSS Mail</div>
            <div className="text-[10px] text-slate-500 leading-tight">Standalone Case Webmail</div>
          </div>
        </div>

        {/* Search Bar */}
        <div className="flex-1 max-w-2xl relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search mail by sender, subject, or recipient..."
            className="w-full h-10 pl-10 pr-9 rounded-full bg-slate-100 hover:bg-slate-200/70 focus:bg-white focus:ring-2 focus:ring-blue-500/30 border border-transparent focus:border-blue-400 text-sm outline-none transition"
          />
          {searchQuery && (
            <button
              type="button"
              onClick={() => setSearchQuery('')}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>

        {/* Right Account Controls */}
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setSigModalOpen(true)}
            className="h-9 px-3 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700 flex items-center gap-1.5 transition"
            title="Edit your rich LEAMSS HTML email signature"
          >
            <PenLine className="w-3.5 h-3.5 text-slate-500" />
            <span className="hidden lg:inline">Signature</span>
          </button>

          <button
            type="button"
            onClick={handleSyncNow}
            disabled={syncing}
            className="h-9 px-3 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700 flex items-center gap-1.5 transition"
            title="Check AWS SES / S3 for new emails right now"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${syncing ? 'animate-spin text-blue-600' : 'text-slate-500'}`} />
            <span className="hidden sm:inline">{syncing ? 'Syncing...' : 'Refresh'}</span>
          </button>

          <button
            type="button"
            onClick={() => handleCopy(mailbox?.address, 'addr', 'Email address')}
            className="h-9 px-3 rounded-full bg-blue-50 border border-blue-200/80 text-xs font-mono font-semibold text-blue-800 flex items-center gap-1.5 hover:bg-blue-100/70 transition"
            title="Click to copy your email address"
          >
            <span>{mailbox?.address || '...'}</span>
            {copiedFlag === 'addr' ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3 h-3 text-blue-500" />}
          </button>

          <button
            type="button"
            onClick={handleLogout}
            className="h-9 px-3 rounded-lg text-xs font-medium text-slate-600 hover:text-red-600 hover:bg-red-50 flex items-center gap-1.5 transition"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span className="hidden md:inline">Sign out</span>
          </button>
        </div>
      </header>

      {/* Main 3-Pane Gmail Body */}
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* Left Sidebar */}
        <aside className="w-56 bg-[#f6f8fc] p-3 flex flex-col gap-3 shrink-0 border-r border-slate-200/70">
          <button
            type="button"
            onClick={() => openComposeWith({ withSignature: true })}
            className="h-12 px-5 rounded-2xl bg-[#c2e7ff] hover:bg-[#b2dcfa] text-[#001d35] shadow-sm hover:shadow text-sm font-semibold flex items-center gap-2.5 w-fit transition"
          >
            <Plus className="w-5 h-5" />
            Compose
          </button>

          <nav className="space-y-0.5 mt-1 overflow-y-auto">
            {folders.map((f) => {
              const Icon = f.icon;
              const isActive = activeFolder === f.key;
              return (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => {
                    setActiveFolder(f.key);
                    setSelectedId(null);
                    setSelectedMessage(null);
                  }}
                  className={`w-full h-9 px-3.5 rounded-full text-xs flex items-center justify-between transition ${
                    isActive
                      ? 'bg-[#d3e3fd] text-[#041e49] font-bold'
                      : 'text-slate-700 hover:bg-slate-200/60 font-medium'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className={`w-4 h-4 ${isActive ? 'text-[#041e49]' : 'text-slate-500'}`} />
                    {f.label}
                  </span>
                  {f.count > 0 && (
                    <span
                      className={`text-[11px] px-1.5 py-0.5 rounded-full ${
                        f.key === 'codes'
                          ? 'bg-amber-100 text-amber-800 font-bold'
                          : isActive
                          ? 'text-[#041e49] font-bold'
                          : 'text-slate-500'
                      }`}
                    >
                      {f.count}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="mt-auto p-3 rounded-xl bg-white border border-slate-200/80 text-[11px] text-slate-500 space-y-1">
            <div className="font-semibold text-slate-700 truncate">{mailbox?.display_name || 'Case Mailbox'}</div>
            {mailbox?.case_number && (
              <div className="font-mono text-[10px] text-slate-400">Case: {mailbox.case_number}</div>
            )}
            <div className="flex items-center gap-1 text-[10px] text-emerald-600 pt-1">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 inline-block" />
              Auto-sync active (Amazon SES)
            </div>
          </div>
        </aside>

        {/* Middle Pane: Message List */}
        <section className="w-80 lg:w-96 bg-white border-r border-slate-200 flex flex-col min-h-0 shrink-0">
          <div className="px-4 py-2.5 border-b border-slate-100 flex items-center justify-between text-xs text-slate-500 shrink-0">
            <span className="font-semibold text-slate-700 capitalize">
              {activeFolder === 'codes' ? 'OTPs & Codes' : activeFolder}
            </span>
            <span>{messages.length} message{messages.length === 1 ? '' : 's'}</span>
          </div>

          <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
            {loadingList ? (
              <div className="p-10 flex flex-col items-center justify-center text-slate-400 text-xs gap-2">
                <Loader2 className="w-5 h-5 animate-spin text-blue-500" />
                Loading emails...
              </div>
            ) : messages.length === 0 ? (
              <div className="p-10 text-center text-slate-400 text-xs space-y-2">
                <Mail className="w-8 h-8 mx-auto text-slate-300" />
                <div className="font-medium text-slate-500">No emails in {activeFolder}</div>
                <p className="text-[11px]">
                  Emails for <span className="font-mono text-slate-600">{mailbox?.address}</span> will appear here.
                </p>
              </div>
            ) : (
              messages.map((m) => {
                const isSelected = selectedId === m.id;
                const isUnread = m.direction === 'in' && !m.is_read && m.status !== 'draft';
                const displayParty =
                  m.status === 'draft'
                    ? `Draft${(m.to || []).length ? ` → ${m.to.join(', ')}` : ''}`
                    : m.direction === 'out'
                    ? `To: ${(m.to || []).join(', ') || '(recipient)'}`
                    : m.from || '(unknown sender)';

                return (
                  <div
                    key={m.id}
                    onClick={() => openMessage(m.id)}
                    className={`group relative px-3 py-3 cursor-pointer transition hover:bg-slate-50 flex items-start gap-2.5 ${
                      isSelected ? 'bg-blue-50/90 border-l-4 border-l-blue-600 pl-2' : 'border-l-4 border-l-transparent'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        handlePatchMessage(m.id, { is_starred: !m.is_starred });
                      }}
                      className="mt-0.5 text-slate-300 hover:text-amber-500 shrink-0"
                      title={m.is_starred ? 'Unstar' : 'Star'}
                    >
                      <Star
                        className={`w-4 h-4 ${m.is_starred ? 'fill-amber-400 text-amber-400' : ''}`}
                      />
                    </button>

                    <div className="min-w-0 flex-1">
                      <div className="flex items-center justify-between gap-2">
                        <span
                          className={`text-xs truncate ${
                            m.status === 'draft'
                              ? 'text-rose-700 font-semibold'
                              : isUnread
                              ? 'font-bold text-slate-900'
                              : 'font-medium text-slate-700'
                          }`}
                        >
                          {displayParty}
                        </span>
                        <span className={`text-[10px] shrink-0 ${isUnread ? 'font-bold text-blue-700' : 'text-slate-400'}`}>
                          {formatShortDate(m.received_at)}
                        </span>
                      </div>

                      <div
                        className={`text-xs truncate mt-0.5 ${
                          isUnread ? 'font-bold text-slate-900' : 'text-slate-600'
                        }`}
                      >
                        {m.subject || '(No Subject)'}
                      </div>

                      <div className="flex items-center gap-1.5 mt-1.5">
                        {m.has_code && (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 text-[10px] font-semibold">
                            <KeyRound className="w-2.5 h-2.5" />
                            OTP Code
                          </span>
                        )}
                        {m.has_attachments && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 text-[10px]">
                            <Paperclip className="w-2.5 h-2.5" />
                            {m.attachment_count}
                          </span>
                        )}
                        {m.category && m.category !== 'correspondence' && (
                          <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 text-[10px] capitalize">
                            {String(m.category).replace(/_/g, ' ')}
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </section>

        {/* Right Pane: Email Reader */}
        <main className="flex-1 bg-white flex flex-col min-w-0 overflow-hidden">
          {!selectedId ? (
            <div className="flex-1 flex flex-col items-center justify-center text-slate-400 p-8 text-center">
              <div className="w-16 h-16 rounded-2xl bg-slate-100 flex items-center justify-center mb-3">
                <Mail className="w-8 h-8 text-slate-300" />
              </div>
              <div className="text-sm font-semibold text-slate-600">Select an email to read</div>
              <p className="text-xs text-slate-400 mt-1 max-w-sm">
                Use <span className="font-mono text-slate-600">{mailbox?.address}</span> on ImmiAccount or any government portal — verification codes and official letters appear here live.
              </p>
            </div>
          ) : loadingDetail ? (
            <div className="flex-1 flex items-center justify-center text-slate-400 text-xs gap-2">
              <Loader2 className="w-5 h-5 animate-spin text-blue-500" />
              Decrypting email...
            </div>
          ) : selectedMessage ? (
            <div className="flex-1 flex flex-col min-h-0 overflow-y-auto">
              {/* Subject & Gmail Action Bar */}
              <div className="px-6 py-4 border-b border-slate-200 flex flex-wrap items-start justify-between gap-4 shrink-0">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <h2 className="text-lg font-bold text-slate-900 break-words">
                      {selectedMessage.subject || '(No Subject)'}
                    </h2>
                    <button
                      type="button"
                      onClick={() => handlePatchMessage(selectedMessage.id, { is_starred: !selectedMessage.is_starred })}
                      className="text-slate-400 hover:text-amber-500"
                      title={selectedMessage.is_starred ? 'Unstar' : 'Star'}
                    >
                      <Star className={`w-4 h-4 ${selectedMessage.is_starred ? 'fill-amber-400 text-amber-400' : ''}`} />
                    </button>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500 mt-1.5">
                    <span>
                      <strong className="text-slate-700">From:</strong>{' '}
                      <span className="font-mono">{selectedMessage.from}</span>
                    </span>
                    <span>
                      <strong className="text-slate-700">To:</strong>{' '}
                      <span className="font-mono">{(selectedMessage.to || []).join(', ')}</span>
                    </span>
                    {(selectedMessage.cc || []).length > 0 && (
                      <span>
                        <strong className="text-slate-700">Cc:</strong>{' '}
                        <span className="font-mono">{selectedMessage.cc.join(', ')}</span>
                      </span>
                    )}
                    <span className="inline-flex items-center gap-1 text-slate-400">
                      <Clock className="w-3 h-3" />
                      {formatFullDate(selectedMessage.received_at)}
                    </span>
                  </div>
                </div>

                <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                  {selectedMessage.body_html && (
                    <button
                      type="button"
                      onClick={() => setViewMode((v) => (v === 'html' ? 'text' : 'html'))}
                      className="h-8 px-2.5 rounded-lg border border-slate-200 text-xs text-slate-600 hover:bg-slate-50 flex items-center gap-1"
                    >
                      <FileText className="w-3.5 h-3.5" />
                      {viewMode === 'html' ? 'Plain Text' : 'Rich HTML'}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => handlePatchMessage(selectedMessage.id, { is_read: false })}
                    className="h-8 px-2.5 rounded-lg border border-slate-200 text-xs text-slate-600 hover:bg-slate-50 flex items-center gap-1"
                    title="Mark as unread"
                  >
                    <MailOpen className="w-3.5 h-3.5" />
                    Unread
                  </button>
                  {selectedMessage.status === 'trashed' ? (
                    <button
                      type="button"
                      onClick={() => handlePatchMessage(selectedMessage.id, { trashed: false }, { clearSelectionOnTrash: true })}
                      className="h-8 px-2.5 rounded-lg border border-emerald-200 text-xs text-emerald-700 hover:bg-emerald-50 flex items-center gap-1"
                    >
                      <RotateCcw className="w-3.5 h-3.5" />
                      Restore
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => handlePatchMessage(selectedMessage.id, { trashed: true }, { clearSelectionOnTrash: true })}
                      className="h-8 px-2.5 rounded-lg border border-slate-200 text-xs text-slate-600 hover:text-red-600 hover:bg-red-50 flex items-center gap-1"
                      title="Move to Trash"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setReplyOpen((v) => !v)}
                    className="h-8 px-3 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold flex items-center gap-1.5"
                  >
                    <Reply className="w-3.5 h-3.5" />
                    Reply
                  </button>
                  <button
                    type="button"
                    onClick={handleForwardMessage}
                    className="h-8 px-3 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold flex items-center gap-1.5"
                  >
                    <Forward className="w-3.5 h-3.5" />
                    Forward
                  </button>
                </div>
              </div>

              {/* Detected OTP Verification Code Banner */}
              {selectedMessage.detected_code?.code && (
                <div className="mx-6 mt-4 p-4 rounded-xl bg-amber-50 border border-amber-200 flex items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    <div className="w-10 h-10 rounded-xl bg-amber-100 text-amber-700 flex items-center justify-center shrink-0">
                      <KeyRound className="w-5 h-5" />
                    </div>
                    <div>
                      <div className="text-[11px] font-semibold uppercase tracking-wider text-amber-700">
                        {selectedMessage.detected_code.portal_name || 'Portal'} Verification Code
                      </div>
                      <div className="text-2xl font-mono font-extrabold tracking-widest text-slate-900 mt-0.5">
                        {selectedMessage.detected_code.code}
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => handleCopy(selectedMessage.detected_code.code, 'otp', 'Verification code')}
                    className="h-9 px-3.5 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-semibold flex items-center gap-1.5"
                  >
                    {copiedFlag === 'otp' ? <Check className="w-4 h-4" /> : <Copy className="w-4 h-4" />}
                    {copiedFlag === 'otp' ? 'Copied' : 'Copy Code'}
                  </button>
                </div>
              )}

              {/* Attachments */}
              {(selectedMessage.attachments || []).length > 0 && (
                <div className="mx-6 mt-4 flex flex-wrap gap-2">
                  {selectedMessage.attachments.map((att) => (
                    <div
                      key={att.id}
                      className="flex items-center gap-2 px-3 py-2 rounded-lg bg-slate-50 border border-slate-200 text-xs"
                    >
                      <Paperclip className="w-3.5 h-3.5 text-slate-400" />
                      <span className="font-medium text-slate-700 max-w-[200px] truncate">{att.filename}</span>
                      <span className="text-[10px] text-slate-400">({formatBytes(att.size)})</span>
                      {att.can_download ? (
                        <button
                          type="button"
                          onClick={() => handleDownloadAttachment(selectedMessage.id, att)}
                          className="ml-1 text-blue-600 hover:text-blue-800 font-semibold flex items-center gap-0.5"
                        >
                          <Download className="w-3.5 h-3.5" />
                          Download
                        </button>
                      ) : (
                        <span className="text-[10px] text-slate-400">
                          {att.scan_result !== 'clean' ? 'Quarantined' : 'Metadata only'}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {/* Email Body / Conversation Thread */}
              <div className="p-6 flex-1 space-y-4">
                {(selectedMessage.thread_messages || []).length > 1 ? (
                  <div className="space-y-3">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      Conversation Thread ({selectedMessage.thread_messages.length} messages)
                    </div>
                    {selectedMessage.thread_messages.map((tm) => {
                      const isCurrent = tm.id === selectedMessage.id;
                      const isSent = tm.direction === 'out';
                      return (
                        <div
                          key={tm.id}
                          className={`rounded-xl border p-4 ${
                            isCurrent
                              ? 'border-blue-300 bg-white shadow-sm'
                              : isSent
                              ? 'border-emerald-200 bg-emerald-50/30'
                              : 'border-slate-200 bg-slate-50/60'
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2 pb-2 mb-2 border-b border-slate-100 text-xs">
                            <div className="flex flex-wrap items-center gap-2 min-w-0">
                              <span
                                className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                                  isSent ? 'bg-emerald-100 text-emerald-800' : 'bg-blue-100 text-blue-800'
                                }`}
                              >
                                {isSent ? 'Sent Reply' : 'Received'}
                              </span>
                              <span className="font-mono text-slate-700 truncate">{tm.from}</span>
                              <span className="text-slate-400">→</span>
                              <span className="font-mono text-slate-600 truncate">{(tm.to || []).join(', ')}</span>
                            </div>
                            <span className="text-[11px] text-slate-400 shrink-0">{formatFullDate(tm.received_at)}</span>
                          </div>
                          {viewMode === 'html' && tm.body_html ? (
                            <iframe
                              title={`Thread message ${tm.id}`}
                              sandbox=""
                              srcDoc={tm.body_html}
                              className={`w-full border border-slate-100 rounded-lg bg-white ${
                                isCurrent ? 'min-h-[320px]' : 'min-h-[160px]'
                              }`}
                            />
                          ) : (
                            <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800 font-sans">
                              {tm.body_text || '(Empty message body)'}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                ) : viewMode === 'html' && selectedMessage.body_html ? (
                  <iframe
                    title="Email HTML Preview"
                    sandbox=""
                    srcDoc={selectedMessage.body_html}
                    className="w-full min-h-[400px] border border-slate-200 rounded-xl bg-white"
                  />
                ) : (
                  <div className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800 font-sans">
                    {selectedMessage.body_text || '(Empty message body)'}
                  </div>
                )}
              </div>

              {/* Inline Reply Composer */}
              {replyOpen && (
                <form
                  onSubmit={handleSendReply}
                  className="mx-6 mb-6 p-4 rounded-xl border border-blue-200 bg-blue-50/30 space-y-3"
                >
                  <div className="flex items-center justify-between text-xs text-slate-600">
                    <span>
                      Replying from <strong className="font-mono text-slate-800">{mailbox?.address}</strong> to{' '}
                      <strong className="font-mono text-slate-800">
                        {selectedMessage.direction === 'out' ? (selectedMessage.to || [])[0] : selectedMessage.from}
                      </strong>
                    </span>
                    <button type="button" onClick={() => setReplyOpen(false)} className="text-slate-400 hover:text-slate-600">
                      <X className="w-4 h-4" />
                    </button>
                  </div>
                  <textarea
                    rows={5}
                    value={replyBody}
                    onChange={(e) => setReplyBody(e.target.value)}
                    placeholder="Write your reply... (your LEAMSS signature is automatically attached)"
                    className="w-full p-3 rounded-lg border border-slate-300 bg-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-blue-500"
                    required
                  />
                  <div className="flex justify-end gap-2">
                    <button
                      type="button"
                      onClick={() => setReplyOpen(false)}
                      className="h-9 px-3 rounded-lg border border-slate-200 bg-white text-xs font-medium text-slate-600"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={sendingReply}
                      className="h-9 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white text-xs font-semibold flex items-center gap-1.5"
                    >
                      {sendingReply ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                      {sendingReply ? 'Sending...' : 'Send Reply'}
                    </button>
                  </div>
                </form>
              )}
            </div>
          ) : null}
        </main>
      </div>

      {/* Gmail-Style Floating / Expandable Rich Compose Window */}
      {composeOpen && (
        <div
          className={`fixed z-50 bg-white shadow-2xl border border-slate-300 overflow-hidden flex flex-col ${
            composeExpanded
              ? 'inset-6 rounded-2xl'
              : 'bottom-0 right-6 w-full max-w-2xl rounded-t-2xl max-h-[85vh]'
          }`}
        >
          {/* Header */}
          <div className="px-4 py-2.5 bg-[#f2f6fc] border-b border-slate-200 flex items-center justify-between shrink-0">
            <span className="text-xs font-semibold text-slate-800">New Message</span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => setComposeExpanded((v) => !v)}
                className="p-1 rounded hover:bg-slate-200 text-slate-600"
                title={composeExpanded ? 'Default size' : 'Full screen'}
              >
                {composeExpanded ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
              </button>
              <button
                type="button"
                onClick={() => setComposeOpen(false)}
                className="p-1 rounded hover:bg-slate-200 text-slate-600"
                title="Close (save draft first if needed)"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          <form onSubmit={handleSendCompose} className="flex-1 flex flex-col min-h-0">
            {/* From / To / Cc / Bcc / Subject Rows */}
            <div className="px-4 divide-y divide-slate-100 border-b border-slate-200 text-xs shrink-0">
              <div className="h-9 flex items-center gap-2 text-slate-600">
                <span className="w-12 text-slate-400">From</span>
                <span className="font-medium text-slate-800">
                  {mailbox?.display_name} &lt;<span className="font-mono">{mailbox?.address}</span>&gt;
                </span>
              </div>

              <div className="min-h-[36px] flex items-center gap-2">
                <span className="w-12 text-slate-400">To</span>
                <input
                  type="text"
                  placeholder="Recipients (comma-separated)"
                  value={composeTo}
                  onChange={(e) => setComposeTo(e.target.value)}
                  className="flex-1 h-9 outline-none font-mono text-xs text-slate-900"
                  required
                />
                <div className="flex items-center gap-2 text-[11px] text-slate-500">
                  {!showCc && (
                    <button type="button" onClick={() => setShowCc(true)} className="hover:underline">
                      Cc
                    </button>
                  )}
                  {!showBcc && (
                    <button type="button" onClick={() => setShowBcc(true)} className="hover:underline">
                      Bcc
                    </button>
                  )}
                </div>
              </div>

              {showCc && (
                <div className="h-9 flex items-center gap-2">
                  <span className="w-12 text-slate-400">Cc</span>
                  <input
                    type="text"
                    placeholder="Cc recipients"
                    value={composeCc}
                    onChange={(e) => setComposeCc(e.target.value)}
                    className="flex-1 h-9 outline-none font-mono text-xs text-slate-900"
                  />
                </div>
              )}

              {showBcc && (
                <div className="h-9 flex items-center gap-2">
                  <span className="w-12 text-slate-400">Bcc</span>
                  <input
                    type="text"
                    placeholder="Bcc recipients"
                    value={composeBcc}
                    onChange={(e) => setComposeBcc(e.target.value)}
                    className="flex-1 h-9 outline-none font-mono text-xs text-slate-900"
                  />
                </div>
              )}

              <div className="h-10 flex items-center gap-2">
                <input
                  type="text"
                  placeholder="Subject"
                  value={composeSubject}
                  onChange={(e) => setComposeSubject(e.target.value)}
                  className="flex-1 h-9 outline-none text-xs font-medium text-slate-900"
                  required
                />
              </div>
            </div>

            {/* Rich Text Editor Body */}
            <div className="flex-1 min-h-[220px] max-h-[420px] overflow-y-auto px-4 py-3">
              <div
                ref={editorRef}
                contentEditable
                suppressContentEditableWarning
                className="min-h-[190px] outline-none text-sm text-slate-900 leading-relaxed"
                style={{ fontFamily: 'Arial, Helvetica, sans-serif' }}
              />
            </div>

            {/* Attached Files Chips */}
            {composeAttachments.length > 0 && (
              <div className="px-4 py-2 border-t border-slate-100 bg-slate-50/70 flex flex-wrap gap-1.5 shrink-0">
                {composeAttachments.map((att, idx) => (
                  <span
                    key={`${att.filename}-${idx}`}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-white border border-slate-200 text-[11px] text-slate-700"
                  >
                    <Paperclip className="w-3 h-3 text-slate-400" />
                    <span className="max-w-[160px] truncate font-medium">{att.filename}</span>
                    <span className="text-slate-400">({formatBytes(att.size)})</span>
                    <button
                      type="button"
                      onClick={() => setComposeAttachments((prev) => prev.filter((_, i) => i !== idx))}
                      className="text-slate-400 hover:text-red-600"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}

            {/* Gmail Formatting Toolbar */}
            <div className="px-3 py-1.5 border-t border-slate-200 bg-slate-50 flex flex-wrap items-center gap-1 shrink-0">
              <select
                onChange={(e) => execFormat('fontName', e.target.value)}
                defaultValue="Arial"
                className="h-7 px-1.5 rounded border border-slate-200 bg-white text-[11px] text-slate-700"
                title="Font"
              >
                <option value="Arial">Sans Serif</option>
                <option value="Georgia">Serif</option>
                <option value="Courier New">Fixed Width</option>
              </select>

              <button type="button" onClick={() => execFormat('bold')} className="p-1.5 rounded hover:bg-slate-200 text-slate-700" title="Bold">
                <Bold className="w-3.5 h-3.5" />
              </button>
              <button type="button" onClick={() => execFormat('italic')} className="p-1.5 rounded hover:bg-slate-200 text-slate-700" title="Italic">
                <Italic className="w-3.5 h-3.5" />
              </button>
              <button type="button" onClick={() => execFormat('underline')} className="p-1.5 rounded hover:bg-slate-200 text-slate-700" title="Underline">
                <Underline className="w-3.5 h-3.5" />
              </button>
              <input
                type="color"
                defaultValue="#0f4c5c"
                onChange={(e) => execFormat('foreColor', e.target.value)}
                className="w-6 h-6 p-0.5 rounded border border-slate-200 bg-white cursor-pointer"
                title="Text color"
              />
              <button type="button" onClick={() => execFormat('insertUnorderedList')} className="p-1.5 rounded hover:bg-slate-200 text-slate-700" title="Bulleted list">
                <List className="w-3.5 h-3.5" />
              </button>
              <button type="button" onClick={() => execFormat('insertOrderedList')} className="p-1.5 rounded hover:bg-slate-200 text-slate-700" title="Numbered list">
                <ListOrdered className="w-3.5 h-3.5" />
              </button>
              <button type="button" onClick={handleInsertLink} className="p-1.5 rounded hover:bg-slate-200 text-slate-700" title="Insert link">
                <Link2 className="w-3.5 h-3.5" />
              </button>
              <button type="button" onClick={() => execFormat('removeFormat')} className="p-1.5 rounded hover:bg-slate-200 text-slate-700" title="Clear formatting">
                <RemoveFormatting className="w-3.5 h-3.5" />
              </button>

              <span className="mx-1 h-4 w-px bg-slate-300" />

              <input
                ref={fileInputRef}
                type="file"
                multiple
                onChange={handleAttachFiles}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="h-7 px-2 rounded hover:bg-slate-200 text-xs text-slate-700 flex items-center gap-1"
                title="Attach files"
              >
                <Paperclip className="w-3.5 h-3.5" />
                Attach
              </button>

              <button
                type="button"
                onClick={handleToggleComposeSignature}
                className={`h-7 px-2 rounded text-xs flex items-center gap-1 ${
                  includeSig ? 'bg-blue-100 text-blue-800' : 'hover:bg-slate-200 text-slate-700'
                }`}
                title="Toggle LEAMSS HTML signature"
              >
                <PenLine className="w-3.5 h-3.5" />
                Signature
              </button>
            </div>

            {/* Footer Send / Draft / Discard Bar */}
            <div className="px-4 py-2.5 bg-white border-t border-slate-200 flex items-center justify-between shrink-0">
              <div className="flex items-center gap-2">
                <button
                  type="submit"
                  disabled={sendingCompose}
                  className="h-9 px-5 rounded-full bg-[#0b57d0] hover:bg-[#0842a0] disabled:opacity-60 text-white text-xs font-semibold flex items-center gap-1.5 shadow-sm"
                >
                  {sendingCompose ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
                  {sendingCompose ? 'Sending...' : 'Send'}
                </button>
                <button
                  type="button"
                  onClick={handleSaveDraft}
                  disabled={savingDraft}
                  className="h-9 px-3 rounded-lg border border-slate-200 hover:bg-slate-50 text-xs font-medium text-slate-700"
                >
                  {savingDraft ? 'Saving...' : 'Save Draft'}
                </button>
              </div>

              <div className="flex items-center gap-2">
                <span className="hidden sm:inline text-[10px] text-slate-400">Amazon SES · DKIM signed</span>
                <button
                  type="button"
                  onClick={handleDiscardCompose}
                  className="p-2 rounded-lg text-slate-500 hover:text-red-600 hover:bg-red-50"
                  title="Discard draft"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {/* Editable HTML Email Signature Modal */}
      {sigModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="w-full max-w-xl bg-white rounded-2xl shadow-2xl border border-slate-200 overflow-hidden">
            <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
              <div className="text-sm font-bold text-slate-900">
                Email Signature ({mailbox?.address})
              </div>
              <button type="button" onClick={() => setSigModalOpen(false)} className="text-slate-400 hover:text-slate-700">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 space-y-3 text-xs">
              <div className="text-slate-600">Preview (automatically inserted in Compose &amp; Reply):</div>
              <div
                className="p-3 rounded-xl border border-slate-200 bg-slate-50"
                dangerouslySetInnerHTML={{ __html: customSignatureHtml }}
              />
              <div>
                <label className="block font-semibold text-slate-700 mb-1">HTML Signature Template</label>
                <textarea
                  rows={6}
                  value={customSignatureHtml}
                  onChange={(e) => setCustomSignatureHtml(e.target.value)}
                  className="w-full p-2.5 rounded-lg border border-slate-300 font-mono text-[11px]"
                />
              </div>
              <div className="flex items-center justify-between pt-2">
                <button
                  type="button"
                  onClick={() => setCustomSignatureHtml(buildDefaultSignatureHtml(mailbox))}
                  className="h-8 px-3 rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50"
                >
                  Reset to LEAMSS Default
                </button>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => setSigModalOpen(false)}
                    className="h-8 px-3 rounded-lg border border-slate-200 text-slate-600"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={handleSaveCustomSignature}
                    className="h-8 px-4 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-semibold"
                  >
                    Save Signature
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
