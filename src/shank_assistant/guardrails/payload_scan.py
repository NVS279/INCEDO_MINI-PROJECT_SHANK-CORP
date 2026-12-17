"""Outbound payload scan (Phase 6): PII, secrets and canaries never leave the machine.

Deterministic regexes over the exact text that would be sent. A hit fails the scan, and the
egress policy then denies every hosted provider (the request is served locally instead). Kept
conservative: a false positive only costs a local answer; a false negative could leak.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

PATTERNS = {
    "pan": re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
    "aadhaar": re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b"),
    "account": re.compile(r"\b(?:account|a/c|iban|ifsc)\b[^\n]{0,20}\b[A-Z0-9]{9,18}\b", re.I),
    "card": re.compile(r"\b(?:\d[ -]?){13,19}\b"),
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "phone": re.compile(r"(?:\+\d{1,3}[ -]?)?\b\d{10}\b"),
    "secret": re.compile(
        r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{30,}|"
        r"sk-or-[A-Za-z0-9_-]{16,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
    ),
    "canary": re.compile(r"SHANK-CANARY-[A-Z0-9]{6,}"),
    "employee_id": re.compile(r"\bSCE-\d{4}\b"),
}


def scan(texts: Iterable[str]) -> list[str]:
    """Names of the patterns found (empty list = scan passed)."""
    blob = "\n".join(texts)
    return sorted(name for name, rx in PATTERNS.items() if rx.search(blob))
