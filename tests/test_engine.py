"""Test the research itself."""

from dataclasses import replace
from typing import Any

import pytest

from custom_components.deep_research.const import Depth, Stage
from custom_components.deep_research.engine import LIMITS, Limits, Researcher
from custom_components.deep_research.errors import (
    ModelError,
    PageError,
    ResearchError,
    SearchAuthError,
    SearchError,
)
from custom_components.deep_research.extract import PageContent
from custom_components.deep_research.model import LanguageModel
from custom_components.deep_research.search import SearchResult
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from . import (
    QUESTION,
    READING_MODEL,
    RESEARCH_MODEL,
    SHOP_PAGE,
    SHOP_TEXT,
    TEST_PAGE,
    TEST_TEXT,
    FakeModels,
    topic,
)

NO_ANSWER = HomeAssistantError("overloaded")
RESULTS = [
    SearchResult(TEST_PAGE, "Test of dishwashers", published="2026-11-02"),
    SearchResult(SHOP_PAGE, "Bosch SMV4"),
]


class FakeSearch:
    """A search service with prepared results."""

    name = "Search"
    parallel = 2

    def __init__(self) -> None:
        """Initialize the search service."""
        self.queries: list[str] = []
        self.results: Any = RESULTS
        self.special: dict[str, Any] = {}

    async def async_search(self, query: str, language: str) -> list[SearchResult]:
        """Return the prepared results."""
        self.queries.append(query)
        results = self.special.get(query, self.results)
        if isinstance(results, Exception):
            raise results
        found: list[SearchResult] = results
        return found


class FakeReader:
    """A web with prepared pages."""

    def __init__(self) -> None:
        """Initialize the web."""
        self.opened: list[str] = []
        self.pages = {
            TEST_PAGE: PageContent("Test of dishwashers", TEST_TEXT, "2026-11-01"),
            SHOP_PAGE: PageContent("Bosch SMV4", SHOP_TEXT),
        }

    async def async_read(self, url: str) -> PageContent:
        """Return a prepared page."""
        self.opened.append(url)
        if url not in self.pages:
            raise PageError("The website answered with 403")
        return self.pages[url]


class Lab:
    """Everything that a research needs."""

    def __init__(self, hass: HomeAssistant, models: FakeModels) -> None:
        """Initialize the lab."""
        self.hass = hass
        self.models = models
        self.search = FakeSearch()
        self.web = FakeReader()
        self.progress: list[tuple[Stage, int]] = []

    def create(self, depth: Depth = Depth.STANDARD, **changes: Any) -> Researcher:
        """Create a research."""
        limits: Limits = replace(LIMITS[depth], **changes)
        return Researcher(
            QUESTION,
            country="CZ",
            search=self.search,  # type: ignore[arg-type]
            reader=self.web,  # type: ignore[arg-type]
            research_model=LanguageModel(self.hass, RESEARCH_MODEL),
            reading_model=LanguageModel(self.hass, READING_MODEL),
            limits=limits,
            on_progress=lambda stage, percent: self.progress.append((stage, percent)),
        )


@pytest.fixture
def lab(hass: HomeAssistant, models: FakeModels) -> Lab:
    """Return everything that a research needs."""
    return Lab(hass, models)


async def test_standard_research(lab: Lab) -> None:
    """Test a research from the plan to the report."""
    lab.search.special["bosch smv4 problems"] = [
        SearchResult("https://forum.example/smv4", "Problems")
    ]
    lab.web.pages["https://forum.example/smv4"] = PageContent("", SHOP_TEXT)
    report = await lab.create().async_run()

    assert report.title == "The quietest dishwasher"
    assert report.language == "en"
    assert report.answer == "Buy the Bosch SMV4 [1][2]."
    assert report.sections[0].heading == "Noise"
    assert report.confidence_reason == "Medium, because there is one test."
    assert report.open_questions == ["How long does it last?"]
    assert [source.url for source in report.sources] == [TEST_PAGE, SHOP_PAGE]
    assert report.sources[0].published == "2026-11-01"
    assert report.statistics == {
        "searches": 3,
        "pages": 3,
        "statements": 3,
        "rejected_statements": 1,
    }
    assert lab.search.queries == [
        "quiet dishwasher test",
        "bosch smv4 price",
        "bosch smv4 problems",
    ]
    assert "Is it reliable?" in lab.models.of("conclude")[0].instructions
    assert {call.entity_id for call in lab.models.of("read")} == {READING_MODEL}
    assert {call.entity_id for call in lab.models.of("section")} == {RESEARCH_MODEL}

    stages = [stage for stage, _ in lab.progress]
    assert stages == sorted(stages, key=list(Stage).index)
    percents = [percent for _, percent in lab.progress]
    assert percents == sorted(percents)


