"""Render the synthetic SharePoint content (Markdown sources) as .docx files.

    python -m agents.asset_management.08_rfp_copilot.sharepoint.build_docs

Sources live in ``data/woodgrove-am/sharepoint/<site>/*.md``; output goes to the build
folder, never into the repository. Supports the subset of Markdown the sources
use: headings, paragraphs, bullet and numbered lists, tables, and **bold**.
"""

from __future__ import annotations

import re
from pathlib import Path

from ..config import BUILD_DIR, DATA_DIR

SOURCE_DIR = DATA_DIR / "sharepoint"
OUTPUT_DIR = BUILD_DIR / "sharepoint"
SITES = {
    "rfp-library": {
        "display_name": "Woodgrove RFP Content Library",
        "mail_nickname": "woodgrove-rfp-library",
        "description": "Approved RFP/DDQ content: firm overview, investment processes, policies, answer library (synthetic).",
    },
    "compliance": {
        "display_name": "Woodgrove Marketing Compliance",
        "mail_nickname": "woodgrove-marketing-compliance",
        "description": "Marketing Review policy and standard disclosures for RFP/DDQ responses (synthetic).",
    },
}

_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _add_runs(paragraph, text: str) -> None:
    position = 0
    for match in _BOLD.finditer(text):
        if match.start() > position:
            paragraph.add_run(text[position : match.start()])
        paragraph.add_run(match.group(1)).bold = True
        position = match.end()
    if position < len(text):
        paragraph.add_run(text[position:])


def _table(document, rows: list[str]) -> None:
    cells = [[c.strip() for c in row.strip().strip("|").split("|")] for row in rows]
    cells = [row for row in cells if not all(set(c) <= {"-", ":", " "} for c in row)]
    table = document.add_table(rows=len(cells), cols=len(cells[0]))
    table.style = "Light Grid Accent 1"
    for r, row in enumerate(cells):
        for c, value in enumerate(row):
            cell = table.cell(r, c)
            cell.text = ""
            _add_runs(cell.paragraphs[0], value)
            if r == 0:
                for run in cell.paragraphs[0].runs:
                    run.bold = True


def render(markdown: str, target: Path) -> None:
    from docx import Document

    document = Document()
    lines = markdown.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        if line.startswith("|"):
            block = []
            while i < len(lines) and lines[i].startswith("|"):
                block.append(lines[i])
                i += 1
            _table(document, block)
            continue
        heading = re.match(r"^(#{1,3})\s+(.*)$", line)
        if heading:
            document.add_heading(heading.group(2), level=len(heading.group(1)) - 1 if len(heading.group(1)) > 1 else 0)
        elif re.match(r"^\s*[-*]\s+", line):
            _add_runs(document.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*]\s+", "", line))
        elif re.match(r"^\s*\d+\.\s+", line):
            _add_runs(document.add_paragraph(style="List Number"), re.sub(r"^\s*\d+\.\s+", "", line))
        else:
            paragraph = [line.strip()]
            while i + 1 < len(lines) and lines[i + 1].strip() and not re.match(r"^(#|\||\s*[-*]\s|\s*\d+\.\s)", lines[i + 1]):
                i += 1
                paragraph.append(lines[i].strip())
            _add_runs(document.add_paragraph(), " ".join(paragraph))
        i += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    document.save(target)


def build() -> dict[str, list[Path]]:
    built: dict[str, list[Path]] = {}
    for site in SITES:
        for source in sorted((SOURCE_DIR / site).glob("*.md")):
            target = OUTPUT_DIR / site / f"{source.stem}.docx"
            render(source.read_text(encoding="utf-8"), target)
            built.setdefault(site, []).append(target)
    return built


def main() -> None:
    for site, files in build().items():
        print(f"{site}: {len(files)} documents -> {OUTPUT_DIR / site}")


if __name__ == "__main__":
    main()
