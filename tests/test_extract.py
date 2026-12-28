"""Test the extraction of text from web pages."""

from io import BytesIO

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest

from custom_components.deep_research.errors import PageError
from custom_components.deep_research.extract import (
    decode,
    extract,
    extract_html,
    read_date,
)

LONG = "A sentence about dishwashers that is long enough to matter. " * 5


def test_main_part_is_preferred() -> None:
    """Test that menus, scripts and texts around the article are left out."""
    page = extract_html(
        f"""<html><head><title> The
        test </title><meta name="description"><meta content="x">
        <meta property="article:published_time" content="2026-11-02T10:00:00Z">
        <style>p {{ color: red }}</style></head><body>
        <nav>Menu <nav>Submenu</nav> end</nav><p>Subscribe now</p>
        <main><h1>Quiet dishwashers</h1><p>{LONG}</p>
        <ul><li>Bosch</li><li>Siemens</li></ul>
        <table><tr><th>Model</th><th>Noise</th></tr><tr><td>SMV4</td><td>42 dB</td></tr>
        </table><hr></main></main><footer>Contact</footer><script>alert(1)</script>
        </body></html>"""
    )
    assert page.title == "The test"
    assert page.published == "2026-11-02"
    assert page.text.startswith("# Quiet dishwashers\nA sentence")
    assert "- Bosch\n- Siemens\nModel | Noise\nSMV4 | 42 dB" in page.text
    for hidden in ("Menu", "Submenu", "end", "Subscribe", "Contact", "alert", "color"):
        assert hidden not in page.text


def test_date() -> None:
    """Test that only unambiguous dates are used."""
    assert read_date("20261102T10:00") == "2026-11-02"
    assert read_date("15.12.2026") is None
    assert read_date(None) is None


def test_whole_page_without_main_part() -> None:
    """Test that a short main part does not hide the content."""
    page = extract_html(f"<article>Teaser</article><div>{LONG}</div>")
    assert page.text.startswith("Teaser\nA sentence")
    assert page.published is None


def test_content_in_unusual_elements() -> None:
    """Test a page that has its whole text in an element that is usually left out."""
    assert extract_html(f"<aside>{LONG}</aside>").text == LONG.strip()


def test_structured_data() -> None:
    """Test that prices and ratings from the structured data are kept."""
    page = extract_html(
        """<meta property="og:title" content="Shop&amp;nbsp;1">
        <script type="application/ld+json">{"@graph": [
          {"@type": ["Product", "Thing"], "name": "SMV4", "dateModified": "2026-12-01T08:00",
           "offers": [{"@type": "Offer"}, {"price": "599", "priceCurrency": "EUR",
             "availability": "https://schema.org/InStock"}],
           "aggregateRating": {"ratingValue": 4.7, "reviewCount": 120}},
          {"@type": "Product", "name": "SN6", "offers": {"lowPrice": 700}},
          {"@type": "Product", "name": "Plain", "aggregateRating": {}},
          {"@type": "Product"}]}</script>
        <script type="application/ld+json">{broken</script>"""
    )
    assert page.title == "Shop 1"
    assert page.published == "2026-12-01"
    assert page.text.split("\n") == [
        "Product: SMV4; price 599 EUR; InStock; rating 4.7/5 from 120 reviews",
        "Product: SN6; price 700",
        "Product: Plain",
    ]


def _pdf(text: str, title: str | None = None) -> bytes:
    """Return a PDF document."""
    writer = PdfWriter()
    page = writer.add_blank_page(300, 300)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 10 100 Td ({text}) Tj ET".encode())
    page[NameObject("/Contents")] = writer._add_object(stream)  # noqa: SLF001
    writer.metadata = {"/Title": title} if title else None
    data = BytesIO()
    writer.write(data)
    return data.getvalue()


def test_pdf() -> None:
    """Test a PDF document that is recognized by its type or content."""
    page = extract(_pdf("Quiet dishwashers", "Study"), "application/pdf", None)
    assert (page.title, page.text) == ("Study", "Quiet dishwashers")
    page = extract(_pdf("Quiet dishwashers"), "application/octet-stream", None)
    assert (page.title, page.text) == ("", "Quiet dishwashers")


def test_broken_pdf() -> None:
    """Test a PDF document that cannot be read."""
    with pytest.raises(PageError):
        extract(b"%PDF-1.7 broken", "application/pdf", None)


def test_plain_text() -> None:
    """Test a document without markup."""
    assert extract(b" 1 < 2 ", "text/plain", None).text == "1 < 2"
    assert extract(b"<p>Hello</p>", "text/html", None).text == "Hello"


def test_decode() -> None:
    """Test the character sets."""
    assert decode("myčka".encode("cp1250"), "windows-1250") == "myčka"
    markup = '<meta charset="iso-8859-2">myčka'
    assert decode(markup.encode("iso-8859-2"), None) == markup
    assert decode("myčka".encode(), "unknown") == "myčka"
    assert decode(b"dish\xffwasher", None) == "dish\ufffdwasher"
