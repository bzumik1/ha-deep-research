"""The research itself."""

import asyncio
from collections import Counter
from collections.abc import Callable, Coroutine, Iterable, Iterator
from dataclasses import dataclass, field, replace
import secrets
from typing import Any, Final

from yarl import URL

from homeassistant.util import dt as dt_util

from . import prompts
from .const import LOGGER, Depth, Stage
from .errors import ModelError, PageError, ResearchError, SearchAuthError, SearchError
from .evidence import (
    Evidence,
    Finding,
    canonical_url,
    cited_numbers,
    relevant_part,
    renumber_citations,
    site_of,
    unsupported_numbers,
)
from .extract import PageContent
from .model import LanguageModel
from .report import Report, ReportSection, ReportSource
from .search import SearchProvider, SearchResult
from .web import WebReader

ASSESSED_QUERIES = 3
MAX_PAGE_LENGTH = 30000
MAX_PAGES_PER_SITE = 2
MAX_RESULTS = 40
MAX_SNIPPET_LENGTH = 300
MIN_CONTENT_LENGTH = 500
PARALLEL_PAGES = 6
SPARE_PAGES = 3
UPDATE_FINDINGS = 12
UNREADABLE_SITES = frozenset(
    {
        "facebook.com", "instagram.com", "pinterest.com", "tiktok.com", "twitter.com",
        "x.com", "youtu.be", "youtube.com",
    }
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Limits:
    """How much work a research may do."""

    topics: int
    rounds: int
    pages_per_round: int
    pages: int
    searches: int
    sections: int
    section_words: int
    challenge: bool
    minutes: int = 20


LIMITS: Final = {
    Depth.QUICK: Limits(2, 1, 4, 8, 8, 2, 150, challenge=False),
    Depth.STANDARD: Limits(4, 2, 4, 30, 30, 4, 220, challenge=True),
    Depth.DEEP: Limits(6, 3, 5, 80, 80, 6, 300, challenge=True),
}


@dataclass(slots=True)
class Topic:
    """A part of the question."""

    number: int
    question: str
    queries: list[str]
    unread: list[SearchResult] = field(default_factory=list)
    sites: Counter[str] = field(default_factory=Counter)


async def _async_all[T](jobs: Iterable[Coroutine[Any, Any, T]]) -> list[T]:
    """Run jobs together and stop all of them when one fails."""
    try:
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(job) for job in jobs]
    except BaseExceptionGroup as errors:
        for error in _leaves(errors):
            if isinstance(error, ResearchError):
                raise error from None
        raise
    return [task.result() for task in tasks]


def _leaves(error: BaseException) -> Iterator[BaseException]:
    """Return the errors in a group."""
    if isinstance(error, BaseExceptionGroup):
        for item in error.exceptions:
            yield from _leaves(item)
    else:
        yield error


