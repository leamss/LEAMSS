import { useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import axios from 'axios';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Globe, ShieldCheck, UserCheck, Laptop, Briefcase, ArrowLeft } from 'lucide-react';
import { getDeviceId, getDeviceName } from '@/utils/device';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || 
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') 
    ? 'https://api.leamss.com' 
    : (typeof window !== 'undefined' && window.location.origin.includes('localhost') ? 'http://localhost:8001' : 'https://api.leamss.com'));
const API = `${BACKEND_URL}/api`;

const Login = () => {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const isCaseManagerPortal = searchParams.get('portal') === 'case-manager';
  const hasExistingSession = typeof window !== 'undefined' && Boolean(localStorage.getItem('token'));
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [resendingCode, setResendingCode] = useState(false);
  const [mfaStep, setMfaStep] = useState(null);
  const [mfaCode, setMfaCode] = useState('');

  const navigateToRoleRoute = (user) => {
    // Forced password change AFTER admin reset → block all routes
    if (user.must_change_password_on_next_login) {
      navigate('/force-change-password');
      return;
    }

    // Smart redirect — uses rbac_role primarily, falls back to legacy role
    const role = user.rbac_role || user.role;
    if (user.role === 'case_manager' || user.rbac_role === 'case_manager' || user.rbac_role === 'case_manager_lead') {
      navigate('/case-manager');
      return;
    }
    const fixedRoutes = {
      admin: '/admin',
      admin_owner: '/admin',
      super_admin: '/admin',
      partner: '/partner',
      case_manager: '/case-manager',
      client: '/client',
      // External vendor portal
      vendor: '/vendor/dashboard',
    };
    navigate(fixedRoutes[role] || '/portal/welcome');
  };

  const handleLogin = async (e) => {
    e.preventDefault();
    setLoading(true);

    try {
      const deviceId = getDeviceId();
      const deviceName = getDeviceName();
      const response = await axios.post(`${API}/auth/login`, {
        email: email.trim().toLowerCase(),
        password,
        device_id: deviceId,
        device_name: deviceName,
      });

      if (response.data.mfa_required) {
        setMfaStep({
          mfa_token: response.data.mfa_token,
          email: response.data.email,
          sent_to_manager: response.data.sent_to_manager,
          manager_name: response.data.manager_name,
          manager_email_masked: response.data.manager_email_masked,
          mfa_reason: response.data.mfa_reason,
          message: response.data.message,
        });
        toast.info(response.data.message || 'MFA verification required');
        return;
      }

      const { token, user } = response.data;
      localStorage.setItem('token', token);
      localStorage.setItem('user', JSON.stringify(user));
      toast.success('Login successful!');
      navigateToRoleRoute(user);
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Login failed');
    } finally {
      setLoading(false);
    }
  };

  const handleMfaSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);

    try {
      const response = await axios.post(`${API}/auth/mfa-verify`, {
        mfa_token: mfaStep.mfa_token,
        otp: mfaCode.trim(),
        device_id: getDeviceId(),
        device_name: getDeviceName(),
      });
      const { token, user } = response.data;
      localStorage.setItem('token', token);
      localStorage.setItem('user', JSON.stringify(user));
      toast.success('MFA verification successful! Device remembered.');
      navigateToRoleRoute(user);
    } catch (error) {
      toast.error(error.response?.data?.detail || 'MFA verification failed');
    } finally {
      setLoading(false);
    }
  };

  const handleMfaResend = async () => {
    if (!mfaStep?.mfa_token) return;
    setResendingCode(true);
    try {
      const response = await axios.post(`${API}/auth/mfa-resend`, {
        mfa_token: mfaStep.mfa_token,
        device_id: getDeviceId(),
        device_name: getDeviceName(),
      });
      setMfaStep({
        mfa_token: response.data.mfa_token,
        email: response.data.email,
        sent_to_manager: response.data.sent_to_manager,
        manager_name: response.data.manager_name,
        manager_email_masked: response.data.manager_email_masked,
        mfa_reason: response.data.mfa_reason,
        message: response.data.message,
      });
      setMfaCode('');
      toast.success(response.data.message || 'New verification code dispatched');
    } catch (error) {
      toast.error(error.response?.data?.detail || 'Failed to resend verification code');
    } finally {
      setResendingCode(false);
    }
  };

  return (
    <div className="min-h-screen flex">
      <div 
        className="hidden lg:flex lg:w-1/2 bg-cover bg-center relative"
        style={{ backgroundImage: `url('https://images.unsplash.com/photo-1726533765275-a69cfd7f9897?crop=entropy&cs=srgb&fm=jpg&q=85')` }}
      >
        <div className="absolute inset-0 bg-slate-900/60" />
        <div className="relative z-10 flex flex-col justify-center p-12 text-white">
          <div className="bg-white/95 rounded-2xl p-4 inline-block mb-6 backdrop-blur-sm shadow-xl">
            <img src="/leamss-logo.png" alt="LEAMSS Logo" className="h-20 object-contain" />
          </div>
          <h1 className="text-3xl font-bold mb-4" style={{ fontFamily: 'Merriweather, serif' }}>
            Ladhani Education & Migration Services
          </h1>
          <p className="text-lg text-slate-200">
            Streamline your immigration and visa consulting process with our comprehensive management system.
          </p>
        </div>
      </div>

      <div className="w-full lg:w-1/2 flex items-center justify-center p-8">
        <div className="w-full max-w-md">
          {mfaStep ? (
            <div>
              <div className="flex items-center gap-2 mb-4">
                <ShieldCheck className="h-8 w-8 text-[#2a777a]" />
                <div>
                  <h2 className="text-2xl font-bold" style={{ fontFamily: 'Merriweather, serif' }}>
                    Two-Factor Verification
                  </h2>
                  <p className="text-xs text-slate-500">Account: {mfaStep.email}</p>
                </div>
              </div>

              {mfaStep.sent_to_manager ? (
                <div className="mb-5 p-4 bg-teal-50/80 border border-teal-200 rounded-xl space-y-2.5">
                  <div className="flex items-center gap-2 text-teal-800 font-semibold text-sm">
                    <UserCheck className="h-4 w-4 text-teal-700" />
                    <span>MFA Code Sent to Reporting Manager</span>
                  </div>
                  <div className="text-xs text-teal-950 bg-white/90 p-2.5 rounded-lg border border-teal-100 shadow-xs">
                    <p className="font-semibold text-slate-800">{mfaStep.manager_name}</p>
                    <p className="text-slate-600 font-mono text-[11px] mt-0.5">{mfaStep.manager_email_masked}</p>
                  </div>
                  <div className="text-xs text-teal-800 flex items-start gap-1.5 pt-0.5">
                    <span className="font-medium text-teal-900">Trigger:</span>
                    <span>
                      {mfaStep.mfa_reason === 'first_time_login'
                        ? 'First-time account activation'
                        : `Sign-in from a new device (${getDeviceName()})`}
                    </span>
                  </div>
                  <p className="text-[11px] text-teal-700 italic pt-0.5">
                    Please contact your reporting manager to get the 6-digit authentication code sent to their email.
                  </p>
                </div>
              ) : (
                <div className="mb-5 p-3.5 bg-slate-50 border border-slate-200 rounded-xl text-xs text-slate-600">
                  <p className="font-semibold text-slate-800">Security Verification Required</p>
                  <p className="mt-1">
                    A 6-digit verification code has been dispatched to your email address.
                  </p>
                </div>
              )}

              <form onSubmit={handleMfaSubmit} className="space-y-5">
                <div className="space-y-2">
                  <Label htmlFor="mfaCode">6-Digit Verification Code</Label>
                  <Input
                    id="mfaCode"
                    type="text"
                    maxLength={6}
                    placeholder="000000"
                    value={mfaCode}
                    onChange={(e) => setMfaCode(e.target.value.replace(/\D/g, ''))}
                    required
                    className="h-12 text-center text-2xl tracking-[0.3em] font-mono font-bold border-teal-300 focus:border-teal-600 focus:ring-teal-500"
                    data-testid="mfa-code-input"
                    autoFocus
                  />
                  <div className="text-[11px] text-slate-500 flex justify-between items-center pt-1">
                    <span className="flex items-center gap-1 text-[11px] text-slate-500">
                      <Laptop className="h-3 w-3 text-slate-400" />
                      Device will be remembered (no daily MFA)
                    </span>
                  </div>
                </div>

                <Button
                  type="submit"
                  disabled={loading || mfaCode.length !== 6}
                  className="w-full h-11 bg-[#2a777a] hover:bg-[#236466] text-white font-medium"
                  data-testid="mfa-submit-btn"
                >
                  {loading ? 'Verifying Code...' : 'Verify Code & Sign In'}
                </Button>

                <div className="flex items-center justify-between gap-2 text-xs pt-1">
                  <button
                    type="button"
                    onClick={() => { setMfaStep(null); setMfaCode(''); }}
                    className="text-slate-500 hover:text-slate-800 underline"
                  >
                    ← Back to Login
                  </button>
                  <button
                    type="button"
                    disabled={resendingCode}
                    onClick={handleMfaResend}
                    className="text-[#2a777a] hover:text-[#236466] font-medium underline disabled:opacity-50"
                    data-testid="mfa-resend-btn"
                  >
                    {resendingCode ? 'Sending...' : 'Resend Code to Reporting Manager'}
                  </button>
                </div>
              </form>
            </div>
          ) : (
            <div>
              {isCaseManagerPortal && (
                <div className="mb-5 p-3.5 bg-cyan-50 border border-cyan-200 rounded-xl space-y-2" data-testid="case-manager-portal-login-banner">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2 text-cyan-900 font-semibold text-xs">
                      <Briefcase className="h-4 w-4 text-cyan-700" />
                      <span>Case Manager Portal Login</span>
                    </div>
                    {hasExistingSession && (
                      <button
                        type="button"
                        onClick={() => navigate('/portal/welcome')}
                        className="text-[11px] font-medium text-cyan-800 hover:underline flex items-center gap-1"
                        data-testid="back-to-employee-portal-btn"
                      >
                        <ArrowLeft className="h-3 w-3" /> Back to Employee Portal
                      </button>
                    )}
                  </div>
                  <p className="text-xs text-cyan-800">
                    Enter the Case Manager&apos;s login credentials to access their Case Manager Portal.
                  </p>
                </div>
              )}
              <div className="flex items-center gap-2 mb-8">
                <ShieldCheck className="h-8 w-8 text-[#2a777a]" />
                <h2 className="text-2xl font-bold" style={{ fontFamily: 'Merriweather, serif' }}>
                  {isCaseManagerPortal ? 'Case Manager Login' : 'Login'}
                </h2>
              </div>

              <form onSubmit={handleLogin} className="space-y-6">
                <div className="space-y-2">
                  <Label htmlFor="email" data-testid="email-label">Email Address</Label>
                  <Input
                    id="email"
                    type="email"
                    placeholder="your@email.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                    data-testid="email-input"
                    className="h-11"
                  />
                </div>

                <div className="space-y-2">
                  <Label htmlFor="password" data-testid="password-label">Password</Label>
                  <Input
                    id="password"
                    type="password"
                    placeholder="Enter password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                    data-testid="password-input"
                    className="h-11"
                  />
                </div>

                <Button
                  type="submit"
                  disabled={loading}
                  data-testid="login-button"
                  className="w-full h-11 bg-[#2a777a] hover:bg-[#236466] text-white font-medium"
                >
                  {loading ? 'Logging in...' : 'Login'}
                </Button>
              </form>

              <div className="mt-3 text-center">
                <a href="/forgot-password" className="text-xs text-slate-500 hover:text-[#2a777a] underline" data-testid="forgot-password-link">
                  Forgot Password?
                </a>
              </div>
            </div>
          )}

          <div className="mt-4 grid grid-cols-2 gap-2 text-center">
            <a href="/eligibility" className="block bg-gradient-to-br from-amber-50 to-orange-50 border border-amber-200 rounded-lg p-3 hover:shadow-md transition" data-testid="public-eligibility-link">
              <p className="text-xs font-bold text-amber-800">✨ AI Eligibility Score</p>
              <p className="text-[10px] text-amber-700 mt-0.5">90 sec · No login</p>
            </a>
            <a href="/visa-compare" className="block bg-gradient-to-br from-leamss-teal_50 to-leamss-teal_50 border border-leamss-teal_50 rounded-lg p-3 hover:shadow-md transition" data-testid="public-compare-link">
              <p className="text-xs font-bold text-leamss-teal">⚖️ Compare Visas</p>
              <p className="text-[10px] text-leamss-teal mt-0.5">Side-by-side · Free</p>
            </a>
          </div>
        </div>
      </div>
    </div>
  );
};

export default Login;
