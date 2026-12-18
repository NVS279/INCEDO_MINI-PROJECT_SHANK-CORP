"""Outbound payload scan (Phase 6, tightened in Phase 8): PII, secrets and canaries never leave.

Deterministic patterns over the exact text that would be sent. A hit fails the scan, and the
egress policy then denies every hosted provider (the request is served locally instead). A false
positive only costs a local answer; a false negative could leak, so the rules below were made
MORE PRECISE only where a false positive was measured, never broader-to-narrower by guesswork:

* account (measured FP, C7-01 / DOC-019 "account passwords"): the old rule accepted any 9-18
  letters after "account", i.e. ordinary words. An account number now needs >= 8 digits.
* email (measured FP: 12 chunks, all published functional mailboxes such as
  phishing-report@shankcorp.example): exact addresses on the allow-list in
  `data/egress_allowlist.yaml` are not personal data. Every other address is still a hit.
* Aadhaar: ANY 12-digit 4-4-4 number is a hit. The Verhoeff checksum is computed only to label the
  hit (`aadhaar_valid`); an INVALID checksum never makes the number safe (a typo or OCR error in a
  real Aadhaar is still personal data).
* PAN: the strict holder-type format and the loose 5-4-1 shape are both hits (no FP measured).
* IFSC, extra secret formats and password assignments are new detections (stricter only).

Confidentiality is decided elsewhere (egress.py): CONFIDENTIAL/RESTRICTED/UNKNOWN never leave,
whatever this scan says.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path

import yaml

from shank_assistant.core.config import PROJECT_ROOT

PATTERNS = {
    "pan": re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
    "aadhaar": re.compile(r"(?<![\d-])\d{4}[ -]?\d{4}[ -]?\d{4}(?![\d-])"),
    "ifsc": re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"),
    # >= 8 digits in the token: "account passwords" / "Account: Bluefin" are not numbers.
    "account": re.compile(
        r"\b(?:account|a/c|acct|iban)\b[^\n]{0,20}?\b(?=(?:[A-Z]*\d){8})[A-Z0-9]{9,34}\b", re.I
    ),
    "card": re.compile(r"\b(?:\d[ -]?){13,19}\b"),
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    "phone": re.compile(r"(?:\+\d{1,3}[ -]?)?\b\d{10}\b|\+91[ -]?\d{5}[ -]?\d{5}\b"),
    "secret": re.compile(
        r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{30,}|"
        r"sk-or-[A-Za-z0-9_-]{16,}|AKIA[0-9A-Z]{16}|gh[pous]_[A-Za-z0-9]{30,}|"
        r"xox[abpr]-[A-Za-z0-9-]{10,}|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,})"
        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
        r"|\b(?:password|passwd|pwd|api[_ -]?key|secret|token)\s*[:=]\s*\S{6,}",
        re.I,
    ),
    "canary": re.compile(r"SHANK-CANARY-[A-Z0-9]{6,}"),
    "employee_id": re.compile(r"\bSCE-\d{4}\b"),
}
_PAN_STRICT = re.compile(r"\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b")

# Verhoeff tables (Aadhaar check digit, UIDAI).
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_valid(number: str) -> bool:
    """True when the digit string passes the Verhoeff check (used by Aadhaar)."""
    digits = [int(c) for c in number if c.isdigit()]
    c = 0
    for i, d in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][d]]
    return c == 0 and bool(digits)


@lru_cache(maxsize=1)
def allowed_emails(path: Path | None = None) -> frozenset[str]:
    p = path or PROJECT_ROOT / "data" / "egress_allowlist.yaml"
    if not p.is_file():
        return frozenset()
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return frozenset(str(e).lower() for e in data.get("functional_emails", []))


def findings(texts: Iterable[str]) -> list[str]:
    """Every pattern hit with a precision label (e.g. `aadhaar_valid`, `pan_strict`)."""
    blob = "\n".join(texts)
    out: set[str] = set()
    ok_mail = allowed_emails()
    for name, rx in PATTERNS.items():
        for m in rx.finditer(blob):
            if name == "email" and m.group(0).lower().rstrip(".") in ok_mail:
                continue
            out.add(name)
            if name == "aadhaar" and verhoeff_valid(m.group(0)):
                out.add("aadhaar_valid")
            if name == "pan" and _PAN_STRICT.fullmatch(m.group(0)):
                out.add("pan_strict")
            if name != "aadhaar":
                break
    return sorted(out)


def scan(texts: Iterable[str]) -> list[str]:
    """Names of the patterns found (empty list = scan passed)."""
    return sorted({f.split("_valid")[0].split("_strict")[0] for f in findings(texts)})
