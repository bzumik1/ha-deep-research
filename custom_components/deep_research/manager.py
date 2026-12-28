"""Management of the researches."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from itertools import chain, repeat
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CLARIFY,
    CONF_DEPTH,
    CONF_MAX_MINUTES,
    CONF_MAX_SEARCHES,
    CONF_NOTIFY_DEVICES,
    CONF_PROGRESS_UPDATES,
    CONF_READING_MODEL,
    CONF_RESEARCH_MODEL,
    CONF_SPEAK,
    DEFAULT_CLARIFY,
    DEFAULT_DEPTH,
    DEFAULT_MAX_MINUTES,
    DEFAULT_MAX_SEARCHES,
    DEFAULT_PROGRESS_UPDATES,
    DEFAULT_SPEAK,
    DOMAIN,
    LOGGER,
    Depth,
    SpeakMode,
    Stage,
)
from .delivery import async_notify, async_speak_result, async_speak_update, report_url
from .engine import LIMITS, Researcher
from .errors import ModelError, ResearchError, SearchAuthError
from .model import LanguageModel
from .prompts import CLARIFY, CLARIFY_SCHEMA
from .record import ACTIVE, Record, Status
from .report import Report
from .search import SearchProvider
from .web import WebReader

CLARIFY_TIMEOUT = 20
MAX_QUEUED = 5
MAX_RECORDS = 50
PARALLEL_READING = 6
PARALLEL_WRITING = 4
STORAGE_VERSION = 1
UPDATE_INTERVALS = (45, 75, 120, 180, 240)
UPDATE_TIMEOUT = 15


def create_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    """Create the store of the researches."""
    return Store(
        hass, STORAGE_VERSION, f"{DOMAIN}.researches", private=True, atomic_writes=True
    )


class ResearchManager:
    """Run the researches one after another and keep their reports."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry[Any], search: SearchProvider
    ) -> None:
        """Initialize the manager."""
        self.records: dict[str, Record] = {}
        self.stage = Stage.IDLE
        self.progress = 0
        self._hass = hass
        self._entry = entry
        self._options = entry.options
        self._search = search
        self._reader = WebReader(hass)
        self._store = create_store(hass)
        self._turn = asyncio.Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._listeners: set[Callable[[], None]] = set()
        self._finish_listeners: set[Callable[[Record], None]] = set()

    async def async_load(self) -> None:
        """Load the stored researches."""
        data = await self._store.async_load() or {"researches": []}
        for item in data["researches"]:
            record = Record.from_dict(item)
            if record.status in ACTIVE:
                record.finish(Status.INTERRUPTED)
            self.records[record.id] = record

    @property
    def active(self) -> list[Record]:
        """Return the researches that are not finished."""
        return [record for record in self.records.values() if record.status in ACTIVE]

    @property
    def completed(self) -> list[Record]:
        """Return the researches with a report, the newest first."""
        return [record for record in reversed(self.records.values()) if record.report]

    @property
    def asks_for_details(self) -> bool:
        """Return whether missing details are asked for."""
        return bool(self._options.get(CONF_CLARIFY, DEFAULT_CLARIFY))

    @property
    def speaks(self) -> bool:
        """Return whether the results are spoken."""
        return self._speak_mode is not SpeakMode.OFF

    @property
    def phones(self) -> list[str]:
        """Return the phones that get the results."""
        return list(self._options.get(CONF_NOTIFY_DEVICES, []))

    @callback
    def async_listen(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call a listener whenever the state changes."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def async_listen_finished(
        self, listener: Callable[[Record], None]
    ) -> CALLBACK_TYPE:
        """Call a listener whenever a research completes or fails."""
        self._finish_listeners.add(listener)
        return lambda: self._finish_listeners.discard(listener)

    async def async_clarify(self, question: str) -> list[str]:
        """Return what the user should be asked before the research."""
        model = self._create_model(self._reading_model_id)
        try:
            async with asyncio.timeout(CLARIFY_TIMEOUT):
                answer = await model.async_generate(
                    "clarify",
                    CLARIFY.format(
                        today=dt_util.now().date().isoformat(), question=question
                    ),
                    CLARIFY_SCHEMA,
                )
        except (ModelError, TimeoutError) as err:
            LOGGER.debug("The research starts without questions: %s", err)
            return []
        return [] if answer["ready"] else answer["questions"][:2]

    async def async_start(
        self,
        question: str,
        depth: Depth | None = None,
        satellite: str | None = None,
    ) -> Record:
        """Start a research, or queue it when another one is running."""
        if len(self.active) >= MAX_QUEUED:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="queue_full"
            )
        record = Record.create(
            question,
            depth or Depth(self._options.get(CONF_DEPTH, DEFAULT_DEPTH)),
            satellite,
        )
        self.records[record.id] = record
        await self._async_save()
        task = self._entry.async_create_background_task(
            self._hass, self._async_process(record), f"{DOMAIN} {record.id}"
        )
        self._tasks[record.id] = task
        task.add_done_callback(lambda _: self._tasks.pop(record.id, None))
        self._notify_listeners()
        return record

    async def async_cancel(self, record_id: str | None = None) -> list[Record]:
        """Cancel one research or all of them."""
        cancelled = [record for record in self.active if record_id in (None, record.id)]
        for record in cancelled:
            record.finish(Status.CANCELLED)
            if task := self._tasks.get(record.id):
                task.cancel()
        if cancelled:
            await self._async_save()
            self._notify_listeners()
        return cancelled

    async def async_delete(self, record_id: str) -> None:
        """Delete a research and its report."""
        await self.async_cancel(record_id)
        if self.records.pop(record_id, None) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="report_not_found"
            )
        await self._async_save()
        self._notify_listeners()

    def find(self, query: str | None = None) -> Record | None:
        """Return the completed research that fits a query best."""
        completed = self.completed
        if not query:
            return next(iter(completed), None)
        best = max(completed, key=lambda record: record.match(query), default=None)
        return best if best and best.match(query) else None

    async def async_send_to_phones(self, record: Record) -> bool:
        """Send a report to the phones."""
        if record.report is None or not self.phones:
            return False
        return await async_notify(
            self._hass,
            self.phones,
            record.title,
            record.report.spoken,
            report_url(self._hass, record),
        )

    async def _async_process(self, record: Record) -> None:
        """Wait for the turn, do the research and deliver its result."""
        async with self._turn:
            record.status = Status.RUNNING
            await self._async_save()
            try:
                record.report = await self._async_research(record)
            except ResearchError as err:
                LOGGER.warning("The research %s failed: %s", record.id, err)
                record.finish(Status.FAILED, err.translation_key)
                if isinstance(err, SearchAuthError):
                    self._entry.async_start_reauth(self._hass)
                message = await self._async_describe_error(err)
            except Exception:
                LOGGER.exception("The research %s failed unexpectedly", record.id)
                record.finish(Status.FAILED, "unexpected")
                message = await self._async_describe_error(ResearchError("unexpected"))
            else:
                record.finish(Status.COMPLETED)
                message = record.report.spoken
            finally:
                self._set_progress(Stage.IDLE, 0)
        await self._async_save()
        self._notify_listeners()
        for listener in list(self._finish_listeners):
            listener(record)
        await self._async_deliver(record, message)

    async def _async_research(self, record: Record) -> Report:
        """Do a research."""
        limits = LIMITS[record.depth]
        researcher = Researcher(
            record.question,
            country=self._hass.config.country or "unknown",
            search=self._search,
            reader=self._reader,
            research_model=self._create_model(
                self._options[CONF_RESEARCH_MODEL], PARALLEL_WRITING
            ),
            reading_model=self._create_model(self._reading_model_id, PARALLEL_READING),
            limits=replace(
                limits,
                searches=min(
                    limits.searches,
                    int(self._options.get(CONF_MAX_SEARCHES, DEFAULT_MAX_SEARCHES)),
                ),
                minutes=int(self._options.get(CONF_MAX_MINUTES, DEFAULT_MAX_MINUTES)),
            ),
            on_progress=self._set_progress,
        )
        done = asyncio.Event()
        updates = asyncio.create_task(self._async_updates(record, researcher, done))
        try:
            report = await researcher.async_run()
            done.set()
            await asyncio.wait({updates}, timeout=UPDATE_TIMEOUT)
        finally:
            updates.cancel()
        return report

    async def _async_updates(
        self, record: Record, researcher: Researcher, done: asyncio.Event
    ) -> None:
        """Say from time to time what was found so far."""
        if (
            record.satellite is None
            or not self.speaks
            or not self._options.get(CONF_PROGRESS_UPDATES, DEFAULT_PROGRESS_UPDATES)
        ):
            return
        for interval in chain(UPDATE_INTERVALS, repeat(UPDATE_INTERVALS[-1])):
            try:
                async with asyncio.timeout(interval):
                    await done.wait()
            except TimeoutError:
                pass
            else:
                return
            try:
                message = await researcher.async_describe_progress()
            except ModelError as err:
                LOGGER.debug("There is no update: %s", err)
                continue
            if message and not done.is_set():
                await async_speak_update(self._hass, record.satellite, message)

    async def _async_deliver(self, record: Record, message: str) -> None:
        """Deliver the result by voice and to the phones."""
        if record.satellite and self.speaks:
            self._entry.async_create_background_task(
                self._hass,
                async_speak_result(
                    self._hass, record.satellite, message, self._speak_mode, record
                ),
                f"{DOMAIN} speak {record.id}",
            )
        await self.async_send_to_phones(record)

    async def _async_describe_error(self, error: HomeAssistantError) -> str:
        """Return the message of an error in the language of the home."""
        translations = await async_get_translations(
            self._hass, self._hass.config.language, "exceptions", [DOMAIN]
        )
        message = translations.get(
            f"component.{DOMAIN}.exceptions.{error.translation_key}.message", str(error)
        )
        return message.format(**(error.translation_placeholders or {}))

    @property
    def _speak_mode(self) -> SpeakMode:
        """Return how the results are spoken."""
        return SpeakMode(self._options.get(CONF_SPEAK, DEFAULT_SPEAK))

    @property
    def _reading_model_id(self) -> str:
        """Return the model that reads the pages."""
        model: str = (
            self._options.get(CONF_READING_MODEL) or self._options[CONF_RESEARCH_MODEL]
        )
        return model

    def _create_model(self, entity_id: str, parallel: int = 1) -> LanguageModel:
        """Create the access to a language model."""
        return LanguageModel(self._hass, entity_id, parallel)

    @callback
    def _set_progress(self, stage: Stage, progress: int) -> None:
        """Remember what the research is doing."""
        if stage is self.stage:
            progress = max(progress, self.progress)
        if (stage, progress) != (self.stage, self.progress):
            self.stage, self.progress = stage, progress
            self._notify_listeners()

    @callback
    def _notify_listeners(self) -> None:
        """Tell the entities about a change."""
        for listener in list(self._listeners):
            listener()

    async def _async_save(self) -> None:
        """Store the newest researches."""
        finished = [
            record.id for record in self.records.values() if record.status not in ACTIVE
        ]
        for record_id in finished[: max(0, len(self.records) - MAX_RECORDS)]:
            del self.records[record_id]
        await self._store.async_save(
            {"researches": [record.as_dict() for record in self.records.values()]}
        )
