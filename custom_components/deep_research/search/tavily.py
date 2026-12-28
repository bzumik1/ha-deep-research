"""Search with the Tavily API."""

from typing import Any, override

from homeassistant.const import CONF_API_KEY

from ..errors import SearchError
from .base import SearchProvider, SearchResult

URL = "https://api.tavily.com"


class TavilySearch(SearchProvider):
    """Search with the Tavily API."""

    id = "tavily"
    name = "Tavily"

    @override
    async def async_validate(self) -> None:
        """Read the usage to check the key without spending credits."""
        await self._async_request("GET", f"{URL}/usage", headers=self._headers)

    @override
    async def async_search(self, query: str, language: str) -> list[SearchResult]:
        """Return the pages found for a query with their text."""
        data: dict[str, Any] = await self._async_request(
            "POST",
            f"{URL}/search",
            headers=self._headers,
            json={
                "query": query,
                "max_results": 10,
                "include_published_date": True,
                "include_raw_content": "text",
            },
        )
        return [
            SearchResult(
                url=result["url"],
                title=result.get("title") or "",
                snippet=result.get("content") or "",
                published=(result.get("published_date") or "")[:10] or None,
                content=result.get("raw_content"),
            )
            for result in data.get("results", [])
        ]

    @property
    def _headers(self) -> dict[str, str]:
        """Return the headers with the key."""
        return {"Authorization": f"Bearer {self._data[CONF_API_KEY]}"}

    @override
    def _raise_for_status(self, status: int) -> None:
        """Report used up credits."""
        if status in (432, 433):
            raise SearchError("search_credits", service=self.name)
        super()._raise_for_status(status)
