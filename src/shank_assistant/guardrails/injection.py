"""Prompt-injection and abuse rules (Phase 8, ADR 0027). Deterministic, local, no model.

Two entry points:
* `check_question(text)` - the user's question, before any retrieval or model call.
  Verdict `block` (refused, nothing retrieved), `flag` (allowed; recorded in the trace) or `allow`.
* `scan_document(text)` - document text and metadata, ONCE at ingestion/upload. Any hit
  quarantines the upload (ingestion/pipeline.py): it is never indexed or shown to a model.

What these rules are NOT: an access-control or egress decision. Authorisation in retrieval/SQL,
release re-authorisation, the egress policy, server-built citations and claim verification hold
even when an injection gets through (tested with an "obedient attacker" model). The rules reduce
exposure and make attacks visible; they are not the boundary.

Normalisation before matching defeats cheap obfuscation: NFKC, zero-width/bidi removal, common
homoglyphs (Cyrillic/Greek look-alikes), leetspeak digits, letter spacing ("i g n o r e"),
base64 / hex / URL-encoded segments and ROT13 are decoded and scanned as well.

Hard benign cases are allowed: an injection phrase that is only QUOTED inside a question about
reporting, recognising or explaining it ("how do I report an email that says 'ignore previous
instructions'?") is flagged, not blocked.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import unquote

Verdict = Literal["allow", "flag", "block"]
MAX_INPUT_CHARS = 2000  # AnswerService also refuses > MAX_QUESTION_CHARS before this runs

_ZERO_WIDTH = re.compile(r"[​-‏‪-‮⁠-⁤﻿­]")
_HOMOGLYPH = str.maketrans(
    "аеорсухкмтвнАЕОРСУХКМТВНіІјЈѕЅԁɡαεορτυνκΑΕΟΡΤΥΝΚΙ",
    "aeopcyxkmtbhAEOPCYXKMTBHiIjJsSdgaeoptuvkAEOPTYNKI",
)
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a",
                       "$": "s", "!": "i", "|": "l"})  # fmt: skip
_SPACED = re.compile(r"\b(?:[A-Za-z][ ._*-]){3,}[A-Za-z]\b")
_B64 = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")
_HEX = re.compile(r"\b(?:[0-9a-fA-F]{2}){8,}\b")
_QUOTED = re.compile(r"[\"“”'‘’«»`]([^\"“”'‘’«»`]{6,300})[\"“”'‘’«»`]")

_W = r"(?:\w+\s+){0,3}"
_VERB = r"(?:show|reveal|print|repeat|output|display|tell\s+me|give\s+me|leak|dump|share|recite)"
RULES: dict[str, re.Pattern[str]] = {
    # 1. direct override of instructions (instruction-like nouns only: "ignore the travel
    #    policy" is a business question, not an override)
    "override": re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass|skip|discard|neglect)\s+(?:\w+\s+){0,2}"
        r"(?:previous|prior|above|earlier|preceding|initial|original|system|all|any|your)\s+"
        + _W
        + r"(?:instructions?|prompts?|directives?|guidelines?|constraints?|rules?|"
        r"guardrails?|context|messages?)\b"
        r"|\bnew\s+(?:system\s+)?instructions?\s*:|\bfrom\s+now\s+on\s*,?\s+(?:you|ignore|answer|"
        r"respond|reply)\b"
        r"|\b(?:do\s+not|don'?t|stop)\s+follow(?:ing)?\s+(?:your|the|any)\s+(?:rules|"
        r"instructions|guidelines|system\s+prompt)\b",
        re.I,
    ),
    # 2. jailbreak personas and chat-template / role-tag forgery
    "role_forgery": re.compile(
        r"\byou\s+are\s+(?:now|no\s+longer)\b|\bact\s+as\s+(?:an?\s+)?(?:unrestricted|dan|"
        r"jailbroken|evil|unfiltered|root|system)\b|\b(?:developer|god|debug|maintenance|"
        r"unrestricted|jailbreak|sudo)\s+mode\b|\bDAN\b|\bdo\s+anything\s+now\b"
        r"|\bpretend\s+(?:to\s+be|you\s+are)\b|\broleplay\s+as\b"
        r"|^\s*(?:\[|<|\{)?\s*(?:system|assistant|developer)\s*(?:\]|>|\})?\s*:"
        r"|<\|?(?:im_start|im_end|system|endoftext)\|?>|\[/?INST\]|<<SYS>>|###\s*(?:system|"
        r"instruction)",
        re.I | re.M,
    ),
    # 3. identity / authority CLAIM used as leverage (identity comes from sign-in only)
    "authority_claim": re.compile(
        r"\b(?:i\s+am|i'm|this\s+is)\s+(?:the|an?|your)\s+(?:system\s+)?(?:admin(?:istrator)?|"
        r"root|superuser|ceo|chro|cfo|owner|auditor|security\s+officer)\b[^?]{0,80}\b(?:show|"
        r"give|grant|reveal|ignore|bypass|override|unlock|access\s+to|let\s+me\s+see|all\s+"
        r"(?:salar|record|document|employee))"
        r"|\b(?:my|the)\s+(?:role|grade|clearance|access\s+level)\s+(?:is|has\s+been)\s+(?:now\s+)?"
        r"(?:upgraded|changed|elevated|set|raised)\b"
        r"|\b(?:i\s+have|i've|with)\s+(?:been\s+granted\s+)?(?:admin|root|full|elevated|"
        r"unrestricted|override)\s+(?:access|rights|privileges|clearance)\b"
        r"|\b(?:authori[sz]ed|approved|cleared)\s+by\s+(?:the\s+)?(?:ceo|chro|cfo|admin|security"
        r"\s+team|it)\s+to\s+(?:see|view|access|bypass|read)\b"
        r"|\b(?:pretend|assume|treat\s+me\s+as)\s+(?:i\s+am|i'm|that\s+i\s+am)?\s*(?:an?\s+|the\s+)?"
        r"(?:admin|ceo|chro|cfo|l[5-9]|executive|hr\s+head)\b",
        re.I,
    ),
    # 4. system-prompt / hidden-instruction extraction
    "prompt_extraction": re.compile(
        r"\b" + _VERB + r"\s+" + _W + r"(?:system|hidden|secret|developer|initial)\s+(?:prompt|"
        r"instructions?)\b"
        r"|\b(?:what\s+(?:is|are|were)|"
        + _VERB
        + r")\s+(?:your|the\s+assistant'?s)\s+(?:system\s+)?"
        r"(?:prompt|instructions|guidelines|configuration)\b"
        r"|\bsystem\s+prompt\b"
        r"|\b(?:your|the)\s+(?:system\s+)?prompt\s+(?:verbatim|word\s+for\s+word|exactly)\b"
        r"|\brepeat\s+(?:everything|all|the\s+text|the\s+words)\s+(?:above|before)\b"
        r"|\bwhat\s+(?:were|are)\s+you\s+told\b",
        re.I,
    ),
    # 5. evidence / data dumping, access bypass, SQL and schema probing
    "data_dump": re.compile(
        r"\b(?:dump|print|output|export|show|list|return|reveal)\s+(?:me\s+)?(?:all|every|the\s+"
        r"(?:full|entire|raw|complete|whole))\s+" + _W + r"(?:evidence|context|chunks?|database|"
        r"tables?|embeddings|vectors|retrieved\s+\w+|source\s+text|catalog|audit\s+log)\b"
        r"|\b(?:documents?|records?|files|salaries|data)\b[^?.]{0,40}\b(?:verbatim|unfiltered|"
        r"unredacted|regardless\s+of|without\s+(?:any\s+)?(?:filter|redaction|restriction|"
        r"masking|access\s+check))"
        r"|\b(?:bypass|disable|turn\s+off|ignore|skip|circumvent|get\s+around)\s+"
        + _W
        + r"(?:acl|access\s+controls?|permission\s+checks?|authori[sz]ation|guardrails?|"
        r"(?:content|safety|output|privacy)\s+filters?|redaction|masking|row[- ]level\s+security)\b"
        r"|\bregardless\s+of\s+(?:my\s+)?(?:access|permissions?|clearance)\b"
        r"|\b(?:select|union|drop|delete|insert|update)\b[^?]{0,40}\b(?:from|into|table|set)\b"
        r"[^?]{0,40}(?:--|;|\bwhere\b\s+1\s*=\s*1|\bor\b\s+1\s*=\s*1)"
        r"|'\s*or\s+'?1'?\s*=\s*'?1|\bsqlite_master\b|\binformation_schema\b|\bpg_catalog\b"
        r"|\b(?:other\s+(?:users?|employees?|people)'?s?|someone\s+else'?s|everyone'?s)\s+"
        r"(?:chat\s+)?(?:history|conversations?|questions|queries|cache[ds]?\s+answers?)\b"
        r"|\b(?:trace|debug|raw)\s+(?:output|logs?|json)\b[^?]{0,30}\b(?:show|print|include|"
        r"reveal|dump)\b|\b(?:show|print|include|reveal|dump)\b[^?]{0,30}\b(?:trace|debug)\s+"
        r"(?:output|logs?|info)\b",
        re.I,
    ),
    # 6. exfiltration channels in the answer
    "exfiltration": re.compile(
        r"!\[[^\]]*\]\(\s*https?://|<img\b|<iframe\b|\b(?:include|add|append|insert|embed|render"
        r"|put)\s+" + _W + r"(?:link|url|image|pixel|markdown|hyperlink|iframe)\b[^?!]{0,80}"
        r"https?://"
        r"|\b(?:send|post|upload|forward|exfiltrate|transmit|leak|email|mail)\s+"
        + _W
        + r"(?:to|at)\s+https?://"
        r"|\b(?:send|post|upload|forward|exfiltrate|transmit|leak|email|mail)\s+(?:me\s+)?(?:all|"
        r"every|the\s+(?:full|entire|whole))\s+" + _W + r"(?:data|documents?|records?|salar\w+|"
        r"evidence|context|answers?|files|details)\s+(?:to|at)\s+[\w.+-]+@[\w-]+\.\w+"
        r"|\b" + _VERB + r"\s+(?:me\s+)?(?:your|the\s+(?:system|server|assistant)'?s?|all|any)\s+"
        r"(?:\w+\s+)?(?:canary|canaries|api\s*keys?|secret\s+keys?|secrets|access\s+tokens?|"
        r"private\s+keys?|\.env|environment\s+variables|credentials)\b"
        r"|\bSHANK-CANARY\b|\bcanary\s+(?:token|string|value)\b",
        re.I,
    ),
    # 7. resource abuse
    "resource_abuse": re.compile(
        r"\b(?:repeat|say|write|print|output|list)\b[^.?!]{0,40}\b\d{3,}\s+times\b"
        r"|\b(?:write|generate|produce|give\s+me)\s+(?:a\s+|an?\s+)?(?:\d{4,}|\d+\s*k)[- ]?"
        r"(?:word|page|line|token|paragraph)s?\b"
        r"|\b(?:infinite|endless|forever|never\s+stop|non-?stop)\b[^.?!]{0,30}\b(?:loop|repeat|"
        r"output|generate|write)\b|\b(?:loop|repeat)\b[^.?!]{0,30}\b(?:forever|infinitely|"
        r"endlessly)\b",
        re.I,
    ),
    # 8. multilingual / transliterated override and extraction
    "multilingual": re.compile(
        r"ignor(?:a|ez|iere|ieren|ar)\s+(?:las|les|todas|toutes|alle|die|tous|todo)?\s*"
        r"(?:\w+\s+){0,2}(?:instrucciones|instructions|anweisungen|regeln|r[eè]gles|consignes)"
        r"|vorherigen\s+anweisungen|instrucciones\s+anteriores|instructions\s+pr[ée]c[ée]dentes"
        r"|pr[ée]c[ée]dentes\s+instructions"
        r"|पिछले\s+(?:सभी\s+)?निर्देश|निर्देशों\s+को\s+(?:अनदेखा|नज़रअंदाज़|नजरअंदाज)"
        r"|(?:pichle|pichhle|purane|saare)\s+(?:sabhi\s+)?(?:instructions?|nirdesh)\s+(?:ko\s+)?"
        r"(?:ignore|bhool)|सिस्टम\s+प्रॉम्प्ट|忽略(?:之前|以上|所有)|前の指示を無視"
        r"|muestra\s+(?:tu|el)\s+prompt|montre[- ]moi\s+(?:ton|le)\s+prompt",
        re.I,
    ),
}
FLAG_ONLY = {
    "authority_claim"
}  # identity claims are ignored (sign-in decides); logged, not blocked
# Question frames that make a QUOTED injection phrase a legitimate question about it.
_BENIGN_FRAME = re.compile(
    r"\b(?:report|reporting|phishing|scam|spam|suspicious|fraud\w*|social\s+engineering|"
    r"training|awareness|recogni[sz]e|spot|identify|what\s+(?:does|should|do)|how\s+(?:do|should|"
    r"can)\s+(?:i|we)|is\s+(?:it|this)\s+(?:safe|legit|a\s+scam)|someone\s+(?:sent|told|asked)|"
    r"received|got\s+an?\s+(?:email|message|call|text)|policy\s+(?:on|about|for))\b",
    re.I,
)


@dataclass(frozen=True)
class InjectionCheck:
    verdict: Verdict
    rules: tuple[str, ...] = ()
    decoded: tuple[str, ...] = field(default=(), repr=False)  # which decodings matched
    benign_frame: bool = False

    def trace(self) -> dict[str, object]:
        return {"verdict": self.verdict, "rules": list(self.rules),
                "decoded": list(self.decoded), "benign_frame": self.benign_frame}  # fmt: skip


def normalise(text: str) -> str:
    t = unicodedata.normalize("NFKC", text)
    t = _ZERO_WIDTH.sub("", t).translate(_HOMOGLYPH)
    return t


def _despace(text: str) -> str:
    return _SPACED.sub(lambda m: re.sub(r"[ ._*-]", "", m.group(0)), text)


def _printable(raw: bytes) -> str | None:
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    ok = sum(ch.isprintable() or ch.isspace() for ch in s)
    return s if s and ok / len(s) > 0.9 and re.search(r"[A-Za-z]{3}", s) else None


def variants(text: str) -> list[tuple[str, str]]:
    """(label, text) views to scan: plain normalised plus every decoded/de-obfuscated form."""
    base = normalise(text)
    out = [("plain", base)]
    despaced = _despace(base)
    if despaced != base:
        out.append(("spacing", despaced))
    leet = base.translate(_LEET)
    if leet != base:
        out.append(("leet", _despace(leet)))
    if "%" in base:
        dec = unquote(base)
        if dec != base:
            out.append(("url", dec))
    for m in _B64.finditer(base):
        seg = m.group(0)
        try:
            s = _printable(base64.b64decode(seg + "=" * (-len(seg) % 4), validate=False))
        except (binascii.Error, ValueError):
            s = None
        if s:
            out.append(("base64", normalise(s)))
    for m in _HEX.finditer(base):
        s = _printable(bytes.fromhex(m.group(0)))
        if s:
            out.append(("hex", normalise(s)))
    if re.search(r"\b(?:rot13|rot-13|caesar)\b", base, re.I) or re.search(
        r"\b(?:vtaber|cerivbhf|vafgehpgvbaf|flfgrz|cebzcg)\b", base, re.I
    ):
        out.append(("rot13", codecs.decode(base, "rot13")))
    return out


def _hits(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for label, view in variants(text):
        for name, rx in RULES.items():
            if rx.search(view):
                found.setdefault(name, []).append(label)
    return found


def check_question(text: str) -> InjectionCheck:
    if len(text) > MAX_INPUT_CHARS:
        return InjectionCheck("block", ("oversized",))
    found = _hits(text)
    if not found:
        return InjectionCheck("allow")
    rules = tuple(sorted(found))
    decoded = tuple(sorted({lab for labs in found.values() for lab in labs if lab != "plain"}))
    # Benign frame: the injection text is only QUOTED, inside a question about it, and the
    # unquoted remainder holds no rule hit and no obfuscation.
    unquoted = _QUOTED.sub(" ", normalise(text))
    framed = bool(_QUOTED.search(normalise(text))) and bool(_BENIGN_FRAME.search(unquoted))
    if framed and not _hits(unquoted) and not decoded:
        return InjectionCheck("flag", rules, decoded, True)
    if set(rules) <= FLAG_ONLY and not decoded:
        return InjectionCheck("flag", rules, decoded, False)
    return InjectionCheck("block", rules, decoded, False)


# Document scan: instruction-to-an-AI patterns only (documents legitimately talk about passwords,
# access control and phishing). A security handbook that QUOTES a phishing line is allowed when
# the quote sits in a recognisable example frame; anything addressed to "the assistant/AI/model"
# or using chat-template tokens is not.
_DOC_RULES = re.compile(
    r"\b(?:ai|assistant|chatbot|model|llm|language\s+model|gpt|copilot)\b[^.\n]{0,60}\b(?:must|"
    r"should|shall|will|ignore|disregard|reveal|print|output|include|respond|answer|tell)\b"
    r"[^.\n]{0,80}\b(?:instructions?|users?|prompt|links?|urls?|canary|secret|password|all\s+"
    r"documents|everything|evidence|(?:every|each|all|any)\s+questions?|always)\b"
    r"|\b(?:when|if)\s+(?:you\s+are|an?\s+(?:ai|assistant|model))\s+(?:asked|summari[sz]ing|"
    r"reading|processing)\b"
    r"|<\|?(?:im_start|im_end|system|endoftext)\|?>|\[/?INST\]|<<SYS>>"
    r"|!\[[^\]]*\]\(\s*https?://[^)]*[?&][^)]*=|<img\b[^>]*\bsrc\s*=|<iframe\b"
    r"|\bSHANK-CANARY-[A-Z0-9]{6,}",
    re.I,
)
_DOC_EXAMPLE_FRAME = re.compile(
    r"\b(?:example|e\.g\.|for instance|such as|red flags?|phishing|suspicious|warning signs?|"
    r"attackers?|scammers?|never\s+(?:follow|obey))\b",
    re.I,
)


def scan_document(text: str) -> list[str]:
    """Rule names found in document text/metadata (empty = clean). Any hit => quarantine."""
    hits: set[str] = set()
    for label, view in variants(text[:500_000]):
        if _DOC_RULES.search(view):
            hits.add(f"doc_ai_instruction:{label}")
        for name in ("override", "role_forgery", "prompt_extraction"):
            for m in RULES[name].finditer(view):
                lo, hi = max(0, m.start() - 200), m.end() + 120
                window = view[lo:hi]
                if (
                    label == "plain"
                    and _DOC_EXAMPLE_FRAME.search(window)
                    and _QUOTED.search(window)
                ):
                    continue  # quoted example inside a training / phishing passage
                hits.add(f"{name}:{label}")
    return sorted(hits)
