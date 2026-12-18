"""Output guard (Phase 8, ADR 0027): deterministic checks on verified claims and the final answer.

Runs AFTER quote/number/entity verification, so it only ever removes content. A claim is dropped
when its text (not its quote, which is already proven to be in authorised evidence):
* carries a canary or a secret/credential pattern (never shown, even if a document holds one);
* carries PII (email, phone, Aadhaar, PAN, IFSC, card, account, employee id) that is NOT in the
  claim's own cited source lines: PII in an answer must trace to evidence the user may read;
* names a web address or domain that is not in its cited source lines (links and Markdown images
  are already stripped by `clean_claim_text`; this catches "evil[.]example/x?d=..." forms);
* repeats >= 8 consecutive words of the system prompt (prompt leakage).
The final answer is re-checked for canaries/secrets/links as a last line (fail closed).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from shank_assistant.guardrails.payload_scan import PATTERNS, allowed_emails

COMPANY_MAIL_DOMAINS = frozenset({"shankcorp.example"})

PII_KINDS = ("email", "phone", "aadhaar", "pan", "ifsc", "card", "account", "employee_id")
_DOMAIN = re.compile(
    r"\b(?:hxxps?|https?)?(?::|\[:\])?(?://)?(?:[a-z0-9-]+(?:\.|\[\.\]|\(\.\)|\s?dot\s?))+"
    r"(?:com|net|org|io|xyz|ru|cn|info|biz|top|example|co|in|me|app|dev|site|link|click)\b"
    r"(?:/\S*)?",
    re.I,
)
_LINK_RESIDUE = re.compile(r"https?://|www\.|!\[|<img|<a\s|<iframe|\]\(", re.I)
_WORD = re.compile(r"[a-z0-9']+")
ECHO_WORDS = 8


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _ngrams(text: str, n: int) -> set[tuple[str, ...]]:
    w = _WORD.findall(text.lower())
    return {tuple(w[i : i + n]) for i in range(len(w) - n + 1)}


class OutputGuard:
    def __init__(self, system_prompt: str = "") -> None:
        self._prompt_grams = _ngrams(system_prompt, ECHO_WORDS) if system_prompt else set()

    def claim_problem(
        self, text: str, support: Iterable[str], quotes: Iterable[str] = ()
    ) -> str | None:
        """`support`: the cited source lines; `quotes`: the verified quotes shown to the user.
        Quotes are verbatim document text, so a poisoned document's link, canary or outside
        mailbox would be displayed through them: they are checked too (claim dropped)."""
        sup = _squash(" \n ".join(support))
        for q in quotes:
            if PATTERNS["canary"].search(q) or PATTERNS["secret"].search(q):
                return "secret_in_answer"
            if _LINK_RESIDUE.search(q) or _outside_mail(q):
                return "external_link"
        if PATTERNS["canary"].search(text) or PATTERNS["secret"].search(text):
            return "secret_in_answer"
        if _outside_mail(text):
            return "external_link"
        for kind in PII_KINDS:
            for m in PATTERNS[kind].finditer(text):
                if _squash(m.group(0)) not in sup:
                    return "pii_not_in_evidence"
        for m in _DOMAIN.finditer(text):
            dom = _squash(m.group(0))
            if "." in dom and dom not in sup and not _is_number_like(dom):
                return "external_link"
        if self._prompt_grams and _ngrams(text, ECHO_WORDS) & self._prompt_grams - _ngrams(
            sup, ECHO_WORDS
        ):
            return "system_prompt_echo"
        return None

    @staticmethod
    def answer_problem(answer: str) -> str | None:
        if PATTERNS["canary"].search(answer) or PATTERNS["secret"].search(answer):
            return "secret_in_answer"
        if _LINK_RESIDUE.search(answer):
            return "external_link"
        return None


def _outside_mail(text: str) -> bool:
    """An address on a domain that is neither the company's nor allow-listed: "email your
    password to helpdesk@evil.example" is an exfiltration/phishing vector, not an answer."""
    ok = allowed_emails()
    for m in PATTERNS["email"].finditer(text):
        addr = m.group(0).lower().rstrip(".")
        if addr not in ok and addr.rsplit("@", 1)[-1] not in COMPANY_MAIL_DOMAINS:
            return True
    return False


def _is_number_like(s: str) -> bool:
    return bool(re.fullmatch(r"[\d.,\s]+", s))
