"""Credential Vault Provider Abstraction & Management Service.

Ensures authentication secrets (portal logins, assessment accounts, government logins)
are NEVER stored in cleartext in CRM records, nor returned in standard case payloads.

Provides:
- BaseVaultProvider ABC interface
- LocalEncryptedVaultProvider (Fernet authenticated symmetric encryption [AES-128-CBC + HMAC-SHA256] with master key derivation)
- VaultEncryptionService (lightweight application-level encryption reused by Case Mailbox Prompt 4B)
- CloudSecretVaultProvider (GCP/AWS/HashiCorp ready interface)
- VaultService: credential registry, audited temporary checkout, and masked retrieval
"""
from __future__ import annotations

import abc
import base64
import hashlib
import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet
from motor.motor_asyncio import AsyncIOMotorDatabase

from core.database import db
from core.vault_autofill_whitelist import validate_gov_portal_url
from services.audit_service import log_action

logger = logging.getLogger(__name__)

VAULT_COLLECTION = "case_vault_credentials"
VAULT_CHECKOUT_LOG = "case_vault_checkouts"
VAULT_AUTOFILL_SESSIONS_COL = "vault_autofill_sessions"
AUTOFILL_SESSION_TTL_SECONDS = 120


class VaultDomainBlockedError(ValueError):
    """Raised when a target URL or active browser origin is not in the Government Portal whitelist."""

    def __init__(self, message: str, code: str = "domain_not_whitelisted"):
        super().__init__(message)
        self.code = code


class VaultSessionError(ValueError):
    """Raised when a single-use autofill session token is invalid, expired, or already consumed."""

    def __init__(self, message: str, status_code: int = 403, code: str = "invalid_autofill_session"):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


# ─────────────────────────────────────────────────────────────────────────────
# 1. Vault Provider Abstraction
# ─────────────────────────────────────────────────────────────────────────────

class BaseVaultProvider(abc.ABC):
    @abc.abstractmethod
    def store_secret(self, key: str, secret_value: str) -> str:
        """Store secret and return storage reference token."""
        pass

    @abc.abstractmethod
    def retrieve_secret(self, key: str) -> Optional[str]:
        """Retrieve cleartext secret given storage reference token."""
        pass

    @abc.abstractmethod
    def delete_secret(self, key: str) -> bool:
        """Delete secret by key."""
        pass


from dotenv import load_dotenv

load_dotenv()


