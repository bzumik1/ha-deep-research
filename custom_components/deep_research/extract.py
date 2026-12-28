"""Extraction of readable text from web pages and PDF documents."""

from collections.abc import Iterator
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
from io import BytesIO
import json
import logging
import re
from typing import Any, override

from pypdf import PdfReader

from .errors import PageError

logging.getLogger("pypdf").setLevel(logging.ERROR)

MAX_PDF_PAGES = 80
MIN_TEXT_LENGTH = 200
MIN_MAIN_SHARE = 0.25

ALWAYS_SKIPPED = frozenset({"script", "style", "noscript", "template", "svg", "iframe"})
BOILERPLATE = frozenset({"nav", "footer", "aside", "button", "select", "dialog"})
MAIN_TAGS = frozenset({"main", "article"})
HEADINGS = {f"h{level}": "#" * level for level in range(1, 7)}
BLOCKS = frozenset(
    {
        "address", "article", "blockquote", "br", "dd", "div", "dl", "dt", "figcaption",
        "figure", "footer", "form", "header", "hr", "li", "main", "ol", "p", "pre",
        "section", "table", "tbody", "thead", "tr", "ul", *HEADINGS,
    }
)  # fmt: skip
CELLS = frozenset({"td", "th"})
PUBLISHED_KEYS = (
    "article:modified_time",
    "article:published_time",
    "og:updated_time",
    "datemodified",
    "datepublished",
    "date",
    "dc.date",
)
META_CHARSET = re.compile(rb"<meta[^>]+charset=[\"']?\s*([\w.:-]+)", re.IGNORECASE)
DATE = re.compile(r"\s*(\d{4})-?(\d{2})-?(\d{2})")
SPACES = re.compile(r"[^\S\n]+")


@dataclass(frozen=True, slots=True)
class PageContent:
    """The readable content of a page."""

    title: str
    text: str
    published: str | None = None


class _PageParser(HTMLParser):
    """Collect the text of a page together with its metadata."""

    def __init__(self, skipped: frozenset[str]) -> None:
        """Initialize the parser."""
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.linked_data: list[str] = []
        self.title = ""
        self._skipped = skipped
        self._skip_tag: str | None = None
        self._skip_depth = 0
        self._in_title = False
        self._in_linked_data = False
        self._main_depth = 0
        self._line: list[str] = []
        self._lines: list[tuple[bool, str]] = []

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Handle the start of an element."""
        if self._skip_tag is not None:
            self._skip_depth += tag == self._skip_tag
            return
        attributes = dict(attrs)
        if tag == "meta":
            self._read_meta(attributes)
        elif tag == "title":
            self._in_title = not self.title
        elif tag in self._skipped:
            self._skip_tag = tag
            self._skip_depth = 1
            self._in_linked_data = attributes.get("type") == "application/ld+json"
        elif tag in CELLS:
            if self._line:
                self._line.append(" | ")
        elif tag in BLOCKS:
            self._end_line()
            self._main_depth += tag in MAIN_TAGS
            if tag in HEADINGS:
                self._line.append(f"{HEADINGS[tag]} ")
            elif tag == "li":
                self._line.append("- ")

    @override
    def handle_endtag(self, tag: str) -> None:
        """Handle the end of an element."""
        if self._skip_tag is not None:
            self._skip_depth -= tag == self._skip_tag
            if not self._skip_depth:
                self._skip_tag = None
                self._in_linked_data = False
        elif tag == "title":
            self._in_title = False
        elif tag in BLOCKS:
            self._end_line()
            if tag in MAIN_TAGS:
                self._main_depth = max(0, self._main_depth - 1)

    @override
    def handle_data(self, data: str) -> None:
        """Handle text."""
        if self._in_linked_data:
            self.linked_data.append(data)
        elif self._skip_tag is not None:
            return
        elif self._in_title:
            self.title += data
        else:
            self._line.append(data.replace("\n", " "))

    def text(self) -> str:
        """Return the text of the main part, or of the whole page without one."""
        self._end_line()
        whole = "\n".join(line for _, line in self._lines)
        main = "\n".join(line for in_main, line in self._lines if in_main)
        if len(main) >= max(MIN_TEXT_LENGTH, MIN_MAIN_SHARE * len(whole)):
            return main
        return whole

    def _read_meta(self, attributes: dict[str, str | None]) -> None:
        """Remember a metadata element."""
        key = (
            attributes.get("property")
            or attributes.get("name")
            or attributes.get("itemprop")
        )
        if key and (content := attributes.get("content")):
            self.meta.setdefault(key.casefold(), content.strip())

    def _end_line(self) -> None:
        """Finish the current line."""
        line = SPACES.sub(" ", "".join(self._line)).strip()
        self._line = []
        if line.strip("#-| "):
            self._lines.append((self._main_depth > 0, line))


def _parse(markup: str, skipped: frozenset[str]) -> _PageParser:
    """Parse a page."""
    parser = _PageParser(skipped)
    parser.feed(markup)
    parser.close()
    return parser


def _walk(node: Any) -> Iterator[dict[str, Any]]:
    """Return every object of a JSON document."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _linked_objects(documents: list[str]) -> Iterator[dict[str, Any]]:
    """Return the objects of the structured data of a page."""
    for document in documents:
        try:
            yield from _walk(json.loads(document, strict=False))
        except ValueError, RecursionError:
            continue


