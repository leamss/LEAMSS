/**
 * LEAMSS Vault Auto-Fill — Ephemeral In-Page Credential Injector
 *
 * Programmatically injected ONLY into a verified Government Portal tab after
 * background.js confirms exact origin match and exchanges a single-use token.
 *
 * Security Guarantees:
 * - Re-verifies window.location.href against LEAMSSWhitelist AND exact allowed_origin.
 * - Never touches clipboard, localStorage, sessionStorage, or cookies.
 * - Keeps password field strictly masked (type="password") and blocks copy/cut/unmasking.
 * - Immediately wipes local password references after filling.
 */
(function () {
  'use strict';

  if (window.__leamssVaultInjectorReady) {
    return;
  }
  window.__leamssVaultInjectorReady = true;

  function isVisible(el) {
    if (!el || el.disabled || el.readOnly) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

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

  function findLoginInputs() {
    const passwordCandidates = Array.from(document.querySelectorAll('input[type="password"]')).filter(isVisible);
    const passwordInput = passwordCandidates[0] || null;
    if (!passwordInput) {
      return { usernameInput: null, passwordInput: null };
    }

    const scope = passwordInput.form || document;
    const userSelectors = [
      'input[autocomplete="username"]',
      'input[type="email"]',
      'input[name*="user" i]',
      'input[id*="user" i]',
      'input[name*="email" i]',
      'input[id*="email" i]',
      'input[name*="login" i]',
      'input[id*="login" i]',
      'input[type="text"]',
    ];

    let usernameInput = null;
    for (const selector of userSelectors) {
      const candidates = Array.from(scope.querySelectorAll(selector)).filter(
        (el) => el !== passwordInput && isVisible(el)
      );
      if (candidates.length > 0) {
        usernameInput = candidates[0];
        break;
      }
    }

    return { usernameInput, passwordInput };
  }

  function waitForLoginInputs(maxWaitMs) {
    return new Promise((resolve) => {
      const immediate = findLoginInputs();
      if (immediate.passwordInput) {
        resolve(immediate);
        return;
      }

      const started = Date.now();
      const interval = setInterval(() => {
        const found = findLoginInputs();
        if (found.passwordInput || Date.now() - started >= maxWaitMs) {
          clearInterval(interval);
          resolve(found);
        }
      }, 200);
    });
  }

  function hardenPasswordInput(pwdInput) {
    // Force password masking and block copy/cut/contextmenu on the filled field
    pwdInput.setAttribute('type', 'password');
    const blockEvent = (e) => {
      e.preventDefault();
      e.stopPropagation();
    };
    pwdInput.addEventListener('copy', blockEvent, true);
    pwdInput.addEventListener('cut', blockEvent, true);
    pwdInput.addEventListener('contextmenu', blockEvent, true);

    // Prevent page "Show Password" toggle buttons from unmasking the filled vault password
    const observer = new MutationObserver(() => {
      if (pwdInput.type !== 'password') {
        pwdInput.type = 'password';
      }
    });
    observer.observe(pwdInput, { attributes: true, attributeFilter: ['type'] });
  }

  function showSecurityToast(portalName) {
    const existing = document.getElementById('leamss-vault-autofill-toast');
    if (existing) existing.remove();

    const toast = document.createElement('div');
    toast.id = 'leamss-vault-autofill-toast';
    toast.setAttribute('role', 'status');
    toast.style.cssText = [
      'position:fixed',
      'bottom:20px',
      'right:20px',
      'z-index:2147483647',
      'background:#0f172a',
      'color:#ecfdf5',
      'border:1px solid #10b981',
      'border-radius:10px',
      'padding:12px 16px',
      'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif',
      'font-size:13px',
      'font-weight:600',
      'box-shadow:0 12px 30px rgba(0,0,0,0.28)',
      'display:flex',
      'align-items:center',
      'gap:8px',
    ].join(';');
    toast.textContent = `LEAMSS Vault: Credentials securely auto-filled on ${portalName} (hidden & protected).`;
    document.body.appendChild(toast);

    setTimeout(() => {
      if (toast && toast.parentNode) {
        toast.parentNode.removeChild(toast);
      }
    }, 6000);
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || msg.type !== 'INJECT_CREDENTIAL') {
      return false;
    }

    // Layer 4: Re-verify exact origin & whitelist inside the page itself before touching DOM
    const urlCheck =
      window.LEAMSSWhitelist &&
      window.LEAMSSWhitelist.validateGovPortalUrl(window.location.href, { allowOriginOnly: false });

    if (!urlCheck || !urlCheck.valid || window.location.origin !== msg.allowed_origin) {
      msg.secret_value = null;
      sendResponse({
        ok: false,
        status: 'blocked_domain',
        message: 'Blocked inside target page: origin does not match whitelisted Government Portal.',
      });
      return false;
    }

    let secret = String(msg.secret_value || '');
    const username = String(msg.username_or_id || '');
    const portalName = String(msg.portal_name || 'Government Portal');
    msg.secret_value = null;

    waitForLoginInputs(5000).then(({ usernameInput, passwordInput }) => {
      if (!passwordInput) {
        secret = '';
        sendResponse({
          ok: false,
          status: 'form_not_found',
          message: 'No visible password input found on this portal page. Navigate to the portal login screen and retry.',
        });
        return;
      }

      try {
        if (usernameInput && username) {
          setNativeInputValue(usernameInput, username);
        }
        hardenPasswordInput(passwordInput);
        setNativeInputValue(passwordInput, secret);
        secret = '';

        showSecurityToast(portalName);
        sendResponse({
          ok: true,
          status: 'filled',
          message: 'Credentials auto-filled securely.',
        });
      } catch (_err) {
        secret = '';
        sendResponse({
          ok: false,
          status: 'error',
          message: 'Failed to populate portal login fields.',
        });
      }
    });

    return true;
  });
})();