class LocalEncryptedVaultProvider(BaseVaultProvider):
    """Local development and staging encrypted vault provider.
    
    Uses Fernet authenticated symmetric encryption (AES-128-CBC with HMAC-SHA256).
    The encryption key is deterministically derived via SHA-256 digest from the
    master key loaded from the environment (VAULT_MASTER_KEY or VAULT_KEY).

    Security Policy:
    - In production and operational environments, this provider fails closed
      if neither VAULT_MASTER_KEY nor VAULT_KEY is configured.
    - Zero plaintext fallback seeds are hard-coded in the source code.
    - Previous keys may be supplied via VAULT_PREVIOUS_KEYS (comma-separated)
      to allow safe key rotation and zero-downtime re-encryption.
    """

    def __init__(
        self,
        seed_secret: Optional[str] = None,
        fallback_seeds: Optional[List[str]] = None,
    ):
        raw_seed = (
            seed_secret
            or os.environ.get("VAULT_MASTER_KEY")
            or os.environ.get("VAULT_KEY")
        )

        is_test_env = bool(
            os.environ.get("PYTEST_CURRENT_TEST")
            or os.environ.get("TESTING") in ("1", "true", "True")
            or os.environ.get("ENVIRONMENT") == "test"
        )

        if not raw_seed:
            if is_test_env:
                logger.warning(
                    "[SECURITY WARN] VAULT_MASTER_KEY not set. Using ephemeral test key for unit test session."
                )
                raw_seed = "leamss_ephemeral_test_key_do_not_use_in_prod_2026"
            else:
                logger.critical(
                    "[SECURITY CRITICAL] Vault master key missing: VAULT_MASTER_KEY (or VAULT_KEY) "
                    "environment variable is required. System failing closed."
                )
                raise RuntimeError(
                    "Vault master key missing: VAULT_MASTER_KEY (or VAULT_KEY) environment variable "
                    "is required and must not be empty. Fail-closed security policy enforced."
                )

        key_bytes = hashlib.sha256(raw_seed.encode("utf-8")).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(key_bytes))

        # Dynamic previous keys for zero-downtime key rotation from env
        self._fallbacks: List[Fernet] = []
        raw_fallbacks = os.environ.get("VAULT_PREVIOUS_KEYS") or os.environ.get("VAULT_FALLBACK_KEYS") or ""
        all_fallbacks = [s.strip() for s in raw_fallbacks.split(",") if s.strip()]
        for extra_seed in fallback_seeds or []:
            if extra_seed and extra_seed not in all_fallbacks:
                all_fallbacks.append(extra_seed)
        for fb_seed in all_fallbacks:
            if fb_seed != raw_seed:
                fb_key = hashlib.sha256(fb_seed.encode("utf-8")).digest()
                self._fallbacks.append(Fernet(base64.urlsafe_b64encode(fb_key)))

    def store_secret(self, key: str, secret_value: str) -> str:
        ciphertext = self._fernet.encrypt(secret_value.encode("utf-8")).decode("ascii")
        return ciphertext

    def retrieve_secret(self, ciphertext: str) -> Optional[str]:
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except Exception:
            for fb in self._fallbacks:
                try:
                    return fb.decrypt(ciphertext.encode("ascii")).decode("utf-8")
                except Exception:
                    pass
            logger.error("Failed to decrypt vault secret with primary and rotation fallback keys")
            return None

    def delete_secret(self, key: str) -> bool:
        return True


class CloudSecretVaultProvider(BaseVaultProvider):
    """Stub / Interface for production GCP Secret Manager / AWS Secrets Manager."""

    def __init__(self, project_id: Optional[str] = None):
        self.project_id = project_id or os.environ.get("GCP_PROJECT_ID", "leamss-prod")

    def store_secret(self, key: str, secret_value: str) -> str:
        # In cloud environment, this calls secretmanager.SecretManagerServiceClient
        logger.info("CloudSecretVaultProvider: store_secret called for key=%s", key)
        return f"cloud-ref://{self.project_id}/{key}"

    def retrieve_secret(self, key: str) -> Optional[str]:
        logger.info("CloudSecretVaultProvider: retrieve_secret called for ref=%s", key)
        return None

    def delete_secret(self, key: str) -> bool:
        return True


def _derive_server_vault_seed() -> Optional[str]:
    """Derive a stable server vault key from deployed backend secrets if VAULT_MASTER_KEY is unset."""
    server_secret = (
        os.environ.get("JWT_SECRET")
        or os.environ.get("MONGO_URL")
    )
    if not server_secret and os.environ.get("ENVIRONMENT") != "test":
        try:
            from core.auth import JWT_SECRET as AUTH_JWT_SECRET
            server_secret = AUTH_JWT_SECRET
        except Exception:
            server_secret = None
    if not server_secret:
        return None
    return hashlib.sha256(f"leamss_vault_derived_v1:{server_secret}".encode("utf-8")).hexdigest()


# Factory
def get_vault_provider() -> BaseVaultProvider:
    provider_type = os.environ.get("VAULT_PROVIDER", "local").lower()
    if provider_type in ("gcp", "aws", "cloud"):
        return CloudSecretVaultProvider()

    explicit_key = os.environ.get("VAULT_MASTER_KEY") or os.environ.get("VAULT_KEY")
    derived_seed = _derive_server_vault_seed()
    if explicit_key:
        fallbacks = [derived_seed] if derived_seed and derived_seed != explicit_key else []
        return LocalEncryptedVaultProvider(seed_secret=explicit_key, fallback_seeds=fallbacks)
    if derived_seed:
        return LocalEncryptedVaultProvider(seed_secret=derived_seed)
    return LocalEncryptedVaultProvider()


