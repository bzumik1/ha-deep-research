"""The common interface of the search services."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..errors import SearchAuthError, SearchError

SEARCH_TIMEOUT = aiohttp.ClientTimeout(total=30)


@dataclass(frozen=True, slots=True)
class SearchResult:
    """A page found by a search service."""

    url: str
    title: str
    snippet: str = ""
    published: str | None = None
    content: str | None = None


class SearchProvider(ABC):
    """A service that searches the web."""

    id: ClassVar[str]
    name: ClassVar[str]
    parallel: ClassVar[int] = 3

    def __init__(self, hass: HomeAssistant, data: Mapping[str, Any]) -> None:
        """Initialize the search service."""
        self._hass = hass
        self._data = data

    @abstractmethod
    async def async_validate(self) -> None:
        """Raise an error when the service cannot be used."""

    @abstractmethod
    async def async_search(self, query: str, language: str) -> list[SearchResult]:
        """Return the pages found for a query."""

    async def _async_request(self, method: str, url: str, **kwargs: Any) -> Any:
        """Send a request to the service and return the decoded answer."""
        session = async_get_clientsession(self._hass)
        try:
            async with session.request(
                method, url, timeout=SEARCH_TIMEOUT, **kwargs
            ) as response:
                self._raise_for_status(response.status)
                return await response.json(content_type=None)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise SearchError("search_unreachable", service=self.name) from err

    def _raise_for_status(self, status: int) -> None:
        """Raise the matching error for an unsuccessful answer."""
        if status == 401:
            raise SearchAuthError("search_auth", service=self.name)
        if status == 429:
            raise SearchError("search_rate_limit", service=self.name)
        if status >= 400:
            raise SearchError("search_failed", service=self.name, status=str(status))
