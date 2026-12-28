"""Diagnostics support for the Deep Research integration."""

from collections import Counter
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant

from . import DeepResearchConfigEntry

TO_REDACT = {CONF_API_KEY, CONF_URL}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: DeepResearchConfigEntry
) -> dict[str, Any]:
    """Return diagnostics without the questions and the reports."""
    records = entry.runtime_data.records.values()
    return {
        "data": async_redact_data(entry.data, TO_REDACT),
        "options": dict(entry.options),
        "stage": entry.runtime_data.stage.value,
        "researches": dict(Counter(record.status.value for record in records)),
        "errors": dict(Counter(record.error for record in records if record.error)),
        "last_researches": [
            {
                "depth": record.depth.value,
                "status": record.status.value,
                "seconds": round((record.finished - record.created).total_seconds())
                if record.finished
                else None,
                "statistics": record.report.statistics if record.report else None,
            }
            for record in list(records)[-10:]
        ],
    }
