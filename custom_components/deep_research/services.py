"""Actions of the Deep Research integration."""

from typing import TYPE_CHECKING

import probatio

from homeassistant.components.assist_satellite import DOMAIN as ASSIST_SATELLITE_DOMAIN
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, Depth
from .delivery import report_url
from .record import Record

if TYPE_CHECKING:
    from . import DeepResearchConfigEntry
    from .manager import ResearchManager

ATTR_DEPTH = "depth"
ATTR_QUESTION = "question"
ATTR_REPORT_ID = "report_id"

START_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_QUESTION): probatio.All(
            cv.string, probatio.Length(min=3)
        ),
        probatio.Optional(ATTR_DEPTH): probatio.Coerce(Depth),
        probatio.Optional(ATTR_ENTITY_ID): cv.entity_domain(ASSIST_SATELLITE_DOMAIN),
    }
)
OPTIONAL_REPORT_SCHEMA = probatio.Schema({probatio.Optional(ATTR_REPORT_ID): cv.string})
REPORT_SCHEMA = probatio.Schema({probatio.Required(ATTR_REPORT_ID): cv.string})


@callback
def _async_get_manager(hass: HomeAssistant) -> ResearchManager:
    """Return the manager of the loaded entry."""
    entries: list[DeepResearchConfigEntry] = hass.config_entries.async_loaded_entries(
        DOMAIN
    )
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="not_loaded"
        )
    return entries[0].runtime_data


async def _async_start(call: ServiceCall) -> ServiceResponse:
    """Start a research."""
    record = await _async_get_manager(call.hass).async_start(
        call.data[ATTR_QUESTION],
        call.data.get(ATTR_DEPTH),
        call.data.get(ATTR_ENTITY_ID),
    )
    return {ATTR_REPORT_ID: record.id}


async def _async_cancel(call: ServiceCall) -> None:
    """Cancel one research or all of them."""
    await _async_get_manager(call.hass).async_cancel(call.data.get(ATTR_REPORT_ID))


async def _async_get_report(call: ServiceCall) -> ServiceResponse:
    """Return a research with its whole report."""
    manager = _async_get_manager(call.hass)
    record: Record | None
    if report_id := call.data.get(ATTR_REPORT_ID):
        record = manager.records.get(report_id)
    else:
        record = manager.find()
    if record is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="report_not_found"
        )
    response = record.summary()
    if record.report:
        response["url"] = report_url(call.hass, record)
        response["report"] = record.report.as_markdown()
        response["statistics"] = record.report.statistics
    return response


async def _async_list_reports(call: ServiceCall) -> ServiceResponse:
    """Return all researches, the newest first."""
    records = _async_get_manager(call.hass).records.values()
    return {"reports": [record.summary() for record in reversed(records)]}


async def _async_delete_report(call: ServiceCall) -> None:
    """Delete a research with its report."""
    await _async_get_manager(call.hass).async_delete(call.data[ATTR_REPORT_ID])


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    register = hass.services.async_register
    register(
        DOMAIN,
        "start",
        _async_start,
        schema=START_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    register(DOMAIN, "cancel", _async_cancel, schema=OPTIONAL_REPORT_SCHEMA)
    register(
        DOMAIN,
        "get_report",
        _async_get_report,
        schema=OPTIONAL_REPORT_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    register(
        DOMAIN,
        "list_reports",
        _async_list_reports,
        schema=probatio.Schema({}),
        supports_response=SupportsResponse.ONLY,
    )
    register(DOMAIN, "delete_report", _async_delete_report, schema=REPORT_SCHEMA)
