"""Attendance Excel Export Builder (.xlsx) & Period Range Helpers."""
from datetime import date, datetime, timedelta
from io import BytesIO
import re
from typing import Any, Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


def resolve_export_period(
    period_type: str = "monthly",
    today: Optional[date] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
    quarter: Optional[str] = None,
    week_start: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Resolve start/end ISO date bounds and human label for weekly/monthly/quarterly/yearly/custom exports."""
    ref = today or date.today()
    p = (period_type or "monthly").strip().lower()
    yr = int(year or ref.year)

    if p == "weekly":
        if week_start:
            anchor = datetime.strptime(week_start.strip()[:10], "%Y-%m-%d").date()
            mon = anchor - timedelta(days=anchor.weekday())
        else:
            mon = ref - timedelta(days=ref.weekday())
        sun = mon + timedelta(days=6)
        return {
            "period_type": "weekly",
            "start_date": mon.isoformat(),
            "end_date": sun.isoformat(),
            "label": f"Weekly ({mon.strftime('%d %b %Y')} - {sun.strftime('%d %b %Y')})",
            "slug": f"weekly_{mon.isoformat()}_{sun.isoformat()}",
        }

    if p == "monthly":
        m = max(1, min(12, int(month or ref.month)))
        first_dt = date(yr, m, 1)
        next_m = (first_dt.replace(day=28) + timedelta(days=4)).replace(day=1)
        last_dt = next_m - timedelta(days=1)
        return {
            "period_type": "monthly",
            "start_date": first_dt.isoformat(),
            "end_date": last_dt.isoformat(),
            "label": f"Monthly ({first_dt.strftime('%B %Y')})",
            "slug": f"monthly_{yr}_{m:02d}",
        }

    if p == "quarterly":
        if quarter is not None and str(quarter).strip():
            q_raw = str(quarter).strip().upper().replace("Q", "")
            q_num = max(1, min(4, int(q_raw)))
        else:
            q_num = ((ref.month - 1) // 3) + 1
        start_month = (q_num - 1) * 3 + 1
        end_month = start_month + 2
        first_dt = date(yr, start_month, 1)
        end_first = date(yr, end_month, 1)
        last_dt = (end_first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return {
            "period_type": "quarterly",
            "start_date": first_dt.isoformat(),
            "end_date": last_dt.isoformat(),
            "label": f"Quarterly (Q{q_num} {yr}: {first_dt.strftime('%b')} - {last_dt.strftime('%b %Y')})",
            "slug": f"quarterly_Q{q_num}_{yr}",
        }

    if p == "yearly":
        first_dt = date(yr, 1, 1)
        last_dt = date(yr, 12, 31)
        return {
            "period_type": "yearly",
            "start_date": first_dt.isoformat(),
            "end_date": last_dt.isoformat(),
            "label": f"Yearly ({yr})",
            "slug": f"yearly_{yr}",
        }

    # custom
    s_raw = (start_date or ref.replace(day=1).isoformat()).strip()[:10]
    e_raw = (end_date or ref.isoformat()).strip()[:10]
    s_dt = datetime.strptime(s_raw, "%Y-%m-%d").date()
    e_dt = datetime.strptime(e_raw, "%Y-%m-%d").date()
    if s_dt > e_dt:
        s_dt, e_dt = e_dt, s_dt
    return {
        "period_type": "custom",
        "start_date": s_dt.isoformat(),
        "end_date": e_dt.isoformat(),
        "label": f"Custom ({s_dt.strftime('%d %b %Y')} - {e_dt.strftime('%d %b %Y')})",
        "slug": f"custom_{s_dt.isoformat()}_{e_dt.isoformat()}",
    }


def _fmt_hours(minutes: Optional[int]) -> str:
    if minutes is None:
        return "0h 0m"
    m = max(0, int(minutes))
    return f"{m // 60}h {m % 60}m"


def _fmt_mid_shift_trail(pings: Optional[List[dict]]) -> str:
    if not pings:
        return "—"
    parts = []
    for p in pings:
        t = p.get("readable_time") or (str(p.get("captured_at") or "")[11:16])
        loc = p.get("location_label") or (
            f"{p['latitude']:.4f},{p['longitude']:.4f}"
            if p.get("latitude") is not None and p.get("longitude") is not None
            else "Location"
        )
        dist = p.get("distance_label")
        tag = f" [{dist}]" if dist else ""
        parts.append(f"{t}: {loc}{tag}")
    return " | ".join(parts)


def _sanitize_sheet_name(raw_name: str, used_names: set) -> str:
    cleaned = re.sub(r"[:\\/?*\[\]]", " ", str(raw_name or "Department")).strip() or "Department"
    base = cleaned[:28]
    candidate = cleaned[:31]
    idx = 2
    while candidate.lower() in used_names:
        suffix = f" ({idx})"
        candidate = f"{base[:31 - len(suffix)]}{suffix}"
        idx += 1
    used_names.add(candidate.lower())
    return candidate


def _style_sheet_table(
    ws,
    title: str,
    subtitle: str,
    headers: List[str],
    rows: List[List[Any]],
    header_fill_hex: str = "0F766E",
):
    thin_side = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    title_font = Font(name="Calibri", size=13, bold=True, color="0F172A")
    sub_font = Font(name="Calibri", size=10, italic=True, color="475569")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    hdr_fill = PatternFill("solid", fgColor=header_fill_hex)
    alt_fill = PatternFill("solid", fgColor="F8FAFC")
    body_font = Font(name="Calibri", size=10, color="1E293B")

    ws["A1"] = title
    ws["A1"].font = title_font
    ws["A2"] = subtitle
    ws["A2"].font = sub_font

    hdr_row = 4
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=hdr_row, column=col_idx, value=h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[hdr_row].height = 24

    for r_offset, row_vals in enumerate(rows, start=1):
        r_idx = hdr_row + r_offset
        is_alt = (r_offset % 2 == 0)
        for c_idx, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = body_font
            cell.border = border
            if is_alt:
                cell.fill = alt_fill
            cell.alignment = Alignment(vertical="top", wrap_text=True)

    # Auto-size columns reasonably
    for c_idx, h in enumerate(headers, start=1):
        max_len = len(str(h))
        for r_vals in rows[:200]:
            if c_idx - 1 < len(r_vals) and r_vals[c_idx - 1] is not None:
                val_str = str(r_vals[c_idx - 1])
                first_line = val_str.split("\n")[0]
                max_len = max(max_len, min(len(first_line), 44))
        ws.column_dimensions[get_column_letter(c_idx)].width = max(12, min(46, max_len + 4))

    ws.freeze_panes = f"A{hdr_row + 1}"


DAILY_LOG_HEADERS = [
    "Date",
    "Employee ID",
    "Employee Name",
    "Department",
    "Designation",
    "Manager",
    "Work Mode",
    "Status",
    "Shift",
    "Punch In",
    "Punch In Location",
    "Punch In Office Distance",
    "Punch In Maps URL",
    "Mid-Shift Checkpoints",
    "Mid-Shift Location Trail",
    "Punch Out",
    "Punch Out Location",
    "Punch Out Office Distance",
    "Punch Out Maps URL",
    "Net Work Duration",
    "Net Work (Hrs)",
    "Overtime",
    "Late (Mins)",
    "Punch In IP",
    "Punch Out IP",
    "Auto Punch-Out / Calc Rule",
    "Regularization Audit",
]


def _fmt_calc_audit_cell(rec: dict) -> str:
    if rec.get("auto_punched_out"):
        rule = rec.get("calculated_time_rule") or "capped_at_shift_end"
        calc_at = (rec.get("calculated_until_at") or "")[11:16]
        return f"Auto 11:00 PM ({rule}{f' @ {calc_at}' if calc_at else ''})"
    if rec.get("original_auto_punched_out") and rec.get("punch_out_regularized"):
        orig_out = (rec.get("original_punch_out_at") or "")[11:16] or "23:00"
        return f"Real Out Regularized (Orig Auto {orig_out})"
    if rec.get("punch_out_regularized") or rec.get("punch_in_regularized"):
        return rec.get("calculated_time_rule") or "regularized"
    return "Standard"


def _fmt_reg_audit_cell(rec: dict) -> str:
    parts = []
    if rec.get("punch_in_regularized"):
        orig_in = (rec.get("original_punch_in_at") or "")[11:16] or "missing"
        parts.append(f"In Regularized (Orig: {orig_in})")
    if rec.get("punch_out_regularized"):
        orig_out = (rec.get("original_punch_out_at") or "")[11:16] or "missing"
        parts.append(f"Out Regularized (Orig: {orig_out})")
    if rec.get("regularized_by_name"):
        parts.append(f"By: {rec.get('regularized_by_name')}")
    if rec.get("regularization_reason"):
        parts.append(f"Reason: {rec.get('regularization_reason')}")
    return " | ".join(parts) if parts else "—"


def _log_to_excel_row(rec: dict) -> List[Any]:
    tot_mins = rec.get("total_minutes")
    ot_mins = int(rec.get("overtime_minutes") or 0)
    pings = rec.get("mid_shift_locations") or []
    return [
        rec.get("date") or "",
        rec.get("employee_id") or "—",
        rec.get("employee_name") or "Employee",
        rec.get("department") or "General",
        rec.get("designation") or "—",
        rec.get("manager_name") or "—",
        (rec.get("work_mode") or "office").upper(),
        (rec.get("status") or "present").replace("_", " ").title(),
        f"{rec.get('shift_name') or 'Standard'} ({rec.get('shift_start') or '10:00'}-{rec.get('shift_end') or '19:00'})",
        rec.get("punch_in_time") or "—",
        rec.get("punch_in_location") or "—",
        rec.get("punch_in_distance_label") or ("At Office" if rec.get("punch_in_is_at_office") else "—"),
        rec.get("punch_in_maps_url") or "",
        len(pings),
        _fmt_mid_shift_trail(pings),
        rec.get("punch_out_time") or ("In Progress" if rec.get("punch_in_at") and not rec.get("punch_out_at") else "—"),
        rec.get("punch_out_location") or "—",
        rec.get("punch_out_distance_label") or ("At Office" if rec.get("punch_out_is_at_office") else "—"),
        rec.get("punch_out_maps_url") or "",
        rec.get("work_hours_str") or (_fmt_hours(tot_mins) if tot_mins is not None else "—"),
        round((tot_mins or 0) / 60.0, 2) if tot_mins is not None else 0.0,
        _fmt_hours(ot_mins) if ot_mins > 0 else "0h 0m",
        int(rec.get("late_by_minutes") or 0),
        rec.get("punch_in_ip") or "—",
        rec.get("punch_out_ip") or "—",
        _fmt_calc_audit_cell(rec),
        _fmt_reg_audit_cell(rec),
    ]


def build_attendance_excel_bytes(
    *,
    period_info: Dict[str, Any],
    department_filter: str,
    dept_summaries: List[Dict[str, Any]],
    employee_summaries: List[Dict[str, Any]],
    daily_records: List[Dict[str, Any]],
) -> bytes:
    """Build a styled multi-sheet Excel (.xlsx) workbook for attendance & locations."""
    wb = Workbook()
    used_names = set()
    subtitle = (
        f"Scope: {'All Departments' if department_filter == 'all' else department_filter.title()} | "
        f"Period: {period_info['label']} ({period_info['start_date']} to {period_info['end_date']})"
    )

    # Sheet 1: Department Summary
    ws_dept = wb.active
    ws_dept.title = "Department Summary"
    used_names.add("department summary")
    dept_headers = [
        "Department",
        "Active Employees",
        "Total Attendance Logs",
        "Present / Completed Days",
        "Late Arrivals",
        "WFH Logs",
        "Short Hours",
        "Missed Out / In Progress",
        "Total Worked Hours",
        "Avg Worked Hours / Log",
        "Total Overtime Hours",
        "Mid-Shift Location Pings",
    ]
    dept_rows = [
        [
            d["department"],
            d["headcount"],
            d["total_logs"],
            d["completed_days"],
            d["late_days"],
            d["wfh_days"],
            d["short_hours_days"],
            d["open_or_missed_days"],
            round(d["total_minutes"] / 60.0, 2),
            round((d["total_minutes"] / 60.0) / max(1, d["total_logs"]), 2) if d["total_logs"] else 0.0,
            round(d["overtime_minutes"] / 60.0, 2),
            d["mid_shift_pings"],
        ]
        for d in dept_summaries
    ]
    _style_sheet_table(
        ws_dept,
        "LEAMSS Attendance — Department Summary",
        subtitle,
        dept_headers,
        dept_rows,
        header_fill_hex="0F766E",
    )

    # Sheet 2: Employee Summary
    ws_emp = wb.create_sheet("Employee Summary")
    used_names.add("employee summary")
    emp_headers = [
        "Employee ID",
        "Employee Name",
        "Department",
        "Designation",
        "Manager",
        "Days Logged",
        "Late Days",
        "WFH Days",
        "Short Hours Days",
        "In Progress / Incomplete",
        "Total Worked (Readable)",
        "Total Worked (Hrs)",
        "Avg Hours / Logged Day",
        "Total Overtime (Hrs)",
        "Mid-Shift Location Pings",
    ]
    emp_rows = [
        [
            e["employee_id"],
            e["name"],
            e["department"],
            e["designation"],
            e["manager_name"],
            e["days_logged"],
            e["late_days"],
            e["wfh_days"],
            e["short_hours_days"],
            e["incomplete_days"],
            _fmt_hours(e["total_minutes"]),
            round(e["total_minutes"] / 60.0, 2),
            round((e["total_minutes"] / 60.0) / max(1, e["days_logged"]), 2) if e["days_logged"] else 0.0,
            round(e["overtime_minutes"] / 60.0, 2),
            e["mid_shift_pings"],
        ]
        for e in employee_summaries
    ]
    _style_sheet_table(
        ws_emp,
        "LEAMSS Attendance — Employee Summary",
        subtitle,
        emp_headers,
        emp_rows,
        header_fill_hex="1D4ED8",
    )

    # Sheet 3: Daily Punch & Location Logs
    ws_logs = wb.create_sheet("Daily Punch & Location Logs")
    used_names.add("daily punch & location logs")
    daily_rows = [_log_to_excel_row(rec) for rec in daily_records]
    _style_sheet_table(
        ws_logs,
        "LEAMSS Attendance — Daily Punch-In, Mid-Shift & Punch-Out Location Logs",
        subtitle,
        DAILY_LOG_HEADERS,
        daily_rows,
        header_fill_hex="334155",
    )

    # Sheet 4+: Individual Department sheets when "all" is selected (up to 15 depts)
    if department_filter == "all" and len(dept_summaries) > 1:
        records_by_dept: Dict[str, List[Dict[str, Any]]] = {}
        for rec in daily_records:
            d_key = rec.get("department") or "General"
            records_by_dept.setdefault(d_key, []).append(rec)
        for d_sum in dept_summaries[:15]:
            d_label = d_sum["department"]
            d_recs = records_by_dept.get(d_label, [])
            if not d_recs:
                continue
            sheet_title = _sanitize_sheet_name(f"Dept - {d_label}", used_names)
            ws_d = wb.create_sheet(sheet_title)
            _style_sheet_table(
                ws_d,
                f"LEAMSS Attendance — {d_label} Department",
                f"Period: {period_info['label']} ({period_info['start_date']} to {period_info['end_date']})",
                DAILY_LOG_HEADERS,
                [_log_to_excel_row(r) for r in d_recs],
                header_fill_hex="0369A1",
            )

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()
