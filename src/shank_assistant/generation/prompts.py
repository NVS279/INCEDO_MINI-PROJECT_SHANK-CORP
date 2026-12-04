"""Versioned prompt loading/rendering (`configs/prompts/<id>.yaml`).

Evidence is wrapped in delimited blocks with short ids (E1..En). The model never sees internal
chunk IDs, file paths or ACLs; the server maps E-ids back to chunks after generation, so a
fabricated id simply fails verification.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from shank_assistant.core.config import CONFIG_DIR
from shank_assistant.core.errors import ConfigError
from shank_assistant.retrieval.dense import Evidence


@dataclass(frozen=True)
class PromptTemplate:
    id: str
    system: str
    user_template: str
    evidence_template: str


def load_prompt(prompt_id: str, prompt_dir: Path = CONFIG_DIR / "prompts") -> PromptTemplate:
    if not prompt_id.replace("_", "").isalnum():
        raise ConfigError("invalid prompt id")
    data = yaml.safe_load((prompt_dir / f"{prompt_id}.yaml").read_text(encoding="utf-8"))
    return PromptTemplate(
        data["id"], data["system"], data["user_template"], data["evidence_template"]
    )


def _sanitize(text: str) -> str:
    # Evidence cannot close or forge our delimiters.
    return text.replace("</evidence", "</ evidence").replace("<evidence", "< evidence")


def render_evidence(p: PromptTemplate, evidence: list[Evidence]) -> tuple[str, dict[str, Evidence]]:
    blocks, mapping = [], {}
    for i, ev in enumerate(evidence, start=1):
        eid = f"E{i}"
        mapping[eid] = ev
        d = ev.doc
        version = f"v{d.policy_version}" if d.policy_version else "n/a"
        effective = (
            f"{d.effective_from} to {d.effective_to or 'present'}" if d.effective_from else "n/a"
        )
        authority = "external reference" if d.authority == "external_reference" else d.authority
        blocks.append(
            p.evidence_template.format(
                eid=eid,
                title=_sanitize(d.title),
                doc_id=d.doc_id,
                authority=authority,
                version=version,
                effective=effective,
                text=_sanitize(ev.chunk.text),
            ).strip()
        )
    return "\n\n".join(blocks), mapping


def render_user(p: PromptTemplate, evidence_text: str, question: str, as_of: str) -> str:
    return p.user_template.format(evidence=evidence_text, question=_sanitize(question), as_of=as_of)