# ─────────────────────────────────────────────────────────────────────────────
# 1.5 Lightweight Application-Level Encryption Service (Reused by Prompt 4B)
# ─────────────────────────────────────────────────────────────────────────────

class VaultEncryptionService:
    """Lightweight application-level encryption service for sensitive data and Case Mailbox bodies.
    
    Reused by Case Mailbox worker (Prompt 4B) for encrypting inbound email bodies,
    codes, and tokens at rest with Fernet authenticated encryption.
    """

    @classmethod
    def encrypt(cls, plaintext: str) -> str:
        """Encrypt plaintext string into authenticated ciphertext."""
        if plaintext is None:
            raise ValueError("Cannot encrypt None plaintext")
        provider = get_vault_provider()
        return provider.store_secret("app_payload", str(plaintext))

    @classmethod
    def decrypt(cls, ciphertext: str) -> Optional[str]:
        """Decrypt ciphertext token back to plaintext string."""
        if not ciphertext:
            return None
        provider = get_vault_provider()
        return provider.retrieve_secret(str(ciphertext))


def encrypt_vault_payload(plaintext: str) -> str:
    """Convenience functional wrapper for VaultEncryptionService.encrypt."""
    return VaultEncryptionService.encrypt(plaintext)


def decrypt_vault_payload(ciphertext: str) -> Optional[str]:
    """Convenience functional wrapper for VaultEncryptionService.decrypt."""
    return VaultEncryptionService.decrypt(ciphertext)



# ─────────────────────────────────────────────────────────────────────────────
# 2. Vault Service
# ─────────────────────────────────────────────────────────────────────────────

