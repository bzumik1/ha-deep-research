"""The page with a report."""

from http import HTTPStatus
import secrets

from aiohttp import web

from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import HomeAssistantView

from .const import DOMAIN

HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
        "form-action 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex",
}


class ReportView(HomeAssistantView):
    """Show a report to everyone who has its secret link."""

    url = "/api/deep_research/report/{report_id}"
    name = "api:deep_research:report"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the page."""
        self._hass = hass

    async def get(self, request: web.Request, report_id: str) -> web.Response:
        """Return a report."""
        token = request.query.get("token", "").encode()
        for entry in self._hass.config_entries.async_loaded_entries(DOMAIN):
            record = entry.runtime_data.records.get(report_id)
            if (
                record is not None
                and secrets.compare_digest(record.token.encode(), token)
                and record.report is not None
            ):
                return web.Response(
                    text=record.report.as_html(),
                    content_type="text/html",
                    headers=HEADERS,
                )
        return web.Response(status=HTTPStatus.NOT_FOUND)