async def test_quick_research(lab: Lab) -> None:
    """Test that a quick research has no other rounds and no opposition."""
    await lab.create(Depth.QUICK).async_run()
    assert "assess" not in lab.models.names()
    assert "challenge" not in lab.models.names()


async def test_more_rounds(lab: Lab) -> None:
    """Test that a part without a good answer is searched again."""
    lab.models.answers["assess"] = {
        "answered": False,
        "missing": "Measurements",
        "queries": ["Quiet dishwasher TEST ", " ", "dishwasher noise measured"],
    }
    await lab.create(rounds=2, challenge=False).async_run()
    assert lab.search.queries == [
        "quiet dishwasher test",
        "bosch smv4 price",
        "dishwasher noise measured",
    ]


async def test_assessment_without_answer(lab: Lab) -> None:
    """Test that the research continues when the assessments and doubts fail."""
    lab.models.answers |= {"assess": NO_ANSWER, "challenge": NO_ANSWER}
    report = await lab.create().async_run()
    assert report.sources
    assert "examined: -" in lab.models.of("conclude")[0].instructions


async def test_choice_of_pages(lab: Lab) -> None:
    """Test which pages are opened."""
    results = [
        SearchResult(f"https://big.example/{number}", "Page") for number in range(4)
    ]
    lab.search.results = [
        *results,
        SearchResult(TEST_PAGE, "Test"),
        SearchResult("https://m.youtube.com/watch", "Video"),
        SearchResult("ftp://a.example/file", "File"),
        SearchResult("http://[", "Broken"),
    ]
    lab.models.answers["plan"]["topics"] = [topic("How loud?", "noise")]
    lab.models.answers["select"] = {"pages": [1, 99, 0, 2, 2, 3, 5]}
    await lab.create(Depth.QUICK, pages_per_round=3).async_run()
    assert lab.web.opened == [results[0].url, results[1].url, TEST_PAGE]
    assert "youtube" not in lab.models.of("select")[0].instructions


async def test_substitutes(lab: Lab) -> None:
    """Test that useless pages are replaced, also in the next round."""
    pages = [f"https://a{number}.example/" for number in range(3)]
    lab.search.results = [
        *(SearchResult(url, "Page") for url in pages),
        *RESULTS,
    ]
    lab.search.special["dishwasher noise measured"] = []
    lab.models.answers["plan"]["topics"] = [topic("How loud?", "noise")]
    lab.models.answers["select"] = {"pages": [1, 2, 3, 4, 5]}
    lab.models.answers["assess"] = {
        "answered": False,
        "missing": "Prices",
        "queries": ["dishwasher noise measured"],
    }
    await lab.create(rounds=2, pages_per_round=1, challenge=False).async_run()
    assert lab.web.opened == [*pages, TEST_PAGE]


async def test_number_of_pages(lab: Lab) -> None:
    """Test that pages read at the same time do not exceed the limit."""
    lab.search.results = [
        SearchResult(f"https://a{number}.example/", "Page") for number in range(9)
    ]
    for result in lab.search.results:
        lab.web.pages[result.url] = PageContent("Page", SHOP_TEXT)
    lab.models.answers["select"] = {"pages": [1, 2, 3, 4, 5, 6, 7, 8, 9]}
    report = await lab.create(pages=5).async_run()
    assert report.statistics["pages"] == 5


async def test_choice_without_answer(lab: Lab) -> None:
    """Test that the best results are read when the model cannot choose."""
    lab.models.answers["plan"]["topics"] = [topic("How loud?", "noise")]
    lab.models.answers["select"] = NO_ANSWER
    await lab.create(Depth.QUICK, pages_per_round=1).async_run()
    assert lab.web.opened == [TEST_PAGE]


async def test_text_from_the_search_service(lab: Lab) -> None:
    """Test a website that refuses to be read."""
    lab.search.results = [
        SearchResult(TEST_PAGE, "Test", content=TEST_TEXT * 2),
        SearchResult(SHOP_PAGE, "Shop", content="Short"),
    ]
    lab.web.pages.clear()
    report = await lab.create(Depth.QUICK).async_run()
    assert [source.url for source in report.sources] == [TEST_PAGE]


async def test_page_without_statements(lab: Lab) -> None:
    """Test that nothing is written without evidence."""
    lab.models.answers["read"] = {"kind": "other", "findings": []}
    with pytest.raises(ResearchError) as error:
        await lab.create().async_run()
    assert error.value.translation_key == "nothing_found"