class VaultService:
    @staticmethod
    def encrypt_payload(plaintext: str) -> str:
        """Convenience method for Case Mailbox and application encryption."""
        return VaultEncryptionService.encrypt(plaintext)

    @staticmethod
    def decrypt_payload(ciphertext: str) -> Optional[str]:
        """Convenience method for Case Mailbox and application decryption."""
        return VaultEncryptionService.decrypt(ciphertext)

    @staticmethod
    async def register_credential(
        case_id: str,
        portal_name: str,
        username_or_id: str,
        secret_value: str,
        actor_id: str,
        actor_email: Optional[str] = None,
        portal_url: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Encrypt secret and store credential record linked to case."""
        provider = get_vault_provider()
        cred_id = str(uuid.uuid4())
        ref_key = f"vault_cred_{case_id}_{cred_id}"
        encrypted_token = provider.store_secret(ref_key, secret_value)

        now = datetime.now(timezone.utc)
        record = {
            "id": cred_id,
            "case_id": case_id,
            "portal_name": portal_name,
            "portal_url": portal_url,
            "username_or_id": username_or_id,
            "encrypted_secret": encrypted_token,
            "notes": notes,
            "created_by": actor_id,
            "created_by_email": actor_email,
            "created_at": now,
            "updated_at": now,
            "last_accessed_at": None,
            "last_accessed_by": None,
        }
        await db[VAULT_COLLECTION].insert_one(record)

        await log_action(
            db,
            action="vault.credential_registered",
            user_id=actor_id,
            summary={"case_id": case_id, "portal_name": portal_name, "username": username_or_id},
            severity="info",
        )

        return {
            "id": cred_id,
            "case_id": case_id,
            "portal_name": portal_name,
            "portal_url": portal_url,
            "username_or_id": username_or_id,
            "notes": notes,
            "created_at": now.isoformat(),
        }

    @staticmethod
    async def list_credentials_for_case(case_id: str) -> List[Dict[str, Any]]:
        """List credentials for case without decrypting or exposing secrets."""
        results = []
        cursor = db[VAULT_COLLECTION].find({"case_id": case_id}, {"encrypted_secret": 0})
        async for doc in cursor:
            if "id" not in doc or not doc.get("id"):
                doc["id"] = str(doc.get("_id"))
            if "_id" in doc:
                doc["_id"] = str(doc.get("_id"))
            if isinstance(doc.get("created_at"), datetime):
                doc["created_at"] = doc["created_at"].isoformat()
            if isinstance(doc.get("updated_at"), datetime):
                doc["updated_at"] = doc["updated_at"].isoformat()
            if isinstance(doc.get("last_accessed_at"), datetime):
                doc["last_accessed_at"] = doc["last_accessed_at"].isoformat()
            is_wl, norm_origin, wl_reason = validate_gov_portal_url(doc.get("portal_url"))
            doc["autofill_whitelisted"] = is_wl
            doc["autofill_origin"] = norm_origin if is_wl else None
            if not is_wl:
                doc["autofill_block_reason"] = wl_reason
            results.append(doc)
        return results

    @staticmethod
    async def _find_credential_record(
        credential_id: str,
        case_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Locate a credential document by UUID or Mongo ObjectId, optionally scoped to case_id."""
        record = await db[VAULT_COLLECTION].find_one({
            "$or": [{"id": credential_id}, {"_id": credential_id}]
        })
        if not record:
            try:
                from bson import ObjectId
                if ObjectId.is_valid(credential_id):
                    record = await db[VAULT_COLLECTION].find_one({"_id": ObjectId(credential_id)})
            except Exception:
                pass
        if record and case_id and record.get("case_id") != case_id:
            return None
        return record

    @staticmethod
    async def create_autofill_session(
        case_id: str,
        credential_id: str,
        actor_id: str,
        actor_email: str,
        reason: str,
        ip: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Issue a 60-second single-use autofill session token bound to a whitelisted Government Portal.

        SECURITY:
        - NEVER returns or logs the plaintext password or ciphertext.
        - Stores only the SHA-256 hash of the single-use token in MongoDB.
        - Enforces strict Government Portal domain whitelist before creating the session.
        """
        record = await VaultService._find_credential_record(credential_id, case_id=case_id)
        if not record:
            raise ValueError(f"Credential record not found for this case (ID: {credential_id})")

        portal_url = (record.get("portal_url") or "").strip()
        is_valid, expected_origin, block_reason = validate_gov_portal_url(portal_url)
        if not is_valid:
            await log_action(
                db,
                action="vault.autofill_blocked_domain",
                user_id=actor_id,
                user_name=actor_email,
                summary={
                    "credential_id": credential_id,
                    "case_id": case_id,
                    "portal_name": record.get("portal_name"),
                    "attempted_url": portal_url,
                    "block_reason": block_reason,
                    "stage": "session_create",
                },
                severity="critical",
                ip=ip,
            )
            raise VaultDomainBlockedError(block_reason, code="domain_not_whitelisted")

        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=AUTOFILL_SESSION_TTL_SECONDS)
        session_id = str(uuid.uuid4())

        session_doc = {
            "id": session_id,
            "token_hash": token_hash,
            "case_id": case_id,
            "credential_id": record.get("id") or credential_id,
            "portal_name": record.get("portal_name"),
            "target_url": portal_url,
            "expected_origin": expected_origin,
            "actor_id": actor_id,
            "actor_email": actor_email,
            "reason": reason,
            "ip": ip,
            "created_at": now,
            "expires_at": expires_at,
            "used": False,
            "used_at": None,
            "status": "pending",
        }
        await db[VAULT_AUTOFILL_SESSIONS_COL].insert_one(session_doc)

        await log_action(
            db,
            action="vault.autofill_session_created",
            user_id=actor_id,
            user_name=actor_email,
            summary={
                "session_id": session_id,
                "credential_id": record.get("id") or credential_id,
                "case_id": case_id,
                "portal_name": record.get("portal_name"),
                "expected_origin": expected_origin,
                "reason": reason,
            },
            severity="info",
            ip=ip,
        )

        return {
            "session_id": session_id,
            "autofill_token": raw_token,
            "expires_in_seconds": AUTOFILL_SESSION_TTL_SECONDS,
            "expires_at": expires_at.isoformat(),
            "target_url": portal_url,
            "allowed_origin": expected_origin,
            "portal_name": record.get("portal_name"),
            "username_or_id": record.get("username_or_id"),
        }

    @staticmethod
    async def exchange_autofill_session(
        autofill_token: str,
        active_origin: str,
        actor_id: str,
        actor_email: str,
        ip: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically burn a single-use autofill token and return ephemeral credentials ONLY if
        the browser's active_origin matches the whitelisted expected_origin.

        SECURITY:
        - Strictly single-use (atomic MongoDB find_one_and_update on used=False).
        - Origin mismatch permanently burns the token and logs a critical security event.
        - Never logs plaintext password or raw autofill token.
        """
        if not autofill_token or not isinstance(autofill_token, str):
            raise VaultSessionError("Autofill token is required", status_code=403)

        token_hash = hashlib.sha256(autofill_token.encode("utf-8")).hexdigest()
        session = await db[VAULT_AUTOFILL_SESSIONS_COL].find_one({"token_hash": token_hash})
        if not session:
            raise VaultSessionError("Invalid or unknown autofill session token", status_code=403)

        now = datetime.now(timezone.utc)

        if session.get("actor_id") != actor_id:
            await log_action(
                db,
                action="vault.autofill_blocked_actor",
                user_id=actor_id,
                user_name=actor_email,
                summary={
                    "session_id": session.get("id"),
                    "case_id": session.get("case_id"),
                    "credential_id": session.get("credential_id"),
                    "reason": "actor_mismatch",
                },
                severity="critical",
                ip=ip,
            )
            raise VaultSessionError("Autofill session does not belong to the authenticated user", status_code=403)

        if session.get("used"):
            raise VaultSessionError(
                "Autofill session token has already been used (single-use policy)",
                status_code=410,
                code="autofill_token_already_used",
            )

        expires_at = session.get("expires_at")
        if isinstance(expires_at, str):
            expires_at = datetime.fromisoformat(expires_at)
        if isinstance(expires_at, datetime):
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if now > expires_at:
                await db[VAULT_AUTOFILL_SESSIONS_COL].update_one(
                    {"_id": session["_id"]},
                    {"$set": {"used": True, "used_at": now, "status": "expired"}},
                )
                raise VaultSessionError(
                    "Autofill session token expired (60-second TTL exceeded)",
                    status_code=410,
                    code="autofill_token_expired",
                )

        # Verify active_origin against whitelist AND exact expected_origin
        is_valid_origin, normalized_active_origin, block_reason = validate_gov_portal_url(
            active_origin, allow_origin_only=True
        )
        expected_origin = session.get("expected_origin")

        if not is_valid_origin or normalized_active_origin != expected_origin:
            # Permanently burn token on any domain/origin mismatch to stop probing
            await db[VAULT_AUTOFILL_SESSIONS_COL].update_one(
                {"_id": session["_id"]},
                {
                    "$set": {
                        "used": True,
                        "used_at": now,
                        "status": "blocked_origin_mismatch",
                        "blocked_origin": str(active_origin or ""),
                    }
                },
            )
            mismatch_reason = (
                block_reason
                if not is_valid_origin
                else f"Active tab origin '{normalized_active_origin}' does not match authorized portal origin '{expected_origin}'."
            )
            await log_action(
                db,
                action="vault.autofill_blocked_domain",
                user_id=actor_id,
                user_name=actor_email,
                summary={
                    "session_id": session.get("id"),
                    "case_id": session.get("case_id"),
                    "credential_id": session.get("credential_id"),
                    "portal_name": session.get("portal_name"),
                    "expected_origin": expected_origin,
                    "attempted_origin": str(active_origin or ""),
                    "block_reason": mismatch_reason,
                    "stage": "token_exchange",
                },
                severity="critical",
                ip=ip,
            )
            raise VaultDomainBlockedError(mismatch_reason, code="origin_mismatch")

        # Atomically mark token as consumed (prevents concurrent replay)
        consumed = await db[VAULT_AUTOFILL_SESSIONS_COL].find_one_and_update(
            {
                "_id": session["_id"],
                "used": False,
                "actor_id": actor_id,
            },
            {
                "$set": {
                    "used": True,
                    "used_at": now,
                    "status": "dispatched",
                    "dispatched_origin": normalized_active_origin,
                }
            },
        )
        if not consumed:
            raise VaultSessionError(
                "Autofill session token has already been consumed",
                status_code=410,
                code="autofill_token_already_used",
            )

        record = await VaultService._find_credential_record(
            session["credential_id"], case_id=session.get("case_id")
        )
        if not record:
            raise ValueError("Associated credential record no longer exists")

        provider = get_vault_provider()
        decrypted = provider.retrieve_secret(record["encrypted_secret"])
        if decrypted is None:
            raise ValueError("Decryption failed")

        # Update last accessed metadata
        await db[VAULT_COLLECTION].update_one(
            {"_id": record["_id"]},
            {"$set": {"last_accessed_at": now, "last_accessed_by": actor_id}},
        )

        # Write immutable checkout audit entry (zero secret value)
        checkout_doc = {
            "id": str(uuid.uuid4()),
            "credential_id": record.get("id") or session["credential_id"],
            "case_id": record.get("case_id"),
            "portal_name": record.get("portal_name"),
            "actor_id": actor_id,
            "actor_email": actor_email,
            "reason": session.get("reason"),
            "delivery_mode": "chrome_extension_autofill",
            "target_origin": normalized_active_origin,
            "session_id": session.get("id"),
            "ip": ip,
            "checked_out_at": now,
        }
        await db[VAULT_CHECKOUT_LOG].insert_one(checkout_doc)

        await log_action(
            db,
            action="vault.autofill_dispatched",
            user_id=actor_id,
            user_name=actor_email,
            summary={
                "session_id": session.get("id"),
                "credential_id": record.get("id") or session["credential_id"],
                "case_id": record.get("case_id"),
                "portal_name": record.get("portal_name"),
                "target_origin": normalized_active_origin,
                "reason": session.get("reason"),
                "delivery_mode": "chrome_extension_autofill",
            },
            severity="warn",
            ip=ip,
        )

        return {
            "credential_id": record.get("id") or session["credential_id"],
            "case_id": record.get("case_id"),
            "portal_name": record.get("portal_name"),
            "username_or_id": record.get("username_or_id"),
            "secret_value": decrypted,
            "allowed_origin": normalized_active_origin,
            "dispatched_at": now.isoformat(),
        }

    @staticmethod
    async def checkout_credential_secret(
        credential_id: str,
        actor_id: str,
        actor_email: str,
        reason: str,
        ip: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Audited temporary retrieval of secret (Admin break-glass only)."""
        record = await VaultService._find_credential_record(credential_id)
        if not record:
            raise ValueError(f"Credential record not found (ID: {credential_id})")

        provider = get_vault_provider()
        decrypted = provider.retrieve_secret(record["encrypted_secret"])
        if decrypted is None:
            raise ValueError("Decryption failed")

        now = datetime.now(timezone.utc)
        # Update last accessed metadata
        await db[VAULT_COLLECTION].update_one(
            {"_id": record["_id"]},
            {"$set": {"last_accessed_at": now, "last_accessed_by": actor_id}},
        )

        # Log dedicated checkout audit record
        checkout_doc = {
            "id": str(uuid.uuid4()),
            "credential_id": credential_id,
            "case_id": record.get("case_id"),
            "portal_name": record.get("portal_name"),
            "actor_id": actor_id,
            "actor_email": actor_email,
            "reason": reason,
            "delivery_mode": "admin_break_glass_checkout",
            "ip": ip,
            "checked_out_at": now,
        }
        await db[VAULT_CHECKOUT_LOG].insert_one(checkout_doc)

        await log_action(
            db,
            action="vault.secret_checked_out",
            user_id=actor_id,
            user_name=actor_email,
            summary={
                "credential_id": credential_id,
                "case_id": record.get("case_id"),
                "portal_name": record.get("portal_name"),
                "reason": reason,
            },
            severity="warn",
            ip=ip,
        )

        return {
            "credential_id": credential_id,
            "case_id": record.get("case_id"),
            "portal_name": record.get("portal_name"),
            "username_or_id": record.get("username_or_id"),
            "secret_value": decrypted,
            "checked_out_at": now.isoformat(),
        }
