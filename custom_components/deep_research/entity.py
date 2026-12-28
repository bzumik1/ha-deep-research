"""Base entity of the Deep Research integration."""

from typing import override

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from . import DeepResearchConfigEntry
from .const import DOMAIN


class DeepResearchEntity(Entity):
    """An entity that shows the state of the researches."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: DeepResearchConfigEntry, key: str) -> None:
        """Initialize the entity."""
        self._manager = entry.runtime_data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

    @override
    async def async_added_to_hass(self) -> None:
        """Update the entity whenever the state changes."""
        self.async_on_remove(self._manager.async_listen(self.async_write_ha_state))
