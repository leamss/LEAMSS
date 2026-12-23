import axios from 'axios';

const BACKEND_URL =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');

/**
 * Records a portal logout event in backend audit logs before clearing local auth token.
 * Safe and non-blocking (times out quickly and swallows errors so logout always succeeds).
 */
export async function recordPortalLogout(source = 'portal_web') {
  try {
    const token = localStorage.getItem('token');
    if (!token) return;
    await axios.post(
      `${BACKEND_URL}/api/auth/logout`,
      { source },
      {
        headers: { Authorization: `Bearer ${token}` },
        timeout: 2500,
      }
    );
  } catch (_) {
    // Never block user logout on network error
  }
}
