"""Config flow for the Deep Research integration."""

from collections.abc import Mapping
from typing import Any, override

import probatio

from homeassistant.components.ai_task import DOMAIN as AI_TASK_DOMAIN
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    DeviceFilterSelectorConfig,
    DeviceSelector,
    DeviceSelectorConfig,
    EntitySelector,
    EntitySelectorConfig,
    EntityWithDeviceFilterSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import DeepResearchConfigEntry
from .const import (
    CONF_CLARIFY,
    CONF_DEPTH,
    CONF_MAX_MINUTES,
    CONF_MAX_SEARCHES,
    CONF_NOTIFY_DEVICES,
    CONF_PROGRESS_UPDATES,
    CONF_PROVIDER,
    CONF_READING_MODEL,
    CONF_RESEARCH_MODEL,
    CONF_SEARCH_MODEL,
    CONF_SPEAK,
    DEFAULT_CLARIFY,
    DEFAULT_DEPTH,
    DEFAULT_MAX_MINUTES,
    DEFAULT_MAX_SEARCHES,
    DEFAULT_PROGRESS_UPDATES,
    DEFAULT_SPEAK,
    DOMAIN,
    Depth,
    SpeakMode,
)
from .errors import SearchAuthError, SearchError
from .search import PROVIDERS, create_provider

MODEL_SELECTOR = EntitySelector(
    EntitySelectorConfig(
        filter=EntityWithDeviceFilterSelectorConfig(
            domain=AI_TASK_DOMAIN,
            supported_features=["ai_task.AITaskEntityFeature.GENERATE_DATA"],
        )
    )
)
API_KEY_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_API_KEY): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        )
    }
)
PROVIDER_SCHEMAS = {
    "ai_task": probatio.Schema({probatio.Required(CONF_SEARCH_MODEL): MODEL_SELECTOR}),
    "brave": API_KEY_SCHEMA,
    "tavily": API_KEY_SCHEMA,
    "searxng": probatio.Schema(
        {
            probatio.Required(CONF_URL): TextSelector(
                TextSelectorConfig(type=TextSelectorType.URL)
            )
        }
    ),
}
MODELS = {
    probatio.Required(CONF_RESEARCH_MODEL): MODEL_SELECTOR,
    probatio.Optional(CONF_READING_MODEL): MODEL_SELECTOR,
}
OPTIONS_SCHEMA = probatio.Schema(
    {
        **MODELS,
        probatio.Required(CONF_DEPTH, default=DEFAULT_DEPTH.value): SelectSelector(
            SelectSelectorConfig(
                options=[depth.value for depth in Depth], translation_key=CONF_DEPTH
            )
        ),
        probatio.Required(CONF_CLARIFY, default=DEFAULT_CLARIFY): BooleanSelector(),
        probatio.Required(CONF_SPEAK, default=DEFAULT_SPEAK.value): SelectSelector(
            SelectSelectorConfig(
                options=[mode.value for mode in SpeakMode], translation_key=CONF_SPEAK
            )
        ),
        probatio.Required(
            CONF_PROGRESS_UPDATES, default=DEFAULT_PROGRESS_UPDATES
        ): BooleanSelector(),
        probatio.Optional(CONF_NOTIFY_DEVICES, default=list): DeviceSelector(
            DeviceSelectorConfig(
                filter=DeviceFilterSelectorConfig(integration="mobile_app"),
                multiple=True,
            )
        ),
        probatio.Required(
            CONF_MAX_SEARCHES, default=DEFAULT_MAX_SEARCHES
        ): NumberSelector(
            NumberSelectorConfig(min=5, max=200, step=1, mode=NumberSelectorMode.BOX)
        ),
        probatio.Required(
            CONF_MAX_MINUTES, default=DEFAULT_MAX_MINUTES
        ): NumberSelector(
            NumberSelectorConfig(
                min=2,
                max=60,
                step=1,
                unit_of_measurement="min",
                mode=NumberSelectorMode.BOX,
            )
        ),
    }
)


class DeepResearchConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Deep Research."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: DeepResearchConfigEntry,
    ) -> OptionsFlowWithReload:
        """Create the options flow."""
        return DeepResearchOptionsFlow()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user choose the search service."""
        return self.async_show_menu(step_id="user", menu_options=[*PROVIDERS])

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user choose another search service."""
        return self.async_show_menu(step_id="reconfigure", menu_options=[*PROVIDERS])

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Ask for a new key."""
        return await self._async_step_provider(entry_data[CONF_PROVIDER])

    async def async_step_ai_task(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up the search with a language model."""
        return await self._async_step_provider("ai_task", user_input)

    async def async_step_brave(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up Brave Search."""
        return await self._async_step_provider("brave", user_input)

    async def async_step_tavily(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up Tavily."""
        return await self._async_step_provider("tavily", user_input)

    async def async_step_searxng(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up SearXNG."""
        return await self._async_step_provider("searxng", user_input)

    async def _async_step_provider(
        self, provider: str, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Check the search service and save it."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {CONF_PROVIDER: provider, **user_input}
            try:
                await create_provider(self.hass, data).async_validate()
            except SearchAuthError:
                errors["base"] = "invalid_auth"
            except SearchError as err:
                errors["base"] = (
                    "searxng_json_disabled"
                    if err.translation_key == "searxng_json_disabled"
                    else "cannot_connect"
                )
            else:
                if self.source == SOURCE_REAUTH:
                    return self.async_update_reload_and_abort(
                        self._get_reauth_entry(), data=data
                    )
                if self.source == SOURCE_RECONFIGURE:
                    return self.async_update_reload_and_abort(
                        self._get_reconfigure_entry(), data=data
                    )
                self._data = data
                return await self.async_step_models()
        return self.async_show_form(
            step_id=provider,
            data_schema=self.add_suggested_values_to_schema(
                PROVIDER_SCHEMAS[provider], user_input
            ),
            errors=errors,
        )

    async def async_step_models(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the language models."""
        if user_input is not None:
            title = (
                "Hloubkový výzkum"
                if self.hass.config.language == "cs"
                else "Deep Research"
            )
            return self.async_create_entry(
                title=title, data=self._data, options=user_input
            )
        return self.async_show_form(
            step_id="models", data_schema=probatio.Schema(MODELS)
        )


class DeepResearchOptionsFlow(OptionsFlowWithReload):
    """Handle the options of Deep Research."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the options."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **user_input,
                    CONF_MAX_SEARCHES: int(user_input[CONF_MAX_SEARCHES]),
                    CONF_MAX_MINUTES: int(user_input[CONF_MAX_MINUTES]),
                }
            )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )
