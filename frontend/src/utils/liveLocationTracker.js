import axios from 'axios';
import { calculateDistanceMeters } from './officeLocation';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');
const API = `${BACKEND_URL}/api`;

const DEVICE_ID_KEY = 'leamss_device_session_id';
const IP_CACHE_TTL_MS = 2 * 60 * 1000;
const PING_COOLDOWN_MS = 45 * 1000;

let cachedIp = null;
let cachedIpAt = 0;
let lastGeocode = null; // { lat, lng, label }
let lastLocationPayload = null;
let lastLocationAt = 0;
let inFlightPing = null;
let lastPingAttemptAt = 0;

/**
 * Returns a persistent per-browser-profile identifier so admins can distinguish
 * pings coming from different computers/browsers while logged into the same account.
 */
export function getDeviceSessionId() {
  try {
    let id = localStorage.getItem(DEVICE_ID_KEY);
    if (!id) {
      id = `dev_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem(DEVICE_ID_KEY, id);
    }
    return id;
  } catch (_) {
    return null;
  }
}

export function getCachedLocation(maxAgeMs = 120000) {
  if (!lastLocationPayload || lastLocationPayload.latitude == null) return null;
  if (Date.now() - lastLocationAt > maxAgeMs) return null;
  return { ...lastLocationPayload };
}

/**
 * High-precision street/building reverse geocoding via OpenStreetMap Nominatim zoom=18,
 * with a 30m movement cache to avoid redundant lookups when stationary.
 */
export async function reverseGeocode(lat, lng, timeoutMs = 2500) {
  if (
    lastGeocode &&
    calculateDistanceMeters(lastGeocode.lat, lastGeocode.lng, lat, lng) < 30
  ) {
    return lastGeocode.label;
  }
  try {
    const res = await fetch(
      `https://nominatim.openstreetmap.org/reverse?format=json&lat=${lat}&lon=${lng}&zoom=18&addressdetails=1`,
      {
        headers: { 'Accept-Language': 'en' },
        signal: AbortSignal.timeout(timeoutMs),
      }
    );
    if (res.ok) {
      const d = await res.json();
      const addr = d.address || {};
      const street = [addr.house_number, addr.road || addr.pedestrian || addr.street]
        .filter(Boolean)
        .join(' ');
      const locality =
        addr.suburb || addr.neighbourhood || addr.city_district || addr.residential || '';
      const city =
        addr.city || addr.town || addr.village || addr.county || addr.state_district || '';
      const state = addr.state || '';
      const pin = addr.postcode ? `(${addr.postcode})` : '';
      const parts = [street, locality, city, state, pin].filter(Boolean);
      const label =
        parts.length > 0
          ? parts.join(', ')
          : d.display_name
          ? d.display_name.split(',').slice(0, 3).join(', ').trim()
          : `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
      lastGeocode = { lat, lng, label };
      return label;
    }
  } catch (_) {}
  return `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
}

/**
 * Fetches client public IP (cached briefly so network switches are caught promptly).
 */
export async function getPublicIp(force = false, timeoutMs = 1200) {
  const now = Date.now();
  if (!force && cachedIp && now - cachedIpAt < IP_CACHE_TTL_MS) {
    return cachedIp;
  }
  try {
    const res = await fetch('https://api.ipify.org?format=json', {
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (res.ok) {
      const d = await res.json();
      if (d?.ip) {
        cachedIp = d.ip;
        cachedIpAt = now;
        return d.ip;
      }
    }
  } catch (_) {}
  return cachedIp;
}

/**
 * Formats a GeolocationPosition into the attendance payload structure.
 */
export async function buildLocationPayloadFromCoords(
  coords,
  { forceIpRefresh = false, reverseGeocodeTimeout = 2500, ipTimeout = 1200 } = {}
) {
  const lat = coords.latitude;
  const lng = coords.longitude;
  const accuracy = Math.round(coords.accuracy || 0);
  const [label, ip] = await Promise.all([
    reverseGeocode(lat, lng, reverseGeocodeTimeout),
    getPublicIp(forceIpRefresh, ipTimeout),
  ]);
  const payload = {
    latitude: lat,
    longitude: lng,
    accuracy,
    location_label: label,
    ip_address: ip,
    maps_url: `https://www.google.com/maps?q=${lat},${lng}`,
    device_session_id: getDeviceSessionId(),
  };
  lastLocationPayload = payload;
  lastLocationAt = Date.now();
  return payload;
}

/**
 * Fast location acquisition for interactive actions (punch-in, punch-out).
 * Uses bounded GPS/geocode/IP timeouts so clicks never freeze for 15-20s.
 */
export function acquireQuickLocation({
  gpsTimeout = 3000,
  maximumAge = 20000,
  reverseGeocodeTimeout = 1200,
  ipTimeout = 900,
  forceIpRefresh = false,
} = {}) {
  return new Promise((resolve) => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      return resolve({});
    }
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      resolve(val);
    };
    const guard = setTimeout(() => finish({}), gpsTimeout + 250);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        clearTimeout(guard);
        try {
          const payload = await buildLocationPayloadFromCoords(pos.coords, {
            forceIpRefresh,
            reverseGeocodeTimeout,
            ipTimeout,
          });
          finish(payload);
        } catch (_) {
          finish({});
        }
      },
      () => {
        clearTimeout(guard);
        finish({});
      },
      { enableHighAccuracy: true, timeout: gpsTimeout, maximumAge }
    );
  });
}

