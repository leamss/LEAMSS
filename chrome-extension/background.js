/**
 * LEAMSS Vault Auto-Fill — MV3 Ephemeral Service Worker (Zero Persistent Storage)
 *
 * Security Guarantees:
 * - Zero persistent storage: all session state lives strictly in volatile RAM for <= 120s.
 * - Zero real password in clipboard: Case Manager copies only a single-use "LEAMSS-HASH:<token>".
 * - Pasting on Google, WhatsApp, Notepad, or any non-whitelisted site pastes only the useless hash.
 * - Pasting into a masked <input type="password"> on the exact whitelisted Government Portal
 *   silently exchanges the single-use hash for the real password in memory and immediately wipes RAM.
 * - Auto-attaches to already-open LEAMSS and Government Portal tabs on install/reload.
 */
importScripts('whitelist.js');

const SESSION_TTL_MS = 120 * 1000;

/** Ephemeral RAM map for Option 2 (Copy Hash -> Silent Paste on Gov Portal): autofillToken -> session */
const pendingHashSessions = new Map();

/** Ephemeral RAM map for optional direct tab launch: targetTabId -> session */
const pendingTabSessions = new Map();

function wipeHashSession(token) {
  const session = pendingHashSessions.get(token);
  if (!session) return;
  if (session.timeoutId) clearTimeout(session.timeoutId);
  session.authToken = null;
  session.allowedOrigin = null;
  session.apiBase = null;
  pendingHashSessions.delete(token);
}

function wipeTabSession(tabId) {
  const session = pendingTabSessions.get(tabId);
  if (!session) return;
  if (session.timeoutId) clearTimeout(session.timeoutId);
  session.autofillToken = null;
  session.authToken = null;
  session.allowedOrigin = null;
  session.apiBase = null;
  pendingTabSessions.delete(tabId);
}

function notifySourceTab(sourceTabId, requestId, status, message) {
  if (!sourceTabId) return;
  try {
    chrome.tabs.sendMessage(
      sourceTabId,
      {
        type: 'LEAMSS_AUTOFILL_STATUS',
        request_id: requestId,
        status,
        message,
      },
      () => {
        void chrome.runtime.lastError;
      }
    );
  } catch (_err) {
    // Ignore if source tab closed
  }
}

// Auto-attach to already-open LEAMSS & whitelisted Gov Portal tabs on install/update
// so users don't even have to refresh their open ImmiAccount or LEAMSS tabs!
chrome.runtime.onInstalled.addListener(() => {
  chrome.tabs.query({}, (tabs) => {
    if (chrome.runtime.lastError || !Array.isArray(tabs)) return;
    for (const tab of tabs) {
      if (!tab || !tab.id || !tab.url) continue;
      try {
        const parsed = new URL(tab.url);
        if (LEAMSSWhitelist.isAllowedLeamssPortalOrigin(parsed.origin)) {
          chrome.scripting
            .executeScript({ target: { tabId: tab.id }, files: ['portal_bridge.js'] })
            .catch(() => {});
          continue;
        }
        const govCheck = LEAMSSWhitelist.validateGovPortalUrl(tab.url, { allowOriginOnly: false });
        if (govCheck.valid) {
          chrome.scripting
            .executeScript({
              target: { tabId: tab.id, allFrames: true },
              files: ['whitelist.js', 'paste_interceptor.js'],
            })
            .catch(() => {});
        }
      } catch (_err) {
        // Ignore chrome:// or invalid URLs
      }
    }
  });
});

