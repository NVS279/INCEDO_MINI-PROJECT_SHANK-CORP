"""Public reference documents: extract readable text from a fetched page and render the notice.

The extractor is deliberately simple (headings, paragraphs, leaf list items inside <main>) and
never executes scripts or follows links. Its output is reviewed and committed as
`data/templates/external/<doc>.md`; the corpus build renders that reviewed copy, so a changed web
page never silently changes the corpus.
"""

from __future__ import annotations

from typing import Any

import yaml

from shank_assistant.corpus.facts import DATA_DIR

SOURCES_FILE = DATA_DIR / "external_sources.yaml"
_TYPO = str.maketrans(
    {
        "\u2019": "'",  # typographic quotes, dashes, ellipsis, nbsp, bullet -> ASCII
        "\u2018": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2014": " - ",
        "\u2013": "-",
        "\u2026": "...",
        "\u00a0": " ",
        "\u2022": "-",
    }
)
# Page furniture that is not part of the publication's content.
_DROP_LINES = {
    "### Archived Content",
    "- English",
    "- Español",
    "Return to top",
    "Return to Secure Our World",
}
_STOP_HEADINGS = ("## Related Content", "### Related", "## Emergency Planning Resources")


def extract_main_text(html: str) -> str:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for t in soup(
        ["script", "style", "nav", "header", "footer", "aside", "form", "noscript", "svg"]
    ):
        t.decompose()
    main = soup.find("main") or soup.body
    out: list[str] = []
    if main is None:
        return ""
    for el in main.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
        txt = " ".join(el.get_text(" ").split()).translate(_TYPO)
        if len(txt) < 3:
            continue
        if el.name in ("h1", "h2", "h3", "h4"):
            out.append("#" * int(el.name[1]) + " " + txt)
        elif el.name == "li":
            if not el.find(["p", "li"]):
                out.append("- " + txt)
        elif not el.find_parent("li"):
            out.append(txt)
    return clean_lines(out)


def clean_lines(lines: list[str]) -> str:
    out: list[str] = []
    for raw in lines:
        if raw.startswith(_STOP_HEADINGS):
            break
        if raw.strip() in _DROP_LINES:
            continue
        line = " ".join(raw.replace(" ,", ",").replace(" .", ".").split())
        if line.startswith("# "):  # the page title becomes a section under the notice title
            line = "#" + line
        # Blank line between blocks so the markup parser sees separate paragraphs; consecutive
        # bullets stay together as one list.
        together = out and line.startswith("- ") and out[-1].lstrip("\n").startswith("- ")
        out.append(("\n" if together else "\n\n") + line if out else line)
    return "".join(out) + "\n"


def load_sources() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(SOURCES_FILE.read_text(encoding="utf-8"))
    return data


def notice(doc_id: str) -> str:
    """Source/licence block placed at the top of every rendered external document."""
    data = load_sources()
    s = data["sources"][doc_id]
    return (
        f"# {s['title']}\n\n"
        "| Field | Value |\n|---|---|\n"
        f"| Document type | External public reference (not a SHANK CORP policy) |\n"
        f"| Publisher | {s['publisher']} |\n"
        f"| Source | {s['url']} |\n"
        f"| Retrieved | {s.get('retrieved', data['retrieved'])} |\n"
        f"| Licence | {data['licence']} |\n\n"
    )
