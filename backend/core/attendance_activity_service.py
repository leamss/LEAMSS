"""Attendance Activity Tracking & AI Efficiency Advisor Service

Provides:
- Standard activities taxonomy (desk work, meetings, breaks, discussions, client calls, training)
- Activity switching and timeline calculation
- Detailed audit logging with exact IST timestamps, durations, and IP addresses
- AI Efficiency Advisor using Perplexity AI with smart heuristic fallbacks
"""
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple, Union

from core.attendance_logic import now_ist, IST_TIMEZONE, today_ist_str
from core.perplexity_client import call_perplexity

logger = logging.getLogger(__name__)

ACTIVITIES = {
    "working": {
        "id": "working",
        "label": "Desk Work / General",
        "category": "productive",
        "color": "emerald",
        "description": "Standard work, emails, tasks, document preparation",
    },
    "meeting": {
        "id": "meeting",
        "label": "In Meeting",
        "category": "collaborative",
        "color": "blue",
        "description": "Scheduled team, department or external meetings",
    },
    "discussion": {
        "id": "discussion",
        "label": "Discussion / Collab",
        "category": "collaborative",
        "color": "indigo",
        "description": "Ad-hoc collaboration, peer sync, problem solving",
    },
    "client_call": {
        "id": "client_call",
        "label": "Client Call / Consultation",
        "category": "productive",
        "color": "amber",
        "description": "One-on-one client consultation, support call, intake interview",
    },
    "break": {
        "id": "break",
        "label": "Tea / Short Break",
        "category": "break",
        "color": "slate",
        "description": "Short 5-15 min refreshment break",
    },
    "long_break": {
        "id": "long_break",
        "label": "Lunch / Long Break",
        "category": "break",
        "color": "orange",
        "description": "Official lunch break or extended meal break",
    },
    "training": {
        "id": "training",
        "label": "Training / Learning",
        "category": "learning",
        "color": "cyan",
        "description": "Skill building, policy learning, process certification",
    },
    "personal_work": {
        "id": "personal_work",
        "label": "Personal Work",
        "category": "personal",
        "color": "rose",
        "description": "Personal errands or non-work time (excluded from 8h working hours; adds to required shift time)",
    },
    "other": {
        "id": "other",
        "label": "Other Work",
        "category": "other",
        "color": "purple",
        "description": "Field work, errands, or custom assignments",
    },
}


def get_activity_meta(activity_id: str) -> Dict[str, Any]:
    return ACTIVITIES.get(activity_id, {
        "id": activity_id,
        "label": activity_id.replace("_", " ").title(),
        "category": "other",
        "color": "slate",
        "description": "Custom activity",
    })


def fmt_mins_to_str(mins: int) -> str:
    if not mins or mins <= 0:
        return "0m"
    hours = mins // 60
    rem = mins % 60
    if hours > 0 and rem > 0:
        return f"{hours}h {rem}m"
    if hours > 0:
        return f"{hours}h"
    return f"{rem}m"