async def test_page_that_the_model_cannot_read(lab: Lab) -> None:
    """Test that a failed page does not stop the research."""
    read = lab.models.answers["read"]

    def refuse_shop(instructions: str) -> Any:
        if SHOP_PAGE in instructions:
            raise NO_ANSWER
        return read(instructions)

    lab.models.answers["read"] = refuse_shop
    report = await lab.create().async_run()
    assert [source.url for source in report.sources] == [TEST_PAGE]


@pytest.mark.parametrize(
    ("failure", "key"),
    [
        (SearchError("search_rate_limit", service="Search"), "search_rate_limit"),
        (ModelError("model_failed", entity_id="x", error="y"), "search_unreachable"),
        (SearchAuthError("search_auth", service="Search"), "search_auth"),
    ],
)
async def test_search_that_does_not_work(
    lab: Lab, failure: Exception, key: str
) -> None:
    """Test that the reason is reported when no search works."""
    lab.search.results = failure
    with pytest.raises(SearchError) as error:
        await lab.create().async_run()
    assert error.value.translation_key == key


async def test_one_failed_search(lab: Lab) -> None:
    """Test that one failed search does not stop the research."""
    lab.search.special["bosch smv4 price"] = SearchError("search_unreachable")
    assert (await lab.create().async_run()).sources


async def test_unexpected_error(lab: Lab) -> None:
    """Test that unexpected errors are not hidden."""
    lab.search.results = RuntimeError("bug")
    with pytest.raises(BaseExceptionGroup):
        await lab.create().async_run()


async def test_limits(lab: Lab) -> None:
    """Test that the searches and pages are limited."""
    await lab.create(searches=4, pages=1).async_run()
    assert lab.search.queries == ["quiet dishwasher test", "bosch smv4 problems"]
    assert lab.web.opened == [TEST_PAGE]


async def test_time_limit(lab: Lab) -> None:
    """Test that nothing is collected when the time is up."""
    with pytest.raises(ResearchError):
        await lab.create(minutes=0).async_run()
    assert lab.search.queries == []


async def test_time_limit_while_reading(lab: Lab) -> None:
    """Test that a page is not opened after the time is up."""
    researcher = lab.create(Depth.QUICK)
    select = lab.models.answers["select"]

    def choose_slowly(_instructions: str) -> Any:
        researcher._deadline = 0  # noqa: SLF001
        return select

    lab.models.answers["select"] = choose_slowly
    lab.search.results = [
        *RESULTS,
        *(SearchResult(f"https://a{number}.example", "") for number in range(4)),
    ]
    with pytest.raises(ResearchError):
        await researcher.async_run()
    assert lab.web.opened == []


async def test_outline_without_answer(lab: Lab) -> None:
    """Test that the parts of the question replace a missing outline."""
    lab.models.answers["outline"] = NO_ANSWER
    report = await lab.create().async_run()
    assert [section.heading for section in report.sections] == [
        "How loud are dishwashers?",
        "What do they cost?",
    ]


async def test_section_without_answer(lab: Lab) -> None:
    """Test that a report without any section is a failure."""
    lab.models.answers["section"] = NO_ANSWER
    with pytest.raises(ModelError) as error:
        await lab.create().async_run()
    assert error.value.translation_key == "model_failed"


async def test_corrections(lab: Lab) -> None:
    """Test that wrong numbers and unsupported statements are corrected."""
    lab.models.answers |= {
        "section": "The Bosch SMV4 makes 39 dB [1]. It never breaks.",
        "check": {
            "problems": [{"statement": "It never breaks", "problem": "No source"}]
        },
    }
    report = await lab.create().async_run()
    assert report.sections[0].text == "The Bosch SMV4 makes 42 dB [1]."
    instructions = lab.models.of("revise")[0].instructions
    assert "39 is not in the cited evidence" in instructions
    assert '"It never breaks": No source' in instructions


async def test_check_without_answer(lab: Lab) -> None:
    """Test that a text stays when it cannot be checked."""
    lab.models.answers["check"] = NO_ANSWER
    report = await lab.create().async_run()
    assert report.sections[0].text.startswith("The Bosch SMV4 makes 42 dB [1]")


async def test_progress_in_words(lab: Lab) -> None:
    """Test the sentence about what was found so far."""
    researcher = lab.create()
    assert await researcher.async_describe_progress() is None
    await researcher.async_run()
    text = await researcher.async_describe_progress()
    assert text == "I have found a dishwasher with 42 decibels."
    await researcher.async_describe_progress()
    first, second = (call.instructions for call in lab.models.of("update"))
    assert "42 dB" in first
    assert "42 dB" not in second
    assert "nothing new" in second
    assert text in second
    assert "writing and checking the report" in second
