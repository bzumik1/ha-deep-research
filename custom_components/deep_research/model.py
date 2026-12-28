"""Access to the language models chosen by the user."""

import asyncio
import json
from typing import Any

import probatio

from homeassistant.components import ai_task
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import llm

from .const import LOGGER
from .errors import ModelError

CALL_TIMEOUT = 300
RETRY_DELAYS = (3, 15, 45)
RETRY_NOTE = (
    "\n\nThe previous attempt failed with this error: {error}\n"
    "Follow the requested format exactly and be more concise."
)
JSON_NOTE = (
    "\n\nAnswer with one JSON object and nothing else, without a code block. "
    "The object must match this JSON schema:\n{schema}"
)


def parse_json(text: str) -> Any:
    """Return the JSON object in an answer that may contain other text."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("The answer contains no JSON object")
    return json.loads(text[start : end + 1], strict=False)


class LanguageModel:
    """A language model that is available as an AI Task entity.

    The models never get any tools. Everything they return is only data, so text from
    a web page cannot make them act.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entity_id: str,
        parallel: int = 1,
        *,
        structured: bool = True,
    ) -> None:
        """Initialize the model, which may only support answers in plain text."""
        self.entity_id = entity_id
        self.calls = 0
        self._hass = hass
        self._parallel = asyncio.Semaphore(parallel)
        self._supports_structured = structured
        self._structured = structured

    async def async_generate(
        self, name: str, instructions: str, schema: probatio.Schema
    ) -> dict[str, Any]:
        """Return an answer that matches the schema."""
        json_note = JSON_NOTE.format(
            schema=json.dumps(
                probatio.to_openapi(
                    schema,
                    custom_serializer=llm.selector_serializer,
                    openapi_version="3.1.0",
                )
            )
        )

        async def attempt(retry_note: str) -> dict[str, Any]:
            structured = self._structured
            try:
                if structured:
                    data = await self._async_call(
                        name, instructions + retry_note, schema
                    )
                else:
                    data = await self._async_call(
                        name, instructions + json_note + retry_note
                    )
                if isinstance(data, str):
                    data = parse_json(data)
                result: dict[str, Any] = schema(data)
            except HomeAssistantError, TimeoutError, ValueError, probatio.Invalid:
                self._structured = self._supports_structured and not structured
                raise
            return result

        return await self._async_retry(name, attempt)

    async def async_write(self, name: str, instructions: str) -> str:
        """Return a text."""

        async def attempt(retry_note: str) -> str:
            text = str(await self._async_call(name, instructions + retry_note)).strip()
            if not text:
                raise ValueError("The answer is empty")
            return text

        return await self._async_retry(name, attempt)

    async def _async_retry[T](self, name: str, attempt: Any) -> T:
        """Repeat an attempt that failed."""
        retry_note = ""
        delays = [*RETRY_DELAYS]
        while True:
            try:
                result: T = await attempt(retry_note)
            except ServiceValidationError as err:
                raise ModelError("model_missing", entity_id=self.entity_id) from err
            except (
                HomeAssistantError,
                TimeoutError,
                ValueError,
                probatio.Invalid,
            ) as err:
                error = (str(err) or type(err).__name__)[:300]
                LOGGER.debug("%s failed in %s: %s", self.entity_id, name, error)
                if not delays:
                    raise ModelError(
                        "model_failed", entity_id=self.entity_id, error=error
                    ) from err
                retry_note = RETRY_NOTE.format(error=error)
                await asyncio.sleep(delays.pop(0))
            else:
                return result

    async def _async_call(
        self, name: str, instructions: str, schema: probatio.Schema | None = None
    ) -> Any:
        """Call the model once."""
        async with self._parallel, asyncio.timeout(CALL_TIMEOUT):
            self.calls += 1
            result = await ai_task.async_generate_data(
                self._hass,
                task_name=f"Deep research {name}",
                entity_id=self.entity_id,
                instructions=instructions,
                structure=schema,
            )
        return result.data