def compute_activity_summary(
    timeline: List[Dict[str, Any]],
    current_activity: Optional[str] = None,
    current_activity_started_at: Optional[str] = None,
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Computes exact minutes spent in each activity category including the active one."""
    if now_dt is None:
        now_dt = now_ist()

    summary = {
        "working_minutes": 0,
        "meeting_minutes": 0,
        "discussion_minutes": 0,
        "client_call_minutes": 0,
        "break_minutes": 0,
        "long_break_minutes": 0,
        "training_minutes": 0,
        "personal_work_minutes": 0,
        "other_minutes": 0,
    }

    # Sum completed intervals from timeline
    for item in timeline or []:
        act = item.get("activity")
        dur = item.get("duration_minutes", 0)
        key = f"{act}_minutes"
        if key in summary:
            summary[key] += dur
        else:
            summary["other_minutes"] += dur

    # Add active running interval if applicable
    if current_activity and current_activity != "punched_out" and current_activity_started_at:
        try:
            started = datetime.fromisoformat(current_activity_started_at)
            if started.tzinfo is None:
                started = started.replace(tzinfo=IST_TIMEZONE)
            live_mins = max(0, int((now_dt - started).total_seconds() // 60))
            key = f"{current_activity}_minutes"
            if key in summary:
                summary[key] += live_mins
            else:
                summary["other_minutes"] += live_mins
        except Exception as e:
            logger.warning(f"Error computing live activity duration: {e}")

    productive_mins = (
        summary["working_minutes"]
        + summary["meeting_minutes"]
        + summary["discussion_minutes"]
        + summary["client_call_minutes"]
        + summary["training_minutes"]
        + summary["other_minutes"]
    )
    break_mins = summary["break_minutes"] + summary["long_break_minutes"]
    personal_mins = summary["personal_work_minutes"]
    excess_break_mins = max(0, break_mins - 60)
    extra_work_required_mins = excess_break_mins + personal_mins
    total_mins = productive_mins + break_mins + personal_mins

    summary["total_productive_minutes"] = productive_mins
    summary["total_break_minutes"] = break_mins
    summary["excess_break_minutes"] = excess_break_mins
    summary["extra_work_required_minutes"] = extra_work_required_mins
    summary["total_active_minutes"] = total_mins
    summary["formatted"] = {
        "working": fmt_mins_to_str(summary["working_minutes"]),
        "meeting": fmt_mins_to_str(summary["meeting_minutes"]),
        "discussion": fmt_mins_to_str(summary["discussion_minutes"]),
        "client_call": fmt_mins_to_str(summary["client_call_minutes"]),
        "break": fmt_mins_to_str(summary["break_minutes"]),
        "long_break": fmt_mins_to_str(summary["long_break_minutes"]),
        "training": fmt_mins_to_str(summary["training_minutes"]),
        "personal_work": fmt_mins_to_str(personal_mins),
        "excess_break": fmt_mins_to_str(excess_break_mins),
        "extra_work_required": fmt_mins_to_str(extra_work_required_mins),
        "total_productive": fmt_mins_to_str(productive_mins),
        "total_break": fmt_mins_to_str(break_mins),
        "total_active": fmt_mins_to_str(total_mins),
    }

    return summary


def splice_activity_interval(
    *,
    timeline: List[Dict[str, Any]],
    current_activity: Optional[str],
    current_activity_started_at: Optional[str],
    punch_in_at: Optional[str],
    punch_out_at: Optional[str],
    new_activity: str,
    interval_start: datetime,
    interval_end: datetime,
    notes: Optional[str] = None,
    source: str = "regularized_activity",
    ip_address: Optional[str] = None,
    current_activity_notes: Optional[str] = None,
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Non-destructively insert/splice a retrospective activity interval into a day's timeline.

    Preserves any active running session for punched-in employees:
    - Existing timeline segments outside [interval_start, interval_end] are kept intact.
    - Overlapping segments are cleanly split around [interval_start, interval_end].
    - If the employee is still punched in and [interval_start, interval_end] overlaps the
      currently running segment, the portion before interval_start is closed into timeline
      and current_activity continues seamlessly from interval_end onward.
    """
    if now_dt is None:
        now_dt = now_ist()

    def _to_ist(val: Union[datetime, str, None]) -> Optional[datetime]:
        if not val:
            return None
        if isinstance(val, datetime):
            return val.astimezone(IST_TIMEZONE) if val.tzinfo else val.replace(tzinfo=IST_TIMEZONE)
        dt = datetime.fromisoformat(str(val))
        return dt.astimezone(IST_TIMEZONE) if dt.tzinfo else dt.replace(tzinfo=IST_TIMEZONE)

    start_dt = _to_ist(interval_start)
    end_dt = _to_ist(interval_end)
    if not start_dt or not end_dt or start_dt >= end_dt:
        raise ValueError("Activity end time must be after start time.")

    pin_dt = _to_ist(punch_in_at)
    pout_dt = _to_ist(punch_out_at)
    curr_started_dt = _to_ist(current_activity_started_at) or pin_dt

    if pin_dt and start_dt < pin_dt:
        raise ValueError(f"Start time cannot be earlier than Punch In ({pin_dt.strftime('%I:%M %p')}).")

    upper_bound = pout_dt if pout_dt else now_dt
    if end_dt > upper_bound + timedelta(seconds=59):
        label = "Punch Out" if pout_dt else "current time"
        raise ValueError(f"End time cannot be later than {label} ({upper_bound.strftime('%I:%M %p')}).")
    if end_dt > upper_bound:
        end_dt = upper_bound
    if start_dt >= end_dt:
        raise ValueError("Activity interval must have a positive duration within the shift.")

    if new_activity not in ACTIVITIES and new_activity != "other":
        new_activity = "other"

    def _make_seg(
        act_id: str,
        s_dt: datetime,
        e_dt: datetime,
        seg_notes: Optional[str] = None,
        seg_ip: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        dur = max(0, int((e_dt - s_dt).total_seconds() // 60))
        seg = {
            "activity": act_id,
            "label": get_activity_meta(act_id).get("label", act_id),
            "started_at": s_dt.isoformat(),
            "ended_at": e_dt.isoformat(),
            "duration_minutes": dur,
            "duration_str": fmt_mins_to_str(dur),
            "notes": seg_notes or "",
            "ip_address": seg_ip,
        }
        if extra:
            seg.update(extra)
        return seg

    new_timeline: List[Dict[str, Any]] = []
    for item in timeline or []:
        s_dt = _to_ist(item.get("started_at"))
        e_dt = _to_ist(item.get("ended_at"))
        if not s_dt or not e_dt or s_dt >= e_dt:
            continue
        act_id = item.get("activity") or "working"
        base_extra = {}
        if item.get("regularized"):
            base_extra["regularized"] = True
        if item.get("source"):
            base_extra["source"] = item["source"]
        if item.get("offline_queued"):
            base_extra["offline_queued"] = True

        # No overlap
        if e_dt <= start_dt or s_dt >= end_dt:
            new_timeline.append(dict(item))
            continue

        # Left remainder before spliced interval
        if s_dt < start_dt:
            new_timeline.append(
                _make_seg(act_id, s_dt, start_dt, item.get("notes"), item.get("ip_address"), base_extra or None)
            )
        # Right remainder after spliced interval
        if e_dt > end_dt:
            new_timeline.append(
                _make_seg(act_id, end_dt, e_dt, item.get("notes"), item.get("ip_address"), base_extra or None)
            )

    # Handle live running activity segment if employee is still punched in
    updated_curr_act = current_activity
    updated_curr_started = current_activity_started_at
    is_live_open = bool(not pout_dt and current_activity and current_activity != "punched_out" and curr_started_dt)

    if is_live_open and end_dt > curr_started_dt:
        if start_dt > curr_started_dt:
            new_timeline.append(
                _make_seg(
                    current_activity,
                    curr_started_dt,
                    start_dt,
                    current_activity_notes or "",
                    ip_address,
                )
            )
        updated_curr_started = end_dt.isoformat()

    # Insert the spliced retrospective segment
    new_timeline.append(
        _make_seg(
            new_activity,
            start_dt,
            end_dt,
            notes or "",
            ip_address,
            {"regularized": True, "source": source},
        )
    )

    new_timeline.sort(key=lambda seg: seg.get("started_at") or "")
    spliced_dur = max(0, int((end_dt - start_dt).total_seconds() // 60))
    summary = compute_activity_summary(new_timeline, updated_curr_act, updated_curr_started, now_dt)

    return {
        "activity_timeline": new_timeline,
        "current_activity": updated_curr_act,
        "current_activity_started_at": updated_curr_started,
        "activity_summary": summary,
        "spliced_duration_minutes": spliced_dur,
        "spliced_duration_str": fmt_mins_to_str(spliced_dur),
        "interval_start_iso": start_dt.isoformat(),
        "interval_end_iso": end_dt.isoformat(),
    }


def generate_rule_based_ai_insights(
    user_name: str,
    department: str,
    summary: Dict[str, Any],
    is_late: bool,
    late_by_min: int,
    switches_count: int,
) -> Dict[str, Any]:
    """High-quality heuristic AI efficiency analysis ensuring reliable output even offline."""
    prod_mins = summary.get("total_productive_minutes", 0)
    break_mins = summary.get("total_break_minutes", 0)
    personal_mins = summary.get("personal_work_minutes", 0)
    meeting_mins = summary.get("meeting_minutes", 0)
    disc_mins = summary.get("discussion_minutes", 0)
    working_mins = summary.get("working_minutes", 0)
    total_mins = summary.get("total_active_minutes", 0) or 1

    meeting_ratio = (meeting_mins / total_mins) * 100
    disc_ratio = (disc_mins / total_mins) * 100
    work_ratio = (working_mins / total_mins) * 100
    break_ratio = (break_mins / total_mins) * 100
    personal_ratio = (personal_mins / total_mins) * 100

    focus_more = []
    do_less = []
    score = 92
    status = "excellent"
    headline = "Peak Productivity & Balanced Day"
    is_good = True

    # Check for meeting overload
    if meeting_ratio > 40:
        score -= 15
        status = "meeting_overload"
        headline = "Heavy Meeting Load Detected"
        is_good = False
        focus_more.append("Block out 90-min uninterrupted deep-work windows in your calendar.")
        focus_more.append("Request async agendas or pre-reads for discussions longer than 30 mins.")
        do_less.append("Avoid accepting back-to-back status calls without 10-min buffer periods.")

    # Check for excessive discussions
    if disc_ratio > 30:
        score -= 10
        status = "high_discussions"
        is_good = False
        headline = "High Ad-hoc Discussion Volume"
        focus_more.append("Consolidate informal discussions into structured morning or afternoon standups.")
        focus_more.append("Document action items in tickets/CRM right after discussions conclude.")
        do_less.append("Limit unplanned ad-hoc drop-ins during core focus hours.")

    # Check for high break time
    if break_mins > 80:
        score -= 12
        status = "extended_breaks"
        is_good = False
        headline = "Extended Break Intervals"
        focus_more.append("Align lunch and tea intervals to the standard 1-hour total policy.")
        focus_more.append("Use 5-minute Pomodoro micro-stretches instead of extended pauses.")
        do_less.append("Avoid letting tea breaks stretch beyond 15 minutes.")

    # Frequent context switches
    if switches_count > 8:
        score -= 8
        focus_more.append("Batch similar activities together (e.g., all client calls in one block).")
        do_less.append("Reduce frequent switching between meetings, chat, and desk tasks.")

    # Lateness impact
    if is_late:
        score -= 5
        focus_more.append(f"Arrive on or before shift start time to avoid late mark and CL deductions.")

    # If everything is balanced and healthy!
    if is_good and score >= 85:
        score = min(98, max(88, score))
        status = "excellent"
        performance_rate = "good"
        performance_rate_label = "Good (Balanced)"
        show_suggestions = False
        headline = "🌟 Everything is Good! High Efficiency & Balanced Work"
        summary_text = (
            f"Terrific work, {user_name}! Everything is good! Your time allocation today is exceptionally healthy with "
            f"{summary.get('formatted', {}).get('working', '6h')} of deep focus and concise collaborative touchpoints. "
            f"Overall performance rate is Good. No adjustment suggestions needed at this time."
        )
        focus_more = []
        do_less = []
    else:
        score = max(40, min(84, score))
        show_suggestions = True
        if score >= 72:
            performance_rate = "fair"
            performance_rate_label = "Fair (Minor Adjustments)"
        elif score >= 58:
            performance_rate = "needs_improvement"
            performance_rate_label = "Needs Improvement"
        else:
            performance_rate = "poor"
            performance_rate_label = "Poor / High Inefficiency"

        summary_text = (
            f"{user_name}'s day currently has {summary.get('formatted', {}).get('total_productive', '5h')} "
            f"productive work with {meeting_mins}m in meetings and {disc_mins}m in discussions. "
            f"Implementing the focus suggestions below will boost overall output and energy."
        )
        if not focus_more:
            focus_more.append("Prioritize high-impact deliverables before opening multi-party threads.")
        if not do_less:
            do_less.append("Minimize unscheduled context switching during afternoon focus blocks.")

    time_stats = {
        "working_minutes": working_mins,
        "working_percentage": round(work_ratio, 1),
        "working_formatted": summary.get("formatted", {}).get("working", "0m"),
        "meeting_minutes": meeting_mins,
        "meeting_percentage": round(meeting_ratio, 1),
        "meeting_formatted": summary.get("formatted", {}).get("meeting", "0m"),
        "discussion_minutes": disc_mins,
        "discussion_percentage": round(disc_ratio, 1),
        "discussion_formatted": summary.get("formatted", {}).get("discussion", "0m"),
        "client_call_minutes": summary.get("client_call_minutes", 0),
        "client_call_formatted": summary.get("formatted", {}).get("client_call", "0m"),
        "break_minutes": break_mins,
        "break_percentage": round(break_ratio, 1),
        "break_formatted": summary.get("formatted", {}).get("total_break", "0m"),
        "personal_work_minutes": personal_mins,
        "personal_work_percentage": round(personal_ratio, 1),
        "personal_work_formatted": summary.get("formatted", {}).get("personal_work", "0m"),
        "productive_minutes": prod_mins,
        "productive_formatted": summary.get("formatted", {}).get("total_productive", "0m"),
        "total_active_minutes": total_mins,
        "total_active_formatted": summary.get("formatted", {}).get("total_active", "0m"),
        "performance_rate": performance_rate,
        "performance_rate_label": performance_rate_label,
    }

    return {
        "score": score,
        "status": status,
        "headline": headline,
        "summary": summary_text,
        "performance_rate": performance_rate,
        "performance_rate_label": performance_rate_label,
        "show_suggestions": show_suggestions,
        "focus_more": focus_more,
        "do_less": do_less,
        "is_good": is_good,
        "time_stats": time_stats,
        "generated_at": now_ist().isoformat(),
        "model": "rule_engine",
    }


async def generate_ai_efficiency_advisor(
    user_doc: Dict[str, Any],
    attendance_log: Dict[str, Any],
    summary: Dict[str, Any],
    timeline: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Generates AI insights via Perplexity LLM with fallback to smart rules engine."""
    user_name = user_doc.get("name", "Employee")
    department = user_doc.get("department", "General")
    role = user_doc.get("designation") or user_doc.get("rbac_role") or "Team Member"
    is_late = attendance_log.get("is_late", False)
    late_by_min = attendance_log.get("late_by_minutes", 0)
    switches_count = len(timeline or [])

    formatted = summary.get("formatted", {})

    prompt = f"""
You are an expert Chief People Officer and Workforce Productivity AI advisor at LEAMSS (an education and migration consultancy firm).
Analyze the following employee's real-time attendance and activity logs for today:

Employee Profile:
- Name: {user_name}
- Department: {department}
- Designation: {role}
- Punch-in: {attendance_log.get("punch_in_at", "—")}
- Arrival Status: {"Late by " + str(late_by_min) + " min" if is_late else "On time"}
- Total Active Span: {formatted.get("total_active", "0h")}

Activity Breakdown Today:
- Desk Work (Core Tasks): {formatted.get("working", "0h")} ({summary.get("working_minutes", 0)} mins)
- In Meetings: {formatted.get("meeting", "0h")} ({summary.get("meeting_minutes", 0)} mins)
- Team Discussions: {formatted.get("discussion", "0h")} ({summary.get("discussion_minutes", 0)} mins)
- Client Calls / Consultations: {formatted.get("client_call", "0h")} ({summary.get("client_call_minutes", 0)} mins)
- Tea / Short Breaks: {formatted.get("break", "0h")} ({summary.get("break_minutes", 0)} mins)
- Lunch / Long Break: {formatted.get("long_break", "0h")} ({summary.get("long_break_minutes", 0)} mins)
- Personal Work (Non-Working): {formatted.get("personal_work", "0m")} ({summary.get("personal_work_minutes", 0)} mins)
- Training / Learning: {formatted.get("training", "0h")} ({summary.get("training_minutes", 0)} mins)
- Total Productive Work: {formatted.get("total_productive", "0h")}
- Number of Activity Switches Today: {switches_count}

Task:
Evaluate if the work distribution is efficient, healthy, and productive.
IF EVERYTHING IS BALANCED AND GOOD:
- Set is_good to true, score between 88 and 98, status to "excellent" or "good".
- Headline MUST explicitly say "🌟 Everything is Good! Balanced & Efficient Work Day".
- In the summary, clearly affirm that everything is good and operating at high efficiency.
- Provide 1-2 small reinforcing suggestions in focus_more and do_less.

IF THERE ARE INEFFICIENCIES (e.g. meeting overload >35%, excessive discussions >30%, long lunch/breaks >75m, high fragmentation):
- Set is_good to false, score between 60 and 84, status to "meeting_overload" | "needs_focus" | "extended_breaks".
- Clearly explain what to FOCUS MORE ON (actionable, positive).
- Clearly explain what to DO LESS OF (actionable ways to reduce waste/fatigue).

Return strictly JSON matching this schema:
{{
  "score": 92,
  "status": "excellent",
  "is_good": true,
  "headline": "...",
  "summary": "...",
  "focus_more": ["...", "..."],
  "do_less": ["..."]
}}
"""

    try:
        raw_text, model_used = await call_perplexity(
            prompt=prompt,
            system_msg="You are an expert HR workforce optimization AI. Output pure valid JSON only without markdown code fences.",
            model="sonar",
            max_tokens=600,
            temperature=0.2,
            timeout=25.0,
        )
        cleaned = raw_text.strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:]
        if cleaned.startswith("```"):
            cleaned = cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        cleaned = cleaned.strip()

        parsed = json.loads(cleaned)
        return {
            "score": int(parsed.get("score", 90)),
            "status": str(parsed.get("status", "good")),
            "is_good": bool(parsed.get("is_good", True)),
            "headline": str(parsed.get("headline", "Work Efficiency Overview")),
            "summary": str(parsed.get("summary", "")),
            "focus_more": list(parsed.get("focus_more", [])),
            "do_less": list(parsed.get("do_less", [])),
            "generated_at": now_ist().isoformat(),
            "model": model_used,
        }
    except Exception as e:
        logger.warning(f"Perplexity AI call failed ({e}); using smart rule-based engine: {e}")
        return generate_rule_based_ai_insights(
            user_name=user_name,
            department=department,
            summary=summary,
            is_late=is_late,
            late_by_min=late_by_min,
            switches_count=switches_count,
        )


def generate_company_business_ai_report(
    company_stats: Dict[str, Any],
    timeframe: str,
    date_range_label: str,
    departments_data: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Generates executive company-wide Business AI recommendations or appreciation.
    If company performance is high and balanced, suppresses suggestions and delivers
    an executive appreciation banner.
    If bottlenecks are detected (meeting bloat, high lateness, short hours, break stretching),
    provides prioritized business focus and reduction recommendations.
    """
    tot_mins = max(1, company_stats.get("total_logged_minutes", 0))
    working_mins = company_stats.get("working_minutes", 0)
    meeting_mins = company_stats.get("meeting_minutes", 0)
    disc_mins = company_stats.get("discussion_minutes", 0)
    break_mins = company_stats.get("break_minutes", 0)
    call_mins = company_stats.get("client_call_minutes", 0)
    prod_mins = company_stats.get("total_productive_minutes", 0)

    working_pct = round((working_mins / tot_mins) * 100, 1)
    meeting_pct = round((meeting_mins / tot_mins) * 100, 1)
    disc_pct = round((disc_mins / tot_mins) * 100, 1)
    break_pct = round((break_mins / tot_mins) * 100, 1)
    call_pct = round((call_mins / tot_mins) * 100, 1)
    prod_pct = round((prod_mins / tot_mins) * 100, 1)

    punctuality = float(company_stats.get("punctuality_rate", 92.0))
    late_count = company_stats.get("total_late", 0)
    hours_str = f"{round(tot_mins / 60, 1)}h"

    score = 92
    focus_more: List[str] = []
    do_less: List[str] = []
    key_strengths: List[str] = []

    # Penalty heuristics
    if meeting_pct > 32:
        score -= 14
        focus_more.append("Institute company-wide 'Meeting-Free Mornings' or 'Focus Wednesdays' to safeguard uninterrupted project execution.")
        focus_more.append("Enforce a 25-minute default cap for internal syncs with mandatory bullet-point agendas.")
        do_less.append("Eliminate recurring status syncs that can be handled asynchronously via chat or dashboards.")
    elif meeting_pct > 25:
        score -= 7
        focus_more.append("Audit recurring meetings across departments to eliminate redundant participant invites.")
        do_less.append("Reduce ad-hoc meeting requests without advance agendas.")

    if disc_pct > 20:
        score -= 8
        focus_more.append("Batch collaborative discussions into dedicated afternoon blocks rather than frequent continuous interruptions.")
        do_less.append("Avoid spontaneous ad-hoc huddles during primary deep-focus delivery hours.")

    if punctuality < 82:
        score -= 10
        focus_more.append("Deploy automated 15-minute shift-start reminders to curb morning late marks and casual leave deductions.")
        do_less.append("Eliminate tolerance for shift-start grace-period creep causing accumulated late marks.")
    elif punctuality < 90:
        score -= 5
        focus_more.append("Highlight punctuality standards in weekly department standups to maintain on-time discipline.")

    if break_pct > 18:
        score -= 8
        focus_more.append("Encourage 5-minute desk micro-stretches over extended coffee pauses.")
        do_less.append("Reduce extended afternoon break intervals exceeding designated lunch and tea allowances.")

    if prod_pct >= 82:
        score += 4
    elif prod_pct < 70:
        score -= 12
        focus_more.append("Review department daily deliverables to ensure logged time translates to completed business milestones.")

    score = max(42, min(98, score))

    # Balanced condition: high score, low meeting overhead, healthy break & punctuality
    is_balanced = score >= 84 and meeting_pct <= 28 and break_pct <= 17 and punctuality >= 85

    if is_balanced:
        performance_rate = "good"
        performance_rate_label = "Good (High Efficiency & Balanced)"
        show_suggestions = False
        is_appreciated = True
        headline = f"🌟 Outstanding Company Workforce Performance ({date_range_label})"
        appreciation_title = "Executive Appreciation: Strong Organizational Health & High Output"
        appreciation_message = (
            f"Terrific company-wide performance! Across all departments during {date_range_label}, the organization logged {hours_str} "
            f"with an impressive {prod_pct}% productive ratio and disciplined {meeting_pct}% meeting load. "
            f"Teams are maintaining healthy deep-work focus alongside a strong {punctuality}% on-time arrival rate. "
            f"No corrective business adjustments needed — keep up the outstanding momentum!"
        )
        key_strengths = [
            f"Healthy {working_pct}% deep-work focus time across departments",
            f"Disciplined meeting governance (only {meeting_pct}% of total organization time)",
            f"Strong {punctuality}% on-time shift arrival rate",
            f"Sustainable break distribution ({break_pct}%) within company standards",
        ]
        focus_more = []
        do_less = []
        summary = appreciation_message
    else:
        is_appreciated = False
        show_suggestions = True
        appreciation_title = None
        appreciation_message = None
        key_strengths = []

        if score >= 72:
            performance_rate = "fair"
            performance_rate_label = "Fair / Minor Adjustments Recommended"
        elif score >= 58:
            performance_rate = "needs_improvement"
            performance_rate_label = "Needs Improvement / Workforce Bottlenecks"
        else:
            performance_rate = "poor"
            performance_rate_label = "Poor / High Inefficiency Detected"

        if not focus_more:
            focus_more.append("Continue tracking department task deliverables against logged focus hours.")
        if not do_less:
            do_less.append("Minimize unscheduled context switching during afternoon focus blocks.")

        headline = f"Workforce Efficiency Analysis & Business Suggestions ({date_range_label})"
        summary = (
            f"During {date_range_label}, company operations logged {hours_str} total work with a {prod_pct}% productive ratio, "
            f"{meeting_pct}% in meetings, and {punctuality}% punctuality across {company_stats.get('total_headcount', 1)} employees. "
            f"Implementing the executive suggestions below will help streamline operations and reclaim valuable focus hours."
        )

    return {
        "score": score,
        "performance_rate": performance_rate,
        "performance_rate_label": performance_rate_label,
        "show_suggestions": show_suggestions,
        "is_appreciated": is_appreciated,
        "headline": headline,
        "appreciation_title": appreciation_title,
        "appreciation_message": appreciation_message,
        "key_strengths": key_strengths,
        "summary": summary,
        "focus_more": focus_more,
        "do_less": do_less,
        "generated_at": now_ist().isoformat(),
        "timeframe": timeframe,
        "date_range_label": date_range_label,
    }


def generate_department_ai_report(
    dept_name: str,
    dept_stats: Dict[str, Any],
) -> Dict[str, Any]:
    """Generates tailored AI appreciation or suggestions for an individual department."""
    tot_mins = max(1, dept_stats.get("total_minutes", 0))
    meeting_pct = float(dept_stats.get("meeting_percentage", 0.0))
    disc_pct = float(dept_stats.get("discussion_percentage", 0.0))
    break_pct = float(dept_stats.get("break_percentage", 0.0))
    work_pct = float(dept_stats.get("working_percentage", 0.0))
    punctuality = float(dept_stats.get("punctuality_rate", 92.0))

    score = 92
    if meeting_pct > 32:
        score -= 15
    elif meeting_pct > 25:
        score -= 8

    if disc_pct > 22:
        score -= 8

    if punctuality < 82:
        score -= 12
    elif punctuality < 90:
        score -= 6

    if break_pct > 18:
        score -= 8

    score = max(40, min(98, score))
    is_good = score >= 82 and meeting_pct <= 28 and break_pct <= 18

    dept_clean = dept_name.replace("_", " ").title()

    if is_good:
        performance_rate = "good"
        performance_rate_label = "Good (Balanced)"
        show_suggestions = False
        is_appreciated = True
        appreciation = f"🌟 {dept_clean} is operating with peak efficiency ({work_pct}% focus ratio, {punctuality}% punctuality). Excellent team discipline!"
        suggestions = []
    else:
        show_suggestions = True
        is_appreciated = False
        appreciation = None
        if score >= 72:
            performance_rate = "fair"
            performance_rate_label = "Fair"
        else:
            performance_rate = "needs_improvement"
            performance_rate_label = "Needs Improvement"

        suggestions = []
        if meeting_pct > 25:
            suggestions.append(f"Cap internal {dept_clean} standups to 15 mins to protect deep focus blocks.")
        if disc_pct > 18:
            suggestions.append("Consolidate peer discussions into structured shift handover slots.")
        if punctuality < 88:
            suggestions.append("Review morning shift start alignment to reduce repeated late marks.")
        if not suggestions:
            suggestions.append("Maintain clear task milestones against logged working hours.")

    return {
        "score": score,
        "performance_rate": performance_rate,
        "performance_rate_label": performance_rate_label,
        "show_suggestions": show_suggestions,
        "is_appreciated": is_appreciated,
        "appreciation": appreciation,
        "suggestions": suggestions,
    }


def generate_department_comparison(
    departments_data: List[Dict[str, Any]],
    company_stats: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Ranks and benchmarks departments against one another and against company average.
    Identifies top performing department, lagging departments, key differentiators,
    and cross-department learning recommendations.
    """
    if not departments_data:
        return {
            "ranked_departments": [],
            "top_performer": None,
            "runner_up": None,
            "most_focused_dept": None,
            "most_punctual_dept": None,
            "most_meeting_heavy_dept": None,
            "opportunity_dept": None,
            "comparative_summary": "No department attendance data recorded for comparison in this period.",
            "cross_department_learnings": [],
        }

    company_work_pct = float(company_stats.get("working_percentage", 65.0))
    company_meet_pct = float(company_stats.get("meeting_percentage", 20.0))
    company_punct = float(company_stats.get("punctuality_rate", 92.0))

    # Sort departments by score descending, then productive %, then punctuality %, then working %
    sorted_depts = sorted(
        departments_data,
        key=lambda d: (
            d.get("score", 0),
            d.get("productive_percentage", 0),
            d.get("punctuality_rate", 0),
            d.get("working_percentage", 0),
        ),
        reverse=True
    )

    enriched_ranked = []
    medals = ["🥇 #1", "🥈 #2", "🥉 #3"]

    for idx, d in enumerate(sorted_depts):
        rank = idx + 1
        d_work = float(d.get("working_percentage", 0))
        d_meet = float(d.get("meeting_percentage", 0))
        d_punct = float(d.get("punctuality_rate", 0))

        diff_work = round(d_work - company_work_pct, 1)
        diff_meet = round(d_meet - company_meet_pct, 1)
        diff_punct = round(d_punct - company_punct, 1)

        if d.get("score", 0) >= 85 and diff_work >= 0 and diff_punct >= -2:
            verdict = "Outperforming Company Average"
            verdict_badge = "emerald"
        elif d.get("score", 0) >= 75:
            verdict = "On Par With Company Average"
            verdict_badge = "blue"
        else:
            verdict = "Lagging Behind Company Average"
            verdict_badge = "amber"

        rank_badge = medals[idx] if idx < len(medals) else f"#{rank}"

        item = {
            **d,
            "rank": rank,
            "rank_badge": rank_badge,
            "is_top_performer": rank == 1,
            "comparison": {
                "verdict": verdict,
                "verdict_badge": verdict_badge,
                "focus_diff": diff_work,
                "meeting_diff": diff_meet,
                "punctuality_diff": diff_punct,
                "focus_diff_str": f"{'+' if diff_work >= 0 else ''}{diff_work}% vs company avg",
                "meeting_diff_str": f"{'+' if diff_meet >= 0 else ''}{diff_meet}% vs company avg",
                "punctuality_diff_str": f"{'+' if diff_punct >= 0 else ''}{diff_punct}% vs company avg",
            }
        }
        enriched_ranked.append(item)

    top_performer = enriched_ranked[0] if enriched_ranked else None
    runner_up = enriched_ranked[1] if len(enriched_ranked) > 1 else None

    # Find highest focus, highest punctuality, and highest meeting load
    most_focused = max(enriched_ranked, key=lambda x: x.get("working_percentage", 0)) if enriched_ranked else None
    most_punctual = max(enriched_ranked, key=lambda x: x.get("punctuality_rate", 0)) if enriched_ranked else None
    most_meetings = max(enriched_ranked, key=lambda x: x.get("meeting_percentage", 0)) if enriched_ranked else None

    # Opportunity department: lowest score
    opportunity_dept = enriched_ranked[-1] if len(enriched_ranked) > 1 and enriched_ranked[-1].get("score", 100) < 80 else None

    # Comparative narrative
    top_name = top_performer["department_name"] if top_performer else "Top Department"
    top_score = top_performer.get("score", 90) if top_performer else 90
    top_focus = top_performer.get("working_percentage", 0) if top_performer else 0
    top_punct = top_performer.get("punctuality_rate", 0) if top_performer else 0

    narrative_parts = [
        f"🏆 **{top_name}** is leading the organization as the #1 top-performing department with a score of {top_score}/100, "
        f"achieving {top_focus}% deep-focus work time and {top_punct}% on-time shift punctuality."
    ]

    if runner_up and runner_up.get("score", 0) >= 80:
        narrative_parts.append(
            f"**{runner_up['department_name']}** follows closely at #{runner_up['rank']} ({runner_up.get('score')}/100) "
            f"with disciplined collaborative workflows."
        )

    if opportunity_dept and opportunity_dept["department"] != (top_performer["department"] if top_performer else ""):
        opp_name = opportunity_dept["department_name"]
        opp_meet = opportunity_dept.get("meeting_percentage", 0)
        opp_score = opportunity_dept.get("score", 70)
        narrative_parts.append(
            f"In contrast, **{opp_name}** ({opp_score}/100) has the largest opportunity for optimization, "
            f"with a {opp_meet}% meeting load ({opportunity_dept['comparison']['meeting_diff_str']}). "
            f"Streamlining {opp_name}'s internal syncs can unlock substantial focus time."
        )

    comparative_summary = " ".join(narrative_parts)

    cross_learnings = [
        f"Top departments maintain focus ratios above {max(70, int(top_focus - 5))}% by grouping collaborative syncs into dedicated windows.",
        f"Meeting load in leading teams is kept under {max(15, int((top_performer.get('meeting_percentage', 15) if top_performer else 15) + 3))}% of total active time.",
        f"Shift arrival punctuality is a decisive benchmark: top teams sustain >{max(90, int(top_punct - 3))}% on-time arrivals.",
    ]

    return {
        "ranked_departments": enriched_ranked,
        "top_performer": {
            "department": top_performer["department"],
            "department_name": top_performer["department_name"],
            "rank": 1,
            "score": top_performer.get("score", 90),
            "working_percentage": top_performer.get("working_percentage", 0),
            "meeting_percentage": top_performer.get("meeting_percentage", 0),
            "punctuality_rate": top_performer.get("punctuality_rate", 0),
            "total_hours": top_performer.get("total_hours", 0),
            "why_leading": f"Outperforming company average with {top_performer.get('working_percentage')}% deep work and {top_performer.get('punctuality_rate')}% punctuality.",
        } if top_performer else None,
        "runner_up": {
            "department": runner_up["department"],
            "department_name": runner_up["department_name"],
            "rank": 2,
            "score": runner_up.get("score", 85),
            "working_percentage": runner_up.get("working_percentage", 0),
        } if runner_up else None,
        "most_focused_dept": {
            "department": most_focused["department"],
            "department_name": most_focused["department_name"],
            "working_percentage": most_focused.get("working_percentage", 0),
        } if most_focused else None,
        "most_punctual_dept": {
            "department": most_punctual["department"],
            "department_name": most_punctual["department_name"],
            "punctuality_rate": most_punctual.get("punctuality_rate", 0),
        } if most_punctual else None,
        "most_meeting_heavy_dept": {
            "department": most_meetings["department"],
            "department_name": most_meetings["department_name"],
            "meeting_percentage": most_meetings.get("meeting_percentage", 0),
        } if most_meetings else None,
        "opportunity_dept": {
            "department": opportunity_dept["department"],
            "department_name": opportunity_dept["department_name"],
            "score": opportunity_dept.get("score", 65),
            "meeting_percentage": opportunity_dept.get("meeting_percentage", 0),
            "why_lagging": f"{opportunity_dept.get('meeting_percentage')}% meeting load ({opportunity_dept['comparison']['meeting_diff_str']}).",
        } if opportunity_dept else None,
        "comparative_summary": comparative_summary,
        "cross_department_learnings": cross_learnings,
    }
