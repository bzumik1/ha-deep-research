"""The report of a research."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from html import escape
import re
from typing import Any, Self

BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
ITALIC = re.compile(r"(?<![\w*])[*_](?=[^\s*_])(.+?)(?<=[^\s*_])[*_](?![\w*])")
CODE = re.compile(r"`([^`]+)`")
LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
REFERENCE = re.compile(r"\[(\d+)\](?!\()")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
ITEM = re.compile(r"^(\s*)(?:([-*+])|\d+[.)])\s+(.*)$")
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")

PAGE = """\
<!DOCTYPE html>
<html lang="{language}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; --text: #1c1c1e; --muted: #5f6368; --line: #d9dce1;
  --page: #ffffff; --box: #f2f6fb; --accent: #0b63b0; }}
@media (prefers-color-scheme: dark) {{ :root {{ --text: #e6e7ea; --muted: #a3a8b0;
  --line: #3a3e45; --page: #16181c; --box: #1f252d; --accent: #7cb8f2; }} }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--page); color: var(--text);
  font: 1.0625rem/1.6 system-ui, sans-serif; overflow-wrap: anywhere; }}
main {{ max-width: 44rem; margin: 0 auto; padding: 1.5rem 1.125rem 4rem; }}
h1 {{ font-size: 1.625rem; line-height: 1.25; margin: 0 0 .5rem; text-wrap: balance; }}
h2 {{ font-size: 1.25rem; line-height: 1.3; margin: 2.25rem 0 .5rem; }}
h3, h4, h5, h6 {{ font-size: 1.0625rem; margin: 1.5rem 0 .25rem; }}
p, ul, ol {{ margin: 0 0 .875rem; }} ul, ol {{ padding-left: 1.375rem; }}
a {{ color: var(--accent); }} code {{ font-size: .9em; }}
.question {{ color: var(--muted); margin-bottom: 1.5rem; }}
.answer {{ background: var(--box); border-radius: .75rem; padding: 1rem 1.125rem .25rem; }}
.answer h2 {{ margin-top: 0; }}
.table {{ overflow-x: auto; margin: 0 0 1rem; }}
table {{ border-collapse: collapse; font-size: .9375rem; }}
th, td {{ text-align: left; vertical-align: top; padding: .5rem .75rem .5rem 0;
  border-bottom: 1px solid var(--line); min-width: 6rem; }}
sup a {{ text-decoration: none; padding: 0 .1em; }}
.sources li {{ margin-bottom: .5rem; }} .sources span {{ color: var(--muted); }}
:target {{ background: var(--box); }}
</style>
</head>
<body><main>
{body}
</main></body>
</html>
"""


@dataclass(slots=True)
class ReportSection:
    """A section of a report."""

    heading: str
    text: str


@dataclass(slots=True)
class ReportSource:
    """A source that a report cites."""

    number: int
    url: str
    title: str
    site: str
    published: str | None = None


@dataclass(slots=True)
class Report:
    """The result of a research."""

    title: str
    question: str
    language: str
    answer: str
    spoken: str
    confidence: str
    confidence_reason: str
    labels: dict[str, str]
    sections: list[ReportSection] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    open_questions: list[str] = field(default_factory=list)
    sources: list[ReportSource] = field(default_factory=list)
    statistics: dict[str, int] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Create a report from stored data."""
        return cls(
            **{
                **data,
                "sections": [ReportSection(**item) for item in data["sections"]],
                "sources": [ReportSource(**item) for item in data["sources"]],
            }
        )

    def as_dict(self) -> dict[str, Any]:
        """Return the data to store."""
        return asdict(self)

    def as_markdown(self) -> str:
        """Return the whole report as Markdown."""
        labels = self.labels
        parts = [
            f"# {self.title}",
            f"## {labels['answer']}\n\n{self.answer}",
            f"**{labels['confidence']}:** {self.confidence_reason}",
            *(f"## {section.heading}\n\n{section.text}" for section in self.sections),
        ]
        for key, items in (
            ("open_questions", self.open_questions),
            ("assumptions", self.assumptions),
        ):
            if items:
                lines = "\n".join(f"- {item}" for item in items)
                parts.append(f"## {labels[key]}\n\n{lines}")
        sources = "\n".join(
            f"{source.number}. [{source.title}]({source.url}) – {source.site}"
            f"{f', {source.published}' if source.published else ''}"
            for source in self.sources
        )
        parts.append(f"## {labels['sources']}\n\n{sources}")
        return "\n\n".join(parts)

    def as_html(self) -> str:
        """Return the report as a web page."""
        labels = self.labels
        parts = [
            f"<h1>{escape(self.title)}</h1>",
            f'<p class="question">{escape(self.question)}</p>',
            f'<section class="answer"><h2>{escape(labels["answer"])}</h2>',
            render_markdown(self.answer),
            f"<p><strong>{escape(labels['confidence'])}:</strong> "
            f"{escape(self.confidence_reason)}</p></section>",
        ]
        parts.extend(
            f"<h2>{escape(section.heading)}</h2>\n{render_markdown(section.text)}"
            for section in self.sections
        )
        for key, items in (
            ("open_questions", self.open_questions),
            ("assumptions", self.assumptions),
        ):
            if items:
                lines = "".join(f"<li>{render_inline(item)}</li>" for item in items)
                parts.append(f"<h2>{escape(labels[key])}</h2><ul>{lines}</ul>")
        sources = "".join(
            f'<li id="source-{source.number}" value="{source.number}">'
            f'<a href="{escape(source.url)}" rel="noopener noreferrer">'
            f"{escape(source.title)}</a> <span>{escape(source.site)}"
            f"{f', {escape(source.published)}' if source.published else ''}</span></li>"
            for source in self.sources
        )
        parts.append(
            f'<h2>{escape(labels["sources"])}</h2><ol class="sources">{sources}</ol>'
        )
        return PAGE.format(
            language=escape(self.language),
            title=escape(self.title),
            body="\n".join(parts),
        )


def render_inline(text: str) -> str:
    """Render the inline elements of Markdown as safe HTML."""
    result = escape(text)
    result = CODE.sub(r"<code>\1</code>", result)
    result = LINK.sub(r'<a href="\2" rel="noopener noreferrer">\1</a>', result)
    result = REFERENCE.sub(r'<sup><a href="#source-\1">\1</a></sup>', result)
    result = BOLD.sub(r"<strong>\1</strong>", result)
    return ITALIC.sub(r"<em>\1</em>", result)


def _cells(line: str) -> list[str]:
    """Return the cells of a table row."""
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _render_table(lines: list[str]) -> str:
    """Render a table."""
    head = "".join(f"<th>{render_inline(cell)}</th>" for cell in _cells(lines[0]))
    rows = "".join(
        f"<tr>{''.join(f'<td>{render_inline(cell)}</td>' for cell in _cells(line))}</tr>"
        for line in lines[2:]
    )
    return (
        f'<div class="table"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{rows}</tbody></table></div>"
    )


def _render_list(lines: list[str]) -> str:
    """Render a list with its continuation lines."""
    first = ITEM.match(lines[0])
    tag = "ul" if first and first[2] else "ol"
    items: list[str] = []
    for line in lines:
        if match := ITEM.match(line):
            items.append(render_inline(match[3]))
        else:
            items[-1] += f" {render_inline(line.strip())}"
    return f"<{tag}>{''.join(f'<li>{item}</li>' for item in items)}</{tag}>"


def _blocks(text: str) -> list[list[str]]:
    """Split Markdown into blocks of lines that belong together."""
    blocks: list[list[str]] = []
    open_kind = ""
    for line in text.splitlines():
        if not line.strip():
            open_kind = ""
            continue
        if HEADING.match(line):
            blocks.append([line])
            open_kind = ""
            continue
        kind = "item" if ITEM.match(line) else "table" if "|" in line else "text"
        if open_kind and (kind == open_kind or (open_kind, kind) == ("item", "text")):
            blocks[-1].append(line)
        else:
            blocks.append([line])
            open_kind = kind
    return blocks


def render_markdown(text: str) -> str:
    """Render Markdown as safe HTML."""
    parts = []
    for lines in _blocks(text):
        if heading := HEADING.match(lines[0]):
            level = min(max(len(heading[1]), 3), 6)
            parts.append(f"<h{level}>{render_inline(heading[2])}</h{level}>")
        elif len(lines) > 1 and TABLE_RULE.match(lines[1]):
            parts.append(_render_table(lines))
        elif ITEM.match(lines[0]):
            parts.append(_render_list(lines))
        else:
            parts.append(f"<p>{render_inline(' '.join(map(str.strip, lines)))}</p>")
    return "\n".join(parts)
