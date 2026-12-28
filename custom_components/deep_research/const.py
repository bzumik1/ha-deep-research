"""Constants for the Deep Research integration."""

from enum import StrEnum
import logging
from typing import Final

DOMAIN: Final = "deep_research"
LOGGER = logging.getLogger(__package__)

CONF_CLARIFY: Final = "clarify"
CONF_DEPTH: Final = "depth"
CONF_MAX_MINUTES: Final = "max_minutes"
CONF_MAX_SEARCHES: Final = "max_searches"
CONF_NOTIFY_DEVICES: Final = "notify_devices"
CONF_PROGRESS_UPDATES: Final = "progress_updates"
CONF_PROVIDER: Final = "provider"
CONF_READING_MODEL: Final = "reading_model"
CONF_RESEARCH_MODEL: Final = "research_model"
CONF_SEARCH_MODEL: Final = "search_model"
CONF_SPEAK: Final = "speak"

DEFAULT_CLARIFY: Final = True
DEFAULT_MAX_MINUTES: Final = 20
DEFAULT_MAX_SEARCHES: Final = 60
DEFAULT_PROGRESS_UPDATES: Final = True

ISSUE_MODEL_MISSING: Final = "model_missing"


class Depth(StrEnum):
    """How thorough a research is."""

    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


class SpeakMode(StrEnum):
    """How the result is spoken on the voice assistant that was asked."""

    CONVERSATION = "conversation"
    ANNOUNCEMENT = "announcement"
    OFF = "off"


class Stage(StrEnum):
    """What the integration is doing."""

    IDLE = "idle"
    PLANNING = "planning"
    SEARCHING = "searching"
    VERIFYING = "verifying"
    WRITING = "writing"


DEFAULT_DEPTH: Final = Depth.STANDARD
DEFAULT_SPEAK: Final = SpeakMode.CONVERSATION
