"""'About me' answers and personalised policy questions (Phase 7C, ADR 0025).

* `profile_fields(question)`: a question about the asker's OWN directory facts (department, team,
  grade, title, manager, office, employee ID) is answered from the signed-in user's directory
  record - deterministic, instant, no retrieval and no model. Never compensation: pay questions
  ("my salary") go to the self-service SQL scope instead.
* `personalise(question, person)`: a policy question about "my" entitlement ("what is my per
  diem?") gets the asker's grade and office appended for retrieval and generation, so the answer
  applies their own grade/office row instead of picking an arbitrary one.

Both use only the asker's own record (server-side identity), never a name typed in the question.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from shank_assistant.auth.identity import Directory, Person
from shank_assistant.core.config import PROJECT_ROOT

PROFILE_LABEL = "From your employee profile (HR directory). Only you see your own record."
DIRECTORY_LABEL = (
    "From the employee directory: name, title, grade, department and office are visible to all "
    "employees."
)
_HEAD_OF = re.compile(
    r"^\s*who\s+(?:is|'s)\s+(?:the\s+)?(?:head|leader|director)\s+of\s+(?:the\s+)?(.+?)"
    r"(?:\s+(?:department|dept|team|function))?\s*\??\s*$|^\s*who\s+heads\s+(?:the\s+)?(.+?)"
    r"(?:\s+(?:department|dept|team|function))?\s*\??\s*$",
    re.I,
)
# "Who is the head of/in my department?", "who heads my dept?", "who is my department head?" -> the
# asker's OWN department (server-side identity only). Not "team": a team lead is not the head.
_MY_HEAD = re.compile(
    r"^\s*(?:who\s+(?:is|'s)\s+(?:the\s+)?(?:head|leader|director)\s+(?:of|in|for)\s+my\s+"
    r"(?:department|dept)|who\s+heads\s+my\s+(?:department|dept)|who\s+(?:is|'s)\s+my\s+"
    r"(?:department|dept)\s+head)\s*\??\s*$",
    re.I,
)
_CXO = re.compile(
    r"^\s*who\s+(?:is|'s)\s+(?:the|our)\s+(ceo|cfo|chro|chief executive officer|"
    r"chief financial officer|chief human resources officer)\s*(?:of [\w ]+)?\??\s*$",
    re.I,
)
_CXO_DEPT = {"ceo": "executive", "chief executive officer": "executive", "cfo": "finance",
             "chief financial officer": "finance", "chro": "hr",
             "chief human resources officer": "hr"}  # fmt: skip
_SELF = re.compile(r"\b(?:my|i|me|am i|mine)\b", re.I)
_FIELDS: dict[str, re.Pattern[str]] = {
    "department": re.compile(
        r"\b(?:department|dept|domain|division|function|business unit)\b", re.I
    ),
    "team": re.compile(r"\bteams?\b(?! members)", re.I),
    "grade": re.compile(r"\b(?:grade|level|band)\b", re.I),
    "title": re.compile(r"\b(?:job title|title|designation|position|role)\b", re.I),
    "manager": re.compile(
        r"\b(?:manager|boss|supervisor|report(?:ing)? to|reporting manager|line manager)\b", re.I
    ),
    "office": re.compile(r"\b(?:office|location|based|city|site|work from which)\b", re.I),
    "employee_id": re.compile(r"\b(?:employee id|emp id|staff id|employee number)\b", re.I),
}
_WHO_AM_I = re.compile(r"\b(?:who am i|my (?:profile|details|employee details))\b", re.I)
# Words that make it a POLICY question about my entitlement, not a profile fact.
_POLICY = re.compile(
    r"\b(?:per diem|allowance|leave|entitle\w*|reimburs\w*|limit|policy|travel|hotel|claim|"
    r"bonus|benefit\w*|insurance|days?|hours?|approv\w*|laptop|phone|expense|class|rate|"
    r"salary|pay|payslip|ctc|wfh|work from home|remote|notice|holiday\w*|overtime)\b",
    re.I,
)
# Entitlements that differ by grade or office: only these are personalised ("my per diem").
# Process questions ("within how many days must I submit a claim?") are the same for everyone.
_GRADED = re.compile(
    r"\b(?:per diem|allowance\w*|leave|entitle\w*|hotel|travel class|class of travel|flight class|"
    r"mobile|phone|laptop|internet|wfh|work from home|remote work|holiday\w*|"
    r"reimbursement limit)\b",
    re.I,
)
_HAS_GRADE = re.compile(r"\bl[1-5]\b", re.I)
# Questions ABOUT a group ("how many people are in my department?") are data questions.
_NOT_PROFILE = re.compile(
    r"\b(?:how many|count|number of|list|employees|people|members|colleagues|headcount|budget|"
    r"others|everyone)\b",
    re.I,
)


def _offices(path: Path = PROJECT_ROOT / "data" / "facts.yaml") -> dict[str, str]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {o["id"]: o["city"] for o in raw.get("offices", [])}


OFFICE_CITY = _offices()


def profile_fields(question: str) -> list[str]:
    """Own-profile fields asked about, or [] if this is not an 'about me' question."""
    q = question.strip()
    if not _SELF.search(q) or _POLICY.search(q) or _NOT_PROFILE.search(q) or len(q.split()) > 14:
        return []
    if _WHO_AM_I.search(q):
        return list(_FIELDS)
    asked = [f for f, rx in _FIELDS.items() if rx.search(q)]
    if "manager" in asked and "team" in asked:
        asked.remove("team")  # "my team manager" asks for the manager
    return asked


def answer_profile(fields: list[str], me: Person, directory: Directory, dept_name: str) -> str:
    city = OFFICE_CITY.get(me.office, me.office)
    mgr = directory.person(me.manager_id) if me.manager_id else None
    lines = {
        "department": f"You work in the {dept_name} department.",
        "team": f"Your team is {me.team_id} ({dept_name}).",
        "grade": f"Your grade is {me.grade}.",
        "title": f"Your job title is {me.title}." if me.title else "No job title is recorded.",
        "manager": (
            f"Your manager is {mgr.full_name} ({mgr.title}, {mgr.employee_id})."
            if mgr
            else "No manager is recorded for you (you report to the board)."
        ),
        "office": f"You are based in the {city} office ({me.office}).",
        "employee_id": f"Your employee ID is {me.employee_id}.",
    }
    return " ".join(lines[f] for f in fields)


def personalise(question: str, me: Person) -> tuple[str, str]:
    """(question for retrieval/generation, note shown to the user) - unchanged when the question
    is not about the asker's own policy entitlement or already names a grade."""
    q = question.strip()
    if not (_SELF.search(q) and _GRADED.search(q)) or _HAS_GRADE.search(q):
        return q, ""
    if re.search(r"\b(?:salary|pay|payslip|ctc)\b", q, re.I):
        return q, ""  # own pay is a record question (self-service SQL scope), not a policy one
    city = OFFICE_CITY.get(me.office, me.office)
    body = q.rstrip(" ?.")
    note = f"Applied your profile: grade {me.grade}, {city} office."
    return f"{body} for a grade {me.grade} employee based in the {city} ({me.office}) office?", note


def head_lookup(
    question: str, dept_words: dict[str, list[str]], own_dept: str | None = None
) -> str | None:
    """Department code for "who is the head of X?" / "who is the CEO?", else None.
    `own_dept`: the asker's department from the directory, used only for "my department"."""
    if own_dept and _MY_HEAD.match(question):
        return own_dept
    m = _CXO.match(question)
    if m:
        return _CXO_DEPT[m.group(1).lower()]
    m = _HEAD_OF.match(question)
    if not m:
        return None
    asked = (m.group(1) or m.group(2) or "").lower().strip()
    for code, words in dept_words.items():
        if asked in words:
            return code
    return None


def answer_head(head: Person, dept_name: str) -> str:
    city = OFFICE_CITY.get(head.office, head.office)
    return (
        f"{head.full_name} ({head.title}, grade {head.grade}, {head.employee_id}) heads the "
        f"{dept_name} department, based in the {city} office."
    )
