"""Test the entities, the diagnostics and the page with a report."""

from http import HTTPStatus

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.deep_research.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.deep_research.manager import ResearchManager
from custom_components.deep_research.record import Status
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import QUESTION, FakeModels, finish
from .test_manager import Gate

STATUS = "sensor.deep_research_status"
LAST_REPORT = "sensor.deep_research_last_report"
CANCEL = "button.deep_research_cancel_research"
EVENT = "event.deep_research_research"


def state(hass: HomeAssistant, entity_id: str) -> str:
    """Return the state of an entity."""
    found = hass.states.get(entity_id)
    assert found is not None
    return found.state


async def test_entities(
    hass: HomeAssistant,
    manager: ResearchManager,
    models: FakeModels,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Test the states during and after a research."""
    freezer.move_to("2026-12-28T10:00:00+00:00")
    assert state(hass, STATUS) == "idle"
    assert state(hass, LAST_REPORT) == "unknown"
    gate = Gate(models.answers["plan"])
    models.answers["plan"] = gate
    await manager.async_start(QUESTION)
    await gate.reached.wait()
    assert state(hass, STATUS) == "planning"
    gate.open.set()
    await finish(hass)
    assert state(hass, STATUS) == "idle"
    assert state(hass, LAST_REPORT) == "2026-12-28T10:00:00+00:00"
    event = hass.states.get(EVENT)
    assert event is not None
    assert event.attributes["event_type"] == "completed"
    assert event.attributes["title"] == "The quietest dishwasher"
    assert event.attributes["report_id"] == manager.completed[0].id


async def test_failed_event(
    hass: HomeAssistant, manager: ResearchManager, models: FakeModels
) -> None:
    """Test the event about a failure."""
    models.answers["plan"] = HomeAssistantError("overloaded")
    await manager.async_start(QUESTION)
    await finish(hass)
    event = hass.states.get(EVENT)
    assert event is not None
    assert event.attributes["event_type"] == "failed"


async def test_cancel_button(
    hass: HomeAssistant, manager: ResearchManager, models: FakeModels
) -> None:
    """Test cancelling with the button."""
    models.answers["plan"] = Gate({})
    record = await manager.async_start(QUESTION)
    await hass.services.async_call(
        "button", "press", {"entity_id": CANCEL}, blocking=True
    )
    assert record.status is Status.CANCELLED


async def test_disabled_sensor(
    hass: HomeAssistant, manager: ResearchManager, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the progress is off until the user turns it on."""
    entity_id = "sensor.deep_research_progress"
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    assert entry is not None
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    registry.async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(mock_config_entry.entry_id)
    assert state(hass, entity_id) == "0"


async def test_diagnostics(
    hass: HomeAssistant, manager: ResearchManager, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the diagnostics contain no private data."""
    await manager.async_start(QUESTION)
    await finish(hass)
    await manager.async_start("A private question")
    data = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert data["data"] == {"provider": "searxng", "url": "**REDACTED**"}
    assert data["researches"] == {"completed": 1, "running": 1}
    assert data["errors"] == {}
    assert data["last_researches"][0]["statistics"]["pages"] == 2
    assert data["last_researches"][1]["seconds"] is None
    assert "private" not in str(data)
    assert "dishwasher" not in str(data)
    await finish(hass)


async def test_page(
    hass: HomeAssistant,
    manager: ResearchManager,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    """Test that only the secret link shows the report."""
    client = await hass_client_no_auth()
    record = await manager.async_start(QUESTION)
    assert (await client.get(record.path)).status == HTTPStatus.NOT_FOUND
    await finish(hass)
    response = await client.get(record.path)
    assert response.status == HTTPStatus.OK
    assert "The quietest dishwasher" in await response.text()
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Referrer-Policy"] == "no-referrer"
    path = f"/api/deep_research/report/{record.id}"
    for wrong in (
        path,
        f"{path}?token=x",
        f"{path}?token=%C5%99",
        "/api/deep_research/report/x",
    ):
        assert (await client.get(wrong)).status == HTTPStatus.NOT_FOUND
