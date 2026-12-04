"""A tiny document model shared by all writers ("markup-lite").

Templates render to a Markdown subset; `parse_markup` turns it into elements that each format
writer (PDF, DOCX, PPTX, HTML, scan, text) lays out natively. One content source, many formats,
so the same fact appears identically whatever the file type.

Supported lines: `# H1`, `## H2`, `### H3`, `- bullet`, `| a | b |` tables (first row = header,
a `|---|` separator row is skipped), blank-line separated paragraphs.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Heading:
    level: int
    text: str


@dataclass(frozen=True)
class Para:
    text: str


@dataclass(frozen=True)
class Bullets:
    items: tuple[str, ...]


@dataclass(frozen=True)
class Table:
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    caption: str = ""


Element = Heading | Para | Bullets | Table


@dataclass
class _State:
    out: list[Element] = field(default_factory=list)
    para: list[str] = field(default_factory=list)
    bullets: list[str] = field(default_factory=list)
    table: list[tuple[str, ...]] = field(default_factory=list)

    def flush(self) -> None:
        if self.para:
            self.out.append(Para(" ".join(self.para)))
            self.para = []
        if self.bullets:
            self.out.append(Bullets(tuple(self.bullets)))
            self.bullets = []
        if self.table:
            self.out.append(Table(self.table[0], tuple(self.table[1:])))
            self.table = []


def _cells(line: str) -> tuple[str, ...]:
    return tuple(c.strip() for c in line.strip().strip("|").split("|"))


def parse_markup(text: str) -> list[Element]:
    st = _State()
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            st.flush()
            continue
        if stripped.startswith("#"):
            st.flush()
            level = len(stripped) - len(stripped.lstrip("#"))
            st.out.append(Heading(min(level, 3), stripped[level:].strip()))
        elif stripped.startswith("|"):
            if st.para or st.bullets:
                st.flush()
            if set(stripped.replace("|", "").strip()) <= {"-", ":", " "}:
                continue  # separator row
            st.table.append(_cells(stripped))
        elif stripped.startswith("- "):
            if st.para or st.table:
                st.flush()
            st.bullets.append(stripped[2:].strip())
        else:
            if st.bullets or st.table:
                st.flush()
            st.para.append(stripped)
    st.flush()
    return st.out


def plain_lines(elements: list[Element]) -> list[str]:
    """Plain-text rendering (used for scans and .md/.txt checks)."""
    lines: list[str] = []
    for el in elements:
        if isinstance(el, Heading):
            lines += ["", el.text.upper() if el.level == 1 else el.text, ""]
        elif isinstance(el, Para):
            lines += [el.text, ""]
        elif isinstance(el, Bullets):
            lines += [f"  * {i}" for i in el.items] + [""]
        else:
            widths = [max(len(r[i]) for r in (el.header, *el.rows)) for i in range(len(el.header))]
            for r in (el.header, *el.rows):
                lines.append("  ".join(c.ljust(w) for c, w in zip(r, widths, strict=False)))
            lines.append("")
    return lines
