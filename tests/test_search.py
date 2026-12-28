"""Test the search services."""

from typing import Any

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.deep_research.errors import SearchAuthError, SearchError
from custom_components.deep_research.search import (
    SearchProvider,
    SearchResult,
    create_provider,
)
from homeassistant.core import HomeAssistant

from . import SEARCH_MODEL, SEARXNG_URL, SHOP_PAGE, TEST_PAGE, FakeModels, mock_searxng

BRAVE_URL = "https://api.search.brave.com/res/v1/web/search"
TAVILY_URL = "https://api.tavily.com"


@pytest.fixture
def brave(hass: HomeAssistant) -> SearchProvider:
    """Return Brave Search."""
    return create_provider(hass, {"provider": "brave", "api_key": "secret"})


@pytest.fixture
def tavily(hass: HomeAssistant) -> SearchProvider:
    """Return Tavily."""
    return create_provider(hass, {"provider": "tavily", "api_key": "secret"})


@pytest.fixture
def searxng(hass: HomeAssistant) -> SearchProvider:
    """Return SearXNG."""
    return create_provider(hass, {"provider": "searxng", "url": SEARXNG_URL})


async def test_brave(
    brave: SearchProvider, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test a search with Brave Search."""
    aioclient_mock.get(
        BRAVE_URL,
        json={
            "web": {
                "results": [
                    {
                        "url": TEST_PAGE,
                        "title": "Quiet &amp; cheap",
                        "description": "The <strong>quietest</strong>",
                        "extra_snippets": ["One", "Two", "Three"],
                        "page_age": "2026-11-02T10:00:00",
                    },
                    {"url": SHOP_PAGE},
                ]
            }
        },
    )
    await brave.async_validate()
    assert await brave.async_search("word " * 60, "cs") == [
        SearchResult(
            TEST_PAGE, "Quiet & cheap", "The quietest … One … Two", "2026-11-02"
        ),
        SearchResult(SHOP_PAGE, ""),
    ]
    _, url, _, headers = aioclient_mock.mock_calls[1]
    assert len(url.query["q"].split()) == 50
    assert headers == {"X-Subscription-Token": "secret"}


async def test_brave_without_results(
    brave: SearchProvider, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test a search that finds nothing."""
    aioclient_mock.get(BRAVE_URL, json={"query": {}})
    assert await brave.async_search("dishwasher", "all") == []


async def test_tavily(
    tavily: SearchProvider, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test a search with Tavily."""
    aioclient_mock.get(f"{TAVILY_URL}/usage", json={})
    aioclient_mock.post(
        f"{TAVILY_URL}/search",
        json={
            "results": [
                {
                    "url": TEST_PAGE,
                    "title": "Test",
                    "content": "Quiet",
                    "raw_content": "The whole page",
                    "published_date": "2026-11-02",
                },
                {"url": SHOP_PAGE},
            ]
        },
    )
    await tavily.async_validate()
    assert await tavily.async_search("dishwasher", "cs") == [
        SearchResult(TEST_PAGE, "Test", "Quiet", "2026-11-02", "The whole page"),
        SearchResult(SHOP_PAGE, ""),
    ]
    _, _, data, headers = aioclient_mock.mock_calls[1]
    assert data["query"] == "dishwasher"
    assert headers == {"Authorization": "Bearer secret"}


async def test_searxng(
    searxng: SearchProvider, aioclient_mock: AiohttpClientMocker
) -> None:
    """Test a search with SearXNG."""
    mock_searxng(aioclient_mock)
    await searxng.async_validate()
    assert await searxng.async_search("dishwasher", "cs") == [
        SearchResult(
            TEST_PAGE, "Test of dishwashers", "We measured them", "2026-11-02"
        ),
        SearchResult(SHOP_PAGE, ""),
    ]
    assert aioclient_mock.mock_calls[1][1].query == {
        "q": "dishwasher",
        "format": "json",
        "language": "cs",
    }


async def test_ai_task(hass: HomeAssistant, models: FakeModels) -> None:
    """Test a search with a language model."""
    provider = create_provider(
        hass, {"provider": "ai_task", "search_model": SEARCH_MODEL}
    )
    await provider.async_validate()
    assert await provider.async_search("dishwasher", "cs") == [
        SearchResult(TEST_PAGE, "Test", "Quiet ones")
    ]
    assert models.calls[0].entity_id == SEARCH_MODEL
    assert models.calls[0].structure is None
    assert "dishwasher" in models.calls[0].instructions


async def test_ai_task_never_uses_a_structure(
    hass: HomeAssistant, models: FakeModels
) -> None:
    """Test that a repeated search is not structured either."""
    models.answers["search"] = ("I found nothing.", '{"pages": []}')
    provider = create_provider(
        hass, {"provider": "ai_task", "search_model": SEARCH_MODEL}
    )
    assert await provider.async_search("dishwasher", "cs") == []
    assert [call.structure for call in models.calls] == [None, None]


async def test_ai_task_missing(hass: HomeAssistant) -> None:
    """Test a language model that does not exist."""
    provider = create_provider(
        hass, {"provider": "ai_task", "search_model": "ai_task.gone"}
    )
    with pytest.raises(SearchError) as error:
        await provider.async_validate()
    assert error.value.translation_key == "search_model_missing"


@pytest.mark.parametrize(
    ("name", "response", "error", "key"),
    [
        ("brave", {"status": 401}, SearchAuthError, "search_auth"),
        ("brave", {"status": 422}, SearchAuthError, "search_auth"),
        ("brave", {"status": 429}, SearchError, "search_rate_limit"),
        ("brave", {"status": 500}, SearchError, "search_failed"),
        ("brave", {"exc": TimeoutError()}, SearchError, "search_unreachable"),
        ("brave", {"text": "<html>"}, SearchError, "search_unreachable"),
        ("tavily", {"status": 401}, SearchAuthError, "search_auth"),
        ("tavily", {"status": 432}, SearchError, "search_credits"),
        ("tavily", {"status": 500}, SearchError, "search_failed"),
        ("searxng", {"status": 403}, SearchError, "searxng_json_disabled"),
        ("searxng", {"status": 500}, SearchError, "search_failed"),
        ("searxng", {"json": {"error": "x"}}, SearchError, "search_unreachable"),
    ],
)
async def test_errors(
    request: pytest.FixtureRequest,
    aioclient_mock: AiohttpClientMocker,
    name: str,
    response: dict[str, Any],
    error: type[SearchError],
    key: str,
) -> None:
    """Test services that do not work."""
    for url in (BRAVE_URL, f"{TAVILY_URL}/usage", f"{SEARXNG_URL}/search"):
        aioclient_mock.get(url, **response)
    provider: SearchProvider = request.getfixturevalue(name)
    with pytest.raises(error) as raised:
        await provider.async_validate()
    assert raised.value.translation_key == key
