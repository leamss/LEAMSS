import { useState, useEffect, useMemo } from 'react';
import axios from 'axios';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import { FileSpreadsheet, Download, Loader2, Calendar, Building2, CheckCircle2 } from 'lucide-react';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const MONTHS = [
  { value: 1, label: 'January' },
  { value: 2, label: 'February' },
  { value: 3, label: 'March' },
  { value: 4, label: 'April' },
  { value: 5, label: 'May' },
  { value: 6, label: 'June' },
  { value: 7, label: 'July' },
  { value: 8, label: 'August' },
  { value: 9, label: 'September' },
  { value: 10, label: 'October' },
  { value: 11, label: 'November' },
  { value: 12, label: 'December' },
];

const PERIOD_OPTIONS = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'quarterly', label: 'Quarterly' },
  { value: 'yearly', label: 'Yearly' },
  { value: 'custom', label: 'Custom Dates' },
];

export default function AttendanceExcelExportBar({
  defaultDepartment = 'all',
  defaultPeriod = 'monthly',
  departmentsList = null,
  lockedDepartment = null,
}) {
  const now = new Date();
  const [periodType, setPeriodType] = useState(defaultPeriod);
  const [department, setDepartment] = useState(lockedDepartment || defaultDepartment || 'all');
  const [year, setYear] = useState(now.getFullYear());
  const [month, setMonth] = useState(now.getMonth() + 1);
  const [quarter, setQuarter] = useState(`Q${Math.floor(now.getMonth() / 3) + 1}`);
  const [weekStart, setWeekStart] = useState(now.toISOString().slice(0, 10));
  const [startDate, setStartDate] = useState(new Date(now.getFullYear(), now.getMonth(), 1).toISOString().slice(0, 10));
  const [endDate, setEndDate] = useState(now.toISOString().slice(0, 10));
  const [depts, setDepts] = useState([]);
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    if (lockedDepartment) {
      setDepartment(lockedDepartment);
      return;
    }
    if (defaultDepartment) {
      setDepartment(defaultDepartment);
    }
  }, [defaultDepartment, lockedDepartment]);

  useEffect(() => {
    if (Array.isArray(departmentsList) && departmentsList.length > 0) {
      setDepts(departmentsList);
      return;
    }
    let mounted = true;
    (async () => {
      try {
        const token = localStorage.getItem('token');
        const res = await axios.get(`${API}/departments`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (mounted && Array.isArray(res.data)) {
          setDepts(res.data);
        }
      } catch (_) {}
    })();
    return () => {
      mounted = false;
    };
  }, [departmentsList]);

  const deptDisplayLabel = useMemo(() => {
    if (!department || department === 'all') return 'All Departments';
    const found = depts.find((d) => (typeof d === 'string' ? d === department : d.key === department));
    if (!found) return String(department).toUpperCase();
    return typeof found === 'string' ? found : (found.name || found.key);
  }, [department, depts]);

  const periodPreviewLabel = useMemo(() => {
    if (periodType === 'weekly') return `Week containing ${weekStart}`;
    if (periodType === 'monthly') {
      const mObj = MONTHS.find((m) => m.value === month);
      return `${mObj?.label || month} ${year}`;
    }
    if (periodType === 'quarterly') return `${quarter} ${year}`;
    if (periodType === 'yearly') return `Full Year ${year}`;
    return `${startDate || 'Start'} to ${endDate || 'End'}`;
  }, [periodType, weekStart, month, year, quarter, startDate, endDate]);

  const handleDownload = async () => {
    if (periodType === 'custom' && (!startDate || !endDate)) {
      toast.error('Please select both Start Date and End Date for custom export.');
      return;
    }
    setDownloading(true);
    try {
      const token = localStorage.getItem('token');
      const params = new URLSearchParams();
      params.append('period_type', periodType);
      params.append('department', department || 'all');
      if (periodType === 'weekly' && weekStart) {
        params.append('week_start', weekStart);
      } else if (periodType === 'monthly') {
        params.append('year', String(year));
        params.append('month', String(month));
      } else if (periodType === 'quarterly') {
        params.append('year', String(year));
        params.append('quarter', quarter);
      } else if (periodType === 'yearly') {
        params.append('year', String(year));
      } else if (periodType === 'custom') {
        params.append('start_date', startDate);
        params.append('end_date', endDate);
      }

      const res = await axios.get(`${API}/attendance/export-excel?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
        responseType: 'blob',
      });

      const disp = res.headers?.['content-disposition'] || '';
      const match = disp.match(/filename="?([^"]+)"?/i);
      const filename = match?.[1] || `LEAMSS_Attendance_${department || 'all'}_${periodType}.xlsx`;

      const blobUrl = window.URL.createObjectURL(new Blob([res.data]));
      const link = document.createElement('a');
      link.href = blobUrl;
      link.setAttribute('download', filename);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(blobUrl);

      toast.success(`Downloaded ${filename}`);
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to download attendance Excel');
    } finally {
      setDownloading(false);
    }
  };

  const yearOptions = [now.getFullYear() - 2, now.getFullYear() - 1, now.getFullYear(), now.getFullYear() + 1];

  return (
    <div
      className="rounded-2xl border border-emerald-200/80 bg-gradient-to-br from-emerald-50/50 via-white to-slate-50/80 p-4 shadow-2xs space-y-3.5 text-xs"
      data-testid="attendance-excel-export-bar"
    >
      {/* Top Header + Primary Download Action */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-emerald-600 text-white flex items-center justify-center shadow-xs flex-shrink-0">
            <FileSpreadsheet className="h-4.5 w-4.5" />
          </div>
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <h4 className="text-sm font-bold text-slate-900">Export Attendance Excel Report (.xlsx)</h4>
              <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200">
                Employee-Wise Segregated
              </span>
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">
              Includes Department Summary, Employee Summary, chronological Employee-Wise Daily Logs, GPS Locations &amp; Auto Punch-Out Audit.
            </p>
          </div>
        </div>

        <Button
          type="button"
          size="sm"
          onClick={handleDownload}
          disabled={downloading}
          className="h-9 px-4 text-xs bg-emerald-600 hover:bg-emerald-700 text-white font-semibold rounded-xl shadow-xs flex-shrink-0 w-full sm:w-auto"
          data-testid="download-attendance-excel-btn"
        >
          {downloading ? (
            <>
              <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" /> Generating Workbook...
            </>
          ) : (
            <>
              <Download className="h-3.5 w-3.5 mr-1.5" /> Download Excel (.xlsx)
            </>
          )}
        </Button>
      </div>

      {/* Quick Period Tabs + Labeled Controls Grid */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-3 pt-2 border-t border-slate-200/70">
        {/* Period Type Pills (4 cols) */}
        <div className="md:col-span-5 space-y-1">
          <label className="text-[10px] font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1">
            <Calendar className="h-3 w-3 text-emerald-600" /> Report Period
          </label>
          <div className="flex flex-wrap gap-1 bg-slate-100/90 p-1 rounded-xl border border-slate-200/80">
            {PERIOD_OPTIONS.map((opt) => {
              const active = periodType === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setPeriodType(opt.value)}
                  className={`flex-1 min-w-[68px] h-7 px-2 rounded-lg text-[11px] font-semibold transition-all ${
                    active
                      ? 'bg-emerald-600 text-white shadow-2xs'
                      : 'text-slate-600 hover:text-slate-900 hover:bg-white/70'
                  }`}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>
          {/* Hidden/accessible select kept synced for automation compatibility */}
          <select
            value={periodType}
            onChange={(e) => setPeriodType(e.target.value)}
            className="sr-only"
            aria-label="Report Period"
            data-testid="excel-period-select"
          >
            {PERIOD_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>{o.label}</option>
            ))}
          </select>
        </div>

        {/* Department Scope (3 cols) */}
        <div className="md:col-span-3 space-y-1">
          <label className="text-[10px] font-bold uppercase tracking-wider text-slate-500 flex items-center gap-1">
            <Building2 className="h-3 w-3 text-emerald-600" /> Department Scope
          </label>
          <select
            value={department}
            onChange={(e) => setDepartment(e.target.value)}
            disabled={Boolean(lockedDepartment)}
            className="w-full h-9 px-2.5 bg-white border border-slate-200 rounded-xl text-slate-800 font-medium shadow-2xs disabled:bg-slate-100 focus:outline-emerald-500"
            data-testid="excel-department-select"
          >
            <option value="all">All Departments (Multi-Sheet)</option>
            {depts.map((d) => {
              const val = typeof d === 'string' ? d : d.key;
              const lbl = typeof d === 'string' ? d : d.name || d.key;
              return (
                <option key={val} value={val}>
                  {lbl}
                </option>
              );
            })}
          </select>
        </div>

        {/* Dynamic Timeframe Picker (4 cols) */}
        <div className="md:col-span-4 space-y-1">
          <label className="text-[10px] font-bold uppercase tracking-wider text-slate-500 flex items-center justify-between">
            <span>
              {periodType === 'weekly' && 'Week Containing Date'}
              {periodType === 'monthly' && 'Select Month & Year'}
              {periodType === 'quarterly' && 'Select Quarter & Year'}
              {periodType === 'yearly' && 'Select Year'}
              {periodType === 'custom' && 'Custom Date Range'}
            </span>
          </label>

          {periodType === 'weekly' && (
            <input
              type="date"
              value={weekStart}
              onChange={(e) => setWeekStart(e.target.value)}
              className="w-full h-9 px-2.5 bg-white border border-slate-200 rounded-xl text-slate-800 shadow-2xs focus:outline-emerald-500"
              data-testid="excel-week-date"
            />
          )}

          {periodType === 'monthly' && (
            <div className="grid grid-cols-5 gap-2">
              <select
                value={month}
                onChange={(e) => setMonth(Number(e.target.value))}
                className="col-span-3 h-9 px-2.5 bg-white border border-slate-200 rounded-xl text-slate-800 font-medium shadow-2xs focus:outline-emerald-500"
                data-testid="excel-month-select"
              >
                {MONTHS.map((m) => (
                  <option key={m.value} value={m.value}>{m.label}</option>
                ))}
              </select>
              <select
                value={year}
                onChange={(e) => setYear(Number(e.target.value))}
                className="col-span-2 h-9 px-2 bg-white border border-slate-200 rounded-xl text-slate-800 font-medium shadow-2xs focus:outline-emerald-500"
                data-testid="excel-year-select"
              >
                {yearOptions.map((y) => (
                  <option key={y} value={y}>{y}</option>
                ))}
              </select>
            </div>
          )}

          {periodType === 'quarterly' && (
            <div className="grid grid-cols-5 gap-2">
              <select
                value={quarter}
                onChange={(e) => setQuarter(e.target.value)}
                className="col-span-3 h-9 px-2.5 bg-white border border-slate-200 rounded-xl text-slate-800 font-semibold shadow-2xs focus:outline-emerald-500"
                data-testid="excel-quarter-select"
              >
                <option value="Q1">Q1 (Jan–Mar)</option>
                <option value="Q2">Q2 (Apr–Jun)</option>
                <option value="Q3">Q3 (Jul–Sep)</option>
                <option value="Q4">Q4 (Oct–Dec)</option>
              </select>
              <select
                value={year}
                onChange={(e) => setYear(Number(e.target.value))}
                className="col-span-2 h-9 px-2 bg-white border border-slate-200 rounded-xl text-slate-800 font-medium shadow-2xs focus:outline-emerald-500"
                data-testid="excel-year-select"
              >
                {yearOptions.map((y) => (
                  <option key={y} value={y}>{y}</option>
                ))}
              </select>
            </div>
          )}

          {periodType === 'yearly' && (
            <select
              value={year}
              onChange={(e) => setYear(Number(e.target.value))}
              className="w-full h-9 px-2.5 bg-white border border-slate-200 rounded-xl text-slate-800 font-medium shadow-2xs focus:outline-emerald-500"
              data-testid="excel-year-select"
            >
              {yearOptions.map((y) => (
                <option key={y} value={y}>{y}</option>
              ))}
            </select>
          )}

          {periodType === 'custom' && (
            <div className="grid grid-cols-2 gap-2">
              <input
                type="date"
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
                className="h-9 px-2 bg-white border border-slate-200 rounded-xl text-slate-800 shadow-2xs focus:outline-emerald-500"
                data-testid="excel-custom-start"
              />
              <input
                type="date"
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
                className="h-9 px-2 bg-white border border-slate-200 rounded-xl text-slate-800 shadow-2xs focus:outline-emerald-500"
                data-testid="excel-custom-end"
              />
            </div>
          )}
        </div>
      </div>

      {/* Live Ready Preview Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 rounded-xl bg-white/90 border border-slate-200/80 text-[11px] text-slate-600">
        <span className="flex items-center gap-1.5">
          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 flex-shrink-0" />
          Ready to export: <strong className="text-slate-900">{deptDisplayLabel}</strong> ·{' '}
          <strong className="text-emerald-800">{periodPreviewLabel}</strong>
        </span>
        <span className="text-[10px] text-slate-400">
          Each employee block includes chronological dates, work hours, GPS locations, auto punch-out &amp; regularization subtotal
        </span>
      </div>
    </div>
  );
}
