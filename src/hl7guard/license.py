"""HL7Guard license key parsing (legacy, kept for compatibility).

HL7Guard is open source under the Apache License 2.0. Since the
2026-11-28 open source pivot, nothing in the product gates on a
license key: every feature is available to everyone with no key.
This module remains so keys issued before the pivot can still be
parsed and verified by tooling that asks about them; no command
requires one.

Historical record of how the keys worked: keys are RSA-signed.
This module holds only the public key, so it can verify a key
but cannot mint one. A key cannot be edited: a different tier or
key id breaks the signature.

Key format (one line; the prefix, tier, and key id are
case-insensitive, the signature is case-sensitive):

    HL7G2-<TIER>-<KEYID>-<SIGNATURE>

TIER is SOLO or TEAM. KEYID is 8 hex characters identifying the
sale. SIGNATURE is the base64url encoding of an RSA PKCS#1 v1.5
signature (SHA-256) over "hl7guard-license-v2:<tier>:<keyid>",
verified against the public key below with stdlib math only.

Where a key is looked for, first hit wins:
  1. Environment variable HL7GUARD_LICENSE_KEY (the key itself).
  2. Environment variable HL7GUARD_LICENSE_FILE (path to a key file).
  3. ./hl7guard.license in the current directory.
  4. ~/.hl7guard/license.key

A key file holds the key on its first non-empty, non-comment line,
or as JSON: {"key": "HL7G2-...", "tier": "solo"} (the key field is
what is checked; the rest is bookkeeping).

With no key found, parsing reports the free tier; that label is
informational only now, because no feature is gated on it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from dataclasses import dataclass

TIER_ORDER = {"free": 0, "solo": 1, "team": 2}
SEATS = {"free": 0, "solo": 1, "team": 10}
PAID_TIERS = ("solo", "team")

_PREFIX = "HL7G2"
_SHA256_DIGESTINFO = bytes.fromhex("3031300d060960864801650304020105000420")

# The seller's RSA public key (2048-bit modulus, e = 65537). Only
# verification material: the matching private key is seller-side
# and appears nowhere in this project.
PUBLIC_KEY_N = int(
    "5be6e895a4cb97648c037f77b12ab938b3219105a139320c87f030ba3b656ffb"
    "72de684794a3f767d9d897f6899d41ecfed574d0e3281aea35673117081cb17e"
    "7448d83d5d8309e398afb542d2df459aacda582724537c9a96ae8ca47cedeb78"
    "31ab7c865ef92ec2a2d01264b59d8d62c53da0679617a35a592c39c225be5c28"
    "c4c621c66adac54e4d995b5733fda4c9da5edf59d5ca37cf6df6edc83ad7163c"
    "b2cddf4fa231bf6158842c33584b9ebd43b648bf03746241406e5ae1b2048b15"
    "3efd31ade71f414f16fb8eaec78130724ae8ea965c50b93a875330dd7c68cf95"
    "ffbaa8f01413133306fd055734a0efc68f1afcbd802202bb817cd7f0da53c031",
    16,
)
PUBLIC_KEY_E = 65537

ENV_KEY = "HL7GUARD_LICENSE_KEY"
ENV_FILE = "HL7GUARD_LICENSE_FILE"
LOCAL_FILE = "hl7guard.license"
HOME_FILE = os.path.join(".hl7guard", "license.key")


class LicenseError(Exception):
    """Raised when a feature needs a tier the license does not have."""


@dataclass(frozen=True)
class LicenseInfo:
    tier: str = "free"
    key_id: str | None = None
    source: str | None = None
    error: str | None = None

    @property
    def seats(self) -> int:
        return SEATS[self.tier]

    @property
    def invalid(self) -> bool:
        return self.error is not None

    def allows(self, min_tier: str) -> bool:
        if self.invalid:
            return False
        return TIER_ORDER[self.tier] >= TIER_ORDER[min_tier]

    def describe(self) -> str:
        if self.invalid:
            return f"invalid license key from {self.source}: {self.error}"
        if self.tier == "free":
            return "free tier (no license key found)"
        return (f"{self.tier} tier, {self.seats} seat(s), "
                f"key id {self.key_id}, from {self.source}")


def payload_bytes(tier: str, key_id: str) -> bytes:
    return f"hl7guard-license-v2:{tier}:{key_id}".encode("utf-8")


def _expected_block(tier: str, key_id: str, k: int) -> bytes:
    digest = hashlib.sha256(payload_bytes(tier, key_id)).digest()
    t = _SHA256_DIGESTINFO + digest
    return b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t


def verify_signature(tier: str, key_id: str, signature: bytes) -> bool:
    """RSA PKCS#1 v1.5 verification with stdlib math only."""
    n, e = PUBLIC_KEY_N, PUBLIC_KEY_E
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    return hmac.compare_digest(em, _expected_block(tier, key_id, k))


