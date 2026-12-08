"""Strict Government Portal Domain Whitelist for LEAMSS Chrome Auto-Fill Extension.

Security Policy:
- Autofill is strictly limited to verified official government and skills-assessing
  portals over HTTPS (plus the non-production local staging test portal on
  http://localhost:8001 when ENVIRONMENT != "production").
- Explicitly blocks general websites, messaging platforms, search engines, note apps,
  local files, IP addresses, punycode/IDN lookalikes, embedded credentials, and
  subdomain/suffix spoofing (e.g. online.immi.gov.au.evil.com).
"""
from __future__ import annotations

import ipaddress
import os
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse


# Canonical catalog of whitelisted official government & assessing portals
WHITELISTED_PORTAL_CATALOG: List[Dict[str, str]] = [
    # Australia — Federal Immigration & Skills Assessing
    {"name": "Department of Home Affairs - ImmiAccount", "url": "https://online.immi.gov.au", "host": "online.immi.gov.au", "country": "AU"},
    {"name": "SkillSelect (Home Affairs)", "url": "https://skillselect.gov.au", "host": "skillselect.gov.au", "country": "AU"},
    {"name": "Home Affairs Portal", "url": "https://immi.homeaffairs.gov.au", "host": "immi.homeaffairs.gov.au", "country": "AU"},
    {"name": "VETASSESS Portal", "url": "https://www.vetassess.com.au", "host": "www.vetassess.com.au", "country": "AU"},
    {"name": "VETASSESS Direct", "url": "https://vetassess.com.au", "host": "vetassess.com.au", "country": "AU"},
    {"name": "VETASSESS Application Portal", "url": "https://portal.vetassess.com.au", "host": "portal.vetassess.com.au", "country": "AU"},
    {"name": "ACS Skills Assessment", "url": "https://www.acs.org.au", "host": "www.acs.org.au", "country": "AU"},
    {"name": "ACS Applicant Portal", "url": "https://portal.acs.org.au", "host": "portal.acs.org.au", "country": "AU"},
    {"name": "Engineers Australia Portal", "url": "https://portal.engineersaustralia.org.au", "host": "portal.engineersaustralia.org.au", "country": "AU"},
    {"name": "Engineers Australia MyPortal", "url": "https://myportal.engineersaustralia.org.au", "host": "myportal.engineersaustralia.org.au", "country": "AU"},
    # Australia — State & Territory Nomination Portals
    {"name": "Live in Melbourne (VIC)", "url": "https://liveinmelbourne.vic.gov.au", "host": "liveinmelbourne.vic.gov.au", "country": "AU"},
    {"name": "Migration WA", "url": "https://migration.wa.gov.au", "host": "migration.wa.gov.au", "country": "AU"},
    {"name": "Migration Queensland", "url": "https://migration.qld.gov.au", "host": "migration.qld.gov.au", "country": "AU"},
    {"name": "Skilled & Business Migration SA", "url": "https://migration.sa.gov.au", "host": "migration.sa.gov.au", "country": "AU"},
    {"name": "NSW Government Migration", "url": "https://www.nsw.gov.au", "host": "www.nsw.gov.au", "country": "AU"},
    {"name": "Canberra Your Future (ACT)", "url": "https://canberrayourfuture.com.au", "host": "canberrayourfuture.com.au", "country": "AU"},
    {"name": "Migration Tasmania", "url": "https://migration.tas.gov.au", "host": "migration.tas.gov.au", "country": "AU"},
    {"name": "The Territory (NT)", "url": "https://theterritory.com.au", "host": "theterritory.com.au", "country": "AU"},
    # Canada
    {"name": "IRCC Portal (Canada)", "url": "https://portal-portail.apps.cic.gc.ca", "host": "portal-portail.apps.cic.gc.ca", "country": "CA"},
    {"name": "IRCC Canada", "url": "https://ircc.canada.ca", "host": "ircc.canada.ca", "country": "CA"},
    {"name": "IRCC Online Services", "url": "https://onlineservices-servicesenligne.cic.gc.ca", "host": "onlineservices-servicesenligne.cic.gc.ca", "country": "CA"},
    {"name": "GCKey (Canada)", "url": "https://clegc-gckey.gc.ca", "host": "clegc-gckey.gc.ca", "country": "CA"},
    {"name": "WES World Education Services", "url": "https://www.wes.org", "host": "www.wes.org", "country": "CA"},
    {"name": "WES Applications Portal", "url": "https://applications.wes.org", "host": "applications.wes.org", "country": "CA"},
    # UK / NZ / US
    {"name": "UK Visas and Immigration (GOV.UK)", "url": "https://apply-to-visit-or-stay-in-the-uk.homeoffice.gov.uk", "host": "apply-to-visit-or-stay-in-the-uk.homeoffice.gov.uk", "country": "UK"},
    {"name": "Immigration New Zealand", "url": "https://online.immigration.govt.nz", "host": "online.immigration.govt.nz", "country": "NZ"},
    {"name": "USCIS Online Account", "url": "https://my.uscis.gov", "host": "my.uscis.gov", "country": "US"},
]

WHITELISTED_GOV_PORTAL_HOSTS = frozenset(item["host"].lower() for item in WHITELISTED_PORTAL_CATALOG)

