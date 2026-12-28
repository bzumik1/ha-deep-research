"""Reading of web pages chosen during a research."""

import asyncio
from ipaddress import ip_address

import aiohttp
from yarl import URL

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import (
    HomeAssistantTCPConnector,
    async_create_clientsession,
)

from .errors import PageError
from .extract import PageContent, extract

MAX_PAGE_BYTES = 12 * 1024 * 1024
MAX_REDIRECTS = 6
MIN_PAGE_LENGTH = 200
PAGE_TIMEOUT = aiohttp.ClientTimeout(total=25, connect=10)
READABLE_TYPES = frozenset(
    {
        "application/octet-stream",
        "application/pdf",
        "application/xhtml+xml",
        "text/html",
        "text/markdown",
        "text/plain",
    }
)
HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,text/plain;q=0.8",
    "User-Agent": (
        "Mozilla/5.0 (compatible; HomeAssistant-DeepResearch/1.0; "
        "+https://github.com/bzumik1/ha-deep-research)"
    ),
}


class PrivateAddressError(aiohttp.ClientError):
    """A page leads to an address that is not on the public internet."""


def is_public_address(address: str) -> bool:
    """Return whether an IP address is on the public internet."""
    ip = ip_address(address.partition("%")[0])
    mapped = getattr(ip, "ipv4_mapped", None)
    return (mapped or ip).is_global and not ip.is_multicast


async def _async_only_public(
    request: aiohttp.ClientRequest, handler: aiohttp.ClientHandlerType
) -> aiohttp.ClientResponse:
    """Refuse requests to the home network, also after a redirect."""
    host = (request.url.host or "").removesuffix(".")
    try:
        addresses = [str(ip_address(host))]
    except ValueError:
        connector = request.session.connector
        if not isinstance(connector, HomeAssistantTCPConnector):
            raise PrivateAddressError("The address cannot be checked") from None
        try:
            results = await connector.async_resolve_host(host)
        except OSError as err:
            raise PrivateAddressError(f"{host} cannot be resolved") from err
        addresses = [result["host"] for result in results]
    if not addresses or not all(map(is_public_address, addresses)):
        raise PrivateAddressError(f"{host} is not on the public internet")
    return await handler(request)


class WebReader:
    """Read pages from the public internet."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the reader."""
        self._hass = hass
        self._session = async_create_clientsession(
            hass,
            cookie_jar=aiohttp.DummyCookieJar(),
            middlewares=(_async_only_public,),
        )

    async def async_read(self, url: str) -> PageContent:
        """Return the readable content of a page."""
        try:
            address = URL(url)
        except ValueError as err:
            raise PageError("The address is not valid") from err
        if address.scheme not in ("http", "https") or not address.host:
            raise PageError("The address is not a web page")
        try:
            async with self._session.get(
                address,
                headers=HEADERS,
                max_redirects=MAX_REDIRECTS,
                timeout=PAGE_TIMEOUT,
            ) as response:
                if response.status >= 400:
                    raise PageError(f"The website answered with {response.status}")
                if response.content_type not in READABLE_TYPES:
                    raise PageError(f"{response.content_type} cannot be read")
                data = await self._async_download(response)
                content_type, charset = response.content_type, response.charset
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise PageError(str(err) or type(err).__name__) from err
        content = await self._hass.async_add_executor_job(
            extract, data, content_type, charset
        )
        if len(content.text) < MIN_PAGE_LENGTH:
            raise PageError("The page has no readable text")
        return content

    async def _async_download(self, response: aiohttp.ClientResponse) -> bytes:
        """Download a page up to the size limit."""
        data = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            data += chunk
            if len(data) > MAX_PAGE_BYTES:
                raise PageError("The page is too large")
            await asyncio.sleep(0)
        return bytes(data)
