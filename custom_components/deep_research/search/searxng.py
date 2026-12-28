"""Search with an own SearXNG server."""

from typing import Any, override

from yarl import URL

from homeassistant.const import CONF_URL

from ..errors import SearchError
from .base import SearchProvider, SearchResult


class SearxngSearch(SearchProvider):
    """Search with an own SearXNG server."""

    id = "searxng"
    name = "SearXNG"
    parallel = 2

    @override
    async def async_validate(self) -> None:
        """Send a search to check that the server returns JSON."""
        await self._async_query("Home Assistant", "all")

    @override
    async def async_search(self, query: str, language: str) -> list[SearchResult]:
        """Return the pages found for a query."""
        data = await self._async_query(query, language)
        return [
            SearchResult(
                url=result["url"],
                title=result.get("title") or "",
                snippet=result.get("content") or "",
                published=(result.get("publishedDate") or "")[:10] or None,
            )
            for result in data.get("results", [])[:15]
            if result.get("url")
        ]

    async def _async_query(self, query: str, language: str) -> dict[str, Any]:
        """Send a query."""
        data = await self._async_request(
            "GET",
            str(URL(self._data[CONF_URL]) / "search"),
            params={"q": query, "format": "json", "language": language},
        )
        if not isinstance(data, dict) or "results" not in data:
            raise SearchError("search_unreachable", service=self.name)
        return data

    @override
    def _raise_for_status(self, status: int) -> None:
        """Explain that the JSON format is turned off."""
        if status == 403:
            raise SearchError("searxng_json_disabled")
        super()._raise_for_status(status)
