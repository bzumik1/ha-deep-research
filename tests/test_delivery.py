"""Test the delivery of the results."""

from collections.abc import Generator
import sys
from types import ModuleType
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import async_mock_service

from custom_components.deep_research.const import Depth, SpeakMode
from custom_components.deep_research.delivery import (
    async_notify,
    async_speak_result,
    async_speak_update,
    report_url,
    satellite_of_device,
)
from custom_components.deep_research.record import Record
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from . import QUESTION, SATELLITE, SPEAKER
from .test_report import create_report

BROKEN = HomeAssistantError("broken")


@pytest.fixture
def record() -> Record:
    """Return a research with a report."""
    record = Record.create(QUESTION, Depth.QUICK, SATELLITE)
    record.report = create_report()
    return record


async def test_satellite_of_device(hass: HomeAssistant, satellite_device: str) -> None:
    """Test finding the voice assistant that was asked."""
    assert satellite_of_device(hass, satellite_device) == SATELLITE
    assert satellite_of_device(hass, "other") is None
    assert satellite_of_device(hass, None) is None


async def test_report_url(hass: HomeAssistant, record: Record) -> None:
    """Test the link with and without a known address of the home."""
    path = f"/api/deep_research/report/{record.id}?token={record.token}"
    assert report_url(hass, record) == f"https://home.example{path}"
    await hass.config.async_update(external_url=None)
    assert report_url(hass, record) == path


@pytest.mark.usefixtures("satellite_device")
async def test_update(hass: HomeAssistant) -> None:
    """Test that updates never disturb."""
    calls = async_mock_service(hass, "assist_satellite", "announce")
    await async_speak_update(hass, SATELLITE, "Almost done")
    assert (
        calls[0].data
        == {
            "entity_id": [SATELLITE],
            "message": "Almost done",
            "preannounce": False,
        }
        or calls[0].data["entity_id"] == SATELLITE
    )

    hass.states.async_set(SPEAKER, "playing")
    await async_speak_update(hass, SATELLITE, "Almost done")
    hass.states.async_set(SPEAKER, "idle")
    hass.states.async_set(SATELLITE, "listening")
    await async_speak_update(hass, SATELLITE, "Almost done")
    assert len(calls) == 1


async def test_update_without_device(hass: HomeAssistant) -> None:
    """Test a voice assistant that is not in the registry."""
    calls = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set(SATELLITE, "idle")
    await async_speak_update(hass, SATELLITE, "Almost done")
    assert len(calls) == 1


@pytest.mark.usefixtures("satellite_device")
async def test_conversation(hass: HomeAssistant, record: Record) -> None:
    """Test that the user can ask about the result."""
    calls = async_mock_service(hass, "assist_satellite", "start_conversation")
    assert await async_speak_result(
        hass, SATELLITE, "Buy it", SpeakMode.CONVERSATION, record
    )
    assert calls[0].data["start_message"] == "Buy it"
    assert QUESTION in calls[0].data["extra_system_prompt"]
    assert "It makes 42 dB" in calls[0].data["extra_system_prompt"]


@pytest.mark.usefixtures("satellite_device")
async def test_announcement(hass: HomeAssistant, record: Record) -> None:
    """Test when the result is only announced."""
    conversations = async_mock_service(
        hass, "assist_satellite", "start_conversation", raise_exception=BROKEN
    )
    calls = async_mock_service(hass, "assist_satellite", "announce")
    assert await async_speak_result(
        hass, SATELLITE, "Buy it", SpeakMode.ANNOUNCEMENT, record
    )
    assert await async_speak_result(
        hass, SATELLITE, "It failed", SpeakMode.CONVERSATION
    )
    assert conversations == []
    assert await async_speak_result(
        hass, SATELLITE, "Buy it", SpeakMode.CONVERSATION, record
    )
    assert len(conversations) == 1
    hass.states.async_set(SATELLITE, "idle", {"supported_features": 1})
    assert await async_speak_result(
        hass, SATELLITE, "Buy it", SpeakMode.CONVERSATION, record
    )
    assert len(conversations) == 1
    assert len(calls) == 4


