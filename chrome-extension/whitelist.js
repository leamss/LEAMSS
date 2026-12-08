/**
 * LEAMSS Vault Auto-Fill — Canonical Government Portal Domain Whitelist
 *
 * Mirrors backend/core/vault_autofill_whitelist.py.
 * Runs in MV3 Service Worker, injected Content Script, Popup, and Node.js tests.
 * ZERO persistent storage, ZERO clipboard usage.
 */
(function (root) {
  'use strict';

  const WHITELISTED_GOV_PORTAL_HOSTS = new Set([
    // Australia — Federal & Assessing Bodies
    'online.immi.gov.au',
    'skillselect.gov.au',
    'immi.homeaffairs.gov.au',
    'www.vetassess.com.au',
    'vetassess.com.au',
    'portal.vetassess.com.au',
    'www.acs.org.au',
    'portal.acs.org.au',
    'portal.engineersaustralia.org.au',
    'myportal.engineersaustralia.org.au',
    // Australia — State & Territory Portals
    'liveinmelbourne.vic.gov.au',
    'migration.wa.gov.au',
    'migration.qld.gov.au',
    'migration.sa.gov.au',
    'www.nsw.gov.au',
    'canberrayourfuture.com.au',
    'migration.tas.gov.au',
    'theterritory.com.au',
    // Canada
    'portal-portail.apps.cic.gc.ca',
    'ircc.canada.ca',
    'onlineservices-servicesenligne.cic.gc.ca',
    'clegc-gckey.gc.ca',
    'www.wes.org',
    'applications.wes.org',
    // UK / NZ / US
    'apply-to-visit-or-stay-in-the-uk.homeoffice.gov.uk',
    'online.immigration.govt.nz',
    'my.uscis.gov',
  ]);

  const EXPLICITLY_BLOCKED_HOSTS = new Set([
    'google.com',
    'www.google.com',
    'mail.google.com',
    'docs.google.com',
    'drive.google.com',
    'keep.google.com',
    'web.whatsapp.com',
    'whatsapp.com',
    'www.whatsapp.com',
    'api.whatsapp.com',
    'chatgpt.com',
    'chat.openai.com',
    'web.telegram.org',
    'telegram.org',
    'slack.com',
    'app.slack.com',
    'teams.microsoft.com',
    'pastebin.com',
    'notion.so',
    'www.notion.so',
    'facebook.com',
    'www.facebook.com',
    'x.com',
    'twitter.com',
  ]);

  const ALLOWED_LEAMSS_PORTAL_ORIGINS = new Set([
    'http://localhost:3000',
    'https://app.leamss.com',
  ]);

  const ALLOWED_LEAMSS_API_ORIGINS = new Set([
    'http://localhost:8001',
    'https://api.leamss.com',
  ]);

  const LOCAL_STAGING_TEST_ORIGIN = 'http://localhost:8001';
  const LOCAL_STAGING_TEST_PATH = '/api/case-workspace/vault/autofill-test-portal';

  function isIpLiteral(hostname) {
    // IPv4 check
    if (/^\d{1,3}(\.\d{1,3}){3}$/.test(hostname)) {
      return true;
    }
    // IPv6 check (bracketed or raw)
    if (hostname.includes(':') || hostname.startsWith('[')) {
      return true;
    }
    return false;
  }

  function validateGovPortalUrl(urlString, options) {
    const allowOriginOnly = Boolean(options && options.allowOriginOnly);

    if (!urlString || typeof urlString !== 'string') {
      return { valid: false, origin: '', reason: 'Portal URL is missing.' };
    }

    const trimmed = urlString.trim();
    if (!trimmed || /[\s\x00-\x1f]/.test(trimmed)) {
      return { valid: false, origin: '', reason: 'Portal URL contains invalid whitespace or control characters.' };
    }

    let parsed;
    try {
      parsed = new URL(trimmed);
    } catch (_err) {
      return { valid: false, origin: '', reason: 'Malformed portal URL.' };
    }

    const protocol = (parsed.protocol || '').toLowerCase();
    const blockedProtocols = new Set(['file:', 'javascript:', 'data:', 'about:', 'blob:', 'chrome:', 'chrome-extension:']);
    if (blockedProtocols.has(protocol)) {
      return {
        valid: false,
        origin: '',
        reason: `Blocked protocol "${protocol}" — autofill is prohibited on local files, Notepad, or browser internals.`,
      };
    }

    if (parsed.username || parsed.password) {
      return { valid: false, origin: '', reason: 'URLs containing embedded credentials are blocked.' };
    }

    const hostname = (parsed.hostname || '').toLowerCase();
    if (!hostname) {
      return { valid: false, origin: '', reason: 'Portal URL has no hostname.' };
    }

    if (hostname.endsWith('.')) {
      return { valid: false, origin: '', reason: 'Trailing-dot hostnames are not permitted.' };
    }

    if (hostname.includes('xn--')) {
      return { valid: false, origin: '', reason: 'Punycode / internationalized lookalike domains are blocked.' };
    }

    if (
      EXPLICITLY_BLOCKED_HOSTS.has(hostname) ||
      hostname.endsWith('.google.com') ||
      hostname.endsWith('.whatsapp.com') ||
      hostname.endsWith('.telegram.org') ||
      hostname.endsWith('.openai.com')
    ) {
      return {
        valid: false,
        origin: '',
        reason: `Domain "${hostname}" is explicitly blocked. Autofill is prohibited on Google, WhatsApp, and messaging/note sites.`,
      };
    }

    // Local staging test portal (http://localhost:8001/api/case-workspace/vault/autofill-test-portal)
    if (hostname === 'localhost' && parsed.port === '8001' && protocol === 'http:') {
      if (allowOriginOnly || (parsed.pathname || '').startsWith(LOCAL_STAGING_TEST_PATH)) {
        return { valid: true, origin: LOCAL_STAGING_TEST_ORIGIN, reason: 'ok' };
      }
      return {
        valid: false,
        origin: '',
        reason: `Localhost autofill is restricted strictly to ${LOCAL_STAGING_TEST_ORIGIN}${LOCAL_STAGING_TEST_PATH}.`,
      };
    }

    if (isIpLiteral(hostname)) {
      return { valid: false, origin: '', reason: 'Direct IP address URLs are not whitelisted.' };
    }

    if (protocol !== 'https:') {
      return { valid: false, origin: '', reason: 'Government Portal must use HTTPS (http:// is blocked).' };
    }

    if (parsed.port && parsed.port !== '443') {
      return { valid: false, origin: '', reason: `Non-standard port ":${parsed.port}" is blocked.` };
    }

    if (!WHITELISTED_GOV_PORTAL_HOSTS.has(hostname)) {
      return {
        valid: false,
        origin: '',
        reason: `Domain "${hostname}" is NOT in the verified Government Portal whitelist. Autofill blocked.`,
      };
    }

    return { valid: true, origin: `https://${hostname}`, reason: 'ok' };
  }

  function isWhitelistedGovOrigin(urlString) {
    return validateGovPortalUrl(urlString, { allowOriginOnly: false }).valid;
  }

  function isAllowedLeamssPortalOrigin(originString) {
    return ALLOWED_LEAMSS_PORTAL_ORIGINS.has(String(originString || '').trim());
  }

  function isAllowedLeamssApiBase(apiBaseString) {
    try {
      const parsed = new URL(String(apiBaseString || '').trim());
      return ALLOWED_LEAMSS_API_ORIGINS.has(parsed.origin);
    } catch (_err) {
      return false;
    }
  }

  const exported = {
    WHITELISTED_GOV_PORTAL_HOSTS,
    EXPLICITLY_BLOCKED_HOSTS,
    ALLOWED_LEAMSS_PORTAL_ORIGINS,
    ALLOWED_LEAMSS_API_ORIGINS,
    LOCAL_STAGING_TEST_ORIGIN,
    LOCAL_STAGING_TEST_PATH,
    validateGovPortalUrl,
    isWhitelistedGovOrigin,
    isAllowedLeamssPortalOrigin,
    isAllowedLeamssApiBase,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = exported;
  }
  root.LEAMSSWhitelist = exported;
})(typeof self !== 'undefined' ? self : globalThis);
