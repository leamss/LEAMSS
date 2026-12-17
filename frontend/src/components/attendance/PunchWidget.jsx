import { useState, useEffect, useCallback, useRef } from 'react';
import axios from 'axios';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { toast } from 'sonner';
import {
  Clock, LogIn, LogOut, AlertTriangle, CheckCircle2,
  Loader2, Calendar, Check, Send, Info, MapPin,
  ExternalLink, Globe, Building, Laptop, Users, User, MessageSquare,
  PhoneCall, Coffee, Utensils, BookOpen, Sparkles, History,
  ChevronDown, ChevronUp, Plus, FileText
} from 'lucide-react';
import { getOfficeDistanceStatus, LEAMSS_OFFICE } from '../../utils/officeLocation';
import { acquireFreshLocation, acquireQuickLocation, getCachedLocation, getDeviceSessionId, sendLiveLocationPing } from '../../utils/liveLocationTracker';
import ActivityAuditModal from './ActivityAuditModal';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com') ? 'https://api.leamss.com' : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const fmtTime = (iso) => {
  if (!iso) return '—';
  try {
    let s = String(iso);
    // Legacy normalization: if server stored IST hours with +00:00 or Z offset,
    // convert offset to +05:30 to preserve the exact recorded IST clock time.
    if (s.includes('+00:00')) s = s.replace('+00:00', '+05:30');
    else if (s.endsWith('Z')) s = s.replace(/Z$/, '+05:30');
    const d = new Date(s);
    if (isNaN(d.getTime())) return '—';
    return d.toLocaleTimeString('en-IN', {
      hour: '2-digit',
      minute: '2-digit',
      hour12: true,
      timeZone: 'Asia/Kolkata',
    });
  } catch (e) {
    return '—';
  }
};

const fmtDuration = (mins) => {
  if (!mins || mins < 0) return '0h 0m';
  return `${Math.floor(mins / 60)}h ${mins % 60}m`;
};

const getTodayIstStr = () => {
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
  } catch (_) {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }
};

const getCurrentIstHour = () => {
  try {
    const h = Number(new Intl.DateTimeFormat('en-GB', { hour: '2-digit', hour12: false, timeZone: 'Asia/Kolkata' }).format(new Date()));
    return isNaN(h) ? new Date().getHours() : h;
  } catch (_) {
    return new Date().getHours();
  }
};

const OFFLINE_QUEUE_KEY = 'leamss_offline_activity_queue';