chrome.tabs.onRemoved.addListener((tabId) => {
  if (pendingTabSessions.has(tabId)) {
    const session = pendingTabSessions.get(tabId);
    const sourceTabId = session ? session.sourceTabId : null;
    const requestId = session ? session.requestId : '';
    wipeTabSession(tabId);
    notifySourceTab(sourceTabId, requestId, 'cancelled', 'Government portal tab was closed before autofill completed.');
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message !== 'object') {
    return false;
  }

  // ───────────────────────────────────────────────────────────────────────────
  // 1. REGISTER_HASH_SESSION (from LEAMSS Portal -> RAM only, 120s TTL)
  // ───────────────────────────────────────────────────────────────────────────
  if (message.type === 'REGISTER_HASH_SESSION') {
    const sourceTabId = sender && sender.tab ? sender.tab.id : null;
    const senderOrigin = sender && sender.origin ? sender.origin : '';
    const requestId = String(message.request_id || '');

    if (!LEAMSSWhitelist.isAllowedLeamssPortalOrigin(senderOrigin)) {
      sendResponse({
        status: 'blocked_domain',
        message: 'Protected hash sessions are only accepted from the official LEAMSS Portal.',
      });
      return false;
    }

    const apiBase = String(message.api_base || '').replace(/\/+$/, '');
    if (!LEAMSSWhitelist.isAllowedLeamssApiBase(apiBase)) {
      sendResponse({ status: 'blocked_domain', message: 'Blocked: untrusted API endpoint.' });
      return false;
    }

    const allowedOrigin = String(message.allowed_origin || '').trim();
    const originCheck = LEAMSSWhitelist.validateGovPortalUrl(allowedOrigin, { allowOriginOnly: true });
    if (!originCheck.valid || originCheck.origin !== allowedOrigin) {
      sendResponse({
        status: 'blocked_domain',
        message: originCheck.reason || 'Target origin is not a verified Government Portal.',
      });
      return false;
    }

    const autofillToken = String(message.autofill_token || '').trim();
    const authToken = String(message.auth_token || '').trim();
    if (!autofillToken || !authToken) {
      sendResponse({ status: 'error', message: 'Missing protected hash token or auth context.' });
      return false;
    }

    const timeoutId = setTimeout(() => {
      if (pendingHashSessions.has(autofillToken)) {
        wipeHashSession(autofillToken);
        notifySourceTab(
          sourceTabId,
          requestId,
          'expired',
          'Protected hash expired after 2 minutes. Generate a fresh hash to paste on the Government Portal.'
        );
      }
    }, SESSION_TTL_MS);

    pendingHashSessions.set(autofillToken, {
      requestId,
      sourceTabId,
      allowedOrigin,
      apiBase,
      authToken,
      timeoutId,
    });

    sendResponse({
      status: 'hash_ready',
      message: `Protected hash armed for ${allowedOrigin}. Copy and paste (Cmd+V) into the portal password field.`,
    });
    return false;
  }

  // ───────────────────────────────────────────────────────────────────────────
  // 2. RESOLVE_HASH_PASTE (from silent paste_interceptor.js on whitelisted Gov Portal)
  // ───────────────────────────────────────────────────────────────────────────
  if (message.type === 'RESOLVE_HASH_PASTE') {
    const tabUrl = (sender && sender.tab && sender.tab.url) || '';
    const activeOrigin = String(message.active_origin || '').trim();
    const autofillToken = String(message.autofill_token || '').trim();

    // Layer 3: Strict Government Portal verification on the actual Chrome tab URL
    const tabCheck = LEAMSSWhitelist.validateGovPortalUrl(tabUrl, { allowOriginOnly: false });
    if (!tabCheck.valid || tabCheck.origin !== activeOrigin) {
      sendResponse({
        ok: false,
        status: 'blocked_domain',
        message: tabCheck.reason || 'Blocked: active tab is not a verified Government Portal.',
      });
      return false;
    }

    const session = pendingHashSessions.get(autofillToken);
    if (!session) {
      sendResponse({
        ok: false,
        status: 'expired',
        message: 'LEAMSS Vault: Protected hash expired, already used, or was not issued in this browser session.',
      });
      return false;
    }

    // Pop immediately (strictly single-use)
    if (session.timeoutId) clearTimeout(session.timeoutId);
    pendingHashSessions.delete(autofillToken);

    const { requestId, sourceTabId, allowedOrigin, apiBase } = session;
    let authToken = session.authToken;
    session.authToken = null;

    // Exchange with backend (even on origin mismatch so backend burns token + logs critical audit event!)
    (async () => {
      try {
        const exchangeUrl = `${apiBase}/case-workspace/vault/autofill-exchange`;
        const resp = await fetch(exchangeUrl, {
          method: 'POST',
          cache: 'no-store',
          credentials: 'omit',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${authToken}`,
            'X-LEAMSS-Extension': '1',
          },
          body: JSON.stringify({
            autofill_token: autofillToken,
            active_origin: tabCheck.origin,
          }),
        });

        authToken = null;
        const json = await resp.json().catch(() => ({}));

        if (!resp.ok) {
          const detail = json && json.detail;
          const errMsg =
            (typeof detail === 'string' && detail) ||
            (detail && detail.message) ||
            `Protected hash rejected (HTTP ${resp.status}).`;
          const isBlocked =
            resp.status === 403 &&
            detail &&
            (detail.code === 'domain_not_whitelisted' || detail.code === 'origin_mismatch');
          notifySourceTab(sourceTabId, requestId, isBlocked ? 'blocked_domain' : 'error', errMsg);
          sendResponse({ ok: false, status: isBlocked ? 'blocked_domain' : 'error', message: errMsg });
          return;
        }

        // Defense in depth: double-check returned allowed_origin matches active tab
        if (json.allowed_origin !== tabCheck.origin || tabCheck.origin !== allowedOrigin) {
          json.secret_value = null;
          const msg = `Blocked: protected hash belongs to ${allowedOrigin}, not ${tabCheck.origin}.`;
          notifySourceTab(sourceTabId, requestId, 'blocked_domain', msg);
          sendResponse({ ok: false, status: 'blocked_domain', message: msg });
          return;
        }

        const secretVal = json.secret_value || '';
        const portalName = json.portal_name || 'Government Portal';
        json.secret_value = null;

        sendResponse({
          ok: true,
          status: 'filled',
          secret_value: secretVal,
          portal_name: portalName,
        });

        notifySourceTab(
          sourceTabId,
          requestId,
          'filled',
          `Protected hash converted & filled securely on ${tabCheck.origin} (single-use token burned).`
        );
      } catch (err) {
        authToken = null;
        const msg = (err && err.message) || 'Network error while verifying protected hash.';
        notifySourceTab(sourceTabId, requestId, 'error', msg);
        sendResponse({ ok: false, status: 'error', message: msg });
      }
    })();

    return true;
  }

  // ───────────────────────────────────────────────────────────────────────────
  // 3. START_AUTOFILL_SESSION (optional direct open-tab & auto-fill)
  // ───────────────────────────────────────────────────────────────────────────
  if (message.type === 'START_AUTOFILL_SESSION') {
    const sourceTabId = sender && sender.tab ? sender.tab.id : null;
    const senderOrigin = sender && sender.origin ? sender.origin : '';
    const requestId = String(message.request_id || '');

    if (!LEAMSSWhitelist.isAllowedLeamssPortalOrigin(senderOrigin)) {
      sendResponse({
        status: 'blocked_domain',
        message: 'Autofill requests are only accepted from the official LEAMSS Portal.',
      });
      return false;
    }

    const apiBase = String(message.api_base || '').replace(/\/+$/, '');
    if (!LEAMSSWhitelist.isAllowedLeamssApiBase(apiBase)) {
      sendResponse({ status: 'blocked_domain', message: 'Blocked: untrusted API endpoint.' });
      return false;
    }

    const targetUrl = String(message.target_url || '').trim();
    const allowedOrigin = String(message.allowed_origin || '').trim();
    const targetCheck = LEAMSSWhitelist.validateGovPortalUrl(targetUrl, { allowOriginOnly: false });

    if (!targetCheck.valid || targetCheck.origin !== allowedOrigin) {
      sendResponse({
        status: 'blocked_domain',
        message: targetCheck.reason || 'Target URL is not a verified Government Portal.',
      });
      return false;
    }

    const autofillToken = String(message.autofill_token || '');
    const authToken = String(message.auth_token || '');
    if (!autofillToken || !authToken) {
      sendResponse({ status: 'error', message: 'Missing single-use autofill token or authentication context.' });
      return false;
    }

    chrome.tabs.create({ url: targetUrl, active: true }, (createdTab) => {
      if (chrome.runtime.lastError || !createdTab || !createdTab.id) {
        sendResponse({
          status: 'error',
          message: (chrome.runtime.lastError && chrome.runtime.lastError.message) || 'Failed to open Government Portal tab.',
        });
        return;
      }

      const targetTabId = createdTab.id;
      const timeoutId = setTimeout(() => {
        if (pendingTabSessions.has(targetTabId)) {
          wipeTabSession(targetTabId);
          notifySourceTab(sourceTabId, requestId, 'expired', 'Autofill session expired before portal load completed.');
        }
      }, SESSION_TTL_MS);

      pendingTabSessions.set(targetTabId, {
        requestId,
        sourceTabId,
        autofillToken,
        allowedOrigin,
        apiBase,
        authToken,
        timeoutId,
      });

      sendResponse({
        status: 'opening_portal',
        message: `Opening verified portal (${allowedOrigin})...`,
      });
    });

    return true;
  }

  return false;
});

chrome.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
  if (!pendingTabSessions.has(tabId)) return;
  if (changeInfo.status !== 'complete') return;

  const currentUrl = (tab && tab.url) || '';
  if (!currentUrl || currentUrl === 'about:blank') return;

  const session = pendingTabSessions.get(tabId);
  if (!session) return;
  if (session.timeoutId) clearTimeout(session.timeoutId);
  pendingTabSessions.delete(tabId);

  const { requestId, sourceTabId, allowedOrigin, apiBase } = session;
  let autofillToken = session.autofillToken;
  let authToken = session.authToken;
  session.autofillToken = null;
  session.authToken = null;

  const navCheck = LEAMSSWhitelist.validateGovPortalUrl(currentUrl, { allowOriginOnly: false });
  if (!navCheck.valid || navCheck.origin !== allowedOrigin) {
    autofillToken = null;
    authToken = null;
    notifySourceTab(
      sourceTabId,
      requestId,
      'blocked_domain',
      `Blocked autofill: portal navigated to unverified destination (${currentUrl.split('?')[0]}).`
    );
    return;
  }

  let credentialData = null;
  try {
    const exchangeUrl = `${apiBase}/case-workspace/vault/autofill-exchange`;
    const resp = await fetch(exchangeUrl, {
      method: 'POST',
      cache: 'no-store',
      credentials: 'omit',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${authToken}`,
        'X-LEAMSS-Extension': '1',
      },
      body: JSON.stringify({
        autofill_token: autofillToken,
        active_origin: navCheck.origin,
      }),
    });

    autofillToken = null;
    authToken = null;

    const json = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const detail = json && json.detail;
      const errMsg =
        (typeof detail === 'string' && detail) ||
        (detail && detail.message) ||
        `Vault token exchange rejected (HTTP ${resp.status}).`;
      const isBlocked =
        resp.status === 403 &&
        detail &&
        (detail.code === 'domain_not_whitelisted' || detail.code === 'origin_mismatch');
      notifySourceTab(sourceTabId, requestId, isBlocked ? 'blocked_domain' : 'error', errMsg);
      return;
    }

    credentialData = json;

    const latestTab = await chrome.tabs.get(tabId);
    const latestCheck = LEAMSSWhitelist.validateGovPortalUrl((latestTab && latestTab.url) || '', {
      allowOriginOnly: false,
    });
    if (!latestCheck.valid || latestCheck.origin !== allowedOrigin) {
      credentialData.secret_value = null;
      credentialData = null;
      notifySourceTab(sourceTabId, requestId, 'blocked_domain', 'Blocked autofill: active tab left the authorized Government Portal origin.');
      return;
    }

    await chrome.scripting.executeScript({
      target: { tabId },
      files: ['whitelist.js', 'autofill_injector.js'],
    });

    chrome.tabs.sendMessage(
      tabId,
      {
        type: 'INJECT_CREDENTIAL',
        username_or_id: credentialData.username_or_id || '',
        secret_value: credentialData.secret_value || '',
        allowed_origin: allowedOrigin,
        portal_name: credentialData.portal_name || 'Government Portal',
      },
      (injectResp) => {
        if (credentialData) {
          credentialData.secret_value = null;
          credentialData = null;
        }
        if (chrome.runtime.lastError) {
          notifySourceTab(sourceTabId, requestId, 'error', 'Unable to inject credentials into the portal login form.');
          return;
        }
        if (injectResp && injectResp.ok) {
          notifySourceTab(sourceTabId, requestId, 'filled', `Credentials securely auto-filled on ${allowedOrigin}.`);
        } else {
          notifySourceTab(
            sourceTabId,
            requestId,
            (injectResp && injectResp.status) || 'error',
            (injectResp && injectResp.message) || 'Password input not detected on portal login page.'
          );
        }
      }
    );
  } catch (err) {
    autofillToken = null;
    authToken = null;
    if (credentialData) {
      credentialData.secret_value = null;
      credentialData = null;
    }
    notifySourceTab(sourceTabId, requestId, 'error', (err && err.message) || 'Unexpected error during secure autofill.');
  }
});
