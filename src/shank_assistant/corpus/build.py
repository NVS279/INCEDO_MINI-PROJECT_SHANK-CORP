"""Build the Phase 1 corpus: plan rows + document specs -> files in data/raw + data/metadata.csv.

Steps per item: render (template or dataset) -> write native format -> hash -> metadata row.
Then validate: every P1 plan row produced exactly one file, plan/spec fields agree, every fact
assertion appears in the document's own text, and owner/ACL macros resolve. Failures stop the
build (no partial corpus is ever presented as complete).
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from shank_assistant.auth.identity import GENERATED_DIR, Directory
from shank_assistant.corpus import writers
from shank_assistant.corpus.datasets import DATASETS, load_employees
from shank_assistant.corpus.facts import DATA_DIR, fact, inr, load_facts, version
from shank_assistant.corpus.markup import parse_markup, plain_lines

TEMPLATES = DATA_DIR / "templates"
EXT = {
    "pdf": ".pdf",
    "scan": ".pdf",
    "docx": ".docx",
    "xlsx": ".xlsx",
    "csv": ".csv",
    "pptx": ".pptx",
    "html": ".html",
    "text": ".md",
}
METADATA_FIELDS = (
    "doc_id",
    "title",
    "owner",
    "co_owners",
    "source_type",
    "format",
    "doc_type",
    "access_scope",
    "classification",
    "authority",
    "read_principals",
    "policy_id",
    "policy_version",
    "effective_from",
    "effective_to",
    "version_status",
    "supersedes",
    "phase",
    "file",
    "sha256",
    "size_bytes",
    "synthetic",
    "provenance",
)


@dataclass(frozen=True)
class BuildResult:
    rows: list[dict[str, str]]
    errors: list[str]


def _jinja(facts: dict[str, Any]) -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        undefined=StrictUndefined,
        autoescape=False,  # noqa: S701 - renders markup-lite text, never served as HTML
        keep_trailing_newline=True,
    )
    env.globals.update(
        F=facts,
        inr=inr,
        fact=lambda k: fact(facts, k),
        ver=lambda k, n: version(facts, k, n),
    )
    return env


def resolve_acl(macros: list[str], directory: Directory) -> list[str]:
    out: set[str] = set()
    for m in macros:
        if m == "public":
            out.add("authenticated")
        elif m == "employee_wide":
            out.add("all_employees")
        elif m.startswith("dept_mgmt:"):
            dept = m.split(":", 1)[1]
            out.update(f"team_mgmt:{t}" for t in directory.teams_of_department(dept))
            out.add(f"dept_head:{dept}")
        elif m.startswith("dept_all_named:"):
            dept = m.split(":", 1)[1]
            out.update(
                f"emp:{e}" for e in directory.employee_ids() if directory.lookup(e)[0] == dept
            )
        elif m.startswith(("dept_head:", "emp:")):
            out.add(m)
        else:
            raise ValueError(f"unknown ACL macro: {m}")
    return sorted(out)


def _policy_dates(policy_id: str, ver: int) -> tuple[str, str]:
    reg = yaml.safe_load((DATA_DIR / "policy_registry.yaml").read_text(encoding="utf-8"))
    for p in reg["policies"]:
        if p["id"] == policy_id:
            for v in p["versions"]:
                if v["version"] == ver:
                    return str(v["effective_from"]), str(v.get("effective_to", ""))
    raise KeyError(f"{policy_id} v{ver} not in registry")


def _co_owners(doc_type: str) -> list[str]:
    auth = yaml.safe_load((DATA_DIR / "authority.yaml").read_text(encoding="utf-8"))
    cos = auth["owner_taxonomy"].get(doc_type, {}).get("co_owners", [])
    return [c for c in cos if not str(c).startswith("<")]


def extracted_text_for_check(path: Path, fmt: str) -> str:
    """Cheap text view used only by the generator's own assertion check (not the parser)."""
    if fmt in ("csv", "html", "text"):
        return path.read_text(encoding="utf-8")
    return ""


