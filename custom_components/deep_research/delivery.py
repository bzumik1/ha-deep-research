"""Delivery of the results by voice and to phones."""

import asyncio
from typing import Any

from homeassistant.components.assist_satellite import (
    DOMAIN as ASSIST_SATELLITE_DOMAIN,
    AssistSatelliteEntityFeature,
)
from homeassistant.components.assist_satellite.entity import AssistSatelliteState
from homeassistant.components.media_player import (
    DOMAIN as MEDIA_PLAYER_DOMAIN,
    MediaPlayerState,
)
from homeassistant.components.notify import DOMAIN as NOTIFY_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID, ATTR_SUPPORTED_FEATURES
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import LOGGER, SpeakMode
from .prompts import FOLLOW_UP
from .record import Record

IDLE_TIMEOUT = 600
MAX_FOLLOW_UP_LENGTH = 16000
MOBILE_APP_DOMAIN = "mobile_app"


def satellite_of_device(hass: HomeAssistant, device_id: str | None) -> str | None:
    """Return the voice assistant of a device."""
    if device_id is None:
        return None
    return next(
        (
            entry.entity_id
            for entry in er.async_entries_for_device(er.async_get(hass), device_id)
            if entry.domain == ASSIST_SATELLITE_DOMAIN
        ),
        None,
    )


def report_url(hass: HomeAssistant, record: Record) -> str:
    """Return the address of a report."""
    try:
        return f"{get_url(hass, prefer_external=True)}{record.path}"
    except NoURLAvailableError:
        return record.path


def _is_playing(hass: HomeAssistant, satellite: str) -> bool:
    """Return whether the device of a voice assistant plays something."""
    registry = er.async_get(hass)
    entry = registry.async_get(satellite)
    if entry is None or entry.device_id is None:
        return False
    return any(
        (state := hass.states.get(other.entity_id)) is not None
        and state.state == MediaPlayerState.PLAYING
        for other in er.async_entries_for_device(registry, entry.device_id)
        if other.domain == MEDIA_PLAYER_DOMAIN
    )


def _is_idle(hass: HomeAssistant, satellite: str) -> bool:
    """Return whether nobody talks to a voice assistant."""
    state = hass.states.get(satellite)
    return state is not None and state.state == AssistSatelliteState.IDLE


async def _async_wait_until_idle(hass: HomeAssistant, satellite: str) -> bool:
    """Wait until nobody talks to a voice assistant."""
    idle = asyncio.Event()

    @callback
    def state_changed(_event: Event[EventStateChangedData]) -> None:
        if _is_idle(hass, satellite):
            idle.set()

    unsubscribe = async_track_state_change_event(hass, satellite, state_changed)
    try:
        if not _is_idle(hass, satellite):
            async with asyncio.timeout(IDLE_TIMEOUT):
                await idle.wait()
    except TimeoutError:
        return False
    finally:
        unsubscribe()
    return True


async def _async_call(hass: HomeAssistant, action: str, data: dict[str, Any]) -> bool:
    """Let a voice assistant speak."""
    try:
        await hass.services.async_call(
            ASSIST_SATELLITE_DOMAIN, action, data, blocking=True
        )
    except HomeAssistantError as err:
        LOGGER.warning("%s cannot speak: %s", data[ATTR_ENTITY_ID], err)
        return False
    return True


async def async_speak_update(hass: HomeAssistant, satellite: str, message: str) -> None:
    """Say how the research goes unless it would disturb."""
    if _is_idle(hass, satellite) and not _is_playing(hass, satellite):
        await _async_call(
            hass,
            "announce",
            {ATTR_ENTITY_ID: satellite, "message": message, "preannounce": False},
        )


async def async_speak_result(
    hass: HomeAssistant,
    satellite: str,
    message: str,
    mode: SpeakMode,
    record: Record | None = None,
) -> bool:
    """Say the result and let the user ask about it."""
    if not await _async_wait_until_idle(hass, satellite):
        LOGGER.warning("%s was busy for too long to hear the result", satellite)
        return False
    state = hass.states.get(satellite)
    features = state.attributes.get(ATTR_SUPPORTED_FEATURES, 0) if state else 0
    if (
        mode is SpeakMode.CONVERSATION
        and record is not None
        and record.report is not None
        and features & AssistSatelliteEntityFeature.START_CONVERSATION
    ):
        report = record.report.as_markdown()[:MAX_FOLLOW_UP_LENGTH]
        if await _async_call(
            hass,
            "start_conversation",
            {
                ATTR_ENTITY_ID: satellite,
                "start_message": message,
                "extra_system_prompt": FOLLOW_UP.format(
                    question=record.question, report=report
                ),
            },
        ):
            return True
    return await _async_call(
        hass, "announce", {ATTR_ENTITY_ID: satellite, "message": message}
    )


async def async_notify(
    hass: HomeAssistant, device_ids: list[str], title: str, message: str, url: str
) -> bool:
    """Send the result to phones and return whether one of them was reached."""
    if MOBILE_APP_DOMAIN not in hass.config.components:
        return False
    from homeassistant.components.mobile_app.util import (  # noqa: PLC0415
        get_notify_service,
        webhook_id_from_device_id,
    )

    delivered = False
    for device_id in device_ids:
        webhook_id = webhook_id_from_device_id(hass, device_id)
        action = get_notify_service(hass, webhook_id) if webhook_id else None
        if action is None:
            LOGGER.warning("The phone %s cannot receive notifications", device_id)
            continue
        try:
            await hass.services.async_call(
                NOTIFY_DOMAIN,
                action,
                {
                    "title": title,
                    "message": message,
                    "data": {"url": url, "clickAction": url},
                },
                blocking=True,
            )
        except HomeAssistantError as err:
            LOGGER.warning("The result was not sent to %s: %s", action, err)
        else:
            delivered = True
    return delivered
