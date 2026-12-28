"""Common fixtures for the Deep Research tests."""

from collections.abc import Generator
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.deep_research.const import (
    CONF_DEPTH,
    CONF_PROVIDER,
    CONF_READING_MODEL,
    CONF_RESEARCH_MODEL,
    DOMAIN,
)
from custom_components.deep_research.manager import ResearchManager
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component

from . import (
    READING_MODEL,
    RESEARCH_MODEL,
    SATELLITE,
    SEARCH_MODEL,
    SEARXNG_URL,
    SPEAKER,
    FakeModels,
    mock_pages,
    mock_searxng,
    setup_integration,
)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable custom integrations for all tests."""


@pytest.fixture(autouse=True)
async def setup_home(hass: HomeAssistant) -> None:
    """Set up a home with language models."""
    await hass.config.async_update(
        country="CZ", external_url="https://home.example", time_zone="Europe/Prague"
    )
    assert await async_setup_component(hass, "homeassistant", {})
    registry = er.async_get(hass)
    for entity_id in (RESEARCH_MODEL, READING_MODEL, SEARCH_MODEL):
        name = entity_id.partition(".")[2]
        registry.async_get_or_create("ai_task", "test", name, suggested_object_id=name)


@pytest.fixture(autouse=True)
def no_waiting() -> Generator[None]:
    """Repeat failed requests to the models without a delay."""
    with patch("custom_components.deep_research.model.RETRY_DELAYS", (0, 0, 0)):
        yield


@pytest.fixture
def models() -> Generator[FakeModels]:
    """Replace the language models."""
    fake = FakeModels()
    with patch(
        "homeassistant.components.ai_task.async_generate_data", fake.async_generate_data
    ):
        yield fake


@pytest.fixture
def web(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """Return a web with a search server and two pages."""
    mock_searxng(aioclient_mock)
    mock_pages(aioclient_mock)
    return aioclient_mock


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return the default mocked config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Deep Research",
        data={CONF_PROVIDER: "searxng", CONF_URL: SEARXNG_URL},
        options={
            CONF_RESEARCH_MODEL: RESEARCH_MODEL,
            CONF_READING_MODEL: READING_MODEL,
            CONF_DEPTH: "quick",
        },
    )


@pytest.fixture
async def manager(
    hass: HomeAssistant,
    models: FakeModels,
    web: AiohttpClientMocker,
    mock_config_entry: MockConfigEntry,
) -> ResearchManager:
    """Return the manager of a loaded entry."""
    return await setup_integration(hass, mock_config_entry)


@pytest.fixture
def satellite_device(hass: HomeAssistant) -> str:
    """Return the device of a voice assistant with a speaker."""
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "kitchen")}
    )
    registry = er.async_get(hass)
    for entity_id in (SPEAKER, SATELLITE):
        domain, name = entity_id.split(".")
        registry.async_get_or_create(
            domain, "test", name, suggested_object_id=name, device_id=device.id
        )
    hass.states.async_set(SPEAKER, "idle")
    hass.states.async_set(SATELLITE, "idle", {"supported_features": 3})
    return device.id
