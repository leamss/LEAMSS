# LEAMSS Vault Auto-Fill Chrome Extension (Manifest V3 — Silent Copy-Hash & Paste)

Zero-visibility, domain-locked Government Portal protected hash converter integrated with the LEAMSS Credential Vault.

## How It Works (Option 2 — Silent Copy-Hash & Paste)

1. **In LEAMSS Credential Vault:** Case Manager clicks **Get Protected Hash (Audited)**, enters an operational reason, and receives a single-use 2-minute hashed token (`LEAMSS-HASH:...`). The real password is **never** displayed or copied.
2. **Paste into WhatsApp, Notepad, Notes, Google, or any non-whitelisted site:** Pastes **only the unusable hash string** (`LEAMSS-HASH:...`). The real password is never exposed.
3. **Paste (`Cmd+V` / `Ctrl+V`) into the Password box on a whitelisted Government Portal (e.g. `online.immi.gov.au`):** The silent background extension intercepts the paste strictly on verified Government Portal `<input type="password">` fields, exchanges the single-use hash atomically with the LEAMSS backend, and fills the real password directly (kept masked & copy-protected).
4. **Zero Storage & Zero Extension Login:** Manifest V3 requests only `["tabs", "scripting"]` — zero `storage` or `clipboard*` permissions. No extension login or popup interaction is ever required.

## One-Time Installation in Chrome (Developer Mode)

1. Open Chrome → `chrome://extensions`.
2. Toggle **Developer mode** ON (top right).
3. Click **Load unpacked** and select this `chrome-extension/` folder.
4. Done! The extension automatically attaches to your already-open LEAMSS and Government Portal (e.g. ImmiAccount) tabs.
