"""Sensors of the Deep Research integration."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import DeepResearchConfigEntry
from .const import Stage
from .entity import DeepResearchEntity
from .manager import ResearchManager

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class DeepResearchSensorDescription(SensorEntityDescription):
    """Describe a sensor."""

    value: Callable[[ResearchManager], str | int | datetime | None]


SENSORS = (
    DeepResearchSensorDescription(
        key="status",
        device_class=SensorDeviceClass.ENUM,
        options=[stage.value for stage in Stage],
        value=lambda manager: manager.stage.value,
    ),
    DeepResearchSensorDescription(
        key="progress",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value=lambda manager: manager.progress,
    ),
    DeepResearchSensorDescription(
        key="last_report",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda manager: next(
            (record.finished for record in manager.completed), None
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DeepResearchConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_entities(
        DeepResearchSensor(entry, description) for description in SENSORS
    )


class DeepResearchSensor(DeepResearchEntity, SensorEntity):
    """A sensor with the state of the researches."""

    entity_description: DeepResearchSensorDescription

    def __init__(
        self,
        entry: DeepResearchConfigEntry,
        description: DeepResearchSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(entry, description.key)
        self.entity_description = description

    @property
    @override
    def native_value(self) -> str | int | datetime | None:
        """Return the state."""
        return self.entity_description.value(self._manager)
