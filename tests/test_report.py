"""Test the report."""

from typing import Any

from custom_components.deep_research.report import (
    Report,
    ReportSection,
    ReportSource,
    render_markdown,
)

from . import LABELS


def create_report(**changes: Any) -> Report:
    """Return a report."""
    values: dict[str, Any] = {
        "title": "Quiet <dishwashers>",
        "question": "Which one is quiet?",
        "language": "en",
        "answer": "Buy the **Bosch** [1].",
        "spoken": "Buy the Bosch.",
        "confidence": "medium",
        "confidence_reason": "Medium, there is one test.",
        "labels": LABELS,
        "sections": [ReportSection("Noise & price", "It makes 42 dB [1].")],
        "assumptions": ["It is 60 cm wide."],
        "open_questions": ["How long does it last?"],
        "sources": [
            ReportSource(
                1, "https://a.example/?a=1&b=2", "Test", "a.example", "2026-11-02"
            ),
            ReportSource(2, "https://b.example/", "Shop", "b.example"),
        ],
        "statistics": {"pages": 2},
    }
    return Report(**(values | changes))


def test_storage() -> None:
    """Test that a report survives storing."""
    report = create_report()
    assert Report.from_dict(report.as_dict()) == report


def test_markdown() -> None:
    """Test the report as Markdown."""
    assert create_report().as_markdown() == (
        "# Quiet <dishwashers>\n\n"
        "## Answer\n\nBuy the **Bosch** [1].\n\n"
        "**Confidence:** Medium, there is one test.\n\n"
        "## Noise & price\n\nIt makes 42 dB [1].\n\n"
        "## What remains open\n\n- How long does it last?\n\n"
        "## Assumptions\n\n- It is 60 cm wide.\n\n"
        "## Sources\n\n"
        "1. [Test](https://a.example/?a=1&b=2) – a.example, 2026-11-02\n"
        "2. [Shop](https://b.example/) – b.example"
    )


def test_html() -> None:
    """Test the report as a web page."""
    page = create_report(assumptions=[]).as_html()
    assert '<html lang="en">' in page
    assert "<title>Quiet &lt;dishwashers&gt;</title>" in page
    assert '<strong>Bosch</strong> <sup><a href="#source-1">1</a></sup>' in page
    assert "<h2>Noise &amp; price</h2>" in page
    assert 'href="https://a.example/?a=1&amp;b=2"' in page
    assert "Assumptions" not in page


def test_blocks() -> None:
    """Test all kinds of blocks."""
    text = """First line
second line
# Heading
- one
  continued
- *two* and `code`

1. first
2) second

| Model | Noise |
|---|:--:|
| SMV4 | 42 dB |

a | b
[link](https://a.example/x)"""
    assert render_markdown(text).split("\n") == [
        "<p>First line second line</p>",
        "<h3>Heading</h3>",
        "<ul><li>one continued</li><li><em>two</em> and <code>code</code></li></ul>",
        "<ol><li>first</li><li>second</li></ol>",
        '<div class="table"><table><thead><tr><th>Model</th><th>Noise</th></tr></thead>'
        "<tbody><tr><td>SMV4</td><td>42 dB</td></tr></tbody></table></div>",
        "<p>a | b</p>",
        '<p><a href="https://a.example/x" rel="noopener noreferrer">link</a></p>',
    ]


def test_dangerous_text() -> None:
    """Test that text from the web cannot add code to the page."""
    result = render_markdown(
        "<script>alert(1)</script> [x](javascript:alert(1)) "
        '[y](https://a.example/"onclick="alert(1))'
    )
    assert "<script" not in result
    assert "<a href" not in result or '"onclick' not in result
    assert "javascript:" not in result.replace("[x](javascript:alert(1))", "")