def _is_type(node: dict[str, Any], name: str) -> bool:
    """Return whether an object of the structured data has a type."""
    kind = node.get("@type")
    return kind == name or (isinstance(kind, list) and name in kind)


def _describe_product(node: dict[str, Any]) -> str:
    """Describe a product with its price and rating."""
    parts = [f"Product: {node.get('name')}"]
    for offer in _walk(node.get("offers")):
        price = offer.get("price") or offer.get("lowPrice")
        if price:
            parts.append(f"price {price} {offer.get('priceCurrency', '')}".strip())
            if availability := offer.get("availability"):
                parts.append(str(availability).rsplit("/", 1)[-1])
            break
    rating = node.get("aggregateRating")
    if isinstance(rating, dict) and rating.get("ratingValue"):
        count = rating.get("reviewCount") or rating.get("ratingCount") or "?"
        best = rating.get("bestRating", 5)
        parts.append(f"rating {rating['ratingValue']}/{best} from {count} reviews")
    return "; ".join(parts)


def read_date(text: str | None) -> str | None:
    """Return the day of a date and time in the ISO format."""
    match = DATE.match(text or "")
    return "-".join(match.groups()) if match else None


def extract_html(markup: str) -> PageContent:
    """Extract the readable content of an HTML page."""
    parser = _parse(markup, ALWAYS_SKIPPED | BOILERPLATE)
    text = parser.text()
    if len(text) < MIN_TEXT_LENGTH:
        text = max(text, _parse(markup, ALWAYS_SKIPPED).text(), key=len)
    objects = [*_linked_objects(parser.linked_data)]
    products = dict.fromkeys(
        _describe_product(node)
        for node in objects
        if _is_type(node, "Product") and node.get("name")
    )
    dates = [node.get("dateModified") or node.get("datePublished") for node in objects]
    published = next(
        (parser.meta[key] for key in PUBLISHED_KEYS if key in parser.meta),
        next((date for date in dates if isinstance(date, str)), None),
    )
    title = parser.meta.get("og:title") or parser.title
    return PageContent(
        title=" ".join(unescape(title).split()),
        text="\n".join([*[*products][:20], text]).strip(),
        published=read_date(published),
    )


def extract_pdf(data: bytes) -> PageContent:
    """Extract the text of a PDF document."""
    try:
        reader = PdfReader(BytesIO(data))
        text = "\n\n".join(page.extract_text() for page in reader.pages[:MAX_PDF_PAGES])
        title = reader.metadata.title if reader.metadata else None
    except Exception as err:
        raise PageError("The PDF document cannot be read") from err
    return PageContent(title=title or "", text=text.strip())


def decode(data: bytes, charset: str | None) -> str:
    """Decode a page with the declared character set."""
    if match := META_CHARSET.search(data[:4096]):
        charset = charset or match[1].decode("ascii")
    for encoding in (charset or "utf-8", "utf-8"):
        try:
            return data.decode(encoding)
        except LookupError, UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def extract(data: bytes, content_type: str, charset: str | None) -> PageContent:
    """Extract the readable content of a downloaded document."""
    if content_type == "application/pdf" or data.startswith(b"%PDF-"):
        return extract_pdf(data)
    text = decode(data, charset)
    if content_type in ("text/plain", "text/markdown"):
        return PageContent(title="", text=text.strip())
    return extract_html(text)
