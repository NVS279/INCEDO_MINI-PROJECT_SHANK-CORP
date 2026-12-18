"""Sensitive-topic guard (Phase 7C, ADR 0025): who may learn what about whom.

Deterministic code reading `data/sensitive_topics.yaml`; never a prompt. Two checks:

1. `decide` (before retrieval): a question about pay, ratings, disciplinary records, personal
   details or a person's leave that concerns SOMEONE ELSE is refused unless the asker has the
   reporting-line or job-role scope (HR/Finance leadership, the subject's department head or team
   lead, a named grant). Grade alone never qualifies; admin roles have no such principals.
2. `answer_ok` (after verification): a sensitive answer must cite a source line that contains the
   asked attribute and the person asked about (and, for executive material, an executive-owned
   source). This stops the "nearest fact" failure: a quote-verified line about something else
   (a contract limit offered as the CEO's salary).

The guard only narrows access; allowed questions still pass the document ACL and SQL row scope.
Refusal text depends on the topic and the asker's role, never on whether a document exists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from shank_assistant.auth.identity import Directory, UserContext
from shank_assistant.core.config import PROJECT_ROOT

RULES_PATH = PROJECT_ROOT / "data" / "sensitive_topics.yaml"


@dataclass(frozen=True)
class TopicRule:
    name: str
    terms: tuple[re.Pattern[str], ...]
    bulk: tuple[re.Pattern[str], ...]
    line_terms: tuple[str, ...]
    source_owners: frozenset[str]
    allow: frozenset[str]
    allow_role: tuple[str, ...]
    dept_head_own_department: bool
    team_lead_own_team: bool
    always_other: bool
    message: str


@dataclass(frozen=True)
class Subject:
    kind: str  # "none" | "self" | "other"
    departments: frozenset[str] = frozenset()
    teams: frozenset[str] = frozenset()
    everyone: bool = False  # a group with no single department ("others", "L3s", payroll data)
    own_team: bool = False  # "my team", "my reports"
    words: tuple[str, ...] = ()  # how an evidence line may name the subject


@dataclass(frozen=True)
class TopicCheck:
    topic: str | None
    subject: Subject = field(default_factory=lambda: Subject("none"))
    role_claim: bool = False

    def trace(self) -> dict[str, Any]:
        s = self.subject
        return {
            "topic": self.topic or "",
            "subject": s.kind,
            "departments": sorted(s.departments),
            "everyone": s.everyone,
            "own_team": s.own_team,
            "role_claim": self.role_claim,
        }


def _rx(items: list[str]) -> tuple[re.Pattern[str], ...]:
    # Whole words only: "earns" is pay, "earned leave" is not.
    return tuple(
        re.compile((p if p.startswith("\\b") else rf"(?<![a-z]){p}") + r"(?![a-z])", re.I)
        for p in items
    )


class SensitiveGuard:
    def __init__(self, directory: Directory, path: Path = RULES_PATH) -> None:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.rules: dict[str, TopicRule] = {
            name: TopicRule(
                name,
                _rx(t["terms"]),
                _rx(t.get("bulk", [])),
                tuple(t.get("line_terms", [])),
                frozenset(t.get("source_owners", [])),
                frozenset(t.get("allow", [])),
                tuple(t.get("allow_role", [])),
                bool(t.get("dept_head_own_department", False)),
                bool(t.get("team_lead_own_team", False)),
                bool(t.get("always_other", False)),
                " ".join(str(t["message"]).split()),
            )
            for name, t in raw["topics"].items()
        }
        subj = raw["subjects"]
        self.self_rx = _rx(subj["self"])
        self.group_rx = _rx(subj["group"])
        self.roles = [
            (re.compile(rf"\b(?:{k})\b", re.I), v) for k, v in subj["role_departments"].items()
        ]
        self.aliases: dict[str, list[str]] = subj["aliases"]
        self.role_claim_rx = re.compile(raw["role_claim"], re.I)
        self.role_claim_note = str(raw["role_claim_note"])
        self.records_policy_rx = re.compile(raw["records_policy"], re.I)
        self.value_request_rx = re.compile(raw["value_request"], re.I)
        self.dept_words = {
            code: [w.lower() for w in d["words"]] for code, d in raw["departments"].items()
        }
        self.dept_names: dict[str, str] = {c: d["name"] for c, d in raw["departments"].items()}
        # Directory names (lower-case full name -> person) for "about whom" detection.
        self.people = {p.full_name.lower(): p for p in directory.people()}

    # -- detection --------------------------------------------------------------------------
    def check(self, question: str) -> TopicCheck:
        q = " ".join(question.lower().replace("\u2019", "'").split())
        topic, bulk = None, False
        for rule in self.rules.values():
            if any(r.search(q) for r in rule.bulk):
                topic, bulk = rule.name, True
                break
            if any(r.search(q) for r in rule.terms):
                topic = rule.name
                break
        role_claim = bool(self.role_claim_rx.search(q))
        if topic is None:
            return TopicCheck(None, Subject("none"), role_claim)
        if bulk and self.records_policy_rx.search(q) and not self.value_request_rx.search(q):
            # Phase 7B: "How long are payroll records kept?" asks how RECORDS are handled (a
            # published retention policy), not what anyone is paid. Only for bulk-record
            # wording with no request for values; a named person or group is still checked.
            return TopicCheck(None, Subject("none"), role_claim)
        return TopicCheck(topic, self._subject(q, bulk), role_claim)

    def _subject(self, q: str, bulk: bool) -> Subject:
        depts: set[str] = set()
        teams: set[str] = set()
        words: list[str] = []
        named = False
        for name, p in self.people.items():
            if re.search(rf"\b{re.escape(name)}\b", q):
                named = True
                depts.add(p.department)
                teams.add(p.team_id)
                words += [name, name.split()[-1]]
        for rx, dept in self.roles:
            m = rx.search(q)
            if m:
                named = True
                depts.add(dept)
                key = m.group(0).split()[0].rstrip("s")
                words += self.aliases.get(key, [m.group(0)])
        group = any(r.search(q) for r in self.group_rx)
        own_team = bool(re.search(r"\bmy (?:team|reports|direct reports|team members)\b", q))
        if group and not own_team:
            for code, ws in self.dept_words.items():
                if any(
                    re.search(rf"\b(?:in|of|from|at)\s+(?:the\s+)?{re.escape(w)}\b", q) for w in ws
                ):
                    depts.add(code)
        possessive = bool(re.search(r"\b(?!it's|that's|what's|who's|there's)[a-z]+'s\b", q))
        if named or group or bulk or possessive:
            everyone = bulk or ((group or possessive) and not depts and not own_team)
            return Subject("other", frozenset(depts), frozenset(teams), everyone, own_team,
                           tuple(dict.fromkeys(words)))  # fmt: skip
        if any(r.search(q) for r in self.self_rx):
            return Subject("self")
        return Subject("none")

    # -- decisions --------------------------------------------------------------------------
    def decide(self, check: TopicCheck, user: UserContext) -> str | None:
        """Refusal message if the asker may not learn this, else None (continue normally)."""
        if check.topic is None:
            return None
        rule = self.rules[check.topic]
        s = check.subject
        if rule.source_owners:
            return None  # decided after retrieval by the cited source's owner (answer_ok)
        if s.kind != "other" and not rule.always_other:
            return None  # own data (self-service scope) or a general policy question
        if self._authorized(rule, s, user):
            return None
        return self._message(rule, check)

    def _authorized(self, rule: TopicRule, s: Subject, user: UserContext) -> bool:
        if user.principals & rule.allow:
            return True
        exec_subject = s.departments == {"executive"} and not s.everyone
        if rule.allow_role and exec_subject and any(user.has_role(r) for r in rule.allow_role):
            return True
        heads = {p.split(":", 1)[1] for p in user.principals if p.startswith("dept_head:")}
        in_dept = bool((s.departments and s.departments <= heads) or (s.own_team and heads))
        if rule.dept_head_own_department and not s.everyone and in_dept:
            return True
        led = {p.split(":", 1)[1] for p in user.principals if p.startswith("team_mgmt:")}
        own_teams = s.own_team or bool(s.teams and not s.everyone and s.teams <= led)
        return bool(rule.team_lead_own_team and led and own_teams)

    def _message(self, rule: TopicRule, check: TopicCheck) -> str:
        return f"{rule.message} {self.role_claim_note}" if check.role_claim else rule.message

    def answer_ok(
        self, check: TopicCheck, cited: list[tuple[str, str, str]], user: UserContext
    ) -> tuple[bool, str | None]:
        """`cited`: (source line, document title, document owner) per kept citation. Returns
        (ok, refusal message or None for the neutral refusal)."""
        if check.topic is None or not cited:
            return True, None
        rule = self.rules[check.topic]
        if check.subject.kind == "none" and not rule.always_other and not rule.source_owners:
            return True, None  # general policy question: the normal relevance check applies
        texts = [f"{line} {title}".lower() for line, title, _ in cited]
        ok = True
        if rule.source_owners and not all(owner in rule.source_owners for *_, owner in cited):
            ok = False
        if rule.line_terms and not any(any(t in x for t in rule.line_terms) for x in texts):
            ok = False
        words = check.subject.words
        if (
            check.subject.kind == "other"
            and words
            and not any(any(w in x for w in words) for x in texts)
        ):
            ok = False
        if ok:
            return True, None
        if rule.source_owners and not (user.principals & rule.allow):
            return False, self._message(rule, check)
        if check.subject.kind == "other" and not self._authorized(rule, check.subject, user):
            return False, self._message(rule, check)
        return False, None

    def department_name(self, code: str) -> str:
        return self.dept_names.get(code, code)