class Researcher:
    """Answer one question from the web.

    The code decides what happens next, what is opened and what counts as evidence. The
    models only plan, read, judge and write.
    """

    def __init__(
        self,
        question: str,
        *,
        country: str,
        search: SearchProvider,
        reader: WebReader,
        research_model: LanguageModel,
        reading_model: LanguageModel,
        limits: Limits,
        on_progress: Callable[[Stage, int], None],
    ) -> None:
        """Initialize the research."""
        self.evidence = Evidence()
        self.pages = 0
        self.searches = 0
        self._question = question
        self._country = country
        self._search = search
        self._reader = reader
        self._research_model = research_model
        self._reading_model = reading_model
        self._limits = limits
        self._on_progress = on_progress
        self._today = dt_util.now().date().isoformat()
        self._deadline = asyncio.get_running_loop().time() + limits.minutes * 60
        self._parallel_searches = asyncio.Semaphore(search.parallel)
        self._parallel_pages = asyncio.Semaphore(PARALLEL_PAGES)
        self._queries: dict[str, None] = {}
        self._opened: set[str] = set()
        self._language = ""
        self._language_code = "all"
        self._search_error: SearchError | None = None
        self._stage = Stage.PLANNING
        self._reading = 0
        self._reported = 0
        self._updates: list[str] = []

    async def async_run(self) -> Report:
        """Do the research and return its report."""
        self._report_progress(Stage.PLANNING, 2)
        plan = await self._research_model.async_generate(
            "plan",
            prompts.PLAN.format(
                today=self._today,
                country=self._country,
                question=self._question,
                topics=self._limits.topics,
            ),
            prompts.PLAN_SCHEMA,
        )
        self._language = plan["language"]
        self._language_code = plan["language_code"]
        topics = [
            Topic(number, item["question"], item["queries"])
            for number, item in enumerate(plan["topics"][: self._limits.topics + 1])
        ]
        self._report_progress(Stage.SEARCHING, 8)
        reserve = ASSESSED_QUERIES if self._limits.challenge else 0
        await _async_all(self._async_gather(topic, reserve) for topic in topics)

        doubt = "-"
        if self._limits.challenge and self.evidence.findings:
            self._report_progress(Stage.VERIFYING, 65)
            doubt = await self._async_challenge(len(topics)) or doubt
        if not self.evidence.findings:
            raise self._search_error or ResearchError("nothing_found")

        self._report_progress(Stage.WRITING, 75)
        thesis, sections = await self._async_write_sections(topics)
        self._report_progress(Stage.WRITING, 92)
        return await self._async_conclude(plan, doubt, thesis, sections)

    async def async_describe_progress(self) -> str | None:
        """Return a sentence about what was found so far."""
        findings = self.evidence.findings
        if not findings:
            return None
        latest = findings[self._reported :][-UPDATE_FINDINGS:]
        self._reported = len(findings)
        update = await self._reading_model.async_write(
            "update",
            prompts.UPDATE.format(
                question=self._question,
                pages=self.pages,
                activity=prompts.ACTIVITIES[self._stage],
                evidence=self.evidence.describe(latest) or "nothing new",
                previous="\n".join(self._updates) or "nothing",
            ),
        )
        self._updates.append(update)
        return update

    def _report_progress(self, stage: Stage, percent: int) -> None:
        """Remember and report what the research is doing."""
        self._stage = stage
        self._on_progress(stage, percent)

    @property
    def _out_of_time(self) -> bool:
        """Return whether no more pages should be read."""
        return asyncio.get_running_loop().time() >= self._deadline

    async def _async_gather(self, topic: Topic, reserve: int = 0) -> None:
        """Collect the evidence for a part of the question."""
        queries = topic.queries
        for round_number in range(1, self._limits.rounds + 1):
            await self._async_search_and_read(topic, queries, reserve)
            if round_number == self._limits.rounds or self._out_of_time:
                return
            queries = await self._async_assess(topic)
            if not queries:
                return

    async def _async_search_and_read(
        self, topic: Topic, queries: list[str], reserve: int = 0
    ) -> None:
        """Search and read the best pages, with others in place of useless ones."""
        found = await self._async_search_all(queries, reserve)
        results = {
            canonical_url(result.url): result for result in [*found, *topic.unread]
        }
        topic.unread = [
            result for key, result in results.items() if key not in self._opened
        ][:MAX_RESULTS]
        count = min(self._limits.pages_per_round, self._limits.pages - self.pages)
        if not topic.unread or count <= 0:
            return
        candidates = iter(await self._async_select(topic, count))

        async def read_one_useful() -> None:
            for result in candidates:
                if await self._async_read(topic, result):
                    return

        await _async_all(read_one_useful() for _ in range(count))

    async def _async_search_all(
        self, queries: list[str], reserve: int
    ) -> list[SearchResult]:
        """Return the pages found for several queries, the best first."""
        found = await _async_all(
            self._async_search(query, reserve) for query in queries
        )
        merged: dict[str, SearchResult] = {}
        for rank in range(max(map(len, found), default=0)):
            for results in found:
                if rank < len(results):
                    result = results[rank]
                    if _is_readable(result.url):
                        merged.setdefault(canonical_url(result.url), result)
        return [*merged.values()]

    async def _async_search(self, query: str, reserve: int) -> list[SearchResult]:
        """Search the web unless the limit is reached."""
        key = query.casefold().strip()
        if (
            not key
            or key in self._queries
            or self._out_of_time
            or self.searches >= self._limits.searches - reserve
        ):
            return []
        self._queries[key] = None
        self.searches += 1
        try:
            async with self._parallel_searches:
                results = await self._search.async_search(query, self._language_code)
        except SearchAuthError:
            raise
        except SearchError as err:
            LOGGER.debug("The search for %s failed: %s", query, err)
            self._search_error = err
            return []
        except ModelError as err:
            LOGGER.debug("The search for %s failed: %s", query, err)
            self._search_error = SearchError(
                "search_unreachable", service=self._search.name
            )
            return []
        return [result for result in results if _is_web_address(result.url)]

    async def _async_select(self, topic: Topic, count: int) -> list[SearchResult]:
        """Return the pages to read, the best first and with some to spare."""
        results = topic.unread
        order = list(range(len(results)))
        if len(results) > count:
            try:
                answer = await self._reading_model.async_generate(
                    "select",
                    prompts.SELECT.format(
                        today=self._today,
                        question=self._question,
                        topic=topic.question,
                        count=count * SPARE_PAGES,
                        results="\n".join(
                            f"{number}. {result.title} ({result.url}, "
                            f"{result.published or 'date unknown'}): "
                            f"{result.snippet[:MAX_SNIPPET_LENGTH]}"
                            for number, result in enumerate(results, 1)
                        ),
                    ),
                    prompts.SELECT_SCHEMA,
                )
            except ModelError as err:
                LOGGER.debug("The best results are used: %s", err)
            else:
                order = [
                    number - 1
                    for number in dict.fromkeys(answer["pages"])
                    if 0 < number <= len(results)
                ]
        return [results[index] for index in order[: count * SPARE_PAGES]]

    async def _async_read(self, topic: Topic, result: SearchResult) -> bool:
        """Read a page and return whether it adds something to the evidence."""
        key, site = canonical_url(result.url), site_of(result.url)
        if (
            self._out_of_time
            or self.pages + self._reading >= self._limits.pages
            or key in self._opened
            or topic.sites[site] >= MAX_PAGES_PER_SITE
        ):
            return False
        self._opened.add(key)
        topic.sites[site] += 1
        self._reading += 1
        async with self._parallel_pages:
            try:
                page = await self._async_open(result)
                answer = await self._reading_model.async_generate(
                    "read",
                    prompts.READ.format(
                        today=self._today,
                        question=self._question,
                        topic=topic.question,
                        language=self._language,
                        boundary=secrets.token_hex(8),
                        url=result.url,
                        title=page.title or result.title,
                        published=page.published or result.published or "unknown",
                        text=relevant_part(
                            page.text,
                            f"{self._question} {topic.question}",
                            MAX_PAGE_LENGTH,
                        ),
                    ),
                    prompts.READ_SCHEMA,
                )
            except (ModelError, PageError) as err:
                LOGGER.debug("%s is skipped: %s", result.url, err)
                return False
            finally:
                self._reading -= 1
        self.pages += 1
        if self._stage is Stage.SEARCHING:
            share = min(1.0, self.pages / self._limits.pages)
            self._report_progress(Stage.SEARCHING, 8 + round(55 * share))
        if not answer["findings"]:
            return False
        source = self.evidence.add_page(
            result.url,
            page.title or result.title,
            page.published or result.published,
            answer["kind"],
        )
        return self.evidence.add_findings(
            source, topic.number, answer["findings"], page.text
        )

    async def _async_open(self, result: SearchResult) -> PageContent:
        """Return the content of a page, or what the search service read from it."""
        try:
            return await self._reader.async_read(result.url)
        except PageError:
            if len(result.content or "") < MIN_CONTENT_LENGTH:
                raise
            return PageContent(
                title=result.title,
                text=result.content or "",
                published=result.published,
            )

    async def _async_assess(self, topic: Topic) -> list[str]:
        """Return what to search next for a part of the question."""
        findings = [
            finding
            for finding in self.evidence.findings
            if finding.topic == topic.number
        ]
        try:
            answer = await self._research_model.async_generate(
                "assess",
                prompts.ASSESS.format(
                    today=self._today,
                    question=self._question,
                    topic=topic.question,
                    evidence=self.evidence.describe(findings) or "nothing",
                    queries="; ".join(self._queries),
                    count=ASSESSED_QUERIES,
                ),
                prompts.ASSESS_SCHEMA,
            )
        except ModelError as err:
            LOGGER.debug("The search ends without an assessment: %s", err)
            return []
        if answer["answered"]:
            return []
        queries: list[str] = answer["queries"][:ASSESSED_QUERIES]
        return queries

    async def _async_challenge(self, number: int) -> str | None:
        """Look for evidence against the preliminary answer."""
        try:
            answer = await self._research_model.async_generate(
                "challenge",
                prompts.CHALLENGE.format(
                    today=self._today,
                    question=self._question,
                    evidence=self.evidence.describe(),
                    count=ASSESSED_QUERIES,
                ),
                prompts.CHALLENGE_SCHEMA,
            )
        except ModelError as err:
            LOGGER.debug("The answer is not challenged: %s", err)
            return None
        doubt: str = answer["doubt"]
        topic = Topic(number, doubt, answer["queries"][:ASSESSED_QUERIES])
        await self._async_search_and_read(topic, topic.queries)
        return doubt

    async def _async_write_sections(
        self, topics: list[Topic]
    ) -> tuple[str, list[ReportSection]]:
        """Write the sections of the report and check their facts."""
        evidence = self.evidence.describe()
        try:
            outline = await self._research_model.async_generate(
                "outline",
                prompts.OUTLINE.format(
                    today=self._today,
                    language=self._language,
                    question=self._question,
                    evidence=evidence,
                    sections=self._limits.sections,
                ),
                prompts.OUTLINE_SCHEMA,
            )
        except ModelError as err:
            LOGGER.debug("The parts of the question become the sections: %s", err)
            outline = {
                "thesis": "-",
                "sections": [
                    {
                        "heading": topic.question,
                        "purpose": topic.question,
                        "sources": [
                            finding.source.number
                            for finding in self.evidence.findings
                            if finding.topic == topic.number
                        ],
                    }
                    for topic in topics
                ],
            }
        headings = "; ".join(item["heading"] for item in outline["sections"])
        sections = await _async_all(
            self._async_write_section(item, outline["thesis"], headings)
            for item in outline["sections"][: self._limits.sections + 1]
        )
        written = [section for section in sections if section is not None]
        if not written:
            raise ModelError(
                "model_failed", entity_id=self._research_model.entity_id, error="-"
            )
        return outline["thesis"], written

    async def _async_write_section(
        self, item: dict[str, Any], thesis: str, headings: str
    ) -> ReportSection | None:
        """Write one section of the report."""
        findings = self._findings_of(item["sources"]) or self.evidence.findings
        evidence = self.evidence.describe(findings, quotes=True)
        try:
            text = await self._research_model.async_write(
                "section",
                prompts.SECTION.format(
                    today=self._today,
                    language=self._language,
                    question=self._question,
                    thesis=thesis,
                    outline=headings,
                    heading=item["heading"],
                    purpose=item["purpose"],
                    words=self._limits.section_words,
                    evidence=evidence,
                ),
            )
        except ModelError as err:
            LOGGER.debug("The section %s is left out: %s", item["heading"], err)
            return None
        text = await self._async_check(text, findings)
        return ReportSection(heading=item["heading"].strip("# "), text=text)

    async def _async_check(self, text: str, findings: list[Finding]) -> str:
        """Compare a text with its evidence and correct it."""
        evidence = self.evidence.describe(findings, quotes=True)
        problems = unsupported_numbers(text, self.evidence, self._question)
        try:
            answer = await self._research_model.async_generate(
                "check",
                prompts.CHECK.format(text=text, evidence=evidence),
                prompts.CHECK_SCHEMA,
            )
            problems += [
                f'"{item["statement"]}": {item["problem"]}'
                for item in answer["problems"]
            ]
            if not problems:
                return text
            return await self._research_model.async_write(
                "revise",
                prompts.REVISE.format(
                    language=self._language,
                    text=text,
                    problems="\n".join(f"- {problem}" for problem in problems),
                    evidence=evidence,
                ),
            )
        except ModelError as err:
            LOGGER.debug("A text stays without a check: %s", err)
            return text

    def _findings_of(self, numbers: Iterable[int]) -> list[Finding]:
        """Return the statements of some sources."""
        wanted = set(numbers)
        return [
            finding
            for finding in self.evidence.findings
            if finding.source.number in wanted
        ]

    async def _async_conclude(
        self,
        plan: dict[str, Any],
        doubt: str,
        thesis: str,
        sections: list[ReportSection],
    ) -> Report:
        """Write the answer and put the report together."""
        written = "\n\n".join(
            f"## {section.heading}\n\n{section.text}" for section in sections
        )
        answer = await self._research_model.async_generate(
            "conclude",
            prompts.CONCLUDE.format(
                today=self._today,
                language=self._language,
                question=self._question,
                report=f"{thesis}\n\n{written}",
                doubt=doubt,
            ),
            prompts.CONCLUDE_SCHEMA,
        )
        return self._assemble(plan, answer, sections)

    def _assemble(
        self,
        plan: dict[str, Any],
        answer: dict[str, Any],
        sections: list[ReportSection],
    ) -> Report:
        """Build the report with the sources numbered by their first citation."""
        known = {source.number: source for source in self.evidence.sources.values()}
        texts = [answer["answer"], *(section.text for section in sections)]
        cited = [
            number
            for number in dict.fromkeys(cited_numbers("\n".join(texts)))
            if number in known
        ]
        numbers = {number: position for position, number in enumerate(cited, 1)}
        return Report(
            title=plan["title"],
            question=self._question,
            language=self._language_code,
            answer=renumber_citations(answer["answer"], numbers),
            spoken=renumber_citations(answer["spoken"], {}).strip(),
            confidence=answer["confidence"],
            confidence_reason=renumber_citations(answer["confidence_reason"], {}),
            labels=plan["labels"],
            sections=[
                replace(section, text=renumber_citations(section.text, numbers))
                for section in sections
            ],
            assumptions=plan["assumptions"],
            open_questions=[
                renumber_citations(item, numbers) for item in answer["open_questions"]
            ],
            sources=[
                ReportSource(
                    number=numbers[number],
                    url=known[number].url,
                    title=known[number].title,
                    site=known[number].site,
                    published=known[number].published,
                )
                for number in cited
            ],
            statistics={
                "searches": self.searches,
                "pages": self.pages,
                "statements": len(self.evidence.findings),
                "rejected_statements": self.evidence.rejected,
            },
        )


def _is_web_address(url: str) -> bool:
    """Return whether a search result leads to a web page."""
    try:
        address = URL(url)
    except ValueError:
        return False
    return address.scheme in ("http", "https") and bool(address.host)


def _is_readable(url: str) -> bool:
    """Return whether a website usually offers text."""
    site = site_of(url)
    return not any(
        site == name or site.endswith(f".{name}") for name in UNREADABLE_SITES
    )
