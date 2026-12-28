"""Test the setup, unloading and removal."""

from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.deep_research.const import DOMAIN
from custom_components.deep_research.manager import ResearchManager
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir

from . import QUESTION, RESEARCH_MODEL, SEARCH_MODEL, finish, setup_integration

STORAGE_KEY = "deep_research.researches"


async def test_unload_and_remove(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    manager: ResearchManager,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the reports stay until the integration is removed."""
    await manager.async_start(QUESTION)
    await finish(hass)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert STORAGE_KEY in hass_storage
    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    assert STORAGE_KEY not in hass_storage


@pytest.mark.parametrize(
    ("status", "state"),
    [(401, ConfigEntryState.SETUP_ERROR), (500, ConfigEntryState.SETUP_RETRY)],
)
async def test_search_that_does_not_work(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    state: ConfigEntryState,
) -> None:
    """Test the setup when the search service does not work."""
    aioclient_mock.get("https://api.tavily.com/usage", status=status)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "tavily", "api_key": "old"},
        options={"research_model": RESEARCH_MODEL},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is state
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == (
        [SOURCE_REAUTH] if status == 401 else []
    )


async def test_missing_model(
    hass: HomeAssistant, manager: ResearchManager, mock_config_entry: MockConfigEntry
) -> None:
    """Test the repair issue about a model that was removed."""
    issues = ir.async_get(hass)
    registry = er.async_get(hass)
    assert issues.async_get_issue(DOMAIN, "model_missing") is None

    registry.async_update_entity(
        RESEARCH_MODEL, disabled_by=er.RegistryEntryDisabler.USER
    )
    await hass.async_block_till_done()
    issue = issues.async_get_issue(DOMAIN, "model_missing")
    assert issue is not None
    assert issue.translation_placeholders == {"models": RESEARCH_MODEL}

    registry.async_update_entity(RESEARCH_MODEL, disabled_by=None)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, "model_missing") is None

    registry.async_remove(RESEARCH_MODEL)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, "model_missing")
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert issues.async_get_issue(DOMAIN, "model_missing") is None


async def test_renamed_model(
    hass: HomeAssistant, manager: ResearchManager, mock_config_entry: MockConfigEntry
) -> None:
    """Test that a model with another entity ID is reported."""
    er.async_get(hass).async_update_entity(
        RESEARCH_MODEL, new_entity_id="ai_task.better_name"
    )
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, "model_missing")


async def test_search_model_is_watched(hass: HomeAssistant) -> None:
    """Test that the model for searching is watched too."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "ai_task", "search_model": SEARCH_MODEL},
        options={"research_model": RESEARCH_MODEL},
    )
    await setup_integration(hass, entry)
    er.async_get(hass).async_remove(SEARCH_MODEL)
    await hass.async_block_till_done()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "model_missing")
    assert issue is not None
    assert issue.translation_placeholders == {"models": SEARCH_MODEL}