def parse_key(text: str, source: str = "provided key") -> LicenseInfo:
    """Parse and signature-verify a key string. Never raises: a bad
    key comes back as LicenseInfo with .error set and tier 'free'."""
    raw = (text or "").strip()
    parts = raw.split("-", 3)
    if len(parts) != 4 or parts[0].upper() != _PREFIX:
        if raw.upper().startswith("HL7G-"):
            return LicenseInfo(
                source=source,
                error="unrecognized key format (current keys start "
                      "with HL7G2-)")
        return LicenseInfo(
            source=source,
            error="expected format HL7G2-<TIER>-<KEYID>-<SIGNATURE>")
    _, tier_raw, key_id_raw, sig_text = parts
    tier = tier_raw.lower()
    if tier not in PAID_TIERS:
        return LicenseInfo(source=source,
                           error=f"unknown tier {tier_raw!r} (want SOLO or TEAM)")
    key_id = key_id_raw.upper()
    if len(key_id) != 8 or any(c not in "0123456789ABCDEF" for c in key_id):
        return LicenseInfo(source=source, error="key id must be 8 hex characters")
    try:
        padded = sig_text.strip() + "=" * (-len(sig_text.strip()) % 4)
        signature = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        return LicenseInfo(source=source, error="signature is not valid base64url")
    if not verify_signature(tier, key_id, signature):
        return LicenseInfo(
            source=source,
            error="signature check failed (typo, edited key, or not a real key)")
    return LicenseInfo(tier=tier, key_id=key_id, source=source)


def _key_from_file(path: str) -> str | None:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    stripped = text.strip()
    if stripped.startswith("{"):
        data = json.loads(stripped)
        key = data.get("key")
        return str(key) if key else None
    for line in stripped.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return None


def load_license(environ: dict | None = None,
                 cwd: str | None = None,
                 home: str | None = None) -> LicenseInfo:
    """Find and verify the current license. First hit wins; a present
    but unreadable or invalid key is reported, not skipped over."""
    env = os.environ if environ is None else environ
    cwd = os.getcwd() if cwd is None else cwd
    home = os.path.expanduser("~") if home is None else home

    if env.get(ENV_KEY):
        return parse_key(env[ENV_KEY], source=f"env {ENV_KEY}")

    file_candidates: list[tuple[str, str]] = []
    if env.get(ENV_FILE):
        file_candidates.append((env[ENV_FILE], f"env {ENV_FILE}"))
    file_candidates.append((os.path.join(cwd, LOCAL_FILE), LOCAL_FILE))
    file_candidates.append((os.path.join(home, HOME_FILE), f"~/{HOME_FILE}"))

    for path, label in file_candidates:
        if os.path.isfile(path):
            try:
                key = _key_from_file(path)
            except (OSError, ValueError) as exc:
                return LicenseInfo(source=label,
                                   error=f"could not read key file: {exc}")
            if not key:
                return LicenseInfo(source=label, error="key file has no key in it")
            return parse_key(key, source=label)
    return LicenseInfo()


def require_tier(info: LicenseInfo, min_tier: str, feature: str) -> None:
    """Gate a paid feature. Raises LicenseError with a buyer-readable
    message: what was needed, what was found, and where keys go."""
    if info.invalid:
        raise LicenseError(
            f"{feature}: {info.describe()}. Fix the key or remove it "
            "to use the free tier.")
    if not info.allows(min_tier):
        raise LicenseError(
            f"{feature} needs a {min_tier} license or higher; "
            f"current license is {info.describe()}. Put a key in "
            f"{ENV_KEY} or a {LOCAL_FILE} file (see docs/LICENSING.md).")
