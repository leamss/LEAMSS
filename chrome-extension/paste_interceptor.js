/**
 * LEAMSS Vault Auto-Fill — Silent Government Portal Paste Interceptor
 *
 * Loaded ONLY on exact whitelisted Government Portal origins (enforced by manifest.json).
 * NEVER runs on Google, WhatsApp, Notepad, Gmail, or any non-whitelisted site.
 *
 * Workflow:
 * - Case Manager copies a single-use protected hash ("LEAMSS-HASH:<token>") in LEAMSS.
 * - Pasting on WhatsApp / Notes / Google pastes only the useless hash string.
 * - Pasting (Cmd+V / Ctrl+V) into a <input type="password"> on a verified Government Portal
 *   silently exchanges the single-use hash via the MV3 Service Worker and injects the real
 *   password directly into the masked password box — zero visibility, zero storage.
 */
(function () {
  'use strict';

  if (window.__leamssPasteInterceptorInstalled) {
    return;
  }
  window.__leamssPasteInterceptorInstalled = true;

  const HASH_PREFIX = 'LEAMSS-HASH:';

  function setNativeInputValue(input, value) {
    const proto = window.HTMLInputElement && window.HTMLInputElement.prototype;
    const descriptor = proto ? Object.getOwnPropertyDescriptor(proto, 'value') : null;
    if (descriptor && typeof descriptor.set === 'function') {
      descriptor.set.call(input, value);
    } else {
      input.value = value;
    }
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function hardenPasswordInput(pwdInput) {
    pwdInput.setAttribute('type', 'password');
    if (pwdInput.dataset.leamssHardened === '1') return;
    pwdInput.dataset.leamssHardened = '1';

    const blockEvent = (e) => {
      e.preventDefault();
      e.stopPropagation();
    };
    pwdInput.addEventListener('copy', blockEvent, true);
    pwdInput.addEventListener('cut', blockEvent, true);
    pwdInput.addEventListener('contextmenu', blockEvent, true);

    // Block page "Show Password" eye toggles from unmasking the vault secret
    const observer = new MutationObserver(() => {
      if (pwdInput.type !== 'password') {
        pwdInput.type = 'password';
      }
    });
    observer.observe(pwdInput, { attributes: true, attributeFilter: ['type'] });
  }

  function showToast(message, isError) {
    const existing = document.getElementById('leamss-vault-paste-toast');
    if (existing) existing.remove();

    const toast = document.createElement('div');
    toast.id = 'leamss-vault-paste-toast';
    toast.setAttribute('role', 'status');
    toast.style.cssText = [
      'position:fixed',
      'bottom:20px',
      'right:20px',
      'z-index:2147483647',
      isError ? 'background:#450a0a' : 'background:#0f172a',
      isError ? 'color:#fecaca' : 'color:#ecfdf5',
      isError ? 'border:1px solid #ef4444' : 'border:1px solid #10b981',
      'border-radius:10px',
      'padding:12px 16px',
      'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif',
      'font-size:13px',
      'font-weight:600',
      'max-width:420px',
      'box-shadow:0 12px 30px rgba(0,0,0,0.3)',
    ].join(';');
    toast.textContent = message;
    document.body.appendChild(toast);

    setTimeout(() => {
      if (toast && toast.parentNode) {
        toast.parentNode.removeChild(toast);
      }
    }, 6000);
  }

  function handlePaste(event) {
    const clipboardData = event.clipboardData || window.clipboardData;
    if (!clipboardData) return;

    const rawText = String(clipboardData.getData('text/plain') || clipboardData.getData('text') || '').trim();
    if (!rawText.startsWith(HASH_PREFIX)) {
      return; // Regular paste — do not interfere
    }

    // Intercept immediately so raw hash token is never left in the DOM
    event.preventDefault();
    event.stopPropagation();
    if (typeof event.stopImmediatePropagation === 'function') {
      event.stopImmediatePropagation();
    }

    const target = event.target && event.target.tagName ? event.target : document.activeElement;
    const isPasswordInput =
      target &&
      target.tagName === 'INPUT' &&
      String(target.type || '').toLowerCase() === 'password' &&
      !target.disabled &&
      !target.readOnly;

    // Security guard: NEVER convert hash into a visible text/search/username input
    if (!isPasswordInput) {
      showToast(
        'LEAMSS Vault Blocked: Paste the protected hash ONLY into the masked Password field.',
        true
      );
      return;
    }

    // Re-verify exact Government Portal whitelist inside the page
    const urlCheck =
      window.LEAMSSWhitelist &&
      window.LEAMSSWhitelist.validateGovPortalUrl(window.location.href, { allowOriginOnly: false });

    if (!urlCheck || !urlCheck.valid) {
      showToast(
        'LEAMSS Vault Blocked: This page is not a verified Government Portal.',
        true
      );
      return;
    }

    const token = rawText.slice(HASH_PREFIX.length).trim();
    if (token.length < 16) {
      showToast('LEAMSS Vault: Invalid protected hash token.', true);
      return;
    }

    chrome.runtime.sendMessage(
      {
        type: 'RESOLVE_HASH_PASTE',
        autofill_token: token,
        active_origin: window.location.origin,
      },
      (resp) => {
        if (chrome.runtime.lastError) {
          showToast(
            'LEAMSS Vault: Extension session unavailable. Refresh LEAMSS and generate a new protected hash.',
            true
          );
          return;
        }

        if (!resp || !resp.ok || !resp.secret_value) {
          showToast(
            (resp && resp.message) ||
              'LEAMSS Vault Blocked: Protected hash expired, already used, or does not match this Government Portal.',
            true
          );
          return;
        }

        let secret = String(resp.secret_value);
        const portalName = String(resp.portal_name || 'Government Portal');
        resp.secret_value = null;

        try {
          hardenPasswordInput(target);
          setNativeInputValue(target, secret);
          secret = '';
          showToast(
            `LEAMSS Vault: Protected hash verified & converted securely for ${portalName} (hidden & copy-protected).`,
            false
          );
        } catch (_err) {
          secret = '';
          showToast('LEAMSS Vault: Failed to fill password field.', true);
        }
      }
    );
  }

  document.addEventListener('paste', handlePaste, true);
})();
