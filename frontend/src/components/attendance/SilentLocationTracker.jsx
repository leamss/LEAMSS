import { useEffect, useRef } from 'react';
import { useLocation } from 'react-router-dom';
import axios from 'axios';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const reverseGeocode = async (lat, lng) => {
  try {
    const res = await fetch(
      `https://nominatim.openstreetmap.org/reverse?format=json&lat=${lat}&lon=${lng}&zoom=18&addressdetails=1`,
      { headers: { 'Accept-Language': 'en' }, signal: AbortSignal.timeout(4500) }
    );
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

const captureFreshGps = () =>
  new Promise((resolve) => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) return resolve(null);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = pos.coords.latitude;
        const lng = pos.coords.longitude;
        const accuracy = Math.round(pos.coords.accuracy || 0);
        const [label, ip] = await Promise.all([reverseGeocode(lat, lng), getPublicIp()]);
        resolve({
          latitude: lat,
          longitude: lng,
          accuracy,
          location_label: label,
          ip_address: ip,
          maps_url: `https://www.google.com/maps?q=${lat},${lng}`,
        });
      },
      () => resolve(null),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 }
    );
  });

/**
 * Silently sends live GPS checkpoints every 5 minutes across ALL workspace routes
 * (CRM, Cases, Sales, Tasks, Attendance, Home) whenever an employee is actively punched in.
 */
export default function SilentLocationTracker() {
  const location = useLocation();
  const lastPingMsRef = useRef(0);
  const inFlightRef = useRef(false);

  useEffect(() => {
    const path = location?.pathname || '';
    const isPublic = ['/login', '/client-portal', '/forgot-password', '/reset-password', '/magic', '/shared-estimate', '/pre-assess', '/info-sheet', '/scorecard'].some((p) =>
      path.startsWith(p)
    );
    if (isPublic) return;

    const runCheckAndPing = async () => {
      if (inFlightRef.current) return;
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return;
      const nowMs = Date.now();
      if (lastPingMsRef.current > 0 && nowMs - lastPingMsRef.current < 180000) return;

      const token = localStorage.getItem('token');
      if (!token) return;
      try {
        const u = JSON.parse(localStorage.getItem('user') || '{}');
        const ut = String(u.user_type || u.role || '').toLowerCase();
        if (ut === 'client' || ut === 'partner') return;
      } catch (_) {}

      inFlightRef.current = true;
      try {
        const st = await axios.get(`${API}/attendance/current-status`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (st.data?.status !== 'in_progress') return;
        const loc = await captureFreshGps();
        if (!loc?.latitude) return;
        await axios.post(
          `${API}/attendance/location-ping`,
          { ...loc, source: 'periodic' },
          { headers: { Authorization: `Bearer ${token}` } }
        );
        lastPingMsRef.current = Date.now();
      } catch (_) {
      } finally {
        inFlightRef.current = false;
      }
    };

    const initTimer = setTimeout(() => runCheckAndPing(), 6000);
    const interval = setInterval(() => runCheckAndPing(), 5 * 60 * 1000);
    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        runCheckAndPing();
      }
    };
    document.addEventListener('visibilitychange', onVisible);

    return () => {
      clearTimeout(initTimer);
      clearInterval(interval);
      document.removeEventListener('visibilitychange', onVisible);
    };
  }, [location?.pathname]);

  return null;
}
