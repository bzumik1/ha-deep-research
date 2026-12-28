"""Test the config flow."""

from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.deep_research.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from . import (
    READING_MODEL,
    RESEARCH_MODEL,
    SEARCH_MODEL,
    SEARXNG_URL,
    FakeModels,
    mock_searxng,
    setup_integration,
)

TAVILY_URL = "https://api.tavily.com/usage"
PROVIDERS = [
    ("ai_task", {"search_model": SEARCH_MODEL}),
    ("brave", {"api_key": "secret"}),
    ("tavily", {"api_key": "secret"}),
    ("searxng", {"url": SEARXNG_URL}),
]


@pytest.fixture(autouse=True)
def services(aioclient_mock: AiohttpClientMocker, models: FakeModels) -> None:
    """Let all search services work."""
    aioclient_mock.get("https://api.search.brave.com/res/v1/web/search", json={})
    aioclient_mock.get(TAVILY_URL, json={})
    mock_searxng(aioclient_mock)


@pytest.mark.parametrize(("provider", "values"), PROVIDERS)
@pytest.mark.parametrize(
    ("language", "title"), [("en", "Deep Research"), ("cs", "Hloubkový výzkum")]
)
async def test_setup(
    hass: HomeAssistant,
    provider: str,
    values: dict[str, str],
    language: str,
    title: str,
) -> None:
    """Test the setup with every search service."""
    await hass.config.async_update(language=language)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["ai_task", "brave", "tavily", "searxng"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": provider}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == provider
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    assert result["step_id"] == "models"
    options = {"research_model": RESEARCH_MODEL, "reading_model": READING_MODEL}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], options)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == title
    assert result["data"] == {"provider": provider, **values}
    assert result["options"] == options


@pytest.mark.parametrize(
    ("provider", "values", "response", "error"),
    [
        ("tavily", {"api_key": "x"}, {"status": 401}, "invalid_auth"),
        ("tavily", {"api_key": "x"}, {"status": 500}, "cannot_connect"),
        ("searxng", {"url": SEARXNG_URL}, {"status": 403}, "searxng_json_disabled"),
    ],
)
async def test_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    provider: str,
    values: dict[str, str],
    response: dict[str, Any],
    error: str,
) -> None:
    """Test that the setup can continue after an error."""
    aioclient_mock.clear_requests()
    for url in (TAVILY_URL, f"{SEARXNG_URL}/search"):
        aioclient_mock.get(url, **response)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": provider}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    assert result["errors"] == {"base": error}

    aioclient_mock.clear_requests()
    aioclient_mock.get(TAVILY_URL, json={})
    mock_searxng(aioclient_mock)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], values)
    assert result["step_id"] == "models"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"research_model": RESEARCH_MODEL}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_only_one_entry(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the integration is set up only once."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_reconfigure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test changing the search service."""
    await setup_integration(hass, mock_config_entry)
    options = dict(mock_config_entry.options)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "tavily"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "new"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == {"provider": "tavily", "api_key": "new"}
    assert mock_config_entry.options == options


async def test_reauth(hass: HomeAssistant) -> None:
    """Test entering a new key."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "tavily", "api_key": "old"},
        options={"research_model": RESEARCH_MODEL},
    )
    await setup_integration(hass, entry)
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "tavily"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"api_key": "new"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {"provider": "tavily", "api_key": "new"}


async def test_options(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Test changing the options."""
    await setup_integration(hass, mock_config_entry)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "research_model": RESEARCH_MODEL,
            "depth": "deep",
            "clarify": False,
            "speak": "announcement",
            "progress_updates": False,
            "max_searches": 100,
            "max_minutes": 30,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {
        "research_model": RESEARCH_MODEL,
        "depth": "deep",
        "clarify": False,
        "speak": "announcement",
        "progress_updates": False,
        "notify_devices": [],
        "max_searches": 100,
        "max_minutes": 30,
    }
