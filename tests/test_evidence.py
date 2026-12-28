"""Test the evidence and its verification."""

import pytest

from custom_components.deep_research.evidence import (
    Evidence,
    canonical_url,
    cited_numbers,
    relevant_part,
    renumber_citations,
    unsupported_numbers,
)

PAGE = (
    "Myčka Bosch SMV4 má hlučnost pouhých 42 dB v programu Eco a spotřebuje 9,5 litru "
    "vody na jeden cyklus. V testu porazila všechny ostatní."
)


@pytest.mark.parametrize(
    "quote",
    [
        "Myčka Bosch SMV4 má hlučnost pouhých 42 dB",
        "myčka  BOSCH smv4 „má“ hlucnost pouhych 42 dB",
        "má hlučnost pouhých 42 dB … spotřebuje 9,5 litru vody",
        "má hlučnost pouhých 42 dB [...] porazila všechny ostatní",
        "Myčka Bosch SMV4 má hlučnost pouhých 42 dB v programu Eco a spotřebuje 9,5 "
        "litru vody na každý cyklus",
    ],
)
def test_real_quote(quote: str) -> None:
    """Test quotes that are on the page, with small differences."""
    evidence = Evidence()
    source = evidence.add_page("https://a.example/x", "", None, "shop")
    evidence.add_findings(source, 0, [{"claim": "Quiet", "quote": quote}], PAGE)
    assert len(evidence.findings) == 1
    assert evidence.rejected == 0


@pytest.mark.parametrize(
    "quote",
    [
        "",
        "42 dB",
        "Myčka je velmi tichá a levná",
        "Myčka Bosch SMV4 má hlučnost pouhých 39 dB v programu Eco a spotřebuje 9,5 "
        "litru vody na jeden cyklus",
        "má hlučnost pouhých 42 dB … kazí se",
    ],
)
def test_invented_quote(quote: str) -> None:
    """Test quotes that are not on the page or change a number."""
    evidence = Evidence()
    source = evidence.add_page("https://a.example/x", "", None, "shop")
    evidence.add_findings(source, 0, [{"claim": "Quiet", "quote": quote}], PAGE)
    assert evidence.findings == []
    assert evidence.rejected == 1


def test_description() -> None:
    """Test how the evidence is described for the models."""
    evidence = Evidence()
    source = evidence.add_page("https://www.a.example/x#top", "", None, "shop")
    assert source.title == "a.example"
    assert evidence.add_page("http://a.example/x/", "Other", None, "news") is source
    evidence.add_findings(
        source, 0, [{"claim": "Quiet", "quote": "V testu porazila všechny"}], PAGE
    )
    assert evidence.describe() == "- [1] Quiet (a.example, shop, date unknown)"
    assert evidence.describe(quotes=True) == (
        '- [1] Quiet (quote: "V testu porazila všechny"; a.example, shop, date unknown)'
    )
    assert evidence.describe([]) == ""


def test_canonical_url() -> None:
    """Test that the same page is recognized."""
    assert (
        canonical_url("https://www.a.example/x/?utm_source=y&id=1&gclid=z#part")
        == canonical_url("http://a.example/x?id=1")
        == "a.example/x?id=1"
    )


def test_relevant_part() -> None:
    """Test that the passages about the topic are chosen from a long text."""
    filler = "Nothing important here at all.\n" * 120
    text = f"The beginning\n{filler}The dishwasher is quiet.\n{filler}The end"
    assert relevant_part(text, "dishwashers", 10000) == text
    part = relevant_part(text, "quiet dishwashers", 2600)
    assert len(part) < 2700
    assert part.startswith("The beginning")
    assert "The dishwasher is quiet." in part
    assert "[…]" in part
    assert "The end" not in part
    assert "[…]" not in relevant_part("a" * 5000, "topic", 3000)


def test_citations() -> None:
    """Test reading and renumbering citations."""
    text = "Quiet [3][7]. Cheap [7, 9]. Old [12]. A list [x]."
    assert cited_numbers(text) == [3, 7, 7, 9, 12]
    assert (
        renumber_citations(text, {3: 1, 7: 2, 9: 2})
        == "Quiet [1][2]. Cheap [2]. Old. A list [x]."
    )
    assert renumber_citations("Quiet[3].", {3: 1}) == "Quiet[1]."


def test_unsupported_numbers() -> None:
    """Test that wrong numbers are found."""
    evidence = Evidence()
    source = evidence.add_page("https://a.example/x", "", None, "shop")
    evidence.add_findings(
        source,
        0,
        [{"claim": "It costs 14 990 Kč", "quote": "hlučnost pouhých 42 dB v programu"}],
        PAGE,
    )
    text = (
        "It makes 42 dB [1]. It costs 14,990 Kč [1]. It needs 11 litres [1]. "
        "It lasts 20 years. Under 15000 Kč it is the best [1]."
    )
    assert unsupported_numbers(text, evidence, "up to 15 000 Kč") == [
        '"It needs 11 litres [1].": 11 is not in the cited evidence'
    ]
