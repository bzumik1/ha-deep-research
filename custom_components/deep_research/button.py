"""Button of the Deep Research integration."""

from typing import override

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DeepResearchConfigEntry
from .entity import DeepResearchEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DeepResearchConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button."""
    async_add_entities([CancelButton(entry, "cancel")])


class CancelButton(DeepResearchEntity, ButtonEntity):
    """A button that cancels the running and queued researches."""

    @override
    async def async_press(self) -> None:
        """Cancel everything."""
        await self._manager.async_cancel()
