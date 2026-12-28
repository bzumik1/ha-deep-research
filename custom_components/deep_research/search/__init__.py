"""Search services of the Deep Research integration."""

from collections.abc import Mapping
from typing import Any, Final

from homeassistant.core import HomeAssistant

from ..const import CONF_PROVIDER
from .ai_task import AITaskSearch
from .base import SearchProvider, SearchResult
from .brave import BraveSearch
from .searxng import SearxngSearch
from .tavily import TavilySearch

PROVIDERS: Final[dict[str, type[SearchProvider]]] = {
    provider.id: provider
    for provider in (AITaskSearch, BraveSearch, TavilySearch, SearxngSearch)
}

__all__ = ["PROVIDERS", "SearchProvider", "SearchResult", "create_provider"]


def create_provider(hass: HomeAssistant, data: Mapping[str, Any]) -> SearchProvider:
    """Create the configured search service."""
    return PROVIDERS[data[CONF_PROVIDER]](hass, data)
