import { useNavigate } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { ArrowLeft, Award, TrendingUp, Sparkles, Scale } from 'lucide-react';
import PerformanceCards from '@/components/performance/PerformanceCards';

export default function MyPerformance() {
  const navigate = useNavigate();
  const currentUser = JSON.parse(localStorage.getItem('user') || '{}');
  const userRole = String(currentUser?.role || '').toLowerCase();
  const userRbacRole = String(currentUser?.rbac_role || '').toLowerCase();
  const perms = currentUser?.permissions || [];
  const isHrHeadOrAdmin = (
    ['admin', 'superadmin', 'super_admin', 'admin_owner', 'hr_head'].includes(userRole)
    || ['admin', 'superadmin', 'super_admin', 'admin_owner', 'hr_head'].includes(userRbacRole)
    || perms.includes('*')
    || perms.includes('system.update.any')
    || perms.includes('system.view.all')
    || perms.includes('compensation.manage')
  );
  const isFinance = (
    ['accounts_head', 'accounts_executive', 'accounts', 'accountant', 'finance', 'finance_head', 'finance_manager', 'finance_executive'].includes(userRole)
    || ['accounts_head', 'accounts_executive', 'accounts', 'accountant', 'finance', 'finance_head', 'finance_manager', 'finance_executive'].includes(userRbacRole)
    || perms.includes('incentive.payout.any')
    || perms.includes('payroll.manage')
  );

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 pb-16" data-testid="performance-page">
      {/* ── TOP HEADER ── */}
      <header className="bg-white border-b border-slate-200 px-6 py-3.5 flex items-center justify-between sticky top-0 z-20 shadow-xs">
        <div className="flex items-center gap-3">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => navigate('/portal/welcome')}
            className="text-slate-600 hover:text-slate-900"
            data-testid="perf-back-btn"
          >
            <ArrowLeft className="h-4 w-4 mr-1.5" /> Back to Portal
          </Button>
          <div className="h-4 w-px bg-slate-200" />
          <h1 className="font-bold text-slate-900 flex items-center gap-2 text-base">
            <Award className="h-5 w-5 text-emerald-600" /> Employee Performance & Day Factor Analytics
          </h1>
        </div>

        <div className="flex items-center gap-2">
          <Button
            size="sm"
            onClick={() => navigate('/portal/growth-pool')}
            className="text-xs bg-emerald-600 hover:bg-emerald-700 text-white font-semibold shadow-xs"
            data-testid="go-to-growth-pool-btn"
          >
            <Scale className="h-4 w-4 mr-1.5" /> {(isHrHeadOrAdmin || isFinance) ? 'Growth Pool (30:70)' : 'My Incentive (30:70)'}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => navigate('/portal/attendance')}
            className="text-xs text-slate-600"
          >
            Go to Daily Attendance
          </Button>
        </div>
      </header>

      {/* ── SUBTITLE BANNER ── */}
      <div className="bg-white border-b border-slate-200 px-6 py-3 mb-6">
        <div className="max-w-6xl mx-auto flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold text-slate-800">Performance Score Card & Eligible Day Factor</h2>
            <p className="text-xs text-slate-500">
              Evaluated across Monthly, Quarterly, Half-Yearly (6 Months), and Yearly periods with 100% legal rights protection.
            </p>
          </div>
          <div className="flex items-center gap-1.5 text-xs text-emerald-700 font-medium bg-emerald-50 px-2.5 py-1 rounded-md border border-emerald-200">
            <Sparkles className="h-3.5 w-3.5 text-emerald-600" /> Live Synchronized with Biometric & Shifts
          </div>
        </div>
      </div>

      {/* ── MAIN CONTENT ── */}
      <main className="px-4 sm:px-6">
        <PerformanceCards />
      </main>
    </div>
  );
}