/**
 * Acquires fresh GPS coordinates (maximumAge: 0). Returns {} if GPS is unavailable or denied.
 * Never returns stale cached coordinates.
 */
export function acquireFreshLocation({ timeout = 10000, forceIpRefresh = false } = {}) {
  return new Promise((resolve) => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      return resolve({});
    }
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          const payload = await buildLocationPayloadFromCoords(pos.coords, { forceIpRefresh });
          resolve(payload);
        } catch (_) {
          resolve({});
        }
      },
      (err) => {
        console.warn('Geolocation error / permission:', err?.message);
        resolve({});
      },
      { enableHighAccuracy: true, timeout, maximumAge: 0 }
    );
  });
}

/**
 * Sends a deduplicated live location ping using ONLY freshly acquired GPS coordinates.
 * Skips when impersonating another user (admin_token present) or when GPS is unavailable.
 */
export async function sendLiveLocationPing({
  source = 'periodic',
  coords = null,
  force = false,
} = {}) {
  if (typeof window === 'undefined') return null;
  const token = localStorage.getItem('token');
  // Never emit the impersonating admin's physical GPS as the employee's live location
  if (!token || localStorage.getItem('admin_token')) return null;

  const now = Date.now();
  if (!force && inFlightPing) return inFlightPing;
  if (!force && now - lastPingAttemptAt < PING_COOLDOWN_MS) return null;

  lastPingAttemptAt = now;
  inFlightPing = (async () => {
    try {
      const loc = coords
        ? await buildLocationPayloadFromCoords(coords, { forceIpRefresh: false })
        : await acquireFreshLocation({ forceIpRefresh: false });

      if (loc?.latitude == null || loc?.longitude == null) {
        return { recorded: false, reason: 'no_fresh_gps' };
      }

      const r = await axios.post(
        `${API}/attendance/location-ping`,
        {
          ...loc,
          source,
        },
        { headers: { Authorization: `Bearer ${token}` } }
      );
      if (r.data?.recorded || r.data?.refreshed) {
        window.dispatchEvent(
          new CustomEvent('live_location_ping_sent', { detail: { loc, response: r.data } })
        );
      }
      return r.data;
    } catch (_) {
      return null;
    } finally {
      inFlightPing = null;
    }
  })();

  return inFlightPing;
}
