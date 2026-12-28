"""Event of the Deep Research integration."""

from typing import override

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DeepResearchConfigEntry
from .entity import DeepResearchEntity
from .record import Record, Status

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DeepResearchConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the event."""
    async_add_entities([ResearchEvent(entry, "research")])


class ResearchEvent(DeepResearchEntity, EventEntity):
    """An event that reports the end of a research."""

    _attr_event_types = [Status.COMPLETED.value, Status.FAILED.value]

    @override
    async def async_added_to_hass(self) -> None:
        """Listen for finished researches."""
        self.async_on_remove(self._manager.async_listen_finished(self._finished))

    @callback
    def _finished(self, record: Record) -> None:
        """Report a finished research."""
        self._trigger_event(
            record.status.value, {"report_id": record.id, "title": record.title}
        )
        self.async_write_ha_state()
