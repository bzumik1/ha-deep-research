"""Test the actions."""

from typing import Any

import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_mock_service

from custom_components.deep_research.const import DOMAIN
from custom_components.deep_research.manager import ResearchManager
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from . import QUESTION, SATELLITE, finish


async def call(hass: HomeAssistant, action: str, **data: Any) -> dict[str, Any]:
    """Call an action and return its response."""
    response = await hass.services.async_call(
        DOMAIN, action, data, blocking=True, return_response=True
    )
    assert response is not None
    return dict(response)


async def test_report(
    hass: HomeAssistant, manager: ResearchManager, satellite_device: str
) -> None:
    """Test starting a research, reading its report and deleting it."""
    spoken = async_mock_service(hass, "assist_satellite", "start_conversation")
    started = await call(
        hass, "start", question=QUESTION, depth="standard", entity_id=SATELLITE
    )
    await finish(hass)
    assert len(spoken) == 1
    report = await call(hass, "get_report")
    assert report == await call(hass, "get_report", **started)
    assert report["id"] == started["report_id"]
    assert report["status"] == "completed"
    assert report["depth"] == "standard"
    assert report["answer"] == "Buy the Bosch, it is the quietest one."
    assert report["confidence"] == "medium"
    assert report["report"].startswith("# The quietest dishwasher")
    assert report["url"].startswith("https://home.example/api/deep_research/report/")
    assert report["statistics"]["pages"] == 2

    reports = (await call(hass, "list_reports"))["reports"]
    assert [item["title"] for item in reports] == ["The quietest dishwasher"]
    assert "report" not in reports[0]

    await hass.services.async_call(DOMAIN, "delete_report", started, blocking=True)
    assert await call(hass, "list_reports") == {"reports": []}
    with pytest.raises(ServiceValidationError, match="not found"):
        await call(hass, "get_report")


async def test_running_research(hass: HomeAssistant, manager: ResearchManager) -> None:
    """Test reading and cancelling a research without a report."""
    started = await call(hass, "start", question=QUESTION)
    assert "report" not in await call(hass, "get_report", **started)
    await hass.services.async_call(DOMAIN, "cancel", {}, blocking=True)
    assert (await call(hass, "get_report", **started))["status"] == "cancelled"


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"question": "?"},
        {"question": QUESTION, "depth": "endless"},
        {"question": QUESTION, "entity_id": "light.kitchen"},
    ],
)
async def test_invalid_data(
    hass: HomeAssistant, manager: ResearchManager, data: dict[str, Any]
) -> None:
    """Test data that make no sense."""
    with pytest.raises(probatio.Invalid):
        await call(hass, "start", **data)


async def test_not_loaded(
    hass: HomeAssistant, manager: ResearchManager, mock_config_entry: MockConfigEntry
) -> None:
    """Test the actions while the integration is not loaded."""
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    with pytest.raises(ServiceValidationError, match="not set up or not loaded"):
        await call(hass, "list_reports")
