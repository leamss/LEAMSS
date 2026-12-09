import { useState, useEffect } from 'react';
import axios from 'axios';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import { FileSpreadsheet, Download, Loader2 } from 'lucide-react';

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
      className="flex flex-col lg:flex-row lg:items-center justify-between gap-2.5 p-3 bg-slate-50/90 border border-slate-200 rounded-xl text-xs"
      data-testid="attendance-excel-export-bar"
    >
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-1.5 font-semibold text-slate-800 mr-1">
          <div className="w-6 h-6 rounded-md bg-emerald-100 text-emerald-700 flex items-center justify-center flex-shrink-0">
            <FileSpreadsheet className="h-3.5 w-3.5" />
          </div>
          <span>Export Attendance Excel</span>
        </div>

        {/* Period Type */}
        <select
          value={periodType}
          onChange={(e) => setPeriodType(e.target.value)}
          className="h-8 px-2.5 bg-white border border-slate-200 rounded-lg text-slate-800 font-medium shadow-2xs focus:outline-emerald-500"
          data-testid="excel-period-select"
        >
          <option value="weekly">Weekly</option>
          <option value="monthly">Monthly</option>
          <option value="quarterly">Quarterly</option>
          <option value="yearly">Yearly</option>
          <option value="custom">Custom Dates</option>
        </select>

        {/* Department Selector */}
        <select
          value={department}
          onChange={(e) => setDepartment(e.target.value)}
          disabled={Boolean(lockedDepartment)}
          className="h-8 px-2.5 bg-white border border-slate-200 rounded-lg text-slate-800 font-medium shadow-2xs disabled:bg-slate-100 focus:outline-emerald-500"
          data-testid="excel-department-select"
        >
          <option value="all">All Departments</option>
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

        {/* Dynamic Period Parameters */}
        {periodType === 'weekly' && (
          <div className="flex items-center gap-1.5">
            <span className="text-slate-500 font-medium">Week of</span>
            <input
              type="date"
              value={weekStart}
              onChange={(e) => setWeekStart(e.target.value)}
              className="h-8 px-2 bg-white border border-slate-200 rounded-lg text-slate-800 shadow-2xs"
              data-testid="excel-week-date"
            />
          </div>
        )}

        {periodType === 'monthly' && (
          <>
            <select
              value={month}
              onChange={(e) => setMonth(Number(e.target.value))}
              className="h-8 px-2 bg-white border border-slate-200 rounded-lg text-slate-800 shadow-2xs"
              data-testid="excel-month-select"
            >
              {MONTHS.map((m) => (
                <option key={m.value} value={m.value}>{m.label}</option>
              ))}
            </select>
            <select
              value={year}
              onChange={(e) => setYear(Number(e.target.value))}
              className="h-8 px-2 bg-white border border-slate-200 rounded-lg text-slate-800 shadow-2xs"
              data-testid="excel-year-select"
            >
              {yearOptions.map((y) => (
                <option key={y} value={y}>{y}</option>
              ))}
            </select>
          </>
        )}

        {periodType === 'quarterly' && (
          <>
            <select
              value={quarter}
              onChange={(e) => setQuarter(e.target.value)}
              className="h-8 px-2 bg-white border border-slate-200 rounded-lg text-slate-800 font-semibold shadow-2xs"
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
              className="h-8 px-2 bg-white border border-slate-200 rounded-lg text-slate-800 shadow-2xs"
              data-testid="excel-year-select"
            >
              {yearOptions.map((y) => (
                <option key={y} value={y}>{y}</option>
              ))}
            </select>
          </>
        )}

        {periodType === 'yearly' && (
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="h-8 px-2 bg-white border border-slate-200 rounded-lg text-slate-800 shadow-2xs"
            data-testid="excel-year-select"
          >
            {yearOptions.map((y) => (
              <option key={y} value={y}>{y}</option>
            ))}
          </select>
        )}

        {periodType === 'custom' && (
          <div className="flex items-center gap-1.5 flex-wrap">
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="h-8 px-2 bg-white border border-slate-200 rounded-lg text-slate-800 shadow-2xs"
              data-testid="excel-custom-start"
            />
            <span className="text-slate-500">to</span>
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="h-8 px-2 bg-white border border-slate-200 rounded-lg text-slate-800 shadow-2xs"
              data-testid="excel-custom-end"
            />
          </div>
        )}
      </div>

      <Button
        type="button"
        size="sm"
        onClick={handleDownload}
        disabled={downloading}
        className="h-8 px-3.5 text-xs bg-emerald-600 hover:bg-emerald-700 text-white font-semibold shadow-2xs flex-shrink-0 w-fit"
        data-testid="download-attendance-excel-btn"
      >
        {downloading ? (
          <>
            <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" /> Generating...
          </>
        ) : (
          <>
            <Download className="h-3.5 w-3.5 mr-1.5" /> Download Excel (.xlsx)
          </>
        )}
      </Button>
    </div>
  );
}
