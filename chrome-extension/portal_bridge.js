/**
 * LEAMSS Vault Auto-Fill — Portal Bridge Content Script
 *
 * Runs ONLY on LEAMSS Web Portal origins (configured in manifest.json).
 * - Announces extension availability to CaseWorkspacePanel.jsx.
 * - Registers single-use protected hash sessions in the MV3 Service Worker RAM (zero storage).
 * - Relays non-secret lifecycle status back to the LEAMSS UI.
 */
(function () {
  'use strict';

  if (window.__leamssPortalBridgeInstalled) {
    // Re-announce readiness in case React remounted
    window.postMessage(
      {
        type: 'LEAMSS_VAULT_EXTENSION_READY',
        version: '1.1.0',
        zeroStorage: true,
        supportsHashPaste: true,
      },
      window.location.origin
    );
    return;
  }
  window.__leamssPortalBridgeInstalled = true;

  const EXTENSION_VERSION = '1.1.0';

  function announceReady() {
    window.postMessage(
      {
        type: 'LEAMSS_VAULT_EXTENSION_READY',
        version: EXTENSION_VERSION,
        zeroStorage: true,
        supportsHashPaste: true,
      },
      window.location.origin
    );
  }

  announceReady();

  window.addEventListener('message', (event) => {
    if (event.source !== window) return;
    if (event.origin !== window.location.origin) return;
    const data = event.data;
    if (!data || typeof data !== 'object') return;

    if (data.type === 'LEAMSS_VAULT_PING') {
      announceReady();
      return;
    }

    // Option 2 Primary Flow: Register protected hash session in volatile RAM so Cmd+V on Gov Portal converts it
    if (data.type === 'LEAMSS_VAULT_REGISTER_HASH_SESSION') {
      const requestId = String(data.request_id || '');
      const autofillToken = String(data.autofill_token || '');
      const allowedOrigin = String(data.allowed_origin || '');
      const apiBase = String(data.api_base || '');
      const authToken = String(data.auth_token || '');

      if (!autofillToken || !allowedOrigin || !apiBase || !authToken) {
        window.postMessage(
          {
            type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
            request_id: requestId,
            status: 'error',
            message: 'Incomplete protected hash session payload.',
          },
          window.location.origin
        );
        return;
      }

      try {
        chrome.runtime.sendMessage(
          {
            type: 'REGISTER_HASH_SESSION',
            request_id: requestId,
            autofill_token: autofillToken,
            allowed_origin: allowedOrigin,
            api_base: apiBase,
            auth_token: authToken,
          },
          (response) => {
            if (chrome.runtime.lastError) {
              window.postMessage(
                {
                  type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
                  request_id: requestId,
                  status: 'error',
                  message: chrome.runtime.lastError.message || 'Extension communication failed.',
                },
                window.location.origin
              );
              return;
            }
            if (response && response.status) {
              window.postMessage(
                {
                  type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
                  request_id: requestId,
                  status: response.status,
                  message: response.message || '',
                },
                window.location.origin
              );
            }
          }
        );
      } catch (err) {
        window.postMessage(
          {
            type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
            request_id: requestId,
            status: 'error',
            message: err && err.message ? err.message : 'Unable to reach LEAMSS extension.',
          },
          window.location.origin
        );
      }
      return;
    }

    // Optional Direct Launch Flow (kept supported)
    if (data.type === 'LEAMSS_VAULT_AUTOFILL_REQUEST') {
      const requestId = String(data.request_id || '');
      const autofillToken = String(data.autofill_token || '');
      const targetUrl = String(data.target_url || '');
      const allowedOrigin = String(data.allowed_origin || '');
      const apiBase = String(data.api_base || '');
      const authToken = String(data.auth_token || '');

      if (!autofillToken || !targetUrl || !allowedOrigin || !apiBase || !authToken) {
        window.postMessage(
          {
            type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
            request_id: requestId,
            status: 'error',
            message: 'Incomplete autofill session payload.',
          },
          window.location.origin
        );
        return;
      }

      try {
        chrome.runtime.sendMessage(
          {
            type: 'START_AUTOFILL_SESSION',
            request_id: requestId,
            autofill_token: autofillToken,
            target_url: targetUrl,
            allowed_origin: allowedOrigin,
            api_base: apiBase,
            auth_token: authToken,
          },
          (response) => {
            if (chrome.runtime.lastError) {
              window.postMessage(
                {
                  type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
                  request_id: requestId,
                  status: 'error',
                  message: chrome.runtime.lastError.message || 'Extension communication failed.',
                },
                window.location.origin
              );
              return;
            }
            if (response && response.status) {
              window.postMessage(
                {
                  type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
                  request_id: requestId,
                  status: response.status,
                  message: response.message || '',
                },
                window.location.origin
              );
            }
          }
        );
      } catch (err) {
        window.postMessage(
          {
            type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
            request_id: requestId,
            status: 'error',
            message: err && err.message ? err.message : 'Unable to reach LEAMSS extension.',
          },
          window.location.origin
        );
      }
    }
  });

  chrome.runtime.onMessage.addListener((message) => {
    if (!message || message.type !== 'LEAMSS_AUTOFILL_STATUS') return;
    window.postMessage(
      {
        type: 'LEAMSS_VAULT_AUTOFILL_STATUS',
        request_id: message.request_id || '',
        status: message.status || 'info',
        message: message.message || '',
      },
      window.location.origin
    );
  });
})();
