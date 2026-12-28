"""Errors of the Deep Research integration."""

from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN


class ResearchError(HomeAssistantError):
    """A research cannot be finished."""

    def __init__(self, translation_key: str, **placeholders: str) -> None:
        """Initialize the error with its translation."""
        super().__init__(
            translation_domain=DOMAIN,
            translation_key=translation_key,
            translation_placeholders=placeholders or None,
        )


class SearchError(ResearchError):
    """A search service does not work."""


class SearchAuthError(SearchError):
    """A search service rejects the credentials."""


class ModelError(ResearchError):
    """A language model does not return a usable answer."""


class PageError(Exception):
    """A web page cannot be read."""