const readOfflineQueue = () => {
  try {
    const raw = localStorage.getItem(OFFLINE_QUEUE_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr : [];
  } catch (_) {
    return [];
  }
};

const writeOfflineQueue = (items) => {
  try {
    if (!items || items.length === 0) {
      localStorage.removeItem(OFFLINE_QUEUE_KEY);
    } else {
      localStorage.setItem(OFFLINE_QUEUE_KEY, JSON.stringify(items));
    }
  } catch (_) {}
};

const isNetworkFailure = (err) => {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return true;
  return !err?.response && Boolean(err?.request || err?.code === 'ERR_NETWORK' || err?.message === 'Network Error');
};

// High-precision street/building level reverse geocoding via OpenStreetMap Nominatim zoom=18
const reverseGeocode = async (lat, lng) => {
  try {
    const res = await fetch(`https://nominatim.openstreetmap.org/reverse?format=json&lat=${lat}&lon=${lng}&zoom=18&addressdetails=1`, {
      headers: { 'Accept-Language': 'en' },
      signal: AbortSignal.timeout(4500),
    });
    if (res.ok) {
      const d = await res.json();
      const addr = d.address || {};
      const street = [addr.house_number, addr.road || addr.pedestrian || addr.street].filter(Boolean).join(' ');
      const locality = addr.suburb || addr.neighbourhood || addr.city_district || addr.residential || '';
      const city = addr.city || addr.town || addr.village || addr.county || addr.state_district || '';
      const state = addr.state || '';
      const pin = addr.postcode ? `(${addr.postcode})` : '';
      const parts = [street, locality, city, state, pin].filter(Boolean);
      if (parts.length > 0) return parts.join(', ');
      if (d.display_name) return d.display_name.split(',').slice(0, 3).join(', ').trim();
    }
  } catch (_) {}
  return `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
};

// Client public IP fetcher (fallback if backend receives local loopback)
const getPublicIp = async () => {
  try {
    const res = await fetch('https://api.ipify.org?format=json', { signal: AbortSignal.timeout(2500) });
    if (res.ok) {
      const d = await res.json();
      return d.ip;
    }
  } catch (_) {}
  return null;
};

export default function PunchWidget({ onOpenShiftSchedule }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [punching, setPunching] = useState(false);
  const [, setTick] = useState(0);
  const [showShiftModal, setShowShiftModal] = useState(false);
  const [selectedShiftId, setSelectedShiftId] = useState('shift_standard');
  const [shiftNotes, setShiftNotes] = useState('');
  const [savingShift, setSavingShift] = useState(false);

  // Location state
  const [detectedLocation, setDetectedLocation] = useState(null);
  const [locating, setLocating] = useState(false);

  // Activity tracking & AI state
  const [changingActivity, setChangingActivity] = useState(false);
  const [showAuditModal, setShowAuditModal] = useState(false);
  const [showAiAdvisor, setShowAiAdvisor] = useState(true);
  const [generatingAi, setGeneratingAi] = useState(false);
  const [aiData, setAiData] = useState(null);
  const [showNoteModal, setShowNoteModal] = useState(false);
  const [pendingActivity, setPendingActivity] = useState(null);
  const [activityNoteInput, setActivityNoteInput] = useState('');

  // Inline Attendance Regularization state (so employees can raise from Home or Attendance page directly)
  const [showRegModal, setShowRegModal] = useState(false);
  const [regDate, setRegDate] = useState(getTodayIstStr());
  const [regType, setRegType] = useState('auto_punch_out_correction');
  const [regPunchIn, setRegPunchIn] = useState('');
  const [regPunchOut, setRegPunchOut] = useState('');
  const [regActivity, setRegActivity] = useState('personal_work');
  const [regActStart, setRegActStart] = useState('');
  const [regActEnd, setRegActEnd] = useState('');
  const [regReason, setRegReason] = useState('');
  const [regSubmitting, setRegSubmitting] = useState(false);
  const [offlineQueueCount, setOfflineQueueCount] = useState(() => {
    const today = getTodayIstStr();
    return readOfflineQueue().filter((q) => q.date === today).length;
  });
  const flushingQueueRef = useRef(false);

  const openRegModal = (dateStr, typeStr) => {
    setRegDate(dateStr || data?.last_auto_punch_out_date || data?.today || getTodayIstStr());
    setRegType(typeStr || (data?.last_auto_punch_out_date ? 'auto_punch_out_correction' : 'activity_correction'));
    setRegPunchIn('');
    setRegPunchOut('');
    setRegActivity('personal_work');
    setRegActStart('');
    setRegActEnd('');
    setRegReason('');
    setShowRegModal(true);
  };

  const handleSubmitRegularization = async () => {
    if (regReason.trim().length < 10) {
      toast.error('Reason must be at least 10 characters');
      return;
    }
    if (regType === 'auto_punch_out_correction' && !regPunchOut) {
      toast.error('Please enter your real Punch Out time');
      return;
    }
    if (regType === 'system_error_punch_in' && !regPunchIn) {
      toast.error('Please enter your real Punch In time');
      return;
    }
    if (regType === 'activity_correction') {
      if (!regActStart || !regActEnd) {
        toast.error('Please enter both From Time and To Time for the missed status');
        return;
      }
      if (regActStart >= regActEnd) {
        toast.error('To Time must be after From Time');
        return;
      }
    }
    setRegSubmitting(true);
    try {
      const token = localStorage.getItem('token');
      await axios.post(`${API}/attendance/regularize`, {
        date: regDate,
        reason: regReason.trim(),
        request_type: regType,
        correct_punch_in: ['missed_punch', 'wrong_time', 'system_error_punch_in', 'system_error'].includes(regType) && regPunchIn ? regPunchIn : null,
        correct_punch_out: ['missed_punch', 'wrong_time', 'auto_punch_out_correction', 'system_error'].includes(regType) && regPunchOut ? regPunchOut : null,
        activity: regType === 'activity_correction' ? regActivity : null,
        activity_start_time: regType === 'activity_correction' ? regActStart : null,
        activity_end_time: regType === 'activity_correction' ? regActEnd : null,
      }, { headers: { Authorization: `Bearer ${token}` } });
      toast.success('✅ Regularization submitted to your Manager / HR Head for approval');
      setShowRegModal(false);
      await fetchStatus();
      window.dispatchEvent(new Event('shift_updated'));
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to submit regularization');
    } finally {
      setRegSubmitting(false);
    }
  };

  const lastFetchRef = useRef(0);
  const dataRef = useRef(null);
  useEffect(() => {
    dataRef.current = data;
  }, [data]);

  const flushOfflineActivityQueue = useCallback(async (userIdOverride = null) => {
    if (flushingQueueRef.current) return false;
    if (typeof navigator !== 'undefined' && navigator.onLine === false) return false;
    const today = getTodayIstStr();
    const allItems = readOfflineQueue().filter((item) => item.date === today);
    const activeUserId = userIdOverride || dataRef.current?.log?.user_id || null;
    const targetItems = activeUserId
      ? allItems.filter((item) => !item.user_id || item.user_id === activeUserId)
      : allItems;
    if (targetItems.length === 0) {
      writeOfflineQueue(allItems);
      setOfflineQueueCount(allItems.length);
      return false;
    }

    flushingQueueRef.current = true;
    const token = localStorage.getItem('token');
    let syncedCount = 0;
    const failedIds = new Set();

    try {
      const sorted = [...targetItems].sort((a, b) => String(a.occurred_at).localeCompare(String(b.occurred_at)));
      for (const item of sorted) {
        try {
          await axios.post(`${API}/attendance/activity/change`, {
            activity: item.activity,
            notes: item.notes ?? null,
            occurred_at: item.occurred_at,
            offline_queued: true,
            ip_address: item.loc?.ip_address,
            latitude: item.loc?.latitude,
            longitude: item.loc?.longitude,
            accuracy: item.loc?.accuracy,
            location_label: item.loc?.location_label,
            maps_url: item.loc?.maps_url,
          }, { headers: { Authorization: `Bearer ${token}` } });
          syncedCount += 1;
        } catch (err) {
          if (isNetworkFailure(err)) {
            failedIds.add(item.id);
            break;
          }
          // Server rejected permanently (e.g. already punched out) — drop stale item
        }
      }
      const remaining = readOfflineQueue().filter((item) => {
        if (item.date !== today) return false;
        if (failedIds.has(item.id)) return true;
        return !targetItems.some((t) => t.id === item.id);
      });
      writeOfflineQueue(remaining);
      setOfflineQueueCount(remaining.length);
      if (syncedCount > 0) {
        toast.success(`🔄 Synced ${syncedCount} offline status update${syncedCount > 1 ? 's' : ''} to attendance log!`);
        return true;
      }
      return false;
    } finally {
      flushingQueueRef.current = false;
    }
  }, []);

  const fetchStatus = useCallback(async () => {
    lastFetchRef.current = Date.now();
    try {
      const token = localStorage.getItem('token');
      const r = await axios.get(`${API}/attendance/current-status`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setData(r.data);
      if (r.data?.log?.user_id) {
        const synced = await flushOfflineActivityQueue(r.data.log.user_id);
        if (synced) {
          const r2 = await axios.get(`${API}/attendance/current-status`, {
            headers: { Authorization: `Bearer ${token}` },
          });
          setData(r2.data);
        }
      }
      if (r.data?.next_week_shift?.id) {
        setSelectedShiftId(r.data.next_week_shift.id);
      }
      const nextWeekStart = r.data?.next_week_range?.start;
      const isMonday = Boolean(r.data?.is_monday) || new Date().getDay() === 1;
      const hasSelectedNext = Boolean(r.data?.has_selected_next_week);
      const localConfirmed = nextWeekStart ? localStorage.getItem(`shift_confirmed_${nextWeekStart}`) === 'true' : false;
      const sessionDismissed = nextWeekStart ? sessionStorage.getItem(`shift_prompt_dismissed_${nextWeekStart}`) === 'true' : false;
      if (isMonday && !hasSelectedNext && !localConfirmed && !sessionDismissed && !onOpenShiftSchedule) {
        setShowShiftModal(true);
      }
    } catch (e) {
      // silent — punch widget is optional
    } finally {
      setLoading(false);
    }
  }, [onOpenShiftSchedule, flushOfflineActivityQueue]);

  const getLocation = useCallback(() => acquireFreshLocation({ forceIpRefresh: false }), []);

  useEffect(() => {
    fetchStatus();
    const interval = setInterval(() => {
      setTick((t) => t + 1);
      const cur = dataRef.current;
      // Auto-refresh if calendar day rolled over in IST or passed 11:00 PM auto punch-out cutoff
      if (cur) {
        const todayIst = getTodayIstStr();
        const cutoffHour = Number(String(cur.auto_punch_out_time || '23:00').split(':')[0]) || 23;
        if ((cur.today && cur.today !== todayIst) || (cur.status === 'in_progress' && getCurrentIstHour() >= cutoffHour)) {
          fetchStatus();
        }
      }
    }, 60000); // refresh time every min
    const onShiftUpdate = () => fetchStatus();
    const onLivePing = (ev) => {
      const loc = ev?.detail?.loc;
      if (loc?.latitude) setDetectedLocation(loc);
      if (Date.now() - lastFetchRef.current > 20000) {
        fetchStatus();
      }
    };
    const onResumeRefresh = () => {
      if (document.visibilityState === 'hidden') return;
      const cur = dataRef.current;
      const dayChanged = Boolean(cur?.today && cur.today !== getTodayIstStr());
      if (dayChanged || Date.now() - lastFetchRef.current > 30000) {
        fetchStatus();
      }
    };
    const onOnlineSync = async () => {
      const synced = await flushOfflineActivityQueue();
      if (synced) fetchStatus();
    };
    window.addEventListener('shift_updated', onShiftUpdate);
    window.addEventListener('live_location_ping_sent', onLivePing);
    window.addEventListener('focus', onResumeRefresh);
    window.addEventListener('online', onOnlineSync);
    document.addEventListener('visibilitychange', onResumeRefresh);

    // Pre-warm location on load
    let mounted = true;
    setLocating(true);
    getLocation().then((loc) => {
      if (mounted && loc && loc.latitude) {
        setDetectedLocation(loc);
      }
      if (mounted) setLocating(false);
    });

    return () => {
      clearInterval(interval);
      window.removeEventListener('shift_updated', onShiftUpdate);
      window.removeEventListener('live_location_ping_sent', onLivePing);
      window.removeEventListener('focus', onResumeRefresh);
      window.removeEventListener('online', onOnlineSync);
      document.removeEventListener('visibilitychange', onResumeRefresh);
      mounted = false;
    };
  }, [fetchStatus, getLocation, flushOfflineActivityQueue]);

  const handlePunchIn = async (workMode = 'office') => {
    setPunching(true);
    try {
      const token = localStorage.getItem('token');
      const warmLoc = getCachedLocation(60000) || (detectedLocation?.latitude ? detectedLocation : null);
      const freshLoc = warmLoc || await acquireQuickLocation({ gpsTimeout: 2500, maximumAge: 30000, reverseGeocodeTimeout: 1000, ipTimeout: 900 });
      const loc = freshLoc?.latitude ? freshLoc : (detectedLocation || {});
      if (freshLoc?.latitude) setDetectedLocation(freshLoc);

      const r = await axios.post(`${API}/attendance/punch-in`, {
        work_mode: workMode,
        device_session_id: getDeviceSessionId(),
        ...loc,
      }, { headers: { Authorization: `Bearer ${token}` } });

      if (r.data.is_late) {
        const lm = r.data.late_marks_this_month;
        let msg = `⚠️ Late by ${r.data.late_by_minutes} mins. Stay till ${fmtTime(r.data.expected_clock_out_at)} for 8h work (+1h meal break).`;
        if (lm) {
          msg += ` Applicable late arrivals: ${lm.count_after} (every ${lm.every_n || 3} = 0.5 CL/unpaid).`;
          if (lm.deduction_applied) {
            if (lm.deduction_type === 'half_day_cl') {
              msg += ` ❌ 0.5 Casual Leave adjusted.`;
            } else if (lm.deduction_type === 'unpaid_absence') {
              msg += ` ❌ No CL balance: treated as 0.5 day unpaid absence (LWP).`;
            }
          }
        }
        toast.warning(msg, { duration: 9000 });
      } else if (r.data.within_grace) {
        const lm = r.data.late_marks_this_month;
        toast.info(`⏱️ Punched in within 15-min grace period (+${r.data.raw_delay_minutes}m). Grace used: ${lm?.grace_used_after || 1}/${lm?.allowed_grace || 3} this month.`, { duration: 7000 });
      } else {
        toast.success('✅ Punched in on time. Have a productive 8 working hours!');
      }
      await fetchStatus();
      window.dispatchEvent(new Event('attendance_updated'));
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Punch-in failed');
    } finally {
      setPunching(false);
    }
  };

  const handlePunchOut = async (confirmShort = false) => {
    setPunching(true);
    try {
      const token = localStorage.getItem('token');
      // Use <30s warm GPS immediately or bounded quick scan so punch-out never lags
      const warmOutLoc = getCachedLocation(30000);
      const freshLoc = warmOutLoc || await acquireQuickLocation({ gpsTimeout: 1800, maximumAge: 30000, reverseGeocodeTimeout: 900, ipTimeout: 700 });
      const fallbackLoc = getCachedLocation(120000) || (detectedLocation?.latitude ? detectedLocation : null);
      const bestLoc = freshLoc?.latitude ? freshLoc : fallbackLoc;
      const loc = bestLoc?.latitude ? bestLoc : { device_session_id: getDeviceSessionId() };
      if (bestLoc?.latitude) setDetectedLocation(bestLoc);

      const r = await axios.post(`${API}/attendance/punch-out`, {
        confirm_short_hours: confirmShort,
        device_session_id: getDeviceSessionId(),
        ...loc,
      }, { headers: { Authorization: `Bearer ${token}` } });

      if (r.data.requires_confirmation && r.data.short_hours) {
        const ok = window.confirm(
          `${r.data.message}\n\nDo you still want to punch out?`
        );
        if (ok) {
          await handlePunchOut(true);
          return;
        }
        return;
      }

      const otLabel = r.data.is_overtime && r.data.overtime_str ? ` (+${r.data.overtime_str} Overtime)` : '';
      const shortTag = r.data.is_half_day ? ' (Half Day · 0.5d)' : (r.data.short_hours ? ' (Short Hours)' : otLabel);
      toast.success(`✅ Punched out. Total: ${r.data.total_hours_str}${shortTag}`);
      await fetchStatus();
      window.dispatchEvent(new Event('attendance_updated'));
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Punch-out failed');
      // Refresh status so stale tabs (e.g. left open from previous day) immediately show today's Punch In
      await fetchStatus();
    } finally {
      setPunching(false);
    }
  };

  const handleRePunchIn = async () => {
    setPunching(true);
    try {
      const token = localStorage.getItem('token');
      const warmLoc = getCachedLocation(30000);
      const freshLoc = warmLoc || await acquireQuickLocation({ gpsTimeout: 1800, maximumAge: 30000, reverseGeocodeTimeout: 900, ipTimeout: 700 });
      const fallbackLoc = getCachedLocation(120000) || (detectedLocation?.latitude ? detectedLocation : null);
      const bestLoc = freshLoc?.latitude ? freshLoc : fallbackLoc;
      const loc = bestLoc?.latitude ? bestLoc : { device_session_id: getDeviceSessionId() };
      if (bestLoc?.latitude) setDetectedLocation(bestLoc);

      const r = await axios.post(`${API}/attendance/re-punch-in`, {
        work_mode: data?.log?.work_mode || workMode || 'office',
        device_session_id: getDeviceSessionId(),
        ...loc,
      }, { headers: { Authorization: `Bearer ${token}` } });

      toast.success(`🔄 Re-punched in for Session ${r.data.session_number || 2}! Your earlier work hours are preserved.`);
      await fetchStatus();
      window.dispatchEvent(new Event('attendance_updated'));
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Re-punch-in failed');
    } finally {
      setPunching(false);
    }
  };

  const handleSwitchActivity = async (activityId, note = null) => {
    const prevSnapshot = dataRef.current;
    const optimisticMeta = (prevSnapshot?.available_activities || []).find((a) => a.id === activityId) || { id: activityId, label: activityId };
    const optimisticStartedAt = new Date().toISOString();
    setChangingActivity(true);
    setData((prev) => {
      if (!prev) return prev;
      return {
        ...prev,
        current_activity: activityId,
        current_activity_meta: optimisticMeta,
        current_activity_started_at: optimisticStartedAt,
        current_activity_notes: note ?? null,
      };
    });
    setShowNoteModal(false);
    setActivityNoteInput('');
    setPendingActivity(null);
    try {
      const token = localStorage.getItem('token');
      // Never block activity switch waiting for slow hardware GPS / Nominatim / ipify calls
      const loc = getCachedLocation(300000) || (detectedLocation?.latitude ? detectedLocation : {}) || {};
      const r = await axios.post(`${API}/attendance/activity/change`, {
        activity: activityId,
        notes: note,
        ip_address: loc?.ip_address,
        latitude: loc?.latitude,
        longitude: loc?.longitude,
        accuracy: loc?.accuracy,
        location_label: loc?.location_label,
        maps_url: loc?.maps_url,
      }, { headers: { Authorization: `Bearer ${token}` } });

      const meta = r.data.current_activity_meta || optimisticMeta;
      setData((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          current_activity: r.data.current_activity,
          current_activity_meta: meta,
          current_activity_started_at: r.data.current_activity_started_at,
          current_activity_notes: note ?? null,
          activity_summary: r.data.activity_summary || prev.activity_summary,
          activity_timeline: r.data.activity_timeline || prev.activity_timeline,
          excess_break_minutes: r.data.excess_break_minutes ?? prev.excess_break_minutes,
          personal_work_minutes: r.data.personal_work_minutes ?? prev.personal_work_minutes,
          extra_required_minutes: r.data.extra_required_minutes ?? prev.extra_required_minutes,
          expected_clock_out_at: r.data.expected_clock_out_at ?? prev.expected_clock_out_at,
        };
      });
      toast.success(`Switched to: ${meta.label || activityId}!`, {
        description: r.data.previous_activity ? `Previous: ${r.data.previous_activity} (${r.data.previous_duration_str})` : 'Time is being calculated & audit logged.',
      });
      if (!loc?.latitude) {
        sendLiveLocationPing({ source: 'activity_change', force: false }).catch(() => {});
      }
    } catch (e) {
      if (isNetworkFailure(e)) {
        const today = getTodayIstStr();
        const queued = {
          id: `oq_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
          user_id: prevSnapshot?.log?.user_id || null,
          date: today,
          activity: activityId,
          notes: note ?? null,
          occurred_at: optimisticStartedAt,
          loc: getCachedLocation(300000) || (detectedLocation?.latitude ? detectedLocation : {}) || {},
        };
        const nextQueue = [...readOfflineQueue().filter((q) => q.date === today), queued];
        writeOfflineQueue(nextQueue);
        setOfflineQueueCount(nextQueue.length);
        toast.warning(`Wi-Fi offline — "${optimisticMeta.label || activityId}" saved locally`, {
          description: 'It will auto-sync to your attendance log as soon as internet reconnects.',
          duration: 6000,
        });
      } else {
        if (prevSnapshot) setData(prevSnapshot);
        toast.error(e.response?.data?.detail || 'Failed to switch activity');
      }
    } finally {
      setChangingActivity(false);
    }
  };

  const handleGenerateAiAdvice = async () => {
    setGeneratingAi(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(`${API}/attendance/activity/ai-insights`, {}, {
        headers: { Authorization: `Bearer ${token}` }
      });
      setAiData(r.data?.insights);
      toast.success('✨ AI Efficiency insights updated!');
      await fetchStatus();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to generate AI advice');
    } finally {
      setGeneratingAi(false);
    }
  };

  const handleSaveShift = async () => {
    setSavingShift(true);
    try {
      const token = localStorage.getItem('token');
      const r = await axios.post(
        `${API}/attendance/shifts/select`,
        { shift_id: selectedShiftId, target_week: 'next', notes: shiftNotes },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      toast.success(r.data.message || 'Shift preference updated for next week!');
      if (r.data.manager_notified) {
        toast.info(`📢 Reporting manager (${r.data.manager_notified.name}) has been notified.`);
      }
      const nextWeekStart = r.data?.week_range?.start || data?.next_week_range?.start;
      if (nextWeekStart) {
        localStorage.setItem(`shift_confirmed_${nextWeekStart}`, 'true');
        sessionStorage.removeItem(`shift_prompt_dismissed_${nextWeekStart}`);
      }
      setShowShiftModal(false);
      window.dispatchEvent(new Event('shift_updated'));
      await fetchStatus();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Failed to select shift');
    } finally {
      setSavingShift(false);
    }
  };

  if (loading) {
    return (
      <Card className="p-4 flex items-center justify-center" data-testid="punch-widget-loading">
        <Loader2 className="h-4 w-4 animate-spin text-slate-400" />
      </Card>
    );
  }

  if (!data) return null;

  const status = data.status;
  const log = data.log || {};
  const lateMarks = data.late_marks || { count: 0, deductions: 0, cl_half_days: 0, unpaid_half_days: 0 };
  const allowedGrace = 3; // 3 times a month is ok

  const officeInfo = data?.office_info || LEAMSS_OFFICE;
  const liveOfficeDistance = (detectedLocation?.latitude || detectedLocation?.ip_address)
    ? getOfficeDistanceStatus(detectedLocation.latitude, detectedLocation.longitude, officeInfo, {
        ip: detectedLocation.ip_address,
        accuracy: detectedLocation.accuracy,
      })
    : null;

  const punchInOfficeDistance = (log?.punch_in_lat || log?.punch_in_ip)
    ? getOfficeDistanceStatus(log.punch_in_lat, log.punch_in_lng, officeInfo, {
        ip: log.punch_in_ip,
        accuracy: log.punch_in_accuracy,
      })
    : (log?.punch_in_distance_label ? { label: log.punch_in_distance_label, isAtOffice: log.punch_in_is_at_office } : null);

  const punchOutOfficeDistance = (log?.punch_out_lat || log?.punch_out_ip)
    ? getOfficeDistanceStatus(log.punch_out_lat, log.punch_out_lng, officeInfo, {
        ip: log.punch_out_ip,
        accuracy: log.punch_out_accuracy,
      })
    : (log?.punch_out_distance_label ? { label: log.punch_out_distance_label, isAtOffice: log.punch_out_is_at_office } : null);

  const activeShift = data.active_shift || {
    name: 'Standard Shift',
    start_time: '10:00',
    end_time: '19:00',
    work_hours: 8,
    total_span_hours: 8.0,
    lunch_break_hours: 1,
    late_threshold_minutes: 15,
  };
  const nextShift = data.next_week_shift || {
    name: 'Standard Shift',
    start_time: '10:00',
    end_time: '19:00',
  };
  const saturdayPolicy = data.saturday_policy || 'alternate_saturdays_off';
  const isSatOff = data.is_sat_off_this_week;
  const weeklySummary = data.weekly_summary || null;
  const isMondayPrompt = (Boolean(data.is_monday) || new Date().getDay() === 1) && !data.has_selected_next_week;

  const dismissShiftModal = () => {
    const nextWeekStart = data?.next_week_range?.start;
    if (nextWeekStart) {
      sessionStorage.setItem(`shift_prompt_dismissed_${nextWeekStart}`, 'true');
    }
    setShowShiftModal(false);
  };

  const renderWeeklyBar = () => {
    if (!weeklySummary) return null;
    const weeklyTarget = weeklySummary.weekly_target_hours || 48;
    const pct = Math.min(100, weeklySummary.progress_pct || 0);
    return (
      <div className="mt-3 pt-2.5 border-t border-slate-200/70">
        <div className="flex items-center justify-between text-[11px] flex-wrap gap-1.5 mb-1">
          <span className="text-slate-600 font-medium flex items-center gap-1.5">
            <Clock className="h-3 w-3 text-teal-600" />
            Weekly Progress ({weeklySummary.week_start} — {weeklySummary.week_end}):
            <strong className="text-slate-900 font-mono">{weeklySummary.worked_str} / {weeklyTarget}h 0m</strong>
          </span>
          <div className="flex items-center gap-1.5 flex-wrap">
            {weeklySummary.is_weekly_overtime ? (
              <Badge className="bg-indigo-100 text-indigo-800 border border-indigo-300 text-[10px]">
                +{weeklySummary.weekly_overtime_str} Weekly OT
              </Badge>
            ) : (
              <span className="text-[11px] text-slate-500 font-mono">
                Remaining: {weeklySummary.remaining_str}
              </span>
            )}
            {weeklySummary.daily_overtime_total_minutes > 0 && (
              <Badge className="bg-violet-100 text-violet-800 border border-violet-300 text-[10px]">
                Daily OT Sum: +{weeklySummary.daily_overtime_total_str}
              </Badge>
            )}
          </div>
        </div>
        <div className="h-1.5 bg-slate-200 rounded-full overflow-hidden">
          <div
            className={`h-full transition-all ${weeklySummary.is_weekly_overtime ? 'bg-indigo-600' : weeklySummary.is_weekly_target_met ? 'bg-emerald-500' : 'bg-teal-500'}`}
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>
    );
  };

  const availableShifts = (data?.available_shifts && data.available_shifts.length > 0)
    ? data.available_shifts
    : [
        {
          id: 'shift_standard',
          name: 'Standard Shift',
          start_time: '10:00',
          end_time: '19:00',
          late_threshold_minutes: 15,
          grace_cutoff_time: '10:15',
          total_span_hours: 8.0,
          lunch_break_hours: 1.0,
        },
        {
          id: 'shift_late',
          name: 'Second Shift',
          start_time: '11:00',
          end_time: '20:00',
          late_threshold_minutes: 15,
          grace_cutoff_time: '11:15',
          total_span_hours: 8.0,
          lunch_break_hours: 1.0,
        },
      ];

  const renderShiftBanner = () => (
    <>
      {data.last_auto_punch_out_date && (
        <div className="mt-2.5 p-2.5 rounded-lg bg-amber-50 border border-amber-300 text-[11px] text-amber-950 flex items-center justify-between gap-2 flex-wrap" data-testid="auto-punch-out-banner">
          <span>
            <strong>Auto Punch-Out Recorded ({data.last_auto_punch_out_date} · 11:00 PM):</strong> You did not manually punch out, so the system auto punched you out at 11:00 PM and capped work hours at your Shift End{data.last_auto_punch_out_calc_until ? ` (${fmtTime(data.last_auto_punch_out_calc_until)})` : ''}. Raise your real punch-out time here for HR/Manager verification.
          </span>
          {data.last_auto_punch_out_pending ? (
            <Badge className="bg-sky-100 text-sky-900 border border-sky-300 text-[11px] whitespace-nowrap">
              Real Out Pending Approval
            </Badge>
          ) : (
            <Button
              type="button"
              size="sm"
              onClick={() => openRegModal(data.last_auto_punch_out_date, 'auto_punch_out_correction')}
              className="h-7 px-2.5 text-[11px] bg-amber-600 hover:bg-amber-700 text-white font-semibold whitespace-nowrap"
              data-testid="banner-submit-real-out-btn"
            >
              Submit Real Out Time
            </Button>
          )}
        </div>
      )}
      {data.last_missed_checkout_date && data.last_missed_checkout_date !== data.last_auto_punch_out_date && (
        <div className="mt-2.5 p-2.5 rounded-lg bg-rose-50 border border-rose-300 text-[11px] text-rose-950 flex items-center justify-between gap-2 flex-wrap">
          <span>
            <strong>Missed Check-Out Flagged ({data.last_missed_checkout_date}):</strong> You forgot to punch out on that day. Please submit an attendance regularization.
          </span>
          <Button
            type="button"
            size="sm"
            onClick={() => openRegModal(data.last_missed_checkout_date, 'missed_punch')}
            className="h-7 px-2.5 text-[11px] bg-rose-600 hover:bg-rose-700 text-white font-semibold whitespace-nowrap"
          >
            Raise Regularization
          </Button>
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2 pt-3 mt-3 border-t border-slate-200/80 text-xs">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="text-slate-500 font-medium">Active Shift:</span>
        <Badge variant="outline" className="bg-white border-slate-300 text-slate-800 font-medium flex items-center gap-1">
          <Clock className="h-3 w-3 text-emerald-600" />
          {activeShift.name || `${activeShift.start_time} — ${activeShift.end_time}`}
        </Badge>
        <span className="text-slate-500 font-medium text-[11px] bg-slate-100 px-2 py-0.5 rounded">
          8 hours (1h lunch included) · 15m grace
        </span>
        {isSatOff ? (
          <Badge className="bg-emerald-100 text-emerald-800 hover:bg-emerald-100 border border-emerald-300 text-[11px]">
            ✨ Sat Off This Week (Paid)
          </Badge>
        ) : saturdayPolicy === 'all_saturdays_off' ? (
          <Badge className="bg-emerald-100 text-emerald-800 hover:bg-emerald-100 border border-emerald-300 text-[11px]">
            5-Day Week (Sat/Sun Paid Off)
          </Badge>
        ) : (
          <Badge variant="secondary" className="text-[11px] text-slate-600">
            Sunday Weekly Off (Paid)
          </Badge>
        )}
      </div>

      <div className="flex items-center gap-2">
        {isMondayPrompt && (
          <Badge className="bg-indigo-100 text-indigo-800 border border-indigo-300 text-[11px] animate-pulse">
            Monday: Select Next Week Shift
          </Badge>
        )}
        <span className="text-slate-500 hidden sm:inline">Next Week:</span>
        <Badge variant="outline" className="bg-white text-slate-700 text-xs font-normal">
          {nextShift.start_time && nextShift.end_time ? `${nextShift.start_time} — ${nextShift.end_time}` : (nextShift.name || 'Standard Shift')}
        </Badge>
        <Button
          size="sm"
          variant={isMondayPrompt ? 'default' : 'outline'}
          className={isMondayPrompt
            ? 'h-7 text-xs px-2.5 bg-indigo-600 hover:bg-indigo-700 text-white flex items-center gap-1'
            : 'h-7 text-xs px-2.5 bg-white hover:bg-slate-50 border-slate-300 text-slate-700 flex items-center gap-1'}
          onClick={() => {
            if (onOpenShiftSchedule) {
              onOpenShiftSchedule();
            } else {
              setShowShiftModal(true);
            }
          }}
          data-testid="select-next-shift-btn"
        >
          <Calendar className={`h-3 w-3 ${isMondayPrompt ? 'text-white' : 'text-leamss-teal-600'}`} />
          {isMondayPrompt ? 'Select Next Week Shift' : 'Change Shift'}
        </Button>
      </div>
    </div>
    </>
  );

  return (
    <>
      {/* ────────────────── Not punched ────────────────── */}
      {status === 'not_punched' && (
        <Card className="p-5 border-l-4 border-l-emerald-500 bg-gradient-to-r from-emerald-50 to-white" data-testid="punch-widget-not-punched">
          <div className="flex items-center justify-between flex-wrap gap-4">
            <div className="flex items-center gap-3">
              <div className="w-12 h-12 rounded-full bg-emerald-100 flex items-center justify-center flex-shrink-0">
                <Clock className="h-6 w-6 text-emerald-600" />
              </div>
              <div>
                <p className="text-sm font-semibold text-slate-700">Ready to start your day?</p>
                <p className="text-xs text-slate-500">
                  Shift: <strong>{activeShift.name ? `${activeShift.name} (${activeShift.start_time} — ${activeShift.end_time})` : `${activeShift.start_time} — ${activeShift.end_time}`}</strong> · {activeShift.total_span_hours || activeShift.work_hours || 8} hours daily ({activeShift.lunch_break_hours || 1}h lunch break included) · Grace: {activeShift.late_threshold_minutes || 15} min
                </p>

                {/* Location & Office Distance detection indicator */}
                <div className="flex flex-wrap items-center gap-2 mt-2 text-[11px]">
                  <div className="flex items-center gap-1.5 text-slate-600">
                    <MapPin className="h-3.5 w-3.5 text-rose-500 flex-shrink-0" />
                    {locating ? (
                      <span className="flex items-center gap-1 text-slate-400">
                        <Loader2 className="h-3 w-3 animate-spin text-slate-400" /> Detecting location GPS...
                      </span>
                    ) : detectedLocation?.location_label ? (
                      <span className="text-slate-800 font-medium">
                        {liveOfficeDistance?.isAtOffice
                          ? 'Ladhani Education & Migration Services (Thane HQ)'
                          : detectedLocation.location_label}
                        {detectedLocation.accuracy ? ` (±${detectedLocation.accuracy}m)` : ''}
                      </span>
                    ) : (
                      <span className="text-slate-400">GPS location will be captured automatically</span>
                    )}
                  </div>

                  {liveOfficeDistance && (
                    <Badge
                      variant="outline"
                      className={`text-[10px] font-semibold px-2 py-0.5 flex items-center gap-1 ${
                        liveOfficeDistance.isAtOffice
                          ? 'bg-emerald-100 text-emerald-800 border-emerald-300'
                          : liveOfficeDistance.badgeType === 'near'
                          ? 'bg-amber-100 text-amber-800 border-amber-300'
                          : 'bg-slate-100 text-slate-700 border-slate-300'
                      }`}
                      title={`Target Office: ${officeInfo.name}\n${officeInfo.address}`}
                    >
                      <Building className="h-3 w-3 text-emerald-700" />
                      {liveOfficeDistance.isAtOffice ? '🟢 At Office' : `📍 ${liveOfficeDistance.label}`}
                    </Badge>
                  )}
                  {detectedLocation?.maps_url && (
                    <a
                      href={detectedLocation.maps_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-blue-600 hover:text-blue-800 underline text-[10px] flex items-center gap-0.5 font-medium"
                    >
                      <ExternalLink className="h-2.5 w-2.5" /> Map Pin
                    </a>
                  )}
                </div>

                {lateMarks.count > 0 && (
                  <p className="text-xs text-amber-600 mt-1">
                    ⚠️ {lateMarks.count}/3 late arrivals this month (3 allowed).
                    {lateMarks.count > 3 && ` ${lateMarks.count - 3} arrival(s) beyond 3 adjusted as 0.5 CL / unpaid absence.`}
                  </p>
                )}
              </div>
            </div>
            <div className="flex gap-2 flex-wrap">
              <Button onClick={() => handlePunchIn('office')} disabled={punching} className="bg-emerald-600 hover:bg-emerald-700" data-testid="punch-in-office-btn">
                <LogIn className="h-4 w-4 mr-1.5" /> Punch In (Office)
              </Button>
              <Button onClick={() => handlePunchIn('wfh')} disabled={punching} variant="outline" data-testid="punch-in-wfh-btn">
                <LogIn className="h-4 w-4 mr-1.5" /> WFH
              </Button>
              <Button
                type="button"
                variant="outline"
                onClick={() => openRegModal(data?.last_auto_punch_out_date || data?.today, data?.last_auto_punch_out_date ? 'auto_punch_out_correction' : 'system_error_punch_in')}
                className="border-amber-300 text-amber-900 hover:bg-amber-50"
                data-testid="widget-regularize-btn"
              >
                <FileText className="h-4 w-4 mr-1.5" /> Request Regularization
              </Button>
            </div>
          </div>
          {renderWeeklyBar()}
          {renderShiftBanner()}
        </Card>
      )}

      {/* ────────────────── In progress ────────────────── */}
      {status === 'in_progress' && (() => {
        const elapsed = data.elapsed_minutes || 0;
        const grossElapsed = data.gross_elapsed_minutes ?? elapsed;
        const totalSpan = activeShift.total_span_hours || activeShift.work_hours || data.min_work_hours || 8;
        const lunchBreakHrs = activeShift.lunch_break_hours ?? 1;
        const fullShiftSpanHrs = totalSpan + (data.exclude_meal_break_from_work_hours !== false ? lunchBreakHrs : 0);
        const minRequired = data.min_required_minutes || (totalSpan * 60);
        const actualBreakMins = data.total_break_minutes ?? data.activity_summary?.total_break_minutes ?? 0;
        const halfDayEligible = Boolean(data.half_day_eligible ?? (grossElapsed >= 300));
        const rePunchCount = data.re_punch_count || log?.re_punch_count || 0;
        const progress = Math.min(100, (elapsed / minRequired) * 100);
        const isLate = log.is_late;
        const expectedOut = data.expected_clock_out_at;
        const excessBreakMins = data.excess_break_minutes ?? data.activity_summary?.excess_break_minutes ?? 0;
        const personalWorkMins = data.personal_work_minutes ?? data.activity_summary?.personal_work_minutes ?? 0;
        const extraReqMins = data.extra_required_minutes ?? (excessBreakMins + personalWorkMins);
        const canPunchOut = elapsed >= minRequired;
        const liveOtMinutes = data.overtime_minutes !== undefined
          ? data.overtime_minutes
          : (data.overtime_enabled !== false ? Math.max(0, elapsed - minRequired) : 0);
        const isLiveOvertime = liveOtMinutes > 0;

        return (
          <Card className={`p-5 border-l-4 ${isLate ? 'border-l-amber-500 bg-gradient-to-r from-amber-50 to-white' : 'border-l-emerald-500 bg-gradient-to-r from-emerald-50 to-white'}`} data-testid="punch-widget-in-progress">
            <div className="flex items-start justify-between flex-wrap gap-4">
              <div className="flex-1 min-w-[280px]">
                <div className="flex items-center gap-2 mb-2 flex-wrap">
                  <div className={`w-2 h-2 rounded-full ${isLate ? 'bg-amber-500' : 'bg-emerald-500'} animate-pulse`} />
                  <p className="text-sm font-semibold text-slate-800">
                    {isLate ? `Punched in late at ${fmtTime(log.punch_in_at)}` : `Punched in at ${fmtTime(log.punch_in_at)}`}
                  </p>
                  {log.work_mode && <Badge variant="outline" className="text-xs uppercase">{log.work_mode}</Badge>}
                  {(log.punch_in_location || log.punch_in_lat) && (
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <Badge variant="outline" className="text-xs bg-white text-slate-700 font-medium flex items-center gap-1 shadow-xs">
                        <MapPin className="h-3 w-3 text-rose-500" />
                        <span>{punchInOfficeDistance?.isAtOffice ? 'Ladhani Education & Migration Services (Thane HQ)' : (log.punch_in_location || `${Number(log.punch_in_lat).toFixed(4)}, ${Number(log.punch_in_lng).toFixed(4)}`)}</span>
                        {log.punch_in_accuracy ? <span className="text-[10px] text-slate-400 font-normal">(±{log.punch_in_accuracy}m)</span> : null}
                      </Badge>
                      {(log.punch_in_maps_url || (log.punch_in_lat && log.punch_in_lng)) && (
                        <a
                          href={log.punch_in_maps_url || `https://www.google.com/maps?q=${log.punch_in_lat},${log.punch_in_lng}`}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-[11px] text-blue-600 hover:text-blue-800 underline flex items-center gap-0.5"
                          title="Open exact location in Google Maps"
                        >
                          <ExternalLink className="h-3 w-3" /> Maps
                        </a>
                      )}
                      {log.punch_in_ip && log.punch_in_ip !== '—' && (
                        <Badge variant="secondary" className="text-[10px] font-mono text-slate-500 bg-slate-100 flex items-center gap-1">
                          <Globe className="h-2.5 w-2.5 text-slate-400" />
                          IP: {log.punch_in_ip}
                        </Badge>
                      )}
                      {punchInOfficeDistance && (
                        <Badge
                          variant="outline"
                          className={`text-xs font-semibold px-2 py-0.5 flex items-center gap-1 shadow-xs ${
                            punchInOfficeDistance.isAtOffice
                              ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
                              : 'bg-amber-50 text-amber-800 border-amber-300'
                          }`}
                          title={`Registered Office: ${officeInfo.name}\n${officeInfo.address}`}
                        >
                          <Building className="h-3 w-3 text-emerald-600" />
                          <span>{punchInOfficeDistance.isAtOffice ? '🟢 At Office' : `📍 ${punchInOfficeDistance.label}`}</span>
                        </Badge>
                      )}
                    </div>
                  )}
                  <Badge variant="outline" className="text-xs bg-white text-slate-700 font-medium">
                    {activeShift.name || `${activeShift.start_time} — ${activeShift.end_time}`}
                  </Badge>
                </div>

                {isLate && (
                  <div className="bg-amber-100 border border-amber-300 rounded p-2.5 mb-3" data-testid="late-banner">
                    <p className="text-xs text-amber-900 font-semibold flex items-center gap-1.5">
                      <AlertTriangle className="h-3.5 w-3.5 text-amber-700" /> Late by {log.late_by_minutes} mins (Grace: {activeShift.late_threshold_minutes || 15} min)
                    </p>
                    <p className="text-xs text-amber-800 mt-0.5">
                      Stay until <strong>{fmtTime(expectedOut)}</strong> to complete {totalSpan} hours ({activeShift.lunch_break_hours || 1}h lunch break included).
                    </p>
                    {lateMarks.count === 3 && (
                      <p className="text-xs text-rose-700 mt-1 font-semibold">
                        🚨 3/3 late marks used! Next late arrival will adjust 0.5 day Casual Leave or be treated as unpaid absence.
                      </p>
                    )}
                    {lateMarks.count > 3 && (
                      <p className="text-xs text-rose-700 mt-1 font-semibold">
                        🚨 Arrival #{lateMarks.count} (beyond 3 allowed) was adjusted as half-day (0.5) Casual Leave / unpaid absence.
                      </p>
                    )}
                  </div>
                )}

                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs flex-wrap gap-1">
                    <span className="text-slate-600">
                      Net Work Hours {actualBreakMins > 0 ? `(excl. ${fmtDuration(actualBreakMins)} break)` : `(${fullShiftSpanHrs}h shift: ${totalSpan}h work + ${lunchBreakHrs}h break)`}
                    </span>
                    <div className="flex items-center gap-2 flex-wrap">
                      {rePunchCount > 0 && (
                        <Badge className="bg-sky-100 text-sky-800 border border-sky-300 text-[10px]">
                          Session #{rePunchCount + 1}
                        </Badge>
                      )}
                      {halfDayEligible && !canPunchOut && (
                        <Badge className="bg-orange-100 text-orange-800 border border-orange-300 text-[10px]">
                          ✓ 5h+ Half-Day Eligible
                        </Badge>
                      )}
                      {isLiveOvertime && (
                        <Badge className="bg-indigo-100 text-indigo-800 border border-indigo-300 text-[10px]">
                          +{fmtDuration(liveOtMinutes)} Overtime
                        </Badge>
                      )}
                      <span className="font-bold tabular-nums">{fmtDuration(elapsed)} / {fmtDuration(minRequired)}</span>
                    </div>
                  </div>
                  <div className="h-2 bg-slate-200 rounded overflow-hidden">
                    <div className={`h-full transition-all ${isLiveOvertime ? 'bg-indigo-600' : canPunchOut ? 'bg-emerald-500' : 'bg-amber-500'}`} style={{ width: `${progress}%` }} />
                  </div>
                  <div className="flex items-center justify-between text-xs text-slate-500 flex-wrap gap-1">
                    <span>
                      {isLiveOvertime
                        ? `⏱️ ${totalSpan}h work complete · Working overtime: +${fmtDuration(liveOtMinutes)}`
                        : canPunchOut
                        ? `✅ ${totalSpan}h work complete — you can punch out!`
                        : `${fmtDuration(data.remaining_minutes)} work remaining`}
                    </span>
                    <span className="text-[11px] text-slate-400 font-mono">
                      Shift Span: {fmtDuration(grossElapsed)} / {fmtDuration(fullShiftSpanHrs * 60)} (incl. {actualBreakMins > 0 ? `${fmtDuration(actualBreakMins)} break` : `${lunchBreakHrs}h break`})
                    </span>
                  </div>
                  {extraReqMins > 0 && (
                    <div className="mt-1.5 bg-rose-50 border border-rose-200 rounded px-2.5 py-1.5 text-[11px] text-rose-800 flex items-center gap-1.5 flex-wrap" data-testid="extra-work-required-banner">
                      <AlertTriangle className="h-3.5 w-3.5 text-rose-600 flex-shrink-0" />
                      <span>
                        <strong>+{fmtDuration(extraReqMins)}</strong> added to complete {totalSpan}h working day
                        {' '}({[
                          excessBreakMins > 0 ? `Break >1h: +${fmtDuration(excessBreakMins)}` : null,
                          personalWorkMins > 0 ? `Personal Work: +${fmtDuration(personalWorkMins)}` : null,
                        ].filter(Boolean).join(' · ')})
                        {expectedOut ? <> · Stay until <strong>{fmtTime(expectedOut)}</strong></> : null}
                      </span>
                    </div>
                  )}
                </div>

                <div className="mt-2 flex gap-3 text-xs flex-wrap">
                  <span className="text-slate-500">
                    Late marks this month: <strong className={lateMarks.count >= allowedGrace ? 'text-rose-600' : 'text-slate-700'}>{lateMarks.count}/{allowedGrace}</strong>
                    <span className="text-slate-400 text-[11px] ml-1">(3 allowed per month)</span>
                  </span>
                  {lateMarks.cl_half_days > 0 && (
                    <span className="text-amber-700 font-medium">CL adjusted: {lateMarks.cl_half_days * 0.5} day</span>
                  )}
                  {lateMarks.unpaid_half_days > 0 && (
                    <span className="text-rose-700 font-medium">Unpaid absence: {lateMarks.unpaid_half_days * 0.5} day</span>
                  )}
                </div>

                {/* ── REAL-TIME ACTIVITY / STATUS TRACKER & AUDIT BAR ── */}
                {(() => {
                  const currAct = data.current_activity || 'working';
                  const currActStarted = data.current_activity_started_at || log.punch_in_at;
                  let actMins = 0;
                  if (currActStarted) {
                    try {
                      const s = new Date(currActStarted);
                      actMins = Math.max(0, Math.floor((new Date() - s) / 60000));
                    } catch (_) {}
                  }
                  const actSummary = data.activity_summary || {};
                  const actFmt = actSummary.formatted || {};
                  const ai = aiData || data.ai_efficiency;

                  return (
                    <div className="mt-3.5 pt-3.5 border-t border-slate-200/80 space-y-3">
                      <div className="flex items-center justify-between flex-wrap gap-2">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500 animate-ping inline-block" />
                            Active Status:
                          </span>
                          <Badge className="bg-emerald-600 text-white font-bold text-xs px-2.5 py-0.5 shadow-2xs flex items-center gap-1.5">
                            <Laptop className="h-3.5 w-3.5" />
                            {data.current_activity_meta?.label || (currAct === 'working' ? 'Desk Work / General' : currAct)}
                            <span className="font-normal text-emerald-200 ml-1 font-mono">
                              (active {actMins > 0 ? `${actMins}m` : '<1m'})
                            </span>
                          </Badge>
                          {data.current_activity_notes && (
                            <span className="text-[11px] text-slate-500 italic max-w-xs truncate" title={data.current_activity_notes}>
                              “{data.current_activity_notes}”
                            </span>
                          )}
                          {offlineQueueCount > 0 && (
                            <button
                              type="button"
                              onClick={async () => {
                                const synced = await flushOfflineActivityQueue();
                                if (synced) await fetchStatus();
                                else toast.info('Waiting for internet connection to sync offline status updates.');
                              }}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 text-amber-900 border border-amber-300 text-[10px] font-semibold hover:bg-amber-200 cursor-pointer"
                              title="Offline status updates saved locally; click to sync now"
                            >
                              ⏳ {offlineQueueCount} offline update{offlineQueueCount > 1 ? 's' : ''} pending sync
                            </button>
                          )}
                        </div>

                        <div className="flex items-center gap-2">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setShowAuditModal(true)}
                            className="h-7 text-[11px] bg-white hover:bg-slate-50 border-slate-300 text-slate-700 flex items-center gap-1"
                            data-testid="view-activity-audit-btn"
                          >
                            <History className="h-3 w-3 text-slate-600" />
                            Activity Audit Log ({data.activity_timeline?.length || 0})
                          </Button>

                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setShowAiAdvisor(!showAiAdvisor)}
                            className="h-7 text-[11px] bg-emerald-50 hover:bg-emerald-100 border-emerald-300 text-emerald-800 font-medium flex items-center gap-1"
                            data-testid="toggle-ai-advisor-btn"
                          >
                            <Sparkles className="h-3 w-3 text-emerald-600" />
                            {showAiAdvisor ? 'Hide AI Advice' : 'AI Advisor'}
                            {ai?.score && (
                              <span className="px-1.5 py-0.2 bg-emerald-600 text-white rounded-full text-[10px] font-bold">
                                {ai.score}
                              </span>
                            )}
                          </Button>
                        </div>
                      </div>

                      {/* Quick Switch Buttons */}
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <span className="text-[11px] text-slate-500 font-medium mr-1">Switch to:</span>
                        {[
                          { id: 'working', label: 'Desk Work', icon: Laptop, activeColor: 'bg-emerald-600 text-white border-emerald-600', hoverColor: 'hover:bg-emerald-50 hover:border-emerald-300 text-emerald-800' },
                          { id: 'meeting', label: 'In Meeting', icon: Users, activeColor: 'bg-blue-600 text-white border-blue-600', hoverColor: 'hover:bg-blue-50 hover:border-blue-300 text-blue-800' },
                          { id: 'discussion', label: 'Discussion', icon: MessageSquare, activeColor: 'bg-indigo-600 text-white border-indigo-600', hoverColor: 'hover:bg-indigo-50 hover:border-indigo-300 text-indigo-800' },
                          { id: 'break', label: 'Short Break', icon: Coffee, activeColor: 'bg-slate-700 text-white border-slate-700', hoverColor: 'hover:bg-slate-100 hover:border-slate-300 text-slate-700' },
                          { id: 'long_break', label: 'Lunch Break', icon: Utensils, activeColor: 'bg-orange-600 text-white border-orange-600', hoverColor: 'hover:bg-orange-50 hover:border-orange-300 text-orange-800' },
                          { id: 'client_call', label: 'Client Call', icon: PhoneCall, activeColor: 'bg-amber-600 text-white border-amber-600', hoverColor: 'hover:bg-amber-50 hover:border-amber-300 text-amber-800' },
                          { id: 'training', label: 'Training', icon: BookOpen, activeColor: 'bg-cyan-600 text-white border-cyan-600', hoverColor: 'hover:bg-cyan-50 hover:border-cyan-300 text-cyan-800' },
                          { id: 'personal_work', label: 'Personal Work', icon: User, activeColor: 'bg-rose-600 text-white border-rose-600', hoverColor: 'hover:bg-rose-50 hover:border-rose-300 text-rose-800' },
                          { id: 'other', label: 'Other Work', icon: Clock, activeColor: 'bg-purple-600 text-white border-purple-600', hoverColor: 'hover:bg-purple-50 hover:border-purple-300 text-purple-800' },
                        ].map(act => {
                          const Icon = act.icon;
                          const isSelected = currAct === act.id;
                          return (
                            <button
                              key={act.id}
                              disabled={changingActivity || isSelected}
                              onClick={() => handleSwitchActivity(act.id, null)}
                              className={`h-7 px-2.5 rounded-lg text-[11px] font-medium border flex items-center gap-1.5 transition-all shadow-2xs ${
                                isSelected
                                  ? `${act.activeColor} ring-2 ring-offset-1 ring-slate-400 font-semibold cursor-default scale-102`
                                  : `bg-white text-slate-700 border-slate-200 ${act.hoverColor} active:scale-95 cursor-pointer`
                              }`}
                              title={isSelected ? `Currently in ${act.label}` : `Click to switch immediately to ${act.label}`}
                              data-testid={`activity-btn-${act.id}`}
                            >
                              <Icon className="h-3 w-3" />
                              {act.label}
                              {isSelected && <span className="w-1.5 h-1.5 rounded-full bg-white animate-pulse" />}
                            </button>
                          );
                        })}

                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => {
                            setPendingActivity(currAct);
                            setShowNoteModal(true);
                          }}
                          className="h-7 px-2 text-[10px] text-slate-500 hover:text-slate-800 hover:bg-slate-100 flex items-center gap-1 border border-dashed border-slate-300 rounded-lg"
                          title="Add an optional note / subject to current status"
                          data-testid="add-note-to-activity-btn"
                        >
                          <Plus className="h-3 w-3 text-slate-400" /> Note
                        </Button>

                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => openRegModal(data?.today || getTodayIstStr(), 'activity_correction')}
                          className="h-7 px-2.5 text-[10px] font-semibold text-rose-800 bg-rose-50/80 hover:bg-rose-100 border-rose-300 flex items-center gap-1 rounded-lg"
                          title="Request approval for a missed status (e.g. Personal Work while Wi-Fi was down)"
                          data-testid="missed-status-btn"
                        >
                          <FileText className="h-3 w-3 text-rose-600" /> Missed Status
                        </Button>
                      </div>

                      {/* Time breakdown summary */}
                      <div className="flex items-center gap-2 flex-wrap text-[11px] bg-slate-50/80 p-2 rounded-lg border border-slate-200/70">
                        <span className="font-semibold text-slate-600">Tracked Time:</span>
                        <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                          💼 Desk: <strong>{actFmt.working || '0m'}</strong>
                        </span>
                        <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                          👥 Meeting: <strong>{actFmt.meeting || '0m'}</strong>
                        </span>
                        <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                          💬 Discussion: <strong>{actFmt.discussion || '0m'}</strong>
                        </span>
                        <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                          📞 Calls: <strong>{actFmt.client_call || '0m'}</strong>
                        </span>
                        <span className={`px-2 py-0.5 rounded border font-mono ${excessBreakMins > 0 ? 'bg-amber-50 border-amber-300 text-amber-800' : 'bg-white border-slate-200 text-slate-700'}`}>
                          ☕ Breaks: <strong>{actFmt.total_break || '0m'}</strong>
                          {excessBreakMins > 0 && <span className="ml-1 text-[10px] font-semibold text-rose-700">(+{fmtDuration(excessBreakMins)} over 1h)</span>}
                        </span>
                        <span className={`px-2 py-0.5 rounded border font-mono ${personalWorkMins > 0 ? 'bg-rose-50 border-rose-300 text-rose-800' : 'bg-white border-slate-200 text-slate-700'}`}>
                          👤 Personal: <strong>{actFmt.personal_work || '0m'}</strong>
                        </span>
                      </div>

                      {/* ── AI EFFICIENCY ADVISOR BANNER ── */}
                      {showAiAdvisor && (
                        <div className={`p-4 rounded-xl border transition-all ${
                          ai?.is_good
                            ? 'bg-gradient-to-r from-emerald-50/70 via-white to-emerald-50/40 border-emerald-300'
                            : 'bg-gradient-to-r from-amber-50/70 via-white to-amber-50/40 border-amber-300'
                        }`} data-testid="ai-efficiency-advisor-banner">
                          <div className="flex items-start justify-between flex-wrap gap-2">
                            <div className="flex items-center gap-2">
                              <div className={`w-7 h-7 rounded-lg flex items-center justify-center ${ai?.is_good ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-700'}`}>
                                <Sparkles className="h-4 w-4" />
                              </div>
                              <div>
                                <div className="flex items-center gap-2 flex-wrap">
                                  <span className="text-xs font-bold text-slate-900">
                                    AI Workforce Efficiency Advisor
                                  </span>
                                  {ai?.performance_rate ? (
                                    <Badge className={`font-bold text-[10px] px-2 py-0.5 border ${
                                      ai.performance_rate === 'good' ? 'bg-emerald-600 text-white border-emerald-700' :
                                      ai.performance_rate === 'fair' ? 'bg-sky-600 text-white border-sky-700' :
                                      ai.performance_rate === 'needs_improvement' ? 'bg-amber-600 text-white border-amber-700' :
                                      'bg-rose-600 text-white border-rose-700'
                                    }`}>
                                      {ai.performance_rate === 'good' ? `🌟 Performance Rate: Good (${ai.score}/100)` :
                                       ai.performance_rate === 'fair' ? `⚖️ Performance Rate: Fair (${ai.score}/100)` :
                                       ai.performance_rate === 'needs_improvement' ? `⚠️ Performance Rate: Needs Improvement (${ai.score}/100)` :
                                       `🚨 Performance Rate: Poor (${ai.score}/100)`}
                                    </Badge>
                                  ) : ai?.score ? (
                                    <Badge className={ai.is_good ? 'bg-emerald-600 text-white font-bold text-[10px]' : 'bg-amber-600 text-white font-bold text-[10px]'}>
                                      {ai.is_good ? `🌟 Performance Rate: Good (${ai.score}/100)` : `⚠️ Performance Rate: Needs Adjustment (${ai.score}/100)`}
                                    </Badge>
                                  ) : null}
                                </div>
                                <p className="text-[11px] text-slate-600 font-medium mt-0.5">
                                  {ai?.headline || 'Workforce efficiency analysis based on your live activity breakdown'}
                                </p>
                              </div>
                            </div>

                            <Button
                              size="sm"
                              variant="outline"
                              onClick={handleGenerateAiAdvice}
                              disabled={generatingAi}
                              className="h-7 text-[11px] bg-white border-slate-300 text-slate-700 hover:bg-slate-50 shadow-2xs"
                            >
                              <Sparkles className={`h-3 w-3 mr-1 ${generatingAi ? 'animate-spin text-emerald-600' : 'text-emerald-600'}`} />
                              {generatingAi ? 'Analyzing...' : 'Refresh AI Advice'}
                            </Button>
                          </div>

                          {ai ? (
                            <div className="mt-3 pt-3 border-t border-slate-200/60 space-y-2.5">
                              {/* Summary sentence */}
                              <p className="text-xs text-slate-700 leading-relaxed">
                                {ai.summary}
                              </p>

                              {/* Time Stats Distribution Bar */}
                              <div className="p-2.5 bg-white/80 rounded-lg border border-slate-200/80 space-y-1.5">
                                <div className="flex items-center justify-between text-[11px] text-slate-600">
                                  <span className="font-semibold flex items-center gap-1">
                                    <Clock className="h-3 w-3 text-slate-500" /> Time Distribution Stats:
                                  </span>
                                  <span className="font-mono text-slate-500">
                                    Productive: <strong>{actFmt.total_productive || '0m'}</strong> · Total: <strong>{actFmt.total_active || '0m'}</strong>
                                  </span>
                                </div>

                                {ai.time_stats ? (
                                  <div className="space-y-1">
                                    <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden flex shadow-inner">
                                      {ai.time_stats.working_percentage > 0 && (
                                        <div style={{ width: `${ai.time_stats.working_percentage}%` }} className="bg-emerald-500 h-full transition-all" title={`Desk Work: ${ai.time_stats.working_percentage}% (${ai.time_stats.working_formatted})`} />
                                      )}
                                      {ai.time_stats.meeting_percentage > 0 && (
                                        <div style={{ width: `${ai.time_stats.meeting_percentage}%` }} className="bg-blue-500 h-full transition-all" title={`In Meeting: ${ai.time_stats.meeting_percentage}% (${ai.time_stats.meeting_formatted})`} />
                                      )}
                                      {ai.time_stats.discussion_percentage > 0 && (
                                        <div style={{ width: `${ai.time_stats.discussion_percentage}%` }} className="bg-indigo-500 h-full transition-all" title={`Discussion: ${ai.time_stats.discussion_percentage}% (${ai.time_stats.discussion_formatted})`} />
                                      )}
                                      {ai.time_stats.break_percentage > 0 && (
                                        <div style={{ width: `${ai.time_stats.break_percentage}%` }} className="bg-amber-400 h-full transition-all" title={`Breaks: ${ai.time_stats.break_percentage}% (${ai.time_stats.break_formatted})`} />
                                      )}
                                    </div>
                                    <div className="flex items-center gap-2 flex-wrap text-[10px] text-slate-600 font-mono">
                                      <span className="flex items-center gap-1">
                                        <span className="w-2 h-2 rounded-full bg-emerald-500 inline-block" /> Desk: <strong>{ai.time_stats.working_percentage}%</strong> ({ai.time_stats.working_formatted})
                                      </span>
                                      <span className="flex items-center gap-1">
                                        <span className="w-2 h-2 rounded-full bg-blue-500 inline-block" /> Meeting: <strong>{ai.time_stats.meeting_percentage}%</strong> ({ai.time_stats.meeting_formatted})
                                      </span>
                                      <span className="flex items-center gap-1">
                                        <span className="w-2 h-2 rounded-full bg-indigo-500 inline-block" /> Discussion: <strong>{ai.time_stats.discussion_percentage}%</strong> ({ai.time_stats.discussion_formatted})
                                      </span>
                                      <span className="flex items-center gap-1">
                                        <span className="w-2 h-2 rounded-full bg-amber-400 inline-block" /> Breaks: <strong>{ai.time_stats.break_percentage}%</strong> ({ai.time_stats.break_formatted})
                                      </span>
                                    </div>
                                  </div>
                                ) : (
                                  <div className="flex items-center gap-2 flex-wrap text-[10px] text-slate-600 font-mono">
                                    <span>Desk: <strong>{actFmt.working || '0m'}</strong></span>
                                    <span>· Meeting: <strong>{actFmt.meeting || '0m'}</strong></span>
                                    <span>· Discussion: <strong>{actFmt.discussion || '0m'}</strong></span>
                                    <span>· Breaks: <strong>{actFmt.total_break || '0m'}</strong></span>
                                  </div>
                                )}
                              </div>

                              {/* Suggestions Grid: Only shown if suggestions are needed! */}
                              {ai.show_suggestions && (ai.focus_more?.length > 0 || ai.do_less?.length > 0) ? (
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 mt-2">
                                  {/* Focus More */}
                                  {ai.focus_more?.length > 0 && (
                                    <div className="bg-emerald-50/60 p-2.5 rounded-lg border border-emerald-200">
                                      <p className="text-[11px] font-bold text-emerald-950 uppercase tracking-wide flex items-center gap-1 mb-1.5">
                                        <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> What To Focus More On:
                                      </p>
                                      <ul className="space-y-1 text-xs text-emerald-900">
                                        {ai.focus_more.map((item, idx) => (
                                          <li key={idx} className="flex items-start gap-1.5 leading-snug">
                                            <span className="text-emerald-600 font-bold">•</span>
                                            <span>{item}</span>
                                          </li>
                                        ))}
                                      </ul>
                                    </div>
                                  )}

                                  {/* Do Less */}
                                  {ai.do_less?.length > 0 && (
                                    <div className="bg-amber-50/60 p-2.5 rounded-lg border border-amber-200">
                                      <p className="text-[11px] font-bold text-amber-950 uppercase tracking-wide flex items-center gap-1 mb-1.5">
                                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" /> What To Do Less Of:
                                      </p>
                                      <ul className="space-y-1 text-xs text-amber-900">
                                        {ai.do_less.map((item, idx) => (
                                          <li key={idx} className="flex items-start gap-1.5 leading-snug">
                                            <span className="text-amber-600 font-bold">•</span>
                                            <span>{item}</span>
                                          </li>
                                        ))}
                                      </ul>
                                    </div>
                                  )}
                                </div>
                              ) : (
                                <div className="mt-2 p-2.5 bg-emerald-50/70 border border-emerald-200 rounded-lg flex items-center gap-2 text-xs text-emerald-900 font-medium">
                                  <CheckCircle2 className="h-4 w-4 text-emerald-600 flex-shrink-0" />
                                  <span>Everything is Good! No adjustment suggestions needed — work allocation is balanced and on-track.</span>
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="mt-2 text-xs text-slate-500 flex items-center justify-between">
                              <span>Click "Refresh AI Advice" to evaluate today's time distribution and get focus recommendations.</span>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })()}
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => openRegModal(data?.last_auto_punch_out_date || data?.today, data?.last_auto_punch_out_date ? 'auto_punch_out_correction' : 'system_error_punch_in')}
                  className="border-amber-300 text-amber-900 bg-white hover:bg-amber-50 text-xs"
                  data-testid="widget-regularize-in-progress-btn"
                >
                  <FileText className="h-3.5 w-3.5 mr-1.5" /> Request Regularization
                </Button>
                <Button onClick={() => handlePunchOut(false)} disabled={punching} className={canPunchOut ? 'bg-emerald-600 hover:bg-emerald-700' : 'bg-slate-600 hover:bg-slate-700'} data-testid="punch-out-btn">
                  <LogOut className="h-4 w-4 mr-1.5" /> Punch Out
                </Button>
              </div>
            </div>
            {renderWeeklyBar()}
            {renderShiftBanner()}
          </Card>
        );
      })()}

      {/* ────────────────── Completed ────────────────── */}
      {status === 'completed' && (() => {
        const totalMins = log.total_minutes || 0;
        const grossMins = log.gross_minutes ?? data.gross_minutes ?? totalMins;
        const totalSpan = activeShift.total_span_hours || activeShift.work_hours || 8;
        const wasLate = log.is_late;
        const isHalfDay = Boolean(log.status === 'half_day' || log.is_half_day || data.is_half_day);
        const rePunchCount = data.re_punch_count ?? log.re_punch_count ?? 0;
        const otMins = log.overtime_minutes ?? data.overtime_minutes ?? 0;
        const isOt = Boolean(log.is_overtime ?? data.is_overtime ?? (otMins > 0));
        return (
          <Card className={`p-5 border-l-4 ${isHalfDay ? 'border-l-orange-500 bg-gradient-to-r from-orange-50/70 to-white' : 'border-l-slate-400 bg-gradient-to-r from-slate-50 to-white'}`} data-testid="punch-widget-completed">
            <div className="flex items-start justify-between flex-wrap gap-4">
              <div className="flex items-center gap-3">
                <div className={`w-12 h-12 rounded-full flex items-center justify-center flex-shrink-0 ${isHalfDay ? 'bg-orange-100' : 'bg-slate-100'}`}>
                  <CheckCircle2 className={`h-6 w-6 ${isHalfDay ? 'text-orange-600' : 'text-emerald-600'}`} />
                </div>
                <div>
                  <p className="text-sm font-semibold text-slate-800">
                    {isHalfDay ? "Today's attendance: Half Day (0.5 Day)" : "Today's attendance complete"}
                  </p>
                  <p className="text-xs text-slate-500">
                    {fmtTime(log.punch_in_at)} — {fmtTime(log.punch_out_at)}
                    {' · '}<strong>{fmtDuration(totalMins)}</strong> net ({fmtDuration(grossMins)} incl. break · Target: {totalSpan}h work)
                  </p>
                  <div className="flex gap-2 mt-1.5 flex-wrap items-center">
                    <Badge variant="outline" className="text-xs bg-white text-slate-700 font-medium">
                      {activeShift.name || `${activeShift.start_time} — ${activeShift.end_time}`}
                    </Badge>
                    {isHalfDay && (
                      <Badge className="bg-orange-100 text-orange-800 border border-orange-300 text-xs font-semibold" data-testid="half-day-badge">
                        Half Day (0.5d · ≥5h incl. break)
                      </Badge>
                    )}
                    {rePunchCount > 0 && (
                      <Badge className="bg-sky-100 text-sky-800 border border-sky-300 text-xs">
                        {rePunchCount + 1} Sessions Today
                      </Badge>
                    )}
                    {wasLate && <Badge className="bg-amber-100 text-amber-800 text-xs">Late {log.late_by_minutes}m</Badge>}
                    {log.short_hours && !isHalfDay && <Badge className="bg-rose-100 text-rose-800 text-xs">Short Hours (&lt;5h incl. break)</Badge>}
                    {log.auto_punched_out && (
                      <Badge className="bg-amber-100 text-amber-900 border border-amber-300 text-xs" title={log.auto_punch_out_reason || 'Auto punched out at 11:00 PM; work hours capped at Shift End'}>
                        Auto Punch-Out (11:00 PM · Calc: Shift End{log.calculated_until_at ? ` ${fmtTime(log.calculated_until_at)}` : ''})
                      </Badge>
                    )}
                    {log.punch_out_regularized && (
                      <Badge className="bg-sky-100 text-sky-900 border border-sky-300 text-xs">
                        Real Out Regularized{log.original_auto_punched_out ? ' (Auto was 11:00 PM)' : ''}
                      </Badge>
                    )}
                    {log.punch_in_regularized && (
                      <Badge className="bg-purple-100 text-purple-900 border border-purple-300 text-xs">
                        Punch-In Regularized
                      </Badge>
                    )}
                    {isOt && otMins > 0 && (
                      <Badge className="bg-indigo-100 text-indigo-800 border border-indigo-300 text-xs">
                        +{fmtDuration(otMins)} Overtime
                      </Badge>
                    )}
                    {log.work_mode && <Badge variant="outline" className="text-xs uppercase">{log.work_mode}</Badge>}
                    {(log.punch_in_location || log.punch_in_lat) && (
                      <div className="flex items-center gap-1.5 flex-wrap">
                        <Badge variant="outline" className="text-xs bg-white text-slate-700 font-medium flex items-center gap-1 shadow-xs">
                          <MapPin className="h-3 w-3 text-rose-500" />
                          <span>In: {punchInOfficeDistance?.isAtOffice ? 'Ladhani Education & Migration Services (Thane HQ)' : (log.punch_in_location || `${Number(log.punch_in_lat).toFixed(4)}, ${Number(log.punch_in_lng).toFixed(4)}`)}</span>
                          {log.punch_in_accuracy ? <span className="text-[10px] text-slate-400 font-normal">(±{log.punch_in_accuracy}m)</span> : null}
                        </Badge>
                        {(log.punch_in_maps_url || (log.punch_in_lat && log.punch_in_lng)) && (
                          <a
                            href={log.punch_in_maps_url || `https://www.google.com/maps?q=${log.punch_in_lat},${log.punch_in_lng}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-[11px] text-blue-600 hover:text-blue-800 underline flex items-center gap-0.5"
                            title="Open exact punch-in location in Google Maps"
                          >
                            <ExternalLink className="h-3 w-3" /> In Map
                          </a>
                        )}
                        {log.punch_in_ip && log.punch_in_ip !== '—' && (
                          <Badge variant="secondary" className="text-[10px] font-mono text-slate-500 bg-slate-100 flex items-center gap-1">
                            <Globe className="h-2.5 w-2.5 text-slate-400" />
                            IP: {log.punch_in_ip}
                          </Badge>
                        )}
                        {punchInOfficeDistance && (
                          <Badge
                            variant="outline"
                            className={`text-xs font-semibold px-2 py-0.5 flex items-center gap-1 shadow-xs ${
                              punchInOfficeDistance.isAtOffice
                                ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
                                : 'bg-amber-50 text-amber-800 border-amber-300'
                            }`}
                            title={`Registered Office: ${officeInfo.name}\n${officeInfo.address}`}
                          >
                            <Building className="h-3 w-3 text-emerald-600" />
                            <span>{punchInOfficeDistance.isAtOffice ? '🟢 At Office' : `📍 ${punchInOfficeDistance.label}`}</span>
                          </Badge>
                        )}
                      </div>
                    )}
                    {(log.punch_out_location || log.punch_out_lat) && (
                      <div className="flex items-center gap-1.5 flex-wrap" data-testid="punch-out-location-completed">
                        <Badge variant="outline" className="text-xs bg-white text-slate-700 font-medium flex items-center gap-1 shadow-xs">
                          <MapPin className="h-3 w-3 text-indigo-500" />
                          <span>Out: {punchOutOfficeDistance?.isAtOffice ? 'Ladhani Education & Migration Services (Thane HQ)' : (log.punch_out_location || `${Number(log.punch_out_lat).toFixed(4)}, ${Number(log.punch_out_lng).toFixed(4)}`)}</span>
                          {log.punch_out_accuracy ? <span className="text-[10px] text-slate-400 font-normal">(±{log.punch_out_accuracy}m)</span> : null}
                        </Badge>
                        {(log.punch_out_maps_url || (log.punch_out_lat && log.punch_out_lng)) && (
                          <a
                            href={log.punch_out_maps_url || `https://www.google.com/maps?q=${log.punch_out_lat},${log.punch_out_lng}`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-[11px] text-blue-600 hover:text-blue-800 underline flex items-center gap-0.5"
                            title="Open exact punch-out location in Google Maps"
                          >
                            <ExternalLink className="h-3 w-3" /> Out Map
                          </a>
                        )}
                        {log.punch_out_ip && log.punch_out_ip !== '—' && (
                          <Badge variant="secondary" className="text-[10px] font-mono text-slate-500 bg-slate-100 flex items-center gap-1">
                            <Globe className="h-2.5 w-2.5 text-slate-400" />
                            Out IP: {log.punch_out_ip}
                          </Badge>
                        )}
                        {punchOutOfficeDistance && (
                          <Badge
                            variant="outline"
                            className={`text-xs font-semibold px-2 py-0.5 flex items-center gap-1 shadow-xs ${
                              punchOutOfficeDistance.isAtOffice
                                ? 'bg-emerald-50 text-emerald-800 border-emerald-300'
                                : 'bg-amber-50 text-amber-800 border-amber-300'
                            }`}
                          >
                            <Building className="h-3 w-3 text-emerald-600" />
                            <span>{punchOutOfficeDistance.isAtOffice ? '🟢 Out At Office' : `📍 Out: ${punchOutOfficeDistance.label}`}</span>
                          </Badge>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            </div>

            {/* ── COMPLETED ACTIVITY BREAKDOWN & AI EFFICIENCY ADVISOR ── */}
            {(() => {
              const actSummary = data.activity_summary || log.activity_summary || {};
              const actFmt = actSummary.formatted || {};
              const ai = aiData || data.ai_efficiency || log.ai_efficiency;

              return (
                <div className="mt-4 pt-3.5 border-t border-slate-200/80 space-y-3">
                  <div className="flex items-center justify-between flex-wrap gap-2">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-bold text-slate-800 flex items-center gap-1.5">
                        <span className="w-2.5 h-2.5 rounded-full bg-slate-400 inline-block" />
                        Completed Day Breakdown:
                      </span>
                      <Badge variant="outline" className="text-xs bg-slate-100 text-slate-700 font-mono">
                        Productive: {actFmt.total_productive || '0m'} · Breaks: {actFmt.total_break || '0m'}
                      </Badge>
                    </div>

                    <div className="flex items-center gap-2 flex-wrap">
                      <Button
                        size="sm"
                        onClick={handleRePunchIn}
                        disabled={punching}
                        className="h-7 text-[11px] bg-emerald-600 hover:bg-emerald-700 text-white flex items-center gap-1 shadow-2xs"
                        data-testid="re-punch-in-btn"
                        title="Punch back in to continue working today"
                      >
                        <LogIn className="h-3 w-3" />
                        {punching ? 'Punching...' : 'Re-Punch In'}
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => openRegModal(log?.date || data?.today, log?.auto_punched_out ? 'auto_punch_out_correction' : 'wrong_time')}
                        className="h-7 text-[11px] bg-white hover:bg-amber-50 border-amber-300 text-amber-900 flex items-center gap-1 shadow-2xs"
                        data-testid="widget-regularize-completed-btn"
                      >
                        <FileText className="h-3 w-3 text-amber-600" />
                        Raise Regularization
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setShowAuditModal(true)}
                        className="h-7 text-[11px] bg-white hover:bg-slate-50 border-slate-300 text-slate-700 flex items-center gap-1 shadow-2xs"
                        data-testid="view-completed-activity-audit-btn"
                      >
                        <History className="h-3 w-3 text-slate-600" />
                        Activity Audit Log ({data.activity_timeline?.length || log.activity_timeline?.length || 0})
                      </Button>

                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => setShowAiAdvisor(!showAiAdvisor)}
                        className="h-7 text-[11px] bg-emerald-50 hover:bg-emerald-100 border-emerald-300 text-emerald-800 font-medium flex items-center gap-1 shadow-2xs"
                        data-testid="toggle-completed-ai-advisor-btn"
                      >
                        <Sparkles className="h-3 w-3 text-emerald-600" />
                        {showAiAdvisor ? 'Hide AI Advice' : 'AI Advisor'}
                        {ai?.score && (
                          <span className="px-1.5 py-0.2 bg-emerald-600 text-white rounded-full text-[10px] font-bold">
                            {ai.score}
                          </span>
                        )}
                      </Button>
                    </div>
                  </div>

                  {/* Time breakdown summary */}
                  <div className="flex items-center gap-2 flex-wrap text-[11px] bg-slate-50/80 p-2.5 rounded-lg border border-slate-200/70">
                    <span className="font-semibold text-slate-600">Tracked Time:</span>
                    <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                      💼 Desk: <strong>{actFmt.working || '0m'}</strong>
                    </span>
                    <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                      👥 Meeting: <strong>{actFmt.meeting || '0m'}</strong>
                    </span>
                    <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                      💬 Discussion: <strong>{actFmt.discussion || '0m'}</strong>
                    </span>
                    <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                      📞 Calls: <strong>{actFmt.client_call || '0m'}</strong>
                    </span>
                    <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                      ☕ Short Break: <strong>{actFmt.break || '0m'}</strong>
                    </span>
                    <span className="bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-700 font-mono">
                      🍽️ Lunch: <strong>{actFmt.long_break || '0m'}</strong>
                    </span>
                    <span className={`px-2 py-0.5 rounded border font-mono ${(actSummary.personal_work_minutes || 0) > 0 ? 'bg-rose-50 border-rose-300 text-rose-800' : 'bg-white border-slate-200 text-slate-700'}`}>
                      👤 Personal: <strong>{actFmt.personal_work || '0m'}</strong>
                    </span>
                  </div>

                  {/* AI Advisor Banner */}
                  {showAiAdvisor && (
                    <div className={`p-4 rounded-xl border transition-all ${
                      ai?.is_good
                        ? 'bg-gradient-to-r from-emerald-50/70 via-white to-emerald-50/40 border-emerald-300'
                        : 'bg-gradient-to-r from-amber-50/70 via-white to-amber-50/40 border-amber-300'
                    }`} data-testid="ai-efficiency-advisor-completed-banner">
                      <div className="flex items-start justify-between flex-wrap gap-2">
                        <div className="flex items-center gap-2">
                          <div className={`w-7 h-7 rounded-lg flex items-center justify-center ${ai?.is_good ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-700'}`}>
                            <Sparkles className="h-4 w-4" />
                          </div>
                          <div>
                            <div className="flex items-center gap-2 flex-wrap">
                              <span className="text-xs font-bold text-slate-900">
                                AI Workforce Efficiency Advisor
                              </span>
                              {ai?.performance_rate ? (
                                <Badge className={`font-bold text-[10px] px-2 py-0.5 border ${
                                  ai.performance_rate === 'good' ? 'bg-emerald-600 text-white border-emerald-700' :
                                  ai.performance_rate === 'fair' ? 'bg-sky-600 text-white border-sky-700' :
                                  ai.performance_rate === 'needs_improvement' ? 'bg-amber-600 text-white border-amber-700' :
                                  'bg-rose-600 text-white border-rose-700'
                                }`}>
                                  {ai.performance_rate === 'good' ? `🌟 Performance Rate: Good (${ai.score}/100)` :
                                   ai.performance_rate === 'fair' ? `⚖️ Performance Rate: Fair (${ai.score}/100)` :
                                   ai.performance_rate === 'needs_improvement' ? `⚠️ Performance Rate: Needs Improvement (${ai.score}/100)` :
                                   `🚨 Performance Rate: Poor (${ai.score}/100)`}
                                </Badge>
                              ) : ai?.score ? (
                                <Badge className={ai.is_good ? 'bg-emerald-600 text-white font-bold text-[10px]' : 'bg-amber-600 text-white font-bold text-[10px]'}>
                                  {ai.is_good ? `🌟 Performance Rate: Good (${ai.score}/100)` : `⚠️ Performance Rate: Needs Adjustment (${ai.score}/100)`}
                                </Badge>
                              ) : null}
                            </div>
                            <p className="text-[11px] text-slate-600 font-medium mt-0.5">
                              {ai?.headline || 'Day efficiency analysis based on recorded activity breakdown'}
                            </p>
                          </div>
                        </div>

                        <Button
                          size="sm"
                          variant="outline"
                          onClick={handleGenerateAiAdvice}
                          disabled={generatingAi}
                          className="h-7 text-[11px] bg-white border-slate-300 text-slate-700 hover:bg-slate-50 shadow-2xs"
                        >
                          <Sparkles className={`h-3 w-3 mr-1 ${generatingAi ? 'animate-spin text-emerald-600' : 'text-emerald-600'}`} />
                          {generatingAi ? 'Analyzing...' : 'Refresh AI Advice'}
                        </Button>
                      </div>

                      {ai && (
                        <div className="mt-3 pt-3 border-t border-slate-200/60 space-y-2.5">
                          <p className="text-xs text-slate-700 leading-relaxed">
                            {ai.summary}
                          </p>

                          {/* Time Stats Distribution Bar */}
                          <div className="p-2.5 bg-white/80 rounded-lg border border-slate-200/80 space-y-1.5">
                            <div className="flex items-center justify-between text-[11px] text-slate-600">
                              <span className="font-semibold flex items-center gap-1">
                                <Clock className="h-3 w-3 text-slate-500" /> Time Distribution Stats:
                              </span>
                              <span className="font-mono text-slate-500">
                                Productive: <strong>{actFmt.total_productive || '0m'}</strong> · Total: <strong>{actFmt.total_active || '0m'}</strong>
                              </span>
                            </div>

                            {ai.time_stats ? (
                              <div className="space-y-1">
                                <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden flex shadow-inner">
                                  {ai.time_stats.working_percentage > 0 && (
                                    <div style={{ width: `${ai.time_stats.working_percentage}%` }} className="bg-emerald-500 h-full transition-all" title={`Desk Work: ${ai.time_stats.working_percentage}% (${ai.time_stats.working_formatted})`} />
                                  )}
                                  {ai.time_stats.meeting_percentage > 0 && (
                                    <div style={{ width: `${ai.time_stats.meeting_percentage}%` }} className="bg-blue-500 h-full transition-all" title={`In Meeting: ${ai.time_stats.meeting_percentage}% (${ai.time_stats.meeting_formatted})`} />
                                  )}
                                  {ai.time_stats.discussion_percentage > 0 && (
                                    <div style={{ width: `${ai.time_stats.discussion_percentage}%` }} className="bg-indigo-500 h-full transition-all" title={`Discussion: ${ai.time_stats.discussion_percentage}% (${ai.time_stats.discussion_formatted})`} />
                                  )}
                                  {ai.time_stats.break_percentage > 0 && (
                                    <div style={{ width: `${ai.time_stats.break_percentage}%` }} className="bg-amber-400 h-full transition-all" title={`Breaks: ${ai.time_stats.break_percentage}% (${ai.time_stats.break_formatted})`} />
                                  )}
                                </div>
                                <div className="flex items-center gap-2 flex-wrap text-[10px] text-slate-600 font-mono">
                                  <span className="flex items-center gap-1">
                                    <span className="w-2 h-2 rounded-full bg-emerald-500 inline-block" /> Desk: <strong>{ai.time_stats.working_percentage}%</strong> ({ai.time_stats.working_formatted})
                                  </span>
                                  <span className="flex items-center gap-1">
                                    <span className="w-2 h-2 rounded-full bg-blue-500 inline-block" /> Meeting: <strong>{ai.time_stats.meeting_percentage}%</strong> ({ai.time_stats.meeting_formatted})
                                  </span>
                                  <span className="flex items-center gap-1">
                                    <span className="w-2 h-2 rounded-full bg-indigo-500 inline-block" /> Discussion: <strong>{ai.time_stats.discussion_percentage}%</strong> ({ai.time_stats.discussion_formatted})
                                  </span>
                                  <span className="flex items-center gap-1">
                                    <span className="w-2 h-2 rounded-full bg-amber-400 inline-block" /> Breaks: <strong>{ai.time_stats.break_percentage}%</strong> ({ai.time_stats.break_formatted})
                                  </span>
                                </div>
                              </div>
                            ) : (
                              <div className="flex items-center gap-2 flex-wrap text-[10px] text-slate-600 font-mono">
                                <span>Desk: <strong>{actFmt.working || '0m'}</strong></span>
                                <span>· Meeting: <strong>{actFmt.meeting || '0m'}</strong></span>
                                <span>· Discussion: <strong>{actFmt.discussion || '0m'}</strong></span>
                                <span>· Breaks: <strong>{actFmt.total_break || '0m'}</strong></span>
                              </div>
                            )}
                          </div>

                          {/* Suggestions Grid: Only shown if suggestions are needed! */}
                          {ai.show_suggestions && (ai.focus_more?.length > 0 || ai.do_less?.length > 0) ? (
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 mt-2">
                              {/* Focus More */}
                              {ai.focus_more?.length > 0 && (
                                <div className="bg-emerald-50/60 p-2.5 rounded-lg border border-emerald-200">
                                  <p className="text-[11px] font-bold text-emerald-950 uppercase tracking-wide flex items-center gap-1 mb-1.5">
                                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> What To Focus More On:
                                  </p>
                                  <ul className="space-y-1 text-xs text-emerald-900">
                                    {ai.focus_more.map((item, idx) => (
                                      <li key={idx} className="flex items-start gap-1.5 leading-snug">
                                        <span className="text-emerald-600 font-bold">•</span>
                                        <span>{item}</span>
                                      </li>
                                    ))}
                                  </ul>
                                </div>
                              )}

                              {/* Do Less */}
                              {ai.do_less?.length > 0 && (
                                <div className="bg-amber-50/60 p-2.5 rounded-lg border border-amber-200">
                                  <p className="text-[11px] font-bold text-amber-950 uppercase tracking-wide flex items-center gap-1 mb-1.5">
                                    <AlertTriangle className="h-3.5 w-3.5 text-amber-600" /> What To Do Less Of:
                                  </p>
                                  <ul className="space-y-1 text-xs text-amber-900">
                                    {ai.do_less.map((item, idx) => (
                                      <li key={idx} className="flex items-start gap-1.5 leading-snug">
                                        <span className="text-amber-600 font-bold">•</span>
                                        <span>{item}</span>
                                      </li>
                                    ))}
                                  </ul>
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="mt-2 p-2.5 bg-emerald-50/70 border border-emerald-200 rounded-lg flex items-center gap-2 text-xs text-emerald-900 font-medium">
                              <CheckCircle2 className="h-4 w-4 text-emerald-600 flex-shrink-0" />
                              <span>Everything is Good! No adjustment suggestions needed — completed day was balanced and efficient.</span>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })()}
            {renderWeeklyBar()}
            {renderShiftBanner()}
          </Card>
        );
      })()}

      {/* ────────────────── Next Week Shift Modal ────────────────── */}
      {showShiftModal && (
        <div className="fixed inset-0 bg-black/60 flex items-center justify-center z-50 p-4" onClick={dismissShiftModal}>
          <Card className="max-w-lg w-full p-6 bg-white space-y-4 shadow-xl" onClick={(e) => e.stopPropagation()} data-testid="shift-selector-modal">
            <div className="flex items-start justify-between border-b border-slate-100 pb-3">
              <div>
                <h2 className="text-lg font-bold text-slate-900 flex items-center gap-2">
                  <Calendar className="h-5 w-5 text-emerald-600" /> Select Next Week&apos;s Shift
                </h2>
                <p className="text-xs text-slate-500 mt-1">
                  {data?.next_week_range?.start && (
                    <span>For week <strong>{data.next_week_range.start}</strong> to <strong>{data.next_week_range.end}</strong> · </span>
                  )}
                  Required: <strong>8 hours per day</strong> (48 hours/week, 1 hour lunch break included). Late mark grace is <strong>15 minutes</strong>.
                </p>
              </div>
            </div>

            <div className="space-y-3 pt-1 max-h-[380px] overflow-y-auto pr-1">
              {availableShifts.map((s) => {
                const isSelected = selectedShiftId === s.id;
                const graceCutoff = s.grace_cutoff_time || `${s.start_time} + ${s.late_threshold_minutes || 15}m`;
                const spanHrs = s.total_span_hours || s.work_hours || 8.0;
                const lunchHrs = s.lunch_break_hours || 1.0;
                return (
                  <label
                    key={s.id}
                    className={`flex items-start gap-3 p-3.5 rounded-lg border cursor-pointer transition-all ${
                      isSelected
                        ? 'border-emerald-500 bg-emerald-50/60 ring-1 ring-emerald-500'
                        : 'border-slate-200 hover:bg-slate-50'
                    }`}
                    onClick={() => setSelectedShiftId(s.id)}
                    data-testid={`shift-option-${s.id}`}
                  >
                    <div className={`w-5 h-5 rounded-full border flex items-center justify-center mt-0.5 ${
                      isSelected ? 'border-emerald-600 bg-emerald-600 text-white' : 'border-slate-300'
                    }`}>
                      {isSelected && <Check className="h-3 w-3 stroke-[3]" />}
                    </div>
                    <div className="flex-1">
                      <div className="flex items-center justify-between gap-2 flex-wrap">
                        <p className="font-semibold text-sm text-slate-900">{s.name}</p>
                        <Badge className={`${isSelected ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-800'} hover:bg-emerald-100 text-xs font-mono`}>
                          {s.start_time} — {s.end_time}
                        </Badge>
                      </div>
                      <p className="text-xs text-slate-600 mt-1">
                        • <strong>{spanHrs} hours total span ({lunchHrs}h lunch break included)</strong>
                      </p>
                      <p className="text-xs text-slate-600">
                        • <strong>{s.late_threshold_minutes || 15} min grace:</strong> late mark applies after <strong>{graceCutoff}</strong>
                      </p>
                    </div>
                  </label>
                );
              })}

              <div className="bg-amber-50 border border-amber-200 rounded p-2.5 text-xs text-amber-900 flex items-start gap-2">
                <Info className="h-4 w-4 text-amber-700 mt-0.5 flex-shrink-0" />
                <div>
                  <p className="font-semibold text-amber-950">Late Mark Policy</p>
                  <p className="text-[11px] text-amber-800 mt-0.5">
                    <strong>3 times a month is OK</strong>. Beyond 3 late mark arrivals, each arrival is adjusted as <strong>half day (0.5) of Casual Leave</strong>. Only if no leave balance is available is the time treated as <strong>unpaid absence (LWP)</strong>.
                  </p>
                </div>
              </div>

              <div>
                <label className="text-xs font-semibold text-slate-700 uppercase">Optional Note for Manager</label>
                <input
                  type="text"
                  value={shiftNotes}
                  onChange={(e) => setShiftNotes(e.target.value)}
                  placeholder="e.g., Client sync or commute timing preference"
                  className="w-full mt-1 px-3 py-2 border rounded text-xs text-slate-800"
                />
              </div>

              <div className="bg-slate-50 border border-slate-200 rounded p-2.5 text-xs text-slate-600 flex items-start gap-2">
                <Send className="h-4 w-4 text-emerald-600 mt-0.5 flex-shrink-0" />
                <div>
                  <p className="font-semibold text-slate-800">Automatic Reporting Manager Update</p>
                  <p className="text-[11px] text-slate-500 mt-0.5">
                    Your reporting manager and HR admin will be notified automatically with your selection. Weekly off days (Sundays and authorized Saturdays) are monthly paid leaves (no salary cut).
                  </p>
                </div>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <Button variant="outline" size="sm" onClick={dismissShiftModal}>
                Cancel
              </Button>
              <Button size="sm" className="bg-emerald-600 hover:bg-emerald-700" onClick={handleSaveShift} disabled={savingShift}>
                {savingShift ? 'Saving...' : 'Confirm Next Week Shift'}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* ── ACTIVITY SWITCH WITH OPTIONAL NOTE DIALOG ── */}
      {showNoteModal && pendingActivity && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs animate-in fade-in duration-100">
          <Card className="w-full max-w-md p-5 bg-white shadow-xl rounded-xl space-y-4 border-slate-200">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="w-8 h-8 rounded-lg bg-emerald-100 text-emerald-700 flex items-center justify-center font-bold">
                  🔄
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    Switch Activity: {pendingActivity.replace('_', ' ').toUpperCase()}
                  </h3>
                  <p className="text-[11px] text-slate-500">
                    Time for this activity will be tracked and audit logged.
                  </p>
                </div>
              </div>
              <button
                onClick={() => {
                  setShowNoteModal(false);
                  setPendingActivity(null);
                  setActivityNoteInput('');
                }}
                className="text-slate-400 hover:text-slate-600"
              >
                ✕
              </button>
            </div>

            <div>
              <label className="text-xs font-semibold text-slate-700">
                Optional Note / Meeting Subject / Task
              </label>
              <input
                type="text"
                value={activityNoteInput}
                onChange={(e) => setActivityNoteInput(e.target.value)}
                placeholder="e.g., Client Consultation - 189 Visa, or Sprint Standup"
                className="w-full mt-1.5 px-3 py-2 border rounded-lg text-xs text-slate-800 outline-none focus:border-emerald-500"
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    handleSwitchActivity(pendingActivity, activityNoteInput.trim() || null);
                  }
                }}
              />
              <p className="text-[10px] text-slate-400 mt-1">
                Press Enter or click "Switch Activity" below.
              </p>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setShowNoteModal(false);
                  setPendingActivity(null);
                  setActivityNoteInput('');
                }}
                className="text-xs"
              >
                Cancel
              </Button>
              <Button
                size="sm"
                className="bg-emerald-600 hover:bg-emerald-700 text-xs text-white"
                onClick={() => handleSwitchActivity(pendingActivity, activityNoteInput.trim() || null)}
                disabled={changingActivity}
              >
                {changingActivity ? 'Switching...' : 'Switch Activity'}
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* ── INLINE ATTENDANCE REGULARIZATION MODAL ── */}
      {showRegModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60" onClick={() => setShowRegModal(false)}>
          <Card className="w-full max-w-md p-5 bg-white shadow-xl rounded-2xl space-y-3 border border-slate-200" onClick={(e) => e.stopPropagation()} data-testid="widget-regularize-modal">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-slate-900 flex items-center gap-1.5">
                <FileText className="h-4 w-4 text-amber-600" /> Request Attendance Regularization
              </h3>
              <button type="button" onClick={() => setShowRegModal(false)} className="text-slate-400 hover:text-slate-600 text-sm">✕</button>
            </div>
            <div className="space-y-3 text-xs">
              <div>
                <label className="font-semibold text-slate-700 uppercase">Date</label>
                <input
                  type="date"
                  value={regDate}
                  max={getTodayIstStr()}
                  onChange={(e) => setRegDate(e.target.value)}
                  className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                />
              </div>
              <div>
                <label className="font-semibold text-slate-700 uppercase">Issue Type</label>
                <select
                  value={regType}
                  onChange={(e) => setRegType(e.target.value)}
                  className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white"
                >
                  <option value="activity_correction">Missed Status / Activity Update (e.g. Wi-Fi Down / Personal Work)</option>
                  <option value="auto_punch_out_correction">Auto Punch-Out (11:00 PM) — Enter Real Out Time</option>
                  <option value="system_error_punch_in">Technical / System Error on Punch In</option>
                  <option value="system_error">Technical / System Error (In &amp; Out)</option>
                  <option value="missed_punch">Missed punch / Forgot to punch</option>
                  <option value="wrong_time">Wrong punch time</option>
                  <option value="lwp_dispute">LWP dispute (was on duty)</option>
                </select>
              </div>
              {regType === 'activity_correction' && (
                <div className="space-y-2 bg-rose-50/50 border border-rose-200 rounded-xl p-3">
                  <div>
                    <label className="font-semibold text-slate-700 uppercase">Status / Activity *</label>
                    <select
                      value={regActivity}
                      onChange={(e) => setRegActivity(e.target.value)}
                      className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white"
                    >
                      <option value="personal_work">Personal Work (Non-Working)</option>
                      <option value="break">Tea / Short Break</option>
                      <option value="long_break">Lunch / Long Break</option>
                      <option value="meeting">In Meeting</option>
                      <option value="discussion">Discussion / Collab</option>
                      <option value="client_call">Client Call / Consultation</option>
                      <option value="training">Training / Learning</option>
                      <option value="working">Desk Work / General</option>
                      <option value="other">Other Work</option>
                    </select>
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="font-semibold text-slate-700 uppercase">From Time *</label>
                      <input
                        type="time"
                        value={regActStart}
                        onChange={(e) => setRegActStart(e.target.value)}
                        className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white"
                      />
                    </div>
                    <div>
                      <label className="font-semibold text-slate-700 uppercase">To Time *</label>
                      <input
                        type="time"
                        value={regActEnd}
                        onChange={(e) => setRegActEnd(e.target.value)}
                        className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm bg-white"
                      />
                    </div>
                  </div>
                  <p className="text-[11px] text-rose-900">
                    Your live punch-in session will not be interrupted. Once approved, Personal Work or excess breaks automatically adjust your shift requirement.
                  </p>
                </div>
              )}
              <div className="grid grid-cols-2 gap-3">
                {['missed_punch', 'wrong_time', 'system_error_punch_in', 'system_error'].includes(regType) && (
                  <div className={regType === 'system_error_punch_in' ? 'col-span-2' : ''}>
                    <label className="font-semibold text-slate-700 uppercase">
                      {regType === 'system_error_punch_in' ? 'Real Punch In *' : 'Punch In (optional)'}
                    </label>
                    <input
                      type="time"
                      value={regPunchIn}
                      onChange={(e) => setRegPunchIn(e.target.value)}
                      className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                    />
                  </div>
                )}
                {['missed_punch', 'wrong_time', 'auto_punch_out_correction', 'system_error'].includes(regType) && (
                  <div className={regType === 'auto_punch_out_correction' ? 'col-span-2' : ''}>
                    <label className="font-semibold text-slate-700 uppercase">
                      {regType === 'auto_punch_out_correction' ? 'Real Punch Out *' : 'Punch Out (optional)'}
                    </label>
                    <input
                      type="time"
                      value={regPunchOut}
                      onChange={(e) => setRegPunchOut(e.target.value)}
                      className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                    />
                  </div>
                )}
              </div>
              <div>
                <label className="font-semibold text-slate-700 uppercase">
                  Reason <span className="text-slate-400">(min 10 chars)</span>
                </label>
                <textarea
                  value={regReason}
                  onChange={(e) => setRegReason(e.target.value)}
                  rows={3}
                  placeholder="Describe the real punch time or technical error..."
                  className="w-full mt-1 px-3 py-2 border border-slate-200 rounded-lg text-sm"
                />
              </div>
              <p className="text-[11px] text-slate-500">
                Original system/auto 11:00 PM records remain preserved in the Manager &amp; Admin audit trail.
              </p>
              <div className="flex justify-end gap-2 pt-1">
                <Button type="button" variant="outline" size="sm" onClick={() => setShowRegModal(false)}>Cancel</Button>
                <Button type="button" size="sm" onClick={handleSubmitRegularization} disabled={regSubmitting || regReason.trim().length < 10} className="bg-emerald-600 hover:bg-emerald-700 text-white">
                  {regSubmitting ? 'Submitting...' : 'Submit Request'}
                </Button>
              </div>
            </div>
          </Card>
        </div>
      )}

      {/* ── ACTIVITY AUDIT & AI ADVISOR MODAL ── */}
      {showAuditModal && (
        <ActivityAuditModal
          isOpen={showAuditModal}
          onClose={() => setShowAuditModal(false)}
          userId={data?.log?.user_id}
          userName={data?.log?.user_name}
          employeeId={null}
          department={null}
          initialDate={data?.today}
        />
      )}
    </>
  );
}
