import { useEffect, useRef, useState, useCallback } from 'react';
import { useLocation } from 'react-router-dom';
import axios from 'axios';
import { calculateDistanceMeters } from '../../utils/officeLocation';
import { sendLiveLocationPing } from '../../utils/liveLocationTracker';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const PUBLIC_PREFIXES = [
  '/login',
  '/start',
  '/eligibility',
  '/calculator',
  '/points-calculator',
  '/free-assessment',
  '/atlas',
  '/upload-resume',
  '/resume',
  '/cockpit/resume',
  '/client-portal',
  '/forgot-password',
  '/reset-password',
  '/magic',
  '/shared-estimate',
  '/pre-assess',
  '/info-sheet',
  '/scorecard',
  '/visa-compare',
  '/proposal',
  '/vendor/accept-invite',
];

function isInternalStaffSession() {
  try {
    const token = localStorage.getItem('token');
    // Skip when logged out or when an admin is impersonating another employee
    if (!token || localStorage.getItem('admin_token')) return false;
    const u = JSON.parse(localStorage.getItem('user') || '{}');
    const ut = String(u.user_type || u.role || '').toLowerCase();
    if (ut === 'client' || ut === 'partner' || ut === 'vendor') return false;
    return true;
  } catch (_) {
    return false;
  }
}

/**
 * Silently sends fresh live GPS checkpoints every 2 minutes + on movement (>= 50m)
 * across ALL authenticated workspace routes whenever an employee is punched in.
 */
export default function SilentLocationTracker() {
  const location = useLocation();
  const [punchedIn, setPunchedIn] = useState(false);
  const lastStatusCheckRef = useRef(0);
  const lastWatchCoordsRef = useRef(null);

  const path = location?.pathname || '/';
  const isPublicPath =
    path === '/' || PUBLIC_PREFIXES.some((p) => path.startsWith(p));

  const checkAttendanceStatus = useCallback(
    async (force = false) => {
      if (isPublicPath || !isInternalStaffSession()) {
        setPunchedIn(false);
        return;
      }
      const now = Date.now();
      if (!force && now - lastStatusCheckRef.current < 60 * 1000) return;
      lastStatusCheckRef.current = now;
      try {
        const token = localStorage.getItem('token');
        const st = await axios.get(`${API}/attendance/current-status`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        setPunchedIn(st.data?.status === 'in_progress');
      } catch (_) {}
    },
    [isPublicPath]
  );

  useEffect(() => {
    checkAttendanceStatus(false);
  }, [path, checkAttendanceStatus]);

  useEffect(() => {
    const onAttendanceChanged = () => checkAttendanceStatus(true);
    window.addEventListener('attendance_updated', onAttendanceChanged);
    const statusPoll = setInterval(() => checkAttendanceStatus(true), 2 * 60 * 1000);
    return () => {
      window.removeEventListener('attendance_updated', onAttendanceChanged);
      clearInterval(statusPoll);
    };
  }, [checkAttendanceStatus]);

  useEffect(() => {
    if (!punchedIn || isPublicPath || !isInternalStaffSession()) return undefined;

    const initTimer = setTimeout(() => {
      sendLiveLocationPing({ source: 'periodic' });
    }, 3000);

    const interval = setInterval(() => {
      sendLiveLocationPing({ source: 'periodic' });
    }, 2 * 60 * 1000);

    const onVisibleOrFocus = () => {
      if (document.visibilityState === 'visible') {
        sendLiveLocationPing({ source: 'periodic' });
      }
    };
    document.addEventListener('visibilitychange', onVisibleOrFocus);
    window.addEventListener('focus', onVisibleOrFocus);

    let watchId = null;
    if (typeof navigator !== 'undefined' && navigator.geolocation?.watchPosition) {
      watchId = navigator.geolocation.watchPosition(
        (pos) => {
          const lat = pos.coords.latitude;
          const lng = pos.coords.longitude;
          const prev = lastWatchCoordsRef.current;
          const moved = prev
            ? calculateDistanceMeters(prev.lat, prev.lng, lat, lng)
            : null;
          if (!prev || (moved != null && moved >= 50)) {
            lastWatchCoordsRef.current = { lat, lng };
            sendLiveLocationPing({ source: 'watch', coords: pos.coords });
          }
        },
        () => {},
        { enableHighAccuracy: true, maximumAge: 30000, timeout: 15000 }
      );
    }

    return () => {
      clearTimeout(initTimer);
      clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisibleOrFocus);
      window.removeEventListener('focus', onVisibleOrFocus);
      if (watchId != null && navigator.geolocation?.clearWatch) {
        navigator.geolocation.clearWatch(watchId);
      }
    };
  }, [punchedIn, isPublicPath]);

  return null;
}
