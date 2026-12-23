#!/usr/bin/env python3
"""Vault Master Key Rotation Script.

Performs offline or live re-encryption of all vault secrets in MongoDB:
1. Decrypts credentials from `case_vault_credentials` using the old master key.
2. Re-encrypts with the newly provided master key using Fernet (AES-128-CBC + HMAC-SHA256).
3. Atomically updates the database with rotation metadata (`key_version`, `rotated_at`).
4. Supports `--dry-run` to preview and validate decryption before applying writes.

Usage:
  python rotate_vault_key.py --old-key "<old_master_key>" --new-key "<new_master_key>" [--dry-run]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet
from pymongo import MongoClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("vault_key_rotation")

VAULT_COLLECTION = "case_vault_credentials"
ROTATION_AUDIT_COLLECTION = "vault_key_rotation_log"


def derive_fernet_key(seed: str) -> Fernet:
    """Derive Fernet cipher instance from a master key string using SHA-256 digest."""
    if not seed or not seed.strip():
        raise ValueError("Master key seed cannot be empty")
    key_bytes = hashlib.sha256(seed.strip().encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key_bytes))


def rotate_keys(
    old_key: str,
    new_key: str,
    mongo_url: str = "mongodb://localhost:27017",
    db_name: str = "leamss",
    dry_run: bool = False,
) -> int:
    """Execute re-encryption of all vault credentials."""
    logger.info("Initializing Vault Key Rotation (Dry Run: %s)", dry_run)

    if old_key == new_key:
        logger.error("Old key and new key are identical. Aborting rotation.")
        return 1

    try:
        old_cipher = derive_fernet_key(old_key)
        new_cipher = derive_fernet_key(new_key)
    except Exception as e:
        logger.error("Failed to initialize Fernet ciphers: %s", e)
        return 1

    client = MongoClient(mongo_url)
    db = client[db_name]
    collection = db[VAULT_COLLECTION]

    total_records = collection.count_documents({})
    logger.info("Found %d records in '%s'", total_records, VAULT_COLLECTION)

    if total_records == 0:
        logger.info("No records to rotate. Done.")
        return 0

    success_count = 0
    failure_count = 0
    now = datetime.now(timezone.utc)

    cursor = collection.find({})
    for doc in cursor:
        doc_id = doc.get("id") or str(doc.get("_id"))
        encrypted_secret = doc.get("encrypted_secret")

        if not encrypted_secret:
            logger.warning("Record %s has no encrypted_secret field; skipping.", doc_id)
            continue

        try:
            # 1. Decrypt with old key
            decrypted = old_cipher.decrypt(encrypted_secret.encode("ascii")).decode("utf-8")

            # 2. Re-encrypt with new key
            new_ciphertext = new_cipher.encrypt(decrypted.encode("utf-8")).decode("ascii")

            if not dry_run:
                # 3. Update database
                current_version = doc.get("key_version", 1)
                collection.update_one(
                    {"_id": doc["_id"]},
                    {
                        "$set": {
                            "encrypted_secret": new_ciphertext,
                            "rotated_at": now,
                            "key_version": current_version + 1,
                        }
                    },
                )
            success_count += 1

        except Exception as e:
            logger.error("Failed to rotate secret for record %s: %s", doc_id, e)
            failure_count += 1

    logger.info(
        "Rotation Summary: total=%d, rotated=%d, failed=%d, dry_run=%s",
        total_records,
        success_count,
        failure_count,
        dry_run,
    )

    if not dry_run and success_count > 0:
        db[ROTATION_AUDIT_COLLECTION].insert_one({
            "rotated_at": now,
            "total_records": total_records,
            "success_count": success_count,
            "failure_count": failure_count,
            "status": "complete" if failure_count == 0 else "partial_failure",
        })

    return 0 if failure_count == 0 else 1


def main():
    parser = argparse.ArgumentParser(description="Rotate LEAMSS Vault Master Key")
    parser.add_argument(
        "--old-key",
        default=os.environ.get("OLD_VAULT_KEY") or os.environ.get("VAULT_MASTER_KEY") or os.environ.get("VAULT_KEY"),
        help="Previous Vault master key used for decryption",
    )
    parser.add_argument(
        "--new-key",
        default=os.environ.get("NEW_VAULT_KEY"),
        help="New Vault master key to re-encrypt records with",
    )
    parser.add_argument(
        "--mongo-url",
        default=os.environ.get("MONGO_URL", "mongodb://localhost:27017"),
        help="MongoDB connection URI",
    )
    parser.add_argument(
        "--db-name",
        default=os.environ.get("DB_NAME", "leamss"),
        help="MongoDB database name",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate decryption and simulate re-encryption without writing to DB",
    )

    args = parser.parse_args()

    if not args.old_key:
        logger.error("--old-key or OLD_VAULT_KEY env var is required")
        sys.exit(1)
    if not args.new_key:
        logger.error("--new-key or NEW_VAULT_KEY env var is required")
        sys.exit(1)

    exit_code = rotate_keys(
        old_key=args.old_key,
        new_key=args.new_key,
        mongo_url=args.mongo_url,
        db_name=args.db_name,
        dry_run=args.dry_run,
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
