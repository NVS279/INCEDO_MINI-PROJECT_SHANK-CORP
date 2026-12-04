"""HTML (BeautifulSoup, stdlib html.parser), Markdown/TXT and JSON parsers.

HTML is treated as untrusted: <script>, <style>, <iframe>, <object>, <embed>, <template>,
<noscript> and forms are dropped; elements hidden with `hidden`, `aria-hidden="true"` or inline
`display:none` / `visibility:hidden` are dropped AND reported (hidden-text injection is a known
attack). Images and links are never fetched; only visible text is kept.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from shank_assistant.ingestion.models import Block, BlockKind, ParsedDocument, QuarantineError
from shank_assistant.ingestion.parsers.pdf import row_text

HTML_VERSION = "html-1.0"
MD_VERSION = "md-1.0"
JSON_VERSION = "json-1.0"
DROP_TAGS = (
    "script",
    "style",
    "iframe",
    "object",
    "embed",
    "template",
    "noscript",
    "form",
    "svg",
    "canvas",
)
HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)


def parse_html(path: Path) -> ParsedDocument:
    from bs4 import BeautifulSoup, Tag

    soup = BeautifulSoup(path.read_text(encoding="utf-8"), "html.parser")
    warnings: list[str] = []
    for tag in soup.find_all(DROP_TAGS):
        tag.decompose()
    for tag in soup.find_all(True):
        if not isinstance(tag, Tag) or tag.decomposed:
            continue
        style = str(tag.get("style", ""))
        if (
            tag.has_attr("hidden")
            or str(tag.get("aria-hidden", "")).lower() == "true"
            or HIDDEN_STYLE.search(style)
        ):
            warnings.append(f"hidden element <{tag.name}> removed")
            tag.decompose()
    blocks: list[Block] = []
    section: tuple[str, ...] = ()
    n = 0
    for el in soup.find_all(["h1", "h2", "h3", "p", "li", "tr"]):
        if not isinstance(el, Tag):
            continue
        n += 1
        loc: dict[str, Any] = {"element": n, "tag": el.name}
        if el.name in ("h1", "h2", "h3"):
            text = el.get_text(" ", strip=True)
            level = int(el.name[1])
            section = (*section[: level - 1], text) if level > 1 else (text,)
            blocks.append(Block("heading", text, section, {**loc, "level": level}))
        elif el.name == "tr":
            cells = [c.get_text(" ", strip=True) for c in el.find_all(["td", "th"])]
            if el.find("th") is not None:
                continue  # header row: carried into data rows below
            table = el.find_parent("table")
            head = table.find("tr") if isinstance(table, Tag) else None
            header = (
                [c.get_text(" ", strip=True) for c in head.find_all(["th", "td"])]
                if isinstance(head, Tag)
                else []
            )
            text = row_text(header, cells)
            if text:
                blocks.append(Block("table_row", text, section, loc))
        else:
            if el.name == "p" and el.find_parent("li") is not None:
                continue
            text = el.get_text(" ", strip=True)
            if text:
                kind: BlockKind = "list_item" if el.name == "li" else "paragraph"
                blocks.append(Block(kind, text, section, loc))
    return ParsedDocument("beautifulsoup4", HTML_VERSION, blocks, warnings=warnings)


def parse_markdown(path: Path) -> ParsedDocument:
    lines = path.read_text(encoding="utf-8").splitlines()
    blocks: list[Block] = []
    section: tuple[str, ...] = ()
    header: list[str] | None = None
    para: list[str] = []
    para_start = 0

    def flush(end_line: int) -> None:
        nonlocal para
        if para:
            blocks.append(
                Block("paragraph", " ".join(para), section, {"lines": [para_start, end_line]})
            )
            para = []

    for no, raw in enumerate(lines, start=1):
        s = raw.strip()
        if not s or s.startswith(">"):
            flush(no - 1)
            header = None if not s else header
            continue
        if s.startswith("#"):
            flush(no - 1)
            level = min(len(s) - len(s.lstrip("#")), 3)
            text = s[level:].strip()
            section = (*section[: level - 1], text) if level > 1 else (text,)
            blocks.append(Block("heading", text, section, {"lines": [no, no], "level": level}))
        elif s.startswith("|"):
            flush(no - 1)
            cells = [c.strip() for c in s.strip("|").split("|")]
            if set("".join(cells)) <= {"-", ":", " "}:
                continue
            if header is None:
                header = cells
            else:
                blocks.append(
                    Block("table_row", row_text(header, cells), section, {"lines": [no, no]})
                )
        elif s.startswith(("- ", "* ")):
            flush(no - 1)
            blocks.append(Block("list_item", s[2:].strip(), section, {"lines": [no, no]}))
        else:
            if not para:
                para_start = no
            para.append(s)
    flush(len(lines))
    return ParsedDocument("markdown-lite", MD_VERSION, blocks)


def parse_json(path: Path) -> ParsedDocument:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise QuarantineError("corrupt", "json") from exc
    blocks: list[Block] = []

    def walk(node: Any, keypath: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{keypath}.{k}" if keypath else str(k))
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{keypath}[{i}]")
        else:
            blocks.append(Block("field", f"{keypath}: {node}", (), {"json_path": keypath}))

    walk(data, "")
    return ParsedDocument("json", JSON_VERSION, blocks)