def build_corpus(
    phase: str = "P1",
    out_root: Path = DATA_DIR / "raw",
    metadata_path: Path = DATA_DIR / "metadata.csv",
    generated_dir: Path = GENERATED_DIR,
    rel_root: Path = DATA_DIR.parent,
) -> BuildResult:
    """`rel_root`: file paths in metadata are stored relative to it (project root by default)."""
    facts = load_facts()
    env = _jinja(facts)
    spec = yaml.safe_load((TEMPLATES / "p1_documents.yaml").read_text(encoding="utf-8"))
    directory = Directory(generated_dir)
    emps = load_employees(generated_dir / "employees.csv")
    with open(DATA_DIR / "corpus_plan.csv", encoding="utf-8", newline="") as fh:
        plan = [r for r in csv.DictReader(fh) if r["target_phase"] == phase]
    errors: list[str] = []
    rows: list[dict[str, str]] = []
    if set(spec["documents"]) != {r["item_id"] for r in plan}:
        errors.append("spec documents != corpus plan rows for " + phase)
    seed = int(facts["meta"]["seed"])
    for p in plan:
        doc_id = p["item_id"]
        s = spec["documents"].get(doc_id)
        if s is None:
            continue
        fmt = p["format"]
        out_dir = out_root / p["owner"]
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{doc_id}{EXT[fmt]}"
        if "template" in s:
            source_text = env.get_template(s["template"]).render()
            els = parse_markup(source_text)
            title = s["title"]
            if fmt == "pdf":
                writers.write_pdf(els, path, title, doc_id)
            elif fmt == "docx":
                writers.write_docx(els, path, title, doc_id)
            elif fmt == "pptx":
                writers.write_pptx(els, path, title, doc_id)
            elif fmt == "html":
                writers.write_html(els, path, title, doc_id)
            elif fmt == "text":
                writers.write_markdown(source_text, path, doc_id)
            elif fmt == "scan":
                writers.write_scan(els, path, doc_id, seed + int(doc_id[4:]))
            else:
                errors.append(f"{doc_id}: template docs cannot be {fmt}")
                continue
            check_text = "\n".join(plain_lines(els))
        else:
            DATASETS[s["dataset"]](facts, emps, doc_id, s["title"], path)
            check_text = extracted_text_for_check(path, fmt)
        for a in s.get("asserts", []):
            expected = env.from_string(a).render()
            if expected not in check_text:
                errors.append(f"{doc_id}: asserted fact '{expected}' missing from content")
        eff_from = eff_to = ""
        if p["policy_id"]:
            eff_from, eff_to = _policy_dates(p["policy_id"], int(p["policy_version"]))
        data = path.read_bytes()
        rows.append(
            {
                "doc_id": doc_id,
                "title": s["title"],
                "owner": p["owner"],
                "co_owners": ";".join(_co_owners(p["doc_type"])),
                "source_type": p["source_type"],
                "format": fmt,
                "doc_type": p["doc_type"],
                "access_scope": p["access_scope"],
                "classification": p["classification"],
                "authority": s["authority"],
                "read_principals": ";".join(resolve_acl(s["acl"], directory)),
                "policy_id": p["policy_id"],
                "policy_version": p["policy_version"],
                "effective_from": eff_from,
                "effective_to": eff_to,
                "version_status": p["version_status"],
                "supersedes": s.get("supersedes", ""),
                "phase": phase,
                "file": path.relative_to(rel_root).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(),
                "size_bytes": str(len(data)),
                "synthetic": "true",
                "provenance": s["provenance"],
            }
        )
    errors.extend(validate_rows(rows))
    if not errors:
        with open(metadata_path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=METADATA_FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(sorted(rows, key=lambda r: r["doc_id"]))
    return BuildResult(rows, errors)


def validate_rows(rows: list[dict[str, str]]) -> list[str]:
    """Cross-field checks on the manifest (owner/scope/classification/ACL coherence)."""
    errs: list[str] = []
    scope_class = {
        "public": "public",
        "employee_wide": "internal",
        "department_team": "confidential",
        "named_sensitive": "restricted",
    }
    for r in rows:
        if scope_class.get(r["access_scope"]) != r["classification"]:
            errs.append(f"{r['doc_id']}: scope/classification mismatch")
        acl = r["read_principals"].split(";")
        if r["classification"] == "public" and acl != ["authenticated"]:
            errs.append(f"{r['doc_id']}: public doc must be readable by authenticated users only")
        if r["classification"] in ("confidential", "restricted") and (
            "all_employees" in acl or "authenticated" in acl
        ):
            errs.append(f"{r['doc_id']}: sensitive doc has an organisation-wide ACL")
        if r["classification"] == "restricted" and any(
            not a.startswith(("emp:", "dept_head:")) for a in acl
        ):
            errs.append(f"{r['doc_id']}: restricted doc must use named grants only")
        if r["source_type"] == "external" and r["authority"] != "external_reference":
            errs.append(f"{r['doc_id']}: external source must have external_reference authority")
        if r["policy_id"] and not r["effective_from"]:
            errs.append(f"{r['doc_id']}: policy without effective date")
    return errs
