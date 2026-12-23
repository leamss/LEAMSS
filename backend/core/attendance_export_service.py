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


def _fmt_12h_time(hhmm: Optional[str]) -> str:
    if not hhmm:
        return "—"
    s = str(hhmm).strip()
    if len(s) >= 5 and ":" in s[:5]:
        try:
            hh, mm = map(int, s[:5].split(":"))
            ampm = "AM" if hh < 12 else "PM"
            h12 = hh % 12 or 12
            return f"{h12:02d}:{mm:02d} {ampm}"
        except Exception:
            pass
    return s


def _style_sheet_table(
    ws,
    title: str,
    subtitle: str,
    headers: List[str],
    rows: List[List[Any]],
    header_fill_hex: str = "0F766E",
    total_row: Optional[List[Any]] = None,
    center_cols: Optional[set] = None,
):
    thin_side = Side(border_style="thin", color="CBD5E1")
    med_side = Side(border_style="medium", color=header_fill_hex)
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    tot_border = Border(left=thin_side, right=thin_side, top=med_side, bottom=med_side)
    title_fill = PatternFill("solid", fgColor=header_fill_hex)
    title_font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    sub_fill = PatternFill("solid", fgColor="F1F5F9")
    sub_font = Font(name="Calibri", size=10, italic=True, color="334155")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    hdr_fill = PatternFill("solid", fgColor="1E293B")
    alt_fill = PatternFill("solid", fgColor="F8FAFC")
    tot_fill = PatternFill("solid", fgColor="DCFCE7")
    tot_font = Font(name="Calibri", size=10, bold=True, color="14532D")
    body_font = Font(name="Calibri", size=10, color="1E293B")

    num_cols = len(headers)
    ws.views.sheetView[0].showGridLines = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    for c_i in range(1, num_cols + 1):
        c1 = ws.cell(row=1, column=c_i, value=title if c_i == 1 else None)
        c1.fill = title_fill
        c1.font = title_font
        c1.alignment = Alignment(vertical="center")
        c2 = ws.cell(row=2, column=c_i, value=subtitle if c_i == 1 else None)
        c2.fill = sub_fill
        c2.font = sub_font
        c2.alignment = Alignment(vertical="center")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 20
    ws.row_dimensions[3].height = 8

    hdr_row = 4
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=hdr_row, column=col_idx, value=h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[hdr_row].height = 26

    centered = center_cols or set()
    for r_offset, row_vals in enumerate(rows, start=1):
        r_idx = hdr_row + r_offset
        is_alt = (r_offset % 2 == 0)
        for c_idx, val in enumerate(row_vals, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = body_font
            cell.border = border
            if is_alt:
                cell.fill = alt_fill
            horiz = "center" if c_idx in centered else "left"
            cell.alignment = Alignment(horizontal=horiz, vertical="center", wrap_text=True)
        ws.row_dimensions[r_idx].height = 21

    last_data_row = hdr_row + len(rows)
    if rows:
        ws.auto_filter.ref = f"A{hdr_row}:{get_column_letter(num_cols)}{last_data_row}"

    if total_row:
        tot_idx = last_data_row + 1
        for c_idx, val in enumerate(total_row, start=1):
            cell = ws.cell(row=tot_idx, column=c_idx, value=val)
            cell.font = tot_font
            cell.fill = tot_fill
            cell.border = tot_border
            horiz = "center" if c_idx in centered else "left"
            cell.alignment = Alignment(horizontal=horiz, vertical="center")
        ws.row_dimensions[tot_idx].height = 23

    # Auto-size columns cleanly
    for c_idx, h in enumerate(headers, start=1):
        max_len = len(str(h))
        for r_vals in (rows[:250] + ([total_row] if total_row else [])):
            if c_idx - 1 < len(r_vals) and r_vals[c_idx - 1] is not None:
                val_str = str(r_vals[c_idx - 1])
                first_line = val_str.split("\n")[0]
                max_len = max(max_len, min(len(first_line), 44))
        ws.column_dimensions[get_column_letter(c_idx)].width = max(13, min(46, max_len + 4))

    ws.freeze_panes = f"A{hdr_row + 1}"


def _write_employee_segregated_sheet(
    ws,
    title: str,
    subtitle: str,
    headers: List[str],
    records: List[Dict[str, Any]],
    header_fill_hex: str = "334155",
):
    """Write Daily Punch & Location Logs segregated into clean employee-by-employee blocks with subtotals."""
    thin_side = Side(border_style="thin", color="CBD5E1")
    med_teal = Side(border_style="medium", color="0F766E")
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    banner_border = Border(left=thin_side, right=thin_side, top=med_teal, bottom=thin_side)
    subtot_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=med_teal)

    title_fill = PatternFill("solid", fgColor=header_fill_hex)
    title_font = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    sub_fill = PatternFill("solid", fgColor="F1F5F9")
    sub_font = Font(name="Calibri", size=10, italic=True, color="334155")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    hdr_fill = PatternFill("solid", fgColor="1E293B")
    alt_fill = PatternFill("solid", fgColor="F8FAFC")
    banner_fill = PatternFill("solid", fgColor="E0F2FE")
    banner_font = Font(name="Calibri", size=11, bold=True, color="0C4A6E")
    subtot_fill = PatternFill("solid", fgColor="DCFCE7")
    subtot_font = Font(name="Calibri", size=10, bold=True, color="14532D")
    body_font = Font(name="Calibri", size=10, color="1E293B")

    amber_fill = PatternFill("solid", fgColor="FEF3C7")
    amber_font = Font(name="Calibri", size=10, bold=True, color="92400E")
    sky_fill = PatternFill("solid", fgColor="E0F2FE")
    sky_font = Font(name="Calibri", size=10, bold=True, color="075985")
    rose_fill = PatternFill("solid", fgColor="FFE4E6")
    rose_font = Font(name="Calibri", size=10, bold=True, color="9F1239")

    num_cols = len(headers)
    ws.views.sheetView[0].showGridLines = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    for c_i in range(1, num_cols + 1):
        c1 = ws.cell(row=1, column=c_i, value=title if c_i == 1 else None)
        c1.fill = title_fill
        c1.font = title_font
        c1.alignment = Alignment(vertical="center")
        c2 = ws.cell(row=2, column=c_i, value=f"{subtitle}  |  Segregated Employee-Wise (chronological dates + subtotal per employee)" if c_i == 1 else None)
        c2.fill = sub_fill
        c2.font = sub_font
        c2.alignment = Alignment(vertical="center")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 20
    ws.row_dimensions[3].height = 8

    hdr_row = 4
    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=hdr_row, column=col_idx, value=h)
        cell.font = hdr_font
        cell.fill = hdr_fill
        cell.border = border
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[hdr_row].height = 26

    # Group strictly employee-wise: (Department, Employee Name, Employee ID)
    grouped: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = {}
    for rec in records:
        dept = str(rec.get("department") or "General").strip()
        ename = str(rec.get("employee_name") or "Employee").strip()
        eid = str(rec.get("employee_id") or "—").strip()
        key = (dept.lower(), ename.lower(), eid.lower())
        grouped.setdefault(key, []).append(rec)

    center_log_cols = {1, 2, 7, 8, 10, 14, 16, 20, 21, 22, 23, 24, 25}
    cur_row = hdr_row + 1
    col_widths = [len(str(h)) for h in headers]

    for _g_key in sorted(grouped.keys()):
        emp_recs = sorted(
            grouped[_g_key],
            key=lambda r: (str(r.get("date") or ""), str(r.get("punch_in_at") or "")),
        )
        first = emp_recs[0]
        emp_name = first.get("employee_name") or "Employee"
        emp_id = first.get("employee_id") or "—"
        emp_dept = first.get("department") or "General"
        emp_desig = first.get("designation") or "—"
        emp_mgr = first.get("manager_name") or "—"

        tot_mins = sum(int(r.get("total_minutes") or 0) for r in emp_recs)
        ot_mins = sum(int(r.get("overtime_minutes") or 0) for r in emp_recs)
        late_days = sum(1 for r in emp_recs if r.get("late_by_minutes") and int(r.get("late_by_minutes") or 0) > 0)
        late_mins_sum = sum(int(r.get("late_by_minutes") or 0) for r in emp_recs)
        completed_days = sum(1 for r in emp_recs if r.get("punch_out_at"))
        auto_out_days = sum(1 for r in emp_recs if r.get("auto_punched_out") or r.get("original_auto_punched_out"))
        reg_days = sum(1 for r in emp_recs if r.get("punch_in_regularized") or r.get("punch_out_regularized"))
        total_pings = sum(len(r.get("mid_shift_locations") or []) for r in emp_recs)

        # 1. Employee Section Banner Row (keep Col 3 = None so exact Employee Name filters only match daily rows)
        banner_text = (
            f"EMPLOYEE: {emp_name} ({emp_id})  |  Dept: {emp_dept}  |  Role: {emp_desig}  |  "
            f"Manager: {emp_mgr}  |  Days Logged: {len(emp_recs)}  |  Worked: {_fmt_hours(tot_mins)} "
            f"({round(tot_mins / 60.0, 2)} hrs)  |  Late Days: {late_days}"
            f"{f'  |  Auto-Out: {auto_out_days}' if auto_out_days else ''}"
            f"{f'  |  Regularized: {reg_days}' if reg_days else ''}"
        )
        for c_idx in range(1, num_cols + 1):
            c = ws.cell(row=cur_row, column=c_idx, value=banner_text if c_idx == 1 else None)
            c.fill = banner_fill
            c.font = banner_font
            c.border = banner_border
            c.alignment = Alignment(vertical="center")
        ws.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=num_cols)
        ws.row_dimensions[cur_row].height = 24
        cur_row += 1

        # 2. Employee Daily Rows (chronological + visual status highlights)
        for r_offset, rec in enumerate(emp_recs, start=1):
            row_vals = _log_to_excel_row(rec)
            is_alt = (r_offset % 2 == 0)
            is_auto_out = bool(rec.get("auto_punched_out"))
            is_reg = bool(rec.get("punch_in_regularized") or rec.get("punch_out_regularized"))
            is_late = int(rec.get("late_by_minutes") or 0) > 0
            is_short = bool(rec.get("short_hours"))

            for c_idx, val in enumerate(row_vals, start=1):
                c = ws.cell(row=cur_row, column=c_idx, value=val)
                c.font = body_font
                c.border = border
                if is_alt:
                    c.fill = alt_fill

                # Status & Audit visual badges
                if is_auto_out and c_idx in (16, 26):
                    c.fill = amber_fill
                    c.font = amber_font
                elif is_reg and c_idx in (26, 27):
                    c.fill = sky_fill
                    c.font = sky_font
                elif is_late and c_idx == 23:
                    c.fill = amber_fill
                    c.font = amber_font
                elif is_short and c_idx in (8, 20):
                    c.fill = rose_fill
                    c.font = rose_font

                horiz = "center" if c_idx in center_log_cols else "left"
                c.alignment = Alignment(horizontal=horiz, vertical="center", wrap_text=True)
                if val is not None:
                    first_line = str(val).split("\n")[0]
                    col_widths[c_idx - 1] = max(col_widths[c_idx - 1], min(len(first_line), 44))

            pings_count = len(rec.get("mid_shift_locations") or [])
            ws.row_dimensions[cur_row].height = max(22, min(68, 18 + (pings_count * 8 if pings_count > 1 else 0)))
            cur_row += 1

        # 3. Employee Subtotal Row (keep Col 3 = None so exact Employee Name filters only match daily rows)
        subtot_vals = [None] * num_cols
        subtot_vals[0] = "Employee Subtotal"
        subtot_vals[1] = emp_id
        subtot_vals[3] = f"{emp_name} ({emp_dept})"
        subtot_vals[7] = f"{len(emp_recs)}d ({completed_days} complete, {late_days} late)"
        subtot_vals[13] = total_pings
        subtot_vals[19] = _fmt_hours(tot_mins)
        subtot_vals[20] = round(tot_mins / 60.0, 2)
        subtot_vals[21] = _fmt_hours(ot_mins) if ot_mins > 0 else "0h 0m"
        subtot_vals[22] = late_mins_sum
        if num_cols >= 26:
            subtot_vals[25] = f"Auto-Out: {auto_out_days}d | Regularized: {reg_days}d"

        for c_idx, val in enumerate(subtot_vals, start=1):
            c = ws.cell(row=cur_row, column=c_idx, value=val)
            c.fill = subtot_fill
            c.font = subtot_font
            c.border = subtot_border
            horiz = "center" if c_idx in center_log_cols else "left"
            c.alignment = Alignment(horizontal=horiz, vertical="center")
        ws.row_dimensions[cur_row].height = 22
        cur_row += 1

        # 4. Blank Spacer Row between employees
        ws.row_dimensions[cur_row].height = 10
        cur_row += 1

    for c_idx, w in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(c_idx)].width = max(13, min(46, w + 4))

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
    pin_time = _fmt_12h_time(rec.get("punch_in_time"))
    pout_raw = rec.get("punch_out_time")
    pout_time = _fmt_12h_time(pout_raw) if pout_raw else ("In Progress" if rec.get("punch_in_at") and not rec.get("punch_out_at") else "—")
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
        pin_time,
        rec.get("punch_in_location") or "—",
        rec.get("punch_in_distance_label") or ("At Office" if rec.get("punch_in_is_at_office") else "—"),
        rec.get("punch_in_maps_url") or "",
        len(pings),
        _fmt_mid_shift_trail(pings),
        pout_time,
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

    # Precompute auto punch-out & regularization counts per employee from daily_records
    emp_audit_counts: Dict[str, Dict[str, int]] = {}
    for rec in daily_records:
        eid_key = str(rec.get("employee_id") or rec.get("employee_name") or "").strip().lower()
        bucket = emp_audit_counts.setdefault(eid_key, {"auto_out": 0, "regularized": 0})
        if rec.get("auto_punched_out") or rec.get("original_auto_punched_out"):
            bucket["auto_out"] += 1
        if rec.get("punch_in_regularized") or rec.get("punch_out_regularized"):
            bucket["regularized"] += 1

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
    dept_total_row = None
    if dept_summaries:
        tot_logs_all = sum(d["total_logs"] for d in dept_summaries)
        tot_mins_all = sum(d["total_minutes"] for d in dept_summaries)
        dept_total_row = [
            "TOTAL (ALL DEPARTMENTS)",
            sum(d["headcount"] for d in dept_summaries),
            tot_logs_all,
            sum(d["completed_days"] for d in dept_summaries),
            sum(d["late_days"] for d in dept_summaries),
            sum(d["wfh_days"] for d in dept_summaries),
            sum(d["short_hours_days"] for d in dept_summaries),
            sum(d["open_or_missed_days"] for d in dept_summaries),
            round(tot_mins_all / 60.0, 2),
            round((tot_mins_all / 60.0) / max(1, tot_logs_all), 2) if tot_logs_all else 0.0,
            round(sum(d["overtime_minutes"] for d in dept_summaries) / 60.0, 2),
            sum(d["mid_shift_pings"] for d in dept_summaries),
        ]
    _style_sheet_table(
        ws_dept,
        "LEAMSS Attendance — Department Summary",
        subtitle,
        dept_headers,
        dept_rows,
        header_fill_hex="0F766E",
        total_row=dept_total_row,
        center_cols={2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12},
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
        "Auto Punch-Out (11 PM)",
        "Regularized Days",
        "Total Worked (Readable)",
        "Total Worked (Hrs)",
        "Avg Hours / Logged Day",
        "Total Overtime (Hrs)",
        "Mid-Shift Location Pings",
    ]
    emp_rows = []
    tot_auto_all = 0
    tot_reg_all = 0
    for e in employee_summaries:
        eid_key = str(e.get("employee_id") or e.get("name") or "").strip().lower()
        ac = emp_audit_counts.get(eid_key, {"auto_out": 0, "regularized": 0})
        tot_auto_all += ac["auto_out"]
        tot_reg_all += ac["regularized"]
        emp_rows.append([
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
            ac["auto_out"],
            ac["regularized"],
            _fmt_hours(e["total_minutes"]),
            round(e["total_minutes"] / 60.0, 2),
            round((e["total_minutes"] / 60.0) / max(1, e["days_logged"]), 2) if e["days_logged"] else 0.0,
            round(e["overtime_minutes"] / 60.0, 2),
            e["mid_shift_pings"],
        ])
    emp_total_row = None
    if employee_summaries:
        emp_days_sum = sum(e["days_logged"] for e in employee_summaries)
        emp_mins_sum = sum(e["total_minutes"] for e in employee_summaries)
        emp_total_row = [
            "TOTAL",
            f"{len(employee_summaries)} Employees",
            "—",
            "—",
            "—",
            emp_days_sum,
            sum(e["late_days"] for e in employee_summaries),
            sum(e["wfh_days"] for e in employee_summaries),
            sum(e["short_hours_days"] for e in employee_summaries),
            sum(e["incomplete_days"] for e in employee_summaries),
            tot_auto_all,
            tot_reg_all,
            _fmt_hours(emp_mins_sum),
            round(emp_mins_sum / 60.0, 2),
            round((emp_mins_sum / 60.0) / max(1, emp_days_sum), 2) if emp_days_sum else 0.0,
            round(sum(e["overtime_minutes"] for e in employee_summaries) / 60.0, 2),
            sum(e["mid_shift_pings"] for e in employee_summaries),
        ]
    _style_sheet_table(
        ws_emp,
        "LEAMSS Attendance — Employee Summary",
        subtitle,
        emp_headers,
        emp_rows,
        header_fill_hex="1D4ED8",
        total_row=emp_total_row,
        center_cols={1, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17},
    )

    # Sheet 3: Daily Punch & Location Logs (Segregated Employee-Wise)
    ws_logs = wb.create_sheet("Daily Punch & Location Logs")
    used_names.add("daily punch & location logs")
    _write_employee_segregated_sheet(
        ws_logs,
        "LEAMSS Attendance — Employee-Wise Daily Punch-In, Live & Punch-Out Logs",
        subtitle,
        DAILY_LOG_HEADERS,
        daily_records,
        header_fill_hex="334155",
    )

    # Sheet 4+: Individual Department sheets when "all" is selected (up to 15 depts), also segregated employee-wise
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
            _write_employee_segregated_sheet(
                ws_d,
                f"LEAMSS Attendance — {d_label} Department (Employee-Wise)",
                f"Period: {period_info['label']} ({period_info['start_date']} to {period_info['end_date']})",
                DAILY_LOG_HEADERS,
                d_recs,
                header_fill_hex="0369A1",
            )

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()
