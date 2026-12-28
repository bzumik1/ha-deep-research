"""Search with the Brave Search API."""

import html
import re
from typing import Any, override

from homeassistant.const import CONF_API_KEY

from ..errors import SearchAuthError
from .base import SearchProvider, SearchResult

URL = "https://api.search.brave.com/res/v1/web/search"
MAX_QUERY_LENGTH = 400
MAX_QUERY_WORDS = 50
MARKUP = re.compile(r"<[^>]+>")


def _plain(text: str) -> str:
    """Return a text without markup."""
    return html.unescape(MARKUP.sub("", text))


class BraveSearch(SearchProvider):
    """Search with the Brave Search API."""

    id = "brave"
    name = "Brave Search"
    parallel = 1

    @override
    async def async_validate(self) -> None:
        """Send a small search to check the key."""
        await self._async_query({"q": "Home Assistant", "count": "1"})

    @override
    async def async_search(self, query: str, language: str) -> list[SearchResult]:
        """Return the pages found for a query."""
        short_query = " ".join(query.split()[:MAX_QUERY_WORDS])[:MAX_QUERY_LENGTH]
        data = await self._async_query(
            {
                "q": short_query,
                "count": "15",
                "country": "ALL",
                "extra_snippets": "true",
                "result_filter": "web",
                "text_decorations": "false",
            }
        )
        return [
            SearchResult(
                url=result["url"],
                title=_plain(result.get("title", "")),
                snippet=_plain(
                    " … ".join(
                        [
                            result.get("description") or "",
                            *(result.get("extra_snippets") or [])[:2],
                        ]
                    )
                ),
                published=(result.get("page_age") or "")[:10] or None,
            )
            for result in (data.get("web") or {}).get("results", [])
        ]

    async def _async_query(self, parameters: dict[str, str]) -> Any:
        """Send a query."""
        return await self._async_request(
            "GET",
            URL,
            params=parameters,
            headers={"X-Subscription-Token": self._data[CONF_API_KEY]},
        )

    @override
    def _raise_for_status(self, status: int) -> None:
        """Treat a rejected key as an authentication error."""
        if status in (403, 422):
            raise SearchAuthError("search_auth", service=self.name)
        super()._raise_for_status(status)
