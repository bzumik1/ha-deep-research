"""The Deep Research integration."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import (
    config_validation as cv,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.event import async_track_entity_registry_updated_event
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_READING_MODEL,
    CONF_RESEARCH_MODEL,
    CONF_SEARCH_MODEL,
    DOMAIN,
    ISSUE_MODEL_MISSING,
)
from .errors import SearchAuthError, SearchError
from .http import ReportView
from .manager import ResearchManager, create_store
from .search import create_provider
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.BUTTON, Platform.EVENT, Platform.SENSOR]

type DeepResearchConfigEntry = ConfigEntry[ResearchManager]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the actions and the page with the reports."""
    async_setup_services(hass)
    hass.http.register_view(ReportView(hass))
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: DeepResearchConfigEntry
) -> None:
    """Set up Deep Research from a config entry."""
    search = create_provider(hass, entry.data)
    try:
        await search.async_validate()
    except SearchAuthError as err:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN,
            translation_key=err.translation_key,
            translation_placeholders=err.translation_placeholders,
        ) from err
    except SearchError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key=err.translation_key,
            translation_placeholders=err.translation_placeholders,
        ) from err
    manager = ResearchManager(hass, entry, search)
    await manager.async_load()
    entry.runtime_data = manager
    _async_watch_models(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(
    hass: HomeAssistant, entry: DeepResearchConfigEntry
) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
    ir.async_delete_issue(hass, DOMAIN, ISSUE_MODEL_MISSING)


async def async_remove_entry(
    hass: HomeAssistant, entry: DeepResearchConfigEntry
) -> None:
    """Delete the stored reports."""
    await create_store(hass).async_remove()


@callback
def _async_watch_models(hass: HomeAssistant, entry: DeepResearchConfigEntry) -> None:
    """Report a repair issue while a selected model does not exist."""
    settings = {**entry.data, **entry.options}
    models = [
        settings[key]
        for key in (CONF_RESEARCH_MODEL, CONF_READING_MODEL, CONF_SEARCH_MODEL)
        if settings.get(key)
    ]

    @callback
    def check(_event: Event[er.EventEntityRegistryUpdatedData] | None = None) -> None:
        registry = er.async_get(hass)
        missing = [
            model
            for model in models
            if (found := registry.async_get(model)) is None or found.disabled
        ]
        if not missing:
            ir.async_delete_issue(hass, DOMAIN, ISSUE_MODEL_MISSING)
            return
        ir.async_create_issue(
            hass,
            DOMAIN,
            ISSUE_MODEL_MISSING,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=ISSUE_MODEL_MISSING,
            translation_placeholders={"models": ", ".join(dict.fromkeys(missing))},
        )

    check()
    entry.async_on_unload(
        async_track_entity_registry_updated_event(hass, models, check)
    )
