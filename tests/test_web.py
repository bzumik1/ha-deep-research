"""Test reading web pages."""

from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
from aiohttp import web
import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
from yarl import URL

from custom_components.deep_research.errors import PageError
from custom_components.deep_research.web import (
    PrivateAddressError,
    WebReader,
    _async_only_public,
    is_public_address,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import HomeAssistantTCPConnector

from . import TEST_PAGE, TEST_TEXT


async def test_read(hass: HomeAssistant, web: AiohttpClientMocker) -> None:
    """Test reading a page."""
    page = await WebReader(hass).async_read(TEST_PAGE)
    assert page.title == "Test of dishwashers"
    assert page.text == TEST_TEXT.strip()
    assert "HomeAssistant-DeepResearch" in web.mock_calls[0][3]["User-Agent"]


@pytest.mark.parametrize(
    ("response", "message"),
    [
        ({"status": 403}, "answered with 403"),
        ({"headers": {"content-type": "image/png"}}, "image/png"),
        ({"text": "Short"}, "no readable text"),
        ({"text": "x" * 200}, "too large"),
        ({"exc": TimeoutError()}, "TimeoutError"),
        ({"exc": aiohttp.ClientError("broken")}, "broken"),
    ],
)
async def test_unreadable_page(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    response: dict[str, Any],
    message: str,
) -> None:
    """Test pages that cannot be read."""
    aioclient_mock.get(
        TEST_PAGE, **({"headers": {"content-type": "text/html"}} | response)
    )
    with (
        patch("custom_components.deep_research.web.MAX_PAGE_BYTES", 100),
        pytest.raises(PageError, match=message),
    ):
        await WebReader(hass).async_read(TEST_PAGE)


@pytest.mark.parametrize("url", ["ftp://a.example/x", "file:///etc/passwd", "http://["])
async def test_invalid_address(hass: HomeAssistant, url: str) -> None:
    """Test addresses that are not web pages."""
    with pytest.raises(PageError):
        await WebReader(hass).async_read(url)


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.215.14", True),
        ("2606:4700::1111", True),
        ("192.168.1.10", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("224.0.0.1", False),
        ("fe80::1%eth0", False),
        ("::ffff:192.168.1.10", False),
        ("100.79.2.9", False),
    ],
)
def test_public_address(address: str, public: bool) -> None:
    """Test which addresses are on the public internet."""
    assert is_public_address(address) is public


@pytest.mark.usefixtures("socket_enabled")
async def test_home_network_is_protected(
    hass: HomeAssistant, aiohttp_server: Any
) -> None:
    """Test that a real session never reaches a server in the home network."""
    requests = []

    async def handler(request: web.Request) -> web.Response:
        requests.append(request)
        return web.Response(text=TEST_TEXT)

    app = web.Application()
    app.router.add_get("/", handler)
    server = await aiohttp_server(app)
    with pytest.raises(PageError, match="not on the public internet"):
        await WebReader(hass).async_read(f"http://127.0.0.1:{server.port}/")
    assert requests == []


@pytest.mark.parametrize(
    ("resolved", "message"),
    [
        ([{"host": "93.184.215.14"}], None),
        ([{"host": "93.184.215.14"}, {"host": "10.0.0.1"}], "not on the public"),
        ([], "not on the public"),
        (OSError(), "cannot be resolved"),
    ],
)
async def test_resolved_address(resolved: Any, message: str | None) -> None:
    """Test that every address of a website must be public."""
    connector = Mock(spec=HomeAssistantTCPConnector)
    connector.async_resolve_host = AsyncMock(
        side_effect=resolved if isinstance(resolved, Exception) else None,
        return_value=resolved,
    )
    request = Mock(url=URL("https://a.example./x"), session=Mock(connector=connector))
    handler = AsyncMock(return_value="response")
    if message is None:
        assert await _async_only_public(request, handler) == "response"
        connector.async_resolve_host.assert_awaited_once_with("a.example")
    else:
        with pytest.raises(PrivateAddressError, match=message):
            await _async_only_public(request, handler)
        handler.assert_not_called()


async def test_unknown_connector() -> None:
    """Test that nothing is opened when the address cannot be checked."""
    request = Mock(url=URL("https://a.example/x"), session=Mock(connector=None))
    with pytest.raises(PrivateAddressError, match="cannot be checked"):
        await _async_only_public(request, AsyncMock())
