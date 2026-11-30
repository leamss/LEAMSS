import React, { useState, useEffect } from 'react';
import axios from 'axios';
import { toast } from 'sonner';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Badge } from '@/components/ui/badge';
import { 
  Mail, Key, ShieldCheck, CheckCircle2, AlertTriangle, 
  RefreshCw, ExternalLink, HelpCircle, Server, Check, Eye, EyeOff
} from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const PROVIDER_PRESETS = {
  gmail: {
    name: 'Google Workspace / Gmail',
    host: 'smtp.gmail.com',
    port: 587,
    instructions: 'Requires a Google 16-character App Password (not your normal Gmail password).',
    link: 'https://myaccount.google.com/apppasswords',
  },
  outlook: {
    name: 'Microsoft Outlook / Office 365',
    host: 'smtp.office365.com',
    port: 587,
    instructions: 'Requires your Microsoft 365 / Outlook work account password or App Password.',
    link: 'https://account.live.com/proofs/AppPassword',
  },
  custom: {
    name: 'Custom SMTP Server',
    host: '',
    port: 587,
    instructions: 'Use your organization\'s custom SMTP host and port.',
    link: null,
  },
};

export default function PartnerMailboxConfig({ onSaved, isModal = false, onClose }) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState(null);
  const [showPassword, setShowPassword] = useState(false);

  const [provider, setProvider] = useState('gmail');
  const [form, setForm] = useState({
    email: '',
    sender_name: '',
    smtp_user: '',
    sender_email: '',
    smtp_host: 'smtp.gmail.com',
    smtp_port: 587,
    smtp_pass: '',
    has_password: false,
    is_configured: false,
  });

  const getAuthHeader = () => ({
    headers: { Authorization: `Bearer ${localStorage.getItem('token')}` }
  });

  const loadMailbox = async () => {
    setLoading(true);
    try {
      const res = await axios.get(`${API}/crm/emails/my-mailbox`, getAuthHeader());
      const data = res.data || {};
      const prov = data.provider || (data.smtp_host?.includes('office365') ? 'outlook' : 'gmail');
      setProvider(prov);
      setForm({
        email: data.email || '',
        sender_name: data.sender_name || data.name || '',
        smtp_user: data.smtp_user || data.email || '',
        sender_email: data.sender_email || data.smtp_user || data.email || '',
        smtp_host: data.smtp_host || PROVIDER_PRESETS[prov]?.host || 'smtp.gmail.com',
        smtp_port: data.smtp_port || 587,
        smtp_pass: '',
        has_password: Boolean(data.has_password),
        is_configured: Boolean(data.is_configured),
        last_tested_at: data.last_tested_at,
        last_test_status: data.last_test_status,
        last_test_message: data.last_test_message,
      });
    } catch (e) {
      console.error('Failed to load mailbox settings:', e);
      toast.error('Could not load mailbox configuration');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMailbox();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleProviderChange = (provKey) => {
    setProvider(provKey);
    const preset = PROVIDER_PRESETS[provKey];
    setForm(prev => ({
      ...prev,
      smtp_host: preset.host || prev.smtp_host,
      smtp_port: preset.port || prev.smtp_port,
    }));
    setTestResult(null);
  };

  const handleTestConnection = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      const res = await axios.post(`${API}/crm/emails/my-mailbox/test`, {
        provider,
        smtp_host: form.smtp_host,
        smtp_port: form.smtp_port,
        smtp_user: form.smtp_user || form.email,
        smtp_pass: form.smtp_pass || undefined,
      }, getAuthHeader());

      if (res.data?.success) {
        setTestResult({ success: true, message: res.data.message || 'SMTP connection and login successful!' });
        toast.success('Connection verified successfully!');
      } else {
        setTestResult({ success: false, message: res.data?.error || 'Authentication failed. Please check your email and App Password.' });
        toast.error('Connection test failed');
      }
    } catch (e) {
      const msg = e.response?.data?.detail || e.response?.data?.error || e.message || 'Connection test failed';
      setTestResult({ success: false, message: msg });
      toast.error(msg);
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async (e) => {
    if (e) e.preventDefault();
    if (!form.smtp_user && !form.email) {
      toast.error('Please enter your email address');
      return;
    }
    if (!form.has_password && !form.smtp_pass) {
      toast.error('Please enter your App Password or email password');
      return;
    }

    setSaving(true);
    try {
      const res = await axios.put(`${API}/crm/emails/my-mailbox`, {
        provider,
        smtp_host: form.smtp_host,
        smtp_port: form.smtp_port,
        smtp_user: form.smtp_user || form.email,
        sender_email: form.sender_email || form.smtp_user || form.email,
        sender_name: form.sender_name,
        smtp_pass: form.smtp_pass || undefined,
      }, getAuthHeader());

      toast.success(res.data?.message || 'Mailbox configuration saved successfully!');
      setForm(prev => ({
        ...prev,
        has_password: true,
        is_configured: true,
        smtp_pass: '',
      }));
      if (onSaved) onSaved(res.data?.mailbox);
      if (onClose) onClose();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to save mailbox configuration');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="flex items-center justify-center p-12">
        <RefreshCw className="h-6 w-6 animate-spin text-[#2a777a]" />
        <span className="ml-2 text-sm text-slate-500">Loading your email configuration…</span>
      </div>
    );
  }

  const containerClasses = isModal
    ? 'space-y-4'
    : 'max-w-4xl mx-auto space-y-6';

  return (
    <div className={containerClasses}>
      {/* Title & Intro Header */}
      {!isModal && (
        <div className="flex items-start justify-between flex-wrap gap-3">
          <div>
            <h2 className="text-xl font-bold text-slate-900 flex items-center gap-2">
              <Mail className="h-5 w-5 text-[#2a777a]" />
              Partner Email Configuration
            </h2>
            <p className="text-xs text-slate-500 mt-1">
              Connect your own email account so all client proposals, payment links, and portal login credentials are sent directly from your address.
            </p>
          </div>
          <div className="flex items-center gap-2">
            {form.is_configured ? (
              <Badge className="bg-emerald-100 text-emerald-800 border-emerald-300 flex items-center gap-1 py-1 px-2.5">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                <span>Live Sending Active</span>
              </Badge>
            ) : (
              <Badge className="bg-amber-100 text-amber-800 border-amber-300 flex items-center gap-1 py-1 px-2.5">
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                <span>Setup Needed</span>
              </Badge>
            )}
          </div>
        </div>
      )}

      {/* Main Configuration Card */}
      <Card className="p-6 border-slate-200 shadow-sm space-y-6 bg-white">
        {/* Step 1: Select Email Provider */}
        <div>
          <Label className="text-xs font-bold text-slate-700 uppercase tracking-wider block mb-2">
            1. Select Your Email Service Provider
          </Label>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            {Object.entries(PROVIDER_PRESETS).map(([key, p]) => (
              <button
                key={key}
                type="button"
                onClick={() => handleProviderChange(key)}
                className={`p-3.5 rounded-xl border text-left transition-all relative ${
                  provider === key
                    ? 'border-[#2a777a] bg-teal-50/60 ring-2 ring-[#2a777a]/20 shadow-xs'
                    : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50'
                }`}
              >
                {provider === key && (
                  <div className="absolute top-3 right-3 h-4 w-4 rounded-full bg-[#2a777a] text-white flex items-center justify-center">
                    <Check className="h-2.5 w-2.5" />
                  </div>
                )}
                <div className="font-semibold text-slate-800 text-sm">{p.name}</div>
                <div className="text-[11px] text-slate-500 mt-0.5 font-mono">{p.host || 'Custom SMTP'}</div>
              </button>
            ))}
          </div>
        </div>

        {/* Step 2: Account Details */}
        <div className="space-y-4 pt-2 border-t border-slate-100">
          <Label className="text-xs font-bold text-slate-700 uppercase tracking-wider block">
            2. Sender &amp; SMTP Credentials
          </Label>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <Label className="text-xs text-slate-600">Your Registered Email / SMTP Username</Label>
              <Input
                type="email"
                value={form.smtp_user}
                onChange={e => setForm({ ...form, smtp_user: e.target.value, sender_email: e.target.value })}
                placeholder="e.g. partner@leamss.com"
                className="mt-1 h-9 text-xs"
              />
              <span className="text-[10px] text-slate-400 mt-0.5 block">Your client sees this email as the sender and reply-to address.</span>
            </div>

            <div>
              <Label className="text-xs text-slate-600">Sender Display Name</Label>
              <Input
                type="text"
                value={form.sender_name}
                onChange={e => setForm({ ...form, sender_name: e.target.value })}
                placeholder="e.g. Jane Doe - LEAMSS Migration Partner"
                className="mt-1 h-9 text-xs"
              />
              <span className="text-[10px] text-slate-400 mt-0.5 block">Appears in client's inbox as the sender name.</span>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <div className="flex items-center justify-between">
                <Label className="text-xs text-slate-600">
                  {provider === 'gmail' ? 'Google 16-Character App Password' : 'Password / App Password'}
                </Label>
                {form.has_password && (
                  <span className="text-[11px] text-emerald-700 font-medium flex items-center gap-1">
                    <CheckCircle2 className="h-3 w-3" /> Password Configured
                  </span>
                )}
              </div>
              <div className="relative mt-1">
                <Input
                  type={showPassword ? 'text' : 'password'}
                  value={form.smtp_pass}
                  onChange={e => setForm({ ...form, smtp_pass: e.target.value })}
                  placeholder={form.has_password ? '•••••••••••• (Leave blank to keep existing)' : 'Paste 16-character password'}
                  className="h-9 text-xs pr-9 font-mono"
                  autoComplete="new-password"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute right-2.5 top-2 text-slate-400 hover:text-slate-600"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
              <span className="text-[10px] text-slate-500 mt-0.5 block">
                {form.has_password
                  ? 'Password is encrypted and securely stored. Enter a new password only if changing.'
                  : 'Enter your App Password to activate live email delivery.'}
              </span>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <div className="col-span-2">
                <Label className="text-xs text-slate-600">SMTP Host</Label>
                <Input
                  type="text"
                  value={form.smtp_host}
                  onChange={e => setForm({ ...form, smtp_host: e.target.value })}
                  disabled={provider !== 'custom'}
                  className="mt-1 h-9 text-xs font-mono bg-slate-50/60"
                />
              </div>
              <div>
                <Label className="text-xs text-slate-600">Port</Label>
                <Input
                  type="number"
                  value={form.smtp_port}
                  onChange={e => setForm({ ...form, smtp_port: parseInt(e.target.value) || 587 })}
                  disabled={provider !== 'custom'}
                  className="mt-1 h-9 text-xs font-mono bg-slate-50/60"
                />
              </div>
            </div>
          </div>
        </div>

        {/* Google App Password Guide (if Gmail/Google Workspace selected) */}
        {provider === 'gmail' && (
          <div className="bg-amber-50/80 border border-amber-200 rounded-xl p-4 text-xs text-amber-900 space-y-2">
            <div className="flex items-center gap-2 font-bold text-amber-950">
              <HelpCircle className="h-4 w-4 text-amber-700" />
              <span>How to generate your Google 16-character App Password (1 minute):</span>
            </div>
            <ol className="list-decimal pl-5 space-y-1 text-amber-900 text-[11px] leading-relaxed">
              <li>Ensure <strong>2-Step Verification</strong> is ON in your Google Account security settings.</li>
              <li>
                Open{' '}
                <a
                  href="https://myaccount.google.com/apppasswords"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="underline font-semibold text-amber-950 hover:text-amber-800 inline-flex items-center gap-0.5"
                >
                  myaccount.google.com/apppasswords <ExternalLink className="h-3 w-3" />
                </a>.
              </li>
              <li>Name the app <strong>LEAMSS Partner Portal</strong> and click <strong>Create</strong>.</li>
              <li>Copy the generated 16-character code (e.g. <code>abcd efgh ijkl mnop</code>) and paste it into the password box above.</li>
            </ol>
          </div>
        )}

        {/* Test Result Message */}
        {testResult && (
          <div
            className={`p-3.5 rounded-xl border text-xs flex items-start gap-2.5 ${
              testResult.success
                ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                : 'bg-red-50 border-red-200 text-red-800'
            }`}
          >
            {testResult.success ? (
              <CheckCircle2 className="h-4 w-4 text-emerald-600 mt-0.5 shrink-0" />
            ) : (
              <AlertTriangle className="h-4 w-4 text-red-600 mt-0.5 shrink-0" />
            )}
            <div className="flex-1">
              <p className="font-semibold">{testResult.success ? 'Connection Successful' : 'Connection Failed'}</p>
              <p className="text-[11px] mt-0.5">{testResult.message}</p>
            </div>
          </div>
        )}

        {/* Action Controls */}
        <div className="pt-2 border-t border-slate-100 flex items-center justify-between flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            onClick={handleTestConnection}
            disabled={testing || (!form.has_password && !form.smtp_pass)}
            className="text-xs h-9 text-slate-700 border-slate-300 hover:bg-slate-50"
          >
            {testing ? (
              <>
                <RefreshCw className="h-3.5 w-3.5 animate-spin mr-1.5" />
                Testing SMTP Server…
              </>
            ) : (
              <>
                <Server className="h-3.5 w-3.5 mr-1.5 text-[#2a777a]" />
                Test Connection
              </>
            )}
          </Button>

          <div className="flex items-center gap-2">
            {isModal && onClose && (
              <Button type="button" variant="outline" onClick={onClose} className="text-xs h-9">
                Cancel
              </Button>
            )}
            <Button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="text-xs h-9 bg-[#2a777a] hover:bg-[#236466] text-white px-5"
            >
              {saving ? (
                <>
                  <RefreshCw className="h-3.5 w-3.5 animate-spin mr-1.5" />
                  Saving…
                </>
              ) : (
                'Save Email Configuration'
              )}
            </Button>
          </div>
        </div>
      </Card>
    </div>
  );
}
