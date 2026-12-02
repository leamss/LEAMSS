import { useMemo, useState } from 'react';
import { Calendar as CalendarIcon, ChevronLeft, ChevronRight, X } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Calendar } from '@/components/ui/calendar';
import { Button } from '@/components/ui/button';

const MONTHS = [
  'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
  'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
];

const FULL_MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

/**
 * Interactive Calendar filter supporting full Day Calendar selection,
 * Month grid selection (YYYY-MM), and Year-wide filtering (YYYY / all)
 * without hardcoded year dropdown lists.
 */
export default function PayrollPeriodCalendar({
  period,
  year = 'all',
  onPeriodChange,
  onYearChange,
  allowAll = true,
  className = '',
  testId = 'payroll-calendar-filter',
}) {
  const now = new Date();
  const initialYear = period
    ? Number(period.slice(0, 4))
    : year && year !== 'all'
      ? Number(year)
      : now.getFullYear();

  const [open, setOpen] = useState(false);
  const [viewMode, setViewMode] = useState('calendar'); // 'calendar' | 'months'
  const [browseYear, setBrowseYear] = useState(initialYear || now.getFullYear());
  const [calendarMonth, setCalendarMonth] = useState(() => {
    if (period && /^\d{4}-\d{2}$/.test(period)) {
      const [y, m] = period.split('-').map(Number);
      return new Date(y, m - 1, 1);
    }
    if (year && year !== 'all') {
      return new Date(Number(year), now.getMonth(), 1);
    }
    return new Date(now.getFullYear(), now.getMonth(), 1);
  });

  const selectedDate = useMemo(() => {
    if (!period || !/^\d{4}-\d{2}$/.test(period)) return undefined;
    const [y, m] = period.split('-').map(Number);
    return new Date(y, m - 1, 1);
  }, [period]);

  const label = useMemo(() => {
    if (period && /^\d{4}-\d{2}$/.test(period)) {
      const [y, m] = period.split('-').map(Number);
      return `${FULL_MONTHS[m - 1] || m} ${y}`;
    }
    if (year && year !== 'all') return `Year ${year}`;
    return 'All Months (Calendar)';
  }, [period, year]);

  const selectMonth = (y, mIdx) => {
    const nextPeriod = `${y}-${String(mIdx + 1).padStart(2, '0')}`;
    onPeriodChange(nextPeriod);
    if (onYearChange) onYearChange('all');
    setCalendarMonth(new Date(y, mIdx, 1));
    setOpen(false);
  };

  const selectWholeYear = (y) => {
    onPeriodChange('');
    if (onYearChange) onYearChange(String(y));
    setCalendarMonth(new Date(y, calendarMonth.getMonth(), 1));
    setOpen(false);
  };

  const clearSelection = () => {
    onPeriodChange('');
    if (onYearChange) onYearChange('all');
    setOpen(false);
  };

  const handleDaySelect = (day) => {
    if (!day) return;
    selectMonth(day.getFullYear(), day.getMonth());
  };

  const hasFilter = Boolean(period) || (year && year !== 'all');

  return (
    <Popover
      open={open}
      onOpenChange={(nextOpen) => {
        setOpen(nextOpen);
        if (nextOpen) {
          const y = period ? Number(period.slice(0, 4)) : year !== 'all' ? Number(year) : now.getFullYear();
          setBrowseYear(y);
          if (period && /^\d{4}-\d{2}$/.test(period)) {
            setCalendarMonth(new Date(Number(period.slice(0, 4)), Number(period.slice(5, 7)) - 1, 1));
          }
        }
      }}
    >
      <div className={`inline-flex items-center gap-1 ${className}`}>
        <PopoverTrigger asChild>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className={`h-8 text-xs justify-start font-medium gap-1.5 ${hasFilter ? 'border-leamss-teal-500 bg-teal-50/70 text-leamss-teal-800' : 'text-slate-700'}`}
            data-testid={testId}
          >
            <CalendarIcon className="h-3.5 w-3.5 text-leamss-teal-700" />
            <span>{label}</span>
          </Button>
        </PopoverTrigger>
        {allowAll && hasFilter && (
          <button
            type="button"
            onClick={clearSelection}
            title="Clear calendar filter"
            className="p-1 rounded hover:bg-slate-100 text-slate-400 hover:text-slate-700"
            data-testid={`${testId}-clear`}
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      <PopoverContent className="w-auto p-0" align="start">
        <div className="p-2.5 border-b border-slate-100 flex items-center justify-between gap-2 bg-slate-50/70">
          <div className="inline-flex rounded-md border border-slate-200 bg-white p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setViewMode('calendar')}
              className={`px-2.5 py-1 rounded font-semibold ${viewMode === 'calendar' ? 'bg-leamss-teal-700 text-white' : 'text-slate-600 hover:text-slate-900'}`}
            >
              Calendar
            </button>
            <button
              type="button"
              onClick={() => setViewMode('months')}
              className={`px-2.5 py-1 rounded font-semibold ${viewMode === 'months' ? 'bg-leamss-teal-700 text-white' : 'text-slate-600 hover:text-slate-900'}`}
            >
              Month / Year
            </button>
          </div>
          {onYearChange && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={() => selectWholeYear(calendarMonth.getFullYear())}
              className="h-7 px-2 text-[11px] text-leamss-teal-700 hover:bg-teal-50"
            >
              Full {calendarMonth.getFullYear()}
            </Button>
          )}
        </div>

        {viewMode === 'calendar' ? (
          <div>
            <Calendar
              mode="single"
              selected={selectedDate}
              month={calendarMonth}
              onMonthChange={(m) => {
                setCalendarMonth(m);
                setBrowseYear(m.getFullYear());
              }}
              onSelect={handleDaySelect}
              initialFocus
            />
            <div className="px-3 pb-2.5 pt-1 border-t border-slate-100 flex items-center justify-between gap-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => selectMonth(calendarMonth.getFullYear(), calendarMonth.getMonth())}
                className="h-7 text-[11px] border-teal-200 text-teal-800 hover:bg-teal-50"
              >
                Use {MONTHS[calendarMonth.getMonth()]} {calendarMonth.getFullYear()}
              </Button>
              {allowAll && (
                <Button type="button" size="sm" variant="ghost" onClick={clearSelection} className="h-7 text-[11px] text-slate-600">
                  All Months
                </Button>
              )}
            </div>
          </div>
        ) : (
          <div className="p-3 w-64 space-y-2.5">
            <div className="flex items-center justify-between">
              <Button type="button" size="sm" variant="outline" className="h-7 w-7 p-0" onClick={() => setBrowseYear(y => y - 1)}>
                <ChevronLeft className="h-4 w-4" />
              </Button>
              <span className="text-sm font-bold text-slate-900">{browseYear}</span>
              <Button type="button" size="sm" variant="outline" className="h-7 w-7 p-0" onClick={() => setBrowseYear(y => y + 1)}>
                <ChevronRight className="h-4 w-4" />
              </Button>
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              {MONTHS.map((m, idx) => {
                const key = `${browseYear}-${String(idx + 1).padStart(2, '0')}`;
                const active = period === key;
                return (
                  <Button
                    key={m}
                    type="button"
                    size="sm"
                    variant={active ? 'default' : 'outline'}
                    onClick={() => selectMonth(browseYear, idx)}
                    className={`h-8 text-xs ${active ? 'bg-leamss-teal-700 hover:bg-leamss-teal-800 text-white' : ''}`}
                  >
                    {m}
                  </Button>
                );
              })}
            </div>
            <div className="pt-1 border-t border-slate-100 flex items-center justify-between gap-2">
              <Button type="button" size="sm" variant="ghost" onClick={() => selectMonth(now.getFullYear(), now.getMonth())} className="h-7 text-[11px] text-leamss-teal-700">
                This Month
              </Button>
              {allowAll && (
                <Button type="button" size="sm" variant="ghost" onClick={clearSelection} className="h-7 text-[11px] text-slate-600">
                  All Months
                </Button>
              )}
            </div>
          </div>
        )}
      </PopoverContent>
    </Popover>
  );
}