@pytest.mark.usefixtures("satellite_device")
async def test_failed_announcement(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Test a voice assistant that cannot speak."""
    async_mock_service(hass, "assist_satellite", "announce", raise_exception=BROKEN)
    assert not await async_speak_result(hass, SATELLITE, "x", SpeakMode.ANNOUNCEMENT)
    assert f"{SATELLITE} cannot speak: broken" in caplog.text


async def test_waiting_for_the_end_of_a_conversation(hass: HomeAssistant) -> None:
    """Test that the result waits until nobody talks to the voice assistant."""
    calls = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set(SATELLITE, "listening")
    task = hass.async_create_background_task(
        async_speak_result(hass, SATELLITE, "x", SpeakMode.ANNOUNCEMENT), "speak"
    )
    hass.states.async_set(SATELLITE, "responding")
    await hass.async_block_till_done()
    assert calls == []
    hass.states.async_set(SATELLITE, "idle")
    assert await task
    assert len(calls) == 1


async def test_busy_for_too_long(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Test a voice assistant that never becomes free."""
    with patch("custom_components.deep_research.delivery.IDLE_TIMEOUT", 0):
        assert not await async_speak_result(
            hass, SATELLITE, "x", SpeakMode.ANNOUNCEMENT
        )
    assert "was busy for too long" in caplog.text


@pytest.fixture
def phones(hass: HomeAssistant) -> Generator[None]:
    """Set up two phones, one of which cannot be notified.

    The real integration needs many packages that have nothing to do with notifications.
    """
    util = ModuleType("homeassistant.components.mobile_app.util")
    webhooks = {"phone": "1", "old_phone": "2", "tablet": "3"}
    services = {"1": "mobile_app_phone", "3": "mobile_app_tablet"}
    util.webhook_id_from_device_id = lambda _, device_id: webhooks.get(device_id)  # type: ignore[attr-defined]
    util.get_notify_service = lambda _, webhook_id: services.get(webhook_id)  # type: ignore[attr-defined]
    hass.config.components.add("mobile_app")
    parent = ModuleType("homeassistant.components.mobile_app")
    with patch.dict(sys.modules, {parent.__name__: parent, util.__name__: util}):
        yield


@pytest.mark.usefixtures("phones")
async def test_notification(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Test sending the result to phones."""
    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    async_mock_service(hass, "notify", "mobile_app_tablet", raise_exception=BROKEN)
    devices = ["phone", "old_phone", "unknown", "tablet"]
    assert await async_notify(hass, devices, "Title", "Buy it", "https://home.example")
    assert calls[0].data == {
        "title": "Title",
        "message": "Buy it",
        "data": {
            "url": "https://home.example",
            "clickAction": "https://home.example",
        },
    }
    assert "old_phone cannot receive notifications" in caplog.text
    assert "unknown cannot receive notifications" in caplog.text
    assert "not sent to mobile_app_tablet: broken" in caplog.text
    assert not await async_notify(hass, ["tablet"], "Title", "Buy it", "")


async def test_notification_without_phones(hass: HomeAssistant) -> None:
    """Test a home without the mobile app."""
    assert not await async_notify(hass, ["phone"], "Title", "Buy it", "")


async def test_satellite_without_speaker(hass: HomeAssistant) -> None:
    """Test a voice assistant without a device."""
    er.async_get(hass).async_get_or_create(
        "assist_satellite", "test", "x", suggested_object_id="kitchen"
    )
    calls = async_mock_service(hass, "assist_satellite", "announce")
    hass.states.async_set(SATELLITE, "idle")
    await async_speak_update(hass, SATELLITE, "Almost done")
    assert len(calls) == 1