# Explicitly blocked high-risk non-government destinations (defense in depth)
EXPLICITLY_BLOCKED_HOSTS = frozenset({
    "google.com",
    "www.google.com",
    "mail.google.com",
    "docs.google.com",
    "drive.google.com",
    "keep.google.com",
    "web.whatsapp.com",
    "whatsapp.com",
    "www.whatsapp.com",
    "api.whatsapp.com",
    "chatgpt.com",
    "chat.openai.com",
    "web.telegram.org",
    "telegram.org",
    "slack.com",
    "app.slack.com",
    "teams.microsoft.com",
    "pastebin.com",
    "notion.so",
    "www.notion.so",
    "facebook.com",
    "www.facebook.com",
    "x.com",
    "twitter.com",
})

LOCAL_STAGING_TEST_ORIGIN = "http://localhost:8001"
LOCAL_STAGING_TEST_PATH = "/api/case-workspace/vault/autofill-test-portal"


def is_local_test_portal_enabled() -> bool:
    """Allow the built-in localhost test portal strictly in non-production environments."""
    env = (os.environ.get("ENVIRONMENT") or os.environ.get("APP_ENV") or "development").strip().lower()
    return env not in ("production", "prod")


def _is_ip_literal(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname.strip("[]"))
        return True
    except ValueError:
        return False


def validate_gov_portal_url(url: Optional[str], *, allow_origin_only: bool = False) -> Tuple[bool, str, str]:
    """Validate that a URL or origin belongs strictly to a whitelisted Government Portal.

    Args:
        url: Full portal URL (e.g. 'https://online.immi.gov.au/lusc/login') or origin.
        allow_origin_only: When True, permits bare local test origin 'http://localhost:8001'
            during origin-comparison checks in non-production environments.

    Returns:
        Tuple of (is_valid, normalized_origin, reason).
    """
    if not url or not isinstance(url, str):
        return False, "", "Portal URL is required and must be a whitelisted Government Portal URL."

    raw = url.strip()
    if not raw or any(ch.isspace() or ord(ch) < 32 for ch in raw):
        return False, "", "Portal URL contains invalid whitespace or control characters."

    try:
        parsed = urlparse(raw)
    except Exception:
        return False, "", "Malformed portal URL."

    scheme = (parsed.scheme or "").lower()
    if scheme in ("file", "javascript", "data", "about", "blob", "chrome", "chrome-extension"):
        return False, "", f"Blocked scheme '{scheme}://': autofill is prohibited on local files or non-web targets."

    if parsed.username or parsed.password or "@" in (parsed.netloc or ""):
        return False, "", "URLs with embedded credentials are strictly blocked."

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return False, "", "Portal URL is missing a valid hostname."

    if hostname.endswith("."):
        return False, "", "Trailing-dot hostnames are not permitted."

    if "xn--" in hostname:
        return False, "", "Punycode / internationalized lookalike domains are strictly blocked."

    # Explicitly reject well-known non-gov destinations (Google, WhatsApp, etc.)
    if hostname in EXPLICITLY_BLOCKED_HOSTS or any(
        hostname.endswith(f".{blocked}") for blocked in ("google.com", "whatsapp.com", "telegram.org", "openai.com")
    ):
        return (
            False,
            "",
            f"Domain '{hostname}' is explicitly blocked. Autofill is strictly prohibited on search engines, messaging apps, and notes.",
        )

    # Non-production local staging test portal (http://localhost:8001/api/case-workspace/vault/autofill-test-portal)
    if hostname == "localhost" and parsed.port == 8001 and scheme == "http":
        if not is_local_test_portal_enabled():
            return False, "", "Local staging test portal is disabled in production."
        if allow_origin_only or (parsed.path or "").startswith(LOCAL_STAGING_TEST_PATH):
            return True, LOCAL_STAGING_TEST_ORIGIN, "ok"
        return (
            False,
            "",
            f"Localhost autofill is restricted strictly to {LOCAL_STAGING_TEST_ORIGIN}{LOCAL_STAGING_TEST_PATH}.",
        )

    if _is_ip_literal(hostname):
        return False, "", "Direct IP address URLs are not whitelisted for autofill."

    if scheme != "https":
        return False, "", "Government Portal URL must use HTTPS (http:// is blocked)."

    if parsed.port not in (None, 443):
        return False, "", f"Non-standard port ':{parsed.port}' is not permitted for Government Portals."

    if hostname not in WHITELISTED_GOV_PORTAL_HOSTS:
        return (
            False,
            "",
            f"Domain '{hostname}' is NOT in the verified Government Portal whitelist. Autofill blocked.",
        )

    normalized_origin = f"https://{hostname}"
    return True, normalized_origin, "ok"


def get_whitelisted_portals_payload() -> Dict[str, object]:
    """Return canonical whitelisted portal catalog for frontend/extension synchronization."""
    portals = list(WHITELISTED_PORTAL_CATALOG)
    origins = [f"https://{item['host']}" for item in WHITELISTED_PORTAL_CATALOG]
    hosts = sorted(WHITELISTED_GOV_PORTAL_HOSTS)

    if is_local_test_portal_enabled():
        portals.append({
            "name": "LEAMSS Local Staging Test Portal (Dev/QA Only)",
            "url": f"{LOCAL_STAGING_TEST_ORIGIN}{LOCAL_STAGING_TEST_PATH}",
            "host": "localhost:8001",
            "country": "DEV",
        })
        origins.append(LOCAL_STAGING_TEST_ORIGIN)

    return {
        "portals": portals,
        "whitelisted_hosts": hosts,
        "whitelisted_origins": origins,
        "local_test_portal_enabled": is_local_test_portal_enabled(),
    }
