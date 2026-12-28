"""Evidence collected from web pages and its verification."""

from dataclasses import dataclass, field
from itertools import pairwise
import re
import unicodedata

from yarl import URL

MIN_QUOTE_WORDS = 3
MIN_QUOTE_MATCH = 0.8
SHINGLE = 3
BLOCK_LENGTH = 1200
STEM_LENGTH = 5
GAP = "\n[…]\n"

WORD = re.compile(r"\w+")
ELLIPSIS = re.compile(r"\[?(?:…|\.{3,})\]?")
NUMBER = re.compile(r"\d+(?:[ .,\u00a0\u202f]\d+)*")
CITATION = re.compile(r"\s?\[(\d+(?:\s*[,;]\s*\d+)*)\]")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[^\s\d])|(?<=\])\s+(?=[^\s\[])|\n+")
TRACKING = re.compile(r"^(?:utm_\w+|gclid|fbclid|msclkid|srsltid)$")


@dataclass(slots=True)
class Source:
    """A web page that was opened and read."""

    number: int
    url: str
    title: str
    kind: str = "other"
    published: str | None = None

    @property
    def site(self) -> str:
        """Return the name of the website."""
        return site_of(self.url)


@dataclass(slots=True)
class Finding:
    """A statement with the passage of a page that supports it."""

    source: Source
    claim: str
    quote: str
    topic: int


@dataclass(slots=True)
class Evidence:
    """Everything that was found."""

    sources: dict[str, Source] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    rejected: int = 0

    def add_page(
        self, url: str, title: str, published: str | None, kind: str
    ) -> Source:
        """Add a page, or return the page that is already known."""
        return self.sources.setdefault(
            canonical_url(url),
            Source(len(self.sources) + 1, url, title or site_of(url), kind, published),
        )

    def add_findings(
        self, source: Source, topic: int, found: list[dict[str, str]], text: str
    ) -> bool:
        """Add the statements whose quotes are on the page and return if there are any."""
        known = len(self.findings)
        words = plain_words(text)
        page = f" {' '.join(words)} "
        shingles = set(_shingles(words))
        for item in found:
            if quote_is_on_page(item["quote"], page, shingles):
                self.findings.append(
                    Finding(source, item["claim"], item["quote"], topic)
                )
            else:
                self.rejected += 1
        return len(self.findings) > known

    def describe(
        self, findings: list[Finding] | None = None, *, quotes: bool = False
    ) -> str:
        """Describe the statements for a language model."""
        return "\n".join(
            f"- [{finding.source.number}] {finding.claim} "
            f"({f'quote: "{finding.quote}"; ' if quotes else ''}{finding.source.site}, "
            f"{finding.source.kind}, {finding.source.published or 'date unknown'})"
            for finding in (self.findings if findings is None else findings)
        )


def plain_words(text: str) -> list[str]:
    """Return the words of a text without case and diacritics."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return WORD.findall(
        "".join(char for char in decomposed if not unicodedata.combining(char))
    )


def _shingles(words: list[str]) -> list[tuple[str, ...]]:
    """Return the overlapping groups of words."""
    return [
        tuple(words[start : start + SHINGLE])
        for start in range(len(words) - SHINGLE + 1)
    ]


def quote_is_on_page(quote: str, page: str, shingles: set[tuple[str, ...]]) -> bool:
    """Return whether every part of a quote is on the page."""
    parts = [words for part in ELLIPSIS.split(quote) if (words := plain_words(part))]
    if sum(map(len, parts)) < MIN_QUOTE_WORDS:
        return False
    for words in parts:
        if f" {' '.join(words)} " in page:
            continue
        groups = _shingles(words)
        matches = sum(group in shingles for group in groups)
        if not groups or matches / len(groups) < MIN_QUOTE_MATCH:
            return False
        if any(word.isdigit() and f" {word} " not in page for word in words):
            return False
    return True


def site_of(url: str) -> str:
    """Return the website of an address."""
    return (URL(url).host or "").removeprefix("www.")


def canonical_url(url: str) -> str:
    """Return an address without the parts that do not change the page."""
    address = URL(url).with_fragment(None)
    query = [item for item in address.query.items() if not TRACKING.match(item[0])]
    host = (address.host or "").removeprefix("www.")
    path = address.path.rstrip("/")
    return f"{host}{path}?{'&'.join(f'{key}={value}' for key, value in query)}"


def relevant_part(text: str, topic: str, limit: int) -> str:
    """Return the passages of a long text that fit the topic best."""
    if len(text) <= limit:
        return text
    blocks: list[str] = [""]
    for line in text.split("\n"):
        for start in range(0, len(line) or 1, BLOCK_LENGTH):
            part = line[start : start + BLOCK_LENGTH]
            if len(blocks[-1]) + len(part) > BLOCK_LENGTH:
                blocks.append(part)
            else:
                blocks[-1] = f"{blocks[-1]}\n{part}" if blocks[-1] else part
    stems = {word[:STEM_LENGTH] for word in plain_words(topic) if len(word) > 2}
    scores = [
        len(stems & {word[:STEM_LENGTH] for word in plain_words(block)})
        for block in blocks
    ]
    ranked = sorted(
        range(len(blocks)), key=lambda index: (index != 0, -scores[index], index)
    )
    chosen: list[int] = []
    length = 0
    for index in ranked:
        if length + len(blocks[index]) > limit:
            break
        chosen.append(index)
        length += len(blocks[index])
    chosen.sort()
    passages = blocks[chosen[0]]
    for previous, index in pairwise(chosen):
        passages += ("\n" if index == previous + 1 else GAP) + blocks[index]
    return passages


def cited_numbers(text: str) -> list[int]:
    """Return the numbers of the sources cited in a text."""
    return [
        int(number)
        for match in CITATION.finditer(text)
        for number in re.findall(r"\d+", match[1])
    ]


def renumber_citations(text: str, numbers: dict[int, int]) -> str:
    """Replace the numbers of the sources and drop the unknown ones."""

    def replace(match: re.Match[str]) -> str:
        known = [
            numbers[int(number)]
            for number in re.findall(r"\d+", match[1])
            if int(number) in numbers
        ]
        if not known:
            return ""
        space = " " if match[0][0].isspace() else ""
        return space + "".join(f"[{number}]" for number in dict.fromkeys(known))

    return CITATION.sub(replace, text)


def digits(text: str) -> set[str]:
    """Return the numbers of a text without separators."""
    return {re.sub(r"\D", "", match[0]) for match in NUMBER.finditer(text)}


def unsupported_numbers(text: str, evidence: Evidence, extra: str = "") -> list[str]:
    """Return the sentences with numbers that are not in the cited evidence."""
    problems = []
    for sentence in SENTENCE_END.split(text):
        cited = set(cited_numbers(sentence))
        known = digits(extra)
        for finding in evidence.findings:
            if finding.source.number in cited:
                known |= digits(f"{finding.claim} {finding.quote}")
        missing = sorted(
            number
            for number in digits(CITATION.sub("", sentence)) - known
            if len(number) > 1
        )
        if cited and missing:
            problems.append(
                f'"{sentence.strip()}": {", ".join(missing)} is not in the cited evidence'
            )
    return problems
