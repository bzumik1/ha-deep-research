"""Search with a language model that has its own web search."""

from typing import override

from homeassistant.helpers import entity_registry as er

from ..const import CONF_SEARCH_MODEL
from ..errors import SearchError
from ..model import LanguageModel
from ..prompts import SEARCH, SEARCH_SCHEMA
from .base import SearchProvider, SearchResult


class AITaskSearch(SearchProvider):
    """Search with a language model that has its own web search."""

    id = "ai_task"
    name = "AI Task"

    @override
    async def async_validate(self) -> None:
        """Check that the entity exists."""
        entry = er.async_get(self._hass).async_get(self._data[CONF_SEARCH_MODEL])
        if entry is None or entry.disabled_by is not None:
            raise SearchError(
                "search_model_missing", entity_id=self._data[CONF_SEARCH_MODEL]
            )

    @override
    async def async_search(self, query: str, language: str) -> list[SearchResult]:
        """Return the pages that the model found for a query.

        Many models do not use their web search when they must fill in a structure.
        """
        model = LanguageModel(
            self._hass, self._data[CONF_SEARCH_MODEL], structured=False
        )
        answer = await model.async_generate(
            "search", SEARCH.format(query=query), SEARCH_SCHEMA
        )
        return [
            SearchResult(url=page["url"], title=page["title"], snippet=page["snippet"])
            for page in answer["pages"]
        ]
