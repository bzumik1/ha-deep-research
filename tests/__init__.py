"""Tests for the Deep Research integration."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import probatio
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.deep_research.manager import ResearchManager
from homeassistant.components.ai_task import GenDataTaskResult
from homeassistant.core import HomeAssistant

QUESTION = "Which dishwasher is the quietest?"
RESEARCH_MODEL = "ai_task.research"
READING_MODEL = "ai_task.reading"
SEARCH_MODEL = "ai_task.search"
SATELLITE = "assist_satellite.kitchen"
SPEAKER = "media_player.kitchen"
SEARXNG_URL = "http://searxng.local:8080"

TEST_PAGE = "https://tests.example/dishwashers"
SHOP_PAGE = "https://shop.example/bosch"
FILLER = "The laboratory measured every dishwasher with the same dishes. " * 5
TEST_TEXT = f"The Bosch SMV4 makes only 42 dB in the eco programme. {FILLER}"
SHOP_TEXT = f"The Bosch SMV4 costs 599 euros including the delivery. {FILLER}"

LABELS = {
    "answer": "Answer",
    "confidence": "Confidence",
    "assumptions": "Assumptions",
    "open_questions": "What remains open",
    "sources": "Sources",
}


def topic(question: str, *queries: str) -> dict[str, Any]:
    """Return a part of a planned research."""
    return {"question": question, "queries": [*queries]}


def finding(claim: str, quote: str) -> dict[str, str]:
    """Return a statement with its quote."""
    return {"claim": claim, "quote": quote}


def read_page(instructions: str) -> dict[str, Any]:
    """Return what the pages of the tests say."""
    if TEST_PAGE in instructions:
        return {
            "kind": "independent_test",
            "findings": [
                finding(
                    "The Bosch SMV4 makes 42 dB.",
                    "The Bosch SMV4 makes only 42 dB in the eco programme.",
                ),
                finding("The Bosch SMV4 makes 30 dB.", "It makes 30 dB at night"),
            ],
        }
    return {
        "kind": "shop",
        "findings": [
            finding("The Bosch SMV4 costs 599 euros.", "The Bosch SMV4 costs 599 euros")
        ],
    }


def default_answers() -> dict[str, Any]:
    """Return the answers of models that work well."""
    return {
        "clarify": {"ready": True, "questions": []},
        "plan": {
            "language": "English",
            "language_code": "en",
            "title": "The quietest dishwasher",
            "topics": [
                topic("How loud are dishwashers?", "quiet dishwasher test"),
                topic("What do they cost?", "bosch smv4 price"),
            ],
            "assumptions": ["The dishwasher is 60 cm wide."],
            "labels": LABELS,
        },
        "search": {
            "pages": [{"url": TEST_PAGE, "title": "Test", "snippet": "Quiet ones"}]
        },
        "select": {"pages": [1, 2]},
        "read": read_page,
        "assess": {"answered": True, "missing": "", "queries": []},
        "challenge": {
            "answer": "The Bosch SMV4",
            "doubt": "Is it reliable?",
            "queries": ["bosch smv4 problems"],
        },
        "outline": {
            "thesis": "Buy the Bosch SMV4.",
            "sections": [
                {"heading": "# Noise", "purpose": "Compare it", "sources": [1, 2]}
            ],
        },
        "section": "The Bosch SMV4 makes 42 dB [1] and costs 599 euros [2].",
        "check": {"problems": []},
        "revise": "The Bosch SMV4 makes 42 dB [1].",
        "conclude": {
            "answer": "Buy the Bosch SMV4 [1][2].",
            "spoken": "Buy the Bosch, it is the quietest one.",
            "confidence": "medium",
            "confidence_reason": "Medium, because there is one test [1].",
            "open_questions": ["How long does it last? [9]"],
        },
        "update": "I have found a dishwasher with 42 decibels.",
    }


@dataclass(slots=True)
class ModelCall:
    """A request to a language model."""

    name: str
    entity_id: str | None
    instructions: str
    structure: probatio.Schema | None


@dataclass(slots=True)
class FakeModels:
    """Language models with prepared answers.

    An answer is a value, an error, a function of the instructions, or a tuple of answers
    that are given one after another.
    """

    answers: dict[str, Any] = field(default_factory=default_answers)
    calls: list[ModelCall] = field(default_factory=list)

    async def async_generate_data(
        self,
        hass: HomeAssistant,
        *,
        task_name: str,
        entity_id: str | None = None,
        instructions: str,
        structure: probatio.Schema | None = None,
    ) -> GenDataTaskResult:
        """Answer a request."""
        name = task_name.removeprefix("Deep research ")
        self.calls.append(ModelCall(name, entity_id, instructions, structure))
        answer = self.answers[name]
        if isinstance(answer, tuple):
            answer, *rest = answer
            self.answers[name] = tuple(rest) if rest else answer
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, Callable):  # type: ignore[arg-type]
            answer = answer(instructions)
            if hasattr(answer, "__await__"):
                answer = await answer
        return GenDataTaskResult(conversation_id="1", data=answer)

    def names(self) -> list[str]:
        """Return what the models were asked for."""
        return [call.name for call in self.calls]

    def of(self, name: str) -> list[ModelCall]:
        """Return the requests of one kind."""
        return [call for call in self.calls if call.name == name]


def mock_searxng(aioclient_mock: AiohttpClientMocker, **changes: Any) -> None:
    """Let the search server find the pages of the tests."""
    response: dict[str, Any] = {
        "json": {
            "results": [
                {
                    "url": TEST_PAGE,
                    "title": "Test of dishwashers",
                    "content": "We measured them",
                    "publishedDate": "2026-11-02T00:00:00",
                },
                {"url": SHOP_PAGE, "title": None, "content": None},
                {"url": ""},
            ]
        }
    }
    aioclient_mock.get(f"{SEARXNG_URL}/search", **(response | changes))


def mock_pages(aioclient_mock: AiohttpClientMocker) -> None:
    """Let the websites return their pages."""
    for url, title, text in (
        (TEST_PAGE, "Test of dishwashers", TEST_TEXT),
        (SHOP_PAGE, "Bosch SMV4", SHOP_TEXT),
    ):
        aioclient_mock.get(
            url,
            text=f"<title>{title}</title><p>{text}</p>",
            headers={"content-type": "text/html"},
        )


async def setup_integration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> ResearchManager:
    """Set up the integration and return its manager."""
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    manager: ResearchManager = mock_config_entry.runtime_data
    return manager


async def finish(hass: HomeAssistant) -> None:
    """Wait for the researches and the delivery of their results."""
    await hass.async_block_till_done(wait_background_tasks=True)
