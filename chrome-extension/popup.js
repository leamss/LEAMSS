/**
 * LEAMSS Vault Auto-Fill — Read-Only Popup Status Inspector
 * Never reads or writes any storage or credentials.
 */
(function () {
  'use strict';

  const card = document.getElementById('status-card');
  const badge = document.getElementById('status-badge');
  const domainEl = document.getElementById('current-domain');
  const descEl = document.getElementById('status-desc');

  function renderBlocked(label, reason) {
    card.className = 'status-card blocked';
    badge.textContent = 'Blocked — Hash Stays Hashed Here';
    domainEl.textContent = label;
    descEl.textContent =
      reason ||
      'This website is not a verified Government Portal. Pasting a LEAMSS hash here will ONLY paste the unusable hash — never the real password.';
  }

  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    const activeTab = tabs && tabs[0];
    const url = (activeTab && activeTab.url) || '';

    if (!url) {
      renderBlocked('Unknown Page', 'Protected hash conversion is disabled on blank or restricted browser pages.');
      return;
    }

    let originLabel = url;
    try {
      const parsed = new URL(url);
      originLabel = parsed.origin && parsed.origin !== 'null' ? parsed.origin : url;

      if (window.LEAMSSWhitelist.isAllowedLeamssPortalOrigin(parsed.origin)) {
        card.className = 'status-card leamss';
        badge.textContent = 'LEAMSS Portal Connected';
        domainEl.textContent = parsed.origin;
        descEl.textContent =
          'Copy any Protected Hash in Credential Vault, then press Cmd+V inside the password box on your open Government Portal tab.';
        return;
      }
    } catch (_err) {
      // Fall through
    }

    const check = window.LEAMSSWhitelist.validateGovPortalUrl(url, { allowOriginOnly: false });
    if (check.valid) {
      card.className = 'status-card whitelisted';
      badge.textContent = 'Whitelisted Government Portal';
      domainEl.textContent = check.origin;
      descEl.textContent =
        'Verified Government Portal. Pasting a copied LEAMSS-HASH token into the Password box will silently convert it to the real masked password.';
    } else {
      renderBlocked(originLabel, check.reason);
    }
  });
})();
